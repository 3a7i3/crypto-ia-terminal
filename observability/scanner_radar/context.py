"""Contexte des actifs classés : positions ouvertes, financement, écart à l'indice et historique du classement.

Calcul et contrats purs, sans réseau ni fichier. MEXC ne publie aucun historique des positions ouvertes : un relevé
par quart d'heure est donc gardé (``market-context-quarter/1``), et tout le reste s'en déduit. Une mesure sans
relevé n'est jamais un zéro : ``PENDING`` quand l'heure n'est pas encore venue, ``ABSENT`` quand le relevé manque.
"""

from __future__ import annotations

import re
from decimal import Decimal

from .contract import SYMBOL, VENUE_NAMES, WINDOW_MS, _instant, _need, _number

SCHEMA = "market-context/2"
QUARTER_SCHEMA = "market-context-quarter/2"
MAX_BYTES = 1_000_000
TOP = 10  # étendue de l'historique affiché ; ni seuil de décision, ni signal
STEPS = {"15m": 1, "1h": 4, "4h": 16, "24h": 96}
DAY = STEPS["24h"]
CLOCK_TOLERANCE_MS = 5_000
_DECIMAL = re.compile(r"\d{1,20}(\.\d{1,24})?")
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


def quarter(rows: list, unread, read: dict, sizes: dict, latest: dict, followed: set, end_ms: int) -> dict:
    """Photo gardée après un quart d'heure : rangs publiés, positions ouvertes MEXC et prix des actifs suivis.

    Un prix est rangé sous son exchange et son contrat : la suite d'une entrée se mesure toujours sur le même marché,
    même quand l'exchange de référence change ou que l'actif sort du classement. ``followed`` : ceux des 24 h passées.
    """
    held = {}
    for contract, size in sizes.items():
        now = read.get(contract)
        if now and now["at"] >= end_ms:
            held[contract] = [_text(now["held"]), _text(_known(size)), now["at"]]
    ranked = {
        r["symbol"]: [r["rank"], r["multiple"], r["lead"]["venue"], r["lead"]["contract"], r["lead"]["per"]]
        for r in rows
        if r["status"] == "RANKED"
    }
    prices = {}
    for venue, contract in sorted(followed | {tuple(entry[2:4]) for entry in ranked.values()}):
        price, at = latest.get((venue, contract), (None, 0))
        if at >= end_ms and _text(price):
            prices[f"{venue}:{contract}"] = [_text(price), at]
    return {
        "schema": QUARTER_SCHEMA,
        "window_end_ms": end_ms,
        "unread": sorted(unread),
        "ranked": ranked,
        "held": held,
        "prices": prices,
    }


def upgraded(doc) -> dict:
    """Un relevé d'avant les six exchanges garde ses positions ouvertes ; ses rangs, d'une autre règle, sont oubliés."""
    if isinstance(doc, dict) and doc.get("schema") == "market-context-quarter/1":
        held = {contract: [fact[0], fact[1], fact[3]] for contract, fact in doc["facts"].items()}
        end = doc["window_end_ms"]
        doc = {"schema": QUARTER_SCHEMA, "window_end_ms": end, "unread": [], "ranked": None, "held": held, "prices": {}}
    return validate_quarter(doc)


def _is_text(value) -> bool:
    return isinstance(value, str) and _DECIMAL.fullmatch(value) is not None


def validate_quarter(doc) -> dict:
    fields = {"schema", "window_end_ms", "unread", "ranked", "held", "prices"}
    _need(isinstance(doc, dict) and set(doc) == fields and doc["schema"] == QUARTER_SCHEMA, "quarter.fields")
    end = doc["window_end_ms"]
    _need(_instant(end) and end % WINDOW_MS == 0, "quarter.window")
    _need(isinstance(doc["unread"], list) and all(isinstance(s, str) for s in doc["unread"]), "quarter.unread")
    _need(doc["ranked"] is None or isinstance(doc["ranked"], dict), "quarter.fields")
    _need(isinstance(doc["held"], dict) and isinstance(doc["prices"], dict), "quarter.fields")
    for value in (doc["ranked"] or {}).values():
        _need(isinstance(value, list) and len(value) == 5, "quarter.ranked")
        _need(type(value[0]) is int and value[0] > 0 and _number(value[1]), "quarter.ranked")
        _need(value[2] in VENUE_NAMES and isinstance(value[3], str), "quarter.ranked")
        _need(type(value[4]) is int and value[4] > 0, "quarter.ranked")
    for value in doc["held"].values():
        _need(isinstance(value, list) and len(value) == 3 and _instant(value[2]), "quarter.held")
        _need(all(v is None or _is_text(v) for v in value[:2]), "quarter.held")
    for value in doc["prices"].values():
        _need(isinstance(value, list) and len(value) == 2 and _instant(value[1]), "quarter.prices")
        _need(_is_text(value[0]) and Decimal(value[0]) > 0, "quarter.prices")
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
        new, old = quarters[last]["held"].get(symbol), quarters.get(at, {"held": {}})["held"].get(symbol)
        usable = new and old and None not in (new[0], old[0], new[1]) and new[1] == old[1] and Decimal(old[0]) > 0
        if usable:
            pct = _pct(Decimal(new[0]), Decimal(old[0]))
            out[name] = {"state": "READ", "pct": pct, "from_ms": old[2], "to_ms": new[2]}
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


def _after(key: str, per: int, price: Decimal, end: int, quarters: dict, last: int) -> dict:
    out = {}
    for name, steps in STEPS.items():
        at = end + steps * WINDOW_MS
        fact = quarters[at]["prices"].get(key) if at in quarters else None
        if fact:
            new = Decimal(fact[0])
            out[name] = {"state": "READ", "price": _unit(new, per), "observed_ms": fact[1], "pct": _pct(new, price)}
        else:
            out[name] = {"state": "PENDING" if at > last else "ABSENT"}
    return out


def _unit(price: Decimal, per: int) -> str:
    """Prix d'une unité de la crypto : 1000BONK est coté par millier."""
    return format(price / per, "f")


def entries(quarters: dict, last: int) -> tuple[list, int]:
    """Entrées dans les ``TOP`` premiers sur 24 h, de la plus récente à la plus ancienne.

    Une entrée demande deux relevés qui se suivent, l'actif ayant été lu dans le premier. Les présences dont
    l'état précédent est inconnu sont seulement comptées. Le prix d'entrée est celui du relevé fait après la
    publication du classement, jamais celui de la fenêtre qui a servi à classer.
    """
    found, unverified = [], 0
    for end in sorted((e for e in quarters if last - DAY * WINDOW_MS < e <= last), reverse=True):
        now, before = quarters[end], quarters.get(end - WINDOW_MS)
        if now["ranked"] is None:
            continue
        for symbol, (rank, multiple, venue, contract, per) in sorted(now["ranked"].items(), key=lambda kv: kv[1])[:TOP]:
            if before is None or before["ranked"] is None or symbol in before["unread"]:
                unverified += 1
                continue
            if before["ranked"].get(symbol, [TOP + 1])[0] <= TOP:
                continue
            key = f"{venue}:{contract}"
            fact = now["prices"].get(key)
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
                    "venue": venue,
                    "price": _unit(Decimal(fact[0]), per),
                    "observed_ms": fact[1],
                    "after": _after(key, per, Decimal(fact[0]), end, quarters, last),
                }
            )
    return found, unverified


def publication(
    contracts: dict, read: dict, sizes: dict, quarters: dict, since_ms: int | None, end_ms: int, generated_ms: int
) -> dict:
    """``contracts`` : contrat MEXC de chaque actif classé. ``quarters`` : relevés des dernières 24 h ; ``since_ms`` : premier relevé gardé, même plus ancien."""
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
        "assets": {
            symbol: _asset(contract, read.get(contract), sizes.get(contract), quarters, since_ms, last)
            for symbol, contract in sorted(contracts.items())
        },
        "entries": found,
    }


_DOC = {"schema", "venue", "product", "generated_ms", "window_end_ms", "top", "history", "assets", "entries"}
_HISTORY = {"since_ms", "last_ms", "day_read", "day_expected", "unverified"}
_ASSET = {
    "observed_ms", "held_contracts", "held_usdt", "held_changes", "funding_pct", "index_price", "fair_price", "gap_pct",
}  # fmt: skip
_ENTRY = {"symbol", "window_end_ms", "rank", "multiple", "partial", "venue", "price", "observed_ms", "after"}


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
        _need(entry["venue"] in VENUE_NAMES, "entry.venue")
        _need(_is_text(entry["price"]) and _instant(entry["observed_ms"]), "entry.price")
        _need(_instant(entry["window_end_ms"]) and entry["window_end_ms"] <= end, "entry.window")
        _need(entry["observed_ms"] >= entry["window_end_ms"], "entry.before_ranking")
        _measures(entry["after"], {"price", "observed_ms"})
        keys.append((-entry["window_end_ms"], entry["rank"]))
    _need(keys == sorted(set(keys)), "entries.order")
    return doc
