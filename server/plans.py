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
    "light_a",
    "light_b",
    "intake",
    "exhaust",
    "soil",
    "sda",
    "scl",
    "up",
    "down",
    "resume",
    "buzzer",
    "motion",
    "encoder_a",
    "encoder_b",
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
    result = {"pins": {role: pins.get(role) for role in ROLES}, "schedules": rows}
    if pins.get("soil") is not None and pins["soil"] not in (26, 27, 28):
        raise ValueError("Soil input requires GP26–28")
    if (pins.get("sda") is None) != (pins.get("scl") is None):
        raise ValueError("Provide both I2C pins")
    if pins.get("sda") is None and any(
        pins.get(k) is not None for k in ("up", "down", "resume")
    ):
        raise ValueError("Panel buttons need display bus pins")
    if (pins.get("encoder_a") is None) != (pins.get("encoder_b") is None):
        raise ValueError("Assign both encoder pins")
    if pins.get("encoder_a") is not None and pins.get("sda") is None:
        raise ValueError("Encoder needs display bus pins")
    capacity = obj.get("channel_count", 8)
    active = [k for k in OUTPUTS if pins.get(k) is not None]
    if type(capacity) != int or not 1 <= capacity <= 8 or len(active) > capacity:
        raise ValueError("Too many outputs for this relay board (maximum eight)")
    labels = obj.get("circuit_labels", {})
    if not isinstance(labels, dict) or any(
        k not in active or not isinstance(v, str) or len(v) > 40
        for k, v in labels.items()
    ):
        raise ValueError("Check circuit labels and GPIO assignments")
    entries = obj.get("channels", [])
    assigned = {}
    numbers = set()
    if not isinstance(entries, list):
        raise ValueError("Expected relay channel list")
    for row in entries:
        if not isinstance(row, dict) or set(row) - {
            "role",
            "channel",
            "area",
            "active_low",
        }:
            raise ValueError("Invalid channel")
        k = row.get("role")
        n = row.get("channel")
        area = row.get("area", "")
        if (
            k not in active
            or k in assigned
            or type(n) != int
            or not 1 <= n <= capacity
            or n in numbers
            or type(row.get("active_low", False)) != bool
            or not isinstance(area, str)
            or len(area) > 32
        ):
            raise ValueError("Duplicate or invalid relay channel")
        numbers.add(n)
        assigned[k] = row
    free = iter(n for n in range(1, capacity + 1) if n not in numbers)
    for role in active:
        if role not in assigned:
            assigned[role] = {"role": role, "channel": next(free)}
    equipment = obj.get("equipment", {})
    validate_rules(equipment, active, pins)
    result.update(
        channel_count=capacity,
        channels=list(assigned.values()),
        circuit_labels=labels,
        equipment=equipment,
    )
    return result


OUTPUTS = (
    "heat",
    "cool",
    "fan",
    "humidifier",
    "dehumidifier",
    "intake",
    "exhaust",
    "light_a",
    "light_b",
)


def validate_rules(rules, active, pins):
    if not isinstance(rules, dict):
        raise ValueError("Expected lighting and ventilation settings")
    for role, rule in rules.items():
        if role not in active or not isinstance(rule, dict):
            raise ValueError("Assign a GPIO for " + role)
        if role in ("light_a", "light_b"):
            rows = rule.get("periods")
            if not isinstance(rows, list) or len(rule) != 1 or len(rows) > 14:
                raise ValueError("Use at most 14 lighting periods")
            for row in rows:
                if not isinstance(row, list) or len(row) != 3:
                    raise ValueError("Expected weekdays, start and end")
                days, a, b = row
                if (
                    not isinstance(days, list)
                    or not days
                    or any(type(d) != int or not 0 <= d <= 6 for d in days)
                    or a == b
                    or any(
                        not isinstance(t, str)
                        or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", t)
                        for t in (a, b)
                    )
                ):
                    raise ValueError("Invalid lighting period")
        elif role in ("intake", "exhaust"):
            if ("humidity" in rule) == ("temperature_f" in rule):
                raise ValueError("Choose one ventilation trigger")
            limits = {
                "humidity": (1, 100),
                "temperature_f": (-40, 150),
                "min_on": (1, 3600),
                "min_off": (1, 3600),
                "band": (0.1, 20),
            }
            if any(
                k not in limits
                or not number(v)
                or not limits[k][0] <= v <= limits[k][1]
                for k, v in rule.items()
            ):
                raise ValueError("Invalid ventilation threshold or timer")
            if "humidity" in rule and (
                pins.get("humidity_inside") is None
                or rule["humidity"] < rule.get("band", 2)
            ):
                raise ValueError("Check indoor humidity input and band")
        else:
            raise ValueError("Unsupported equipment rule")
