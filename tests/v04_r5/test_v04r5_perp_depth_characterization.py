"""V04-R5 · caractérisation du collecteur de main (`observability/perp_depth.py`), sans réseau.

Ces tests DÉCRIVENT le comportement actuel du code de main (celui que lit la production selon #690) ;
ils ne le corrigent pas. Le candidat R4 n'est pas dans le dépôt : ses corrections éventuelles (R2 reprise,
R4 fraîcheur) ne sont pas couvertes ici. Chaque test nomme l'anomalie qu'il établit.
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
    """A1 : si load_markets échoue une fois (ex. blocage géographique, panne réseau au démarrage), la
    plateforme reste en erreur jusqu'au redémarrage du processus : aucune nouvelle tentative."""
    _install_fake(monkeypatch, {"binanceusdm": {"fail_load": True}})
    doc = _run(tmp_path, 3)
    assert FakeExchange.calls["binanceusdm"]["load_markets"] == 1
    assert FakeExchange.calls["binanceusdm"]["watch"] == 0
    assert {doc["assets"][a]["binanceusdm"]["status"] for a in perp_depth.ASSETS} == {"ConnectionError"}
    assert all(doc["assets"][a]["okx"]["status"] == "ok" for a in perp_depth.ASSETS)


def test_anomaly_a2_silent_stream_stays_ok_until_watch_timeout(monkeypatch, tmp_path):
    """A2 : un flux qui se tait garde status « ok » ; seule l'horodatage received_ms vieillit. Le producteur
    ne périme rien avant le délai de 30 s de wait_for : la fraîcheur dépend entièrement du lecteur."""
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
    """A4 (coût) : measure() parcourt tous les niveaux, y compris hors bande. Mesuré par cpu_bench."""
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
