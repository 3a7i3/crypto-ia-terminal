"""EX-MKT-18 : DOM + Tape en direct, calculé à la lecture depuis l'historique continu des carnets (EX-MKT-17). GET seul.

Le fichier de l'heure en cours reçoit un relevé par seconde. Seules ses lignes nouvelles sont lues, et les dernières minutes
gardées en mémoire. Aucune écriture, aucun signal, aucune décision.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
from pathlib import Path
from statistics import median

from observability.market_books.quality import cuts_trades
from observability.market_books.record import HOUR_MS, READABLE
from observability.scanner_radar.venues import VENUES

ROOT_ENV, LIVE_ENV = "OPERATOR_MARKET_BOOKS_DIR", "OPERATOR_MARKET_BOOKS_LIVE_DIR"
WINDOW_MS = 5 * 60_000
FIRST_BYTES = 8_000_000  # lus au plus à la première demande : bien plus que la fenêtre
FRESH_MS = 5_000  # un carnet plus vieux n'est plus un carnet actuel
LATE_MS = 15_000
CLOCK_MS = 60_000
ROWS = 14
WALL = 4  # un mur pèse au moins quatre fois la ligne médiane de son côté
WALL_ROWS = 12
GROUPS = (1, 2, 5)
SIZES = {"all": 0.0, "big": 0.9, "huge": 0.99}
MINUTE_MS, PRESSURE_MS = 60_000, 10_000
ORDERS, GONE = 40, 8
EPS = 1e-6
SYMBOL = re.compile(r"[A-Z0-9]{1,24}_USDT\Z")


class DomUnavailable(Exception):
    def __init__(self, code: str, status: int = 503):
        super().__init__(code)
        self.code, self.status = code, status


class Tail:
    """Dernières minutes d'une crypto : carnets, transactions et coupures, dans l'ordre d'écriture."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.hour, self.at, self.rest = 0, 0, b""
        self.unit: float | None = None
        self.books: dict[str, list] = {}
        self.fills: list = []
        self.gaps: list = []  # [lu, exchange, ouvert] pour les transactions

    def update(self, now: int) -> None:
        hours = [int(path.stem) for path in self.folder.glob("*.jsonl") if path.stem.isdigit()]
        wanted = sorted(hour for hour in hours if hour >= max(self.hour, (now - WINDOW_MS) // HOUR_MS * HOUR_MS))
        for hour in wanted:
            if hour != self.hour:
                self.hour, self.at, self.rest = hour, 0, b""
            self._read(self.folder / f"{hour}.jsonl")
        oldest = now - WINDOW_MS
        self.books = {name: kept for name, rows in self.books.items() if (kept := [row for row in rows if row[1] > oldest])}
        self.fills = [row for row in self.fills if row[1] > oldest]
        self.gaps = [row for row in self.gaps if row[0] > oldest]

    def _read(self, path: Path) -> None:
        with path.open("rb") as stream:
            if self.at == 0:
                self._take(stream.readline())
                self.at = stream.tell()
            size = stream.seek(0, os.SEEK_END)
            if size - self.at > FIRST_BYTES:
                stream.seek(size - FIRST_BYTES)
                stream.readline()  # ligne entamée
                self.rest = b""
            else:
                stream.seek(self.at)
            raw = self.rest + stream.read(FIRST_BYTES)
            self.at = stream.tell()
        lines = raw.split(b"\n")
        self.rest = lines.pop()  # peut-être en cours d'écriture
        for line in lines:
            self._take(line)

    def _take(self, line: bytes) -> None:
        try:
            row = json.loads(line)
        except ValueError:
            return  # ligne coupée par un arrêt : sautée, jamais réparée
        if isinstance(row, dict):
            if row.get("schema") not in READABLE or not row["unit"] > 0:
                raise ValueError("schéma inconnu")
            self.unit = row["unit"]
        elif row[0] == "b":
            self.books.setdefault(row[2], []).append(row[:13])  # les champs ajoutés ensuite ne servent pas ici
        elif row[0] == "t":
            self.fills.append(row[:7])
        elif row[0] == "o" and row[3] == "transactions" or cuts_trades(row):
            self.gaps.append([row[1], row[2], row[0] == "o"])


class Book:
    """Un relevé : tranches complètes, montants en USDT."""

    def __init__(self, row: list):
        _, self.at, self.venue, source, self.bid, self.bid_usd, self.ask, self.ask_usd, self.push, _, self.first, self.buy, self.sell = row
        self.lag = self.at - source  # âge du carnet au moment du relevé, en heure de l'exchange
        self.middle, self.last = (self.bid + self.ask) / 2, self.first + len(self.buy) - 1

    def bins(self, unit: float, group: int, aligned: bool, sell: bool):
        """Montant par ligne et rang de la première ligne. ``read(rang)`` : la ligne est connue en entier.

        Un exchange : ligne ``k`` = vrai prix ``k × pas``, bord le plus loin du milieu. ``aligned`` : ``k × pas`` = distance au
        milieu ; une tranche entre dans la ligne où elle est contenue en entier, donc un cumul ne dépasse jamais sa distance."""
        step, out = unit * group, {}
        base = self.middle if aligned else 0.0
        for i, usd in enumerate(self.sell if sell else self.buy):
            if usd:
                edge = (self.first + i + 1 if sell else self.first + i) * unit
                k = rank(edge - base, step, sell)
                out[k] = out.get(k, 0) + usd
        if aligned:
            start = 1 if sell else -1
        else:
            start = rank(self.ask if sell else self.bid, step, sell)
        end = (self.last + 1 if sell else self.first) * unit

        def read(k: int) -> bool:
            return k * step + base <= end + EPS * unit if sell else k * step + base >= end - EPS * unit

        return out, start, read


def rank(price: float, step: float, sell: bool) -> int:
    return math.ceil(price / step - EPS) if sell else math.floor(price / step + EPS)


def wall_line(rows) -> float:
    """Montant à partir duquel une ligne est un mur ; ``rows`` : montants des lignes connues en entier."""
    full = [usd for usd in rows if usd > 0]
    return median(full) * WALL if len(full) >= 4 else math.inf


def ladder(books: list[Book], fills: list, unit: float, group: int, aligned: bool) -> dict:
    step, sides = unit * group, {}
    middles = {book.venue: book.middle for book in books}
    for sell in (True, False):
        parts = [book.bins(unit, group, aligned, sell) for book in books]
        rows, total, least = [], 0, False
        for i in range(ROWS if parts else 0):
            k = parts[0][1] + (i if sell else -i)
            seen = sum(read(k) for _, _, read in parts)
            usd = sum(out.get(k, 0) for out, _, _ in parts)
            total, least = total + usd, least or seen < len(parts)
            rows.append({"rank": k, "price": _round(k * step), "usdt": usd if seen or usd else None, "partial": seen < len(parts),
                         "total": total, "total_partial": least, "bought": 0.0, "sold": 0.0})  # fmt: skip
        index = {row["rank"]: row for row in rows}
        for _, _, venue, price, usd, buy, _ in fills:
            middle = middles.get(venue)
            if middle is None or (price > middle) != sell:
                continue
            if row := index.get(rank(price - (middle if aligned else 0), step, sell)):
                row["bought" if buy else "sold"] += usd
        line = wall_line([row["usdt"] for row in rows if not row["partial"]])
        for row in rows:
            row["bought"], row["sold"] = round(row["bought"]), round(row["sold"])
            row["wall"] = not row["partial"] and row["usdt"] >= line
        sides["asks" if sell else "bids"] = rows
    depth = 0
    for ask, bid in zip(sides["asks"], sides["bids"]):
        if ask["total_partial"] or bid["total_partial"]:
            break
        depth += 1
    bid, ask = (sides[name][depth - 1]["total"] if depth else None for name in ("bids", "asks"))
    share = 100 * bid / (bid + ask) if depth and bid + ask else None
    return {**sides, "balance": {"buy_pct": share, "reach": _round(depth * step) if depth else None}}


def walls(books: list[Book], fills: list, unit: float, group: int) -> tuple[list, list]:
    """Vie des murs d'un exchange : ceux qui tiennent encore et ceux qui ont disparu, exécutés ou retirés (estimation)."""
    hits: dict[tuple, list] = {}
    for _, at, _, price, usd, buy, _ in fills:
        hits.setdefault((bool(buy), rank(price, unit * group, bool(buy))), []).append((at, usd))
    held: dict[tuple, dict] = {}
    gone, before = [], None
    for book in books:
        if before is not None and book.at - before > FRESH_MS:
            held.clear()  # carnet coupé : on ne sait pas ce que ces murs sont devenus
        for sell in (True, False):
            out, start, read = book.bins(unit, group, False, sell)
            line = wall_line([out.get(k, 0) for k in _ranks(start, sell) if read(k)])
            for key in [key for key in held if key[0] == sell]:
                wall, now = held[key], out.get(key[1], 0)
                if not read(key[1]):
                    del held[key]
                elif now < wall["last"] / 2 or now < wall["peak"] / 2:
                    del held[key]
                    if wall["count"] > 1:
                        done = sum(usd for at, usd in hits.get(key, ()) if wall["seen"] - 1000 <= at < book.at + 500)
                        part = min(1.0, done / max(1.0, wall["last"] - now))
                        gone.append({**wall, "end": book.at, "part": part})
                else:
                    wall.update(last=now, peak=max(now, wall["peak"]), seen=book.at, count=wall["count"] + 1)
            for k in _ranks(start, sell):
                usd = out.get(k, 0)
                if usd >= line and read(k) and (sell, k) not in held:
                    held[sell, k] = {"sell": sell, "rank": k, "born": book.at, "least": before is None or book.at - before > FRESH_MS,
                                     "last": usd, "peak": usd, "seen": book.at, "count": 1}  # fmt: skip
        before = book.at
    return list(held.values()), gone


def _ranks(start: int, sell: bool) -> range:
    return range(start, start + WALL_ROWS) if sell else range(start, start - WALL_ROWS, -1)


def orders(fills: list) -> list[dict]:
    """Exécutions réunies : même exchange, même milliseconde, même sens."""
    out: dict[tuple, dict] = {}
    for _, at, venue, price, usd, buy, count in fills:
        found = out.setdefault((at, venue, buy), {"at": at, "venue": venue, "price": price, "usdt": 0.0, "count": 0, "buy": bool(buy)})
        found["usdt"] += usd
        found["count"] += count
    return sorted(out.values(), key=lambda row: row["at"])


def _round(value: float) -> float:
    return float(f"{value:.10g}")


def view(tail: Tail, state: dict, params: dict, now: int) -> dict:
    asked, group, size = params["source"], params["group"], params["size"]
    names = list(VENUES) if asked == "ALL" else [asked]
    unit = tail.unit
    latest = {name: Book(rows[-1]) for name, rows in tail.books.items()}
    live = [latest[name] for name in names if name in latest and now - latest[name].at + max(0, latest[name].lag) <= FRESH_MS]
    fills = [row for row in tail.fills if row[2] in names]
    minute = [row for row in fills if row[1] > now - MINUTE_MS]
    book = ladder(live, minute, unit, group, asked == "ALL")
    disappeared = []
    if asked != "ALL" and live:
        held, gone = walls([Book(row) for row in tail.books[asked]], fills, unit, group)
        ages = {(wall["sell"], wall["rank"]): wall for wall in held}
        for sell, rows in ((True, book["asks"]), (False, book["bids"])):
            for row in rows:
                wall = ages.get((sell, row["rank"])) if row["wall"] else None
                row["wall_ms"], row["wall_least"] = (now - wall["born"], wall["least"]) if wall else (None, False)
        for wall in gone[: -GONE - 1 : -1]:
            fate = "executed" if wall["part"] >= 0.5 else "withdrawn" if wall["part"] < 0.2 else "mixed"
            disappeared.append({
                "side": "sell" if wall["sell"] else "buy", "price": _round(wall["rank"] * unit * group), "usdt": wall["peak"], "fate": fate,
                "executed_pct": 100 * wall["part"], "lasted_ms": wall["end"] - wall["born"], "least": wall["least"], "end_ms": wall["end"],
            })  # fmt: skip
    whole = orders(fills)
    sizes = sorted(row["usdt"] for row in whole)
    cuts = {name: math.floor(sizes[int((len(sizes) - 1) * share)]) if share and sizes else 0 for name, share in SIZES.items()}
    shown = [row for row in reversed(whole) if row["usdt"] >= cuts[size]][:ORDERS]
    push = [row[8] for name in names for row in tail.books.get(name, []) if row[1] > now - PRESSURE_MS]
    bought, sold = (sum(row[4] for row in minute if bool(row[5]) == side) for side in (True, False))
    # Transactions pas lues pendant toute la dernière minute : les montants exécutés sont des minimums.
    cut = {name for at, name, _ in tail.gaps if at > now - MINUTE_MS}
    # Un carnet en retard annonce que des transactions attendent encore dans la même connexion.
    cut |= {name for name, found in latest.items() if found.lag > FRESH_MS}
    partial = [name for name in names if name in cut or not (state["venues"].get(name) or {}).get("connected")]
    return {
        "symbol": params["symbol"], "source": asked, "aligned": asked == "ALL", "unit": unit, "price_step": _round(unit * group),
        "at_ms": max((row.at for row in latest.values()), default=None), "window_ms": WINDOW_MS, "wall_times": WALL,
        "middle": median(row.middle for row in live) if live else None,
        "missing": [name for name in names if name not in {row.venue for row in live}],
        **book, "walls_gone": disappeared,
        "orders": [{**row, "usdt": round(row["usdt"])} for row in shown], "cuts": cuts, "size": size,
        "trades_partial": partial,
        "measures": {
            "spread_bp": median((b.ask - b.bid) / b.middle * 1e4 for b in live) if live else None,
            "micro_bp": median(((b.bid * b.ask_usd + b.ask * b.bid_usd) / (b.bid_usd + b.ask_usd) / b.middle - 1) * 1e4 for b in live) if live else None,
            "pressure_10s": sum(push) if live and push else None,
            "bought_60s": round(bought), "sold_60s": round(sold), "orders_per_s": sum(row["at"] > now - PRESSURE_MS for row in whole) / 10,
        },
        "venues": [
            {"venue": name, "book_ms": now - latest[name].at if name in latest else None, "middle": latest[name].middle if name in latest else None}
            for name in VENUES
        ],
    }  # fmt: skip


_tails: dict[tuple, Tail] = {}
_lock = threading.Lock()


def _folder(name: str) -> Path:
    value = os.environ.get(name, "").strip()
    if not value:
        raise DomUnavailable("TAPE_DOM_NOT_INSTALLED")
    return Path(value)


def read(params: dict, now: int) -> dict:
    root, live = _folder(ROOT_ENV) / "carnets", _folder(LIVE_ENV)
    symbol, source, group, size = params.get("symbol", ""), params.get("source") or "ALL", params.get("step") or "1", params.get("size") or "all"
    if (set(params) - {"symbol", "source", "step", "size"} or SYMBOL.fullmatch(symbol) is None or source not in ("ALL", *VENUES)
            or group not in map(str, GROUPS) or size not in SIZES):  # fmt: skip
        raise DomUnavailable("TAPE_BAD_REQUEST", 400)
    try:
        state = json.loads((live / "etat.json").read_bytes())
        if state["schema"] != "market-books-state/1" or state["written_ms"] - now > CLOCK_MS:
            raise ValueError("état")
        if not (root / symbol).is_dir():
            raise DomUnavailable("TAPE_DOM_NOT_READ", 404)
        with _lock:
            tail = _tails.setdefault((root, symbol), Tail(root / symbol))
            try:
                tail.update(now)
                if tail.unit is None:
                    raise DomUnavailable("TAPE_DOM_EMPTY")
                body = view(tail, state, {"symbol": symbol, "source": source, "group": int(group), "size": size}, now)
            except (KeyError, IndexError, TypeError, ValueError, ZeroDivisionError):
                _tails.pop((root, symbol), None)  # la prochaine demande relit tout
                raise
    except FileNotFoundError:
        raise DomUnavailable("TAPE_DOM_EMPTY") from None
    except (OSError, KeyError, IndexError, TypeError, ValueError, ZeroDivisionError):
        raise DomUnavailable("TAPE_INVALID") from None
    return {"schema": "market-tape-dom/1", **body, "late": now - state["written_ms"] > LATE_MS or state["disk_full"], "served_ms": now}
