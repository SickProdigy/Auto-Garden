import os
import tempfile
import unittest
from unittest.mock import patch

from server.app import create
from server.storage import Storage, validate
from test_server import AUTH, HEAD


class Settings(unittest.TestCase):
    def setUp(self):
        clean = patch.dict(os.environ, {"GARDEN_DB_SETUP_HOST": "fixture"})
        clean.start()
        os.environ.pop("GARDEN_DB_PASSWORD", None)
        self.addCleanup(clean.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.options = Storage({}, self.root)
        self.client = create(
            self.options.target, AUTH[1], {}, storage=self.options
        ).test_client()

    def test_staged(self):
        self.assertEqual(self.client.get("/api/storage").status_code, 401)
        self.assertEqual(self.client.get("/health").status_code, 200)
        for days in (-1, True, 36501):
            with self.assertRaises(ValueError):
                validate({"engine": "sqlite", "retention_days": days})
        self.assertEqual(
            self.client.post(
                "/api/storage",
                auth=AUTH,
                headers=HEAD,
                json=dict(engine="sqlite", action="save", retention_days=0),
            ).status_code,
            200,
        )
        self.assertEqual(self.options.active["retention_days"], 90)
        self.assertEqual(Storage({}, self.root).active["retention_days"], 0)
        self.assertEqual(self.options.file.stat().st_mode & 0o777, 0o600)

    def test_fixed(self):
        fixed = Storage({"database": {"engine": "sqlite"}}, self.root)
        with self.assertRaises(ValueError):
            fixed.configure(dict(engine="sqlite", action="save"))
        self.assertFalse(self.options.file.exists())

    def test_failed_connection(self):
        payload = dict(
            engine="mariadb",
            host="ignored",
            name="garden",
            user="app",
            password="private",
            action="save",
        )
        with patch("server.database.connect", side_effect=OSError("private")) as mock:
            res = self.client.post(
                "/api/storage", json=payload, auth=AUTH, headers=HEAD
            )
            self.assertEqual(mock.call_args.args[0]["host"], "fixture")
        self.assertEqual(res.status_code, 409)
        self.assertNotIn(b"private", res.data)
        self.assertFalse(self.options.file.exists())

    def test_calendar_retention(self):
        from datetime import datetime, timezone
        from server.storage import cutoff

        def stamp(y, m, d):
            return int(datetime(y, m, d, 12, 15, 33, tzinfo=timezone.utc).timestamp())

        for start, end in [
            ((2024, 3, 31), (2024, 2, 29)),
            ((2025, 3, 31), (2025, 2, 28)),
            ((2026, 1, 15), (2025, 12, 15)),
        ]:
            self.assertEqual(
                cutoff(
                    validate(dict(engine="sqlite", retention_months=1)), stamp(*start)
                ),
                stamp(*end),
            )
        for months in (-1, True, 1201, 1.1):
            with self.assertRaises(ValueError):
                validate(dict(engine="sqlite", retention_months=months))
        with self.assertRaises(ValueError):
            validate(dict(engine="sqlite", retention_months=2, retention_days=3))
        self.assertIsNone(cutoff({"retention_days": 0}, 1000000))
        self.assertEqual(cutoff({"retention_days": 10}, 1000000), 136000)

    def test_local_retention_no_external_host(self):
        with patch.dict(os.environ, {"GARDEN_DB_SETUP_HOST": ""}):
            settings = Storage({}, self.root)
            settings.configure(dict(action="save", engine="sqlite", retention_months=6))
            self.assertEqual(Storage({}, self.root).active["retention_months"], 6)
            with self.assertRaises(ValueError):
                settings.configure(dict(action="save", engine="mariadb"))
