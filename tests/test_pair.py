"""Run both repositories' actual HTTP implementations on loopback with no GPIO."""

import importlib.util
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as Box
from unittest.mock import patch

from test_server import AUTH, HEAD, SECRET

from server import device
from server.app import create

ROOT = Path(__file__).resolve().parents[2] / "Raspberry-Pi-Pico-Thermostat" / "Scripts"


@unittest.skipUnless(
    (ROOT / "garden.py").exists(), "Requires adjacent thermostat checkout"
)
class Pair(unittest.TestCase):
    @unittest.skipUnless((ROOT / "publisher.py").exists(), "Requires push trial firmware")
    def test_push_roundtrip(self):
        self.push_mode = True
        self.test_roundtrip()

    def test_roundtrip(self):
        spec = importlib.util.spec_from_loader("scripts", loader=None, is_package=True)
        pkg = importlib.util.module_from_spec(spec)
        pkg.__path__ = [str(ROOT)]
        with (
            patch.dict(sys.modules, {"scripts": pkg}),
            tempfile.TemporaryDirectory() as tmp,
        ):
            from scripts import garden, scheduler, web_server

            old = os.getcwd()
            os.chdir(tmp)
            try:
                with (
                    patch.object(garden.gc, "mem_free", lambda: 50000, create=True),
                    patch.object(time, "ticks_ms", lambda: 10000, create=True),
                    patch.object(time, "ticks_diff", lambda x, y: x - y, create=True),
                ):
                    self.run_requests(web_server, scheduler)
            finally:
                os.chdir(old)

    def run_requests(self, web_server, scheduler):
        web = web_server.TempWebServer(port=0)
        import socket

        web.socket = socket.socket()
        web.socket.bind(("127.0.0.1", 0))
        web.socket.listen(1)
        # A slow temporary database write between polls must not consume a request slot.
        web.socket.settimeout(5)
        self.addCleanup(web.socket.close)
        cfg = {
            "garden_enabled": True,
            "garden_key": SECRET,
            "garden_control": True,
            "schedule_enabled": True,
            "schedules": [
                {"time": "00:00", "name": "Day", "heater_target": 68, "ac_target": 74}
            ],
            "garden_min_f": 60,
            "garden_max_f": 85,
        }
        sensors = {"inside": Box(board_id="abcdef12", cached_f=72, sample_ms=8000)}
        from scripts.equipment import Equipment
        from scripts.hardware import initialize

        class Pin:
            OUT = 1

            def __init__(self, n, mode, value):
                self.v = value

            def value(self, v):
                self.v = v

        pins = dict(
            inside=10,
            outside=11,
            humidity_inside=12,
            humidity_outside=13,
            heat=16,
            cool=15,
            humidifier=18,
            dehumidifier=19,
            light_a=2,
            light_b=3,
            intake=4,
            exhaust=5,
            soil=26,
            buzzer=20,
        )
        cfg["channels"] = [
            dict(role="light_a", channel=1, active_low=True, area="Bench")
        ]
        mapped = initialize(cfg, pins, Pin)
        indoor = sensors["inside"]
        indoor.pins = pins
        if (ROOT / "environment.py").exists():
            from scripts.environment import Environment

            group = Environment(None, {"bh1750": 35, "scd40": 98, "bme280": 118, "sht31": 68}, None)
            for key, value in dict(lux=1000, co2_ppm=720, motion=1, pressure_hpa=1008,
                                   bme280_f=72, sht31_f=73, humidity_sht31=52, humidity_bme280=53).items():
                group.samples[key] = (value, 9000)
            indoor.environment = group
        indoor.soil = [23000, 49]
        indoor.clock_source = "DS3231"
        indoor.extras = Box(
            readings={"humidity_inside": (50, 9000), "humidity_outside": (60, 9000)},
            outputs={k: mapped[k] for k in ("humidifier", "dehumidifier")},
        )
        indoor.equipment = Equipment(
            {"light_a": {"periods": [[[0], "07:00", "22:00"]]}}, mapped
        )
        indoor.equipment.step((2026, 1, 1, 8, 0, 0, 0), 72, None, False)
        heat = Box(heater=Box(is_on=False), target_temp=68, temp_swing=1)
        ac = Box(ac=Box(is_on=False), target_temp=74, temp_swing=1)
        schedule = scheduler.ScheduleMonitor(ac, heat, cfg)
        app = create("db", AUTH[1], {})
        client = app.test_client()

        # Burst checks transport interoperability, not MicroPython heap or timing.
        reads = int(os.environ.get("GARDEN_TEST_READS", "2"))

        def pump():
            for _ in range(3 + reads):
                web.check_requests(sensors, ac, heat, schedule, cfg)

        reg = {
            "name": "Test",
            "area": "Test",
            "secret": SECRET,
            "host": "192.168.1.123",
        }
        if getattr(self, "push_mode", False):
            from scripts.publisher import Publisher
            from werkzeug.serving import make_server, WSGIRequestHandler

            class Quiet(WSGIRequestHandler):
                def log_request(self, *args):
                    pass

            listener = make_server("127.0.0.1", 0, app, request_handler=Quiet)
            thread = threading.Thread(target=listener.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(listener.server_close)
            self.addCleanup(listener.shutdown)
            cfg.update(garden_push="127.0.0.1", garden_port=listener.server_port)
            pub = Publisher(cfg)
            self.addCleanup(pub.close)
            reg["host"] = "push:" + indoor.board_id
            self.assertEqual(client.post("/api/register", json=reg, auth=AUTH, headers=HEAD).status_code, 201)

            def send():
                pub.started = None
                deadline = time.monotonic() + 5
                while True:
                    pub.step(sensors, ac, heat, schedule, cfg)
                    self.assertEqual(pub.errors, 0)
                    if pub.sock is None:
                        return
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(.0001)

            send()
            self.assertEqual(pub.accepted, 0)
            for _ in range(reads):
                send()
            self.assertEqual(pub.accepted, reads)
            print("Signed push reports", reads, "requests", pub.sent)
            # A lost acknowledgement leaves the sender one token behind.
            pub.token = "0" * 32
            send()
            self.assertEqual(pub.accepted, reads)
            send()
            self.assertEqual(pub.accepted, reads + 1)
            state = client.get("/api/state", auth=AUTH).get_json()["devices"][0]["status"]
            self.assertEqual(state["soil"], [23000, 49])
            self.assertEqual(len(state["outputs"]), 8)
            client.post("/api/1/access", json={"allow": True}, auth=AUTH, headers=HEAD)
            result = client.post("/api/1/hold", auth=AUTH, headers=HEAD,
                                 json=dict(heat=69, cool=75, expected=[68, 74, 3600]))
            self.assertEqual(result.status_code, 202)
            send()
            self.assertEqual(heat.target_temp, 69)
            send()
            row = client.get("/api/state", auth=AUTH).get_json()["devices"][0]
            self.assertFalse(row["pending"])
            self.assertEqual(row["status"]["mode"], "hold")
            return

        self.assertEqual(
            client.post("/api/register", json=reg, auth=AUTH, headers=HEAD).status_code,
            201,
        )
        worker = threading.Thread(target=pump)
        worker.start()
        with patch.object(
            device,
            "address",
            return_value="127.0.0.1:" + str(web.socket.getsockname()[1]),
        ):
            for _ in range(reads):
                metrics = {}
                state = device.exchange(reg, metrics=metrics)
                self.assertEqual(state["sensors"]["inside"][0], 72)
                self.assertLessEqual(metrics["payload_bytes"], 4096)
            if hasattr(indoor, "environment"):
                self.assertEqual(state["sensors"]["co2_ppm"], [720, 1, 9000])
                self.assertEqual(state["sensors"]["pressure_hpa"], [1008, 1, 9000])
            self.assertEqual(len(state["outputs"]), 8)
            self.assertTrue(state["outputs"]["light_a"])
            self.assertTrue(state["channels"][0]["active_low"])
            self.assertEqual(state["soil"], [23000, 49])
            print(
                "Signed status reads", reads, "payload bytes", metrics["payload_bytes"]
            )
            app.poll_once()
            client.post("/api/1/access", json={"allow": True}, auth=AUTH, headers=HEAD)
            response = client.get("/api/state", auth=AUTH).get_json()
            self.assertTrue(response["devices"][0]["can_hold"])
            self.assertNotIn(SECRET, str(response))
            result = client.post(
                "/api/1/hold",
                json={"heat": 69, "cool": 75, "expected": [68, 74, 3600]},
                auth=AUTH,
                headers=HEAD,
            )
            self.assertEqual(result.status_code, 200)
        worker.join(timeout=4)
        self.assertFalse(worker.is_alive())
        self.assertEqual(heat.target_temp, 69)
        self.assertFalse(cfg["schedule_enabled"])
        cfg["temp_hold_start_time"] -= 3601
        schedule.run()
        self.assertTrue(cfg["schedule_enabled"])
        self.assertEqual(heat.target_temp, 68)
