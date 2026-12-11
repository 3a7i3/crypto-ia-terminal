import json

import pytest

from observability.operator_api.paper_order_history import read_history

EPOCH = "MDL-PAPER-04"


def lifecycle(order, trade, decision, source=False):
    def event(intent, oid, ts, **extra):
        return dict(paper_epoch_id=EPOCH, execution_authority=False, intent=intent,
                    order_id=oid, ts_ms=ts, decision_id=decision, **extra)
    origin = {"source_order_id": order} if source else {}
    return [event("PLACE", order, 10, principal=2004.12),
            event("FILL", order, 20, principal=149.69),
            event("OPEN", trade + "/open", 20, trade_id=trade, principal=149.69, **origin),
            event("CLOSE", trade + "/close", 30, trade_id=trade)]


def save(root, events, epoch=EPOCH):
    path = root / epoch / "orders.jsonl"
    path.parent.mkdir(exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in events))


def test_two_link_orders(tmp_path):
    a = lifecycle("PILOTE-O2", "PILOTE-1", "decision-a")
    b = lifecycle("PILOTE-O3", "PILOTE-2", "decision-b")
    save(tmp_path, a + b)
    for expected in (a, b):
        result = read_history(tmp_path, EPOCH, "trade", expected[-1]["trade_id"])
        assert result["events"] == expected
        assert result["origin"] == "legacy_unique"


def test_shared_decision_with_and_without_explicit_origin(tmp_path):
    for explicit in (True, False):
        a = lifecycle("O1", "T1", "shared", explicit)
        b = lifecycle("O2", "T2", "shared", explicit)
        save(tmp_path, a + b)
        for expected in (a, b):
            result = read_history(tmp_path, EPOCH, "trade", expected[-1]["trade_id"])
            assert result["events"] == (expected if explicit else expected[2:])
            assert result["origin"] == ("direct" if explicit else "unknown")


def test_old_ltc_after_fifty_events(tmp_path):
    ltc = lifecycle("PILOTE-O6", "PILOTE-3", "ltc")
    save(tmp_path, ltc + [dict(ltc[0], order_id=f"O{i}", decision_id=f"d{i}") for i in range(75)])
    result = read_history(tmp_path, EPOCH, "trade", "PILOTE-3")
    assert result["events"] == ltc
    assert [r["principal"] for r in result["events"][:2]] == [2004.12, 149.69]


def test_sessions_missing_and_incomplete_history(tmp_path):
    a = lifecycle("O1", "T1", "a")
    b = lifecycle("O2", "T1", "b")
    save(tmp_path, a[2:])
    save(tmp_path, [dict(e, paper_epoch_id="MDL-PAPER-03") for e in b], "MDL-PAPER-03")
    current = read_history(tmp_path, EPOCH, "trade", "T1")
    assert current["events"] == a[2:] and current["origin"] == "unknown"
    assert read_history(tmp_path, "MDL-PAPER-03", "trade", "T1")["events"][0]["order_id"] == "O2"
    with pytest.raises(FileNotFoundError):
        read_history(tmp_path, "MDL-PAPER-05", "trade", "T1")


def test_published_copy_survives_partial_write_and_replacement(tmp_path):
    from research.decision_lab.paper import publish_orders

    events = lifecycle("PILOTE-O6", "PILOTE-3", "ltc")
    save(tmp_path, events[:3])
    source = tmp_path / EPOCH / "orders.jsonl"
    published = tmp_path / "public" / "history"
    copy = published / EPOCH / "orders.jsonl"
    publish_orders(source, published, EPOCH)
    previous = copy.read_bytes()
    assert copy.stat().st_mode & 0o222 == 0
    source.write_bytes(previous + b'{"intent":')
    with pytest.raises(ValueError):
        publish_orders(source, published, EPOCH)
    assert copy.read_bytes() == previous
    with copy.open("rb") as reader:
        save(tmp_path, events)
        publish_orders(source, published, EPOCH)
        assert reader.read() == previous
    source.unlink()
    assert read_history(published, EPOCH, "trade", "PILOTE-3")["events"] == events
