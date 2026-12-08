"""MDL · Market Decision Lab (STRAT-01 S1) : banc hors ligne, journal chaîné, rejouable."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from research.decision_lab import bench, inputs, journal
from research.decision_lab.canonical import encode
from research.decision_lab.strategies import REGISTRY, AdvisorBaseline, NeverEnter

H = 3_600_000
T0 = 1_764_547_200_000  # 2025-12-01T00:00Z


def _series(n, tf_ms, drift):
    rows, price = [], 90_000.0
    for i in range(n):
        o = price
        price = price * (1 + drift * math.sin(i / 7.0) + 0.0015 * math.sin(i / 2.3))
        c = price
        rows.append(
            {
                "ts_ms": T0 + i * tf_ms,
                "open": round(o, 2),
                "high": round(max(o, c) * 1.002, 2),
                "low": round(min(o, c) * 0.998, 2),
                "close": round(c, 2),
                "volume": 10 + (i % 5),
            }
        )
    return rows


def _candles(tmp_path, n_1h=200):
    doc = {
        "schema": "decision-lab-candles/1",
        "symbol": "BTC/USDT",
        "source": "SYNTHETIC",
        "provenance": "tests/test_decision_lab.py",
        "timeframes": {
            "1h": _series(n_1h, H, 0.006),
            "4h": _series(n_1h // 4, 4 * H, 0.012),
            "1d": _series(max(1, n_1h // 24), 24 * H, 0.02),
        },
    }
    path = tmp_path / "candles.json"
    path.write_text(json.dumps(doc))
    return path


def _states(tmp_path, buckets):
    from observability.meo_spot_overview import seal_state

    root = tmp_path / "states"
    root.mkdir()
    for b in buckets:
        seal_state(
            root,
            {
                "received_ms": b + 1_000,
                "catalogue": {},
                "aligned": True,
                "source_errors": [],
                "coverage": {},
                "receipt_skew_ms": 10,
                "state": {"level": "CALME", "sentence": "Marché calme."},
                "rows": [],
            },
        )
    return root


def test_load_candles_rejects_bad_inputs(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"schema": "x"}))
    with pytest.raises(inputs.InputError):
        inputs.load_candles(p)
    rows = _series(3, H, 0.0)
    rows[2]["ts_ms"] = rows[0]["ts_ms"]
    p.write_text(
        json.dumps(
            {
                "schema": "decision-lab-candles/1",
                "symbol": "X",
                "timeframes": {"1h": rows},
            }
        )
    )
    with pytest.raises(inputs.InputError, match="chronologiques"):
        inputs.load_candles(p)


def test_cases_never_see_unclosed_candles(tmp_path):
    c = inputs.load_candles(_candles(tmp_path))
    cases = inputs.build_cases(c)
    assert len(cases) == 200 - 96 + 1
    for case in cases:
        assert len(case.mtf_candles["1h"]) == 96
        for tf, rows in case.mtf_candles.items():
            assert rows and len(rows) <= inputs.ADVISOR_WINDOWS[tf]
            assert all(r["ts_ms"] + inputs.TF_MS[tf] <= case.as_of_ms for r in rows)
        # la bougie 4h qui contient as_of n'est pas close : jamais vue
        nxt = [
            r
            for r in c.timeframes["4h"]
            if r["ts_ms"] < case.as_of_ms < r["ts_ms"] + 4 * H
        ]
        assert not nxt or nxt[0] not in case.mtf_candles["4h"]


def test_meo_state_verified_stale_and_tampered(tmp_path):
    c = inputs.load_candles(_candles(tmp_path))
    first_as_of = inputs.build_cases(c)[0].as_of_ms
    root = _states(
        tmp_path,
        [first_as_of - 300_000, first_as_of - 600_000, first_as_of + H - 300_000],
    )
    tampered = min(root.glob("*/meo-market-state-*.json"))
    tampered.write_text(tampered.read_text().replace("CALME", "AGITE"))
    load = inputs.load_meo_states(root)
    assert list(load.rejected.values()) == ["SHA_MISMATCH"]
    cases = inputs.build_cases(c, load.states)
    assert (
        cases[0].meo_status == "VERIFIED"
        and cases[0].meo.bucket_start_ms == first_as_of - 300_000
    )
    assert cases[1].meo_status == "VERIFIED"  # état de as_of+1h-5min
    assert cases[2].meo_status == "UNKNOWN"  # plus vieux que 10 min : jamais réutilisé
    assert cases[-1].meo is None


def test_journal_chain_replay_and_tamper(tmp_path):
    c = inputs.load_candles(_candles(tmp_path))
    strategies = [AdvisorBaseline(), NeverEnter()]
    lines = bench.run(c, [], strategies)
    assert (
        lines[0]["schema"] == "decision-run/1"
        and lines[0]["execution_authority"] is False
    )
    assert len(lines) == 1 + 2 * lines[0]["n_cases"]
    assert journal.verify_chain(lines) == []
    assert encode(bench.run(c, [], [AdvisorBaseline(), NeverEnter()])) == encode(lines)
    assert all(line["execution_authority"] is False for line in lines[1:])
    assert {line["strategy"]["id"] for line in lines[1:]} == {"S-ADV-1", "S-CTRL-0"}
    forged = [dict(line) for line in lines]
    forged[5] = dict(
        forged[5], decision=dict(forged[5]["decision"], action="ENTER_LONG")
    )
    assert journal.verify_chain(forged)
    assert journal.verify_chain(lines[:3] + lines[4:])


def test_baseline_reproduces_live_signal_engine(tmp_path):
    from quant_hedge_ai.agents.execution.live_signal_engine import LiveSignalEngine
    from quant_hedge_ai.agents.intelligence.feature_engineer import FeatureEngineer

    c = inputs.load_candles(_candles(tmp_path))
    strat, engine = AdvisorBaseline(), LiveSignalEngine()
    assert (
        strat.params()["min_score"] == engine.min_score == 70
        and strat.params()["strategy"] == {}
    )
    for case in inputs.build_cases(c)[::10]:
        d = strat.decide(case)
        r = engine.evaluate(
            case.symbol,
            case.mtf_candles,
            features=FeatureEngineer().extract_features(case.mtf_candles["1h"]),
            memory_sharpe=None,
        )
        assert d.score == r.score and d.details["signal"] == r.signal
        entered = d.action in ("ENTER_LONG", "ENTER_SHORT")
        assert entered == (r.actionable and r.score >= 70)


def test_baseline_abstains_without_history():
    case = inputs.Case("X@0", "X", 0, {"1h": []}, {}, "0" * 64, None, "UNKNOWN")
    d = AdvisorBaseline().decide(case)
    assert d.action == "ABSTAIN" and d.reasons == ("INSUFFICIENT_1H_HISTORY",)


def test_cli_run_then_verify(tmp_path, capsys):
    cp = _candles(tmp_path)
    out = tmp_path / "out"
    assert (
        bench.main(["run", "--candles", str(cp), "--out", str(out), "--label", "test"])
        == 0
    )
    assert (
        bench.main(
            ["verify", "--journal", str(out / "journal.jsonl"), "--candles", str(cp)]
        )
        == 0
    )
    assert "VERIFY-OK" in capsys.readouterr().out
    text = (
        (out / "journal.jsonl").read_text().replace('"label":"test"', '"label":"autre"')
    )
    (out / "journal.jsonl").write_text(text)
    assert (
        bench.main(
            ["verify", "--journal", str(out / "journal.jsonl"), "--candles", str(cp)]
        )
        == 1
    )


def test_registry_and_isolation():
    assert set(REGISTRY) == {"S-ADV-1", "S-CTRL-0"}
    src = "\n".join(p.read_text() for p in Path("research/decision_lab").rglob("*.py"))
    for forbidden in (
        "requests",
        "ccxt",
        "urllib",
        "socket",
        "paper_trading",
        "create_order",
        "exchange_client",
    ):
        assert not re.search(rf"\b{forbidden}\b", src), forbidden
