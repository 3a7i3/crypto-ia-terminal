"""EX-MKT-24 : Binance et Bybit reçus par Coinalyze, sans clé rien n'est lu."""
# ruff: noqa: F811

import json
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
from decimal import Decimal as D

import pytest

from observability.market_tape import cells, collect, shared
from observability.operator_api import market_tape_reader as reader
from observability.scanner_radar.compute import SourceInvalid
from tests.test_market_tape import CLOCK, MIN, folders, served  # noqa: F401  (montages partagés)

KEY = "0123456789abcdef-test"
EXCHANGES = [{"name": "Binance", "code": "A"}, {"name": "Bybit", "code": "6"}, {"name": "OKX", "code": "3"}]
SLOT = CLOCK // shared.SLOT_MS * shared.SLOT_MS


def market(symbol, exchange, base, **changes):
    return {"symbol": symbol, "exchange": exchange, "base_asset": base, "quote_asset": "USDT", "is_perpetual": True, **changes}


MARKETS = [
    market("BTCUSDT_PERP.A", "A", "BTC"), market("BTCUSDT.6", "6", "BTC"), market("BTCUSD_PERP.A", "A", "BTC", quote_asset="USD"),
    market("BTCUSDT_261225.A", "A", "BTC", is_perpetual=False), market("1000PEPEUSDT_PERP.A", "A", "1000PEPE"), market("BTCUSDT_PERP.3", "3", "BTC"),
]  # fmt: skip


@pytest.fixture
def keyed(tmp_path, monkeypatch):
    folder = tmp_path / "cles"
    folder.mkdir()
    (folder / "coinalyze").write_text(KEY + "\n")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(folder))
    return folder


def test_without_a_real_key_nothing_is_started(folders, keyed, monkeypatch):
    assert shared.key() == KEY
    (keyed / "coinalyze").write_text("aucune")  # valeur de repli du service
    assert shared.key() is None and collect.Tape(*folders, assets=("BTC",)).shared == {}
    monkeypatch.delenv("CREDENTIALS_DIRECTORY")
    assert shared.key() is None


def test_the_key_travels_in_a_header_only():
    wire = collect.Wire({"api_key": KEY})
    assert wire._headers["api_key"] == KEY and "api_key" not in collect.HEADERS
    assert KEY not in shared.address("open-interest", symbols="A,B") and shared.address("x", symbols="A,B").endswith("symbols=A,B")


def test_only_usdt_perpetuals_of_both_exchanges_are_kept():
    found = shared.listed(EXCHANGES, MARKETS)
    assert found == {("BINANCE", "BTC"): ("BTCUSDT_PERP.A", 1), ("BYBIT", "BTC"): ("BTCUSDT.6", 1), ("BINANCE", "PEPE"): ("1000PEPEUSDT_PERP.A", 1000)}
    with pytest.raises(SourceInvalid):
        shared.listed(EXCHANGES[1:], MARKETS)


def test_the_price_decides_the_unit_or_refuses_the_contract():
    assert shared.unit(10, 50_500, 1, [5_000.0]) == 1
    assert shared.unit(10, 50, 1000, [0.005]) == 1000 and shared.unit(10_000, 50, 1000, [0.005]) == 1
    assert shared.unit(10, 90_000, 1, [5_000.0]) == 0 and shared.unit(None, 1, 1, [1.0]) == 0 and shared.unit(1, 1, 1, []) == 0


def rates(*changes, hours=120):
    """Cinq jours de taux relevés au quart d'heure, qui changent aux heures données (en heures depuis minuit)."""
    return [{"t": n * 900, "c": D(sum(at * 4 <= n for at in changes)) / 1000} for n in range(hours * 4)]


def every(period, late=(0,), since=0, until=120):
    """Un changement par échéance, avec les retards donnés tour à tour (en heures)."""
    return [at + late[k % len(late)] for k, at in enumerate(range(since, until, period)) if at + late[k % len(late)] < until]


def hours_of(*changes, hours=120):
    return shared.funding(rates(*changes, hours=hours))[1]


def test_the_funding_period_is_read_from_its_settlements():
    assert [hours_of(*every(h)) for h in (8, 4, 2, 1)] == [8, 4, 2, 1]
    assert [hours_of(*every(h, (0, 0.25, 0.5, 0))) for h in (8, 4, 2)] == [8, 4, 2]  # Binance arrive en retard, inégalement
    assert hours_of(*every(1, (0, 0.25))) == 1
    assert shared.funding(rates(*every(8)))[0] == pytest.approx(0.015) and shared.funding([]) == (None, None)


def test_several_changes_after_one_settlement_prove_only_one():
    for period in (8, 4, 2):
        assert hours_of(*every(period, (0, 0.25, 0.5), until=2 * period), *(at + 0.75 for at in every(period, until=2 * period)), hours=2 * period + 1) is None
        burst = [at + k / 4 for at in (0, period, 2 * period) for k in range(1 if at == 0 else 0, 4)]  # onze changements, trois échéances
        assert hours_of(*burst, hours=3 * period) is None
    assert hours_of(*every(8), *every(8, (0.25,))) == 8  # doublons, mais quinze échéances distinctes


def test_irregular_changes_prove_nothing():
    assert hours_of(*(n * 0.75 for n in range(160))) is None and hours_of(*(n / 4 for n in range(480))) is None
    assert hours_of(1, 7, 8, 19, 30, 33, 47, 58, 71, 90, 104) is None  # à l'heure juste, sans intervalle régulier
    assert hours_of(*every(8), 43.5) is None  # un seul changement entre deux règlements suffit à douter
    assert hours_of(*every(8, until=40)) is None  # cinq échéances


def test_missing_settlements_leave_a_doubt_below_eight_hours():
    def without(period, *gone):
        return hours_of(*(at for at in every(period) if at not in gone))

    assert without(8, 48, 72) == 8  # aucune période plus longue n'est admise
    assert without(4, 48) == 4  # ancien, et les échéances suivantes ont été vues
    assert without(4, 116) is None and without(4, 112) is None and without(1, 119) is None  # taux identique, ou période allongée ?
    assert hours_of(*every(8, since=0, until=120)[::2]) is None  # une sur deux : aucun écart d'une période
    holes = [row for row in rates(*every(4)) if row["t"] // 3600 not in range(40, 52)]  # douze heures jamais reçues
    assert shared.funding(holes)[1] == 4


def test_a_change_of_period_is_never_read_as_the_old_one():
    for old, new in ((4, 8), (1, 8), (1, 4), (2, 4), (8, 4), (8, 1), (4, 1)):
        for end in range(65, 121):  # chaque heure après le passage, à la 64e ; la première tient au délai d'une échéance
            found = hours_of(*every(old, until=64), *every(new, since=64, until=end), hours=end)
            settled_since = (end - 1 - 64) // new  # échéances de la nouvelle période déjà passées
            if old < new:
                assert found in (None, new) or end - 64 <= old + 1, (old, new, end)
            else:
                assert found in (None, new) or settled_since == 0, (old, new, end)
    assert hours_of(*every(8, until=64), *every(4, since=64)) == 4


def test_a_constant_rate_has_no_known_period():
    assert shared.funding(rates()) == (0.0, None) and hours_of(0, 8, 16) is None
    assert hours_of(*every(4, until=64)) is None  # constant depuis deux jours


def test_a_settlement_received_too_late_is_not_guessed():
    assert hours_of(*every(8, (0, 1.25))) is None and hours_of(*every(8, (1,))) is None and hours_of(*every(4, (0, 0, 1))) is None
    assert hours_of(*every(2, (0, 1))) is None and hours_of(*every(1, (0, 0.5))) is None
    assert all(hours_of(*every(8, (late,))) is None for late in range(1, 8))  # jamais lu comme quatre, deux ou une heure


def answers(calls, missing=()):
    """Coinalyze simulé : 1 000 BTC sur Binance, 500 sur Bybit, taux réglé toutes les huit heures."""
    held = {"BTCUSDT_PERP.A": 1_000, "BTCUSDT.6": 500}

    def get(url, body=None):
        calls.append(url)
        parts = urllib.parse.urlsplit(url)
        path, asked = parts.path.rsplit("/", 1)[1], dict(urllib.parse.parse_qsl(parts.query))
        if path in ("exchanges", "future-markets"):
            return EXCHANGES if path == "exchanges" else MARKETS
        names = [name for name in asked["symbols"].split(",") if name not in missing]
        if path == "open-interest":
            return [{"symbol": n, "value": held[n] * (5_000 if "convert_to_usd" in asked else 1), "update": 0} for n in names]
        first, last = int(asked["from"]), int(asked["to"])
        if path == "open-interest-history":
            times = range(-(-first // 300) * 300, last + 1, 300)
            return [{"symbol": n, "history": [{"t": t, "o": held[n], "h": 1, "l": 1, "c": held[n]} for t in times]} for n in names]
        if path == "funding-rate-history":
            times = range(-(-first // 900) * 900, last + 1, 900)
            return [{"symbol": n, "history": [{"t": t, "c": D(1 + t // 28_800 % 2) / 100} for t in times]} for n in names]
        times = [t for t in range(CLOCK // 1000 - 3_000, last + 1, 600) if t >= first]
        return [{"symbol": n, "history": [{"t": t, "l": 1_000, "s": 0} for t in times]} for n in names]

    return get


def read_once(served, calls, missing=()):
    tape = collect.Tape(served.state, served.live, assets=("BTC",), get=answers(calls, missing))
    tape.latest["BTC"] = {"OKX": [CLOCK - 9_000, 5000.0, 5e6, 0.01, 8, None], "HTX": [CLOCK - 9_000, 5000.0, 1e6, -0.02, None, None]}
    waits = []
    # Un tour, puis l'arrêt : chaque attente est notée sans être faite.
    tape.stop.wait = lambda seconds: waits.append(seconds) or waits.count(1.0) > 1
    tape.follow_shared()
    del tape.stop.wait
    for name in ("OKX", "HTX"):
        tape.status[name].update(contracts={"BTC_USDT": f"BTC-{name}"}, trades_ms=CLOCK - 2_000, derivatives_ms=CLOCK - 9_000)
    tape.flush(everything=True)
    return tape, waits


def test_binance_and_bybit_enter_positions_cost_and_liquidations(served, keyed, monkeypatch):
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK)
    calls = []
    tape, waits = read_once(served, calls)
    assert all(row["error"] is None and row["read_ms"] == CLOCK for row in tape.shared.values())
    assert sum(waits) >= shared.CALL_S * 11  # chaque contrat d'une demande compte pour un appel
    assert not any(KEY in url for url in calls)
    for path in [*served.live.glob("*"), *served.state.glob("derives/*")]:
        assert KEY not in path.read_text()

    doc = reader.derivatives(reader.Request({"symbol": "BTC_USDT"}, CLOCK))
    rows = {row["venue"]: row for row in doc["venues"]}
    assert set(rows) == {"OKX", "HTX", "BINANCE", "BYBIT"} and doc["sources"] == ["OKX", "HTX"]
    assert rows["BINANCE"]["oi_usdt"] == 5e6 and rows["BYBIT"]["oi_usdt"] == 2.5e6 and rows["BINANCE"]["hours"] == 8
    assert rows["BINANCE"]["per_day_pct"] == pytest.approx(rows["BINANCE"]["rate_pct"] * 3) and rows["BINANCE"]["liquidations"]
    assert (rows["BINANCE"]["rate_kind"], rows["OKX"]["rate_kind"]) == ("SETTLED", "PREDICTED") and doc["funding"]["basis"] == "EXTRAPOLATED"
    assert reader._rate_kind("BINANCE", 0.01, None) == reader._rate_kind("COINBASE", 0.01, 8) == reader._rate_kind("KRAKEN", 0.01, 1) == "OBSERVED" and reader._rate_kind("OKX", None, 8) is None
    assert set(doc["oi"]["sources"]) == {"OKX", "HTX", "BINANCE", "BYBIT"} and doc["oi"]["usdt"] == 5e6 + 1e6 + 7.5e6
    assert {row[1] for row in doc["liquidations"]["largest"]} <= {"OKX", "HTX"}  # un total par minute n'a pas de prix
    assert doc["liquidations"]["long"] > 1_234
    assert not doc["bars"][-1]["liq_known"]  # les deux dernières minutes de Coinalyze ne sont pas encore tenues pour complètes

    alone = reader.derivatives(reader.Request({"symbol": "BTC_USDT", "source": "OKX"}, CLOCK))
    assert [row["venue"] for row in alone["venues"]] == ["OKX"] and alone["liquidations"]["long"] == 1_234


def test_reading_again_never_counts_a_minute_twice(served, keyed, monkeypatch):
    clock = [CLOCK]
    monkeypatch.setattr(collect, "now_ms", lambda: clock[0])
    tape, _ = read_once(served, [])
    first = [row for row in tape.books["BTC"].derivatives["liquidations"] if row[1] == "BINANCE"]
    items = [shared.Contract("BINANCE", "BTC", "BTCUSDT_PERP.A", 1)]
    ask = answers([])
    for _ in range(2):
        tape.take_shared(lambda path, cost=1, **params: ask(shared.address(path, **params)), items)
    assert [row for row in tape.books["BTC"].derivatives["liquidations"] if row[1] == "BINANCE"] == first
    clock[0] = CLOCK + 3 * cells.HOUR_MS  # lecteur muet trois heures, puis reprise courte : le vide est dit
    tape.take_shared(lambda path, cost=1, **params: ask(shared.address(path, **params)), items)
    assert ["BINANCE", CLOCK // MIN * MIN - 2 * MIN, clock[0] // MIN * MIN - 32 * MIN] in tape.books["BTC"].derivatives["liquidations_holes"]


def test_a_contract_that_is_not_published_stays_absent(served, keyed, monkeypatch):
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK)
    read_once(served, [], missing=("BTCUSDT.6",))
    doc = reader.derivatives(reader.Request({"symbol": "BTC_USDT"}, CLOCK))
    assert "BYBIT" not in {row["venue"] for row in doc["venues"]} and "BYBIT" not in doc["liquidations"]["venues"]


def test_a_refused_key_is_told_without_being_shown(served, keyed, monkeypatch):
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK)

    def refused(url, body=None):
        raise collect.Refused(401)

    tape = collect.Tape(served.state, served.live, assets=("BTC",), get=refused)
    waits = []
    tape.stop.wait = lambda seconds: waits.append(seconds) or waits.count(1.0) > 1
    tape.follow_shared()
    assert "401" in tape.shared["BINANCE"]["error"][1] and KEY not in json.dumps(tape.shared) and 60.0 in waits


def test_the_limit_holds_over_any_minute():
    assert 60 / shared.CALL_S + shared.BATCH <= 40


def test_the_delay_asked_by_the_provider_is_kept_whole():
    now = 1_798_448_400.0  # 2026-12-28 09:00:00 UTC
    assert shared.retry_after("7", now) == 7 and shared.retry_after("9999", now) == 9999  # aucun plafond
    assert shared.retry_after("Mon, 28 Dec 2026 10:00:00 GMT", now) == 3600 and shared.retry_after("Mon, 28 Dec 2026 08:00:00 GMT", now) == 0
    assert {shared.retry_after(text, now) for text in (None, "", "x", "-5", "1.5")} == {shared.RETRY_S}


class Provider:
    """Coinalyze simulé : 40 appels par minute glissante, et un délai qui doit être respecté en entier."""

    def __init__(self, count, refusals=()):
        self.now, self.log, self.closed_until, self.early, self.read = 0.0, [], 0.0, 0, []
        self.refusals, self.asked = dict(refusals), 0
        self.names = [f"C{n:02d}" for n in range(count)]
        self.markets = [market(f"{n}USDT{end}", code, n) for n in self.names for end, code in (("_PERP.A", "A"), (".6", "6"))]

    def get(self, url, body=None):
        parts = urllib.parse.urlsplit(url)
        path, asked = parts.path.rsplit("/", 1)[1], dict(urllib.parse.parse_qsl(parts.query))
        names = asked.get("symbols", "").split(",")
        self.asked += 1
        self.early += self.now < self.closed_until
        self.log = [(at, cost) for at, cost in self.log if at > self.now - 60] + [(self.now, len(names))]
        assert sum(cost for _, cost in self.log) <= 40, "limite dépassée"
        if self.asked in self.refusals:
            self.closed_until = self.now + self.refusals[self.asked]
            raise collect.Refused(429, str(self.refusals[self.asked]))
        if path in ("exchanges", "future-markets"):
            return EXCHANGES if path == "exchanges" else self.markets
        if path == "open-interest":
            return [{"symbol": n, "value": 5_000 if "convert_to_usd" in asked else 1} for n in names]
        if path == "open-interest-history":
            self.read += names
            return [{"symbol": n, "history": [{"t": int(asked["to"]) // 300 * 300, "o": 1, "c": 1}]} for n in names]
        return [{"symbol": n, "history": []} for n in names]


def follow(folders, monkeypatch, provider):
    """Un tour complet, à l'horloge du simulateur."""
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK + round(provider.now * 1000))
    tape = collect.Tape(*folders, assets=tuple(provider.names), get=provider.get)
    for name in provider.names:
        tape.latest[name] = {"OKX": [CLOCK, 5000.0, 5e6, 0.01, 8, None]}
    rounds = []

    def wait(seconds):
        provider.now += seconds
        rounds.extend([1] if seconds == 1.0 else [])
        return len(rounds) > 1

    monkeypatch.setattr(tape.stop, "wait", wait)
    tape.follow_shared()
    return tape


def test_a_series_of_refusals_never_loses_the_last_contracts(folders, keyed, monkeypatch):
    refusals = {4: 5, 5: 300, 6: 7, 7: 61, 20: 900, 21: 900, 22: 2, 60: 45}
    provider = Provider(33, refusals)
    tape = follow(folders, monkeypatch, provider)
    assert provider.early == 0  # jamais avant le délai demandé, même de quinze minutes
    assert sorted(provider.read) == sorted(row["symbol"] for row in provider.markets)  # 66 contrats, chacun une fois
    assert provider.asked > max(refusals) and provider.now > sum(refusals.values())
    assert all({"BINANCE", "BYBIT"} <= set(tape.latest[name]) for name in provider.names)
    assert "429" in tape.shared["BINANCE"]["error"][1]


def test_a_round_without_refusal_stays_fresh_enough(folders, keyed, monkeypatch):
    provider = Provider(36)
    tape = follow(folders, monkeypatch, provider)
    assert tape.shared["BYBIT"]["error"] is None and len(provider.read) == 72
    per_round = 72 * 2 * shared.CALL_S + 72 * shared.CALL_S / 4  # relevés, et financement relu toutes les demi-heures
    assert per_round * 1000 < reader.SHARED_FRESH_MS


# ── Délai demandé par Coinalyze, à travers les arrêts. Rien n'est écrit par ces tests à la place du collecteur. ──
KILLED = """
import sys
from pathlib import Path
from observability.market_tape import collect

def refused(url, body=None):
    raise collect.Refused(429, "600")

tape = collect.Tape(Path(sys.argv[1]), Path(sys.argv[2]), assets=("BTC",), get=refused)
wait = tape.stop.wait
def told(seconds):
    if seconds > 60:
        print("attend", tape._shared_from_ms, flush=True)
        return wait(seconds)
    return False
tape.stop.wait = told
tape.follow_shared()
"""


def killed(folders):
    """Un vrai processus reçoit un refus de 600 s, puis il est tué (SIGKILL) pendant l'attente, sans aucun ``flush``."""
    with subprocess.Popen([sys.executable, "-c", KILLED, *map(str, folders)], stdout=subprocess.PIPE, text=True) as process:
        said = process.stdout.readline().split()
        process.kill()
    assert said[0] == "attend" and process.returncode == -signal.SIGKILL
    return int(said[1])


def restarted(folders):
    return collect.Tape(*folders, assets=("BTC",))


def test_a_sudden_kill_before_any_flush_keeps_the_delay(folders, keyed):
    before = collect.now_ms()
    until = killed(folders)
    assert before + 600_000 <= until <= collect.now_ms() + 600_000 and not (folders[1] / "etat.json").exists()
    tape = restarted(folders)
    assert tape._shared_from_ms == until and {row["resume_ms"] for row in tape.shared.values()} == {until}


def test_successive_restarts_and_flushes_keep_the_delay(folders, keyed):
    until = killed(folders)
    for _ in range(3):
        tape = restarted(folders)
        assert tape._shared_from_ms == until
        tape.flush(everything=True)
    assert shared.published_until(json.loads((folders[1] / "etat.json").read_bytes())) == until
    (folders[0] / "coinalyze-delai.json").unlink()  # l'état publié suffit, et le fichier est refait
    assert restarted(folders)._shared_from_ms == until and (folders[0] / "coinalyze-delai.json").exists()
    (folders[1] / "etat.json").unlink()  # /run est vidé quand la machine redémarre
    assert restarted(folders)._shared_from_ms == until


@pytest.mark.parametrize("stops", [0, 1, 3])
def test_ten_minutes_are_waited_in_full_then_reading_resumes(folders, keyed, monkeypatch, stops):
    provider = Provider(2, {1: 600})

    class Stopped(BaseException):
        """Arrêt net pendant l'attente : rien de ce qui suit n'est exécuté."""

    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK + round(provider.now * 1000))
    for _ in range(stops):
        tape = collect.Tape(*folders, assets=tuple(provider.names), get=provider.get)

        def wait(seconds):
            provider.now += min(seconds, 100)
            if seconds > 100:
                raise Stopped
            return False

        monkeypatch.setattr(tape.stop, "wait", wait)
        with pytest.raises(Stopped):
            tape.follow_shared()
        assert provider.asked == 1
        tape.flush(everything=True)
    tape = follow(folders, monkeypatch, provider)
    assert provider.early == 0 and provider.closed_until > 600 and len(provider.read) == 4  # expiré : la lecture reprend
    assert tape.shared["BINANCE"]["read_ms"] > tape.shared["BINANCE"]["resume_ms"]
    provider.now += 60
    assert restarted(folders)._shared_from_ms == 0  # délai passé : le démarrage suivant n'attend rien


def test_a_failed_write_keeps_the_delay_and_is_tried_again(folders, keyed, monkeypatch, capsys):
    path = folders[0] / "coinalyze-delai.json"
    provider = Provider(1, {1: 600})
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK + round(provider.now * 1000))
    tape = collect.Tape(*folders, assets=tuple(provider.names), get=provider.get)
    path.mkdir()  # obstacle réel, après le démarrage : le fichier ne peut plus être posé
    until, seen = CLOCK + round((1 + shared.CALL_S + 600) * 1000), []

    def wait(seconds):
        provider.now += seconds
        if tape._shared_from_ms and not seen:  # premier essai manqué : l'arrêt à ce moment garde le délai par l'état publié
            seen.append(tape.shared["BINANCE"]["resume_saved"])
            tape.flush()  # les autres lecteurs et l'écriture courante continuent
            assert restarted(folders)._shared_from_ms >= until
            path.rmdir()
        elif seen and len(seen) == 1:
            seen.append(tape.shared["BINANCE"]["resume_saved"])
        return provider.asked > 1

    monkeypatch.setattr(tape.stop, "wait", wait)
    tape.follow_shared()
    assert seen == [False, True] and provider.early == 0 and provider.asked == 2
    assert shared.held_until(json.loads(path.read_bytes())) == until and "non enregistré" in capsys.readouterr().err
    assert not [p for p in folders[0].iterdir() if p.name.startswith(".")]


@pytest.mark.parametrize("raw", [b"", b"{", b"\xff\xfe", b"null", b"[]", b"{}", b'{"schema":"market-tape-coinalyze-delai/1","until_ms":"5"}',
                                 b'{"schema":"market-tape-coinalyze-delai/1","until_ms":-5}', b'{"schema":"autre","until_ms":5}'])  # fmt: skip
def test_a_corrupt_file_is_an_unknown_delay_not_an_absent_one(folders, keyed, monkeypatch, raw):
    clock = [CLOCK]
    monkeypatch.setattr(collect, "now_ms", lambda: clock[0])
    (folders[0] / "coinalyze-delai.json").write_bytes(raw)
    until = CLOCK + shared.HOLD_UNKNOWN_MS
    assert restarted(folders)._shared_from_ms == until
    clock[0] += 60_000
    assert restarted(folders)._shared_from_ms == until  # refait lisible : les démarrages suivants ne rallongent pas l'attente


def test_the_latest_copy_wins_and_nothing_shortens_it(folders, keyed, monkeypatch):
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK)
    assert restarted(folders)._shared_from_ms == 0 and not (folders[0] / "coinalyze-delai.json").exists()
    tape = restarted(folders)
    tape.hold_back(CLOCK + 3 * shared.HOUR_MS)
    tape.hold_back(CLOCK + 5_000)
    assert tape._shared_from_ms == CLOCK + 3 * shared.HOUR_MS
    tape.flush(everything=True)
    (folders[0] / "coinalyze-delai.json").write_text("{")  # la copie publiée dépasse la précaution d'une heure
    assert restarted(folders)._shared_from_ms == CLOCK + 3 * shared.HOUR_MS
    (folders[1] / "etat.json").write_text("{")  # le fichier, refait, fait foi
    assert restarted(folders)._shared_from_ms == CLOCK + 3 * shared.HOUR_MS
    (folders[0] / "coinalyze-delai.json").unlink()
    assert restarted(folders)._shared_from_ms == CLOCK + shared.HOLD_UNKNOWN_MS  # seule copie restante illisible


def test_waiting_for_coinalyze_does_not_hold_the_other_readers(folders, keyed, monkeypatch):
    """Le service entier, avec ses fils : Coinalyze refuse pour dix minutes, les autres exchanges sont toujours lus."""
    asked, refused = [], threading.Event()

    def get(url, body=None):
        if "coinalyze" in url:
            refused.set()
            raise collect.Refused(429, "600")
        asked.append(refused.is_set())
        raise OSError("hors ligne")

    monkeypatch.setattr(shared, "CALL_S", 0.01)
    monkeypatch.setattr(collect, "WRITE_EVERY_S", 0.05)
    for name in ("follow_stream", "follow_traders"):  # connexions continues : aucun réseau dans un test
        monkeypatch.setattr(collect.Tape, name, lambda self, *_: self.stop.wait())
    tape = collect.Tape(*folders, assets=("BTC",), get=get)
    wait = tape.stop.wait  # attentes vraies ; celles des autres lecteurs sont écourtées pour ne pas durer vingt secondes
    tape.stop.wait = lambda s=None: wait(s if s is None or threading.current_thread().name == "follow_shared" else min(s, 0.1))
    service = threading.Thread(target=tape.run)
    service.start()
    try:
        assert refused.wait(20)
        written, deadline = collect.now_ms(), time.monotonic() + 20
        while time.monotonic() < deadline:
            state = json.loads(path.read_bytes()) if (path := folders[1] / "etat.json").exists() else {"written_ms": 0}
            if state["written_ms"] > written + 200 and sum(asked) > 3:
                break
            time.sleep(0.05)
        assert state["written_ms"] > written + 200 and sum(asked) > 3
        assert state["shared"]["BINANCE"]["resume_ms"] == tape._shared_from_ms > collect.now_ms() + 500_000
    finally:
        tape.stop.set()
        service.join(40)
    assert not service.is_alive()  # l'arrêt n'attend pas la fin du délai


def test_a_failed_batch_does_not_stop_the_next_ones(served, keyed, monkeypatch):
    monkeypatch.setattr(shared, "BATCH", 1)
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK)
    ask = answers([])

    def get(url, body=None):
        if "open-interest-history" in url and "BTCUSDT_PERP.A" in url:
            raise collect.Refused(500)
        return ask(url)

    monkeypatch.setitem(globals(), "answers", lambda *_: get)
    tape, waits = read_once(served, [])
    assert tape.shared["BINANCE"]["read_ms"] is None and tape.shared["BYBIT"]["read_ms"] == CLOCK
    assert "500" in tape.shared["BYBIT"]["error"][1] and waits.count(60.0) == 1


def test_recent_samples_keep_the_last_quantity_for_ten_minutes():
    def row(k, **more):
        return [SLOT + k * shared.SLOT_MS, {"OKX": [100.0 + k, 1e6, 0.01], **more}]

    rows = reader._carried([row(0, BINANCE=[100.0, 1_000.0, 0.02]), row(1), row(2)])
    assert [r[1]["BINANCE"] for r in rows] == [[100.0, 1_000.0, 0.02], [101.0, 1_010.0, 0.02], [102.0, 1_020.0, 0.02]]
    late = reader._carried([row(0, BINANCE=[100.0, 1_000.0, 0.02]), row(1), row(2), row(3)])
    assert "BINANCE" not in late[-1][1]
