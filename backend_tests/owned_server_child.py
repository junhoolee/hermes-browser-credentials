"""Test-only owned fake OS boundary. Runs the EXISTING server.main, no new listener.

No live AX, capture, auth, networking settings, secret IPC or credential storage.
"""
import hashlib
import os
import sys
import time

from browser_credentials import server

PNG = b"\x89PNG\r\n\x1a\nowned-pre-input-fixture"
instances = []
storage_calls = []


class OwnedDelivery:
    def __init__(self, descriptor):
        self.mode = descriptor.get("fixture_result", "input_delivered")
        self.consumes = self.writes = self.presses = self.clears = self.closes = 0
        self.child_pid = os.getpid()

    def preview_metadata(self):
        return {"app_name": "Owned test app", "preview_id": "owned-preview",
                "preview_sha256": hashlib.sha256(PNG).hexdigest(), "preview_path": "api/native-preview"}

    def preview_bytes(self):
        return PNG

    def preflight(self):
        return True

    def consume(self, password, confirmation, *, deadline, authorized):
        assert time.monotonic() < deadline and authorized() is True
        assert self.child_pid == os.getpid()
        assert password == "synthetic-native-canary"
        assert confirmation["human_confirmed"] is True
        assert confirmation["preview_sha256"] == hashlib.sha256(PNG).hexdigest()
        self.consumes += 1
        if self.mode != "denied":
            self.writes += 1
            self.presses += 1
            self.clears += self.mode == "input_delivered"
        if self.mode == "exception":
            raise RuntimeError(password)  # must not appear in parent stderr/HTTP/audit
        return {"status": self.mode, "provenance": "human_confirmed_window", "ignored": password}

    def close(self):
        self.closes += 1


def factory(descriptor, *, requester, request_id, clock):
    assert requester["session_key"] == "owned-session"
    assert type(request_id) is str and request_id
    assert descriptor["renderer"]["window"] == "owned-window"
    item = OwnedDelivery(descriptor)
    instances.append(item)
    return item


def forbid_storage(*args, **kwargs):
    storage_calls.append(True)
    raise AssertionError("storage dispatch forbidden")


if __name__ == "__main__":
    server.run_storage = forbid_storage
    rc = server.main(native_factory=factory)
    # A parent test only succeeds after all owned fake OS writes and handles are accounted for.
    valid = not storage_calls and all(d.consumes <= 1 and d.closes == 1 for d in instances)
    valid = valid and all(d.writes == d.presses and (d.mode != "input_delivered" or d.writes == d.clears)
                          for d in instances)
    sys.exit(rc if valid else 71)
