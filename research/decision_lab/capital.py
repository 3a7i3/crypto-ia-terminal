"""MDL-02 C1/C2 — gestionnaire de capital simulé et mesure ROI / risque (capital-journal/1, capital-report/1).

Entrées : un journal decision-journal/1 vérifié + ses bougies figées. Pour chaque stratégie (et pour toutes
ensemble), un portefeuille PAPER fictif rejoue les intentions d'entrée heure par heure :
  - taille = risque fixe en % du capital courant / distance du stop (stop = k × ATR 1h), plafonnée par le cash ;
  - objectif = R × distance du stop ; sortie à durée max ; si stop et objectif sont touchés dans la même bougie,
    le STOP est retenu (hypothèse pessimiste) ;
  - frais taker + glissement fixe à l'entrée et à la sortie ;
  - au plus N positions ouvertes ; plus d'ouverture le jour UTC où la perte réalisée dépasse la limite.
La comptabilité est celle de l'autorité PAPER existante : chaque ouverture/fermeture est un LedgerEvent
(paper_trading.ledger_events) et l'état final est recalculé par paper_trading.paper_portfolio_ledger.project().
Le rapport vérifie que le PnL réalisé suivi ici == celui de project(). Hors ligne, aucun ordre.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from paper_trading.ledger_events import LedgerEvent, LedgerEventType
from paper_trading.paper_portfolio_ledger import project
from research.decision_lab import inputs, journal
from research.decision_lab.canonical import encode, sha256

CAPITAL_JOURNAL_SCHEMA = "capital-journal/1"
CAPITAL_REPORT_SCHEMA = "capital-report/1"
H = inputs.TF_MS["1h"]


@dataclass(frozen=True)
class CapitalConfig:
    initial_capital: float = 10_000.0  # USDT fictifs (D1)
    risk_pct: float = 0.005  # 0,5 % du capital courant par trade (D2)
    stop_atr_mult: float = 2.0  # stop = 2 × ATR(14) 1h (D2)
    reward_r: float = 2.0  # objectif = 2 × distance du stop
    max_open: int = 5  # positions ouvertes max (D2)
    max_hold_h: int = 48  # sortie forcée
    fee_rate: float = 0.004  # Kraken spot taker 0,40 % (palier de base)
    slippage_bp: float = 2.0
    daily_loss_limit_pct: float = (
        0.02  # plus d'ouverture ce jour UTC au-delà de -2 % réalisés
    )
    one_per_strategy_side: bool = (
        True  # pas de pyramide : une position par (stratégie, sens)
    )
    max_position_pct: float = (
        0.20  # notionnel max d'une position = 20 % du capital courant
    )
    risk_mode: str = (
        "FIXED"  # FIXED | ADAPTIVE (C3 : la machine ajuste son risque elle-même)
    )
    # Ajout sur élan (décision Mathieu 2026-12-08 12:35Z, « ajout prudent ») : si la stratégie redonne le
    # même signal alors que sa position gagne déjà ≥ add_min_r, un ajout à add_risk_mult × le risque ;
    # au plus max_adds ajouts ; le stop de tout le groupe remonte au prix d'entrée initial.
    pyramiding: bool = False
    # Ordres limite (décision Mathieu 2026-12-08 13:09Z, « règles proposées ») : entrée en LIMIT par défaut
    # dans le moteur PAPER ; limite à limit_offset_atr × ATR meilleure que le prix ; validité limit_ttl_h ;
    # revue horaire : retrait SIGNAL_INVALID / LOW_EDGE (rentabilité nette érodée) / MEO_ANOMALY,
    # déplacement de moitié vers le prix (max_reprices), expiration EXPIRED. Frais maker si rempli en limite.
    entry_mode: str = "MARKET"  # MARKET | LIMIT
    limit_offset_atr: float = 0.25
    limit_ttl_h: int = 3
    max_reprices: int = 2
    maker_fee_rate: float = 0.0025
    min_edge_keep: float = 0.75  # retrait si gain net/risque net < 75 % de sa valeur à la pose, ou gain net ≤ 0
    add_min_r: float = 1.0
    max_adds: int = 2
    add_risk_mult: float = 0.5
    # Multi-actif (décision Mathieu 2026-12-08 13:51Z, univers comparable MEO) : capital commun,
    # au plus max_per_asset ordres+positions par actif, risque ouvert total ≤ max_total_risk_pct du capital.
    max_per_asset: int = 0  # 0 = pas de limite par actif (mono-actif historique)
    max_total_risk_pct: float = 0.0  # 0 = pas de plafond global
    # Chantier 2 (stabilité, GO Mathieu 2026-12-08 22:04Z) : garde-fous mesurés.
    # Perte du jour = equity marquée (réalisé + latent) vs equity au premier tick du jour UTC.
    daily_equity_guard: bool = False
    # Données périmées : plus d'entrée sur un actif dont la dernière bougie 1h close a plus de N heures
    # au moment du tick (0 = pas de contrôle ; vérifié seulement en exécution vivante).
    max_data_age_h: float = 0.0
    # Chantier 3 : exécution PAPER réaliste (0 / False = modèle historique optimiste).
    fill_through_bp: float = (
        0.0  # une limite n'est remplie que si le prix la traverse d'au moins N pb
    )
    gap_fills: bool = (
        False  # stop sauté par un gap à l'ouverture → rempli à l'ouverture, pas au stop
    )
    max_volume_share: float = 0.0  # part max du volume (en quote) de la bougie de remplissage ; au-delà, partiel
    # Chantier 4 : diversification. Une entrée est refusée si l'actif est corrélé (≥ corr_threshold sur les
    # rendements 1h des 72 dernières heures) à max_correlated actifs déjà exposés dans le même sens
    # (un groupe corrélé compte donc au plus max_correlated actifs),
    # ou si son volume quote des 24 dernières heures est sous min_quote_volume_24h.
    max_correlated: int = 0
    corr_threshold: float = 0.8
    min_quote_volume_24h: float = 0.0
    risk_floor_pct: float = 0.001  # borne humaine : jamais moins de 0,1 % par trade
    risk_ceiling_pct: float = 0.01  # borne humaine : jamais plus de 1 % par trade


def _atr(rows, period=14):
    if len(rows) <= period:
        return None
    trs = []
    for prev, cur in zip(rows[-period - 1 : -1], rows[-period:], strict=True):
        h, low, pc = float(cur["high"]), float(cur["low"]), float(prev["close"])
        trs.append(max(h - low, abs(h - pc), abs(low - pc)))
    return sum(trs) / period


class Portfolio:
    def __init__(self, name, cfg: CapitalConfig, code_sha: str, epoch=None):
        self.name, self.cfg = name, cfg
        self.epoch = epoch or f"MDL-SIM-{name}"
        self.cash, self.realized, self.fees = cfg.initial_capital, 0.0, 0.0
        self.open: dict = {}
        self.pending: dict = {}
        self.order_log: list = []
        self.cancelled: list = []
        self.n_orders = 0
        self.events: list = []
        self.trades: list = []
        self.day_realized: dict = {}
        self.equity_curve: list = []
        self.refused: dict = {}
        self.peak = cfg.initial_capital
        self.marks: dict = {}
        self.day_start: dict = {}  # jour UTC -> equity marquée au premier tick du jour
        self.stale: dict = {}
        self.benched: set = (
            set()
        )  # {(symbole, stratégie)} mis de côté par la fabrique (chantier 6)
        self.liquidity: dict = {}  # symbole -> volume quote 24 h (rempli par le moteur)
        self.corr: dict = {}  # (a, b) trié -> corrélation des rendements 1h (rempli par le moteur)  # symbole -> âge (h) de sa dernière bougie quand il est périmé
        self._ev(
            LedgerEventType.EPOCH_CREATED,
            0.0,
            None,
            None,
            {
                "initial_virtual_capital": cfg.initial_capital,
                "code_sha": code_sha,
                "config_snapshot_hash": sha256(encode(asdict(cfg))),
            },
        )

    def _ev(self, etype, ts, trade_id, decision_id, payload):
        seq = len(self.events) + 1
        self.events.append(
            LedgerEvent(
                event_id=f"{self.epoch}#{seq}",
                paper_epoch_id=self.epoch,
                sequence=seq,
                event_type=etype,
                timestamp=ts,
                trade_id=trade_id,
                decision_id=decision_id,
                payload=payload,
            )
        )

    def _refuse(self, reason):
        self.refused[reason] = self.refused.get(reason, 0) + 1

    def note_day(self, as_of_ms, equity):
        """Mémorise l'equity marquée au premier tick de chaque jour UTC (référence du garde-fou)."""
        self.day_start.setdefault(str(as_of_ms // 86_400_000), equity)

    def day_loss_pct(self, day, mark):
        start = self.day_start.get(str(day))
        if not start:
            return None
        return max(0.0, (start - self.equity(mark)) / start)

    def _mark(self, p, mark):
        if isinstance(mark, dict):
            return mark.get(
                p.get("symbol"), self.marks.get(p.get("symbol"), p["entry"])
            )
        return mark

    def equity(self, mark):
        unreal = sum(
            p["principal"] * p["dir"] * (self._mark(p, mark) / p["entry"] - 1)
            for p in self.open.values()
        )
        return self.cash + sum(p["principal"] for p in self.open.values()) + unreal

    def risk_for(self, strat, rows, equity_now):
        """Risque par trade. FIXED : risk_pct. ADAPTIVE : règle déclarée (pas d'ajustement sur les données),
        bornée par [risk_floor_pct, risk_ceiling_pct]. Retourne (risque, facteurs)."""
        cfg = self.cfg
        if cfg.risk_mode == "FIXED":
            return cfg.risk_pct, {}
        self.peak = max(self.peak, equity_now)
        dd = (self.peak - equity_now) / self.peak if self.peak > 0 else 0.0
        f_dd = 1.0 if dd <= 0.02 else max(0.25, 1.0 - (dd - 0.02) / 0.08 * 0.75)
        atr_now = _atr(rows)
        atrs = [
            a
            for a in (_atr(rows[: i + 1]) for i in range(len(rows) - 48, len(rows)))
            if a
        ]
        f_vol = 1.0
        if atr_now and atrs:
            med = sorted(atrs)[len(atrs) // 2]
            f_vol = min(1.5, max(0.5, med / atr_now))
        mine = [t for t in self.trades if t["strategy"] == strat][-10:]
        f_edge = 1.0
        if len(mine) >= 5:
            avg_r = sum(t["r_multiple"] for t in mine) / len(mine)
            f_edge = min(1.5, max(0.5, 1.0 + 0.5 * avg_r))
        streak = 0
        for t in reversed(mine):
            if t["pnl"] > 0:
                break
            streak += 1
        f_streak = 0.5 if streak >= 3 else 1.0
        raw = cfg.risk_pct * f_dd * f_vol * f_edge * f_streak
        risk = min(cfg.risk_ceiling_pct, max(cfg.risk_floor_pct, raw))
        return risk, {
            "drawdown": round(dd, 4),
            "f_dd": round(f_dd, 3),
            "f_vol": round(f_vol, 3),
            "f_edge": round(f_edge, 3),
            "f_streak": f_streak,
            "raw": round(raw, 5),
        }

    def manage(self, candle, close_ts_ms, symbol=None):
        hi, lo, close = (
            float(candle["high"]),
            float(candle["low"]),
            float(candle["close"]),
        )
        op = float(candle.get("open", close))
        gap = self.cfg.gap_fills
        if symbol is not None:
            self.marks[symbol] = close
        for tid, p in list(self.open.items()):
            if symbol is not None and p.get("symbol", symbol) != symbol:
                continue
            reason, px = None, None
            if p["dir"] > 0:
                if lo <= p["sl"]:
                    reason, px = "STOP", min(p["sl"], op) if gap else p["sl"]
                elif hi > p["tp"] * (1 + self.cfg.fill_through_bp / 10_000) or (
                    not self.cfg.fill_through_bp and hi >= p["tp"]
                ):
                    reason, px = "TARGET", p["tp"]
            else:
                if hi >= p["sl"]:
                    reason, px = "STOP", max(p["sl"], op) if gap else p["sl"]
                elif lo < p["tp"] * (1 - self.cfg.fill_through_bp / 10_000) or (
                    not self.cfg.fill_through_bp and lo <= p["tp"]
                ):
                    reason, px = "TARGET", p["tp"]
            if (
                reason is None
                and close_ts_ms - p["opened_ms"] >= self.cfg.max_hold_h * H
            ):
                reason, px = "TIMEOUT", close
            if reason:
                self._close(tid, px, reason, close_ts_ms)

    def _close(self, tid, px, reason, ts_ms):
        p = self.open.pop(tid)
        slip = px * self.cfg.slippage_bp / 10_000
        exit_px = px - slip if p["dir"] > 0 else px + slip
        rate = (
            self.cfg.maker_fee_rate
            if reason == "TARGET" and self.cfg.entry_mode == "LIMIT"
            else self.cfg.fee_rate
        )
        if rate != self.cfg.fee_rate:
            exit_px = px  # sortie à l'objectif = ordre limite, sans glissement
        exit_fee = p["principal"] * (exit_px / p["entry"]) * rate
        gross = p["principal"] * p["dir"] * (exit_px / p["entry"] - 1)
        pnl = gross - p["entry_fee"] - exit_fee
        self.cash += p["principal"] + gross - exit_fee
        self.realized += pnl
        self.fees += exit_fee
        day = ts_ms // 86_400_000
        self.day_realized[day] = self.day_realized.get(day, 0.0) + pnl
        self._ev(
            LedgerEventType.POSITION_CLOSED,
            ts_ms / 1000,
            tid,
            p["decision_id"],
            {"exit_price": exit_px, "exit_fee": exit_fee, "reason": reason},
        )
        self.trades.append(
            {
                "trade_id": tid,
                "symbol": p.get("symbol"),
                "strategy": p["strategy"],
                "side": "LONG" if p["dir"] > 0 else "SHORT",
                "opened_ms": p["opened_ms"],
                "closed_ms": ts_ms,
                "entry": p["entry"],
                "exit": exit_px,
                "principal": round(p["principal"], 6),
                "pnl": round(pnl, 6),
                "exit_reason": reason,
                "decision_entry_sha256": p["decision_id"],
                "group": p.get("group", tid),
                "add_no": p.get("add_no", 0),
                "case_id": p["case_id"],
                "risk_pct": round(p["risk_pct"], 5),
                "risk_factors": p["risk_factors"],
                "r_multiple": round(pnl / p["risk_usd"], 4)
                if p["risk_usd"] > 0
                else 0.0,
            }
        )

    def try_open(self, line, case_rows_1h, as_of_ms):
        cfg, action = self.cfg, line["decision"]["action"]
        direction = 1 if action == "ENTER_LONG" else -1
        strat = line["strategy"]["id"]
        sym = line["case"]["symbol"]
        if any(
            o["strategy"] == strat
            and o["dir"] == direction
            and o.get("symbol", sym) == sym
            for o in self.pending.values()
        ):
            return self._refuse("ORDER_PENDING_SAME_STRATEGY_SIDE")
        same = [
            (tid, p)
            for tid, p in self.open.items()
            if p["strategy"] == strat
            and p["dir"] == direction
            and p.get("symbol", sym) == sym
        ]
        group, add_no = None, 0
        if same and cfg.one_per_strategy_side:
            if not cfg.pyramiding:
                return self._refuse("ALREADY_OPEN_SAME_STRATEGY_SIDE")
            base_tid, base = next(
                ((t, p) for t, p in same if p.get("add_no", 0) == 0), same[0]
            )
            group = base.get("group", base_tid)
            add_no = 1 + max(p.get("add_no", 0) for _, p in same)
            if add_no > cfg.max_adds:
                return self._refuse("MAX_ADDS_REACHED")
            ref_now = float(case_rows_1h[-1]["close"])
            r_now = (ref_now - base["entry"]) * direction / base["stop_dist"]
            if r_now < cfg.add_min_r:
                return self._refuse("ADD_NOT_IN_PROFIT")
        if len(self.open) + len(self.pending) >= cfg.max_open:
            return self._refuse("MAX_OPEN_REACHED")
        if (
            cfg.max_per_asset
            and sum(
                1
                for x in (*self.open.values(), *self.pending.values())
                if x.get("symbol", sym) == sym
            )
            >= cfg.max_per_asset
        ):
            return self._refuse("MAX_PER_ASSET_REACHED")
        if (sym, strat) in self.benched:
            return self._refuse("STRATEGY_BENCHED")
        if sym in self.stale:
            return self._refuse("STALE_DATA")
        if (
            cfg.min_quote_volume_24h
            and self.liquidity.get(sym, float("inf")) < cfg.min_quote_volume_24h
        ):
            return self._refuse("LOW_LIQUIDITY")
        if cfg.max_correlated:
            peers = {
                x.get("symbol")
                for x in (*self.open.values(), *self.pending.values())
                if x["dir"] == direction and x.get("symbol") not in (None, sym)
            }
            close = [
                b
                for b in peers
                if (self.corr.get(tuple(sorted((sym, b)))) or 0.0) >= cfg.corr_threshold
            ]
            if len(close) >= cfg.max_correlated:
                return self._refuse("CORRELATION_CAP")
        day = as_of_ms // 86_400_000
        if (
            self.day_realized.get(day, 0.0)
            <= -cfg.daily_loss_limit_pct * cfg.initial_capital
        ):
            return self._refuse("DAILY_LOSS_LIMIT")
        loss = self.day_loss_pct(day, self.marks) if cfg.daily_equity_guard else None
        if loss is not None and loss >= cfg.daily_loss_limit_pct:
            return self._refuse("DAILY_EQUITY_LOSS")
        atr = _atr(case_rows_1h)
        if not atr:
            return self._refuse("ATR_UNKNOWN")
        ref = float(case_rows_1h[-1]["close"])
        limit = cfg.entry_mode == "LIMIT"
        if limit:
            entry = ref - direction * cfg.limit_offset_atr * atr
            fee_rate = cfg.maker_fee_rate
        else:
            slip = ref * cfg.slippage_bp / 10_000
            entry = ref + slip if direction > 0 else ref - slip
            fee_rate = cfg.fee_rate
        stop_dist = cfg.stop_atr_mult * atr
        self.marks[sym] = ref
        equity_now = self.equity(self.marks if cfg.max_per_asset else ref)
        risk, factors = self.risk_for(strat, case_rows_1h, equity_now)
        if add_no:
            risk *= cfg.add_risk_mult
        if cfg.max_total_risk_pct:
            used = sum(
                x["risk_usd"] for x in (*self.open.values(), *self.pending.values())
            )
            if used + equity_now * risk > cfg.max_total_risk_pct * equity_now:
                return self._refuse("RISK_BUDGET_FULL")
        free = self.cash - self.reserved()
        principal = min(
            equity_now * risk * entry / stop_dist,
            equity_now * cfg.max_position_pct,
            free / (1 + fee_rate) * (1 - 1e-9),
        )
        if principal <= 1.0:
            return self._refuse("NO_CASH")
        self.n_orders += 1
        order = {
            "order_id": f"{self.name}-O{self.n_orders}",
            "dir": direction,
            "limit": entry,
            "principal": principal,
            "fee_rate": fee_rate,
            "sl": entry - direction * stop_dist,
            "tp": entry + direction * cfg.reward_r * stop_dist,
            "placed_ms": as_of_ms,
            "reprices": 0,
            "strategy": strat,
            "symbol": line["case"]["symbol"],
            "decision_id": line["entry_sha256"],
            "case_id": line["case"]["case_id"],
            "risk_pct": risk,
            "risk_factors": factors,
            "risk_usd": equity_now * risk,
            "stop_dist": stop_dist,
            "group": group,
            "add_no": add_no,
        }
        if limit:
            order["edge0"] = self._edge(order)
            self.pending[order["order_id"]] = order
            self._log("PLACE", order, as_of_ms, entry)
            return None
        return self._fill(order, entry, as_of_ms)

    # --- ordres limite -----------------------------------------------------------------------
    def _edge(self, o):
        """(gain net jusqu'à l'objectif, risque net jusqu'au stop), frais d'entrée maker et de sortie inclus."""
        fee = o["fee_rate"] * o["limit"]
        reward = (
            (o["tp"] - o["limit"]) * o["dir"] - fee - self.cfg.maker_fee_rate * o["tp"]
        )
        risk = (o["limit"] - o["sl"]) * o["dir"] + fee + self.cfg.fee_rate * o["sl"]
        return reward / risk if risk > 0 and reward > 0 else 0.0

    def _low_edge(self, o):
        e = self._edge(o)
        return e <= 0 or e < self.cfg.min_edge_keep * o.get("edge0", e)

    def estimated_loss(self, o) -> float:
        """Perte si l'ordre est rempli à sa limite puis sort au stop : écart, glissement de sortie, frais d'entrée
        et de sortie (mêmes règles que _close). Un écart de prix au-delà du stop peut la dépasser."""
        qty = o["principal"] / o["limit"]
        exit_px = o["sl"] * (1 - o["dir"] * self.cfg.slippage_bp / 10_000)
        return (
            qty * (o["limit"] - exit_px) * o["dir"]
            + o["principal"] * o["fee_rate"]
            + qty * exit_px * self.cfg.fee_rate
        )

    def reserved(self) -> float:
        return sum(o["principal"] * (1 + o["fee_rate"]) for o in self.pending.values())

    def _log(self, intent, o, ts_ms, price, reason=None):
        extra = {}
        if intent == "PLACE":
            extra = {
                "stop": o["sl"],
                "target": o["tp"],
                "risk_usd": o["risk_usd"],
                "estimated_loss_usd": self.estimated_loss(o),
            }
        self.order_log.append(
            {
                **extra,
                "order_id": o["order_id"],
                "symbol": o.get("symbol"),
                "intent": intent,
                "ts_ms": ts_ms,
                "side": "BUY" if o["dir"] > 0 else "SELL",
                "position_side": "LONG" if o["dir"] > 0 else "SHORT",
                "price": price,
                "principal": o["principal"],
                "strategy": o["strategy"],
                "decision_id": o["decision_id"],
                "reprices": o["reprices"],
                "add_no": o["add_no"],
                "reason": reason,
            }
        )

    def fill_pending(self, candle, close_ts_ms, symbol=None):
        """Un ordre placé au tick précédent est rempli si la bougie suivante atteint sa limite.

        Exécution réaliste (si configurée) : il faut traverser la limite de fill_through_bp ;
        une ouverture déjà au-delà remplit au prix d'ouverture (meilleur) ; la taille est plafonnée
        à max_volume_share du volume de la bougie, le reste est retiré (PARTIAL)."""
        cfg = self.cfg
        hi, lo = float(candle["high"]), float(candle["low"])
        op = float(candle.get("open", candle["close"]))
        vol_quote = float(candle.get("volume", 0.0)) * float(candle["close"])
        for oid, o in list(self.pending.items()):
            if symbol is not None and o.get("symbol", symbol) != symbol:
                continue
            if o["placed_ms"] >= close_ts_ms:
                continue
            thr = o["limit"] * cfg.fill_through_bp / 10_000
            if o["dir"] > 0:
                touched = lo < o["limit"] - thr if thr else lo <= o["limit"]
                price = min(o["limit"], op) if cfg.gap_fills else o["limit"]
            else:
                touched = hi > o["limit"] + thr if thr else hi >= o["limit"]
                price = max(o["limit"], op) if cfg.gap_fills else o["limit"]
            if not touched:
                continue
            del self.pending[oid]
            partial = None
            if cfg.max_volume_share:
                cap = cfg.max_volume_share * vol_quote
                if cap < o["principal"]:
                    partial = round(o["principal"] - cap, 2)
                    o = dict(o, principal=cap)
            if o["principal"] <= 1.0:
                self._cancel_popped(o, close_ts_ms, "NO_LIQUIDITY", price)
                continue
            self._log("FILL", o, close_ts_ms, price, "PARTIAL" if partial else None)
            self._fill(o, price, close_ts_ms)
            if partial:
                self._refuse("PARTIAL_FILL")

    def _cancel(self, oid, ts_ms, reason, mark):
        self._cancel_popped(self.pending.pop(oid), ts_ms, reason, mark)

    def _cancel_popped(self, o, ts_ms, reason, mark):
        oid = o["order_id"]
        self._log("CANCEL", o, ts_ms, o["limit"], reason)
        self.cancelled.append(
            {
                "order_id": oid,
                "symbol": o.get("symbol"),
                "strategy": o["strategy"],
                "side": "LONG" if o["dir"] > 0 else "SHORT",
                "placed_ms": o["placed_ms"],
                "cancelled_ms": ts_ms,
                "limit": o["limit"],
                "mark": mark,
                "reprices": o["reprices"],
                "reason": reason,
                "add_no": o["add_no"],
                "decision_entry_sha256": o["decision_id"],
            }
        )

    def review_pending(
        self, decisions: dict, mark: float, as_of_ms: int, meo_status=None, symbol=None
    ):
        """Revue horaire de chaque ordre en attente : tient, se déplace ou se retire (motif journalisé)."""
        cfg = self.cfg
        for oid, o in list(self.pending.items()):
            if symbol is not None and o.get("symbol", symbol) != symbol:
                continue
            if o["placed_ms"] >= as_of_ms:
                continue
            want = "ENTER_LONG" if o["dir"] > 0 else "ENTER_SHORT"
            if decisions.get(o["strategy"]) != want:
                self._cancel(oid, as_of_ms, "SIGNAL_INVALID", mark)
            elif meo_status is not None and meo_status != "VERIFIED":
                self._cancel(oid, as_of_ms, "MEO_ANOMALY", mark)
            elif as_of_ms - o["placed_ms"] >= cfg.limit_ttl_h * H:
                self._cancel(oid, as_of_ms, "EXPIRED", mark)
            elif o["reprices"] < cfg.max_reprices:
                o["limit"] = o["limit"] + (mark - o["limit"]) / 2
                o["reprices"] += 1
                self._log("MOVE", o, as_of_ms, o["limit"], "LIQUIDITY")
                if self._low_edge(o):
                    self._cancel(oid, as_of_ms, "LOW_EDGE", mark)

    def _fill(self, o, entry, ts_ms):
        cfg, direction = self.cfg, o["dir"]
        principal = min(o["principal"], self.cash / (1 + o["fee_rate"]) * (1 - 1e-9))
        if principal <= 1.0:
            return self._refuse("NO_CASH")
        entry_fee = principal * o["fee_rate"]
        tid = f"{self.name}-{len(self.trades) + len(self.open) + 1}"
        while tid in self.open:
            tid += "b"
        group = o["group"] or tid
        self.cash -= principal + entry_fee
        self.fees += entry_fee
        self.open[tid] = {
            "dir": direction,
            "symbol": o["symbol"],
            "entry": entry,
            "principal": principal,
            "entry_fee": entry_fee,
            "sl": o["sl"]
            if cfg.entry_mode == "LIMIT"
            else entry - direction * o["stop_dist"],
            "tp": o["tp"]
            if cfg.entry_mode == "LIMIT"
            else entry + direction * cfg.reward_r * o["stop_dist"],
            "opened_ms": ts_ms,
            "strategy": o["strategy"],
            "decision_id": o["decision_id"],
            "case_id": o["case_id"],
            "risk_pct": o["risk_pct"],
            "risk_factors": o["risk_factors"],
            "risk_usd": o["risk_usd"],
            "stop_dist": o["stop_dist"],
            "group": group,
            "add_no": o["add_no"],
            "order_id": o["order_id"],
        }
        if o["add_no"]:  # stop du groupe au prix d'entrée initial (jamais reculé)
            be = self.open[group]["entry"] if group in self.open else entry
            for p in self.open.values():
                if p.get("group") == group:
                    p["sl"] = max(p["sl"], be) if direction > 0 else min(p["sl"], be)
        self._ev(
            LedgerEventType.POSITION_OPENED,
            ts_ms / 1000,
            tid,
            o["decision_id"],
            {
                "source_order_id": o["order_id"],
                "symbol": o["symbol"],
                "side": "LONG" if direction > 0 else "SHORT",
                "principal": principal,
                "entry_price": entry,
                "entry_fee": entry_fee,
                "strategy": o["strategy"],
                "group": group,
                "add_no": o["add_no"],
            },
        )
        return None

    def summary(self, last_mark):
        state = project(self.events)
        if abs(state.realized_pnl - self.realized) > 1e-6:
            raise AssertionError(
                f"{self.name}: PnL réalisé ≠ autorité PPL ({self.realized} vs {state.realized_pnl})"
            )
        eq = [e for _, e in self.equity_curve]
        peak, mdd = float("-inf"), 0.0
        for e in eq:
            peak = max(peak, e)
            mdd = max(mdd, (peak - e) / peak if peak > 0 else 0.0)
        wins = [t["pnl"] for t in self.trades if t["pnl"] > 0]
        losses = [t["pnl"] for t in self.trades if t["pnl"] <= 0]
        reasons = {}
        for t in self.trades:
            reasons[t["exit_reason"]] = reasons.get(t["exit_reason"], 0) + 1
        final_eq = self.equity(last_mark)
        return {
            "initial_capital": self.cfg.initial_capital,
            "final_equity_marked": round(final_eq, 2),
            "roi_pct": round((final_eq / self.cfg.initial_capital - 1) * 100, 3),
            "realized_pnl_ppl": round(state.realized_pnl, 2),
            "fees_paid_ppl": round(state.fees_paid, 2),
            "max_drawdown_pct": round(mdd * 100, 3),
            "closed_trades": len(self.trades),
            "still_open": len(self.open),
            "win_rate": round(len(wins) / len(self.trades), 4) if self.trades else None,
            "avg_win": round(sum(wins) / len(wins), 2) if wins else None,
            "avg_loss": round(sum(losses) / len(losses), 2) if losses else None,
            "exit_reasons": dict(sorted(reasons.items())),
            "refused_entries": dict(sorted(self.refused.items())),
        }


def simulate(lines, candles, cfg: CapitalConfig, code_sha="UNKNOWN") -> dict:
    head, rows = lines[0], lines[1:]
    if head.get("candles", {}).get("sha256") != candles.sha256:
        raise ValueError("les bougies ne sont pas celles du journal")
    one_h = candles.timeframes["1h"]
    by_close = {r["ts_ms"] + H: i for i, r in enumerate(one_h)}
    by_time: dict = {}
    for line in rows:
        by_time.setdefault(line["case"]["as_of_ms"], []).append(line)
    sids = sorted({line["strategy"]["id"] for line in rows})
    books = {sid: Portfolio(sid, cfg, code_sha) for sid in sids}
    books["ALL"] = Portfolio("ALL", cfg, code_sha)
    times = sorted(by_time)
    last_mark = None
    for t in times:
        idx = by_close.get(t)
        if idx is None:
            continue
        candle = one_h[idx]
        last_mark = float(candle["close"])
        window = one_h[max(0, idx - 95) : idx + 1]
        for b in books.values():
            b.fill_pending(
                candle, t
            )  # ordres limite : sans cela aucun ne se remplit (mode LIMIT)
            b.manage(candle, t)
        decisions = {}
        for line in by_time[t]:
            decisions[line["strategy"]["id"]] = line["decision"]["action"]
        for sid, b in books.items():
            want = decisions if sid == "ALL" else {sid: decisions.get(sid)}
            b.review_pending(want, float(candle["close"]), t)
        for line in sorted(by_time[t], key=lambda x: x["strategy"]["id"]):
            if line["decision"]["action"] in ("ENTER_LONG", "ENTER_SHORT"):
                books[line["strategy"]["id"]].try_open(line, window, t)
                books["ALL"].try_open(line, window, t)
        for b in books.values():
            b.equity_curve.append((t, b.equity(last_mark)))
    body = {
        "schema": CAPITAL_REPORT_SCHEMA,
        "nature": "RESEARCH_SIMULATION",
        "execution_authority": False,
        "run_id": head["run_id"],
        "journal_tail_sha256": lines[-1]["entry_sha256"],
        "candles": head["candles"],
        "config": asdict(cfg),
        "accounting_authority": "paper_trading.paper_portfolio_ledger.project",
        "assumptions": [
            "stop before target when both inside one candle",
            "fills at hourly close ± slippage",
            "no funding/borrow cost for shorts",
            "single venue fees, no partial fills",
        ],
        "first_as_of_ms": times[0] if times else None,
        "last_as_of_ms": times[-1] if times else None,
        "portfolios": {k: b.summary(last_mark) for k, b in books.items()},
    }
    body["report_sha256"] = sha256(encode(body))
    trades = [
        {"schema": CAPITAL_JOURNAL_SCHEMA, "portfolio": k, **t}
        for k, b in books.items()
        for t in b.trades
    ]
    return {"report": body, "trades": trades}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="research.decision_lab.capital")
    p.add_argument("--journal", required=True)
    p.add_argument("--candles", required=True)
    p.add_argument("--out")
    p.add_argument("--code-sha", default="UNKNOWN")
    args = p.parse_args(argv)
    lines = journal.read(args.journal)
    problems = journal.verify_chain(lines)
    if problems:
        print("JOURNAL-INVALIDE\n" + "\n".join(problems))
        return 1
    candles = inputs.load_candles(args.candles)
    out = Path(args.out) if args.out else Path(args.journal).parent
    out.mkdir(parents=True, exist_ok=True)
    for mode in ("FIXED", "ADAPTIVE"):
        res = simulate(lines, candles, CapitalConfig(risk_mode=mode), args.code_sha)
        tag = mode.lower()
        (out / f"capital-report-{tag}.json").write_bytes(encode(res["report"]) + b"\n")
        (out / f"capital-journal-{tag}.jsonl").write_bytes(
            b"".join(encode(t) + b"\n" for t in res["trades"])
        )
        print(
            f"== {mode} capital-report-{tag}.json sha256={res['report']['report_sha256']}"
        )
        for k, v in res["report"]["portfolios"].items():
            print(
                f"{k:9s} ROI {v['roi_pct']:>8}%  DD {v['max_drawdown_pct']:>7}%  trades {v['closed_trades']:>4}  "
                f"win {v['win_rate']}  frais {v['fees_paid_ppl']}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
