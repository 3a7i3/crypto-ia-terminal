"""A12 (adapted, EX-MKT-I1-01): two strict formats, never guessed, never downgraded."""
import fcntl
import json

from observability.meo_observatory import source as src
from tests.meo_observatory.helpers import b03_doc, b03_row, hist_doc, hist_row


def test_historical_document_is_read_in_historical_mode_only():
    r = src.classify(hist_doc(10_000), src.HISTORICAL)
    assert r.state == "OK" and r.stats is None
    row = r.rows[("BTC", "okx")]
    assert row.kind == "ok" and row.identity() == (9_900, 9_870)
    assert src.classify(hist_doc(10_000), src.B03).state == "FORMAT_MISMATCH"


def test_b03_document_is_never_accepted_as_historical():
    assert src.classify(b03_doc(10_000), src.HISTORICAL).state == "FORMAT_MISMATCH"
    r = src.classify(b03_doc(10_000, seq=7), src.B03)
    assert r.state == "OK" and r.rows[("BTC", "okx")].identity() == ("a" * 32, 1, 7)


def test_invalid_b03_document_is_refused_not_downgraded():
    doc = json.loads(b03_doc(10_000))
    del doc["stats"]["okx"]
    raw = json.dumps(doc).encode()
    assert src.classify(raw, src.B03).state == "INVALID"
    assert src.classify(raw, src.HISTORICAL).state == "FORMAT_MISMATCH"
    doc = json.loads(b03_doc(10_000))
    doc["extra"] = 1
    assert src.classify(json.dumps(doc).encode(), src.B03).state == "INVALID"


def test_invalid_b03_row_keeps_the_document_b03():
    bad = b03_row("BTC", "okx", 9_900, 9_870)
    bad["book_ref"] = bad["book_ref"].replace('"okx"', '"gate"')       # identity of another venue
    r = src.classify(b03_doc(10_000, rows={("BTC", "okx"): bad}), src.B03)
    assert r.state == "OK" and r.rows[("BTC", "okx")].kind == "invalid"
    assert r.rows[("ETH", "okx")].kind == "ok"


def test_historical_row_shapes_are_strict():
    assert src.historical_row(hist_row(1, None)).kind == "ok"
    assert src.historical_row({"status": "NetworkError"}).kind == "not_ok"
    assert src.historical_row({"status": "bad name!"}).kind == "invalid"
    extra = dict(hist_row(1, 1), book_ref="x")
    assert src.historical_row(extra).kind == "invalid"
    assert src.historical_row(dict(hist_row(1, 1), received_ms=1.5)).kind == "invalid"
    r = src.historical_row(dict(hist_row(5, 1), exchange_ms="x"))
    assert r.kind == "ok" and r.source_valid is False and r.exchange_ms is None


def test_top_level_and_size_rules():
    assert src.classify(b"{", src.HISTORICAL).state == "INVALID"
    assert src.classify(b'{"published_ms":0,"assets":{}}', src.HISTORICAL).state == "INVALID"
    assert src.classify(b" " * (src.MAX_BYTES + 1), src.HISTORICAL).state == "OVERSIZE"
    doc = json.loads(hist_doc(10_000))
    doc["note"] = 1
    assert src.classify(json.dumps(doc).encode(), src.HISTORICAL).state == "INVALID"


def test_b03_lock_is_mandatory_and_historical_lock_is_not_claimed(tmp_path):
    path = tmp_path / "books.json"
    path.write_bytes(b03_doc(10_000))
    assert src.read(path, src.B03).state == "UNLOCKED"
    with open(path, "rb") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert src.read(path, src.B03).state == "OK"
    path.write_bytes(hist_doc(10_000))
    assert src.read(path, src.HISTORICAL).state == "OK"
    assert src.read(path, src.B03).state == "FORMAT_MISMATCH"
    assert src.read(tmp_path / "absent.json", src.HISTORICAL).state == "MISSING"
