"""Contrat commun de qualité : ce qu'une mesure sait, ce qu'elle ignore, et pourquoi. Aucun lien avec une décision.

Neuf états, sans score global : une seule défaillance suffit à retirer une valeur, et elle reste nommée. Les mots déjà en
usage dans CAT gardent leur sens ; ``DEPUIS_CAT`` dit seulement où ils se rangent.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from enum import Enum


class Etat(str, Enum):
    VALIDE = "VALIDE"
    ZERO_OBSERVE = "ZERO_OBSERVE"  # tout a été lu, et il n'y avait rien
    INCOMPLETE = "INCOMPLETE"  # une part a été lue : la valeur est un minimum ou un échantillon
    PERIMEE = "PERIMEE"
    ABSENTE = "ABSENTE"  # attendue, jamais reçue
    CONTRADICTOIRE = "CONTRADICTOIRE"  # deux sources, ou la valeur et son propre passé, ne s'accordent pas
    PERTE = "PERTE"  # perte démontrée : numéro manquant, coupure, écart avec l'officiel
    NON_COUVERT = "NON_COUVERT"  # l'exchange ou le contrat n'est pas dans le périmètre
    INCONNU = "INCONNU"  # rien ne permet de trancher

    def __str__(self) -> str:
        return self.value


FIABLES = frozenset({Etat.VALIDE, Etat.ZERO_OBSERVE})
SANS_VALEUR = frozenset({Etat.ABSENTE, Etat.NON_COUVERT, Etat.INCONNU})

DEPUIS_CAT = {
    "OK": Etat.VALIDE, "STALE": Etat.PERIMEE, "PARTIAL": Etat.INCOMPLETE, "MISSING": Etat.ABSENTE, "NOT_AVAILABLE": Etat.ABSENTE,
    "NOT_COVERED": Etat.NON_COUVERT, "GAP": Etat.PERTE, "LOSS": Etat.PERTE, "INVALID": Etat.CONTRADICTOIRE,
    "UNRESOLVED": Etat.INCONNU, "UNKNOWN": Etat.INCONNU,
}  # fmt: skip


@dataclass(frozen=True)
class Mesure:
    """Une valeur et tout ce qui permet d'en douter. Un champ inconnu reste ``None`` : il n'est jamais deviné."""

    mesure: str  # identifiant du registre, par exemple F05-M01
    exchange: str
    instrument: str
    valeur: float | None
    etat: Etat
    version: str  # version du calcul
    unite: str | None = None
    contrat: str | None = None  # perpétuel, comptant…
    source: str | None = None
    numero: str | None = None  # identifiant natif
    evenement_ms: int | None = None  # heure de l'exchange
    reception_ms: int | None = None
    traitement_ms: int | None = None
    publication_ms: int | None = None
    disponible_ms: int | None = None  # premier instant où un lecteur pouvait la connaître
    age_ms: int | None = None
    couverture: float | None = None
    motif: str | None = None
    depuis_ms: int | None = None  # début du défaut
    preuve: str | None = None
    causes: tuple[str, ...] = field(default=())  # mesures dont le défaut a été hérité

    def __post_init__(self):
        value = self.valeur
        if value is not None and (isinstance(value, bool) or not math.isfinite(value)):
            raise ValueError("valeur non finie")
        if (self.etat is Etat.ZERO_OBSERVE) != (value == 0 and self.etat in FIABLES):
            raise ValueError("un zéro fiable est ZERO_OBSERVE, et rien d'autre ne l'est")
        if self.etat is Etat.VALIDE and value is None:
            raise ValueError("VALIDE sans valeur")
        if self.etat in SANS_VALEUR and value is not None:
            raise ValueError(f"{self.etat} ne porte pas de valeur")
        if self.etat not in FIABLES and not self.motif:
            raise ValueError("un défaut exige un motif")
        if self.couverture is not None and not 0 <= self.couverture <= 1:
            raise ValueError("couverture")
        if self.evenement_ms is not None and self.disponible_ms is not None and self.disponible_ms < self.evenement_ms - 5_000:
            raise ValueError("disponible avant l'événement")  # cinq secondes : les horloges ne sont pas alignées

    @property
    def fiable(self) -> bool:
        return self.etat in FIABLES

    def document(self) -> dict:
        return {**asdict(self), "etat": str(self.etat), "causes": list(self.causes), "fiable": self.fiable}


def observee(value: float) -> Etat:
    """État d'une valeur entièrement lue."""
    return Etat.ZERO_OBSERVE if value == 0 else Etat.VALIDE
