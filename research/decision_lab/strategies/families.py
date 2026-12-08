"""MDL-3 — familles de stratégies construites sur les pièces existantes (FeatureEngineer, régimes).

Chaque famille porte des paramètres FIXES, déclarés au manifeste, choisis par convention de marché
(RSI 30/70, Bollinger 20/2σ, EMA 20/50, canal 24 h) : aucun n'a été ajusté sur les données (pas de
calibration, CLAUDE.md §2). Le but est de comparer des COMPORTEMENTS, pas de trouver la meilleure.
"""

from __future__ import annotations

from research.decision_lab.strategies.base import Decision, Strategy


def _features(candles):
    from quant_hedge_ai.agents.intelligence.feature_engineer import FeatureEngineer

    return FeatureEngineer().extract_features(candles)


def _ema(values, period):
    k, out = 2 / (period + 1), values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def _trend_4h(case, period=50):
    """+1 si la dernière clôture 4h est au-dessus de son EMA50, -1 en dessous, None si trop court."""
    rows = case.mtf_candles.get("4h") or []
    if len(rows) < period:
        return None
    closes = [float(r["close"]) for r in rows]
    ema = _ema(closes, period)
    return 1 if closes[-1] > ema else -1 if closes[-1] < ema else 0


def _need_1h(case, n):
    rows = case.mtf_candles.get("1h") or []
    return rows if len(rows) >= n else None


class TrendFollowing(Strategy):
    """S-MOM-1 : suit la tendance. Achète quand 1h et 4h montent ensemble, vend quand ils baissent ensemble."""

    id, version, family, uses = "S-MOM-1", "1", "TREND_FOLLOWING", ("candles",)
    MOMENTUM_MIN = 0.01  # variation sur la fenêtre 1h (96 h)

    def params(self):
        return {
            "features": "FeatureEngineer(1h)",
            "trend": "close 4h vs EMA50 4h",
            "ema": "EMA20>EMA50 1h",
            "momentum_min": self.MOMENTUM_MIN,
        }

    def decide(self, case):
        rows, trend = _need_1h(case, 50), _trend_4h(case)
        if rows is None or trend is None:
            return Decision("ABSTAIN", ("INSUFFICIENT_HISTORY",))
        f = _features(rows)
        d = {
            "momentum": f["momentum"],
            "ema_bullish": f["ema_bullish"],
            "trend_4h": trend,
        }
        if trend > 0 and f["ema_bullish"] and f["momentum"] > self.MOMENTUM_MIN:
            return Decision(
                "ENTER_LONG", ("TREND_4H_UP", "EMA_1H_UP", "MOMENTUM_UP"), details=d
            )
        if trend < 0 and not f["ema_bullish"] and f["momentum"] < -self.MOMENTUM_MIN:
            return Decision(
                "ENTER_SHORT",
                ("TREND_4H_DOWN", "EMA_1H_DOWN", "MOMENTUM_DOWN"),
                details=d,
            )
        return Decision("NO_ENTRY", ("NO_ALIGNED_TREND",), details=d)


class MeanReversion(Strategy):
    """S-MR-1 : retour à la moyenne assumé, mais jamais contre une tendance 4h établie."""

    id, version, family, uses = "S-MR-1", "1", "MEAN_REVERSION", ("candles",)
    RSI_LOW, RSI_HIGH, BB_LOW, BB_HIGH = 30.0, 70.0, 0.1, 0.9

    def params(self):
        return {
            "rsi": [self.RSI_LOW, self.RSI_HIGH],
            "bb_pct": [self.BB_LOW, self.BB_HIGH],
            "trend_filter": "no long if close 4h < EMA50 4h, no short if above",
        }

    def decide(self, case):
        rows, trend = _need_1h(case, 50), _trend_4h(case)
        if rows is None or trend is None:
            return Decision("ABSTAIN", ("INSUFFICIENT_HISTORY",))
        f = _features(rows)
        d = {"rsi": f["rsi"], "bb_pct": f["bb_pct"], "trend_4h": trend}
        if f["rsi"] < self.RSI_LOW and f["bb_pct"] < self.BB_LOW:
            if trend < 0:
                return Decision("NO_ENTRY", ("OVERSOLD_BUT_TREND_4H_DOWN",), details=d)
            return Decision(
                "ENTER_LONG", ("RSI_OVERSOLD", "BELOW_LOWER_BAND"), details=d
            )
        if f["rsi"] > self.RSI_HIGH and f["bb_pct"] > self.BB_HIGH:
            if trend > 0:
                return Decision("NO_ENTRY", ("OVERBOUGHT_BUT_TREND_4H_UP",), details=d)
            return Decision(
                "ENTER_SHORT", ("RSI_OVERBOUGHT", "ABOVE_UPPER_BAND"), details=d
            )
        return Decision("NO_ENTRY", ("NO_EXTREME",), details=d)


class VolatilityBreakout(Strategy):
    """S-VOL-1 : cassure du canal des 24 dernières heures closes, si la volatilité s'élargit."""

    id, version, family, uses = "S-VOL-1", "1", "VOLATILITY_BREAKOUT", ("candles",)
    CHANNEL_H, ATR_EXPANSION = 24, 1.0

    def params(self):
        return {
            "channel_hours": self.CHANNEL_H,
            "atr_ratio_vs_window": f">= {self.ATR_EXPANSION} x median",
        }

    def decide(self, case):
        rows = _need_1h(case, self.CHANNEL_H + 30)
        if rows is None:
            return Decision("ABSTAIN", ("INSUFFICIENT_HISTORY",))
        last, prior = rows[-1], rows[-1 - self.CHANNEL_H : -1]
        hi, lo, close = (
            max(float(r["high"]) for r in prior),
            min(float(r["low"]) for r in prior),
            float(last["close"]),
        )
        ranges = sorted((float(r["high"]) - float(r["low"])) for r in rows[-30:-1])
        median_range = ranges[len(ranges) // 2]
        expanding = (
            median_range > 0
            and (float(last["high"]) - float(last["low"]))
            >= self.ATR_EXPANSION * median_range
        )
        d = {
            "close": close,
            "channel_high": hi,
            "channel_low": lo,
            "range_expanding": expanding,
        }
        if close > hi:
            if not expanding:
                return Decision(
                    "NO_ENTRY", ("BREAKOUT_UP_WITHOUT_EXPANSION",), details=d
                )
            return Decision(
                "ENTER_LONG", ("CLOSE_ABOVE_24H_HIGH", "RANGE_EXPANDING"), details=d
            )
        if close < lo:
            if not expanding:
                return Decision(
                    "NO_ENTRY", ("BREAKOUT_DOWN_WITHOUT_EXPANSION",), details=d
                )
            return Decision(
                "ENTER_SHORT", ("CLOSE_BELOW_24H_LOW", "RANGE_EXPANDING"), details=d
            )
        return Decision("NO_ENTRY", ("INSIDE_24H_CHANNEL",), details=d)


class AdvisorBaselineMeoGated(Strategy):
    """S-ADV-1M : S-ADV-1 inchangé, mais s'abstient sans contexte MEO vérifié et sain."""

    id, version, family, uses = (
        "S-ADV-1M",
        "1",
        "MTF_INDICATOR_VOTE+MEO_GATE",
        ("candles", "meo"),
    )

    def __init__(self):
        from research.decision_lab.strategies.s_adv_1 import AdvisorBaseline

        self._inner = AdvisorBaseline()

    def params(self):
        return {
            "inner": "S-ADV-1",
            "gate": "meo_status VERIFIED, aligned, no source_errors",
        }

    def decide(self, case):
        if case.meo_status != "VERIFIED" or case.meo is None:
            return Decision("ABSTAIN", ("MEO_CONTEXT_UNKNOWN",))
        doc = case.meo.doc
        if doc.get("source_errors"):
            return Decision("ABSTAIN", ("MEO_SOURCE_ERRORS",))
        if doc.get("aligned") is not True:
            return Decision("ABSTAIN", ("MEO_NOT_ALIGNED",))
        inner = self._inner.decide(case)
        return Decision(
            inner.action, ("MEO_CONTEXT_OK", *inner.reasons), inner.score, inner.details
        )
