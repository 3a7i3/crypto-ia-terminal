"""Contexte des actifs classés : positions ouvertes, financement, écart à l'indice et historique du classement.

Calcul et contrats purs, sans réseau ni fichier. MEXC ne publie aucun historique des positions ouvertes : un relevé
par quart d'heure est donc gardé (``market-context-quarter/1``), et tout le reste s'en déduit. Une mesure sans
relevé n'est jamais un zéro : ``PENDING`` quand l'heure n'est pas encore venue, ``ABSENT`` quand le relevé manque.
"""

from __future__ import annotations

import re
from decimal import Decimal

from .contract import SYMBOL, WINDOW_MS, _instant, _need, _number

SCHEMA = "market-context/1"
QUARTER_SCHEMA = "market-context-quarter/1"
MAX_BYTES = 1_000_000
TOP = 10  # étendue de l'historique affiché ; ni seuil de décision, ni signal
STEPS = {"15m": 1, "1h": 4, "4h": 16, "24h": 96}
DAY = STEPS["24h"]
CLOCK_TOLERANCE_MS = 5_000
_DECIMAL = re.compile(r"\d{1,20}(\.\d{1,20})?")
_CENT = Decimal("0.01")


def _known(value, *, signed=False, zero=False) -> Decimal | None:
    """Nombre de la source, ou ``None`` : rien n'est deviné ni remplacé."""
    if type(value) is int:
        value = Decimal(value)
    if not isinstance(value, Decimal) or not value.is_finite():
        return None
    return value if signed or value > 0 or zero and value == 0 else None


def _text(value: Decimal | None) -> str | None:
    text = None if value is None else format(value, "f")
    return text if text is not None and _DECIMAL.fullmatch(text) else None


def readings(tickers, now_ms: int) -> dict:
    """Relevés datés par MEXC : ``{symbole: valeurs}``. Une ligne sans heure valable est écartée."""
    out = {}
    for item in tickers if isinstance(tickers, list) else ():
        if not isinstance(item, dict) or not isinstance(item.get("symbol"), str):
            continue
        at = item.get("timestamp")
        if type(at) is int and 0 < at <= now_ms + CLOCK_TOLERANCE_MS:
            out[item["symbol"]] = {
                "at": at,
                "price": _known(item.get("lastPrice")),
                "held": _known(item.get("holdVol"), zero=True),
                "funding": _known(item.get("fundingRate"), signed=True),
                "index": _known(item.get("indexPrice")),
                "fair": _known(item.get("fairPrice")),
            }
    return out


# ── Relevé d'un quart d'heure ───────────────────────────────────────────────


def quarter(rows: list, unread, read: dict, sizes: dict, end_ms: int) -> dict:
    """Photo gardée après un quart d'heure : rangs publiés, puis contrats ouverts, taille et prix de chaque actif."""
    facts = {}
    for row in rows:
        now = read.get(row["symbol"])
        price = _text(now["price"]) if now else None
        if price is not None and now["at"] >= end_ms:
            held, size = _text(now["held"]), _text(_known(sizes.get(row["symbol"])))
            facts[row["symbol"]] = [held, size, price, now["at"]]
    ranked = {r["symbol"]: [r["rank"], r["multiple"]] for r in rows if r["status"] == "RANKED"}
    return {
        "schema": QUARTER_SCHEMA,
        "window_end_ms": end_ms,
        "unread": sorted(unread),
        "ranked": ranked,
        "facts": facts,
    }


def _is_text(value) -> bool:
    return isinstance(value, str) and _DECIMAL.fullmatch(value) is not None


def validate_quarter(doc) -> dict:
    fields = {"schema", "window_end_ms", "unread", "ranked", "facts"}
    _need(isinstance(doc, dict) and set(doc) == fields and doc["schema"] == QUARTER_SCHEMA, "quarter.fields")
    end = doc["window_end_ms"]
    _need(_instant(end) and end % WINDOW_MS == 0, "quarter.window")
    _need(isinstance(doc["unread"], list) and all(isinstance(s, str) for s in doc["unread"]), "quarter.unread")
    _need(isinstance(doc["ranked"], dict) and isinstance(doc["facts"], dict), "quarter.fields")
    for value in doc["ranked"].values():
        _need(isinstance(value, list) and len(value) == 2, "quarter.ranked")
        _need(type(value[0]) is int and value[0] > 0 and _number(value[1]), "quarter.ranked")
    for value in doc["facts"].values():
        _need(isinstance(value, list) and len(value) == 4, "quarter.facts")
        _need(all(v is None or _is_text(v) for v in value[:2]) and _is_text(value[2]), "quarter.facts")
        _need(Decimal(value[2]) > 0 and _instant(value[3]), "quarter.facts")
    return doc


# ── Publication ─────────────────────────────────────────────────────────────


def _pct(new: Decimal, old: Decimal) -> float:
    return float((new / old - 1) * 100)


def _held_changes(symbol: str, quarters: dict, since: int, last: int | None) -> dict:
    """Variation du nombre de contrats entre deux relevés : l'effet du prix n'y entre pas."""
    out = {}
    for name, steps in STEPS.items():
        if last is None:
            out[name] = {"state": "PENDING"}
            continue
        at = last - steps * WINDOW_MS
        new, old = quarters[last]["facts"].get(symbol), quarters.get(at, {"facts": {}})["facts"].get(symbol)
        usable = new and old and None not in (new[0], old[0], new[1]) and new[1] == old[1] and Decimal(old[0]) > 0
        if usable:
            pct = _pct(Decimal(new[0]), Decimal(old[0]))
            out[name] = {"state": "READ", "pct": pct, "from_ms": old[3], "to_ms": new[3]}
        else:
            out[name] = {"state": "PENDING" if at < since else "ABSENT"}
    return out


def _asset(symbol: str, now: dict | None, size, quarters: dict, since: int, last: int | None) -> dict:
    now = now or dict.fromkeys(("at", "price", "held", "funding", "index", "fair"))
    held, fair, index, size = now["held"], now["fair"], now["index"], _known(size)
    known = None not in (held, fair, size)
    return {
        "observed_ms": now["at"],
        "held_contracts": _text(held),
        "held_usdt": _text((held * size * fair).quantize(_CENT)) if known else None,
        "held_changes": _held_changes(symbol, quarters, since, last),
        "funding_pct": None if now["funding"] is None else float(now["funding"] * 100),
        "index_price": _text(index),
        "fair_price": _text(fair),
        "gap_pct": None if None in (fair, index) else _pct(fair, index),
    }


def _after(symbol: str, price: Decimal, end: int, quarters: dict, last: int) -> dict:
    out = {}
    for name, steps in STEPS.items():
        at = end + steps * WINDOW_MS
        fact = quarters[at]["facts"].get(symbol) if at in quarters else None
        if fact:
            pct = _pct(Decimal(fact[2]), price)
            out[name] = {"state": "READ", "price": fact[2], "observed_ms": fact[3], "pct": pct}
        else:
            out[name] = {"state": "PENDING" if at > last else "ABSENT"}
    return out


def entries(quarters: dict, last: int) -> tuple[list, int]:
    """Entrées dans les ``TOP`` premiers sur 24 h, de la plus récente à la plus ancienne.

    Une entrée demande deux relevés qui se suivent, l'actif ayant été lu dans le premier. Les présences dont
    l'état précédent est inconnu sont seulement comptées. Le prix d'entrée est celui du relevé fait après la
    publication du classement, jamais celui de la fenêtre qui a servi à classer.
    """
    found, unverified = [], 0
    for end in sorted((e for e in quarters if last - DAY * WINDOW_MS < e <= last), reverse=True):
        now, before = quarters[end], quarters.get(end - WINDOW_MS)
        for symbol, (rank, multiple) in sorted(now["ranked"].items(), key=lambda kv: kv[1][0])[:TOP]:
            if before is None or symbol in before["unread"]:
                unverified += 1
                continue
            if before["ranked"].get(symbol, [TOP + 1])[0] <= TOP:
                continue
            fact = now["facts"].get(symbol)
            if fact is None:
                unverified += 1
                continue
            found.append(
                {
                    "symbol": symbol,
                    "window_end_ms": end,
                    "rank": rank,
                    "multiple": multiple,
                    "partial": bool(now["unread"]),
                    "price": fact[2],
                    "observed_ms": fact[3],
                    "after": _after(symbol, Decimal(fact[2]), end, quarters, last),
                }
            )
    return found, unverified


def publication(
    symbols, read: dict, sizes: dict, quarters: dict, since_ms: int | None, end_ms: int, generated_ms: int
) -> dict:
    """``quarters`` : relevés des dernières 24 h ; ``since_ms`` : premier relevé gardé, même plus ancien."""
    last = max(quarters, default=None)
    found, unverified = entries(quarters, end_ms) if quarters else ([], 0)
    day = [e for e in quarters if end_ms - DAY * WINDOW_MS < e]
    return {
        "schema": SCHEMA,
        "venue": "MEXC",
        "product": "PERP",
        "generated_ms": generated_ms,
        "window_end_ms": end_ms,
        "top": TOP,
        "history": {
            "since_ms": since_ms if quarters else None,
            "last_ms": last,
            "day_read": len(day),
            "day_expected": DAY,
            "unverified": unverified,
        },
        "assets": {s: _asset(s, read.get(s), sizes.get(s), quarters, since_ms, last) for s in sorted(symbols)},
        "entries": found,
    }


_DOC = {"schema", "venue", "product", "generated_ms", "window_end_ms", "top", "history", "assets", "entries"}
_HISTORY = {"since_ms", "last_ms", "day_read", "day_expected", "unverified"}
_ASSET = {
    "observed_ms", "held_contracts", "held_usdt", "held_changes", "funding_pct", "index_price", "fair_price", "gap_pct",
}  # fmt: skip
_ENTRY = {"symbol", "window_end_ms", "rank", "multiple", "partial", "price", "observed_ms", "after"}


def _measures(value, extra: set) -> None:
    _need(isinstance(value, dict) and list(value) == list(STEPS), "measures")
    for item in value.values():
        _need(isinstance(item, dict), "measure")
        if item.get("state") == "READ":
            _need(set(item) == {"state", "pct"} | extra and _number(item["pct"]) and item["pct"] >= -100, "measure")
            _need(all(_instant(item[name]) for name in extra if name.endswith("_ms")), "measure.time")
        else:
            _need(item in ({"state": "PENDING"}, {"state": "ABSENT"}), "measure.state")


def validate(doc) -> dict:
    _need(isinstance(doc, dict) and set(doc) == _DOC, "doc.fields")
    identity = (doc["schema"], doc["venue"], doc["product"], doc["top"])
    _need(identity == (SCHEMA, "MEXC", "PERP", TOP), "doc.identity")
    end = doc["window_end_ms"]
    _need(_instant(end) and end % WINDOW_MS == 0, "doc.window")
    _need(_instant(doc["generated_ms"]) and doc["generated_ms"] >= end, "doc.generated_ms")
    history = doc["history"]
    _need(isinstance(history, dict) and set(history) == _HISTORY, "doc.history")
    since, last = history["since_ms"], history["last_ms"]
    _need((since is None) == (last is None) and (since is None or 0 < since <= last <= end), "history.bounds")
    _need(all(type(history[n]) is int and history[n] >= 0 for n in ("day_read", "unverified")), "history.count")
    _need(history["day_read"] <= history["day_expected"] == DAY, "history.count")
    _need(isinstance(doc["assets"], dict) and isinstance(doc["entries"], list), "doc.fields")
    for symbol, asset in doc["assets"].items():
        _need(SYMBOL.fullmatch(symbol) is not None and isinstance(asset, dict) and set(asset) == _ASSET, "asset")
        texts = ("held_contracts", "held_usdt", "index_price", "fair_price")
        _need(all(asset[n] is None or _is_text(asset[n]) for n in texts), "asset.text")
        _need(all(asset[n] is None or _number(asset[n]) for n in ("funding_pct", "gap_pct")), "asset.pct")
        empty = all(asset[n] is None for n in _ASSET - {"observed_ms", "held_changes"})
        _need(_instant(asset["observed_ms"]) or asset["observed_ms"] is None and empty, "asset.observed_ms")
        _measures(asset["held_changes"], {"from_ms", "to_ms"})
    keys = []
    for entry in doc["entries"]:
        _need(isinstance(entry, dict) and set(entry) == _ENTRY, "entry.fields")
        _need(isinstance(entry["symbol"], str) and SYMBOL.fullmatch(entry["symbol"]) is not None, "entry.symbol")
        _need(type(entry["rank"]) is int and 1 <= entry["rank"] <= TOP, "entry.rank")
        _need(_number(entry["multiple"]) and type(entry["partial"]) is bool, "entry.multiple")
        _need(_is_text(entry["price"]) and _instant(entry["observed_ms"]), "entry.price")
        _need(_instant(entry["window_end_ms"]) and entry["window_end_ms"] <= end, "entry.window")
        _need(entry["observed_ms"] >= entry["window_end_ms"], "entry.before_ranking")
        _measures(entry["after"], {"price", "observed_ms"})
        keys.append((-entry["window_end_ms"], entry["rank"]))
    _need(keys == sorted(set(keys)), "entries.order")
    return doc
