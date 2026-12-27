"""Validate editable draft settings without sending GPIO changes to hardware."""

import re

from .device import number

ROLES = (
    "inside",
    "outside",
    "cool",
    "heat",
    "fan",
    "humidity_inside",
    "humidity_outside",
    "humidifier",
    "dehumidifier",
)


def plan(obj):
    pins = obj.get("pins")
    rows = obj.get("schedules")
    if not isinstance(pins, dict) or set(pins) - set(ROLES):
        raise ValueError("Unsupported equipment role")
    used = {}
    for role in ROLES:
        pin = pins.get(role)
        if pin is None and role not in ("inside", "cool", "heat"):
            continue
        if type(pin) != int or not (0 <= pin <= 22 or 26 <= pin <= 28):
            raise ValueError("Use GP0–22 or GP26–28 for " + role)
        if pin in used:
            raise ValueError("Pin conflict between " + role + " and " + used[pin])
        used[pin] = role
    if (
        "humidifier" in used.values() or "dehumidifier" in used.values()
    ) and "humidity_inside" not in used.values():
        raise ValueError("Add an indoor humidity sensor first")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 4:
        raise ValueError("Provide one to four schedule entries")
    times = set()
    for item in rows:
        if not isinstance(item, dict) or set(item) != {
            "name",
            "time",
            "heater_target",
            "ac_target",
        }:
            raise ValueError("Invalid schedule")
        t = item["time"]
        if (
            not isinstance(t, str)
            or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", t)
            or t in times
        ):
            raise ValueError("Check times and remove duplicates")
        times.add(t)
        h, c = item["heater_target"], item["ac_target"]
        if not number(h) or not number(c) or not 60 <= h <= c <= 85:
            raise ValueError("Use ordered targets from 60 to 85°F")
        if not isinstance(item["name"], str) or len(item["name"]) > 32:
            raise ValueError("Use at most 32 characters per name")
    return {"pins": {role: pins.get(role) for role in ROLES}, "schedules": rows}
