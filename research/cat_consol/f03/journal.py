"""Optional proof sidecar. No networking. Producer never waits for storage."""

import hashlib
import json
import queue
import threading
import time
from pathlib import Path


def pack(obj):
    return (
        json.dumps(obj, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()
        + b"\n"
    )


def sha(data):
    return hashlib.sha256(data).hexdigest()


def stamp():
    return [time.time_ns(), time.monotonic_ns()]


class Observer:
    """One producer per immutable segment. Call after legacy flush, outside its locks."""

    def __init__(self, folder, capacity=256, enabled=False, sink=None):
        if capacity < 1:
            raise ValueError("capacity")
        self.enabled = enabled
        self.root = Path(folder)
        self.queue = queue.Queue(capacity)
        self.total = self.written = self.lost = 0
        self.failure = None
        self.closed = False
        self.stop = threading.Event()
        self.sink = sink
        if enabled:
            self.thread = threading.Thread(target=self._consume, daemon=True)
            self.thread.start()

    def offer(self, raw, trace, published=None):
        if not self.enabled or self.closed:
            return False
        self.total += 1
        try:
            item = pack(
                dict(
                    line=self.total,
                    digest=sha(raw),
                    trace=trace,
                    published=published or stamp(),
                )
            )
            if len(item) > 32768:
                raise ValueError("oversize")
            self.queue.put_nowait(item)
            return True
        except Exception:
            self.lost += 1
            return False

    def _consume(self):
        try:
            with (self.root / "proof.ndjson").open("xb") as out:
                while not self.stop.is_set() or not self.queue.empty():
                    try:
                        item = self.queue.get(timeout=0.01)
                    except queue.Empty:
                        continue
                    if self.sink:
                        self.sink(item)
                    out.write(item)
                    out.flush()
                    self.written += 1
        except Exception as exc:
            self.failure = type(exc).__name__

    def close(self, timeout=2):
        if not self.enabled:
            return True
        self.closed = True
        self.stop.set()
        self.thread.join(timeout)
        if self.thread.is_alive():
            self.failure = "timeout"
            return False
        try:
            tmp = self.root / "seal.pending"
            with tmp.open("xb") as out:
                out.write(
                    pack(
                        dict(
                            total=self.total,
                            written=self.written,
                            lost=self.lost,
                            error=self.failure,
                        )
                    )
                )
            (self.root / "seal.json").hardlink_to(tmp)
            tmp.unlink()
        except OSError:
            return False
        return not self.failure and self.total == self.written and not self.lost


class Session:
    """Inputs are explicit. Every replacement creates a barrier, including REST."""

    def __init__(self, boot, session, catalog):
        self.boot, self.session = boot, session
        self.catalog = json.loads(pack(catalog))
        self.epoch = 0
        self.connected = False
        self.source = None
        self.regression = False
        self.version = None
        self.messages = self.changes = 0

    def replace(self, version):
        self.epoch += 1
        self.version = version
        self.source = None
        self.connected = False
        self.regression = False
        self.messages = self.changes = 0

    def applied(self, source_ms, previous, version, changed=True):
        self.messages += 1
        if (
            not self.epoch
            or self.version is None
            or previous != self.version
            or version <= previous
        ):
            self.connected = False
            self.version = None
            return False
        self.regression |= self.source is not None and source_ms < self.source
        self.source = max(source_ms, self.source or 0)
        self.version = version
        self.changes += int(changed)
        self.connected = True
        return True

    def snapshot(self, **fields):
        obj = dict(
            fields,
            boot=self.boot,
            session=self.session,
            epoch=self.epoch,
            catalog=sha(pack(self.catalog)),
            connected=self.connected,
            version=self.version,
            high=self.source,
            rollback=self.regression,
            messages=self.messages,
            changes=self.changes,
        )
        self.regression = False
        self.messages = self.changes = 0
        return obj
