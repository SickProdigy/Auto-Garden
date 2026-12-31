import re
import hmac
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from flask import Flask, abort, request, send_from_directory
from waitress import serve

from . import database, alarms, device, plans, rules
from .discovery import Listener
from .store import Store
from .push import Push
from .storage import Storage, cutoff as retention_cutoff


def create(
    path, password, channels, workers=False, offline=90, stale=120, storage=None
):
    if not isinstance(password, str) or len(password) < 16:
        raise ValueError("Configure a password of at least 16 characters")
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 4096
    store = Store(path, channels, offline, stale)
    retention = storage.active if storage else {"retention_days": 90}
    listener = Listener()
    incompatible = {}
    locks = [threading.Lock() for _ in range(128)]

    def lock(i):
        return locks[i % len(locks)]

    push = Push(store, lock)
    app.add_url_rule("/api/v1/push/<board>", "push_report", push.receive, methods=["POST"])

    @app.before_request
    def protect():
        if request.path == "/health" or request.endpoint == "push_report":
            return
        auth = request.authorization
        if (
            not auth
            or auth.type != "basic"
            or auth.username != "admin"
            or not hmac.compare_digest(
                (auth.password or "").encode(), password.encode()
            )
        ):
            return (
                "Sign in",
                401,
                {"WWW-Authenticate": 'Basic realm="Auto-Garden", charset="UTF-8"'},
            )
        if request.method == "POST" and (
            request.headers.get("X-Garden") != "1" or not request.is_json
        ):
            abort(403)

    @app.after_request
    def secure(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/health")
    def health():
        try:
            with store.db() as db:
                db.execute("SELECT id FROM devices LIMIT 1")
        except database.DATABASE_ERRORS:
            return "Database unavailable", 503
        return "ok"

    @app.route("/api/storage", methods=["GET", "POST"])
    def storage_settings():
        if storage is None:
            return {
                "engine": "mariadb" if store.maria else "sqlite",
                "managed": True,
                "retention_days": retention["retention_days"],
            }
        if request.method == "GET":
            return storage.describe()
        obj = fields()
        if obj.get("action") not in ("test", "save"):
            abort(400)
        try:
            return storage.configure(obj)
        except (ValueError, OSError, *database.DATABASE_ERRORS):
            return (
                "Check the database, login, dedicated schema and permissions. No switch applied.",
                409,
            )

    @app.get("/")
    @app.get("/<filename>")
    def assets(filename="index.html"):
        if filename not in ("index.html", "garden.css", "garden.js"):
            abort(404)
        return send_from_directory("../dashboard", filename)

    @app.get("/api/state")
    def state():
        with store.db() as db:
            devices = []
            for d in db.execute(
                "SELECT id,name,area,host,minimum,maximum,contact,status,failures,board,control,draft FROM devices LEFT JOIN enrollment ON device=id ORDER BY area,name"
            ):
                row = dict(d)
                obj = json.loads(row["status"] or "{}")
                row["draft"] = json.loads(row["draft"] or "null")
                row["can_hold"] = bool(
                    obj.pop("challenge", None) and row["control"] and row["board"]
                )
                row["pending"] = push.phase(d["id"])
                if row["pending"]:
                    row["can_hold"] = False
                row["incompatible"] = incompatible.get(d["id"])
                if row["incompatible"] is not None:
                    row["can_hold"] = False
                row["status"] = obj
                row["alerts"] = [
                    r["reason"]
                    for r in db.execute(
                        "SELECT reason FROM active WHERE device=?", (d["id"],)
                    )
                ]
                row["rules"] = [
                    dict(json.loads(r["spec"]), active=bool(r["latched"]))
                    for r in db.execute(
                        "SELECT * FROM rules WHERE device=?", (d["id"],)
                    )
                ]
                devices.append(row)
            areas = [
                r["name"] for r in db.execute("SELECT name FROM areas ORDER BY name")
            ]
            events = list(
                map(
                    dict,
                    db.execute(
                        """SELECT e.*,group_concat(concat(d.channel,' ',CASE WHEN sent IS NOT NULL THEN 'sent' WHEN attempts>=5 THEN 'failed' ELSE 'pending' END)) AS delivery FROM events e LEFT JOIN deliveries d ON e.id=d.event GROUP BY e.id,e.device,e.at,e.message ORDER BY e.id DESC LIMIT 100"""
                    ),
                )
            )
        return {
            "devices": devices,
            "areas": areas,
            "offline": offline,
            "stale": stale,
            "suggestions": listener.recent(),
            "events": events,
            "channels": list(channels),
            "now": int(time.time()),
        }

    @app.get("/api/history/<int:i>")
    def history(i):
        hours = request.args.get("hours", type=int)
        if hours not in (1, 6, 24, 168):
            abort(400)
        with store.db() as db:
            return [
                [r["at"], r["value"]]
                for r in db.execute(
                    "SELECT at,value FROM history WHERE device=? AND sensor=? AND at>=? ORDER BY at",
                    (i, request.args.get("sensor"), int(time.time()) - 3600 * hours),
                )
            ]

    def fields():
        obj = request.json
        if not isinstance(obj, dict):
            abort(400)
        return obj

    def identity(obj):
        try:
            name, area = obj["name"].strip(), obj["area"].strip()
            host = obj["host"]
            if not re.fullmatch("push:[0-9a-f]{8,40}", host):
                host = device.address(host)
            secret = obj["secret"].strip()
            if (
                len(secret) != 64
                or len(bytes.fromhex(secret)) != 32
                or not 1 <= len(name) <= 60
                or not 1 <= len(area) <= 60
            ):
                abort(400)
        except (KeyError, TypeError, AttributeError, ValueError):
            abort(400)
        return name, area, host, secret

    @app.post("/api/area")
    def edit_area():
        data = fields()
        name = data.get("area")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
            abort(400)
        name = name.strip()
        with store.db() as db:
            if data.get("remove") is True:
                if not db.execute(
                    "DELETE FROM areas WHERE name=? AND NOT EXISTS (SELECT 1 FROM devices WHERE area=?)",
                    (name, name),
                ).rowcount:
                    return "Move controllers before removing an area", 409
            elif not db.execute(store.insert_area, (name,)).rowcount:
                return "Area already exists", 409
        return {"ok": True}

    @app.post("/api/register")
    def register():
        obj = fields()
        name, area, host, secret = identity(obj)
        with store.db() as db:
            try:
                cur = db.execute(
                    "INSERT INTO devices(name,area,host,secret,created) VALUES(?,?,?,?,?)",
                    (name, area, host, secret, int(time.time())),
                )
            except database.INTEGRITY_ERRORS:
                return "Address already registered", 409
            db.execute(store.insert_area, (area,))
            expected = obj.get("board")
            if expected:
                if {"board": expected, "host": host} not in listener.recent():
                    abort(409)
                try:
                    db.execute(
                        "INSERT INTO enrollment(device,board) VALUES(?,?)",
                        (cur.lastrowid, expected),
                    )
                except database.INTEGRITY_ERRORS:
                    abort(409)
            return {"id": cur.lastrowid}, 201

    @app.post("/api/<int:i>/<action>")
    def change(i, action):
        obj = fields()
        with lock(i), store.db() as db:
            d = db.execute("SELECT * FROM devices WHERE id=?", (i,)).fetchone()
            if not d:
                abort(404)
            access = db.execute(
                "SELECT * FROM enrollment WHERE device=?", (i,)
            ).fetchone()
            if action == "unrule":
                if not isinstance(obj.get("sensor"), str):
                    abort(400)
                db.execute(
                    "DELETE FROM rules WHERE device=? AND sensor=?", (i, obj["sensor"])
                )
            elif action in ("rule", "preview"):
                state = json.loads(d["status"] or "{}")
                try:
                    rule = rules.validate(obj, state)
                except ValueError as err:
                    return str(err), 409
                existing = db.execute(
                    "SELECT * FROM rules WHERE device=? AND sensor=?",
                    (i, rule["sensor"]),
                ).fetchone()
                same = existing and json.loads(existing["spec"]) == rule
                if action == "preview":
                    now = int(time.time())
                    age = now - (d["contact"] or 0) if not d["failures"] else offline
                    return {
                        "decision": rules.evaluate(
                            rule,
                            state,
                            age,
                            now,
                            existing["latched"] if same else False,
                            existing["last"] if same else None,
                            offline,
                            stale,
                        )
                    }
                if not same:
                    db.execute(
                        "REPLACE INTO rules(device,sensor,spec) VALUES(?,?,?)",
                        (i, rule["sensor"], json.dumps(rule)),
                    )
            elif action == "draft":
                try:
                    draft = plans.plan(obj)
                except ValueError as err:
                    return str(err), 409
                db.execute(
                    "UPDATE enrollment SET draft=? WHERE device=?"
                    if access
                    else "INSERT INTO enrollment(draft,device) VALUES(?,?)",
                    (json.dumps(draft), i),
                )
            elif action == "access":
                push.commands.pop(i, None)
                if not access or not access["board"]:
                    return "Pair compatible firmware first", 409
                db.execute(
                    "UPDATE enrollment SET control=? WHERE device=?",
                    (int(obj.get("allow") is True), i),
                )
            elif action == "remove":
                push.clear(i)
                db.execute("DELETE FROM devices WHERE id=?", (i,))
                incompatible.pop(i, None)
            elif action == "edit":
                if not obj.get("secret"):
                    obj["secret"] = d["secret"]
                name, area, host, secret = identity(obj)
                changed = host != d["host"] or secret != d["secret"]
                try:
                    db.execute(
                        "UPDATE devices SET name=?,area=?,host=?,secret=? WHERE id=?",
                        (name, area, host, secret, i),
                    )
                except database.INTEGRITY_ERRORS:
                    return "Address already registered", 409
                db.execute(store.insert_area, (area,))
                if changed:
                    push.clear(i)
                    incompatible.pop(i, None)
                    db.execute("UPDATE enrollment SET control=0 WHERE device=?", (i,))
                    db.execute(
                        "UPDATE devices SET contact=NULL,status=NULL,created=?,failures=0 WHERE id=?",
                        (int(time.time()), i),
                    )
            elif action == "limits":
                lo, hi = obj.get("minimum"), obj.get("maximum")
                if any(x is not None and not device.number(x) for x in (lo, hi)) or (
                    lo is not None and hi is not None and lo >= hi
                ):
                    abort(400)
                db.execute(
                    "UPDATE devices SET minimum=?,maximum=? WHERE id=?", (lo, hi, i)
                )
            elif action == "hold":
                if not access or not access["board"] or not access["control"]:
                    return "Enable timed holds for this paired controller first", 409
                h, c = obj.get("heat"), obj.get("cool")
                if not device.number(h) or not device.number(c) or h >= c:
                    abort(400)
                if not d["contact"] or d["failures"] or time.time() - d["contact"] > 60:
                    abort(409)
                if d["host"].startswith("push:"):
                    return push.queue(d, obj.get("expected"), h, c)
                try:
                    current = device.exchange(d)
                    if (
                        current.get("board") != access["board"]
                        or not current.get("challenge")
                        or current["mode"] != "auto"
                        or [current[k] for k in ("heat", "cool", "seconds")]
                        != obj.get("expected")
                    ):
                        return (
                            "Settings changed or controller locked. Refresh first.",
                            409,
                        )
                    updated = device.exchange(
                        d, {"challenge": current["challenge"], "heat": h, "cool": c}
                    )
                    if (
                        updated.get("board") != access["board"]
                        or updated["mode"] != "hold"
                        or updated["heat"] != h
                        or updated["cool"] != c
                    ):
                        raise ValueError()
                except device.TRANSPORT_ERRORS:
                    return (
                        "Hold unconfirmed. Check the controller before retrying.",
                        409,
                    )
                store.record(i, updated)
            else:
                abort(404)
        return {"ok": True}

    def poll(i):
        with lock(i):
            with store.db() as db:
                d = db.execute("SELECT * FROM devices WHERE id=?", (i,)).fetchone()
            if d and d["host"].startswith("push:"):
                if time.time() - (d["contact"] or d["created"]) >= offline:
                    store.record(i, None)
                return
            if d:
                try:
                    status = device.exchange(d)
                    incompatible.pop(i, None)
                except device.IncompatibleAPI as exc:
                    incompatible[i] = exc.version
                    status = None
                except device.TRANSPORT_ERRORS:
                    status = None
                store.record(i, status)

    def cycle():
        with store.db() as db:
            ids = [r["id"] for r in db.execute("SELECT id FROM devices")]
            cutoff = retention_cutoff(retention, int(time.time()))
            if cutoff is not None:
                db.execute("DELETE FROM history WHERE at<?", (cutoff,))
                db.execute("DELETE FROM events WHERE at<?", (cutoff,))
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(poll, ids))

    def repeat(fn, interval):
        while True:
            try:
                fn()
            except Exception:  # noqa: BLE001 - keep the worker alive without logging secrets
                app.logger.error("Worker failed: %s", fn.__name__)
            time.sleep(interval)

    app.discovery = listener
    app.poll_once = cycle
    if workers:
        if os.getenv("GARDEN_DISCOVERY") == "1":
            threading.Thread(target=listener.run, daemon=True).start()
        for fn, delay in [(cycle, 15), (lambda: store.deliver(alarms.send), 5)]:
            threading.Thread(target=repeat, args=(fn, delay), daemon=True).start()
    return app


if __name__ == "__main__":
    os.umask(0o077)
    with open("/run/garden.json") as file:
        config = json.load(file)
    storage = Storage(config)
    serve(
        create(
            storage.target,
            config["password"],
            config.get("channels", {}),
            True,
            config.get("offline_seconds", 90),
            config.get("stale_seconds", 120),
            storage=storage,
        ),
        host="0.0.0.0",
        port=8080,
    )
