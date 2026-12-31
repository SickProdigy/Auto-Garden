import json
import time
from . import database

from . import rules


class Store:
    def __init__(self, path, channels, offline=90, stale=120):
        if any(type(n) != int or not 30 <= n <= 86400 for n in (offline, stale)):
            raise ValueError("Set outage and reading thresholds to 30–86400 seconds")
        self.offline, self.stale = offline, stale
        self.path = path
        self.channels = channels
        self.maria = isinstance(path, dict)
        self.insert_history = (
            "INSERT INTO history VALUES (?,?,?,?) ON DUPLICATE KEY UPDATE value=value"
            if self.maria
            else "INSERT OR IGNORE INTO history VALUES (?,?,?,?)"
        )
        self.insert_area = (
            "INSERT INTO areas VALUES(?) ON DUPLICATE KEY UPDATE name=name"
            if self.maria
            else "INSERT OR IGNORE INTO areas VALUES(?)"
        )
        with self.db() as db:
            if self.maria:
                database.initialize(db)
                return
            db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS devices(
              id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, area TEXT, host TEXT UNIQUE,
              secret TEXT, minimum REAL, maximum REAL, created INTEGER,
              contact INTEGER, status TEXT, failures INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS areas(name TEXT PRIMARY KEY);
            INSERT OR IGNORE INTO areas SELECT DISTINCT area FROM devices;
            CREATE TRIGGER IF NOT EXISTS register_area AFTER INSERT ON devices
            BEGIN INSERT OR IGNORE INTO areas VALUES(new.area); END;
            CREATE TRIGGER IF NOT EXISTS move_area AFTER UPDATE OF area ON devices
            BEGIN INSERT OR IGNORE INTO areas VALUES(new.area); END;
            CREATE TABLE IF NOT EXISTS enrollment(
              device INTEGER PRIMARY KEY REFERENCES devices ON DELETE CASCADE,
              board TEXT UNIQUE, control INTEGER DEFAULT 0, draft TEXT);
            CREATE TABLE IF NOT EXISTS rules(
              device INTEGER REFERENCES devices ON DELETE CASCADE, sensor TEXT,
              spec TEXT, latched INTEGER DEFAULT 0, last INTEGER, PRIMARY KEY(device,sensor));
            CREATE TABLE IF NOT EXISTS history(
              device INTEGER REFERENCES devices ON DELETE CASCADE, sensor TEXT,
              at INTEGER, value REAL, PRIMARY KEY(device,sensor,at));
            CREATE INDEX IF NOT EXISTS samples_by_age ON history(at);
            CREATE TABLE IF NOT EXISTS active(
              device INTEGER REFERENCES devices ON DELETE CASCADE, reason TEXT,
              PRIMARY KEY(device,reason));
            CREATE TABLE IF NOT EXISTS events(
              id INTEGER PRIMARY KEY, device INTEGER REFERENCES devices ON DELETE CASCADE,
              at INTEGER, message TEXT);
            CREATE TABLE IF NOT EXISTS deliveries(
              event INTEGER REFERENCES events ON DELETE CASCADE, channel TEXT,
              attempts INTEGER DEFAULT 0, due INTEGER, sent INTEGER, PRIMARY KEY(event,channel));
            """)

    def db(self):
        return database.connect(self.path)

    def record(self, ident, status, now=None):
        now = int(time.time()) if now is None else now
        with self.db() as db:
            if not self.maria:
                db.execute("BEGIN IMMEDIATE")
            sql = "SELECT * FROM devices WHERE id=?" + (
                " FOR UPDATE" if self.maria else ""
            )
            d = db.execute(sql, (ident,)).fetchone()
            if not d:
                return
            if status is not None:
                board = status.get("board")
                current = db.execute(
                    "SELECT board FROM enrollment WHERE device=?", (ident,)
                ).fetchone()
                if current and current["board"] and current["board"] != board:
                    status = None
                elif board:
                    try:
                        db.execute(
                            "UPDATE enrollment SET board=? WHERE device=?"
                            if current
                            else "INSERT INTO enrollment(board,device) VALUES (?,?)",
                            (board, ident),
                        )
                    except database.INTEGRITY_ERRORS:
                        status = None
            old = {
                r["reason"]
                for r in db.execute(
                    "SELECT reason FROM active WHERE device=?", (ident,)
                )
            }
            if status is None:
                db.execute(
                    "UPDATE devices SET failures=failures+1 WHERE id=?", (ident,)
                )
                if now - (d["contact"] or d["created"]) < self.offline:
                    return
                reasons = old | {"Controller offline"}
            else:
                reasons = set()
                if status.get("alarm"):
                    reasons.add("Local protection " + status["alarm"])
                if status.get("filter_due") is True:
                    reasons.add("Filter service due")
                for name, active in status["outputs"].items():
                    db.execute(
                        self.insert_history,
                        (ident, "output/" + name, now, int(active)),
                    )
                    if status.get("equipment", {}).get(name, {}).get("fault"):
                        reasons.add(name + " control fault")
                if "soil" in status:
                    if status["soil"][1] is None:
                        reasons.add("Soil input fault")
                    else:
                        db.execute(
                            self.insert_history,
                            (ident, "soil", now, status["soil"][1]),
                        )
                previous = json.loads(d["status"] or "{}")
                event = status.get("last_alarm")
                if (
                    event
                    and previous
                    and event != previous.get("last_alarm")
                    and event[1] not in (status.get("fault"), status.get("alarm"))
                ):
                    self.event(
                        db,
                        ident,
                        now,
                        f"{d['area']} / {d['name']} — Cleared between polls · {event[1]}",
                        True,
                    )
                prev = previous.get("sensors", {})
                db.execute(
                    "UPDATE devices SET contact=?,status=?,failures=0 WHERE id=?",
                    (now, json.dumps(status), ident),
                )
                for name, r in status["sensors"].items():
                    if r is None or r[1] > self.stale:
                        reasons.add(name + " reading stale")
                        reasons.update(
                            x
                            for x in old
                            if x in (name + " above limit", name + " below limit")
                        )
                        continue
                    if not prev.get(name) or prev[name][2] != r[2]:
                        db.execute(
                            self.insert_history,
                            (ident, name, now - int(r[1]), r[0]),
                        )
                    if name == "inside":
                        if d["minimum"] is not None and r[0] < d["minimum"]:
                            reasons.add(name + " below limit")
                        if d["maximum"] is not None and r[0] > d["maximum"]:
                            reasons.add(name + " above limit")
                for row in db.execute(
                    "SELECT * FROM rules WHERE device=?", (ident,)
                ).fetchall():
                    rule = json.loads(row["spec"])
                    decision = rules.evaluate(
                        rule,
                        status,
                        0,
                        now,
                        row["latched"],
                        row["last"],
                        self.offline,
                        self.stale,
                    )
                    if decision not in ("Trigger", "Recover"):
                        continue
                    firing = decision == "Trigger"
                    db.execute(
                        "UPDATE rules SET latched=?,last=? WHERE device=? AND sensor=?",
                        (
                            int(firing),
                            now if firing else row["last"],
                            ident,
                            row["sensor"],
                        ),
                    )
                    msg = f"{d['area']} / {d['name']} — {decision}: {row['sensor']} {rule['direction']} {rule['threshold']} (reading {status['sensors'][row['sensor']][0]})"
                    self.event(db, ident, now, msg, rule["effect"] == "notify")
            for reason in sorted(old ^ reasons):
                if reason in reasons:
                    db.execute("INSERT INTO active VALUES (?,?)", (ident, reason))
                else:
                    db.execute(
                        "DELETE FROM active WHERE device=? AND reason=?",
                        (ident, reason),
                    )
                message = (
                    f"{d['area']} / {d['name']} — "
                    + ("Alert" if reason in reasons else "Recovered")
                    + ": "
                    + reason
                )
                self.event(db, ident, now, message, True)

        return status is not None

    def event(self, db, ident, now, message, notify):
        event = db.execute(
            "INSERT INTO events(device,at,message) VALUES(?,?,?)", (ident, now, message)
        ).lastrowid
        if notify:
            db.executemany(
                "INSERT INTO deliveries(event,channel,due) VALUES(?,?,?)",
                [(event, c, now) for c in self.channels],
            )

    def deliver(self, send):
        now = int(time.time())
        with self.db() as db:
            rows = db.execute(
                """SELECT d.*,e.message FROM deliveries d JOIN events e ON e.id=d.event
              WHERE sent IS NULL AND attempts<5 AND due<=? ORDER BY event LIMIT 20""",
                (now,),
            ).fetchall()
        for r in rows:
            channel = r["channel"]
            try:
                send(channel, self.channels[channel], r["message"])
                sent = int(time.time())
            except Exception:  # noqa: BLE001 - isolate provider failures and redact credentials
                sent = None
            with self.db() as db:
                db.execute(
                    "UPDATE deliveries SET sent=?,attempts=attempts+1,due=? WHERE event=? AND channel=?",
                    (sent, now + 60 * 2 ** r["attempts"], r["event"], channel),
                )
