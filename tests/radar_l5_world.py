"""Capture L5 d'essai : le vrai outil suit un faux Radar pendant 26 heures simulées. Aucun réseau, aucune production."""

import gzip
import hashlib
import json
import os
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import radar_l5_watch as watch  # noqa: E402

BEGIN = 1_798_761_600  # 2027-01-01 00:00 UTC
QUIET, LEAVES, COMES, MOVES = "CALME_USDT", "SORT_USDT", "ENTRE_USDT", "CHANGE_USDT"
ALWAYS = ["A_USDT", "B_USDT", MOVES, QUIET]


class Clock:
    """Horloges simulées ; un tour coûte 20 ms de processeur."""

    def __init__(self, each=None):
        self.now, self.up, self.cpu, self.each = float(BEGIN), 1000.0, 0.0, each

    def time(self):
        return self.now

    def monotonic(self):
        return self.up

    def process_time(self):
        return self.cpu

    def sleep(self, seconds):
        for _ in range(4):  # le Radar publie pendant l'attente
            self.now, self.up = self.now + seconds / 4, self.up + seconds / 4
            self.each(self.now)
        self.cpu += 0.02

    def pass_(self, seconds):
        self.now, self.up = self.now + seconds, self.up + seconds

    def strftime(self, *args):
        return os_time.strftime(*args)

    def gmtime(self, *args):
        return os_time.gmtime(*args)


import time as os_time  # noqa: E402


class Radar:
    """Une passe par minute. ``still`` : marché immobile, la passe ne publie rien."""

    def __init__(self, folder: Path, still=False, back=None, same=None, lost=None, extra=None):
        self.back, self.same = back, same  # heure où l'actif sorti revient ; heure où un fichier est réécrit à l'identique
        self.lost, self.extra, self.passes = lost, extra, []  # (actif, début, fin) en heures : publié sans être vu, ou vu sans être déclaré
        self.live, self.ranking, self.still, self.published, self.next = folder / "live", folder / "radar.json", still, 0, 0.0
        self.live.mkdir(parents=True)
        self.ranked = [*ALWAYS, LEAVES]
        self.rank()
        for symbol in self.ranked:
            self.put(symbol, BEGIN - 30)
        self.published, self.next = 0, BEGIN + 30

    def rank(self):
        new = self.ranking.with_suffix(".t")
        new.write_text(json.dumps({"rows": [{"symbol": s, "status": "RANKED"} for s in self.ranked] + [{"symbol": "X_USDT", "status": "NO"}]}))
        os.replace(new, self.ranking)

    def put(self, symbol, at):
        venue = "OKX" if symbol == MOVES and at > BEGIN + 36_000 else "MEXC"
        bars = {n: [[int(at // s - i) * s * 1000, "1.5", "2"] for i in range(k, -1, -1)] for n, s, k in (("1m", 60, 30), ("5m", 300, 6), ("15m", 900, 4), ("1h", 3600, 2))}
        doc = {"schema": "market-candles/2", "venue": venue, "symbol": symbol, "read_ms": int(at * 1000), "series": bars}
        new = self.live / ".t"
        new.write_bytes(json.dumps(doc, separators=(",", ":")).encode() + b"\n")
        os.utime(new, (at, at))
        os.replace(new, self.live / f"{symbol}.json")
        self.published += 1

    late = None

    def __call__(self, now):
        if self.late and now >= self.late:
            self.late = None
            self.put(self.extra[0], now)
            self.published -= 1
        if now < self.next or self.still:
            return
        self.next += 60
        hour = (now - BEGIN) / 3600
        if hour > 5 and COMES not in self.ranked:
            self.ranked.remove(LEAVES)
            self.ranked.append(COMES)
            self.rank()
        for symbol in self.ranked:
            if symbol == QUIET:
                continue
            if self.lost and symbol == self.lost[0] and self.lost[1] <= hour < self.lost[2]:
                self.published += 1
                continue
            self.put(symbol, now)
        self.passes.append([now * 1000, now * 1000, [QUIET]])  # journal : QUIET n'a pas été mis à jour
        if self.extra and self.extra[1] <= hour < self.extra[2]:
            self.late = now + 30
        if self.same and hour > self.same:
            self.same, path = None, self.live / f"{QUIET}.json"
            new = self.live / ".t"
            new.write_bytes(path.read_bytes())
            os.utime(new, (now, now))
            os.replace(new, path)
        if self.back and hour > self.back:
            self.back = None
            self.ranked.append(LEAVES)
            self.rank()
        left = self.live / f"{LEAVES}.json"
        if left.exists() and now - left.stat().st_mtime > 7200 and LEAVES not in self.ranked:
            left.unlink()


def record(folder: Path, hours=26, still=False, unreadable=(), **more) -> int:
    """Lance le vrai outil. Rend le nombre de publications, compté par le faux Radar.

    ``unreadable`` : ``(actif, début, fin)`` en secondes depuis le départ ; la lecture du fichier y est refusée à l'outil."""
    radar = Radar(folder, still, **more)
    clock, plain = Clock(radar), Path.read_bytes

    def read_bytes(path):
        if sys._getframe(1).f_code.co_name == "turn" and any(path.stem == s and a <= clock.now - BEGIN < b for s, a, b in unreadable):
            raise PermissionError(13, "refusé")
        return plain(path)

    (folder / "capture").mkdir()
    fixed = {"/proc/self/status": 80_000, "/proc/meminfo": 4_000_000}
    with (
        mock.patch.object(watch, "time", clock), mock.patch.object(Path, "read_bytes", read_bytes), mock.patch.object(watch.os, "nice"), mock.patch.object(watch.os, "fsync"),
        mock.patch.object(watch, "memory", lambda path, key: fixed[path]), mock.patch.object(watch, "FREE_BYTES", 0),
    ):  # fmt: skip
        assert watch.Watch(radar.live, folder / "capture", hours, 20, radar.ranking).run() == "durée"
    (folder / "passes.json").write_text(json.dumps(radar.passes))
    return radar.published


def read(folder: Path) -> list:
    return [json.loads(raw) for path in sorted(folder.glob("capture-*")) for raw in gzip.decompress(path.read_bytes()).split(b"\n") if raw]


def seal(rows: list, numbers=True) -> list:
    """Refait numéros et chaîne : il ne reste que le défaut voulu, jamais un défaut de forme qui le trahirait."""
    last, out = "", []
    for number, row in enumerate(rows):
        row = {**row, "prev": last, **({"passe": number} if numbers else {})}
        raw = json.dumps(row, separators=(",", ":"), ensure_ascii=False).encode()
        last = hashlib.sha256(raw).hexdigest()
        out.append(raw)
    return out


def save(folder: Path, raws: list) -> Path:
    """Un membre gzip par ligne, un fichier pour 180 lignes."""
    folder.mkdir(parents=True)
    for i in range(0, max(len(raws), 1), 180):
        name = os_time.strftime("capture-%Y%m%d-%H.jsonl.gz", os_time.gmtime(BEGIN + i * 20))
        (folder / name).write_bytes(b"".join(gzip.compress(raw + b"\n", 1) for raw in raws[i : i + 180]))
    return folder
