"""Stratégies du banc MDL. Chacune décide sur un Case figé et ne fait rien d'autre."""

from research.decision_lab.strategies.base import ACTIONS, Decision, Strategy
from research.decision_lab.strategies.families import (
    AdvisorBaselineMeoGated,
    MeanReversion,
    TrendFollowing,
    VolatilityBreakout,
)
from research.decision_lab.strategies.s_adv_1 import AdvisorBaseline
from research.decision_lab.strategies.s_ctrl_0 import NeverEnter

REGISTRY = {
    s.id: s
    for s in (
        AdvisorBaseline,
        NeverEnter,
        TrendFollowing,
        MeanReversion,
        VolatilityBreakout,
        AdvisorBaselineMeoGated,
    )
}

__all__ = [
    "ACTIONS",
    "REGISTRY",
    "AdvisorBaseline",
    "Decision",
    "NeverEnter",
    "Strategy",
]
