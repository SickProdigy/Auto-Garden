"""Auto-Garden database connections. A path means SQLite, a mapping selects MariaDB."""

import sqlite3
from contextlib import contextmanager

import pymysql

INTEGRITY_ERRORS = (sqlite3.IntegrityError, pymysql.IntegrityError)
DATABASE_ERRORS = (sqlite3.Error, pymysql.MySQLError)

# Use a dedicated database per installation.
# All foreign keys use InnoDB. Binary collation preserves case-sensitive identifiers.
TABLES = {
    "devices": """id BIGINT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(60), area VARCHAR(60),
        host VARCHAR(45) UNIQUE, secret VARCHAR(64), minimum DOUBLE, maximum DOUBLE,
        created BIGINT, contact BIGINT, status MEDIUMTEXT, failures BIGINT DEFAULT 0""",
    "areas": "name VARCHAR(60) PRIMARY KEY",
    "enrollment": """device BIGINT PRIMARY KEY, board VARCHAR(64) UNIQUE,
        control INTEGER DEFAULT 0, draft MEDIUMTEXT""",
    "rules": """device BIGINT, sensor VARCHAR(191), spec TEXT, latched INTEGER DEFAULT 0,
        last BIGINT, PRIMARY KEY(device,sensor)""",
    "history": """device BIGINT, sensor VARCHAR(191), at BIGINT, value DOUBLE,
        PRIMARY KEY(device,sensor,at), INDEX samples_by_age(at)""",
    "active": "device BIGINT, reason VARCHAR(255), PRIMARY KEY(device,reason)",
    "events": """id BIGINT AUTO_INCREMENT PRIMARY KEY, device BIGINT,
        at BIGINT, message TEXT, INDEX events_by_age(at)""",
    "deliveries": """event BIGINT, channel VARCHAR(191), attempts INTEGER DEFAULT 0,
        due BIGINT, sent BIGINT, PRIMARY KEY(event,channel),
        FOREIGN KEY(event) REFERENCES events(id) ON DELETE CASCADE""",
}


def initialize(db):
    check_schema(db)
    for name, columns in TABLES.items():
        if name not in ("devices", "areas", "deliveries"):
            columns += ", FOREIGN KEY(device) REFERENCES devices(id) ON DELETE CASCADE"
        db.execute(
            f"CREATE TABLE IF NOT EXISTS {name} ({columns}) "
            "ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin"
        )


class Maria:
    def __init__(self, cfg):
        self.conn = pymysql.connect(
            host=cfg["host"],
            port=cfg.get("port", 3306),
            user=cfg["user"],
            password=cfg["password"],
            database=cfg["name"],
            charset="utf8mb4",
            connect_timeout=5,
            read_timeout=15,
            write_timeout=15,
            cursorclass=pymysql.cursors.DictCursor,
            autocommit=False,
            sql_mode="STRICT_TRANS_TABLES,NO_ENGINE_SUBSTITUTION",
        )

    def execute(self, sql, args=()):
        cur = self.conn.cursor()
        cur.execute(sql.replace("?", "%s"), args)
        return cur

    def executemany(self, sql, args):
        return self.conn.cursor().executemany(sql.replace("?", "%s"), args)


@contextmanager
def connect(target):
    if isinstance(target, dict):
        db = Maria(target)
        conn = db.conn
    else:
        conn = db = sqlite3.connect(target, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.create_function(
            "concat", 3, lambda a, b, c: None if a is None else a + b + c
        )
    try:
        yield db
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def check_schema(db):
    """Refuse unrelated schemas before issuing DDL on a shared server."""
    tables = {
        r["table_name"]
        for r in db.execute(
            "SELECT TABLE_NAME AS table_name FROM information_schema.tables WHERE table_schema=DATABASE()"
        )
    }
    if tables - TABLES.keys():
        raise ValueError("Choose an empty database dedicated to Auto-Garden")
    for table in tables:
        # Refuse same-named but incompatible tables before initialization.
        fields = [row["Field"] for row in db.execute(f"SHOW COLUMNS FROM {table}")]
        if fields != COLUMNS[table]:
            raise ValueError("Incompatible Auto-Garden table")


COLUMNS = {
    "devices": "id name area host secret minimum maximum created contact status failures".split(),
    "areas": ["name"],
    "enrollment": "device board control draft".split(),
    "rules": "device sensor spec latched last".split(),
    "history": "device sensor at value".split(),
    "active": "device reason".split(),
    "events": "id device at message".split(),
    "deliveries": "event channel attempts due sent".split(),
}
