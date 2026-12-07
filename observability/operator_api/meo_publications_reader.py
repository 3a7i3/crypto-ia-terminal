"""Read the MEO-BTC-01 publication feed (one explicitly configured file). GET-only presentation.

No exchange access, no capture, no calculation, no writer. Unset path => NOT_CONFIGURED; a read
failure is a typed error, never an empty feed. The publications are served as published; their
full validation is the frontend's (lib/meoPublication.ts), this reader checks the envelope.
"""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import stat

FEED_SCHEMA = "cat.meo.publication-feed/0.1"
# 0.1 = first real slice (2026-12-06 13:02Z), kept as published; 0.2 = one publication per observer.
PUBLICATION_SCHEMAS = ("cat.meo.expert-publication/0.1", "cat.meo.expert-publication/0.2")
FEED_KEYS = {"schema", "generated_at", "evidence_kind", "retention_days", "originals"}
MAX_BYTES = 4_000_000
MAX_ORIGINALS = 400
MAX_ORIGINAL_BYTES = 256 * 1024


@dataclass(frozen=True)
class MeoFeedReadResult:
    ok: bool
    snapshot: dict | None = None
    error_code: str | None = None


def _strict(raw):
    def pairs(items):
        out = {}
        for k, v in items:
            if k in out:
                raise ValueError("duplicate field")
            out[k] = v
        return out

    def constant(_):
        raise ValueError("nonfinite")

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)


def check_feed(doc):
    if not isinstance(doc, dict) or set(doc) != FEED_KEYS or doc["schema"] != FEED_SCHEMA:
        raise ValueError("FEED_ENVELOPE")
    if doc["evidence_kind"] not in ("HISTORICAL", "SYNTHETIC") or not isinstance(doc["generated_at"], str):
        raise ValueError("FEED_EVIDENCE_KIND")
    if not isinstance(doc["retention_days"], int) or isinstance(doc["retention_days"], bool):
        raise ValueError("FEED_RETENTION")
    originals = doc["originals"]
    if not isinstance(originals, list) or len(originals) > MAX_ORIGINALS:
        raise ValueError("FEED_ORIGINALS")
    for raw in originals:
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_ORIGINAL_BYTES:
            raise ValueError("FEED_ORIGINAL_SIZE")
        pub = _strict(raw)
        if not isinstance(pub, dict) or pub.get("schema_version") not in PUBLICATION_SCHEMAS:
            raise ValueError("FEED_PUBLICATION_SCHEMA")
        if pub.get("nature") != ("FICTIVE" if doc["evidence_kind"] == "SYNTHETIC" else "REAL"):
            raise ValueError("FEED_NATURE_MISMATCH")


class MeoPublicationsReader:
    def __init__(self, path=None):
        configured = os.getenv("OPERATOR_MEO_PUBLICATIONS_PATH") if path is None else path
        self.path = Path(configured) if configured else None

    def read(self):
        def failure(code):
            return MeoFeedReadResult(False, error_code="MEO_PUBLICATIONS_" + code)

        if self.path is None:
            return failure("NOT_CONFIGURED")
        if any(p.is_symlink() for p in (self.path, *self.path.parents)):
            return failure("INVALID_PATH")
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return failure("MISSING")
        except OSError:
            return failure("UNREADABLE")
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode):
                os.close(fd)
                return failure("INVALID_PATH")
            if before.st_size > MAX_BYTES:
                os.close(fd)
                return failure("TOO_LARGE")
            with os.fdopen(fd, "rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
                after = os.fstat(stream.fileno())
            fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
            if any(getattr(before, k) != getattr(after, k) for k in fields):
                return failure("CHANGED_DURING_READ")
            if len(raw) > MAX_BYTES:
                return failure("TOO_LARGE")
            doc = _strict(raw.decode("utf-8"))
        except (OSError, UnicodeError):
            return failure("UNREADABLE")
        except (ValueError, RecursionError):
            return failure("MALFORMED_JSON")
        try:
            check_feed(doc)
        except (ValueError, RecursionError, UnicodeError):
            return failure("INVALID_SCHEMA")
        return MeoFeedReadResult(True, doc)
