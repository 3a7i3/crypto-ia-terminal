"""V04-R5 · caractérisation du collecteur de MAIN (`observability/perp_depth.py`, blob 8d1d6f83), sans réseau.

Portée (révision A-R1) : ces tests décrivent main SEULEMENT. Ils ne disent rien du témoin R5 (blob ebcc46cc :
trois tentatives de chargement puis abandon, validation InvalidBook, lecteur R4 à 2 s) ni du service installé,
dont la version n'est pas établie. Ils ne démontrent pas la cause de l'indisponibilité Binance.
"""
import asyncio
import json
import sys
import types
from typing import ClassVar

import pytest

from observability import perp_depth


def _book(depth=50, mid=100.0, tick=0.01):
    return {"bids": [[mid - tick * (i + 1), 1.0] for i in range(depth)],
            "asks": [[mid + tick * (i + 1), 1.0] for i in range(depth)], "timestamp": None}


class FakeExchange:
    calls: ClassVar[dict] = {}

    def __init__(self, name, *, fail_load=False, stall_after=None, contract_size=1.0):
        self.name, self.fail_load, self.stall_after, self.contract_size = name, fail_load, stall_after, contract_size
        self.watched = 0
        FakeExchange.calls.setdefault(name, {"load_markets": 0, "watch": 0})

    async def load_markets(self):
        FakeExchange.calls[self.name]["load_markets"] += 1
        if self.fail_load:
            raise ConnectionError("restricted location")

    def market(self, sym):
        return {"active": True, "linear": True, "swap": True, "contractSize": self.contract_size}

    async def watch_order_book(self, sym):
        FakeExchange.calls[self.name]["watch"] += 1
        self.watched += 1
        if self.stall_after is not None and self.watched > self.stall_after:
            await asyncio.Event().wait()           # flux muet : plus aucune mise à jour
        await asyncio.sleep(0.05)
        return _book()

    async def close(self):
        pass


def _install_fake(monkeypatch, behaviour):
    FakeExchange.calls = {}
    pro = types.ModuleType("ccxt.pro")
    for venue in perp_depth.VENUES:
        setattr(pro, venue, lambda venue=venue: FakeExchange(venue, **behaviour.get(venue, {})))
    root = types.ModuleType("ccxt")
    root.pro = pro
    monkeypatch.setitem(sys.modules, "ccxt", root)
    monkeypatch.setitem(sys.modules, "ccxt.pro", pro)


def _run(tmp_path, seconds):
    out = tmp_path / "books.json"
    asyncio.run(perp_depth.collect(out, seconds))
    return json.loads(out.read_text())


def test_anomaly_a1_failed_load_markets_is_never_retried(monkeypatch, tmp_path):
    """A1 (main) : un échec unique de load_markets laisse la plateforme en erreur jusqu'au redémarrage.
    Le témoin R5 tente trois fois puis abandonne ; aucun des deux ne retente ensuite."""
    _install_fake(monkeypatch, {"binanceusdm": {"fail_load": True}})
    doc = _run(tmp_path, 3)
    assert FakeExchange.calls["binanceusdm"]["load_markets"] == 1
    assert FakeExchange.calls["binanceusdm"]["watch"] == 0
    assert {doc["assets"][a]["binanceusdm"]["status"] for a in perp_depth.ASSETS} == {"ConnectionError"}
    assert all(doc["assets"][a]["okx"]["status"] == "ok" for a in perp_depth.ASSETS)


def test_anomaly_a2_silent_stream_stays_ok_until_watch_timeout(monkeypatch, tmp_path):
    """A2 (main) : un flux muet garde status « ok » côté producteur ; seul received_ms vieillit. Ce test
    montre un âge > 1,5 s, pas l'affichage d'un carnet de 29 s : sur main, l'écran masque achats/ventes
    au-delà de 2 s mais affiche encore bid/ask/spread (voir snapshot_audit main_ui)."""
    _install_fake(monkeypatch, {"mexc": {"stall_after": 1}})
    doc = _run(tmp_path, 3)
    cell = doc["assets"]["BTC"]["mexc"]
    assert cell["status"] == "ok"
    age_ms = doc["published_ms"] - cell["received_ms"]
    assert age_ms >= 1500, age_ms                  # publié « ok » alors que la donnée a > 1,5 s
    fresh = doc["published_ms"] - doc["assets"]["BTC"]["okx"]["received_ms"]
    assert fresh < age_ms


def test_anomaly_a3_missing_contract_size_turns_into_type_error_status():
    """A3 : contractSize absent (None) → TypeError ; le statut publié est le nom d'exception, sans motif."""
    with pytest.raises(TypeError):
        perp_depth.measure(_book(), None)


def test_band_truncated_side_is_unknown_not_zero():
    """Comportement correct à conserver : un côté qui ne couvre pas ±5 pb donne None (inconnu), pas 0."""
    book = _book(depth=3, tick=0.001)              # 3 niveaux à 0,1 pb : bande ±5 pb non couverte
    row = perp_depth.measure(book, 1.0)
    assert row["buy"] is None and row["sell"] is None


def test_measure_scans_whole_book_each_update():
    """A4 (main et témoin R5) : la somme parcourt tous les niveaux. Le témoin R5.1 et R5.1B arrêtent la
    somme à la bande mais valident toujours tous les niveaux (_validate_side)."""
    seen = []

    class Spy(list):
        def __iter__(self):
            for item in list.__iter__(self):
                seen.append(item[0])
                yield item
    book = _book(depth=400)
    book["bids"] = Spy(book["bids"])
    perp_depth.measure(book, 1.0)
    assert len(seen) == 400                         # 400 niveaux lus pour ~5 utiles
