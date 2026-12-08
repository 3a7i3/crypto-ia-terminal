"""S-ADV-1 : baseline = moteur d'entrée de l'ancien Advisor (LiveSignalEngine), rejoué tel quel.

Reproduit l'appel de core/advisor_loop.py : LiveSignalEngine() sans stratégie (RSI 14, 30/70 par défaut),
features = FeatureEngineer.extract_features(bougies 1h), memory_sharpe=None (mémoire stratégique en mode
passif), décision d'entrée = signal actionnable (BUY/SELL confirmé) et score ≥ min_score (70).
Hors périmètre, NON reproduit : les portes en aval (no-trade layer, portfolio brain, arbitre V2, gate,
personnalités MetaStrategy qui ne fixent que TP/SL/taille). Aucun paramètre du moteur n'est modifié.
"""

from __future__ import annotations

import os

from research.decision_lab.strategies.base import Decision, Strategy

_ENV_KNOBS = ("SIGNAL_MIN_SCORE", "LSE_MTF_MIN_STRENGTH", "LSE_MTF_MIN_AGREE")


class AdvisorBaseline(Strategy):
    id = "S-ADV-1"
    version = "1"
    family = "MTF_INDICATOR_VOTE"
    uses = ("candles",)

    def __init__(self):
        from quant_hedge_ai.agents.execution.live_signal_engine import LiveSignalEngine

        self._engine = LiveSignalEngine()

    def params(self) -> dict:
        return {
            "engine": "quant_hedge_ai.agents.execution.live_signal_engine.LiveSignalEngine",
            "min_score": self._engine.min_score,
            "strategy": dict(self._engine.strategy),
            "memory_sharpe": None,
            "features_from": "1h",
            "env": {k: os.environ.get(k) for k in _ENV_KNOBS},
        }

    def decide(self, case) -> Decision:
        from quant_hedge_ai.agents.intelligence.feature_engineer import FeatureEngineer

        candles_1h = case.mtf_candles.get("1h") or []
        if len(candles_1h) < 20:
            return Decision(
                "ABSTAIN",
                ("INSUFFICIENT_1H_HISTORY",),
                details={"n_1h": len(candles_1h)},
            )
        features = FeatureEngineer().extract_features(candles_1h)
        r = self._engine.evaluate(
            case.symbol, case.mtf_candles, features=features, memory_sharpe=None
        )
        details = {
            "signal": r.signal,
            "regime": r.regime,
            "confirmed": r.confirmed,
            "strength": r.strength,
            "components": r.components,
        }
        if not r.actionable:
            return Decision("NO_ENTRY", ("SIGNAL_NOT_ACTIONABLE",), r.score, details)
        if r.score < self._engine.min_score:
            return Decision("NO_ENTRY", ("SCORE_BELOW_MIN",), r.score, details)
        action = "ENTER_LONG" if r.signal == "BUY" else "ENTER_SHORT"
        return Decision(
            action,
            (f"SIGNAL_{r.signal}_CONFIRMED", "SCORE_AT_OR_ABOVE_MIN"),
            r.score,
            details,
        )
