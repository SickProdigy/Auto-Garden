"""Loopback-only test fixture. Does not start hardware or notification workers."""

import tempfile

from flask import request
from test_server import AUTH, status

from server.app import create
from server.store import Store
from server.storage import Storage

with tempfile.TemporaryDirectory() as tmp:
    path = tmp + "/test.db"
    app = create(path, AUTH[1], {}, storage=Storage({}, tmp))

    @app.after_request
    def fixture(response):
        if request.path == "/api/register" and response.status_code == 201:
            Store(path, {}).record(response.get_json()["id"], status())
        return response

    app.run(host="127.0.0.1", port=18924)
