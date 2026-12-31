"""Calcul incrémental des bougies (RADAR-OPT-01). Facultatif, éteint sans ``--incremental``.

Le fichier de bougies reste la seule source. À côté, un petit index sans aucun prix dit : « ce fichier, à cette
empreinte, a déjà passé tous les contrôles, et voici où sont ses lignes ». Les lignes closes que rien ne touche sont alors
recopiées telles quelles ; les autres sont refaites par les mêmes fonctions que d'habitude, puis contrôlées.

Au moindre doute, le calcul complet est utilisé, avec les réponses déjà reçues. À chaque passe, quelques actifs sont aussi
refaits en entier et comparés octet pour octet. Rien de tout cela ne change les appels, le résumé ni le code de sortie :
les diagnostics vont dans un dossier à part.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
from collections import Counter
from pathlib import Path

from . import bars, bars_collect
from .compute import same_trades

FORMAT = 1
MAX_INDEX = 16_384
MAX_HOLES = 256  # au-delà, pas d'index : relire tout coûte alors moins que tout vérifier
MAX_NOTES = 64_000_000
MAX_PROOFS = 20
CHECKED = 4
CURSOR = ".controle"
_RULES = ("bars", "bars_collect", "bars_index", "collect", "compute", "contract", "venues")
_BODY = {"format", "rules", "symbol", "venue", "contract", "read_ms", "size", "sha256", "series"}
_PART = {"at", "end", "rows", "first", "last", "closed", "closed_rows", "closed_last", "holes"}


class Doubt(Exception):
    """L'index ou le fichier ne permet pas le raccourci : calcul complet."""


def _sure(ok: bool, what: str) -> None:
    if not ok:
        raise Doubt(what)


def rules() -> str:
    """Empreinte du code qui calcule, contrôle et écrit : un changement de code périme tous les index."""
    found = hashlib.sha256(f"{FORMAT} {sys.version}".encode())
    for name in _RULES:
        found.update(Path(__file__).with_name(f"{name}.py").read_bytes())
    return found.hexdigest()


def index_path(path: Path) -> Path:
    return path.with_name(f".{path.stem}.index")


def _row(at: int) -> bytes:
    return b"[%d000," % at


# ── Index ───────────────────────────────────────────────────────────────────


def _part(raw: bytes, name: str, at: int, end: int, times: list, closed_rows: int) -> dict:
    """``times`` : ouvertures des lignes, en secondes ; les ``closed_rows`` premières sont closes."""
    step = bars.STEP_S[name]
    grid = range(times[0], times[-1] + step, step)
    known = set(times) if len(grid) != len(times) else ()
    opened = raw.find(_row(times[closed_rows]), at, end) - 1 if closed_rows < len(times) else end
    return {
        "at": at, "end": end, "rows": len(times), "first": times[0], "last": times[-1],
        "closed": opened, "closed_rows": closed_rows, "closed_last": times[closed_rows - 1],
        "holes": [t for t in grid if t not in known] if known else [],
    }  # fmt: skip


def describe(raw: bytes, doc: dict, version: str) -> dict:
    """Index d'un fichier que ``bars.validate`` vient d'accepter."""
    series, at = {}, 0
    names = list(bars.STEP_S)
    for name, after in zip(names, [*names[1:], None]):
        rows = doc["series"][name]
        closed = sum(row[6] for row in rows[-3:]) + len(rows[:-3])  # au plus deux lignes ouvertes, à la fin
        _sure(closed > 0, "série sans ligne close")
        at = raw.index(b'"%s":[' % name.encode(), at) + len(name) + 4
        end = raw.index(b'],"%s":[' % after.encode(), at) if after else len(raw) - 4
        series[name] = _part(raw, name, at, end, [row[0] // 1000 for row in rows], closed)
    return _body(raw, doc, version, series)


def _body(raw: bytes, doc: dict, version: str, series: dict) -> dict:
    _sure(sum(len(part["holes"]) for part in series.values()) <= MAX_HOLES, "trop de trous")
    who = {name: doc[name] for name in ("symbol", "venue", "contract", "read_ms")}
    return {"format": FORMAT, "rules": version, **who, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "series": series}


def seal(body: dict) -> bytes:
    text = json.dumps(body, separators=(",", ":")).encode()
    return hashlib.sha256(text).hexdigest().encode() + b"\n" + text + b"\n"


def unseal(sealed: bytes) -> dict:
    """Intégrité propre de l'index, puis forme exacte."""
    _sure(len(sealed) <= MAX_INDEX, "index trop grand")
    digest, _, rest = sealed.partition(b"\n")
    _sure(rest.endswith(b"\n") and hashlib.sha256(rest[:-1]).hexdigest().encode() == digest, "index abîmé")
    body = json.loads(rest)
    _sure(isinstance(body, dict) and set(body) == _BODY, "champs de l'index")
    _sure(isinstance(body["series"], dict) and list(body["series"]) == list(bars.STEP_S), "séries de l'index")
    for part in body["series"].values():
        _sure(isinstance(part, dict) and set(part) == _PART and isinstance(part["holes"], list), "champs d'une série")
        _sure(all(type(v) is int for k, v in part.items() if k != "holes"), "nombres d'une série")
        _sure(all(type(v) is int for v in part["holes"]), "trous d'une série")
    return body


def verify(raw: bytes, body: dict, version: str, market, symbol: str, read_ms: int) -> None:
    """Ce que dit l'index est recompté dans le fichier : son empreinte seule ne prouve pas l'index."""
    _sure(body["format"] == FORMAT and body["rules"] == version, "version")
    _sure((body["symbol"], body["venue"], body["contract"]) == (symbol, market.venue, market.contract), "autre marché")
    _sure(symbol == market.symbol, "nom du fichier")
    _sure(type(body["read_ms"]) is int and body["read_ms"] <= read_ms, "heure qui recule")
    _sure(body["size"] == len(raw) and hashlib.sha256(raw).hexdigest() == body["sha256"], "empreinte du fichier")
    parts = body["series"]
    names, end = list(parts), None
    for name in names:
        part, mark = parts[name], b'"%s":[' % name.encode()
        at = part["at"]
        _sure(len(mark) < at <= part["closed"] <= part["end"] <= len(raw), f"{name} : bornes")
        _sure(raw[at - len(mark) : at] == mark, f"{name} : début")
        _sure(end is None or at - len(mark) == end + 2 and raw[end : end + 2] == b"],", f"{name} : suite")
        end = part["end"]
        _check_part(raw, name, part)
    _sure(raw[end:] == b"]}}\n", "fin du fichier")
    head = json.loads(raw[: parts[names[0]]["at"]] + b"]}}")
    same = ("symbol", "venue", "contract", "read_ms")
    _sure(head["schema"] == bars.SCHEMA and all(head[k] == body[k] for k in same), "en-tête du fichier")


def _check_part(raw: bytes, name: str, part: dict) -> None:
    step, at, end, closed, holes = bars.STEP_S[name], part["at"], part["end"], part["closed"], part["holes"]
    first, last, done = part["first"], part["last"], part["closed_last"]
    _sure(0 < first <= done <= last and not any(t % step for t in (first, last, done)), f"{name} : dates")
    _sure(raw.startswith(_row(first), at) and raw.startswith(_row(last), raw.rfind(b"[", at, end)), f"{name} : première et dernière")
    _sure(raw.startswith(_row(done), raw.rfind(b"[", at, closed)) and raw[closed - 6 : closed] == b",true]", f"{name} : dernière close")
    _sure(0 < part["closed_rows"] <= part["rows"] <= bars.KEEP[name], f"{name} : compteurs")
    after = raw.count(b"[", closed, end)
    _sure(raw.count(b"[", at, closed) == part["closed_rows"] and after == part["rows"] - part["closed_rows"], f"{name} : lignes")
    _sure(closed == end or raw[closed : closed + 2] == b",[" and raw.count(b",false]", closed, end) == after, f"{name} : ouvertes")
    _sure(raw[end - 1 : end] == b"]", f"{name} : fin")
    _sure(holes == sorted(set(holes)) and all(first < t < last and t % step == 0 for t in holes), f"{name} : trous")
    # Heures distinctes, sur la grille : le bon nombre de lignes et l'absence de chaque trou donnent l'ensemble exact.
    _sure(part["rows"] == (last - first) // step + 1 - len(holes), f"{name} : compte des trous")
    _sure(all(raw.find(_row(t), at, end) < 0 for t in holes), f"{name} : trou présent dans le fichier")


# ── Lecture du fichier par morceaux ─────────────────────────────────────────


class Rows:
    """Lignes closes d'une série, sans la convertir."""

    def __init__(self, raw: bytes, name: str, part: dict):
        self.raw, self.step, self.part, self.holes = raw, bars.STEP_S[name], part, set(part["holes"])

    def has(self, t: int) -> bool:
        return self.part["first"] <= t <= self.part["closed_last"] and t % self.step == 0 and t not in self.holes

    def next(self, t: int) -> int | None:
        """Première ligne close ouverte à ``t`` ou après."""
        t = max(-(-t // self.step) * self.step, self.part["first"])
        while t in self.holes:
            t += self.step
        return t if t <= self.part["closed_last"] else None

    def opened_before(self, t: int) -> bool:
        """Une ligne encore ouverte avant ``t`` : elle ne serait ni gardée ni refaite."""
        at = self.part["closed"] + 2
        return self.part["closed"] < self.part["end"] and int(self.raw[at : self.raw.index(b",", at)]) // 1000 < t

    def place(self, t: int | None) -> int:
        if t is None:
            return self.part["closed"] + 1  # après la virgule qui suivrait
        found = self.raw.find(_row(t), self.part["at"], self.part["closed"])
        _sure(found >= 0, "ligne introuvable")
        return found

    def since(self, t: int) -> dict:
        start = self.place(self.next(t))
        return self._read(start, self.part["closed"]) if start < self.part["closed"] else {}

    def one(self, t: int) -> tuple:
        start = self.place(t)
        return self._read(start, self.raw.index(b"]", start) + 1)[t]

    def _read(self, start: int, end: int) -> dict:
        rows = json.loads(b"[" + self.raw[start:end] + b"]")
        return bars.held({"series": {"x": rows}}, "x")

    def between(self, start: int, cut: int) -> tuple[bytes, list, int, int]:
        """Texte, dernière ligne, première et dernière heure des lignes closes de ``start`` à ``cut`` exclu."""
        first = self.next(start)
        _sure(first is not None and first < cut, "rien à garder")
        a, b = self.place(first), self.place(self.next(cut)) - 1
        text = self.raw[a:b]
        last = json.loads(text[text.rindex(b"[") :])
        return text, last, first, last[0] // 1000


# ── Calcul ──────────────────────────────────────────────────────────────────


def first_minute(body: dict, read_ms: int) -> int:
    """Première minute à demander : exactement celle du calcul complet, sinon ``Doubt``."""
    minutes, quarters = (Rows(b"", name, body["series"][name]) for name in ("1m", "15m"))
    oldest, last = bars.covered_from(read_ms), minutes.part["closed_last"]
    before = bars.covered_from(body["read_ms"])
    _sure(all(quarters.has(t) for t in range(-(-before // 900) * 900, oldest, 900)), "quart d'heure natif à relire")
    late = [t for t in minutes.part["holes"] if oldest <= t < last]
    missing = oldest if minutes.part["first"] > oldest and oldest < last else min([*late, last])
    return max(oldest, min(missing, last) - bars_collect.OVERLAP_S)


def build(raw: bytes, body: dict, fresh: dict, start: int, read_ms: int, wide: bool, version: str) -> tuple[bytes, dict]:
    """Nouveau fichier et son index. Toute bougie touchée par une minute reçue est refaite et contrôlée."""
    old = {name: Rows(raw, name, part) for name, part in body["series"].items()}
    low = min(fresh)
    _sure(low >= start and not any(t % 60 for t in fresh), "minutes hors de la demande")
    cut = {name: low // step * step for name, step in bars.STEP_S.items()}
    known = old["1m"].since(cut["15m"])
    common = known.keys() & fresh.keys()
    _sure(bool(common) and all(known[t] == fresh[t] for t in common), "recouvrement différent")
    minutes = {**known, **fresh}
    derived = bars.aggregate(minutes, 60, 900, read_ms)
    held = old["15m"].since(cut["1h"])
    _sure(all(same_trades(derived[t], held[t], wide) for t in derived.keys() & held.keys()), "minutes et quart d'heure")
    covered, last, running = bars.covered_from(read_ms), max(minutes), read_ms // 900_000 * 900
    quarters = {**{t: bar for t, bar in held.items() if t < cut["15m"] or t < covered}, **derived}
    hours = bars.aggregate(quarters, 900, 3600, read_ms)
    if running not in quarters and last >= running:
        hours.pop(running // 3600 * 3600, None)
    found = {"1m": minutes, "5m": bars.aggregate(minutes, 60, 300, read_ms), "15m": quarters, "1h": hours}

    before = last - bars.DAY_S
    before = minutes.get(before) or (old["1m"].one(before) if before < low and old["1m"].has(before) else None)
    who = {name: body[name] for name in ("venue", "contract", "symbol")}
    doc = {
        "schema": bars.SCHEMA, "venue": who["venue"], "contract": who["contract"], "product": "PERP", "symbol": who["symbol"],
        "read_ms": read_ms, "change_24h_pct": None if before is None else float((minutes[last][3] / before[0] - 1) * 100),
    }  # fmt: skip
    pieces = [json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False)[:-1].encode(), b',"series":{']
    size, series, checked = sum(map(len, pieces)), {}, {}
    for name, step in bars.STEP_S.items():
        oldest = read_ms // 1000 // step * step - (bars.KEEP[name] - 1) * step
        _sure(not old[name].opened_before(cut[name]), "ligne ouverte non refaite")
        kept, joint, first, end = old[name].between(oldest, cut[name])
        rows = bars._rows({t: bar for t, bar in found[name].items() if t >= cut[name]}, step, bars.KEEP[name], read_ms)
        checked[name] = [joint, *rows]
        done = [row for row in rows if row[6]]
        _sure(rows[: len(done)] == done, "ligne ouverte avant une ligne close")
        head = b'%s"%s":[' % (b"," if series else b"", name.encode())
        texts = [_text(done), _text(rows[len(done) :])]
        text = b",".join(filter(None, [kept, *texts]))
        at = size + len(head)
        times = [row[0] // 1000 for row in rows]
        holes = [t for t in body["series"][name]["holes"] if first < t < end]
        seen = set(times)
        holes += [t for t in range(end + step, times[-1] if times else end, step) if t not in seen]
        count = (end - first) // step + 1 - sum(t < end for t in holes)
        _sure(count + len(rows) <= bars.KEEP[name], "trop de lignes")
        series[name] = {
            "at": at, "end": at + len(text), "rows": count + len(rows), "first": first, "last": times[-1] if times else end,
            "closed": at + len(kept) + (len(texts[0]) + 1 if done else 0), "closed_rows": count + len(done),
            "closed_last": done[-1][0] // 1000 if done else end, "holes": holes,
        }  # fmt: skip
        pieces += [head, text, b"]"]
        size = at + len(text) + 1
    # Tout ce qui est neuf passe le contrôle habituel, avec la dernière ligne gardée : l'ordre est donc vérifié à la jonction.
    bars.validate({**doc, "series": checked})
    new = b"".join([*pieces, b"}}\n"])
    return new, _body(new, doc, version, series)


def _text(rows: list) -> bytes:
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()[1:-1]


# ── Passe ───────────────────────────────────────────────────────────────────


class Incremental:
    """``encode`` et ``store`` : mise en texte et écriture atomique de ``collect``. ``notes`` : diagnostics et preuves, à part."""

    def __init__(self, notes: Path, encode, store, checked: int | None = None):
        self.notes, self.encode, self.store = notes, encode, store
        self.lock, self.turn, self.counts, self.why = threading.Lock(), None, Counter(), Counter()
        self.checked = CHECKED if checked is None else checked
        self.divergent: list = []
        try:
            # Sans endroit où garder une preuve, pas de raccourci.
            self.version = rules() if notes.is_dir() and os.access(notes, os.W_OK | os.X_OK) else None
        except OSError:
            self.version = None

    def start(self, folder: Path, symbols: list) -> None:
        """Les actifs contrôlés suivent, par ordre alphabétique, le dernier contrôlé de la passe d'avant."""
        if self.turn is not None:
            return
        try:
            after = json.loads((folder / CURSOR).read_bytes())["after"]
            after = after if isinstance(after, str) else ""
        except (OSError, ValueError, KeyError, TypeError):
            after = ""
        symbols = sorted(symbols)
        self.turn = ([s for s in symbols if s > after] + [s for s in symbols if s <= after])[: self.checked]

    def refresh(self, client, market, path: Path, now_ms) -> None:
        """Publie un actif. Mêmes appels, mêmes refus et mêmes octets que le calcul complet."""
        try:
            raw = path.read_bytes()
        except OSError:
            raw = None
        read_ms, body, fresh, ready, start = now_ms(), None, None, None, 0
        why = ""
        try:
            _sure(self.version is not None, "raccourci indisponible")
            _sure(raw is not None and len(raw) <= bars.MAX_BYTES, "pas de fichier")
            body = unseal(index_path(path).read_bytes())
            verify(raw, body, self.version, market, path.stem, read_ms)
            start = first_minute(body, read_ms)
        except Exception as exc:
            body, why = None, _reason(exc)
        if body is not None:
            fresh = bars_collect._minutes(client, market, start, read_ms)  # mêmes erreurs qu'au calcul complet
            try:
                ready = build(raw, body, fresh, start, read_ms, client.venue.wide_minutes, self.version)
            except Exception as exc:
                why = _reason(exc)
        check = ready is not None and market.symbol in (self.turn or ())
        if ready is None or check:
            ready = self._full(client, market, path, raw, read_ms, fresh, ready)
        self._count("raccourci" if not why else "complet", why)
        new, body = ready
        self.store(path, new, bars.MAX_BYTES)
        if body is not None:
            try:
                self.store(index_path(path), seal(body), MAX_INDEX)
            except (OSError, ValueError):
                self._count("index non écrit")  # l'ancien index ne correspond plus au fichier : il sera refusé

    def _full(self, client, market, path: Path, raw, read_ms: int, fresh, ready) -> tuple:
        """Calcul complet, avec les minutes déjà reçues. ``ready`` : résultat du raccourci à contrôler."""
        previous = bars_collect.parse(raw, path) if raw is not None else None
        try:
            doc = bars_collect.read_at(client, market, previous, read_ms, fresh)
            new = self.encode(doc)
        except Exception as exc:
            if ready is not None:
                self._diverged(path, raw, ready[0], f"{type(exc).__name__}: {exc}".encode())
            raise
        if ready is not None:
            self._count("contrôlé")
            if new != ready[0]:
                self._diverged(path, raw, ready[0], new)
                return new, None
            return ready
        try:
            _sure(self.version is not None, "raccourci indisponible")
            return new, describe(new, doc, self.version)
        except Exception:
            return new, None

    def _diverged(self, path: Path, *found: bytes) -> None:
        """Le calcul complet l'emporte ; l'écart est gardé et déclaré, jamais effacé."""
        self._count("divergence")
        with self.lock:
            self.divergent.append(path.stem)
        try:
            index_path(path).replace(self.notes / f"{path.stem}.dernier-index")
        except OSError:
            index_path(path).unlink(missing_ok=True)
        try:
            if len(list(self.notes.glob("divergence-*.avant"))) < MAX_PROOFS:
                name = f"divergence-{path.stem}-{hashlib.sha256(b''.join(found)).hexdigest()[:16]}"
                for kind, data in zip(("avant", "raccourci", "complet"), found):
                    (self.notes / f"{name}.{kind}").write_bytes(data)
        except OSError:
            pass

    def _count(self, name: str, why: str = "") -> None:
        with self.lock:
            self.counts[name] += 1
            if why:
                self.why[why] += 1

    def finish(self, folder: Path, now_ms: int) -> None:
        """Curseur, index orphelins et diagnostics. Aucun échec ici ne touche la passe."""
        try:
            for path in folder.glob(".*_USDT.index"):
                if not (folder / f"{path.stem[1:]}.json").exists():
                    path.unlink(missing_ok=True)
            if self.turn:
                self.store(folder / CURSOR, json.dumps({"after": self.turn[-1]}).encode(), MAX_INDEX)
        except (OSError, ValueError):
            self._count("rangement manqué")
        line = {
            "at_ms": now_ms, "verdict": "FAIL" if self.divergent else "OK", "counts": dict(self.counts), "why": dict(self.why),
            "checked": self.turn or [], "divergent": sorted(self.divergent), "rules": self.version,
        }  # fmt: skip
        try:
            path = self.notes / "incremental.jsonl"
            # Journal plein : une divergence est écrite quand même.
            if self.divergent or not path.exists() or path.stat().st_size < MAX_NOTES:
                with path.open("a") as stream:
                    stream.write(json.dumps(line, ensure_ascii=False) + "\n")
        except OSError:
            pass


def _reason(exc: Exception) -> str:
    if isinstance(exc, Doubt):
        return str(exc)
    return "pas d'index" if isinstance(exc, FileNotFoundError) else f"imprévu : {type(exc).__name__}"
