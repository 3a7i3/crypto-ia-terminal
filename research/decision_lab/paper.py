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
import itertools
import json
import os
import re
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

from paper_trading.ledger_events import LedgerEvent, LedgerEventType
from paper_trading.paper_portfolio_ledger import project
from research.decision_lab import RUN_SCHEMA, inputs, journal
from research.decision_lab.bench import DEFAULT_STRATEGIES
from research.decision_lab.canonical import encode, sha256
from research.decision_lab.capital import CapitalConfig, H, Portfolio

EPOCH_ID = "MDL-PAPER-02"  # 02 : ajout sur élan (MDL-PAPER-01 = sans ajout, 11:44–… 2026-12-08)
# 03 : multi-actif, univers comparable MEO (décision Mathieu 2026-12-08 13:51Z), capital commun
EPOCH_MULTI = (
    "MDL-PAPER-04"  # 04 : + exécution réaliste (chantier 3) ; 03 = 2026-12-08 21:44Z–…
)
ORDER_SCHEMA = "paper-order/1"
# Garde-fous ajoutables à une epoch en cours : ils ne font que refuser des entrées, jamais en créer.
GUARD_FIELDS = ("daily_equity_guard", "max_data_age_h")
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
    "marks",
    "day_start",
)


def multi_config() -> CapitalConfig:
    """MDL-PAPER-04 : 10k communs, 8 ordres+positions au total, 2 par actif, risque ouvert ≤ 4 %."""
    return CapitalConfig(
        risk_mode="ADAPTIVE",
        pyramiding=True,
        entry_mode="LIMIT",
        max_open=8,
        max_per_asset=2,
        max_total_risk_pct=0.04,
        daily_equity_guard=True,
        max_data_age_h=2.0,
        fill_through_bp=1.0,
        gap_fills=True,
        max_volume_share=0.05,
        max_correlated=2,
        corr_threshold=0.8,
        min_quote_volume_24h=250_000.0,
    )


def _returns(rows, as_of, n=72):
    closed = [float(r["close"]) for r in rows if r["ts_ms"] + H <= as_of][-(n + 1) :]
    return [b / a - 1 for a, b in itertools.pairwise(closed) if a]


def _corr(x, y):
    n = min(len(x), len(y))
    if n < 24:
        return None  # trop peu d'heures communes : inconnu, pas zéro
    x, y = x[-n:], y[-n:]
    mx, my = sum(x) / n, sum(y) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(x, y))
    vx = sum((a - mx) ** 2 for a in x)
    vy = sum((b - my) ** 2 for b in y)
    return cov / (vx * vy) ** 0.5 if vx and vy else None


def market_context(series: dict, as_of: int) -> tuple[dict, dict]:
    """Volume quote 24 h par actif et corrélations des rendements 1h (72 h), bougies closes ≤ as_of."""
    liq, rets = {}, {}
    for sym, c in series.items():
        rows = [r for r in c.timeframes["1h"] if r["ts_ms"] + H <= as_of][-24:]
        liq[sym] = sum(float(r["volume"]) * float(r["close"]) for r in rows)
        rets[sym] = _returns(c.timeframes["1h"], as_of)
    syms = sorted(series)
    corr = {}
    for i, a in enumerate(syms):
        for b in syms[i + 1 :]:
            v = _corr(rets[a], rets[b])
            if v is not None:
                corr[(a, b)] = round(v, 4)
    return liq, corr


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


def _iter_jsonl(path: Path):
    """Une ligne à la fois : le journal des décisions grossit de plusieurs Mo par jour."""
    if path.exists():
        with path.open(encoding="utf-8") as f:
            for x in f:
                if x.strip():
                    yield json.loads(x)


def _journal_ends(path: Path) -> tuple[dict | None, dict | None, int]:
    """(première ligne, dernière ligne, nombre de lignes) du journal."""
    first = last = None
    n = 0
    for n, last in enumerate(_iter_jsonl(path), 1):
        first = first or last
    return first, last, n


def states_since(root, candles) -> int | None:
    """Premier instant que le prochain tick peut décider : le plus ancien « dernier passage » des actifs suivis.

    Un actif jamais vu démarre à sa dernière bougie. None = inconnu, tout est lu."""
    series = {c.symbol: c for c in candles}
    book = Path(root) / "book.json"
    meta = json.loads(book.read_text())["meta"] if book.exists() else {}
    lasts = dict(meta.get("last_by_symbol") or {})
    if meta.get("last_as_of_ms") is not None and not lasts:
        return meta["last_as_of_ms"]
    starts = []
    for sym, c in series.items():
        rows = c.timeframes["1h"]
        if lasts.get(sym) is not None:
            starts.append(lasts[sym])
        elif rows:
            starts.append(rows[-1]["ts_ms"] + H)
    return min(starts) if starts else None


def _append(path: Path, rows) -> None:
    """Ajout seul, forcé sur disque avant de passer au fichier suivant (une coupure ne perd pas un ajout déjà fait)."""
    if rows:
        with path.open("ab") as f:
            for r in rows:
                f.write(encode(r) + b"\n")
            f.flush()
            os.fsync(f.fileno())


def publish_orders(source: Path, published: Path, epoch: str) -> None:
    """Called under the tick lock. Keep the last complete snapshot on any read or validation failure."""
    try:
        journal_stream = source.open("rb")
    except FileNotFoundError:
        # Before the first order there is no journal to publish.
        if (published / epoch / "orders.jsonl").exists():
            raise
        return
    with journal_stream:
        directory = published / epoch
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stage:
            staged = Path(stage.name)
            try:
                for line in journal_stream:
                    row = json.loads(line)
                    if (not line.endswith(b"\n") or row.get("paper_epoch_id") != epoch
                            or row.get("execution_authority") is not False):
                        raise ValueError("Incomplete or mismatched PAPER order record")
                    stage.write(line)
                stage.flush()
                os.fchmod(stage.fileno(), 0o440)
                os.fsync(stage.fileno())
                os.replace(staged, directory / "orders.jsonl")
                fd = os.open(directory, os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            finally:
                staged.unlink(missing_ok=True)


class PaperEngine:
    def __init__(
        self, root, cfg: CapitalConfig | None = None, code_sha="UNKNOWN", multi=False
    ):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.multi = multi
        # Le dossier porte l'identité de l'epoch (tick.env) : deux machines n'écrivent jamais sous le même nom.
        if multi and re.fullmatch(r"MDL-PAPER-[0-9]{2}", self.root.name):
            self.epoch = self.root.name
        else:
            self.epoch = EPOCH_MULTI if multi else EPOCH_ID
        self.cfg = cfg or (
            multi_config()
            if multi
            else CapitalConfig(
                risk_mode="ADAPTIVE", pyramiding=True, entry_mode="LIMIT"
            )
        )
        self.code_sha = code_sha
        self.ledger_path = self.root / "ledger.jsonl"
        self.decisions_path = self.root / "decisions.jsonl"
        self.orders_path = self.root / "orders.jsonl"
        self.book_path = self.root / "book.json"
        self.state_path = self.root / "pilote-state.json"

    # --- persistance -------------------------------------------------------------------------
    def _load_book(self) -> tuple[Portfolio, dict]:
        book = Portfolio("PILOTE", self.cfg, self.code_sha, epoch=self.epoch)
        if not self.book_path.exists():
            return book, {"last_as_of_ms": None}
        saved = json.loads(self.book_path.read_text())
        cur, old = asdict(self.cfg), dict(saved.get("config") or {})
        defaults = asdict(CapitalConfig())
        for k in (
            cur.keys() - old.keys()
        ):  # champ ajouté depuis : seulement le garde-fou
            old[k] = cur[k] if k in GUARD_FIELDS else defaults[k]
        if old != cur:
            raise ValueError(
                "configuration différente de celle de l'epoch : nouvelle epoch requise"
            )
        for k in _BOOK_FIELDS:
            if k in saved["book"]:
                setattr(book, k, saved["book"][k])
        book.day_realized = {int(k): v for k, v in book.day_realized.items()}
        # Older multi-asset books stored intermediate marks at the same hour.
        book.equity_curve = sorted(dict(book.equity_curve).items())
        book.events = [_event_from_dict(d) for d in _read_jsonl(self.ledger_path)]
        return book, saved["meta"]

    def _save_book(self, book: Portfolio, meta: dict) -> None:
        body = {
            "schema": BOOK_SCHEMA,
            "epoch": self.epoch,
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
        with tmp.open("wb") as f:
            f.write(encode(body) + b"\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.book_path)

    # --- tick ----------------------------------------------------------------------------------
    def tick(
        self,
        candles,
        states=(),
        strategies=None,
        rejected_states=None,
        now_ms=None,
        roster=None,
    ) -> dict:
        """candles : un FrozenCandles (mono-actif) ou une liste (multi-actif, capital commun)."""
        from research.decision_lab.bench import _strategies

        series = list(candles) if isinstance(candles, (list, tuple)) else [candles]
        series = {c.symbol: c for c in series}
        strats = _strategies(strategies or DEFAULT_STRATEGIES)
        book, meta = self._load_book()
        first = not self.ledger_path.exists()
        n_events = 0 if first else len(book.events)
        head, tail, n_lines = _journal_ends(self.decisions_path)
        if head is None:
            manifest = {
                "schema": RUN_SCHEMA,
                "label": self.epoch,
                "nature": "PAPER",
                "execution_authority": False,
                "paper_epoch_id": self.epoch,
                "symbol": "MULTI" if self.multi else next(iter(series)),
                "windows": inputs.ADVISOR_WINDOWS,
                "strategies": [s.manifest() for s in strats],
                "capital_config": asdict(self.cfg),
                "code_sha": self.code_sha,
            }
            manifest["run_id"] = sha256(encode(manifest))[:16]
            head = tail = journal.seal(manifest, journal.GENESIS)
            n_lines = 1
            new_lines = [head]
        else:
            new_lines = []
        run_id, seq = head["run_id"], n_lines - 1
        lasts = dict(meta.get("last_by_symbol") or {})
        if meta.get("last_as_of_ms") is not None and not lasts and len(series) == 1:
            lasts[next(iter(series))] = meta["last_as_of_ms"]
        todo = []  # (as_of_ms, symbol, case)
        for sym, c in series.items():
            last = lasts.get(sym)
            cs = [
                x
                for x in inputs.build_cases(c, states)
                if last is None or x.as_of_ms > last
            ]
            if last is None:
                cs = cs[
                    -1:
                ]  # premier passage de cet actif : on démarre maintenant, pas de rattrapage
            todo += [(x.as_of_ms, sym, x) for x in cs]
        todo.sort(key=lambda t: (t[0], t[1]))
        idx_by = {
            sym: {r["ts_ms"] + H: i for i, r in enumerate(c.timeframes["1h"])}
            for sym, c in series.items()
        }
        from research.decision_lab.factory import benched

        book.benched = benched(roster)
        book.stale = {}
        if now_ms is not None and self.cfg.max_data_age_h:
            for sym, c in series.items():
                rows = c.timeframes["1h"]
                age = (now_ms - (rows[-1]["ts_ms"] + H)) / H if rows else float("inf")
                if age > self.cfg.max_data_age_h:
                    book.stale[sym] = round(age, 2) if rows else None
        prev = tail["entry_sha256"]
        provenance = {
            "code_sha": self.code_sha,
            "roster_sha256": roster["roster_sha256"] if roster else None,
        }
        decided = []
        ctx_at = None
        for index, (as_of, sym, case) in enumerate(todo):
            if (
                self.multi
                and (self.cfg.max_correlated or self.cfg.min_quote_volume_24h)
                and ctx_at != as_of
            ):
                book.liquidity, book.corr = market_context(series, as_of)
                ctx_at = as_of
            one_h = series[sym].timeframes["1h"]
            idx = idx_by[sym][as_of]
            candle, window = one_h[idx], one_h[max(0, idx - 95) : idx + 1]
            close = float(candle["close"])
            book.fill_pending(candle, as_of, sym)
            book.manage(candle, as_of, sym)
            book.note_day(as_of, book.equity(book.marks if self.multi else close))
            lines_now = []
            for strat in strats:
                seq += 1
                line = journal.seal(
                    journal.entry(
                        seq, run_id, strat, case, strat.decide(case), provenance
                    ),
                    prev,
                )
                prev = line["entry_sha256"]
                new_lines.append(line)
                lines_now.append(line)
            book.review_pending(
                {x["strategy"]["id"]: x["decision"]["action"] for x in lines_now},
                close,
                as_of,
                case.meo_status,
                sym,
            )
            for line in lines_now:
                action = line["decision"]["action"]
                if action in ("ENTER_LONG", "ENTER_SHORT"):
                    before = dict(book.refused)
                    book.try_open(line, window, as_of)
                    refused = [k for k, v in book.refused.items() if v != before.get(k)]
                    decided.append(dict(line, _refused=refused[0]) if refused else line)
                else:
                    decided.append(line)
            lasts[sym] = as_of
            if index + 1 == len(todo) or todo[index + 1][0] != as_of:
                # A late asset must not backdate today's portfolio marks.
                if not book.equity_curve or as_of >= book.equity_curve[-1][0]:
                    point = (as_of, book.equity(book.marks if self.multi else close))
                    if book.equity_curve and book.equity_curve[-1][0] == as_of:
                        book.equity_curve[-1] = point
                    else:
                        book.equity_curve.append(point)
        new_events = book.events[n_events:]
        self._events = book.events
        orders = [
            {
                "schema": ORDER_SCHEMA,
                "paper_epoch_id": self.epoch,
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
        last_all = max(lasts.values()) if lasts else None
        meta = {
            "last_as_of_ms": last_all,
            "last_by_symbol": lasts,
            "ticks": meta.get("ticks", 0) + (1 if todo else 0),
        }
        self._save_book(book, meta)
        if self.multi:
            mark = dict(book.marks)
        else:
            sym = next(iter(series))
            one_h = series[sym].timeframes["1h"]
            last = lasts.get(sym)
            mark = (
                float(one_h[idx_by[sym][last]]["close"])
                if last in idx_by[sym]
                else None
            )
        state = self.projection(book, mark, decided, head)
        main_sym = "BTC/USDT" if "BTC/USDT" in series else next(iter(series))
        state["candles_1h"] = [
            {k: r[k] for k in ("ts_ms", "open", "high", "low", "close")}
            for r in series[main_sym].timeframes["1h"][-48:]
        ]
        state["candles_symbol"] = main_sym
        if self.multi:
            state["universe"] = sorted(series)
        state["roster"] = (
            {
                "roster_sha256": roster["roster_sha256"],
                "benched": sorted([list(x) for x in book.benched]),
                "pairs": {
                    sym: {sid: v["status"] for sid, v in strats.items()}
                    for sym, strats in roster["pairs"].items()
                },
            }
            if roster
            else None
        )
        state["recent_orders"] = (_read_jsonl(self.orders_path))[-50:][::-1]
        state["written_ms"] = now_ms if now_ms is not None else _now_ms()
        self.state_path.write_bytes(encode(state) + b"\n")
        return {"cases": len(todo), "orders": orders, "state": state}

    def _order(self, ev: LedgerEvent) -> dict:
        p = dict(ev.payload)
        if ev.event_type is LedgerEventType.POSITION_OPENED:
            side = "BUY" if p["side"] == "LONG" else "SELL"
            intent, price, fee = "OPEN", p["entry_price"], p["entry_fee"]
            fill = (
                "SIMULATED_LIMIT"
                if self.cfg.entry_mode == "LIMIT"
                else "SIMULATED_CLOSE_PRICE"
            )
            extra = {
                **({"source_order_id": p["source_order_id"]} if p.get("source_order_id") else {}),
                "symbol": p.get("symbol"),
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
            fill = "SIMULATED_CLOSE_PRICE"
            op = dict(opened.payload) if opened else {}
            extra = {
                "symbol": op.get("symbol") if opened else None,
                "position_side": pos_side,
                "reason": p["reason"],
                "group": op.get("group", ev.trade_id),
                "add_no": op.get("add_no", 0),
                "strategy": op.get("strategy"),
            }
        return {
            "schema": ORDER_SCHEMA,
            "paper_epoch_id": self.epoch,
            "order_id": f"{ev.event_id}/order",
            "event_id": ev.event_id,
            "trade_id": ev.trade_id,
            "decision_id": ev.decision_id,
            "ts_ms": round(ev.timestamp * 1000),
            "side": side,
            "intent": intent,
            "fill": fill,
            "price": price,
            "fee": fee,
            "execution_authority": False,
            **extra,
        }

    # --- projection pour l'écran Pilote ----------------------------------------------------------
    def _guards(self, book: Portfolio, mark, curve) -> dict:
        """Garde-fous mesurés (chantier 2) : état courant + nombre de refus, pour l'écran et l'audit."""
        cfg = self.cfg
        day = curve[-1][0] // 86_400_000 if curve else None
        loss = (
            book.day_loss_pct(day, mark)
            if day is not None and mark is not None
            else None
        )
        used = sum(x["risk_usd"] for x in (*book.open.values(), *book.pending.values()))
        eq = book.equity(mark) if mark is not None else None
        r = book.refused
        return {
            "stale_data": {
                "max_age_h": cfg.max_data_age_h or None,
                "stale_symbols": dict(sorted(book.stale.items())),
                "refused": r.get("STALE_DATA", 0),
            },
            "daily_loss": {
                "limit_pct": cfg.daily_loss_limit_pct,
                "equity_guard": cfg.daily_equity_guard,
                "day_start_equity": book.day_start.get(str(day))
                if day is not None
                else None,
                "loss_pct": round(loss, 5) if loss is not None else None,
                "blocked": bool(loss is not None and loss >= cfg.daily_loss_limit_pct),
                "refused": r.get("DAILY_EQUITY_LOSS", 0) + r.get("DAILY_LOSS_LIMIT", 0),
            },
            "diversification": {
                "max_correlated": cfg.max_correlated or None,
                "corr_threshold": cfg.corr_threshold if cfg.max_correlated else None,
                "min_quote_volume_24h": cfg.min_quote_volume_24h or None,
                "illiquid_symbols": sorted(
                    k for k, v in book.liquidity.items() if v < cfg.min_quote_volume_24h
                ),
                "refused_correlation": r.get("CORRELATION_CAP", 0),
                "refused_liquidity": r.get("LOW_LIQUIDITY", 0),
            },
            "risk_budget": {
                "limit_pct": cfg.max_total_risk_pct or None,
                "used_pct": round(used / eq, 5) if eq else None,
                "refused": r.get("RISK_BUDGET_FULL", 0),
            },
        }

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
                "symbol": p.get("symbol"),
                "strategy": p["strategy"],
                "side": "LONG" if p["dir"] > 0 else "SHORT",
                "entry": p["entry"],
                "stop": p["sl"],
                "target": p["tp"],
                "principal": round(p["principal"], 2),
                "unrealized": round(
                    p["principal"] * p["dir"] * (book._mark(p, mark) / p["entry"] - 1),
                    2,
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
            "paper_epoch_id": self.epoch,
            "nature": "PAPER",
            "execution_authority": False,
            "accounting_authority": "paper_trading.paper_portfolio_ledger.project",
            "symbol": manifest["symbol"],
            "as_of_ms": curve[-1][0] if curve else None,
            "mark_price": mark if not isinstance(mark, dict) else None,
            "marks": dict(sorted(book.marks.items())) if self.multi else None,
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
                "max_per_asset": cfg.max_per_asset or None,
                "max_total_risk_pct": cfg.max_total_risk_pct or None,
            },
            "equity_curve": [[t, round(e, 2)] for t, e in curve[-24 * 30 :]],
            "positions": positions,
            "strategies": strategies,
            "closed_trades": [
                {
                    k: t.get(k)
                    for k in (
                        "trade_id",
                        "symbol",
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
            "guards": self._guards(book, mark, curve),
            "entry_mode": cfg.entry_mode,
            "pending_orders": [
                {
                    "order_id": oid,
                    "symbol": o.get("symbol"),
                    "strategy": o["strategy"],
                    "side": "LONG" if o["dir"] > 0 else "SHORT",
                    "limit": o["limit"],
                    "stop": o["sl"],
                    "target": o["tp"],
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
    problems = journal.verify_chain(_iter_jsonl(root / "decisions.jsonl"))
    events = [_event_from_dict(d) for d in _read_jsonl(root / "ledger.jsonl")]
    if not events:
        return problems + ["ledger vide"]
    st = project(events)
    book = json.loads((root / "book.json").read_text())["book"]
    if abs(st.realized_pnl - book["realized"]) > 1e-6:
        problems.append("PnL réalisé du livre ≠ project()")
    if abs(st.available_cash - book["cash"]) > 1e-6:
        problems.append("cash du livre ≠ project()")
    decisions = {x["entry_sha256"] for x in _iter_jsonl(root / "decisions.jsonl")}
    for e in events:
        if e.decision_id and e.decision_id not in decisions:
            problems.append(f"{e.event_id}: décision introuvable")
    orders = _read_jsonl(root / "orders.jsonl")
    if sum(1 for o in orders if o["intent"] in ("OPEN", "CLOSE")) != sum(
        1 for e in events if e.trade_id
    ):
        problems.append("ordres ≠ événements de position")
    return problems


CLOSE_SCHEMA = "paper-epoch-close/1"


def _file_sha(path: Path):
    return sha256(path.read_bytes()) if path.exists() else None


def close_note(root, superseded_by=None, now_ms=None) -> dict:
    """Note de clôture d'une epoch remplacée : epoch-close.json, écrite une seule fois, sans toucher au registre.

    Les positions encore ouvertes et les ordres en attente restent ce qu'ils sont : non résolus (UNRESOLVED IS
    DATA). Leur valeur au dernier prix connu est une estimation marquée comme telle, jamais un résultat réalisé.
    Les empreintes des fichiers figent l'état de l'epoch au moment de la note."""
    root = Path(root)
    out = root / "epoch-close.json"
    if out.exists():
        return json.loads(out.read_text())
    doc = json.loads((root / "book.json").read_text())
    b, meta = doc["book"], doc.get("meta") or {}
    marks = b.get("marks") or {}
    positions = []
    for tid, p in sorted((b.get("open") or {}).items()):
        mark = marks.get(p.get("symbol"))
        positions.append(
            {
                "trade_id": tid,
                "symbol": p.get("symbol"),
                "strategy": p.get("strategy"),
                "side": "LONG" if p["dir"] > 0 else "SHORT",
                "entry": p["entry"],
                "principal": p["principal"],
                "stop": p.get("sl"),
                "target": p.get("tp"),
                "opened_ms": p.get("opened_ms"),
                "decision_entry_sha256": p.get("decision_id"),
                "last_mark": mark,
                "unrealized_estimate_usd": (
                    round(p["principal"] * p["dir"] * (mark / p["entry"] - 1), 2)
                    if mark
                    else None
                ),
                "status": "UNRESOLVED",
            }
        )
    pending = [
        {
            "order_id": oid,
            "symbol": o.get("symbol"),
            "strategy": o.get("strategy"),
            "side": "LONG" if o["dir"] > 0 else "SHORT",
            "limit": o.get("limit"),
            "principal": o.get("principal"),
            "placed_ms": o.get("placed_ms"),
            "status": "ABANDONED_UNFILLED",
        }
        for oid, o in sorted((b.get("pending") or {}).items())
    ]
    body = {
        "schema": CLOSE_SCHEMA,
        "paper_epoch_id": doc.get("epoch"),
        "nature": "PAPER",
        "execution_authority": False,
        "reason": "EPOCH_SUPERSEDED",
        "superseded_by": superseded_by,
        "written_ms": now_ms if now_ms is not None else _now_ms(),
        "last_as_of_ms": meta.get("last_as_of_ms"),
        "cash": b.get("cash"),
        "realized_pnl": b.get("realized"),
        "fees": b.get("fees"),
        "result_status": "UNRESOLVED" if positions or pending else "FINAL",
        "open_positions": positions,
        "pending_orders": pending,
        "unrealized_estimate_usd": (
            round(sum(x["unrealized_estimate_usd"] for x in positions), 2)
            if positions and all(x["unrealized_estimate_usd"] is not None for x in positions)
            else (None if positions else 0.0)
        ),
        "verify_problems": verify(root),
        "files_sha256": {
            n: _file_sha(root / n)
            for n in ("decisions.jsonl", "ledger.jsonl", "orders.jsonl", "book.json")
        },
    }
    body["close_sha256"] = sha256(encode(body))
    tmp = root / ".epoch-close.json.tmp"
    tmp.write_bytes(encode(body) + b"\n")
    os.replace(tmp, out)
    return body


def archive_roster(root, roster_path) -> Path | None:
    """Copie write-once du tableau de stratégies lu par ce tick : <root>/rosters/<roster_sha256>.json.
    La fabrique remplace roster.json chaque nuit ; l'empreinte inscrite dans chaque décision retrouve ici son tableau."""
    data = Path(roster_path).read_bytes()
    rsha = json.loads(data)["roster_sha256"]
    out = Path(root) / "rosters" / f"{rsha}.json"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, out)
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="research.decision_lab.paper")
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("tick")
    t.add_argument("--root", required=True)
    t.add_argument("--candles", nargs="+", required=True)
    t.add_argument(
        "--multi",
        action="store_true",
        help="epoch MDL-PAPER-03 : plusieurs actifs, capital commun",
    )
    t.add_argument("--meo-states")
    t.add_argument(
        "--roster",
        help="tableau de stratégies par actif (strategy-roster/1, fabrique) ; par défaut <root>/roster.json "
        "s'il existe ; absent = toutes autorisées",
    )
    t.add_argument("--code-sha", default="UNKNOWN")
    t.add_argument(
        "--publish",
        help="dossier où copier pilote-state.json (lu par GET /api/operator/v1/pilote/state)",
    )
    v = sub.add_parser("verify")
    v.add_argument("--root", required=True)
    c = sub.add_parser(
        "close-note", help="note de clôture write-once d'une epoch remplacée"
    )
    c.add_argument("--root", required=True)
    c.add_argument("--superseded-by")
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
    if args.cmd == "close-note":
        note = close_note(args.root, args.superseded_by)
        print(
            f"PAPER-CLOSE-NOTE-OK {note['paper_epoch_id']} {note['result_status']} "
            f"positions={len(note['open_positions'])} ordres={len(note['pending_orders'])} "
            f"sha256={note['close_sha256']}"
        )
        return 0
    loaded = []
    for path in args.candles:
        try:
            loaded.append(inputs.load_candles(path))
        except (
            inputs.InputError,
            OSError,
            ValueError,
        ) as exc:  # un actif illisible n'arrête pas les autres
            print(f"CANDLES-REJECTED {path}: {exc}")
    if not loaded:
        print("TICK-FAIL aucune série de bougies valide")
        return 1
    candles = loaded if args.multi else loaded[0]
    roster = None
    if not args.roster and (Path(args.root) / "roster.json").exists():
        args.roster = str(
            Path(args.root) / "roster.json"
        )  # tableau déposé dans la racine de l'epoch
    if args.roster and Path(args.roster).exists():
        from research.decision_lab.factory import load_roster

        try:
            roster = load_roster(args.roster)
            archive_roster(args.root, args.roster)
        except (
            ValueError
        ) as exc:  # tableau invalide : on l'ignore et on le dit, jamais d'arrêt du tick
            print(f"ROSTER-REJECTED {exc}")
    load = (
        inputs.load_meo_states(args.meo_states, states_since(args.root, loaded))
        if args.meo_states
        else inputs.StateLoad()
    )
    res = PaperEngine(args.root, code_sha=args.code_sha, multi=args.multi).tick(
        candles, load.states, None, load.rejected, now_ms=_now_ms(), roster=roster
    )
    if args.publish:
        pub = Path(args.publish)
        publish_orders(Path(args.root) / "orders.jsonl", pub / "history", res["state"]["paper_epoch_id"])
        tmp = pub / ".pilote-state.json.tmp"
        tmp.write_bytes(encode(res["state"]) + b"\n")
        os.replace(tmp, pub / "pilote-state.json")
    for o in res["orders"]:
        print(
            f"PAPER-ORDER {o.get('symbol')} {o['side']} {o['intent']} {o.get('position_side')} {o.get('trade_id') or o.get('order_id')} @ {o['price']:.6g} fee {o.get('fee', 0.0):.2f}"
        )
    c = res["state"]["capital"]
    print(
        f"cas={res['cases']} equity={c['equity']} roi={c['roi_pct']}% engagé={c['engaged']} positions={len(res['state']['positions'])}"
    )
    print("TICK-OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
