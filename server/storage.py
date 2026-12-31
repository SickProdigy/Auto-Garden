"""Choose storage at startup. Only operators can designate a database host."""

import calendar
import json
from datetime import datetime, timezone
import os
import tempfile
from pathlib import Path

from . import database


def cutoff(policy, now):
    """Subtract calendar months in UTC, clamping to the last day of a shorter month."""
    months = policy.get("retention_months")
    if months:
        stamp = datetime.fromtimestamp(now, timezone.utc)
        year, index = divmod(stamp.year * 12 + stamp.month - 1 - months, 12)
        day = min(stamp.day, calendar.monthrange(year, index + 1)[1])
        return int(stamp.replace(year=year, month=index + 1, day=day).timestamp())
    days = policy["retention_days"]
    return now - days * 86400 if days else None


def validate(cfg):
    if not isinstance(cfg, dict) or cfg.get("engine") not in ("sqlite", "mariadb"):
        raise ValueError("Choose sqlite or mariadb")
    months = cfg.get("retention_months", 0)
    if type(months) is not int or not 0 <= months <= 1200:
        raise ValueError("Retention must be 0–1200 months")
    days = cfg.get("retention_days", 0 if months else 90)
    if days and months:
        raise ValueError("Choose days or months")
    if type(days) is not int or not 0 <= days <= 36500:
        raise ValueError("Retention must be 0–36500 days")
    result = dict(engine=cfg["engine"], retention_days=days, retention_months=months)
    if result["engine"] == "mariadb":
        for field in ("host", "user", "password", "name"):
            if not isinstance(cfg.get(field), str) or not cfg[field].strip():
                raise ValueError("Provide MariaDB host, name, user and password")
            result[field] = cfg[field]
        port = cfg.get("port", 3306)
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Invalid MariaDB port")
        result["port"] = port
    return result


class Storage:
    def __init__(self, config, directory="/data"):
        self.file = Path(directory) / "storage.json"
        self.sqlite = str(Path(directory) / "garden.db")
        self.host = os.getenv("GARDEN_DB_SETUP_HOST", "")
        self.port = int(os.getenv("GARDEN_DB_SETUP_PORT", "3306"))
        fixed = config.get("database")
        if "GARDEN_DB_PASSWORD" in os.environ:
            fixed = dict(
                engine="mariadb",
                host="db",
                name="auto_garden",
                user="auto_garden",
                password=os.environ["GARDEN_DB_PASSWORD"],
                retention_days=int(os.getenv("GARDEN_RETENTION_DAYS", "0")),
                retention_months=int(os.getenv("GARDEN_RETENTION_MONTHS", "0")),
            )
        self.managed = fixed is not None
        if not self.managed and self.file.exists():
            fixed = json.loads(self.file.read_text())
        self.active = validate(fixed if fixed is not None else {"engine": "sqlite"})
        self.target = self.sqlite if self.active["engine"] == "sqlite" else self.active
        self.pending = False

    def describe(self):
        return dict(
            engine=self.active["engine"],
            retention_days=self.active["retention_days"],
            retention_months=self.active["retention_months"],
            host=self.host if not self.managed else "",
            port=self.port,
            managed=self.managed,
            pending=self.pending,
        )

    def configure(self, obj):
        if self.managed or (not self.host and (obj.get("engine") != "sqlite" or self.active["engine"] != "sqlite")):
            raise ValueError("Web setup is disabled by the operator")
        cfg = validate(dict(obj, host=self.host, port=self.port))
        save = obj.get("action") == "save"
        if cfg["engine"] == "mariadb":
            with database.connect(cfg) as db:
                if save:
                    database.initialize(db)
                else:
                    database.check_schema(db)
        if save:
            with tempfile.NamedTemporaryFile(
                mode="w", dir=self.file.parent, delete=False
            ) as f:
                try:
                    json.dump(cfg, f)
                    f.flush()
                    os.fsync(f.fileno())
                    os.replace(f.name, self.file)
                finally:
                    Path(f.name).unlink(missing_ok=True)
            self.pending = True
        return self.describe()
