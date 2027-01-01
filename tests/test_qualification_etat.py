"""Contrat de qualité : un défaut ne se cache pas, un zéro se prouve."""

import pytest

from research.qualification.etat import DEPUIS_CAT, Etat, Mesure, observee

BASE = {"mesure": "F05-M01", "exchange": "OKX", "instrument": "BTC_USDT", "version": "essai/1"}


def test_zero_and_unknown_are_two_things():
    assert Mesure(**BASE, valeur=0.0, etat=observee(0.0)).fiable and observee(2.0) is Etat.VALIDE
    unknown = Mesure(**BASE, valeur=None, etat=Etat.INCONNU, motif="jamais lu")
    assert not unknown.fiable and unknown.document()["valeur"] is None and unknown.document()["reception_ms"] is None


@pytest.mark.parametrize("bad", [
    {"valeur": 0.0, "etat": Etat.VALIDE}, {"valeur": 1.0, "etat": Etat.ZERO_OBSERVE}, {"valeur": None, "etat": Etat.VALIDE},
    {"valeur": 0.0, "etat": Etat.ABSENTE, "motif": "x"}, {"valeur": 1.0, "etat": Etat.INCONNU, "motif": "x"},
    {"valeur": 1.0, "etat": Etat.PERIMEE}, {"valeur": float("nan"), "etat": Etat.VALIDE}, {"valeur": True, "etat": Etat.VALIDE},
    {"valeur": 1.0, "etat": Etat.VALIDE, "couverture": 1.2},
    {"valeur": 1.0, "etat": Etat.VALIDE, "evenement_ms": 10_000, "disponible_ms": 4_000},
])  # fmt: skip
def test_a_dishonest_measure_is_refused(bad):
    with pytest.raises(ValueError):
        Mesure(**BASE, **bad)


def test_a_partial_value_stays_visible_but_never_reliable():
    held = Mesure(**BASE, valeur=0.0, etat=Etat.INCOMPLETE, motif="une minute coupée", couverture=0.4)
    assert held.valeur == 0.0 and not held.fiable
    assert set(DEPUIS_CAT.values()) <= set(Etat) and DEPUIS_CAT["UNKNOWN"] is Etat.INCONNU
