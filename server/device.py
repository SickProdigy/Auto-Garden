"""Signed device transport. Never follow redirects or inherit proxy settings."""

import hashlib
import hmac
import http.client
import ipaddress
import json
import math
import re
import secrets

TRANSPORT_ERRORS = (
    OSError,
    http.client.HTTPException,
    ValueError,
    TypeError,
    OverflowError,
    RecursionError,
)

NETWORKS = tuple(
    map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
)


def address(host):
    ip = ipaddress.IPv4Address(host)
    if not any(ip in net for net in NETWORKS):
        raise ValueError("Enter a private IPv4 address")
    return str(ip)


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


class IncompatibleAPI(ValueError):
    """Only raised after the signed response has been verified."""

    def __init__(self, version):
        self.version = version
        super().__init__("Unsupported API version")


def validate(s):
    if isinstance(s, dict) and type(s.get("v")) is int and s["v"] != 1:
        raise IncompatibleAPI(s["v"])

    if (
        not isinstance(s, dict)
        or type(s.get("v")) is not int
        or s.get("v") != 1
        or s.get("mode") not in ("auto", "hold")
    ):
        raise ValueError("Incompatible controller")
    if "runtime_seconds" in s:
        counters = s["runtime_seconds"]
        if (
            not isinstance(counters, list)
            or len(counters) != 3
            or not all(type(x) == int and x >= 0 for x in counters)
        ):
            raise ValueError("Invalid runtime counters")
    board = s.get("board")
    if board is not None and (
        not isinstance(board, str) or not re.fullmatch("[0-9a-f]{8,64}", board)
    ):
        raise ValueError("Invalid board identifier")
    if s.get("alarm", "") not in ("", "Freeze", "High"):
        raise ValueError("Invalid alarm")
    for field in ("heat", "cool", "seconds", "free", "low"):
        if not number(s.get(field)):
            raise ValueError("Invalid field")
    if not isinstance(s.get("outputs"), dict) or not isinstance(s.get("sensors"), dict):
        raise TypeError("Invalid capabilities")
    if any(type(v) != bool for v in s["outputs"].values()):
        raise ValueError("Invalid output")
    for r in s["sensors"].values():
        if r is not None and not (
            isinstance(r, list) and len(r) == 3 and all(map(number, r)) and r[1] >= 0
        ):
            raise ValueError("Invalid sample")
    event = s.get("last_alarm")
    if event is not None and (
        not isinstance(event, list)
        or len(event) != 2
        or type(event[0]) != int
        or event[1]
        not in (
            "High",
            "Freeze",
            "Indoor reading stale",
            "Indoor sensor fault",
            "Watchdog lockout",
            "Controller stopped",
        )
    ):
        raise ValueError("Invalid protection event")
    if "channels" in s:
        channels = s["channels"]
        capacity = s.get("channel_count")
        if (
            type(capacity) != int
            or not 1 <= capacity <= 8
            or not isinstance(channels, list)
            or len(channels) > capacity
        ):
            raise ValueError("Invalid channel capacity")
        seen = set()
        roles = set()
        for item in channels:
            if not isinstance(item, dict):
                raise ValueError("Invalid channel")
            n = item.get("channel")
            role = item.get("role")
            if (
                type(n) != int
                or not 1 <= n <= capacity
                or n in seen
                or not isinstance(role, str)
                or role in roles
                or type(item.get("active_low", False)) != bool
                or not isinstance(item.get("area", ""), str)
            ):
                raise ValueError("Invalid output assignment")
            seen.add(n)
            roles.add(role)
    if "soil" in s:
        soil = s["soil"]
        if (
            not isinstance(soil, list)
            or len(soil) != 2
            or any(
                v is not None and (not number(v) or not 0 <= v <= limit)
                for v, limit in zip(soil, (65535, 100))
            )
        ):
            raise ValueError("Invalid soil sample")
    equipment = s.get("equipment", {})
    if not isinstance(equipment, dict):
        raise ValueError("Invalid equipment status")
    for name, info in equipment.items():
        if (
            name not in s["outputs"]
            or not isinstance(info, dict)
            or info.get("command") is not s["outputs"][name]
            or type(info.get("fault")) != bool
            or not isinstance(info.get("reason"), str)
            or type(info.get("remaining")) != int
            or not 0 <= info["remaining"] <= 86400
        ):
            raise ValueError("Invalid equipment command")
    if any(k.startswith("output/") or k == "soil" for k in s["sensors"]):
        raise ValueError("Reserved sensor name")
    return s


def exchange(device, command=None, metrics=None):
    key = bytes.fromhex(device["secret"])
    nonce = secrets.token_hex(16)
    method, path, body = (
        ("GET", "/api/v1/status", b"")
        if command is None
        else ("POST", "/api/v1/hold", json.dumps(command, allow_nan=False).encode())
    )

    def sign(msg):
        return hmac.new(key, msg, hashlib.sha256).hexdigest()

    conn = http.client.HTTPConnection(address(device["host"]), timeout=5)
    try:
        conn.request(
            method,
            path,
            body,
            {
                "X-Garden-Nonce": nonce,
                "X-Garden-Signature": sign(
                    f"{method} {path}\n{nonce}\n".encode() + body
                ),
            },
        )
        res = conn.getresponse()
        data = res.read(4097)
        if (
            res.status != 200
            or len(data) > 4096
            or not hmac.compare_digest(
                sign(f"response\n{nonce}\n".encode() + data),
                res.getheader("X-Garden-Signature", ""),
            )
        ):
            raise ValueError("Device rejected request or signature mismatch")
        if metrics is not None:
            metrics["payload_bytes"] = len(data)
        return validate(json.loads(data))
    finally:
        conn.close()
