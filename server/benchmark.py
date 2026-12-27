"""Read-only host benchmark. Never print the pairing key or challenge."""

import argparse
import csv
import sys
import time
from getpass import getpass

from .device import TRANSPORT_ERRORS, address, exchange


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("host", type=address)
    p.add_argument("--count", type=int, default=1000)
    p.add_argument("--interval", type=float, default=15)
    args = p.parse_args()
    if args.count < 1 or not 1 <= args.interval <= 3600:
        p.error("Use at least one request and an interval from 1 to 3600 seconds")
    secret = getpass("Device key: ")
    if len(secret) != 64 or len(bytes.fromhex(secret)) != 32:
        p.error("Expected 64 hex characters")
    out = csv.writer(sys.stdout)
    out.writerow(
        [
            "unix_time",
            "request",
            "elapsed_ms",
            "free_bytes",
            "sampled_low_bytes",
            "inside_age_s",
            "payload_bytes",
            "boot_free",
            "boot_allocated",
            "request_low",
            "max_control_gap_ms",
            "idle_after_gc",
            "error",
        ]
    )
    errors = 0
    for index in range(args.count):
        start = time.monotonic()
        try:
            metrics = {}
            state = exchange({"host": args.host, "secret": secret}, metrics=metrics)
            extra = state.get("bench", [""] * 5)
            if (
                not isinstance(extra, list)
                or len(extra) != 5
                or any(type(v) != int and v != "" for v in extra)
            ):
                raise ValueError("Invalid diagnostics")
            age = state["sensors"].get("inside")
            fields = [
                state["free"],
                state["low"],
                age[1] if age else "",
                metrics["payload_bytes"],
                *extra,
                "",
            ]
        except TRANSPORT_ERRORS as exc:
            errors += 1
            fields = [""] * 9 + [type(exc).__name__]
        elapsed = time.monotonic() - start
        out.writerow([int(time.time()), index + 1, round(elapsed * 1000), *fields])
        sys.stdout.flush()
        if index + 1 < args.count:
            time.sleep(max(0, args.interval - elapsed))
    return int(errors > 0)


if __name__ == "__main__":
    sys.exit(main())
