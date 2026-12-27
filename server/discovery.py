"""Short lived, untrusted pairing suggestions. Never contact a sender automatically."""

import re
import socket
import threading
import time

from .device import address


class Listener:
    def __init__(self):
        self.entries = {}
        self.lock = threading.Lock()

    def receive(self, msg, host):
        match = re.fullmatch(rb"AutoGarden 1 ([0-9a-f]{8,64})", msg)
        if not match:
            return
        try:
            host = address(host)
        except ValueError:
            return
        key = match[1].decode()
        with self.lock:
            if len(self.entries) >= 32 and key not in self.entries:
                del self.entries[next(iter(self.entries))]
            self.entries[key] = (host, time.monotonic())

    def recent(self):
        with self.lock:
            return [
                {"board": k, "host": v[0]}
                for k, v in self.entries.items()
                if time.monotonic() - v[1] < 150
            ]

    def run(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(("0.0.0.0", 9818))
            while True:
                msg, peer = sock.recvfrom(128)
                self.receive(msg, peer[0])
