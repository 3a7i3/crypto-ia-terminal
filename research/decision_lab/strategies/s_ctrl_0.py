"""S-CTRL-0 : témoin. N'entre jamais. Sert à vérifier le banc (plusieurs stratégies, même journal)."""

from research.decision_lab.strategies.base import Decision, Strategy


class NeverEnter(Strategy):
    id = "S-CTRL-0"
    version = "1"
    family = "CONTROL"
    uses = ()

    def decide(self, case) -> Decision:
        return Decision("NO_ENTRY", ("CONTROL_NEVER_ENTERS",))
