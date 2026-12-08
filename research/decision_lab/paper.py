"""PILOTE-01 P1 — moteur PAPER vivant MDL-PAPER-01 : décision → capital → ordre PAPER (achat / vente).

Un « tick » par bougie 1h close :
  1. bougies figées (decision-lab-candles/1) + états MEO scellés → cas de décision (inputs.build_cases) ;
  2. chaque stratégie décide → ligne decision-journal/1 chaînée (decisions.jsonl, ligne 0 = manifeste) ;
  3. les positions ouvertes sont gérées (stop / objectif / 48 h) puis le gestionnaire de capital (ADAPTIVE,
     bornes 0,1–1 %) transforme ENTER_LONG / ENTER_SHORT en ordre PAPER ou le refuse avec un motif ;
  4. chaque ouverture/fermeture est un LedgerEvent de l'epoch MDL-PAPER-01 (ledger.jsonl) ; l'ordre
     correspondant (paper-order/1 : BUY / SELL, OPEN / CLOSE) va dans orders.jsonl ;
  5. pilote-state.json = projection pour l'écran Pilote ; l'equity et le PnL réalisé sont recalculés par
     paper_trading.paper_portfolio_ledger.project() (autorité), sinon le tick échoue.

PAPER uniquement : remplissage simulé au prix de clôture public ± glissement, aucune écriture exchange.

    python -m research.decision_lab.paper tick   --root DIR --candles C.json [--meo-states DIR] [--code-sha SHA]
    python -m research.decision_lab.paper verify --root DIR
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from paper_trading.ledger_events import LedgerEvent, LedgerEventType
from paper_trading.paper_portfolio_ledger import project
from research.decision_lab import RUN_SCHEMA, inputs, journal
from research.decision_lab.bench import DEFAULT_STRATEGIES
from research.decision_lab.canonical import encode, sha256
from research.decision_lab.capital import CapitalConfig, H, Portfolio

EPOCH_ID = "MDL-PAPER-02"  # 02 : ajout sur élan (MDL-PAPER-01 = sans ajout, 11:44–… 2026-12-08)
ORDER_SCHEMA = "paper-order/1"
STATE_SCHEMA = "pilote-state/1"
BOOK_SCHEMA = "pilote-book/1"
_BOOK_FIELDS = (
    "cash",
    "realized",
    "fees",
    "open",
    "trades",
    "day_realized",
    "equity_curve",
    "refused",
    "peak",
    "pending",
    "cancelled",
    "n_orders",
)


def _event_to_dict(ev: LedgerEvent) -> dict:
    return {
        "event_id": ev.event_id,
        "paper_epoch_id": ev.paper_epoch_id,
        "sequence": ev.sequence,
        "event_type": ev.event_type.value,
        "timestamp": ev.timestamp,
        "trade_id": ev.trade_id,
        "decision_id": ev.decision_id,
        "payload": dict(ev.payload),
        "schema_version": ev.schema_version,
    }


def _event_from_dict(d: dict) -> LedgerEvent:
    return LedgerEvent(**dict(d, event_type=LedgerEventType(d["event_type"])))


def _now_ms() -> int:
    import time

    return time.time_ns() // 1_000_000


def _read_jsonl(path: Path) -> list:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def _append(path: Path, rows) -> None:
    if rows:
        with path.open("ab") as f:
            for r in rows:
                f.write(encode(r) + b"\n")


class PaperEngine:
    def __init__(self, root, cfg: CapitalConfig | None = None, code_sha="UNKNOWN"):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.cfg = cfg or CapitalConfig(
            risk_mode="ADAPTIVE", pyramiding=True, entry_mode="LIMIT"
        )
        self.code_sha = code_sha
        self.ledger_path = self.root / "ledger.jsonl"
        self.decisions_path = self.root / "decisions.jsonl"
        self.orders_path = self.root / "orders.jsonl"
        self.book_path = self.root / "book.json"
        self.state_path = self.root / "pilote-state.json"

    # --- persistance -------------------------------------------------------------------------
    def _load_book(self) -> tuple[Portfolio, dict]:
        book = Portfolio("PILOTE", self.cfg, self.code_sha, epoch=EPOCH_ID)
        if not self.book_path.exists():
            return book, {"last_as_of_ms": None}
        saved = json.loads(self.book_path.read_text())
        if saved.get("config") != asdict(self.cfg):
            raise ValueError(
                "configuration différente de celle de l'epoch : nouvelle epoch requise"
            )
        for k in _BOOK_FIELDS:
            if k in saved["book"]:
                setattr(book, k, saved["book"][k])
        book.day_realized = {int(k): v for k, v in book.day_realized.items()}
        book.equity_curve = [tuple(x) for x in book.equity_curve]
        book.events = [_event_from_dict(d) for d in _read_jsonl(self.ledger_path)]
        return book, saved["meta"]

    def _save_book(self, book: Portfolio, meta: dict) -> None:
        body = {
            "schema": BOOK_SCHEMA,
            "epoch": EPOCH_ID,
            "config": asdict(self.cfg),
            "meta": meta,
            "book": {
                k: (
                    {str(d): v for d, v in book.day_realized.items()}
                    if k == "day_realized"
                    else getattr(book, k)
                )
                for k in _BOOK_FIELDS
            },
        }
        tmp = self.book_path.with_suffix(".tmp")
        tmp.write_bytes(encode(body) + b"\n")
        os.replace(tmp, self.book_path)

    # --- tick ----------------------------------------------------------------------------------
    def tick(
        self, candles, states=(), strategies=None, rejected_states=None, now_ms=None
    ) -> dict:
        from research.decision_lab.bench import _strategies

        strats = _strategies(strategies or DEFAULT_STRATEGIES)
        book, meta = self._load_book()
        first = not self.ledger_path.exists()
        n_events = 0 if first else len(book.events)
        lines = _read_jsonl(self.decisions_path)
        if not lines:
            manifest = {
                "schema": RUN_SCHEMA,
                "label": EPOCH_ID,
                "nature": "PAPER",
                "execution_authority": False,
                "paper_epoch_id": EPOCH_ID,
                "symbol": candles.symbol,
                "windows": inputs.ADVISOR_WINDOWS,
                "strategies": [s.manifest() for s in strats],
                "capital_config": asdict(self.cfg),
                "code_sha": self.code_sha,
            }
            manifest["run_id"] = sha256(encode(manifest))[:16]
            lines = [journal.seal(manifest, journal.GENESIS)]
            new_lines = list(lines)
        else:
            new_lines = []
        run_id, seq = lines[0]["run_id"], len(lines) - 1
        last = meta.get("last_as_of_ms")
        cases = [
            c
            for c in inputs.build_cases(candles, states)
            if last is None or c.as_of_ms > last
        ]
        if last is None:
            cases = cases[
                -1:
            ]  # première exécution : on démarre maintenant, pas de rattrapage
        one_h = candles.timeframes["1h"]
        by_close = {r["ts_ms"] + H: i for i, r in enumerate(one_h)}
        prev = lines[-1]["entry_sha256"]
        decided = []
        for case in cases:
            idx = by_close[case.as_of_ms]
            candle, window = one_h[idx], one_h[max(0, idx - 95) : idx + 1]
            close = float(candle["close"])
            book.fill_pending(candle, case.as_of_ms)
            book.manage(candle, case.as_of_ms)
            lines_now = []
            for strat in strats:
                seq += 1
                line = journal.seal(
                    journal.entry(seq, run_id, strat, case, strat.decide(case)), prev
                )
                prev = line["entry_sha256"]
                new_lines.append(line)
                lines_now.append(line)
            book.review_pending(
                {x["strategy"]["id"]: x["decision"]["action"] for x in lines_now},
                close,
                case.as_of_ms,
                case.meo_status,
            )
            for line in lines_now:
                action = line["decision"]["action"]
                if action in ("ENTER_LONG", "ENTER_SHORT"):
                    before = dict(book.refused)
                    book.try_open(line, window, case.as_of_ms)
                    refused = [k for k, v in book.refused.items() if v != before.get(k)]
                    decided.append(dict(line, _refused=refused[0]) if refused else line)
                else:
                    decided.append(line)
            book.equity_curve.append(
                (case.as_of_ms, book.equity(float(candle["close"])))
            )
            last = case.as_of_ms
        new_events = book.events[n_events:]
        self._events = book.events
        orders = [
            {
                "schema": ORDER_SCHEMA,
                "paper_epoch_id": EPOCH_ID,
                "fill": "SIMULATED_LIMIT",
                "execution_authority": False,
                **o,
            }
            for o in book.order_log
        ] + [self._order(ev) for ev in new_events if ev.trade_id]
        book.order_log = []
        _append(self.decisions_path, new_lines)
        _append(self.ledger_path, [_event_to_dict(e) for e in new_events])
        _append(self.orders_path, orders)
        meta = {
            "last_as_of_ms": last,
            "ticks": meta.get("ticks", 0) + (1 if cases else 0),
        }
        self._save_book(book, meta)
        mark = float(one_h[by_close[last]]["close"]) if last in by_close else None
        state = self.projection(book, mark, decided, lines[0])
        state["candles_1h"] = [
            {k: r[k] for k in ("ts_ms", "open", "high", "low", "close")}
            for r in one_h[-48:]
        ]
        state["recent_orders"] = (_read_jsonl(self.orders_path))[-50:][::-1]
        state["written_ms"] = now_ms if now_ms is not None else _now_ms()
        self.state_path.write_bytes(encode(state) + b"\n")
        return {"cases": len(cases), "orders": orders, "state": state}

    def _order(self, ev: LedgerEvent) -> dict:
        p = dict(ev.payload)
        if ev.event_type is LedgerEventType.POSITION_OPENED:
            side = "BUY" if p["side"] == "LONG" else "SELL"
            intent, price, fee = "OPEN", p["entry_price"], p["entry_fee"]
            extra = {
                "group": p.get("group", ev.trade_id),
                "add_no": p.get("add_no", 0),
                "position_side": p["side"],
                "principal": p["principal"],
                "strategy": p["strategy"],
            }
        else:
            opened = next(
                (
                    e
                    for e in self._events
                    if e.trade_id == ev.trade_id
                    and e.event_type is LedgerEventType.POSITION_OPENED
                ),
                None,
            )
            pos_side = dict(opened.payload)["side"] if opened else None
            side = "SELL" if pos_side == "LONG" else "BUY"
            intent, price, fee = "CLOSE", p["exit_price"], p["exit_fee"]
            op = dict(opened.payload) if opened else {}
            extra = {
                "position_side": pos_side,
                "reason": p["reason"],
                "group": op.get("group", ev.trade_id),
                "add_no": op.get("add_no", 0),
                "strategy": op.get("strategy"),
            }
        return {
            "schema": ORDER_SCHEMA,
            "paper_epoch_id": EPOCH_ID,
            "order_id": f"{ev.event_id}/order",
            "event_id": ev.event_id,
            "trade_id": ev.trade_id,
            "decision_id": ev.decision_id,
            "ts_ms": round(ev.timestamp * 1000),
            "side": side,
            "intent": intent,
            "fill": "SIMULATED_CLOSE_PRICE",
            "price": price,
            "fee": fee,
            "execution_authority": False,
            **extra,
        }

    # --- projection pour l'écran Pilote ----------------------------------------------------------
    def projection(self, book: Portfolio, mark, decided, manifest) -> dict:
        st = project(book.events)
        if abs(st.realized_pnl - book.realized) > 1e-6:
            raise AssertionError("PnL réalisé ≠ autorité PPL")
        cfg = self.cfg
        equity = book.equity(mark) if mark is not None else None
        curve = book.equity_curve
        peak, mdd = float("-inf"), 0.0
        for _, e in curve:
            peak = max(peak, e)
            mdd = max(mdd, (peak - e) / peak if peak > 0 else 0.0)
        dd_now = (peak - equity) / peak if equity is not None and peak > 0 else None
        strategies = {}
        for s in manifest["strategies"]:
            mine = [t for t in book.trades if t["strategy"] == s["id"]]
            wins = [t for t in mine if t["pnl"] > 0]
            strategies[s["id"]] = {
                "closed_trades": len(mine),
                "win_rate": round(len(wins) / len(mine), 4) if mine else None,
                "avg_r": round(sum(t["r_multiple"] for t in mine) / len(mine), 3)
                if mine
                else None,
                "pnl": round(sum(t["pnl"] for t in mine), 2),
                "open": sum(1 for p in book.open.values() if p["strategy"] == s["id"]),
                "engaged": round(
                    sum(
                        p["principal"]
                        for p in book.open.values()
                        if p["strategy"] == s["id"]
                    ),
                    2,
                ),
                "last_decision": None,
            }
        for line in decided:
            sid = line["strategy"]["id"]
            if sid in strategies:
                strategies[sid]["last_decision"] = {
                    "as_of_ms": line["case"]["as_of_ms"],
                    "action": line["decision"]["action"],
                    "refused": line.get("_refused"),
                    "entry_sha256": line["entry_sha256"],
                }
        positions = [
            {
                "trade_id": tid,
                "strategy": p["strategy"],
                "side": "LONG" if p["dir"] > 0 else "SHORT",
                "entry": round(p["entry"], 2),
                "stop": round(p["sl"], 2),
                "target": round(p["tp"], 2),
                "principal": round(p["principal"], 2),
                "unrealized": round(
                    p["principal"] * p["dir"] * (mark / p["entry"] - 1), 2
                )
                if mark is not None
                else None,
                "opened_ms": p["opened_ms"],
                "expires_ms": p["opened_ms"] + cfg.max_hold_h * H,
                "risk_pct": round(p["risk_pct"], 5),
                "group": p.get("group", tid),
                "add_no": p.get("add_no", 0),
            }
            for tid, p in sorted(book.open.items())
        ]
        mexo = decided[-1]["case"]["inputs"]["meo_status"] if decided else "UNKNOWN"
        return {
            "schema": STATE_SCHEMA,
            "paper_epoch_id": EPOCH_ID,
            "nature": "PAPER",
            "execution_authority": False,
            "accounting_authority": "paper_trading.paper_portfolio_ledger.project",
            "symbol": manifest["symbol"],
            "as_of_ms": curve[-1][0] if curve else None,
            "mark_price": mark,
            "capital": {
                "initial": cfg.initial_capital,
                "equity": round(equity, 2) if equity is not None else None,
                "cash": round(st.available_cash, 2),
                "engaged": round(st.reserved_principal, 2),
                "reserved_orders": round(book.reserved(), 2),
                "realized_pnl": round(st.realized_pnl, 2),
                "fees_paid": round(st.fees_paid, 2),
                "roi_pct": round((equity / cfg.initial_capital - 1) * 100, 3)
                if equity is not None
                else None,
                "drawdown_pct": round(dd_now * 100, 3) if dd_now is not None else None,
                "max_drawdown_pct": round(mdd * 100, 3),
            },
            "risk": {
                "mode": cfg.risk_mode,
                "floor_pct": cfg.risk_floor_pct,
                "ceiling_pct": cfg.risk_ceiling_pct,
                "last_used_pct": positions[-1]["risk_pct"] if positions else None,
                "max_open": cfg.max_open,
            },
            "equity_curve": [[t, round(e, 2)] for t, e in curve[-24 * 30 :]],
            "positions": positions,
            "strategies": strategies,
            "closed_trades": [
                {
                    k: t.get(k)
                    for k in (
                        "trade_id",
                        "strategy",
                        "side",
                        "opened_ms",
                        "closed_ms",
                        "entry",
                        "exit",
                        "principal",
                        "pnl",
                        "exit_reason",
                        "group",
                        "add_no",
                        "decision_entry_sha256",
                    )
                }
                for t in book.trades[-500:]
            ][::-1],
            "refused_entries": dict(sorted(book.refused.items())),
            "entry_mode": cfg.entry_mode,
            "pending_orders": [
                {
                    "order_id": oid,
                    "strategy": o["strategy"],
                    "side": "LONG" if o["dir"] > 0 else "SHORT",
                    "limit": round(o["limit"], 2),
                    "stop": round(o["sl"], 2),
                    "target": round(o["tp"], 2),
                    "principal": round(o["principal"], 2),
                    "placed_ms": o["placed_ms"],
                    "expires_ms": o["placed_ms"] + cfg.limit_ttl_h * H,
                    "reprices": o["reprices"],
                    "max_reprices": cfg.max_reprices,
                    "add_no": o["add_no"],
                }
                for oid, o in sorted(book.pending.items())
            ],
            "cancelled_orders": book.cancelled[-200:][::-1],
            "meo_status": mexo,
            "ledger_last_sequence": st.last_sequence,
        }


def verify(root) -> list:
    root = Path(root)
    problems = journal.verify_chain(_read_jsonl(root / "decisions.jsonl"))
    events = [_event_from_dict(d) for d in _read_jsonl(root / "ledger.jsonl")]
    if not events:
        return problems + ["ledger vide"]
    st = project(events)
    book = json.loads((root / "book.json").read_text())["book"]
    if abs(st.realized_pnl - book["realized"]) > 1e-6:
        problems.append("PnL réalisé du livre ≠ project()")
    if abs(st.available_cash - book["cash"]) > 1e-6:
        problems.append("cash du livre ≠ project()")
    decisions = {x["entry_sha256"] for x in _read_jsonl(root / "decisions.jsonl")}
    for e in events:
        if e.decision_id and e.decision_id not in decisions:
            problems.append(f"{e.event_id}: décision introuvable")
    orders = _read_jsonl(root / "orders.jsonl")
    if sum(1 for o in orders if o["intent"] in ("OPEN", "CLOSE")) != sum(
        1 for e in events if e.trade_id
    ):
        problems.append("ordres ≠ événements de position")
    return problems


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="research.decision_lab.paper")
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("tick")
    t.add_argument("--root", required=True)
    t.add_argument("--candles", required=True)
    t.add_argument("--meo-states")
    t.add_argument("--code-sha", default="UNKNOWN")
    t.add_argument(
        "--publish",
        help="dossier où copier pilote-state.json (lu par GET /api/operator/v1/pilote/state)",
    )
    v = sub.add_parser("verify")
    v.add_argument("--root", required=True)
    args = p.parse_args(argv)
    os.environ.setdefault("OBS_LOG_ROOT", str(Path(args.root) / "logs"))
    if args.cmd == "verify":
        problems = verify(args.root)
        print(
            "PAPER-VERIFY-OK"
            if not problems
            else "PAPER-VERIFY-FAIL\n" + "\n".join(problems)
        )
        return 0 if not problems else 1
    candles = inputs.load_candles(args.candles)
    load = (
        inputs.load_meo_states(args.meo_states)
        if args.meo_states
        else inputs.StateLoad()
    )
    res = PaperEngine(args.root, code_sha=args.code_sha).tick(
        candles, load.states, None, load.rejected
    )
    if args.publish:
        pub = Path(args.publish)
        tmp = pub / ".pilote-state.json.tmp"
        tmp.write_bytes(encode(res["state"]) + b"\n")
        os.replace(tmp, pub / "pilote-state.json")
    for o in res["orders"]:
        print(
            f"PAPER-ORDER {o['side']} {o['intent']} {o.get('position_side')} {o['trade_id']} @ {o['price']:.2f} fee {o['fee']:.2f}"
        )
    c = res["state"]["capital"]
    print(
        f"cas={res['cases']} equity={c['equity']} roi={c['roi_pct']}% engagé={c['engaged']} positions={len(res['state']['positions'])}"
    )
    print("TICK-OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
