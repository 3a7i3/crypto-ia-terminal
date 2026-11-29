"""Passive, scope-bound history and immutable revision lookup."""

from __future__ import annotations

import base64
import hmac
import secrets
from typing import TYPE_CHECKING

from .contracts import Refusal, canonical, choice, digest, fields, index, object_bytes
from .registry import Scope
from .storage import ReadBudget

if TYPE_CHECKING:
    from .executor import Executor

HISTORY_SCHEMA = "cat.moc.history/0.1"


class History:
    def __init__(self, executor: Executor):
        self.executor = executor
        self._cursor_key = secrets.token_bytes(32)

    def _cursor(self, value: dict) -> str:
        body = canonical(value)
        sig = hmac.digest(self._cursor_key, body, "sha256")
        return base64.urlsafe_b64encode(sig + body).decode("ascii").rstrip("=")

    def _decode(self, cursor: str) -> dict:
        try:
            if not isinstance(cursor, str) or len(cursor) > 2048:
                raise ValueError()
            raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
            sig, body = raw[:32], raw[32:]
            if not hmac.compare_digest(sig, hmac.digest(self._cursor_key, body, "sha256")):
                raise ValueError()
            return object_bytes(body, 1024, category="INVALID_CURSOR")
        except (ValueError, TypeError, Refusal):
            raise Refusal("INVALID_CURSOR", "TOKEN") from None

    def page(self, scope: Scope, collection: str, *, family: bool = False, limit: int = 20,
             cursor: str | None = None) -> dict:
        queue = self.executor._queue(scope)
        choice(collection, ("REPORTS", "INVOCATIONS"))
        if type(limit) is not int or not 1 <= limit <= 100 or type(family) is not bool:
            raise Refusal("INPUT_REFUSED", "PAGE_LIMIT_OR_FAMILY")
        wanted = {**scope.as_dict(), "agent_id": None if family else scope.agent_id}
        context = {"scope": wanted, "collection": collection}
        after, pinned = 0, None
        if cursor is not None:
            stored = fields(self._decode(cursor), "scope collection head after")
            if any(stored[key] != value for key, value in context.items()):
                raise Refusal("INVALID_CURSOR", "SCOPE")
            pinned, after = index(stored["head"]), index(stored["after"])
        if collection == "REPORTS":
            journal = self.executor.publishers[scope.partition]
            records = journal.verified_records(ReadBudget(self.executor.limits.read_bytes))
            head = len(records) if pinned is None else pinned
            if not after <= head <= len(records):
                raise Refusal("INVALID_CURSOR", "HEAD")
            items = []
            for record in records[after:head]:
                item = record.entry
                found = item["scope"]
                if found["instrument_id"] == scope.instrument_id and (family or scope.agent_id == found["agent_id"]):
                    report = item["report"]
                    items.append({"seq": item["seq"], "status": item["status"],
                                  "instrument_id": found["instrument_id"], "agent_id": found["agent_id"],
                                  "logical_id": report["logical_id"], "revision_id": report["revision_id"],
                                  "quality": report["quality"]["state"],
                                  "completeness": report["completeness"]["state"],
                                  "type": report["type"]})
                    if len(items) > limit:
                        break
        else:
            current = queue.head()
            head = current if pinned is None else pinned
            if not after <= head <= current:
                raise Refusal("INVALID_CURSOR", "HEAD")
            items = queue.events(scope, head, after, limit + 1, family=family)
            items = [{**item, "seq": str(item["seq"]), "utc_ns": str(item["utc_ns"]),
                      "mono_ns": str(item["mono_ns"])} for item in items]
        token = None
        if len(items) > limit:
            items = items[:limit]
            token = self._cursor({**context, "head": str(head), "after": items[-1]["seq"]})
        return {"schema_version": HISTORY_SCHEMA, **context, "head": str(head),
                "state": "AVAILABLE" if items else "EMPTY", "items": items, "next_cursor": token}

    def report(self, scope: Scope, revision: str) -> bytes | None:
        self.executor._queue(scope)
        digest(revision)
        journal = self.executor.publishers[scope.partition]
        for record in journal.verified_records(ReadBudget(self.executor.limits.read_bytes)):
            if record.entry["scope"] == scope.as_dict() and record.entry["report"]["revision_id"] == revision:
                return canonical(record.entry["report"])
        return None
