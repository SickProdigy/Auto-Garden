"""Single-process push trial. All mutations run under the controller lock."""
import hashlib
import hmac
import json
import re
import secrets
import time

from flask import abort, request

from . import device


class Push:
    def __init__(self, store, lock):
        self.store = store
        self.lock = lock
        self.tokens = {}
        self.commands = {}

    def clear(self, i):
        self.tokens.pop(i, None)
        self.commands.pop(i, None)

    def phase(self, i):
        job = self.commands.get(i)
        if job and time.monotonic() < job["until"]:
            return job["phase"]
        return ""

    def queue(self, d, expected, heat, cool):
        state = json.loads(d["status"] or "{}")
        if (self.phase(d["id"]) or not state.get("challenge")
                or state["mode"] != "auto" or expected != self.targets(state)):
            abort(409)
        self.commands[d["id"]] = dict(
            phase="Queued", until=time.monotonic() + 60,
            expected=expected, heat=heat, cool=cool,
        )
        return {"queued": True}, 202

    @staticmethod
    def targets(state):
        return [state[k] for k in ("heat", "cool", "seconds")]

    def receive(self, board):
        host = "push:" + board
        nonce = request.headers.get("X-Garden-Nonce", "")
        token = request.headers.get("X-Garden-Token", "")
        tag = request.headers.get("X-Garden-Signature", "")
        if not (re.fullmatch("[0-9a-f]{8,40}", board)
                and re.fullmatch("[0-9a-f]{32}", nonce)
                and re.fullmatch("[0-9a-f]{32}", token or nonce)
                and re.fullmatch("[0-9a-f]{64}", tag)):
            abort(403)
        body = request.get_data()
        with self.store.db() as db:
            row = db.execute("SELECT id FROM devices WHERE host=?", (host,)).fetchone()
        if not row:
            abort(403)
        i = row["id"]
        with self.lock(i):
            with self.store.db() as db:
                d = db.execute(
                    "SELECT secret,control,board FROM devices LEFT JOIN enrollment ON device=id WHERE id=? AND host=?",
                    (i, host),
                ).fetchone()
            if not d or d["board"] not in (None, board):
                abort(403)
            key = bytes.fromhex(d["secret"])
            prefix = f"push\n{board}\n{nonce}\n{token}\n".encode()
            if not hmac.compare_digest(hmac.new(key, prefix + body, hashlib.sha256).hexdigest(), tag):
                abort(403)
            now = time.monotonic()
            current, expiry = self.tokens.get(i, ("", 0))
            if now >= expiry:
                current = secrets.token_hex(16)
                self.tokens[i] = current, now + 65
            reply = {"accepted": False}
            if body and token == current:
                try:
                    state = device.validate(json.loads(body))
                except device.TRANSPORT_ERRORS:
                    abort(400)
                if state.get("board") != board:
                    abort(403)
                if not self.store.record(i, state):
                    abort(409)
                current = secrets.token_hex(16)
                self.tokens[i] = current, now + 65
                reply["accepted"] = True
                job = self.commands.pop(i, None)
                if (job and job["phase"] == "Queued" and job["until"] > now
                        and d["control"] and state.get("challenge")
                        and state["mode"] == "auto" and job["expected"] == self.targets(state)):
                    reply["hold"] = dict(challenge=state["challenge"],
                                         heat=job["heat"], cool=job["cool"])
                    job.update(phase="Sent, awaiting status", until=now + 60)
                    self.commands[i] = job
            reply["token"] = current
            payload = json.dumps(reply).encode()
            signature = hmac.new(key, b"ack\n" + nonce.encode() + b"\n" + payload, hashlib.sha256)
            return signature.hexdigest().encode() + payload, 200, {"Content-Type": "application/octet-stream"}
