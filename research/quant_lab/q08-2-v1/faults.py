"""Q08.2 · Phase D : défauts injectés dans des COPIES d'événements vérifiés (marquées SYNTHETIC).

Chaque défaut transforme une liste d'événements et renvoie une nouvelle liste ; l'original n'est jamais
modifié et rien n'est écrit. L'issue d'un défaut est :

- DETECTED : la reconstruction le signale (CRC faux, message invalide, carnet non synchronisé, silence,
  trou d'identifiant, doublon, conflit, inversion de réception) ;
- NEUTRAL : aucun état avant ou après un message restant ne change (défaut sans effet sur la mesure) ;
- SILENT_CHANGE : un état change et rien ne le signale. C'est un échec de la machine, publié tel quel ;
- MEASURED : défaut de temps (retard, saturation) visible seulement dans les délais mesurés.

Kraken v2 n'a pas de numéro de séquence : un message perdu dont l'effet est écrasé par le suivant est
invisible au CRC. La suite le compte au lieu de le supposer impossible.
"""
from __future__ import annotations

import copy
import json
import random
from collections import Counter

from observability.radar_composite import bbo_book as bb
from observability.radar_composite import kraken_book_replay as kbr

from . import qualify as q

SYNTHETIC = "SYNTHETIC"
DETECTED, NEUTRAL, SILENT_CHANGE, MEASURED = "DETECTED", "NEUTRAL", "SILENT_CHANGE", "MEASURED"
INSERTED = -1          # seq des messages insérés : exclus de la comparaison état par état


# ------------------------------------------------------------------------------------ payloads

def dump(o):
    """JSON avec les nombres Kraken gardés comme littéraux (le CRC dépend du texte)."""
    if isinstance(o, bb.Num):
        return str(o)
    if isinstance(o, dict):
        return "{" + ",".join(json.dumps(k) + ":" + dump(v) for k, v in o.items()) + "}"
    if isinstance(o, list):
        return "[" + ",".join(dump(v) for v in o) + "]"
    return json.dumps(o)


def _doc(ev):
    return bb.kraken_json(ev["payload"])


def _with(ev, doc, **extra):
    out = dict(ev)
    out["payload"] = dump(doc).encode()
    out.update(extra)
    return out


def is_update(ev):
    return ev.get("kind") == "ws_message" and ev.get("opcode") == 1 and b'"channel":"book"' in ev["payload"] \
        and b'"type":"update"' in ev["payload"]


def is_snapshot(ev):
    return ev.get("kind") == "ws_message" and b'"channel":"book"' in ev["payload"] \
        and b'"type":"snapshot"' in ev["payload"]


def update_positions(events):
    return [i for i, e in enumerate(events) if is_update(e)]


# ------------------------------------------------------------------------------- book faults

def drop(events, i):
    return events[:i] + events[i + 1:]


def duplicate(events, i, lag=0):
    """Copie du message ``i`` réinsérée après ``lag`` autres messages du carnet."""
    pos = update_positions(events)
    j = pos[min(pos.index(i) + lag, len(pos) - 1)]
    dup = dict(events[i], seq=INSERTED, recv_wall_ns=events[j]["recv_wall_ns"],
               recv_mono_ns=events[j]["recv_mono_ns"])
    return events[:j + 1] + [dup] + events[j + 1:]


def swap(events, i):
    """Échange le contenu de deux mises à jour consécutives (les instants de réception restent en place)."""
    pos = update_positions(events)
    j = pos[pos.index(i) + 1]
    out = list(events)
    a, b = out[i], out[j]
    out[i] = dict(b, recv_wall_ns=a["recv_wall_ns"], recv_mono_ns=a["recv_mono_ns"], seq=INSERTED)
    out[j] = dict(a, recv_wall_ns=b["recv_wall_ns"], recv_mono_ns=b["recv_mono_ns"], seq=INSERTED)
    return out


def bad_checksum(events, i):
    doc = _doc(events[i])
    doc["data"][0]["checksum"] = bb.Num(str((int(doc["data"][0]["checksum"]) + 1) & 0xFFFFFFFF))
    return events[:i] + [_with(events[i], doc)] + events[i + 1:]


def interruption(events, i, duration_ns):
    t0 = events[i]["recv_wall_ns"]
    return [e for e in events if not (e.get("venue") == "kraken" and t0 <= e["recv_wall_ns"] < t0 + duration_ns)]


def same_timestamp(events, i):
    """Le message ``i`` reçoit l'horodatage natif de la mise à jour précédente (égalité artificielle)."""
    pos = update_positions(events)
    k = pos.index(i)
    if k == 0:
        return list(events)
    prev = _doc(events[pos[k - 1]])["data"][0]["timestamp"]
    doc = _doc(events[i])
    doc["data"][0]["timestamp"] = prev
    return events[:i] + [_with(events[i], doc)] + events[i + 1:]


def multi_modification(events, i, *, final_last=True):
    """Ajoute une modification fictive du même niveau dans le même message.

    ``final_last=True`` : la vraie quantité reste la dernière (état final identique, attendu NEUTRAL).
    ``False`` : la quantité fictive est la dernière (état faux, attendu DETECTED par le CRC).
    """
    doc = _doc(events[i])
    item = doc["data"][0]
    side = "bids" if item.get("bids") else "asks"
    real = item[side][0]
    fake = {"price": real["price"], "qty": bb.Num("0.12345678")}
    if real["qty"] == fake["qty"]:
        fake["qty"] = bb.Num("0.87654321")
    item[side] = [fake, real] + item[side][1:] if final_last else [real, fake] + item[side][1:]
    return events[:i] + [_with(events[i], doc)] + events[i + 1:]


def no_snapshot(events):
    return [e for e in events if not is_snapshot(e)]


def truncated_snapshot(events, keep=5):
    out = []
    for e in events:
        if is_snapshot(e):
            doc = _doc(e)
            for side in ("bids", "asks"):
                doc["data"][0][side] = doc["data"][0][side][:keep]
            e = _with(e, doc)
        out.append(e)
    return out


def delay(events, i, delay_ns):
    """Le message ``i`` arrive ``delay_ns`` plus tard ; l'ordre de réception est recalculé (stable)."""
    out = [dict(e) for e in events]
    out[i]["recv_wall_ns"] += delay_ns
    out[i]["recv_mono_ns"] += delay_ns
    return sorted(out, key=lambda e: e["recv_wall_ns"])


def saturation(events, i, n, service_ns):
    """File locale saturée : à partir de ``i``, chaque message attend ``service_ns`` derrière le précédent."""
    out = [dict(e) for e in events]
    last = None
    for k in range(i, len(out)):
        r = out[k]["recv_wall_ns"]
        if last is not None and (k < i + n or r < last + service_ns):
            new = max(r, last + service_ns) if k < i + n else max(r, last)
            out[k]["recv_mono_ns"] += new - r
            out[k]["recv_wall_ns"] = new
        last = out[k]["recv_wall_ns"]
    return out


# ------------------------------------------------------------------------------- evaluation

def _trace(events):
    """État avant et après chaque mise à jour d'origine (par seq) + compteurs + états non VALID."""
    src = bb.KrakenSource(kbr.SYMBOL, kbr.DEPTH)
    before, after = {}, {}
    for e in events:
        upd = is_update(e)
        if upd and e["seq"] != INSERTED:
            before[e["seq"]] = _sig(q.state(src, e["recv_wall_ns"]))
        q.apply(src, e)
        if upd and e["seq"] != INSERTED:
            after[e["seq"]] = _sig(q.state(src, e["recv_wall_ns"]))
    return before, after, dict(src.counters)


def _sig(st):
    if st["state"] != "VALID":
        return ("UNKNOWN", st["reason"])
    return ("VALID", tuple(st["bids"]), tuple(st["asks"]))


ALARMS = ("checksum_mismatch", "book_invalid_message", "update_ignored_not_synced")


def evaluate_book(base, faulty):
    b_before, b_after, b_cnt = base
    f_before, f_after, f_cnt = _trace(faulty)
    alarm = any(f_cnt.get(k, 0) > b_cnt.get(k, 0) for k in ALARMS)
    lost = any(f_before[k][0] == "UNKNOWN" and b_before.get(k, ("",))[0] == "VALID" for k in f_before) or \
        any(f_after[k][0] == "UNKNOWN" and b_after.get(k, ("",))[0] == "VALID" for k in f_after)
    if alarm or lost:
        return DETECTED
    same = all(f_before[k] == b_before.get(k) for k in f_before) and all(f_after[k] == b_after.get(k) for k in f_after)
    return NEUTRAL if same else SILENT_CHANGE


def _trade_signals(trade_manifest, events):
    rows, dec = q.trade_rows(events)
    c1 = q.trade_quality(trade_manifest, events, rows)
    return {"gaps": c1["coverage"]["id_gaps_count"], "dup": dec["duplicates"], "conflicts": len(dec["conflicts"]),
            "rx_inv": c1["receipt_order_id_inversions"], "rows": {k: (r["t"], r["price"], r["qty"], r["side"])
                                                                   for k, r in rows.items()}}


def evaluate_trades(base, trade_manifest, faulty):
    f = _trade_signals(trade_manifest, faulty)
    if any(f[k] > base[k] for k in ("gaps", "dup", "conflicts", "rx_inv")):
        return DETECTED
    return NEUTRAL if f["rows"] == base["rows"] else SILENT_CHANGE


def _trade_updates(events):
    return [i for i, e in enumerate(events) if e.get("kind") == "ws_message" and b'"channel":"trade"' in e["payload"]
            and b'"type":"update"' in e["payload"]]


# ------------------------------------------------------------------------------------- suite

BOOK_CLASSES = ("drop", "duplicate_now", "duplicate_late", "swap", "bad_checksum", "interruption_5s",
                "same_timestamp", "multi_mod_final_last", "multi_mod_fake_last", "delay_reorder")
SINGLE_CLASSES = ("no_snapshot", "truncated_snapshot")
TRADE_CLASSES = ("trade_drop", "trade_duplicate", "trade_conflict", "trade_reorder")
TIME_CLASSES = ("delay_300ms_one", "saturation_5ms")
EXPECTED = {"no_snapshot": {DETECTED}, "truncated_snapshot": {DETECTED}, "bad_checksum": {DETECTED},
            "multi_mod_fake_last": {DETECTED}, "multi_mod_final_last": {NEUTRAL}, "same_timestamp": {NEUTRAL},
            "duplicate_now": {NEUTRAL}, "interruption_5s": {DETECTED}, "trade_drop": {DETECTED},
            "trade_duplicate": {DETECTED}, "trade_conflict": {DETECTED}, "trade_reorder": {DETECTED},
            "delay_300ms_one": {MEASURED, DETECTED}, "saturation_5ms": {MEASURED}}
ACCEPTABLE = {DETECTED, NEUTRAL, MEASURED}


def run_suite(book_events, trade_manifest, trade_events, *, per_class=50, seed=82):
    """Injections déterministes (graine) ; renvoie les issues par classe. Copies seulement, rien n'est écrit."""
    rng = random.Random(seed)
    book_events = copy.copy(book_events)
    pos = update_positions(book_events)
    inner = pos[10:-10]
    base = _trace(book_events)
    out = {}

    def picks(n, pool=None):
        pool = inner if pool is None else pool
        return sorted(rng.sample(pool, min(n, len(pool))))

    # Une coupure en toute fin de capture n'a aucun message après elle : rien ne peut la révéler sauf le
    # silence de 2 s. Les coupures testées finissent donc au moins 3 s avant le dernier message reçu.
    end_rx = book_events[pos[-1]]["recv_wall_ns"]
    cut_pool = [i for i in inner if book_events[i]["recv_wall_ns"] + 8 * q.S <= end_rx]

    makers = {
        "drop": lambda i: drop(book_events, i),
        "duplicate_now": lambda i: duplicate(book_events, i, 0),
        "duplicate_late": lambda i: duplicate(book_events, i, 5),
        "swap": lambda i: swap(book_events, i),
        "bad_checksum": lambda i: bad_checksum(book_events, i),
        "interruption_5s": lambda i: interruption(book_events, i, 5 * q.S),
        "same_timestamp": lambda i: same_timestamp(book_events, i),
        "multi_mod_final_last": lambda i: multi_modification(book_events, i, final_last=True),
        "multi_mod_fake_last": lambda i: multi_modification(book_events, i, final_last=False),
        "delay_reorder": lambda i: delay(book_events, i, 50 * q.MS),
    }
    for name in BOOK_CLASSES:
        pool = cut_pool if name == "interruption_5s" else None
        res = Counter(evaluate_book(base, makers[name](i)) for i in picks(per_class, pool))
        out[name] = dict(res)
    out["no_snapshot"] = {evaluate_book(base, no_snapshot(book_events)): 1}
    out["truncated_snapshot"] = {evaluate_book(base, truncated_snapshot(book_events)): 1}
    # Temps : la reconstruction ne change pas, seuls les délais mesurés doivent le montrer.
    base_lat = q.pct([e["recv_wall_ns"] - _native(e) for e in book_events if is_update(e)])
    for name, fn in (("delay_300ms_one", lambda i: delay(book_events, i, 300 * q.MS)),
                     ("saturation_5ms", lambda i: saturation(book_events, i, 400, 5 * q.MS))):
        res = Counter()
        for i in picks(max(1, per_class // 10)):
            ev = fn(i)
            outcome = evaluate_book(base, ev)
            if outcome == NEUTRAL:
                lat = q.pct([e["recv_wall_ns"] - _native(e) for e in ev if is_update(e)])
                outcome = MEASURED if lat["max"] > base_lat["max"] or lat["p99"] > base_lat["p99"] else SILENT_CHANGE
            res[outcome] += 1
        out[name] = dict(res)
    # Trades
    tbase = _trade_signals(trade_manifest, trade_events)
    tpos = _trade_updates(trade_events)
    tinner = tpos[1:-1] if len(tpos) > 2 else []
    tpick = sorted(rng.sample(tinner, min(per_class, len(tinner))))

    def t_dup(i):
        return trade_events[:i + 1] + [dict(trade_events[i], seq=INSERTED)] + trade_events[i + 1:]

    def t_conflict(i):
        doc = json.loads(trade_events[i]["payload"], parse_float=bb.Num, parse_int=bb.Num)
        doc["data"][0]["qty"] = bb.Num("9.99999999")
        return trade_events[:i + 1] + [_with(trade_events[i], doc, seq=INSERTED)] + trade_events[i + 1:]

    def t_reorder(i):
        j = tpos[tpos.index(i) + 1]
        ev = list(trade_events)
        a, b = ev[i], ev[j]
        ev[i] = dict(b, recv_wall_ns=a["recv_wall_ns"], recv_mono_ns=a["recv_mono_ns"], seq=a["seq"])
        ev[j] = dict(a, recv_wall_ns=b["recv_wall_ns"], recv_mono_ns=b["recv_mono_ns"], seq=b["seq"])
        return ev

    for name, fn in (("trade_drop", lambda i: trade_events[:i] + trade_events[i + 1:]),
                     ("trade_duplicate", t_dup), ("trade_conflict", t_conflict),
                     ("trade_reorder", lambda i: t_reorder(i) if i != tpos[-1] else trade_events)):
        out[name] = dict(Counter(evaluate_trades(tbase, trade_manifest, fn(i)) for i in tpick))
    verdict = {}
    for name, res in out.items():
        bad = sum(v for k, v in res.items() if k not in ACCEPTABLE)
        exp = EXPECTED.get(name)
        off = sum(v for k, v in res.items() if exp and k not in exp)
        verdict[name] = {"outcomes": res, "silent_changes": bad, "unexpected": off,
                         "expected": sorted(exp) if exp else ["DETECTED", "NEUTRAL"]}
    return {"evidence_kind": SYNTHETIC, "seed": seed, "per_class": per_class, "classes": verdict}


def _native(e):
    return q.parse_rfc3339_ns(_doc(e)["data"][0]["timestamp"])
