"""Resolve one PAPER order against a fixed prefix of its session order journal."""

import json
import re
from pathlib import Path


def read_history(root: Path, epoch: str, kind: str, identifier: str) -> dict:
    if not re.fullmatch(r"MDL-PAPER-[0-9]+", epoch) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", identifier):
        raise KeyError("invalid identifier")
    if kind not in {"trade", "order"}:
        raise KeyError("invalid kind")
    path = root / epoch / "orders.jsonl"
    if path.resolve() != root.resolve() / epoch / "orders.jsonl":
        raise ValueError("unexpected journal path")
    with path.open("rb") as stream:
        end = stream.seek(0, 2)

        def rows():
            stream.seek(0)
            while stream.tell() < end:
                line = stream.readline(min(end - stream.tell(), 131073))
                if len(line) > 131072 or not line.endswith(b"\n"):
                    raise ValueError("incomplete record")
                row = json.loads(line)
                if not isinstance(row, dict) or row.get("paper_epoch_id") != epoch or row.get("execution_authority") is not False:
                    raise ValueError("invalid session record")
                yield row

        if kind == "order":
            events = [r for r in rows() if r.get("order_id") == identifier]
            status = "direct"
        else:
            direct = [r for r in rows() if r.get("trade_id") == identifier]
            opens = [r for r in direct if r["intent"] == "OPEN"]
            opening = opens[0] if len(opens) == 1 else {}
            decision = opening.get("decision_id")
            source = opening.get("source_order_id")
            related = [r for r in rows() if decision and r.get("decision_id") == decision]
            candidates = {r["order_id"] for r in related if not r.get("trade_id")}
            trades = {r["trade_id"] for r in related if r.get("trade_id")}
            status = "unknown"
            fill_matches = any(
                r["intent"] == "FILL" and r["ts_ms"] == opening.get("ts_ms")
                and all(r.get(key) == opening.get(key) for key in ("symbol", "price", "principal"))
                for r in related
            )
            if source:
                status = "direct"
            elif fill_matches and len(candidates) == 1 and trades == {identifier} and any(r["intent"] == "PLACE" for r in related):
                source = next(iter(candidates))
                status = "legacy_unique"
            events = [r for r in related if source and r.get("order_id") == source and not r.get("trade_id")] + direct
        if not events:
            raise KeyError("absent")
        return {"epoch": epoch, "id": identifier, "kind": kind, "origin": status,
                "events": sorted(events, key=lambda r: r["ts_ms"])}
