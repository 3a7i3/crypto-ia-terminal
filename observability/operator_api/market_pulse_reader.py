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
from typing import NamedTuple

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


class Seen(NamedTuple):
    """Heures du document où ce serveur a trouvé une valeur pour la première fois. Aucune n'est reconstituée."""

    collector_ms: int  # lecture par le collecteur, inscrite dans le document
    published_ms: int | None  # écriture du fichier ; nulle si elle contredit les deux autres
    observed_ms: int  # horloge de ce serveur, après lecture du fichier
    at_start: bool  # déjà là à la première lecture : disponible plus tôt, on ne sait pas depuis quand


class Engine:
    def __init__(self, folder: Path, basket: pulse.Basket = pulse.BASKET):
        self.folder, self.basket = folder, basket
        self.assets = tuple(item.asset for item in basket.instruments)
        self.closes: dict[str, dict[int, tuple]] = {asset: {} for asset in self.assets}
        self.quarters: dict[str, dict[int, tuple]] = {asset: {} for asset in self.assets}
        # Par série ("1m", "15m") puis par actif : première observation, et dernière correction observée.
        self.seen = {name: {asset: {} for asset in self.assets} for name in ("1m", "15m")}
        self.corrected = {name: {asset: {} for asset in self.assets} for name in ("1m", "15m")}
        # Instant où la valeur tenue était prouvée disponible ici ; nul si l'horloge se contredit.
        self.ready = {name: {asset: {} for asset in self.assets} for name in ("1m", "15m")}
        self.clock_ms = 0
        self.published: dict[str, int | None] = dict.fromkeys(self.assets)
        self.observed: dict[str, int | None] = dict.fromkeys(self.assets)
        self.read_ms: dict[str, int | None] = dict.fromkeys(self.assets)
        self.faults: dict[str, str] = {}
        self.stamps: dict[str, tuple] = {}
        self.bars: dict[tuple, dict] = {}
        self.checked_ms = 0
        self.stats = {"files_read": 0, "bars_computed": 0}
        self.lock = threading.Lock()

    # Lecture

    def refresh(self, now_ms: int, clock=None) -> None:
        """``clock`` : horloge lue après chaque fichier, pour ne jamais dater une observation trop tôt."""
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
            why = self._read(item, path, stat.st_mtime_ns // 1_000_000, clock or (lambda: now_ms))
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

    def _read(self, item: pulse.Instrument, path: Path, written_ms: int, clock) -> str | None:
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
        observed = clock()
        # Un fichier copié, ou remplacé pendant la lecture, porte une heure qui ne dit rien de sa publication.
        published = written_ms if read_ms <= written_ms <= observed else None
        seen = Seen(read_ms, published, observed, before is None)
        # Lu avant d'avoir été écrit, ou horloge qui recule : l'heure ne prouve aucune disponibilité.
        ready = observed if observed >= max(read_ms, self.clock_ms) else None
        self.clock_ms = max(self.clock_ms, observed)
        for at_ms, _, _, _, close, amount, done in doc["series"]["1m"]:
            if done and self._keep("1m", self.closes[asset], asset, at_ms // 1000, close, amount, seen, ready):
                self._touch(at_ms // 1000)
                self._touch_base(at_ms // 1000)
        for at_ms, _, _, _, close, amount, done in doc["series"]["15m"]:
            if done and self._keep("15m", self.quarters[asset], asset, at_ms // 1000, close, amount, seen, ready):
                self._touch_base(at_ms // 1000)
        self.read_ms[asset], self.published[asset], self.observed[asset] = read_ms, published, observed
        return None

    def _keep(
        self, name: str, rows: dict, asset: str, at: int, close: str, amount: str, seen: Seen, ready: int | None
    ) -> bool:
        """Vrai si la valeur est nouvelle ou changée. Une correction garde l'heure de la première observation."""
        held, value = rows.get(at), (Decimal(close), Decimal(amount))
        proven = self.ready[name][asset]
        if held == value:
            if proven[at] is None:
                proven[at] = ready  # même valeur relue sous une horloge cohérente : prouvée à partir de là seulement
            return False
        rows[at], proven[at] = value, ready
        if held is None:
            self.seen[name][asset][at] = seen
        else:
            self.corrected[name][asset][at] = seen.observed_ms
        return True

    def _touch_base(self, at: int) -> None:
        """Un quart d'heure de la veille d'un ancrage fixe ses prix et ses poids : ses bougies sont à refaire."""
        anchor = pulse.anchor_of(at + pulse.DAY_S)
        if at < anchor:
            for key in [key for key in self.bars if pulse.anchor_of(key[2]) == anchor]:
                del self.bars[key]

    def _touch(self, at: int) -> None:
        """Une minute nouvelle annule la bougie qui la contient et celle qui s'ouvre sur sa clôture."""
        for interval, step in pulse.STEP_S.items():
            for start in {at // step * step, (at + 60) // step * step}:
                for mode in pulse.WEIGHTS:
                    self.bars.pop((mode, interval, start), None)

    def _forget(self, now_s: int) -> None:
        for asset in self.assets:
            for name, rows, keep in (("1m", self.closes, KEEP_S), ("15m", self.quarters, KEEP_QUARTERS_S)):
                for at in [at for at in rows[asset] if at < now_s - keep]:
                    del rows[asset][at]
                    self.seen[name][asset].pop(at, None)
                    self.corrected[name][asset].pop(at, None)
                    self.ready[name][asset].pop(at, None)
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

    def _base_inputs(self, at_s: int, mode: str) -> list[tuple]:
        """Valeurs dont dépend une base, sous la forme ``(série, actif, ouverture)``."""
        found = []
        for asset in self.assets:
            quarter = at_s - pulse.QUARTER_S
            if mode == "volume":
                found += [("15m", asset, at) for at in range(at_s - pulse.DAY_S, at_s, pulse.QUARTER_S)]
            elif quarter in self.quarters[asset]:
                found.append(("15m", asset, quarter))
            else:
                found.append(("1m", asset, at_s - 60))
        return found

    def _times(self, inputs) -> tuple[Seen | None, int | None, int | None]:
        """Heures d'un calcul : valeur arrivée en dernier, dernière correction, disponibilité de la version calculée.

        La disponibilité est le plus tardif des instants où chaque valeur tenue, corrigée ou non, a été observée.
        ``None`` s'il manque une seule valeur, ou une seule preuve.
        """
        seen = [self.seen[name][asset].get(at) for name, asset, at in inputs]
        corrected = [at_ms for name, asset, at in inputs if (at_ms := self.corrected[name][asset].get(at)) is not None]
        ready = [self.ready[name][asset].get(at) for name, asset, at in inputs]
        return _latest(seen), max(corrected, default=None), None if None in ready else max(ready)

    def document(self, interval: str, mode: str, now_ms: int) -> dict:
        step = pulse.STEP_S[interval]
        newest = max((max(rows) for rows in self.closes.values() if rows), default=None)
        read = [value for value in self.read_ms.values() if value is not None]
        if newest is None or not read:
            raise PulseUnavailable("PULSE_MISSING")
        if now_ms - max(read) > REFUSE_AFTER_MS:
            raise PulseUnavailable("PULSE_TOO_OLD")
        # Les sources arrivent l'une après l'autre : la dernière bougie attend les retardataires, dans une limite dite.
        complete = min(max(rows) if rows else 0 for rows in self.closes.values()) + 60
        grace = (now_ms - LATE_AFTER_MS) // 1000
        end = min(newest + 60, max(complete, grace)) // step * step
        start = end - COUNT[interval] * step
        bases: dict[int, pulse.Base] = {}
        base_times: dict[int, tuple] = {}
        out = []
        for at in range(start, end, step):
            anchor = pulse.anchor_of(at)
            if anchor not in bases:
                bases[anchor] = self._base(anchor, mode)
                base_times[anchor] = self._times(self._base_inputs(anchor, mode))
            key = (mode, interval, at)
            held = self.bars.get(key)
            if held is None or held["reasons"]:
                held = pulse.bar(bases[anchor], self.assets, self.closes, at, step, self.faults)
                self.bars[key] = held
                self.stats["bars_computed"] += 1
            out.append(self._row(held, base_times[anchor], now_ms))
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
            "collector_read_ms": self.read_ms[item.asset],
            "published_ms": self.published[item.asset],
            "observed_ms": self.observed[item.asset],
            "last_close_ms": (max(rows) + 60) * 1000 if rows else None,
            "fault": self.faults.get(item.asset),
        }

    def _row(self, found: dict, base_times: tuple, now_ms: int) -> dict:
        minutes = range(found["start_s"] - 60, found["end_s"], 60)
        own = self._times([("1m", asset, at) for asset in self.assets for at in minutes])
        seen = _latest([own[0], base_times[0]])
        fixes = [value for value in (own[1], base_times[1]) if value is not None]
        available = None
        if found["state"] == "COMPLETE" and own[2] is not None and base_times[2] is not None:
            available = max(own[2], base_times[2])
            if not found["end_s"] * 1000 <= available <= now_ms:
                available = None  # avant la fin de la bougie, ou après la réponse : heure impossible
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
            # Seul instant à partir duquel cette version peut servir, rejeu compris. Nul : ne pas s'en servir.
            "available_at_ms": available,
            # Provenance seulement. end_ms est l'heure de l'évènement ; les quatre suivantes sont nulles s'il manque une valeur.
            "collector_read_ms": seen and seen.collector_ms,
            "published_ms": seen and seen.published_ms,
            "first_observed_ms": seen and seen.observed_ms,
            "observed_at_start": seen and seen.at_start,
            "corrected_ms": max(fixes, default=None),
        }


def _latest(seen: list) -> Seen | None:
    """Heures de la valeur arrivée en dernier ; ``None`` s'il en manque une."""
    if None in seen:
        return None
    published = [value.published_ms for value in seen]
    observed = max(value.observed_ms for value in seen)
    return Seen(
        max(value.collector_ms for value in seen),
        None if None in published else max(published),
        observed,
        any(value.at_start for value in seen if value.observed_ms == observed),
    )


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
    with engine.lock:
        # L'heure est prise une fois le verrou obtenu, puis de nouveau après la lecture des fichiers.
        engine.refresh(now_ms or _clock(), _clock if now_ms is None else None)
        return engine.document(interval, weights, now_ms or _clock())


def _clock() -> int:
    return time.time_ns() // 1_000_000
