"""MDL · Market Decision Lab (STRAT-01 S1) : banc hors ligne, journal chaîné, rejouable."""

from __future__ import annotations

import itertools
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
    assert set(REGISTRY) == {
        "S-ADV-1",
        "S-CTRL-0",
        "S-MOM-1",
        "S-MR-1",
        "S-VOL-1",
        "S-ADV-1M",
    }
    bench_files = [
        p
        for p in Path("research/decision_lab").rglob("*.py")
        if "collect" not in p.parts
    ]
    src = "\n".join(p.read_text() for p in bench_files)
    for forbidden in (
        "requests",
        "ccxt",
        "urllib",
        "socket",
        "create_order",
        "exchange_client",
    ):
        assert not re.search(rf"\b{forbidden}\b", src), forbidden
    # seule la comptabilité PAPER pure (sans fichier ni réseau) est réutilisée, jamais le runtime PAPER
    used = set(re.findall(r"paper_trading\.(\w+)", src))
    assert used <= {"ledger_events", "paper_portfolio_ledger"}, used
    # la collecte (lancée par l'opérateur) ne lit que les données de marché publiques Kraken et MEXC
    # (historique long, chantier 5), jamais d'ordre ni de clé
    collect = Path("research/decision_lab/collect/mdl_collect.py").read_text()
    assert re.findall(r"https://[^\"/]+", collect) == [
        "https://api.kraken.com",
        "https://api.mexc.com",
    ]
    assert "/api/v3/klines" in collect and "/api/v3/order" not in collect
    for forbidden in ("AddOrder", "API-Key", "private", "ccxt", "requests"):
        assert forbidden not in collect, forbidden


def test_collect_candles_keeps_only_closed_and_is_write_once(tmp_path):
    from research.decision_lab.collect import mdl_collect

    now = 1_765_000_000

    def fetch(url):
        minutes = int(url.rsplit("=", 1)[1])
        step = minutes * 60
        last_open = now - now % step  # bougie en cours : doit être exclue
        rows = [
            [last_open - k * step, "1", "1.1", "0.9", "1.05", "1.0", "2.5", 7]
            for k in range(30, -1, -1)
        ]
        return {"error": [], "result": {"XBTUSDT": rows, "last": last_open}}

    path = mdl_collect.cmd_candles(
        tmp_path, "XBTUSDT", "BTC/USDT", fetch=fetch, now_s=now
    )
    c = inputs.load_candles(path)
    assert c.source == "KRAKEN_PUBLIC_OHLC"
    for tf, rows in c.timeframes.items():
        assert (
            len(rows) == 30
            and rows[-1]["ts_ms"] // 1000 + inputs.TF_MS[tf] // 1000 <= now
        )
    with pytest.raises(RuntimeError, match="existe déjà"):
        mdl_collect.cmd_candles(tmp_path, "XBTUSDT", "BTC/USDT", fetch=fetch, now_s=now)
    with pytest.raises(RuntimeError, match="Kraken"):
        mdl_collect.parse_ohlc({"error": ["EGeneral:Too many requests"]}, 60, now)


def test_archive_states_write_once_and_sha_checked(tmp_path):
    from research.decision_lab.collect import mdl_collect

    root = _states(tmp_path, [T0, T0 + 300_000])
    dst = tmp_path / "archive"
    assert mdl_collect.cmd_archive(root, dst)["copied"] == 2
    assert mdl_collect.cmd_archive(root, dst) == {
        "copied": 0,
        "already": 2,
        "missing": 0,
        "sha_mismatch": 0,
    }
    from observability.meo_spot_overview import seal_state

    seal_state(
        root,
        {
            "received_ms": T0 + 600_000,
            "catalogue": {},
            "aligned": True,
            "source_errors": [],
            "coverage": {},
            "receipt_skew_ms": 1,
            "state": {},
            "rows": [],
        },
    )
    bad = max(root.glob("*/meo-market-state-*.json"))
    bad.write_text(bad.read_text() + " ")
    assert mdl_collect.cmd_archive(root, dst)["sha_mismatch"] == 1
    load = inputs.load_meo_states(dst)
    assert len(load.states) == 2 and not load.rejected


def test_report_describes_without_ranking(tmp_path):
    from research.decision_lab import report

    c = inputs.load_candles(_candles(tmp_path))
    lines = bench.run(c, [], [AdvisorBaseline(), NeverEnter()])
    rep = report.build(lines, c)
    assert (
        rep["schema"] == "decision-report/1"
        and rep["ranking"] == "NONE"
        and rep["fees"] == "NOT_INCLUDED"
    )
    assert rep["execution_authority"] is False and rep["n_cases"] == lines[0]["n_cases"]
    ctrl = rep["strategies"]["S-CTRL-0"]
    assert ctrl["entry_rate"] == 0 and ctrl["what_followed_entries"]["+1h"] == {
        "n": 0,
        "unknown": 0,
    }
    # au-delà de la fin des données : UNKNOWN, jamais 0
    assert rep["base_rate_all_cases_long_sign"]["+24h"]["unknown"] == 24
    adv = rep["strategies"]["S-ADV-1"]
    assert sum(adv["actions"].values()) == adv["n_cases"]
    assert rep["agreement"]["S-ADV-1|S-CTRL-0"]["cases"] == rep["n_cases"]
    assert report.build(lines, c) == rep  # déterministe
    (tmp_path / "other").mkdir()
    other = inputs.load_candles(_candles(tmp_path / "other", 150))
    with pytest.raises(ValueError, match="bougies"):
        report.build(lines, other)


def _trend_case(step, n1=96, n4=60, shock=0.0):
    """Série régulière (+step par bougie) ; shock = variation de la dernière bougie 1h."""

    def rows(n, tf_ms):
        out, p = [], 100.0
        for i in range(n):
            o, p = p, p * (1 + step)
            if tf_ms == H and i == n - 1:
                p = o * (1 + shock)
            out.append(
                {
                    "ts_ms": T0 + i * tf_ms,
                    "open": o,
                    "high": max(o, p) * 1.001,
                    "low": min(o, p) * 0.999,
                    "close": p,
                    "volume": 1.0,
                }
            )
        return out

    as_of = T0 + n1 * H
    return inputs.Case(
        "X@1",
        "BTC/USDT",
        as_of,
        {"1h": rows(n1, H), "4h": rows(n4, 4 * H)},
        {},
        "0" * 64,
        None,
        "UNKNOWN",
    )


def test_families_behave_as_named():
    from research.decision_lab.strategies import families as fam

    up, down = _trend_case(0.002), _trend_case(-0.002)
    assert fam.TrendFollowing().decide(up).action == "ENTER_LONG"
    assert fam.TrendFollowing().decide(down).action == "ENTER_SHORT"
    # retour à la moyenne : jamais contre la tendance 4h
    assert fam.MeanReversion().decide(down).action in ("NO_ENTRY",)
    crash_in_uptrend = _trend_case(0.002, shock=-0.08)
    assert fam.VolatilityBreakout().decide(crash_in_uptrend).action == "ENTER_SHORT"
    assert fam.VolatilityBreakout().decide(_trend_case(0.0)).reasons == (
        "INSIDE_24H_CHANNEL",
    )
    short = inputs.Case(
        "X@0", "X", 0, {"1h": up.mtf_candles["1h"][:10]}, {}, "0" * 64, None, "UNKNOWN"
    )
    for cls in (fam.TrendFollowing, fam.MeanReversion, fam.VolatilityBreakout):
        assert cls().decide(short).action == "ABSTAIN"


def test_meo_gated_baseline(tmp_path):
    from research.decision_lab.strategies import families as fam

    case = _trend_case(0.002)
    g = fam.AdvisorBaselineMeoGated()
    assert g.decide(case).reasons == ("MEO_CONTEXT_UNKNOWN",)
    st = inputs.SealedState(0, "f", "0" * 64, {"aligned": True, "source_errors": []})
    ok = inputs.Case(
        case.case_id,
        case.symbol,
        case.as_of_ms,
        case.mtf_candles,
        {},
        "0" * 64,
        st,
        "VERIFIED",
    )
    d, base = g.decide(ok), AdvisorBaseline().decide(ok)
    assert (
        d.action == base.action
        and d.reasons[0] == "MEO_CONTEXT_OK"
        and d.score == base.score
    )
    bad = inputs.SealedState(
        0, "f", "0" * 64, {"aligned": True, "source_errors": ["mexc"]}
    )
    err = inputs.Case(
        case.case_id,
        case.symbol,
        case.as_of_ms,
        case.mtf_candles,
        {},
        "0" * 64,
        bad,
        "VERIFIED",
    )
    assert g.decide(err).reasons == ("MEO_SOURCE_ERRORS",)


def test_capital_simulation_uses_ppl_authority_and_limits(tmp_path):
    from research.decision_lab import capital

    c = inputs.load_candles(_candles(tmp_path, 400))
    lines = bench.run(
        c, [], [REGISTRY[s]() for s in ("S-ADV-1", "S-CTRL-0", "S-MOM-1", "S-VOL-1")]
    )
    res = capital.simulate(lines, c, capital.CapitalConfig())
    rep = res["report"]
    assert rep["schema"] == "capital-report/1" and rep["execution_authority"] is False
    assert rep["portfolios"]["S-CTRL-0"]["closed_trades"] == 0
    assert rep["portfolios"]["S-CTRL-0"]["roi_pct"] == 0.0
    assert (
        capital.simulate(lines, c, capital.CapitalConfig())["report"] == rep
    )  # déterministe
    # chaque trade remonte à une ligne signée du journal de décisions
    shas = {line["entry_sha256"] for line in lines[1:]}
    assert res["trades"] and all(
        t["decision_entry_sha256"] in shas for t in res["trades"]
    )
    tight = capital.simulate(lines, c, capital.CapitalConfig(max_open=1))["report"][
        "portfolios"
    ]["ALL"]
    assert tight["still_open"] <= 1


def test_capital_stop_wins_when_both_touched_and_daily_limit():
    from research.decision_lab import capital

    cfg = capital.CapitalConfig(daily_loss_limit_pct=0.0001)
    pf = capital.Portfolio("T", cfg, "x")
    rows = [
        {
            "ts_ms": T0 + i * H,
            "open": 100,
            "high": 101,
            "low": 99,
            "close": 100,
            "volume": 1,
        }
        for i in range(30)
    ]
    line = {
        "decision": {"action": "ENTER_LONG"},
        "strategy": {"id": "S"},
        "entry_sha256": "a" * 64,
        "case": {"case_id": "c1", "symbol": "BTC/USDT"},
    }
    as_of = T0 + 30 * H
    pf.try_open(line, rows, as_of)
    assert len(pf.open) == 1
    p = next(iter(pf.open.values()))
    both = {
        "ts_ms": as_of,
        "open": 100,
        "high": p["tp"] + 1,
        "low": p["sl"] - 1,
        "close": 100,
        "volume": 1,
    }
    pf.manage(both, as_of + H)
    assert pf.trades[-1]["exit_reason"] == "STOP" and pf.trades[-1]["pnl"] < 0
    pf.try_open(dict(line, entry_sha256="b" * 64), rows, as_of + H)
    assert pf.refused == {"DAILY_LOSS_LIMIT": 1}
    assert pf.summary(100.0)["realized_pnl_ppl"] == round(pf.realized, 2)


def test_adaptive_risk_stays_inside_human_bounds_and_shrinks_after_losses(tmp_path):
    from research.decision_lab import capital

    c = inputs.load_candles(_candles(tmp_path, 400))
    lines = bench.run(c, [], [REGISTRY[s]() for s in ("S-ADV-1", "S-MOM-1", "S-VOL-1")])
    cfg = capital.CapitalConfig(risk_mode="ADAPTIVE")
    res = capital.simulate(lines, c, cfg)
    risks = [t["risk_pct"] for t in res["trades"]]
    assert risks and all(cfg.risk_floor_pct <= r <= cfg.risk_ceiling_pct for r in risks)
    assert all(t["risk_factors"] for t in res["trades"])
    fixed = capital.simulate(lines, c, capital.CapitalConfig())
    assert all(
        t["risk_pct"] == 0.005 and t["risk_factors"] == {} for t in fixed["trades"]
    )
    pf = capital.Portfolio("T", cfg, "x")
    rows = [
        {
            "ts_ms": T0 + i * H,
            "open": 100,
            "high": 101,
            "low": 99,
            "close": 100,
            "volume": 1,
        }
        for i in range(60)
    ]
    base, _ = pf.risk_for("S", rows, 10_000.0)
    pf.trades = [{"strategy": "S", "pnl": -1.0, "r_multiple": -1.0}] * 5
    after, f = pf.risk_for("S", rows, 10_000.0)
    assert after < base and f["f_streak"] == 0.5 and f["f_edge"] == 0.5
    assert (
        pf.risk_for("S", rows, 1_000.0)[0] == cfg.risk_floor_pct
    )  # gros drawdown : plancher, jamais 0


# --- PILOTE-01 P1 : décision → ordre PAPER -------------------------------------------------------


class _Always:
    def __init__(self, sid, action):
        self.id, self.version, self.action = sid, "1", action

    def manifest(self):
        return {"id": self.id, "version": self.version}

    def decide(self, case):
        from research.decision_lab.strategies.base import Decision

        return Decision(action=self.action, score=None, reasons=("test",))


def _read_orders(root):
    return [
        json.loads(x) for x in (root / "orders.jsonl").read_text().splitlines() if x
    ]


def test_paper_tick_turns_decisions_into_buy_and_sell_orders(tmp_path, monkeypatch):
    from research.decision_lab import bench as bench_mod
    from research.decision_lab import paper

    monkeypatch.setattr(
        bench_mod,
        "_strategies",
        lambda ids: [
            _Always("T-LONG", "ENTER_LONG"),
            _Always("T-SHORT", "ENTER_SHORT"),
        ],
    )
    full = inputs.load_candles(_candles(tmp_path, n_1h=200))
    root = tmp_path / "paper"
    eng = paper.PaperEngine(root)

    def upto(n):
        tfs = {
            tf: [r for r in rows if r["ts_ms"] < T0 + n * H]
            for tf, rows in full.timeframes.items()
        }
        import dataclasses

        return dataclasses.replace(full, timeframes=tfs)

    r1 = eng.tick(upto(120))
    assert r1["cases"] == 1
    assert len(r1["state"]["candles_1h"]) == 48
    # mode LIMIT par défaut : la décision pose un ordre limite en attente (capital réservé), pas de position
    sides = sorted((o["side"], o["intent"], o["position_side"]) for o in r1["orders"])
    assert sides == [("BUY", "PLACE", "LONG"), ("SELL", "PLACE", "SHORT")]
    assert len(r1["state"]["pending_orders"]) == 2 and not r1["state"]["positions"]
    assert r1["state"]["capital"]["reserved_orders"] > 0
    assert eng.tick(upto(120))["cases"] == 0
    # ticks suivants : chaque ordre est rempli, déplacé ou retiré avec un motif ; puis positions fermées
    intents = set()
    for n in range(121, 190):
        r = paper.PaperEngine(root).tick(upto(n))
        intents |= {(o["intent"], o.get("reason")) for o in r["orders"]}
    assert ("FILL", None) in intents
    assert any(i == "OPEN" for i, _ in intents) and any(
        i == "CLOSE" for i, _ in intents
    )
    r3 = r
    closes = [o for o in _read_orders(root) if o["intent"] == "CLOSE"]
    assert {(o["position_side"], o["side"]) for o in closes} <= {
        ("LONG", "SELL"),
        ("SHORT", "BUY"),
    }
    assert r3["state"]["closed_trades"]
    assert paper.verify(root) == []
    # falsification du ledger détectée
    lines = (root / "decisions.jsonl").read_text().splitlines()
    lines[3] = lines[3].replace("ENTER_LONG", "NO_ENTRY")
    (root / "decisions.jsonl").write_text("\n".join(lines) + "\n")
    assert paper.verify(root)


def test_pilote_state_route_serves_published_paper_state(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from observability.operator_api import app as api_app

    client = TestClient(api_app.app)
    monkeypatch.setattr(api_app, "PILOTE_STATE_PATH", tmp_path / "pilote-state.json")
    assert client.get("/api/operator/v1/pilote/state").status_code == 503
    doc = {
        "schema": "pilote-state/1",
        "nature": "PAPER",
        "execution_authority": False,
        "capital": {},
    }
    (tmp_path / "pilote-state.json").write_text(json.dumps(doc))
    r = client.get("/api/operator/v1/pilote/state")
    assert r.status_code == 200 and r.json() == doc
    (tmp_path / "pilote-state.json").write_text(
        json.dumps(dict(doc, execution_authority=True))
    )
    assert client.get("/api/operator/v1/pilote/state").status_code == 503
    assert client.post("/api/operator/v1/pilote/state").status_code == 405


def test_pyramiding_adds_only_when_winning_and_raises_group_stop():
    from research.decision_lab.capital import CapitalConfig, Portfolio

    cfg = CapitalConfig(pyramiding=True)
    book = Portfolio("T", cfg, "x", epoch="E")
    rows = [
        {"ts_ms": i * H, "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0}
        for i in range(30)
    ]

    def line(n):
        return {
            "decision": {"action": "ENTER_LONG"},
            "strategy": {"id": "S-MOM-1"},
            "entry_sha256": f"{n:064d}",
            "case": {"case_id": f"c{n}", "symbol": "BTC/USDT"},
        }

    book.try_open(line(1), rows, 30 * H)
    assert len(book.open) == 1
    base = next(iter(book.open.values()))
    book.try_open(line(2), rows, 31 * H)  # pas encore en gain
    assert book.refused == {"ADD_NOT_IN_PROFIT": 1} and len(book.open) == 1
    up = [*rows[:-1], dict(rows[-1], close=base["entry"] + 1.1 * base["stop_dist"])]
    book.try_open(line(3), up, 32 * H)
    adds = [p for p in book.open.values() if p["add_no"] == 1]
    assert len(adds) == 1 and adds[0]["risk_pct"] == pytest.approx(
        base["risk_pct"] * 0.5
    )
    assert all(p["sl"] >= base["entry"] for p in book.open.values())
    book.try_open(line(4), up, 33 * H)
    book.try_open(line(5), up, 34 * H)
    assert len(book.open) == 3 and book.refused.get("MAX_ADDS_REACHED") == 1
    from paper_trading.paper_portfolio_ledger import project

    assert len(project(book.events).open_positions) == 3


def test_limit_order_review_moves_then_cancels_with_reason():
    from research.decision_lab.capital import CapitalConfig, Portfolio

    cfg = CapitalConfig(entry_mode="LIMIT")
    book = Portfolio("T", cfg, "x", epoch="E")
    rows = [
        {"ts_ms": i * H, "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0}
        for i in range(30)
    ]
    line = {
        "decision": {"action": "ENTER_LONG"},
        "strategy": {"id": "S-MOM-1"},
        "entry_sha256": "1" * 64,
        "case": {"case_id": "c", "symbol": "BTC/USDT"},
    }
    book.try_open(line, rows, 30 * H)
    ((oid, o),) = book.pending.items()
    assert (
        o["limit"] < 100.0 and book.reserved() > 0 and book.cash == cfg.initial_capital
    )
    book.review_pending({"S-MOM-1": "ENTER_LONG"}, 100.0, 31 * H, "VERIFIED")
    assert (
        book.pending[oid]["reprices"] == 1
        and book.pending[oid]["limit"] > o["limit"] - 1e-9
    )
    book.review_pending({"S-MOM-1": "ENTER_LONG"}, 100.0, 32 * H, "UNKNOWN")
    assert not book.pending and book.cancelled[-1]["reason"] == "MEO_ANOMALY"
    book.try_open(line, rows, 33 * H)
    book.review_pending({"S-MOM-1": "NO_ENTRY"}, 100.0, 34 * H, "VERIFIED")
    assert book.cancelled[-1]["reason"] == "SIGNAL_INVALID"
    book.try_open(line, rows, 35 * H)
    ((oid, _),) = book.pending.items()
    book.fill_pending(dict(rows[0], low=90.0), 36 * H)
    assert not book.pending and len(book.open) == 1
    (p,) = book.open.values()
    assert p["entry_fee"] == p["principal"] * cfg.maker_fee_rate
    assert [x["intent"] for x in book.order_log].count("FILL") == 1


def test_limit_order_chasing_price_is_cancelled_when_edge_erodes():
    from research.decision_lab.capital import CapitalConfig, Portfolio

    book = Portfolio("T", CapitalConfig(entry_mode="LIMIT"), "x", epoch="E")
    rows = [
        {"ts_ms": i * H, "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0}
        for i in range(30)
    ]
    line = {
        "decision": {"action": "ENTER_LONG"},
        "strategy": {"id": "S-VOL-1"},
        "entry_sha256": "2" * 64,
        "case": {"case_id": "c", "symbol": "BTC/USDT"},
    }
    book.try_open(line, rows, 30 * H)
    book.review_pending({"S-VOL-1": "ENTER_LONG"}, 106.0, 31 * H, None)
    assert not book.pending and book.cancelled[-1]["reason"] == "LOW_EDGE"


# --- MDL-PAPER-03 : multi-actif, capital commun ---------------------------------------------------


def test_paper_multi_asset_shares_capital_and_caps_per_asset(tmp_path, monkeypatch):
    import dataclasses

    from research.decision_lab import bench as bench_mod
    from research.decision_lab import paper

    monkeypatch.setattr(
        bench_mod,
        "_strategies",
        lambda ids: [
            _Always("T-LONG", "ENTER_LONG"),
            _Always("T-SHORT", "ENTER_SHORT"),
            _Always("T-LONG2", "ENTER_LONG"),
        ],
    )
    btc = inputs.load_candles(_candles(tmp_path, n_1h=200))
    syms = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "ADA/USDT", "XRP/USDT"]
    full = [dataclasses.replace(btc, symbol=s) for s in syms]

    def upto(n):
        return [
            dataclasses.replace(
                c,
                timeframes={
                    tf: [r for r in rows if r["ts_ms"] < T0 + n * H]
                    for tf, rows in c.timeframes.items()
                },
            )
            for c in full
        ]

    root = tmp_path / "p3"
    r = paper.PaperEngine(root, multi=True).tick(upto(120))
    st = r["state"]
    assert st["paper_epoch_id"] == "MDL-PAPER-04" and r["cases"] == 5
    assert st["equity_curve"] == [[st["as_of_ms"], st["capital"]["equity"]]]
    # Simulate a book produced by the older one-mark-per-asset loop.
    saved = json.loads((root / "book.json").read_text())
    saved["book"]["equity_curve"].insert(0, [st["as_of_ms"], 1.0])
    (root / "book.json").write_text(json.dumps(saved))
    assert st["universe"] == sorted(syms)
    per = {}
    for o in st["pending_orders"]:
        per[o["symbol"]] = per.get(o["symbol"], 0) + 1
    assert max(per.values()) <= 2 and len(st["pending_orders"]) <= 8
    assert st["refused_entries"].get("MAX_PER_ASSET_REACHED") or st[
        "refused_entries"
    ].get("MAX_OPEN_REACHED")
    risk = sum(o["principal"] for o in st["pending_orders"])
    assert risk <= st["capital"]["initial"]
    for n in range(121, 170):
        r = paper.PaperEngine(root, multi=True).tick(upto(n))
    st = r["state"]
    curve = st["equity_curve"]
    assert len(curve) == len({t for t, _ in curve}) == 50
    assert curve[0][1] == 10_000 and curve[-1][1] == st["capital"]["equity"]
    assert all(p["symbol"] in syms for p in st["positions"])
    assert all(t["symbol"] in syms for t in st["closed_trades"])
    assert st["marks"] and set(st["marks"]) == set(syms)
    assert paper.verify(root) == []


def test_universe_pairs_from_meo_overview(tmp_path):
    from research.decision_lab.collect import mdl_collect as mc

    ov = {
        "received_ms": 1,
        "rows": [
            {"pair": "BTC/USDT", "gap_bp": 1.0},
            {"pair": "DOGE/USDT", "gap_bp": -2.0},
            {"pair": "ETH/USDC", "gap_bp": 0.5},
            {"pair": "SOL/USDT"},
        ],
    }
    assert mc.universe_pairs(ov) == ["BTC/USDT", "DOGE/USDT"]
    assert mc.kraken_pair("BTC/USDT") == "XBTUSDT"
    assert mc.kraken_pair("DOGE/USDT") == "XDGUSDT"
    p = tmp_path / "overview.json"
    p.write_text(json.dumps(ov))
    now = (T0 + 300 * H) // 1000

    def fetch(url):
        if "XDG" in url:
            raise RuntimeError("boom")
        m = int(url.rsplit("=", 1)[1])
        return {
            "error": [],
            "result": {
                "X": [
                    [T0 // 1000 + i * m * 60, "1", "2", "0.5", "1.5", "1.2", "3", 4]
                    for i in range(3)
                ],
                "last": 0,
            },
        }

    man = mc.cmd_universe(p, tmp_path / "u", fetch=fetch, now_s=now, pause_s=0)
    assert list(man["files"]) == ["BTC/USDT"] and "DOGE/USDT" in man["failed"]


def test_paper_cli_prints_limit_orders_without_trade_id(tmp_path, monkeypatch, capsys):
    """Régression 2026-12-08 : un ordre PLACE (limite) n'a pas de trade_id ; la CLI plantait à l'affichage."""
    from research.decision_lab import bench as bench_mod
    from research.decision_lab import paper

    monkeypatch.setattr(
        bench_mod,
        "_strategies",
        lambda ids: [
            _Always("T-LONG", "ENTER_LONG"),
            _Always("T-SHORT", "ENTER_SHORT"),
        ],
    )
    path = _candles(tmp_path, n_1h=150)
    monkeypatch.setattr(
        paper, "_now_ms", lambda: T0 + 150 * H + 60_000
    )  # bougies fraîches
    rc = paper.main(
        ["tick", "--multi", "--root", str(tmp_path / "p"), "--candles", str(path)]
    )
    out = capsys.readouterr().out
    assert rc == 0 and "TICK-OK" in out and "PAPER-ORDER BTC/USDT BUY PLACE" in out


def test_guards_refuse_stale_assets_and_daily_equity_loss(tmp_path, monkeypatch):
    """Chantier 2 : un actif aux bougies périmées n'ouvre rien ; la perte du jour inclut le latent."""
    import dataclasses

    from research.decision_lab import bench as bench_mod
    from research.decision_lab import paper
    from research.decision_lab.capital import CapitalConfig, Portfolio

    monkeypatch.setattr(
        bench_mod, "_strategies", lambda ids: [_Always("T-LONG", "ENTER_LONG")]
    )
    btc = inputs.load_candles(_candles(tmp_path, n_1h=150))
    old = dataclasses.replace(
        btc,
        symbol="OLD/USDT",
        timeframes={tf: rows[:-6] for tf, rows in btc.timeframes.items()},
    )
    now = T0 + 150 * H + 60_000
    r = paper.PaperEngine(tmp_path / "g", multi=True).tick([btc, old], now_ms=now)
    g = r["state"]["guards"]
    assert set(g["stale_data"]["stale_symbols"]) == {"OLD/USDT"}
    assert g["stale_data"]["refused"] == 1
    assert {o["symbol"] for o in r["state"]["pending_orders"]} == {"BTC/USDT"}
    assert g["daily_loss"]["day_start_equity"] == 10_000
    # perte latente du jour au-delà de la limite → plus d'entrée
    pf = Portfolio("X", CapitalConfig(daily_equity_guard=True), "t")
    pf.note_day(T0, 10_000.0)
    pf.cash = 9_700.0
    assert pf.day_loss_pct(T0 // 86_400_000, 1.0) == 0.03


def test_guard_fields_can_be_added_to_a_running_epoch(tmp_path, monkeypatch):
    """Une epoch créée sans garde-fou se recharge avec : ajout seulement, aucun autre paramètre."""
    import json as _json

    from research.decision_lab import bench as bench_mod
    from research.decision_lab import paper

    monkeypatch.setattr(
        bench_mod, "_strategies", lambda ids: [_Always("T-LONG", "ENTER_LONG")]
    )
    c = inputs.load_candles(_candles(tmp_path, n_1h=150))
    root = tmp_path / "e"
    paper.PaperEngine(root, multi=True).tick([c])
    book = _json.loads((root / "book.json").read_text())
    for k in paper.GUARD_FIELDS:
        del book["config"][k]
    (root / "book.json").write_text(_json.dumps(book))
    paper.PaperEngine(root, multi=True).tick([c])  # ne lève pas
    book["config"]["max_open"] = 99
    (root / "book.json").write_text(_json.dumps(book))
    import pytest

    with pytest.raises(ValueError):
        paper.PaperEngine(root, multi=True).tick([c])


def test_realistic_execution_trade_through_gap_and_volume_cap():
    """Chantier 3 : limite traversée, gap à l'ouverture, remplissage partiel selon le volume."""
    from research.decision_lab.capital import CapitalConfig, Portfolio

    cfg = CapitalConfig(
        entry_mode="LIMIT", fill_through_bp=1.0, gap_fills=True, max_volume_share=0.05
    )

    def order(pf, limit, principal=1000.0):
        o = {
            "order_id": "O1",
            "dir": 1,
            "limit": limit,
            "principal": principal,
            "fee_rate": 0.0025,
            "sl": limit * 0.98,
            "tp": limit * 1.04,
            "placed_ms": 0,
            "reprices": 0,
            "strategy": "S",
            "symbol": "X/USDT",
            "decision_id": "d",
            "case_id": "c",
            "risk_pct": 0.005,
            "risk_factors": {},
            "risk_usd": 50.0,
            "stop_dist": limit * 0.02,
            "group": None,
            "add_no": 0,
        }
        pf.pending["O1"] = o

    c = {"open": 100.5, "high": 101, "low": 100.0, "close": 100.6, "volume": 1e6}
    pf = Portfolio("A", cfg, "t")
    order(pf, 100.0)
    pf.fill_pending(c, H, "X/USDT")  # touché sans traverser : pas de remplissage
    assert pf.pending and not pf.open
    pf.fill_pending(
        dict(c, open=99.0, low=98.9), 2 * H, "X/USDT"
    )  # gap : ouverture meilleure
    assert not pf.pending and next(iter(pf.open.values()))["entry"] == 99.0
    pf2 = Portfolio("B", cfg, "t")
    order(pf2, 100.0)
    pf2.fill_pending(
        dict(c, low=99.0, volume=100), H, "X/USDT"
    )  # 5 % de 100×100,6 ≈ 503
    p = next(iter(pf2.open.values()))
    assert (
        abs(p["principal"] - 0.05 * 100 * 100.6) < 1
        and pf2.refused["PARTIAL_FILL"] == 1
    )
    # stop sauté par un gap : sortie à l'ouverture, pas au stop
    tid = next(iter(pf2.open))
    pf2.manage(dict(c, open=90.0, high=91, low=89, close=90), 3 * H, "X/USDT")
    assert pf2.trades[-1]["exit"] < 90.0 and tid not in pf2.open


def test_correlation_cap_and_liquidity_filter(tmp_path, monkeypatch):
    """Chantier 4 : 5 actifs identiques (corrélation 1) → au plus 2 exposés dans le même sens ;
    un actif au volume 24 h insuffisant n'ouvre rien."""
    import dataclasses

    from research.decision_lab import bench as bench_mod
    from research.decision_lab import paper

    monkeypatch.setattr(
        bench_mod, "_strategies", lambda ids: [_Always("T-LONG", "ENTER_LONG")]
    )
    base = inputs.load_candles(_candles(tmp_path, n_1h=150))
    syms = ["A/USDT", "B/USDT", "C/USDT", "D/USDT"]
    series = [dataclasses.replace(base, symbol=s) for s in syms]
    thin = dataclasses.replace(
        base,
        symbol="THIN/USDT",
        timeframes={
            tf: [dict(r, volume=0.001) for r in rows]
            for tf, rows in base.timeframes.items()
        },
    )
    r = paper.PaperEngine(tmp_path / "c", multi=True).tick(series + [thin])
    st = r["state"]
    longs = {o["symbol"] for o in st["pending_orders"]}
    assert len(longs) == 2 and "THIN/USDT" not in longs
    d = st["guards"]["diversification"]
    assert d["refused_correlation"] == 2 and d["refused_liquidity"] == 1
    assert d["illiquid_symbols"] == ["THIN/USDT"]
    assert paper._corr([0.01, -0.01] * 5, [0.01, -0.01] * 5) is None  # < 24 h : inconnu


def test_mexc_history_pages_forward_by_ranges_and_keeps_closed_candles(tmp_path):
    from research.decision_lab.collect import mdl_collect as mc

    now = (T0 + 3000 * H) // 1000
    calls = []

    def fetch(url):  # comme MEXC : au plus 500 bougies dans [startTime, endTime]
        calls.append(url)
        q = dict(x.split("=") for x in url.split("?")[1].split("&"))
        step = {"60m": H, "4h": 4 * H, "1d": 24 * H}[q["interval"]]
        a, b = int(q["startTime"]), int(q["endTime"])
        first = -(-a // step) * step
        return [
            [t, "1", "2", "0.5", "1.5", "3", t + step - 1, "4.5"]
            for t in range(first, b + 1, step)
        ][:500]

    tfs = mc.mexc_history("BTC/USDT", 100, fetch, now_s=now, pause_s=0)
    one = tfs["1h"]
    assert (
        len(one) == 100 * 24 and one[-1]["ts_ms"] + H <= now * 1000
    )  # bougie ouverte écartée
    assert all(b["ts_ms"] - a["ts_ms"] == H for a, b in itertools.pairwise(one))
    assert len(tfs["1d"]) == 100 and any("symbol=BTCUSDT" in u for u in calls)


def test_walkforward_windows_are_independent_and_report_stability(
    tmp_path, monkeypatch
):
    from research.decision_lab import bench as bench_mod
    from research.decision_lab import walkforward as wf

    monkeypatch.setattr(
        bench_mod, "_strategies", lambda ids: [_Always("T-LONG", "ENTER_LONG")]
    )
    monkeypatch.setattr(wf, "_strategies", bench_mod._strategies)
    path = _candles(tmp_path, n_1h=24 * 20)
    body = wf.report([path, tmp_path / "absent.json"], window_days=4, step_days=4)
    pr = body["pairs"][0]
    ws = pr["strategies"]["T-LONG"]["windows"]
    assert len(ws) >= 3 and all(w["end_ms"] - w["start_ms"] == 4 * wf.DAY for w in ws)
    st = pr["strategies"]["T-LONG"]["stability"]
    assert st["n_windows"] == len(ws) and 0 <= st["positive_share"] <= 1
    assert (
        st["trades"] > 0
    )  # régression : les ordres limite doivent se remplir dans la simulation
    assert str(tmp_path / "absent.json") in body["rejected_inputs"]
    assert body["execution_authority"] is False and body["report_sha256"]


def test_factory_roster_benches_only_on_evidence_and_pilote_obeys(
    tmp_path, monkeypatch
):
    """Chantier 6 : BENCHED seulement avec assez de preuves ; UNKNOWN reste autorisé ; le Pilote applique."""
    import json as _json

    from research.decision_lab import bench as bench_mod
    from research.decision_lab import factory, paper

    good = {
        "n_windows": 5,
        "trades": 12,
        "positive_share": 0.8,
        "median_roi_pct": 0.4,
        "worst_drawdown_pct": 1.0,
    }
    bad = dict(good, positive_share=0.2, median_roi_pct=-0.5)
    thin = {"n_windows": 1, "trades": 1}
    wf = {
        "schema": "walkforward-report/1",
        "report_sha256": "x",
        "pairs": [
            {
                "symbol": "BTC/USDT",
                "strategies": {
                    "T-LONG": {"stability": bad},
                    "T-SHORT": {"stability": good},
                    "T-X": {"stability": thin},
                    "ALL": {"stability": good},
                },
            }
        ],
    }
    roster = factory.build_roster(wf)
    st = {k: v["status"] for k, v in roster["pairs"]["BTC/USDT"].items()}
    assert st == {"T-LONG": "BENCHED", "T-SHORT": "ACTIVE", "T-X": "UNKNOWN"}
    path = tmp_path / "roster.json"
    path.write_text(_json.dumps(roster))
    assert factory.load_roster(path)["roster_sha256"] == roster["roster_sha256"]
    roster_bad = dict(roster, rules={"min_windows": 0})
    (tmp_path / "bad.json").write_text(_json.dumps(roster_bad))
    import pytest

    with pytest.raises(ValueError):
        factory.load_roster(tmp_path / "bad.json")
    monkeypatch.setattr(
        bench_mod,
        "_strategies",
        lambda ids: [
            _Always("T-LONG", "ENTER_LONG"),
            _Always("T-SHORT", "ENTER_SHORT"),
        ],
    )
    c = inputs.load_candles(_candles(tmp_path, n_1h=150))
    r = paper.PaperEngine(tmp_path / "p", multi=True).tick([c], roster=roster)
    s = r["state"]
    assert {o["strategy"] for o in s["pending_orders"]} == {"T-SHORT"}
    assert s["refused_entries"]["STRATEGY_BENCHED"] == 1
    assert s["roster"]["benched"] == [["BTC/USDT", "T-LONG"]]


def test_cli_picks_roster_from_epoch_root(tmp_path, monkeypatch, capsys):
    import json as _json

    from research.decision_lab import bench as bench_mod
    from research.decision_lab import factory, paper

    monkeypatch.setattr(
        bench_mod, "_strategies", lambda ids: [_Always("T-LONG", "ENTER_LONG")]
    )
    good = {
        "n_windows": 5,
        "trades": 12,
        "positive_share": 0.1,
        "median_roi_pct": -1.0,
        "worst_drawdown_pct": 1.0,
    }
    roster = factory.build_roster(
        {
            "schema": "walkforward-report/1",
            "pairs": [
                {"symbol": "BTC/USDT", "strategies": {"T-LONG": {"stability": good}}}
            ],
        }
    )
    root = tmp_path / "r"
    root.mkdir()
    (root / "roster.json").write_text(_json.dumps(roster))
    monkeypatch.setattr(paper, "_now_ms", lambda: T0 + 150 * H + 60_000)
    path = _candles(tmp_path, n_1h=150)
    assert (
        paper.main(["tick", "--multi", "--root", str(root), "--candles", str(path)])
        == 0
    )
    st = _json.loads((root / "pilote-state.json").read_text())
    assert (
        st["roster"]["benched"] == [["BTC/USDT", "T-LONG"]] and not st["pending_orders"]
    )


# --- Audit sécurité des données 2026-12-10 ---------------------------------------------------------------


def _tick_until(tmp_path, monkeypatch, until):
    """Ticks horaires jusqu'à ce que until(state) soit vrai ; renvoie (racine, dernier résultat, upto)."""
    import dataclasses

    from research.decision_lab import bench as bench_mod
    from research.decision_lab import paper

    monkeypatch.setattr(
        bench_mod,
        "_strategies",
        lambda ids: [_Always("T-LONG", "ENTER_LONG"), _Always("T-SHORT", "ENTER_SHORT")],
    )
    full = inputs.load_candles(_candles(tmp_path, n_1h=200))
    root = tmp_path / "paper"

    def upto(n):
        tfs = {
            tf: [r for r in rows if r["ts_ms"] < T0 + n * H]
            for tf, rows in full.timeframes.items()
        }
        return dataclasses.replace(full, timeframes=tfs)

    for n in range(120, 190):
        r = paper.PaperEngine(root, code_sha="c" * 40).tick(upto(n))
        if until(r["state"]):
            return root, r, upto
    raise AssertionError("condition jamais atteinte")


def test_decisions_carry_code_and_roster_provenance_and_orders_carry_risk(
    tmp_path, monkeypatch
):
    from research.decision_lab import paper

    root, _, _ = _tick_until(
        tmp_path, monkeypatch, lambda st: bool(st["closed_trades"])
    )
    lines = [json.loads(x) for x in (root / "decisions.jsonl").read_text().splitlines()]
    assert all(
        x["provenance"] == {"code_sha": "c" * 40, "roster_sha256": None}
        for x in lines[1:]
    )
    assert paper.verify(root) == []
    orders = _read_orders(root)
    place = [o for o in orders if o["intent"] == "PLACE"]
    assert place
    for o in place:
        side = 1 if o["position_side"] == "LONG" else -1
        assert (o["stop"] - o["price"]) * side < 0 < (o["target"] - o["price"]) * side
        assert o["estimated_loss_usd"] > 0 and o["risk_usd"] > 0
    # ouverture remplie à la limite (mode LIMIT) : même étiquette que la ligne FILL
    assert {o["fill"] for o in orders if o["intent"] == "OPEN"} == {"SIMULATED_LIMIT"}
    for opening in (o for o in orders if o["intent"] == "OPEN"):
        assert any(o["intent"] == "FILL" and o["order_id"] == opening["source_order_id"]
                   and o["decision_id"] == opening["decision_id"] for o in orders)



def test_estimated_loss_matches_a_real_stop_exit():
    from research.decision_lab.capital import CapitalConfig, Portfolio

    cfg = CapitalConfig(entry_mode="LIMIT")
    book = Portfolio("T", cfg, "x", epoch="E")
    for d in (1, -1):
        o = {"dir": d, "limit": 100.0, "sl": 100.0 - d * 2.0, "principal": 1000.0,
             "fee_rate": cfg.maker_fee_rate}
        est = book.estimated_loss(o)
        tid = f"T{d}"
        book.open[tid] = {"dir": d, "entry": 100.0, "principal": 1000.0,
                          "entry_fee": 1000.0 * cfg.maker_fee_rate, "decision_id": "x",
                          "opened_ms": 0, "strategy": "S", "symbol": "X", "sl": o["sl"], "tp": 110.0,
                          "case_id": "c", "risk_pct": 0.01, "risk_factors": {}, "risk_usd": 10.0}
        before = book.realized
        book._close(tid, o["sl"], "STOP", H)
        assert abs((before - book.realized) - est) < 1e-9


def test_close_note_freezes_superseded_epoch_without_touching_its_ledger(
    tmp_path, monkeypatch
):
    import hashlib

    from research.decision_lab import paper

    root, r, _ = _tick_until(tmp_path, monkeypatch, lambda st: bool(st["positions"]))
    files = ("decisions.jsonl", "ledger.jsonl", "orders.jsonl", "book.json")
    before = {n: hashlib.sha256((root / n).read_bytes()).hexdigest() for n in files}
    assert paper.main(["close-note", "--root", str(root), "--superseded-by", "MDL-PAPER-99"]) == 0
    note = json.loads((root / "epoch-close.json").read_text())
    assert note["schema"] == "paper-epoch-close/1" and note["superseded_by"] == "MDL-PAPER-99"
    assert note["result_status"] == "UNRESOLVED"
    assert len(note["open_positions"]) == len(r["state"]["positions"])
    assert {p["status"] for p in note["open_positions"]} == {"UNRESOLVED"}
    assert note["files_sha256"] == before and note["verify_problems"] == []
    body = {k: v for k, v in note.items() if k != "close_sha256"}
    from research.decision_lab.canonical import encode, sha256

    assert sha256(encode(body)) == note["close_sha256"]
    # write-once, registres intacts
    raw = (root / "epoch-close.json").read_bytes()
    assert paper.close_note(root, "AUTRE") == note
    assert (root / "epoch-close.json").read_bytes() == raw
    assert {n: hashlib.sha256((root / n).read_bytes()).hexdigest() for n in files} == before


def test_tick_archives_each_roster_it_reads(tmp_path, monkeypatch):
    import json as _json

    from research.decision_lab import bench as bench_mod
    from research.decision_lab import factory, paper

    monkeypatch.setattr(
        bench_mod, "_strategies", lambda ids: [_Always("T-LONG", "ENTER_LONG")]
    )
    roster = factory.build_roster(
        {"schema": "walkforward-report/1",
         "pairs": [{"symbol": "BTC/USDT", "strategies": {"T-LONG": {"stability": {
             "n_windows": 5, "trades": 12, "positive_share": 0.9, "median_roi_pct": 1.0,
             "worst_drawdown_pct": 1.0}}}}]}
    )
    root = tmp_path / "r"
    root.mkdir()
    (root / "roster.json").write_text(_json.dumps(roster))
    monkeypatch.setattr(paper, "_now_ms", lambda: T0 + 150 * H + 60_000)
    path = _candles(tmp_path, n_1h=150)
    assert paper.main(["tick", "--multi", "--root", str(root), "--candles", str(path),
                       "--code-sha", "d" * 40]) == 0
    sha = roster["roster_sha256"]
    archived = root / "rosters" / f"{sha}.json"
    assert archived.read_bytes() == (root / "roster.json").read_bytes()
    last = _json.loads((root / "decisions.jsonl").read_text().splitlines()[-1])
    assert last["provenance"] == {"code_sha": "d" * 40, "roster_sha256": sha}


def test_tick_loads_only_useful_states_with_identical_decisions(tmp_path, monkeypatch):
    """L'archive MEO entière dépassait la mémoire du tick (oom-kill du 2026-12-25) : lire moins, décider pareil."""
    from research.decision_lab import paper

    doc = json.loads(_candles(tmp_path, 130).read_text())
    ends = [r["ts_ms"] + H for r in doc["timeframes"]["1h"]]
    states = _states(
        tmp_path,
        # Bornes comprises : 0, 5 et 10 minutes d'âge servent, 15 minutes est périmé.
        [e - 300_000 - age for e in ends[95:] for age in (0, 300_000, 600_000, 900_000)]
        + [ends[100] - 300_000 + 1_500_000],
    )
    monkeypatch.setattr(paper, "_now_ms", lambda: ends[-1])
    loads = []
    real = inputs.load_meo_states
    monkeypatch.setattr(
        inputs,
        "load_meo_states",
        lambda *a: loads.append(real(*a)) or loads[-1],
    )

    def run(name):
        root = tmp_path / name
        monkeypatch.setenv("OBS_LOG_ROOT", str(root / "logs"))
        loads.clear()
        # Le troisième passage rattrape 20 heures manquées, un second actif arrive au dernier.
        for n in (100, 101, 121, 122):
            files = []
            for sym in ("BTC/USDT", "ETH/USDT")[: 2 if n == 122 else 1]:
                cut = dict(doc, symbol=sym, timeframes=dict(doc["timeframes"]))
                cut["timeframes"]["1h"] = doc["timeframes"]["1h"][:n]
                f = tmp_path / f"{name[:4]}-{n}-{sym[:3]}.json"
                f.write_text(json.dumps(cut))
                files.append(str(f))
            assert (
                paper.main(
                    ["tick", "--multi", "--root", str(root), "--meo-states"]
                    + [str(states), "--candles", *files]
                )
                == 0
            )
        assert paper.verify(root) == []
        files = ("decisions.jsonl", "ledger.jsonl", "orders.jsonl", "book.json")
        written = {f: (root / f).read_bytes() for f in files if (root / f).exists()}
        return written, [len(x.states) for x in loads]

    light, n_light = run("light/MDL-PAPER-05")
    monkeypatch.setattr(paper, "states_since", lambda *a: None)
    full, n_full = run("full/MDL-PAPER-05")
    assert light == full
    # L'identité publiée est celle du dossier de l'epoch, pas une constante du code.
    assert json.loads(light["decisions.jsonl"].splitlines()[0])["label"] == "MDL-PAPER-05"
    decisions = [json.loads(x) for x in light["decisions.jsonl"].splitlines()[1:]]
    assert b"VERIFIED" in light["decisions.jsonl"] and len(decisions) > 22
    assert max(n_light) < min(n_full) and n_light[-1] < n_light[0]
