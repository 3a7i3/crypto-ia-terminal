"""Stratégies du banc MDL. Chacune décide sur un Case figé et ne fait rien d'autre."""

from decision_lab.strategies.base import ACTIONS, Decision, Strategy
from decision_lab.strategies.s_adv_1 import AdvisorBaseline
from decision_lab.strategies.s_ctrl_0 import NeverEnter

REGISTRY = {s.id: s for s in (AdvisorBaseline, NeverEnter)}

__all__ = [
    "ACTIONS",
    "REGISTRY",
    "AdvisorBaseline",
    "Decision",
    "NeverEnter",
    "Strategy",
]
