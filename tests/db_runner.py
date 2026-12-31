"""Run server tests using temporary databases on a dedicated test MariaDB."""

import os
import tempfile
import unittest
from unittest.mock import patch

from server.storage import Storage
from server.migrate import migrate
from server.store import Store
from server.app import create
import uuid
import pymysql
import test_server


def target(test, path):
    cfg = dict(
        host="127.0.0.1", user="root", password=os.environ["GARDEN_TEST_ROOT_PASSWORD"]
    )
    name = "garden_test_" + uuid.uuid4().hex
    conn = pymysql.connect(**cfg)
    test.addCleanup(conn.close)
    conn.cursor().execute(f"CREATE DATABASE {name}")
    test.addCleanup(conn.cursor().execute, f"DROP DATABASE {name}")
    return dict(cfg, name=name)


class Migration(unittest.TestCase):
    def test_import_and_switch(self):
        db = target(self, None)
        with (
            tempfile.TemporaryDirectory() as root,
            patch.dict(os.environ, {"GARDEN_DB_SETUP_HOST": db["host"]}),
        ):
            options = Storage({}, root)
            api = create(
                options.target, test_server.AUTH[1], {}, storage=options
            ).test_client()

            def post(route, obj):
                return api.post(
                    "/api/" + route,
                    auth=test_server.AUTH,
                    headers=test_server.HEAD,
                    json=obj,
                )

            self.assertEqual(
                post(
                    "register",
                    dict(
                        name="Grow 🌱",
                        area="North",
                        host="192.168.1.7",
                        secret=test_server.SECRET,
                    ),
                ).status_code,
                201,
            )
            Store(options.target, {}).record(1, test_server.status())
            for action in ("test", "save"):
                res = post(
                    "storage",
                    dict(db, engine="mariadb", action=action, retention_days=0),
                )
                self.assertEqual(res.status_code, 200, res.data)
                self.assertNotIn(db["password"].encode(), res.data)
                if action == "test":
                    self.assertFalse(options.file.exists())
            staged = Storage({}, root)
            self.assertEqual(staged.target["name"], db["name"])
            counts = migrate(options.sqlite, staged.target)
            self.assertGreater(counts["history"], 0)
            with self.assertRaises(ValueError):
                migrate(options.sqlite, staged.target)
            for where in (options.target, staged.target):
                client = create(where, test_server.AUTH[1], {}).test_client()
                dev = client.get("/api/state", auth=test_server.AUTH).get_json()[
                    "devices"
                ][0]
                self.assertEqual(dev["name"], "Grow 🌱")
                self.assertEqual(dev["board"], "abcdef12")
                self.assertEqual(
                    client.get(
                        "/api/history/1?hours=1&sensor=inside", auth=test_server.AUTH
                    ).get_json()[0][1],
                    74,
                )


if __name__ == "__main__":
    test_server.database_target = target
    cases = unittest.defaultTestLoader.loadTestsFromModule(test_server)
    cases.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(Migration))
    raise SystemExit(not unittest.TextTestRunner().run(cases).wasSuccessful())
