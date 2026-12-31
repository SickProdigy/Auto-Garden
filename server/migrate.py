"""Offline, one-way SQLite import into an empty MariaDB database."""

import json
import sqlite3
from pathlib import Path

from .database import COLUMNS, TABLES, connect, initialize
from .storage import Storage


def migrate(source, target):
    if not isinstance(target, dict):
        raise ValueError("Configure a MariaDB destination first")
    src = sqlite3.connect(Path(source).resolve().as_uri() + "?mode=ro", uri=True)
    counts = {}
    try:
        src.execute("BEGIN")
        if src.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Repair SQLite foreign keys before importing")
        with connect(target) as dest:
            initialize(dest)
            for table in TABLES:
                if dest.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    raise ValueError("Destination must be empty")
            for table in TABLES:
                columns = COLUMNS[table]
                names = ",".join(columns)
                cursor = src.execute(f"SELECT {names} FROM {table}")
                placeholders = ",".join("?" for _ in columns)
                total = 0
                while chunk := cursor.fetchmany(500):
                    dest.executemany(
                        f"INSERT INTO {table} ({names}) VALUES ({placeholders})", chunk
                    )
                    total += len(chunk)
                actual = dest.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()[
                    "n"
                ]
                if actual != total:
                    raise ValueError("Count mismatch for " + table)
                counts[table] = total
        return counts
    finally:
        src.close()


if __name__ == "__main__":
    with open("/run/garden.json") as config:
        storage = Storage(json.load(config))
    print(migrate(storage.sqlite, storage.target))
