"""Persistent edge triggered rules. This module has no controller transport."""

from .device import number


def validate(obj, status):
    name = obj.get("sensor")
    if not isinstance(name, str) or name not in status.get("sensors", {}):
        raise ValueError("Choose a reported sensor")
    if obj.get("direction") not in ("above", "below") or obj.get("effect") not in (
        "log",
        "notify",
    ):
        raise ValueError("Choose a trigger and action")
    if obj.get("condition") not in ("always", "automatic"):
        raise ValueError("Choose a mode condition")
    if not all(number(obj.get(k)) for k in ("threshold", "band", "cooldown")):
        raise ValueError("Provide threshold, hysteresis and cooldown")
    low, high = (0, 100) if name.startswith("humidity_") else (-50, 150)
    low, high = {"co2_ppm": (0, 40000), "lux": (0, 55000),
                 "motion": (0, 1), "pressure_hpa": (300, 1100)}.get(name, (low, high))
    reset = obj["threshold"] + (-1 if obj["direction"] == "above" else 1) * obj["band"]
    if not (
        low <= obj["threshold"] <= high
        and low <= reset <= high
        and obj["band"] > 0
        and 0 <= obj["cooldown"] <= 86400
    ):
        raise ValueError("Check threshold, hysteresis and cooldown ranges")
    return {
        k: obj[k]
        for k in (
            "sensor",
            "direction",
            "effect",
            "condition",
            "threshold",
            "band",
            "cooldown",
        )
    }


def evaluate(rule, status, age, now, active=False, last=None, offline=90, stale=120):
    sample = status.get("sensors", {}).get(rule["sensor"])
    if (
        not sample
        or not 0 <= age < offline
        or sample[1] + age > stale
        or status.get("fault")
    ):
        return "Skip unavailable input"
    if rule["condition"] == "automatic" and (
        status.get("mode") != "auto" or status.get("alarm")
    ):
        return "Skip local override"
    margin = (sample[0] - rule["threshold"]) * (
        1 if rule["direction"] == "above" else -1
    )
    if active:
        return "Recover" if margin <= -rule["band"] else "Already active"
    if margin < 0:
        return "Waiting"
    if last is not None and now - last < rule["cooldown"]:
        return "Cooling down"
    return "Trigger"
