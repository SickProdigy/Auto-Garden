import hmac
import json
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

from server import alarms, device
from server.app import create
from server.store import Store

SECRET = "ab" * 32
AUTH = ("admin", "test-only-password")
HEAD = {"X-Garden": "1"}


def status():
    return {
        "v": 1,
        "board": "abcdef12",
        "mode": "auto",
        "heat": 69,
        "cool": 75,
        "free": 80000,
        "low": 78000,
        "seconds": 3600,
        "challenge": "a" * 32,
        "sensors": {"inside": [74, 5, 1]},
        "outputs": {"Heating": False, "Cooling": True},
    }


def database_target(test, path):
    return path


class Test(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = database_target(self, tmp.name + "/state.db")
        self.app = create(self.path, AUTH[1], {"email": {}})
        self.client = self.app.test_client()
        self.reg = {
            "name": "Climate",
            "area": "Room",
            "host": "192.168.2.4",
            "secret": SECRET,
        }
        self.assertEqual(self.post("register", self.reg).status_code, 201)
        self.store = Store(self.path, {"email": {}})

    def post(self, path, obj):
        return self.client.post("/api/" + path, json=obj, auth=AUTH, headers=HEAD)

    def get(self, path="state"):
        return self.client.get("/api/" + path, auth=AUTH).get_json()

    def test_push(self):
        reg = dict(self.reg, host="push:abcdef12")
        self.assertEqual(self.post("1/edit", reg).status_code, 200)
        path = "/api/v1/push/abcdef12"

        def report(token="", state=None, secret=SECRET):
            body = json.dumps(state).encode() if state else b""
            nonce = "c" * 32
            prefix = f"push\nabcdef12\n{nonce}\n{token}\n".encode()
            signature = hmac.digest(bytes.fromhex(secret), prefix + body, "sha256").hex()
            return self.client.post(path, data=body, headers={
                "X-Garden-Nonce": nonce, "X-Garden-Token": token,
                "X-Garden-Signature": signature,
            })

        def ack(response):
            self.assertEqual(response.status_code, 200)
            return json.loads(response.data[64:])

        self.assertEqual(report(secret="dd" * 32).status_code, 403)
        token = ack(report())["token"]
        self.assertIsNone(self.get()["devices"][0]["contact"])
        self.assertEqual(report(token, dict(status(), board="ffffffff")).status_code, 403)
        self.assertEqual(report(token, {"v": 2}).status_code, 400)
        first = ack(report(token, status()))
        self.assertTrue(first["accepted"])
        self.assertFalse(ack(report(token, status()))["accepted"])
        self.assertEqual(len(self.get("history/1?hours=1&sensor=inside")), 1)
        with patch.object(device, "exchange") as exchange:
            self.app.poll_once()
            exchange.assert_not_called()
        command = dict(heat=70, cool=77, expected=[69, 75, 3600])
        self.assertEqual(self.post("1/hold", command).status_code, 409)
        self.post("1/access", {"allow": True})
        self.assertEqual(self.post("1/hold", command).status_code, 202)
        self.post("1/access", {"allow": False})
        second = ack(report(first["token"], status()))
        self.assertNotIn("hold", second)
        with patch("time.time", return_value=time.time() + 100):
            self.app.poll_once()
            self.assertIn("Controller offline", self.get()["devices"][0]["alerts"])
        self.app = create(self.path, AUTH[1], {"email": {}})
        self.client = self.app.test_client()
        restart = ack(report(second["token"], status()))
        self.assertFalse(restart["accepted"])
        self.assertTrue(ack(report(restart["token"], status()))["accepted"])
        self.assertFalse(self.get()["devices"][0]["alerts"])

    def test_between_poll_alarm(self):
        self.store.record(1, status())
        for _ in range(2):
            self.store.record(1, dict(status(), last_alarm=[5000, "Freeze"]))
        state = self.get()
        self.assertEqual(len(state["events"]), 1)
        self.assertIn("Cleared between polls", state["events"][0]["message"])
        self.assertFalse(state["devices"][0]["alerts"])

    def test_area_lifecycle(self):
        self.assertEqual(self.post("area", {"area": "Annex"}).status_code, 200)
        for n, area in [(3, "Room"), (4, "Annex")]:
            self.assertEqual(
                self.post(
                    "register",
                    dict(
                        self.reg,
                        name="Board " + str(n),
                        area=area,
                        host="192.168.2." + str(n + 10),
                    ),
                ).status_code,
                201,
            )
        self.assertEqual(self.get()["areas"], ["Annex", "Room"])
        self.assertEqual(
            [d["area"] for d in self.get()["devices"]], ["Annex", "Room", "Room"]
        )
        self.assertEqual(
            self.post("area", dict(area="Annex", remove=True)).status_code, 409
        )
        self.post("3/remove", {})
        self.assertEqual(self.get()["areas"], ["Annex", "Room"])
        self.assertEqual(
            self.post("area", dict(area="Annex", remove=True)).status_code, 200
        )
        self.assertEqual(self.get()["areas"], ["Room"])

    def test_access(self):
        self.assertEqual(self.client.get("/api/state").status_code, 401)
        self.assertEqual(
            self.client.post("/api/1/remove", json={}, auth=AUTH).status_code, 403
        )
        self.assertEqual(
            self.post("register", dict(self.reg, host="127.0.0.1")).status_code, 400
        )
        self.assertEqual(self.post("register", self.reg).status_code, 409)
        self.assertNotIn(SECRET, str(self.get()))

    def test_history(self):
        self.post("1/limits", {"maximum": 72})
        now = int(time.time())
        sample = status()
        self.store.record(1, sample, now - 200)
        self.store.record(1, sample, now - 190)
        self.store.record(1, None, now - 150)
        self.store.record(1, None, now - 90)
        self.store.record(1, None, now - 75)
        self.assertEqual(len(self.get()["events"]), 2)
        sample["sensors"]["inside"] = [70, 2, 2]
        self.store.record(1, sample, now)
        self.assertEqual(len(self.get()["events"]), 4)
        self.assertEqual(len(self.get("history/1?hours=1&sensor=inside")), 2)
        self.assertEqual(self.get("history/2?hours=1&sensor=inside"), [])
        fail = MagicMock(side_effect=TimeoutError())
        self.store.deliver(fail)
        self.assertEqual(fail.call_count, 4)
        send = MagicMock()
        self.store.deliver(send)
        send.assert_not_called()
        with patch("server.store.time.time", return_value=now + 120):
            self.store.deliver(send)
            self.store.deliver(send)
        self.assertEqual(send.call_count, 4)
        self.post("1/remove", {})
        self.assertEqual(self.get()["events"], [])
        self.assertEqual(self.get("history/1?hours=1&sensor=inside"), [])

    def test_hold(self):
        settings = {"heat": 70, "cool": 77, "expected": [69, 75, 3600]}
        self.assertEqual(self.post("1/hold", settings).status_code, 409)
        self.store.record(1, status())
        self.assertEqual(self.post("1/hold", settings).status_code, 409)
        self.post("1/access", {"allow": True})
        with patch(
            "server.device.exchange",
            side_effect=[
                status(),
                dict(status(), mode="hold", heat=70, cool=77, challenge=None),
            ],
        ) as send:
            self.assertEqual(self.post("1/hold", settings).status_code, 200)
            self.assertEqual(send.call_count, 2)
        self.assertFalse(self.get()["devices"][0]["can_hold"])

    def test_rotation(self):
        self.store.record(1, status())
        change = dict(self.reg, secret="", area="Other")
        self.assertEqual(self.post("1/edit", change).status_code, 200)
        self.assertEqual(self.get()["devices"][0]["area"], "Other")
        self.assertTrue(self.get()["devices"][0]["contact"])
        self.post("1/edit", dict(change, secret="56" * 32))
        self.assertIsNone(self.get()["devices"][0]["contact"])
        self.assertEqual(len(self.get("history/1?hours=1&sensor=inside")), 1)

    def test_transport(self):
        with patch("server.device.http.client.HTTPConnection") as conn:
            reply = conn.return_value.getresponse.return_value
            raw = json.dumps(status()).encode()
            reply.read.return_value = raw
            reply.status = 200

            def signature(*args):
                n = conn.return_value.request.call_args.args[3]["X-Garden-Nonce"]
                return hmac.digest(
                    bytes.fromhex(SECRET),
                    b"response\n" + n.encode() + b"\n" + raw,
                    "sha256",
                ).hex()

            reply.getheader.side_effect = signature
            self.assertEqual(device.exchange(self.reg), status())
            reply.read.return_value = raw + b" "
            with self.assertRaises(ValueError):
                device.exchange(self.reg)

    def test_notifications(self):
        with patch("server.alarms.smtplib.SMTP_SSL") as smtp:
            alarms.send(
                "email",
                {
                    "host": "smtp.invalid",
                    "from": "a@example.org",
                    "to": "b@example.org",
                },
                "alarm",
            )
            smtp.return_value.__enter__.return_value.send_message.assert_called_once()
        with patch("server.alarms.urllib.request.build_opener") as op:
            op.return_value.open.return_value.__enter__.return_value.status = 204
            for key in ("discord", "sms"):
                alarms.send(
                    key,
                    {"url": "https://example.invalid", "to": "123", "token": "test"},
                    "alarm",
                )
            self.assertEqual(op.return_value.open.call_count, 2)

    def test_plan_and_revocation(self):
        self.store.record(1, status())
        self.post("1/access", {"allow": True})
        self.assertTrue(self.get()["devices"][0]["can_hold"])
        self.post("1/access", {"allow": False})
        self.assertFalse(self.get()["devices"][0]["can_hold"])
        draft = {
            "pins": {"inside": 10, "heat": 16, "cool": 16},
            "schedules": [
                {"name": "Day", "time": "06:00", "heater_target": 70, "ac_target": 75}
            ],
        }
        self.assertEqual(self.post("1/draft", draft).status_code, 409)
        draft["pins"]["cool"] = 15
        self.assertEqual(self.post("1/draft", draft).status_code, 200)
        self.assertEqual(self.get()["devices"][0]["draft"]["pins"]["heat"], 16)
        self.post("register", dict(self.reg, host="192.168.1.15"))
        self.store.record(2, status())
        self.assertIsNone(self.get()["devices"][1]["status"].get("board"))
        self.store.record(1, dict(status(), board="12345678"))
        self.assertEqual(self.get()["devices"][0]["failures"], 1)

    def test_discovery(self):
        recv = self.app.discovery.receive
        recv(b"AutoGarden 2 abcdef12", "192.168.2.9")
        recv(b"AutoGarden 1 abcdef12", "127.0.0.1")
        self.assertEqual(self.get()["suggestions"], [])
        recv(b"AutoGarden 1 abcdef12", "192.168.2.9")
        self.assertEqual(len(self.get()["devices"]), 1)
        candidate = self.get()["suggestions"][0]
        self.assertEqual(
            self.post("register", dict(self.reg, **candidate)).status_code, 201
        )
        recv(b"AutoGarden 1 abcdef12", "192.168.2.12")
        self.assertEqual(
            self.post(
                "register", dict(self.reg, **self.get()["suggestions"][0])
            ).status_code,
            409,
        )
        self.assertEqual(len(self.get()["devices"]), 2)
        with patch("server.discovery.time.monotonic", return_value=10**12):
            self.assertEqual(self.get()["suggestions"], [])

    def test_environment_history_and_rules(self):
        sample = status()
        readings = {"co2_ppm": 1250, "lux": 20000, "motion": 1, "pressure_hpa": 1013}
        for name, value in readings.items():
            sample["sensors"][name] = [value, 0, 5]
        self.store.record(1, device.validate(sample))
        for name, value in readings.items():
            self.assertEqual(self.get("history/1?hours=1&sensor=" + name)[0][1], value)
            rule = dict(sensor=name, threshold=value, band=1, direction="above",
                        cooldown=0, effect="log", condition="always")
            self.assertEqual(self.post("1/preview", rule).get_json()["decision"], "Trigger")
        rule.update(sensor="motion", threshold=2)
        self.assertEqual(self.post("1/preview", rule).status_code, 409)

    def test_rules(self):
        now = int(time.time())
        rule = {
            "sensor": "inside",
            "direction": "above",
            "threshold": 73,
            "band": 2,
            "cooldown": 300,
            "effect": "notify",
            "condition": "automatic",
        }
        self.store.record(1, status(), now)
        self.assertEqual(self.post("1/preview", rule).get_json()["decision"], "Trigger")
        self.assertFalse(self.get()["events"])
        self.assertEqual(self.post("1/rule", rule).status_code, 200)
        self.store.record(1, status(), now + 1)
        restarted = Store(self.path, {"email": {}})
        restarted.record(1, status(), now + 2)
        restarted.record(
            1, dict(status(), mode="hold", sensors={"inside": [68, 1, 2]}), now + 3
        )
        restarted.record(1, dict(status(), sensors={"inside": [68, 160, 3]}), now + 4)
        self.assertTrue(self.get()["devices"][0]["rules"][0]["active"])
        restarted.record(1, dict(status(), sensors={"inside": [71, 1, 4]}), now + 5)
        restarted.record(1, status(), now + 10)
        self.assertFalse(self.get()["devices"][0]["rules"][0]["active"])
        restarted.record(1, status(), now + 302)
        self.assertEqual(
            len([e for e in self.get()["events"] if "Trigger" in e["message"]]), 2
        )

    def test_thresholds(self):
        store = Store(self.path, {}, offline=45, stale=60)
        now = int(time.time())
        store.record(1, status(), now)
        store.record(1, None, now + 44)
        self.assertFalse(self.get()["events"])
        store.record(1, None, now + 45)
        store = Store(self.path, {}, offline=45, stale=60)
        store.record(1, None, now + 80)
        store.record(1, status(), now + 81)
        store.record(1, None, now + 90)
        store.record(1, status(), now + 92)
        self.assertEqual(len(self.get()["events"]), 2)
        store.record(
            1,
            dict(status(), sensors={"inside": [70, 61, 2]}, filter_due=True),
            now + 102,
        )
        self.assertCountEqual(
            self.get()["devices"][0]["alerts"],
            ["inside reading stale", "Filter service due"],
        )
        with self.assertRaises(ValueError):
            Store(self.path, {}, offline=0)

    def test_parallel_reconnect(self):
        self.post("register", dict(self.reg, name="Tent", host="192.168.2.7"))

        def exchange(row):
            if row["id"] == 1:
                raise TimeoutError()
            return dict(
                status(), board="11112222", sensors={"humidity_inside": [60, 1, 1]}
            )

        with patch("server.device.exchange", side_effect=exchange):
            self.app.poll_once()
        failed, good = self.get()["devices"]
        self.assertEqual(failed["failures"], 1)
        self.assertIn("humidity_inside", good["status"]["sensors"])
        with patch(
            "server.device.exchange",
            side_effect=lambda d: status() if d["id"] == 1 else exchange(d),
        ):
            self.app.poll_once()
        self.assertTrue(all(d["contact"] for d in self.get()["devices"]))

    def test_interrupted_update(self):
        self.store.record(1, status())
        self.post("1/access", {"allow": True})
        with self.assertRaises(device.IncompatibleAPI):
            device.validate(dict(status(), v=2))
        with patch(
            "server.device.exchange",
            side_effect=[device.IncompatibleAPI(2), TimeoutError(), status()],
        ):
            for _ in range(2):
                self.app.poll_once()
                d = self.get()["devices"][0]
                self.assertEqual(d["incompatible"], 2)
                self.assertFalse(d["can_hold"])
                self.assertEqual(
                    self.post("1/hold", {"heat": 68, "cool": 75}).status_code, 409
                )
            self.app.poll_once()
        d = self.get()["devices"][0]
        self.assertIsNone(d["incompatible"])
        self.assertEqual(d["board"], "abcdef12")
        self.assertEqual(len(self.get("history/1?hours=1&sensor=inside")), 1)


class Telemetry(unittest.TestCase):
    def test_equipment_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = database_target(self, tmp + "/test.db")
            client = create(path, AUTH[1], {}).test_client()
            client.post(
                "/api/register",
                json=dict(
                    name="Garden", area="House", host="192.168.1.2", secret=SECRET
                ),
                auth=AUTH,
                headers=HEAD,
            )
            sample = status()
            sample["outputs"]["light_a"] = False
            sample["equipment"] = {
                "light_a": dict(
                    command=False, fault=True, reason="Clock unavailable", remaining=0
                )
            }
            sample["soil"] = [21000, 50]
            Store(path, {}).record(1, device.validate(sample))
            for name, value in [("output/light_a", 0), ("soil", 50)]:
                rows = client.get(
                    "/api/history/1?sensor=" + name + "&hours=1", auth=AUTH
                ).get_json()
                self.assertEqual(rows[0][1], value)
            sample["equipment"]["light_a"]["command"] = True
            with self.assertRaises(ValueError):
                device.validate(sample)

    def test_full_plan(self):
        from server.plans import plan

        data = dict(
            pins=dict(
                inside=10,
                heat=16,
                cool=15,
                humidity_inside=12,
                humidifier=18,
                dehumidifier=19,
                intake=4,
                exhaust=5,
                light_a=2,
                light_b=3,
            ),
            schedules=[dict(name="Day", time="08:00", heater_target=68, ac_target=76)],
            circuit_labels={"light_b": "East"},
            channels=[dict(role="heat", channel=8, active_low=True)],
            equipment=dict(
                intake=dict(temperature_f=72),
                exhaust=dict(humidity=75),
                light_a=dict(periods=[[[0, 1], "22:00", "02:00"]]),
            ),
        )
        saved = plan(data)
        self.assertEqual(len(saved["channels"]), 8)
        self.assertEqual(saved["circuit_labels"], {"light_b": "East"})
        for patch in (
            dict(pins=dict(data["pins"], fan=17)),
            dict(channel_count=7),
            dict(channels=data["channels"] * 2),
            dict(equipment=dict(intake=dict(humidity=120))),
            dict(equipment=dict(light_b=dict(periods=[[[0], "12:00", "12:00"]]))),
        ):
            with self.assertRaises(ValueError):
                plan(dict(data, **patch))
