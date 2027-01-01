"""MKT-PULSE-01 : Market Pulse servi depuis les bougies ``market-candles/2`` déjà publiées par le Radar.

Aucun appel aux exchanges et aucune écriture. Un seul calcul en mémoire sert tous les écrans : un fichier n'est relu
que s'il a changé, seules les minutes nouvelles entrent, et une bougie close n'est recalculée que si une de ses minutes
change. Le téléphone reçoit une réponse, jamais les fichiers.
"""

from __future__ import annotations

import json
import os
import threading
import time
from decimal import Decimal
from pathlib import Path

from observability.market_pulse import index as pulse
from observability.operator_api.bounded_file import read_regular_file
from observability.scanner_radar.bars import MAX_BYTES, validate

PATH_ENV = "OPERATOR_MARKET_CANDLES_DIR"
COUNT = {"1m": 480, "5m": 288, "15m": 96, "30m": 48, "1h": 24}
KEEP_S = 26 * 3600
KEEP_QUARTERS_S = 11 * pulse.DAY_S
LATE_AFTER_MS = 240_000  # une passe du Radar dure jusqu'à 160 s au quart d'heure
REFUSE_AFTER_MS = 2 * 3_600_000
CHECK_EVERY_MS = 5_000


class PulseUnavailable(Exception):
    def __init__(self, code: str, status: int = 503):
        super().__init__(code)
        self.code, self.status = code, status


class Engine:
    def __init__(self, folder: Path, basket: pulse.Basket = pulse.BASKET):
        self.folder, self.basket = folder, basket
        self.assets = tuple(item.asset for item in basket.instruments)
        self.closes: dict[str, dict[int, tuple]] = {asset: {} for asset in self.assets}
        self.quarters: dict[str, dict[int, tuple]] = {asset: {} for asset in self.assets}
        self.known: dict[str, dict[int, int | None]] = {asset: {} for asset in self.assets}
        self.revised: dict[str, set[int]] = {asset: set() for asset in self.assets}
        self.read_ms: dict[str, int | None] = dict.fromkeys(self.assets)
        self.faults: dict[str, str] = {}
        self.stamps: dict[str, tuple] = {}
        self.bars: dict[tuple, dict] = {}
        self.checked_ms = 0
        self.stats = {"files_read": 0, "bars_computed": 0}
        self.lock = threading.Lock()

    # Lecture

    def refresh(self, now_ms: int) -> None:
        if 0 <= now_ms - self.checked_ms < CHECK_EVERY_MS:
            return
        self.checked_ms = now_ms
        for item in self.basket.instruments:
            path = self.folder / f"{item.symbol}.json"
            try:
                stat = path.stat()
            except OSError:
                self.faults[item.asset] = "FILE_MISSING"
                self.stamps.pop(item.asset, None)
                continue
            stamp = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
            if self.stamps.get(item.asset) == stamp:
                continue
            self.stamps[item.asset] = stamp
            why = self._read(item, path)
            if why is None:
                self.faults.pop(item.asset, None)
            else:
                self.faults[item.asset] = why
        for item in self.basket.instruments:
            read = self.read_ms[item.asset]
            if self.faults.get(item.asset) in (None, "LATE"):
                if read is None or now_ms - read > LATE_AFTER_MS:
                    self.faults[item.asset] = "LATE"
                else:
                    self.faults.pop(item.asset, None)
        self._forget(now_ms // 1000)

    def _read(self, item: pulse.Instrument, path: Path) -> str | None:
        self.stats["files_read"] += 1
        raw = read_regular_file(path, MAX_BYTES)
        if raw.error is not None:
            return "FILE_MISSING" if raw.error == "MISSING" else "FILE_INVALID"
        try:
            doc = validate(json.loads(raw.raw))
        except (ValueError, TypeError, KeyError, RecursionError):
            return "FILE_INVALID"
        # La source est fixée par le panier : un autre exchange n'est jamais pris à sa place.
        if doc["symbol"] != item.symbol or doc["venue"] != item.venue or doc["contract"] != item.contract:
            return "SOURCE_CHANGED"
        asset, read_ms = item.asset, doc["read_ms"]
        before = self.read_ms[asset]
        if before is not None and read_ms < before:
            return None  # publication plus ancienne que la précédente : rien de neuf
        rows = self.closes[asset]
        for at_ms, _, _, _, close, amount, done in doc["series"]["1m"]:
            at = at_ms // 1000
            held = rows.get(at)
            if not done or (held is not None and held[2] == (close, amount)):
                continue
            rows[at] = (Decimal(close), Decimal(amount), (close, amount))
            # Première lecture du serveur : on ignore quand ces minutes ont été disponibles.
            self.known[asset][at] = None if before is None else read_ms
            if held is not None:
                self.revised[asset].add(at)
            self._touch(at)
        for at_ms, _, _, _, close, amount, done in doc["series"]["15m"]:
            if done:
                self.quarters[asset][at_ms // 1000] = (Decimal(close), Decimal(amount))
        self.read_ms[asset] = read_ms
        return None

    def _touch(self, at: int) -> None:
        """Une minute nouvelle annule la bougie qui la contient et celle qui s'ouvre sur sa clôture."""
        for interval, step in pulse.STEP_S.items():
            for start in {at // step * step, (at + 60) // step * step}:
                for mode in pulse.WEIGHTS:
                    self.bars.pop((mode, interval, start), None)

    def _forget(self, now_s: int) -> None:
        for asset in self.assets:
            for at in [at for at in self.closes[asset] if at < now_s - KEEP_S]:
                del self.closes[asset][at]
                self.known[asset].pop(at, None)
                self.revised[asset].discard(at)
            for at in [at for at in self.quarters[asset] if at < now_s - KEEP_QUARTERS_S]:
                del self.quarters[asset][at]
        for key in [key for key in self.bars if key[2] < now_s - KEEP_S]:
            del self.bars[key]

    # Calcul

    def _base(self, at_s: int, mode: str) -> pulse.Base:
        starts, volumes = {}, {}
        for asset in self.assets:
            minute = self.closes[asset].get(at_s - pulse.MINUTE_S)
            quarter = self.quarters[asset].get(at_s - pulse.QUARTER_S)
            starts[asset] = quarter[0] if quarter else minute[0] if minute else None
            # Dernière journée entière avant l'ancrage : aucune donnée postérieure à t0.
            day = [self.quarters[asset].get(at) for at in range(at_s - pulse.DAY_S, at_s, pulse.QUARTER_S)]
            volumes[asset] = None if None in day else sum((row[1] for row in day), Decimal(0))
        return pulse.base_of(self.assets, at_s, mode, starts, volumes)

    def document(self, interval: str, mode: str, now_ms: int) -> dict:
        step = pulse.STEP_S[interval]
        newest = max((max(rows) for rows in self.closes.values() if rows), default=None)
        read = [value for value in self.read_ms.values() if value is not None]
        if newest is None or not read:
            raise PulseUnavailable("PULSE_MISSING")
        if now_ms - max(read) > REFUSE_AFTER_MS:
            raise PulseUnavailable("PULSE_TOO_OLD")
        # Les sources arrivent l'une après l'autre : la dernière bougie attend les retardataires, dans une limite dite.
        complete = min((max(rows) if rows else 0 for rows in self.closes.values())) + 60
        grace = (now_ms - LATE_AFTER_MS) // 1000
        end = min(newest + 60, max(complete, grace)) // step * step
        start = end - COUNT[interval] * step
        bases: dict[int, pulse.Base] = {}
        out = []
        for at in range(start, end, step):
            anchor = pulse.anchor_of(at)
            if anchor not in bases:
                bases[anchor] = self._base(anchor, mode)
            key = (mode, interval, at)
            held = self.bars.get(key)
            if held is None or held["reasons"]:
                held = pulse.bar(bases[anchor], self.assets, self.closes, at, step, self.faults)
                self.bars[key] = held
                self.stats["bars_computed"] += 1
            out.append(self._row(held))
        # Le début de la fenêtre peut précéder la collecte : ce n'est pas un trou, il n'est pas montré.
        while out and out[0]["ohlc"] is None and not out[0]["volume_read_usdt"]:
            out.pop(0)
        late = bool(self.faults) or now_ms - min(read) > LATE_AFTER_MS
        return {
            "schema": pulse.SCHEMA,
            "decision_allowed": False,
            "interval": interval,
            "step_ms": step * 1000,
            "resolution_s": pulse.MINUTE_S,
            "weights": mode,
            "basket": self._basket(mode, bases),
            "sources": [self._source(item) for item in self.basket.instruments],
            "bars": out,
            "end_ms": end * 1000,
            "served_ms": now_ms,
            "late": late,
        }

    def _basket(self, mode: str, bases: dict[int, pulse.Base]) -> dict:
        return {
            "id": self.basket.id,
            "version": self.basket.version,
            "product": "PERP",
            "defined_ms": self.basket.defined_s * 1000,
            "instruments": list(self.assets),
            "weight_rule": "1/N" if mode == "equal" else "USDT_24H_BEFORE_ANCHOR",
            "bases": [
                {
                    "at_ms": at * 1000,
                    "retrospective": at < self.basket.defined_s,
                    "prices": [_text(base.prices.get(asset)) for asset in self.assets],
                    "weights": [_number(base.weights.get(asset)) for asset in self.assets],
                    "missing": base.missing,
                }
                for at, base in sorted(bases.items())
            ],
        }

    def _source(self, item: pulse.Instrument) -> dict:
        rows = self.closes[item.asset]
        return {
            "asset": item.asset,
            "symbol": item.symbol,
            "venue": item.venue,
            "contract": item.contract,
            "read_ms": self.read_ms[item.asset],
            "last_close_ms": (max(rows) + 60) * 1000 if rows else None,
            "fault": self.faults.get(item.asset),
        }

    def _row(self, found: dict) -> dict:
        minutes = range(found["start_s"] - 60, found["end_s"], 60)
        known = [value for asset in self.assets for at in minutes if (value := self.known[asset].get(at)) is not None]
        seen = all(self.known[asset].get(found["end_s"] - 60) is not None for asset in self.assets)
        contributions = found["contributions"]
        return {
            "start_ms": found["start_s"] * 1000,
            "end_ms": found["end_s"] * 1000,
            "base_ms": found["base_s"] * 1000,
            "state": found["state"],
            "ohlc": None if found["ohlc"] is None else [_number(value) for value in found["ohlc"]],
            "volume_usdt": _number(found["volume"], 6),
            "volume_read_usdt": _number(found["volume_read"], 6),
            "up": found["up"],
            "down": found["down"],
            "flat": found["flat"],
            "unknown": found["unknown"],
            "contributions_pts": [_number(contributions[asset]) for asset in self.assets],
            "leader": pulse.leader(contributions),
            "top3": found["top3"],
            "top3_share_pct": None if found["top3_share"] is None else _number(found["top3_share"] * 100, 6),
            "usable": found["usable"],
            "reasons": found["reasons"],
            # Nul : dernières minutes lues au démarrage du serveur, l'heure de disponibilité n'a pas été observée.
            "known_at_ms": max(known) if seen else None,
            "revised": any(at in self.revised[asset] for asset in self.assets for at in minutes),
        }


def _number(value: Decimal | None, digits: int = 10) -> float | None:
    return None if value is None else round(float(value), digits)


def _text(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


_ENGINES: dict[str, Engine] = {}
_GUARD = threading.Lock()


def read(interval: str, weights: str, now_ms: int | None = None) -> dict:
    interval, weights = interval or "15m", weights or "equal"
    if interval not in pulse.STEP_S or weights not in pulse.WEIGHTS:
        raise PulseUnavailable("PULSE_BAD_REQUEST", 400)
    folder = os.environ.get(PATH_ENV, "").strip()
    if not folder:
        raise PulseUnavailable("PULSE_NOT_CONFIGURED")
    with _GUARD:
        engine = _ENGINES.setdefault(folder, Engine(Path(folder)))
    now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    with engine.lock:
        engine.refresh(now)
        return engine.document(interval, weights, now)
