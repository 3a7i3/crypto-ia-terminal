"""Ce qu'on sait vraiment d'un flux relu : trous des transactions en heure de l'exchange, et âge des carnets.

Une coupure est écrite à l'heure de la machine, alors que les transactions portent celle de l'exchange. Quand la machine lit en
retard, ce qui attendait dans la connexion est perdu avec elle : le trou commence à la dernière transaction reçue, pas à la coupure.
"""

from __future__ import annotations

# Borne technique, pas un seuil validé : un carnet plus vieux que le pas du relevé ne décrit plus cette seconde.
STALE_MS = 1_000


def stale(row: list, limit_ms: int = STALE_MS) -> bool:
    """Vrai si le carnet ``b`` était périmé au moment du relevé. Les horloges ne sont pas alignées (lignes ``c``).

    Une heure trop loin dans le futur ne prouve aucune fraîcheur : sans cette règle, une seule date fausse la donnait pour longtemps."""
    return abs(row[1] - row[3]) > limit_ms


def cuts_trades(row: list) -> bool:
    """Une fermeture ``x`` emporte des transactions. ``message manquant`` : l'exchange a jeté des messages de cette connexion,
    et rien ne dit qu'il n'a jeté que ceux du carnet."""
    return row[0] == "x" and (row[3] == "transactions" or row[4] == "message manquant")


class Trades:
    """Transactions d'un exchange, dans l'ordre d'écriture : jusqu'où elles sont lues, et ce qui manque.

    Un trou va de la dernière transaction reçue avant lui à la première reçue après : c'est un majorant."""

    def __init__(self):
        self.last = float("-inf")
        self.cut: float | None = None
        self.gaps: list[tuple[float, float]] = []

    def take(self, row: list) -> None:
        if row[0] == "t":
            if self.cut is not None and row[1] > self.cut:  # une vieille transaction renvoyée à la reprise ne ferme pas le trou
                self.gaps.append((self.cut, row[1]))
                self.cut = None
            heard = row[7] if len(row) > 7 and row[7] is not None else row[1]
            self.last = max(self.last, min(row[1], heard))  # une date future ne prouve pas que tout a été lu jusque-là
        elif self.cut is None and (row[3] == "transactions" if row[0] == "o" else cuts_trades(row)):
            self.cut = self.last  # ``o`` sans ``x`` : arrêt brutal, ou début de l'historique

    def known(self, start_ms: int, end_ms: int) -> bool:
        """Vrai si toutes les transactions de ``[start_ms, end_ms[`` ont été lues."""
        if self.last < end_ms or (self.cut is not None and self.cut < end_ms):
            return False
        return not any(first < end_ms and after > start_ms for first, after in self.gaps)
