"""Q08.2 · qualification de la mesure sur une tranche MEO (Kraken BTC/USDT spot), hors ligne.

Entrées : les événements vérifiés d'une capture carnet (``kraken_book_replay.read_capture``) et d'une
capture trades (``kraken_trades.verify_journal``) de la même tranche. Aucune écriture, aucun réseau,
aucune horloge. Le code de production est réutilisé sans modification (CRC32, sceau, ledger trades).

Unité d'analyse : le GROUPE NATIF, soit toutes les mises à jour du carnet et tous les trades qui portent le
même horodatage WS (µs). L'ordre interne d'un groupe n'est jamais déduit. « Pré-état » signifie l'état
reçu localement juste avant le premier message du groupe. Un groupe ne voit donc ni carnet avant une
transaction isolée, ni ordre entre un trade et un changement simultané.

Aucune sortie n'est une cause : une baisse de quantité affichée n'est ni une annulation, ni une
absorption, ni une manipulation.
"""
from __future__ import annotations

import json
from bisect import bisect_left
from collections import Counter, defaultdict
from decimal import Decimal

from observability.market_flow import kraken_trades as kt
from observability.market_flow.l2 import L2Refusal, parse_rfc3339_ns
from observability.radar_composite import bbo_book as bb
from observability.radar_composite import kraken_book_replay as kbr

SCHEMA = "cat.research.q08-2.slice/0.1"
S = 1_000_000_000
MS = 1_000_000
MINUTE = 60 * S
STALE_NATIVE_NS = 2 * S          # Q08 : un pré-état plus vieux que 2 s natives est marqué, pas rejeté
RESOLUTIONS_S = (1, 5, 60, 300)
ZERO = Decimal(0)
SIDE = {"buy": "asks", "sell": "bids"}   # côté taker Kraken -> côté passif consommé

# Statuts d'un groupe de trades (C5)
MATCHED = "MATCHED"                       # pré-état VALID, niveau visible, qté suffisante, baisse >= exécuté
PARTIAL = "PARTIAL"                       # pré-état VALID mais au moins une condition manque
NO_NATIVE_BOOK_GROUP = "NO_NATIVE_BOOK_GROUP"   # aucun message carnet au même instant natif
UNKNOWN_PRE = "UNKNOWN_PRE"               # pré-état non VALID (raison conservée)
OUTSIDE_BOOK = "OUTSIDE_BOOK"             # trade hors de la plage native du carnet capturé

# Catégories de variation de liquidité (C6), en quantité affichée
C6_KEYS = ("execution_compatible", "unexplained_reduction", "ambiguous_simultaneous", "increase",
           "new_level", "silent_exit", "executed_not_visible", "implicit_change")


def state(src, t_ns):
    """État du carnet tel que ``kraken_book_replay`` le définit (épinglé par un test contre ``sample``)."""
    return kbr._state(src, t_ns, kbr.LIVENESS_NS)


def apply(src, ev):
    kbr._apply(src, ev)


def pct(values):
    """Percentiles au rang le plus proche ; ``None`` si vide. Entiers conservés (ns)."""
    xs = sorted(values)
    if not xs:
        return None
    def q(p):
        return xs[min(len(xs) - 1, max(0, -(-p * len(xs) // 100) - 1))]
    return {"n": len(xs), "p50": q(50), "p90": q(90), "p95": q(95), "p99": q(99), "max": xs[-1], "min": xs[0]}


def hist_ms(values_ns):
    """Histogramme en millisecondes entières (agrégable exactement entre tranches)."""
    h = Counter()
    for v in values_ns:
        h[str(v // MS)] += 1
    return dict(sorted(h.items(), key=lambda kv: int(kv[0])))


def _levels(st, side):
    return {Decimal(p): Decimal(q) for p, q in st[side]} if st and st["state"] == "VALID" else None


def _text(d):
    return format(d, "f")


# ----------------------------------------------------------------------------------------- trades

def trade_rows(trade_events):
    """Trades WS décodés par les décodeurs MEO-01 : id -> ligne (type, natif, réception, seq)."""
    rows, refused, dup, conflicts = {}, Counter(), 0, []
    for ev in trade_events:
        if ev.get("kind") != "ws_message" or ev.get("opcode") != 1:
            continue
        c = kt.classify_frame(ev["payload"])
        if c["kind"] != "trade":
            continue
        for item in c["items"]:
            rec, why = kt.decode_item(item)
            if why:
                refused[why] += 1
                continue
            row = {"id": int(rec["trade_id"]), "type": c["type"], "t": rec["event_ns"],
                   "rx": ev["recv_wall_ns"], "seq": ev["seq"], "price": Decimal(rec["price"]),
                   "qty": Decimal(rec["size"]), "side": rec["side"]}
            if row["t"] is None or row["side"] not in SIDE:
                refused["TIME_OR_SIDE_UNREADABLE"] += 1
                continue
            old = rows.get(row["id"])
            if old is not None:
                same = all(old[k] == row[k] for k in ("t", "price", "qty", "side"))
                if same:
                    dup += 1
                else:
                    conflicts.append(row["id"])
                continue
            rows[row["id"]] = row
    return rows, {"refused": dict(refused), "duplicates": dup, "conflicts": conflicts}


def trade_quality(manifest, trade_events, rows):
    """C1 : rapport MEO-01 existant (continuité des ids, conflits, REST de la tranche) + ordres de réception."""
    rep = kt.replay_journal(manifest, trade_events)
    cov = rep["trade_coverage"]
    live = sorted((r for r in rows.values() if r["type"] == "update"), key=lambda r: (r["rx"], r["seq"]))
    rx_inv = sum(1 for a, b in zip(live, live[1:]) if b["id"] < a["id"])
    nat_inv = sum(1 for a, b in zip(live, live[1:]) if b["t"] < a["t"])
    return {
        "capture_status": rep["source"]["capture_status"], "ws_sessions": rep["ws_sessions"],
        "ledger": {k: rep["ledger"][k] for k in ("accepted", "duplicates", "conflicts_count", "refused")},
        "coverage": {k: cov[k] for k in ("state", "runs", "longest_run", "first_id", "last_id", "id_gaps_count",
                                         "missing_ids_total", "time_inversions", "spans_ns")},
        "rest_in_capture": {"rows": rep["rest_cross_check"]["rows_fetched"],
                            "errors": rep["rest_cross_check"]["errors"],
                            "exit_window": rep["rest_cross_check"]["exit_window"]},
        "live_trades": len(live), "snapshot_trades": sum(1 for r in rows.values() if r["type"] == "snapshot"),
        "receipt_order_id_inversions": rx_inv, "receipt_order_native_inversions": nat_inv,
    }


def rest_rows_from_capture(trade_events):
    out = {}
    for ev in trade_events:
        if ev.get("kind") == "rest" and ev.get("endpoint") == "trades" and ev.get("status") == 200:
            try:
                rows, _ = kt.decode_rest_trades(ev["payload"])
            except (ValueError, RecursionError):
                continue
            out.update(rows)
    return out


# ------------------------------------------------------------------------------------------ book

class _Group:
    __slots__ = ("t", "seqs", "rx_first", "rx_last", "changes", "mods", "pre", "post", "prev_t", "flags")

    def __init__(self, t, pre, prev_t):
        self.t, self.pre, self.prev_t = t, pre, prev_t
        self.seqs, self.rx_first, self.rx_last = [], None, None
        self.changes, self.mods, self.post, self.flags = {}, Counter(), None, set()


def book_pass(book_events, executed, *, on_group=None):
    """Un passage dans l'ordre de réception. ``executed[t][(side, price)] -> qté`` (trades live).

    Retourne les compteurs C2/C3/C6 et un enregistrement par groupe natif qui porte au moins un trade.
    Le pré-état d'un groupe est lu juste avant son premier message ; le post-état juste après son dernier.
    """
    src = bb.KrakenSource(kbr.SYMBOL, kbr.DEPTH)
    groups_n, inversions, unreadable, multi = 0, 0, 0, 0
    lat, wall_mono = [], []
    c6 = {k: ZERO for k in C6_KEYS}
    c6n = Counter()
    unknown_groups = Counter()
    kept = {}
    per_minute = {}
    cur = None
    prev_valid, last_rx, valid_ns, unknown_spans = None, None, 0, []
    first_t = last_t = None

    def close(g):
        nonlocal groups_n
        groups_n += 1
        exe = executed.get(g.t, {})
        local = {k: ZERO for k in C6_KEYS}
        known = _diff(g, exe, local, c6n, unknown_groups)
        mk = str(g.t // MINUTE * MINUTE)
        mm = per_minute.setdefault(mk, {"groups": 0, "groups_unknown": 0, **{k: ZERO for k in C6_KEYS}})
        mm["groups"] += 1
        mm["groups_unknown"] += 0 if known else 1
        for k, v in local.items():
            c6[k] += v
            mm[k] += v
        if exe:
            kept[g.t] = g
        if on_group:
            on_group(g)

    for ev in book_events:
        rx = ev["recv_wall_ns"]
        wall_mono.append(rx - ev["recv_mono_ns"])
        # durée VALID sur l'axe de réception : bornée par la vivacité (2 s), donc prudente
        if last_rx is not None and prev_valid:
            valid_ns += min(rx - last_rx, kbr.LIVENESS_NS)
        items = []
        if ev.get("kind") == "ws_message" and ev.get("opcode") == 1:
            try:
                doc = bb.kraken_json(ev["payload"])
            except ValueError:
                doc = None
            if isinstance(doc, dict) and doc.get("channel") == "book" and doc.get("type") == "update":
                items = doc.get("data") or []
        if items:
            ts = []
            for it in items:
                try:
                    ts.append(parse_rfc3339_ns(it.get("timestamp")))
                except (L2Refusal, AttributeError):
                    unreadable += 1
            t = max(ts) if ts else None
            if t is not None and (cur is None or t != cur.t):
                if cur is not None:
                    close(cur)
                    if t < cur.t:
                        inversions += 1
                pre = state(src, rx)
                cur = _Group(t, pre, None if cur is None else cur.t)
                if cur.prev_t is not None and t < cur.prev_t:
                    cur.flags.add("NATIVE_INVERSION")
                first_t = t if first_t is None else first_t
                last_t = t
            if t is not None:
                lat.append(rx - t)
        apply(src, ev)
        if items and cur is not None:
            cur.seqs.append(ev["seq"])
            cur.rx_first = rx if cur.rx_first is None else cur.rx_first
            cur.rx_last = rx
            for it in items:
                seen = Counter()
                for side in ("bids", "asks"):
                    for lv in it.get(side) or []:
                        key = (side, Decimal(lv["price"]))
                        seen[key] += 1
                        cur.changes[key] = Decimal(lv["qty"])
                        cur.mods[key] += 1
                multi += sum(1 for v in seen.values() if v > 1)
            cur.post = state(src, rx)
        st_valid = src.continuity == "SYNCED"
        if st_valid != prev_valid:
            if not st_valid:
                why = (src.lost_reason or "NOT_SYNCED") if prev_valid else "STARTUP_BEFORE_SNAPSHOT"
                if ev.get("kind") == "closed_by_pilot":
                    why = "CAPTURE_END"
                unknown_spans.append([rx, None, why])
            elif unknown_spans and unknown_spans[-1][1] is None:
                unknown_spans[-1][1] = rx
        prev_valid, last_rx = st_valid, rx
    if cur is not None:
        close(cur)
    offs = sorted(wall_mono)
    med = offs[len(offs) // 2] if offs else 0
    exc = [abs(o - med) for o in wall_mono]
    span = (book_events[-1]["recv_wall_ns"] - book_events[0]["recv_wall_ns"]) if book_events else 0
    return {
        "counters": dict(sorted(src.counters.items())),
        "native_groups": groups_n, "native_inversions": inversions, "native_unreadable": unreadable,
        "same_level_twice_in_one_message": multi,
        "native_first_ns": first_t, "native_last_ns": last_t,
        "receipt_span_ns": span, "valid_receipt_ns": valid_ns,
        "unknown_episodes": [{"start_ns": a, "end_ns": b, "reason": r,
                              "duration_ns": None if b is None else b - a} for a, b, r in unknown_spans],
        "native_to_receipt_ns": pct(lat), "native_to_receipt_hist_ms": hist_ms(lat),
        "wall_minus_mono_excursion_ns": {"over_1ms": sum(1 for x in exc if x > MS), "max": max(exc, default=0)},
        "c6_qty": {k: _text(v) for k, v in c6.items()}, "c6_levels": dict(sorted(c6n.items())),
        "groups_without_valid_pre_or_post": dict(sorted(unknown_groups.items())),
        "per_minute": {k: {kk: (_text(v) if isinstance(v, Decimal) else v) for kk, v in m.items()}
                       for k, m in sorted(per_minute.items(), key=lambda kv: int(kv[0]))},
    }, kept


def _diff(g, exe, c6, c6n, unknown_groups):
    """C6 pour un groupe natif : écart pré -> post par (côté, prix), jamais interprété causalement."""
    pre_b, post_b = _levels(g.pre, "bids"), _levels(g.post, "bids")
    pre_a, post_a = _levels(g.pre, "asks"), _levels(g.post, "asks")
    if None in (pre_b, post_b, pre_a, post_a):
        reason = (g.pre or {}).get("reason") if not (g.pre and g.pre["state"] == "VALID") else \
            (g.post or {}).get("reason")
        unknown_groups[str(reason)] += 1
        return False
    for side, pre, post in (("bids", pre_b, post_b), ("asks", pre_a, post_a)):
        worst = min(post) if side == "bids" else max(post)
        for p in set(pre) | set(post):
            q0, q1 = pre.get(p), post.get(p)
            x = exe.get((side, p), ZERO)
            explicit = (side, p) in g.changes
            if q0 is not None and q1 is None and not explicit:
                beyond = p < worst if side == "bids" else p > worst
                key = "silent_exit" if beyond else "implicit_change"
                c6[key] += q0
                c6n[key] += 1
                c6["executed_not_visible"] += x
                continue
            if q0 is None and q1 is not None:
                c6["new_level"] += q1
                c6n["new_level"] += 1
                c6["executed_not_visible"] += x
                continue
            if not explicit and q0 != q1:
                c6["implicit_change"] += abs(q1 - q0)
                c6n["implicit_change"] += 1
                continue
            q1 = ZERO if q1 is None else q1
            d = q0 - q1
            if d > 0:
                comp = min(d, x)
                rest = d - comp
                c6["execution_compatible"] += comp
                if comp:
                    c6n["execution_compatible"] += 1
                if rest:
                    key = "ambiguous_simultaneous" if exe else "unexplained_reduction"
                    c6[key] += rest
                    c6n[key] += 1
                c6["executed_not_visible"] += x - comp
            elif d < 0:
                c6["increase"] += -d
                c6n["increase"] += 1
                c6["executed_not_visible"] += x
            else:
                c6["executed_not_visible"] += x
        for (s, p), x in exe.items():
            if s == side and p not in pre and p not in post:
                c6["executed_not_visible"] += x
    return True


# ------------------------------------------------------------------------------------ C5 & C3

def trade_groups(rows, kept, book_first_ns, book_last_ns):
    """Un enregistrement par groupe natif de trades live (C5 + délais C3)."""
    by_t = defaultdict(list)
    for r in rows.values():
        if r["type"] == "update":
            by_t[r["t"]].append(r)
    out = []
    for t in sorted(by_t):
        trs = sorted(by_t[t], key=lambda r: r["id"])
        exe = defaultdict(Decimal)
        for r in trs:
            exe[(SIDE[r["side"]], r["price"])] += r["qty"]
        rec = {"t_ns": t, "ids": [r["id"] for r in trs], "n": len(trs),
               "qty_total": _text(sum((r["qty"] for r in trs), ZERO)),
               "trade_rx_first_ns": min(r["rx"] for r in trs), "trade_rx_last_ns": max(r["rx"] for r in trs),
               "levels": []}
        g = kept.get(t)
        if book_first_ns is None or t < book_first_ns or t > book_last_ns:
            rec["status"] = OUTSIDE_BOOK
        elif g is None:
            rec["status"] = NO_NATIVE_BOOK_GROUP
        else:
            rec.update({"book_rx_first_ns": g.rx_first, "book_rx_last_ns": g.rx_last,
                        "pre_age_native_ns": None if g.prev_t is None else t - g.prev_t,
                        "book_messages": len(g.seqs), "levels_changed": len(g.changes),
                        "flags": sorted(g.flags)})
            rec["available_locally_ns"] = max(g.rx_last, rec["trade_rx_last_ns"]) - t
            rec["trade_minus_book_first_rx_ns"] = rec["trade_rx_first_ns"] - g.rx_first
            if not (g.pre and g.pre["state"] == "VALID"):
                rec["status"] = UNKNOWN_PRE
                rec["pre_reason"] = (g.pre or {}).get("reason")
            else:
                ok = True
                for side in ("bids", "asks"):
                    pre, post = _levels(g.pre, side), _levels(g.post, side)
                    for (s, p), x in sorted(exe.items()):
                        if s != side:
                            continue
                        q0 = pre.get(p)
                        q1 = None if post is None else post.get(p, ZERO)
                        lv = {"side": side, "price": _text(p), "executed": _text(x),
                              "pre_qty": None if q0 is None else _text(q0),
                              "post_qty": None if q1 is None else _text(q1),
                              "native_change_same_instant": (side, p) in g.changes,
                              "modifications_in_group": g.mods.get((side, p), 0)}
                        lv["visible"] = q0 is not None
                        lv["sufficient"] = q0 is not None and q0 >= x
                        lv["decrease_covers_execution"] = q0 is not None and q1 is not None and q0 - q1 >= x
                        ok = ok and lv["visible"] and lv["sufficient"] and lv["native_change_same_instant"] \
                            and lv["decrease_covers_execution"]
                        rec["levels"].append(lv)
                rec["status"] = MATCHED if ok else PARTIAL
                if rec.get("pre_age_native_ns") is not None and rec["pre_age_native_ns"] > STALE_NATIVE_NS:
                    rec["flags"] = sorted(set(rec["flags"]) | {"PRE_OLDER_THAN_2S_NATIVE"})
        out.append(rec)
    return out


# --------------------------------------------------------------------------------------- C4

def windows(rows, coverage_spans, rest, *, live_from_ns):
    """C4 : volumes par côté puis delta, par fenêtre native, WS contre REST.

    Une fenêtre est couverte si elle tient dans un segment d'ids contigus (MEO-01) et commence après la
    souscription. Les lignes REST sont placées par le temps WS de leur id quand il existe (le REST a un pas de
    100 ns, le WS 1 µs : placer par le temps REST déplacerait des trades de bord), sinon par leur temps REST.
    """
    spans = [(int(a), int(b)) for a, b in coverage_spans]
    rest_t = {int(k): v["time_ns"] for k, v in rest.items()}
    rest_lo, rest_hi = (min(rest_t.values()), max(rest_t.values())) if rest_t else (None, None)
    ws_sorted = sorted((r["t"], i) for i, r in rows.items())
    rest_sorted = sorted((rows[k]["t"] if k in rows else rt, k) for k, rt in rest_t.items())
    ws_times = [t for t, _ in ws_sorted]
    rest_times = [t for t, _ in rest_sorted]

    def between(times, items, lo, hi):
        return {k for _, k in items[bisect_left(times, lo):bisect_left(times, hi)]}
    out = {}
    for res in RESOLUTIONS_S:
        step = res * S
        stats = Counter()
        cvd_ws = cvd_rest = ZERO
        cvd_max_abs_diff = ZERO
        segments = 0
        last_w = None
        mism = []
        covered = []
        for a, b in spans:
            w0 = max(a, live_from_ns)
            w = -(-w0 // step) * step
            while w + step <= b:
                ws_ids = between(ws_times, ws_sorted, w, w + step)
                if rest_lo is None or not (rest_lo < w and rest_hi >= w + step):
                    stats["REST_NOT_ENCLOSING"] += 1
                    w += step
                    last_w = None
                    continue
                rest_ids = between(rest_times, rest_sorted, w, w + step)
                vol = {}
                for name, ids, get in (("ws", ws_ids, lambda i: (rows[i]["side"], rows[i]["qty"])),
                                       ("rest", rest_ids, lambda i: (rest[str(i)]["side"],
                                                                     Decimal(rest[str(i)]["qty"])))):
                    buy = sum((q for s, q in map(get, ids) if s == "buy"), ZERO)
                    sell = sum((q for s, q in map(get, ids) if s == "sell"), ZERO)
                    vol[name] = (buy, sell)
                checks = {"ids": ws_ids == rest_ids, "buy": vol["ws"][0] == vol["rest"][0],
                          "sell": vol["ws"][1] == vol["rest"][1],
                          "delta": vol["ws"][0] - vol["ws"][1] == vol["rest"][0] - vol["rest"][1]}
                if res >= 60:
                    covered.append([w, "MATCH" if all(checks.values()) else "MISMATCH", len(ws_ids)])
                if all(checks.values()):
                    stats["MATCH"] += 1
                else:
                    stats["MISMATCH"] += 1
                    if len(mism) < 20:
                        mism.append({"start_ns": w, "failed": sorted(k for k, v in checks.items() if not v)})
                if last_w != w - step:
                    segments += 1
                    cvd_ws = cvd_rest = ZERO
                cvd_ws += vol["ws"][0] - vol["ws"][1]
                cvd_rest += vol["rest"][0] - vol["rest"][1]
                cvd_max_abs_diff = max(cvd_max_abs_diff, abs(cvd_ws - cvd_rest))
                stats["trades_ws"] += len(ws_ids)
                last_w = w
                w += step
        out[str(res)] = {"covered_windows": stats["MATCH"] + stats["MISMATCH"], "match": stats["MATCH"],
                         "mismatch": stats["MISMATCH"], "rest_not_enclosing": stats["REST_NOT_ENCLOSING"],
                         "trades_in_covered_windows": stats["trades_ws"], "cvd_segments": segments,
                         "cvd_max_abs_diff": _text(cvd_max_abs_diff), "mismatches": mism,
                         "covered": covered}
    return out


# ------------------------------------------------------------------------------- per minute

def minute_features(book_events):
    """Matière brute des régimes B2–B4 par minute native (aucun seuil ici : la Phase B les fixe ailleurs)."""
    src = bb.KrakenSource(kbr.SYMBOL, kbr.DEPTH)
    m = {}
    last_top = None
    for ev in book_events:
        apply(src, ev)
        if ev.get("kind") != "ws_message" or b'"update"' not in ev["payload"]:
            continue
        try:
            doc = bb.kraken_json(ev["payload"])
            t = parse_rfc3339_ns(doc["data"][0]["timestamp"])
        except (ValueError, KeyError, IndexError, TypeError, L2Refusal):
            continue
        st = state(src, ev["recv_wall_ns"])
        k = t // (60 * S)
        f = m.setdefault(k, {"book_messages": 0, "level_changes": 0, "best_changes": 0, "spread_changes": 0,
                             "mid_first": None, "mid_last": None, "mid_min": None, "mid_max": None,
                             "spread_bp_max": None, "span10_bp_min": None, "imbalance_last": None,
                             "unknown_messages": 0, "lat_hist_ms": Counter()})
        f["book_messages"] += 1
        f["lat_hist_ms"][str((ev["recv_wall_ns"] - t) // MS)] += 1
        f["level_changes"] += sum(len(it.get("bids") or []) + len(it.get("asks") or []) for it in doc["data"])
        if st["state"] != "VALID":
            f["unknown_messages"] += 1
            continue
        bid, ask = Decimal(st["bids"][0][0]), Decimal(st["asks"][0][0])
        mid = (bid + ask) / 2
        top = (bid, ask)
        if last_top is not None and top != last_top:
            f["best_changes"] += 1
            if top[1] - top[0] != last_top[1] - last_top[0]:
                f["spread_changes"] += 1
        last_top = top
        spread = (ask - bid) / mid * 10_000
        span = (Decimal(st["asks"][-1][0]) - Decimal(st["bids"][-1][0])) / mid * 10_000
        qb = sum(Decimal(q) for _, q in st["bids"])
        qa = sum(Decimal(q) for _, q in st["asks"])
        f["mid_first"] = f["mid_first"] or mid
        f["mid_last"] = mid
        f["mid_min"] = mid if f["mid_min"] is None else min(f["mid_min"], mid)
        f["mid_max"] = mid if f["mid_max"] is None else max(f["mid_max"], mid)
        f["spread_bp_max"] = spread if f["spread_bp_max"] is None else max(f["spread_bp_max"], spread)
        f["span10_bp_min"] = span if f["span10_bp_min"] is None else min(f["span10_bp_min"], span)
        f["imbalance_last"] = (qb - qa) / (qb + qa)
    return {str(k * 60 * S): {kk: (format(v.quantize(Decimal("1e-6")), "f") if isinstance(v, Decimal)
                                   else dict(sorted(v.items(), key=lambda kv: int(kv[0]))) if isinstance(v, Counter)
                                   else v) for kk, v in f.items()} for k, f in sorted(m.items())}


# -------------------------------------------------------------------------------------- slice

def qualify_slice(book_manifest, book_events, trade_manifest, trade_events, *, extra_rest=None):
    """Tranche -> rapport déterministe (données simples). Ne lève pas sur une tranche dégradée : la classe."""
    rows, decode = trade_rows(trade_events)
    executed = defaultdict(lambda: defaultdict(Decimal))
    for r in rows.values():
        if r["type"] == "update":
            executed[r["t"]][(SIDE[r["side"]], r["price"])] += r["qty"]
    book, kept = book_pass(book_events, executed)
    groups = trade_groups(rows, kept, book["native_first_ns"], book["native_last_ns"])
    c1 = trade_quality(trade_manifest, trade_events, rows)
    rest = rest_rows_from_capture(trade_events)
    if extra_rest:
        rest = {**rest, **extra_rest}
    live = [r["t"] for r in rows.values() if r["type"] == "update"]
    acked = c1["coverage"]["spans_ns"]
    c4 = windows(rows, acked, rest, live_from_ns=min(live) if live else 1 << 62)
    status = Counter(g["status"] for g in groups)
    c3 = {
        "trade_native_to_receipt_ns": pct([r["rx"] - r["t"] for r in rows.values() if r["type"] == "update"]),
        "available_locally_ns": pct([g["available_locally_ns"] for g in groups if "available_locally_ns" in g]),
        "trade_minus_book_first_rx_ns": pct([g["trade_minus_book_first_rx_ns"] for g in groups
                                             if "trade_minus_book_first_rx_ns" in g]),
        "trade_before_book_groups": sum(1 for g in groups if g.get("trade_minus_book_first_rx_ns", 0) < 0),
    }
    return {
        "schema": SCHEMA,
        "evidence_kind": {"book": book_manifest.get("evidence_kind"), "trades": trade_manifest.get("evidence_kind")},
        "capture_status": {"book": book_manifest.get("status"), "trades": trade_manifest.get("status"),
                           "book_resyncs": book_manifest.get("resyncs")},
        "unit": "NATIVE_GROUP (same WS µs timestamp); internal order never inferred",
        "c1_trades": {**c1, "decoder": decode},
        "c2_book": {k: book[k] for k in ("counters", "native_groups", "native_inversions", "native_unreadable",
                                         "same_level_twice_in_one_message", "receipt_span_ns", "valid_receipt_ns",
                                         "unknown_episodes", "groups_without_valid_pre_or_post")},
        "c3_time": {**c3, "book_native_to_receipt_ns": book["native_to_receipt_ns"],
                    "book_native_to_receipt_hist_ms": book["native_to_receipt_hist_ms"],
                    "wall_minus_mono_excursion_ns": book["wall_minus_mono_excursion_ns"]},
        "c4_delta": c4,
        "c5_groups": {"status": dict(sorted(status.items())), "groups": groups,
                      "trades": sum(g["n"] for g in groups)},
        "c6_liquidity": {"qty": book["c6_qty"], "levels": book["c6_levels"], "per_minute": book["per_minute"],
                         "note": "Quantités affichées dans le top 10 uniquement ; aucune cause attribuée."},
        "minutes": minute_features(book_events),
    }


def dumps(report):
    return json.dumps(report, sort_keys=True, separators=(",", ":"), default=str)
