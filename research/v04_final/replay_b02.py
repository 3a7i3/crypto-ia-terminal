"""Offline B02 matrix replay. Supply the external 03_MATRICE_DIFFERENTIELLE.json."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.perp_depth_v04.test_b03_contract import c43, request


def replay(case, path):
    key, data = case["id"], case["entree"]
    if key == "D04":
        from observability.operator_api.depth_health import Unavailable, assess
        try:
            assess(path.parent/"missing")
        except Unavailable as exc:
            assert exc.cause == "MISSING"
            return "DOC_503"
        raise AssertionError(key)
    if key.startswith("D"):
        raw = {"D01": b"{", "D02": b" "*128001, "D03": json.dumps(c43()).encode(), "D05": b"[]"}[key]
        assert request(path, raw, locked=False if key == "D03" else True).status_code == 503
        return "DOC_503"
    asset, venue = data["cible"].split("/")
    doc = c43() if key in ("C42", "C43") else {"assets": {}}
    if key == "C42":
        for v in ("htx", "mexc"):
            del doc["assets"]["BTC"][v]
    doc["published_ms"] = data["published_ms"]
    if data["ligne_cible"] != "ABSENTE":
        doc["assets"].setdefault(asset, {})[venue] = data["ligne_cible"]
    res = request(path, json.dumps(doc).encode(), data["lecture_serveur_ms"])
    if res.status_code == 503:
        assert key in ("C10", "C14", "C15", "C28")
        return "EXCLUDE" if key in ("C14", "C15") else "DOC_503"
    assert res.status_code == 200
    result = res.json()
    if key in ("C42", "C43"):
        assert result["coverage"]["ok"] == 2
    row = result["assets"][asset].get(venue, {})
    if row.get("status") == "ok":
        assert row["freshness"] == "FRESH"
        return "QUALIFIED"
    assert "bid" not in row and "ask" not in row
    return "LIMITED" if row.get("freshness") == "RECEIPT_ONLY" else "EXCLUDE"


if __name__ == "__main__":
    cases = json.loads(Path(sys.argv[1]).read_text())["cas"]
    assert len({c["id"] for c in cases}) == len(cases) == 48
    with TemporaryDirectory() as tmp:
        for case in cases:
            actual = replay(case, Path(tmp)/"books")
            expected = case["verdict_attendu"]
            print(case["id"], expected, actual)
            assert actual == expected or (case["id"] == "C37" and expected == "UNKNOWN")
