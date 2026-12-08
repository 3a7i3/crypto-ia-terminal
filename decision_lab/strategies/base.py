"""Contrat d'une stratégie du banc : decide(case) -> Decision, sans effet de bord."""

from __future__ import annotations

from dataclasses import dataclass, field

# Intention seulement : le banc n'envoie jamais d'ordre. ABSTAIN = la stratégie ne peut pas juger
# (donnée manquante ou invalide) ; ce n'est pas un NO_ENTRY (UNKNOWN ≠ 0).
ACTIONS = ("ENTER_LONG", "ENTER_SHORT", "NO_ENTRY", "ABSTAIN")


@dataclass(frozen=True)
class Decision:
    action: str
    reasons: tuple
    score: float | None = None
    details: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.action not in ACTIONS:
            raise ValueError(f"action inconnue : {self.action}")
        if not self.reasons:
            raise ValueError("une décision doit porter au moins un motif")

    def as_dict(self) -> dict:
        return {
            "action": self.action,
            "reasons": list(self.reasons),
            "score": self.score,
            "details": self.details,
        }


class Strategy:
    id = "BASE"
    version = "0"
    family = "UNDECLARED"
    uses = ()  # entrées lues : "candles", "meo"

    def params(self) -> dict:
        return {}

    def manifest(self) -> dict:
        return {
            "id": self.id,
            "version": self.version,
            "family": self.family,
            "uses": list(self.uses),
            "params": self.params(),
        }

    def decide(self, case) -> Decision:  # pragma: no cover - interface
        raise NotImplementedError
