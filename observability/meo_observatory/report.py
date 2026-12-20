"""Daily report of one UTC day of minute records (pure build + small I/O wrapper).

Every share is published with its numerator and denominator. A quantile is a bin [lo, hi] of the fixed
histogram, absent when fewer than 20 values. A minute that was not recorded is listed as NOT_RECORDED with
an unknown cause: the report never infers why the observatory was absent, never fills a minute and never
attributes a gap to a collector restart without proof (only B-03 session changes are proofs).
"""
import calendar
import json
import time

from observability.meo_observatory import policy as pol
from observability.meo_observatory.timing import Histogram, quantile
from observability.perp_depth import ASSETS, VENUES

SCHEMA = "meo-observatory-daily/1"
PARTIAL_READS = 55

LIMITS = {
    "HISTORICAL": [
        "Format historique (d5049bd) : observation expérimentale, aucune garantie de verrou producteur, aucun usage décisionnel.",
        "Identité d'observation limitée au couple (réception, horodatage source) : deux versions identiques sur ces deux temps sont confondues.",
        "Aucune session ni séquence : ni le nombre exhaustif de messages, ni un redémarrage du collecteur ne sont démontrables.",
    ],
    "B03": [
        "Format B-03 : verrou producteur vérifié à chaque lecture ; nombre exhaustif de versions par séquence, sauf aux changements de session.",
    ],
    "ALL": [
        "Échantillonnage à 1 Hz : les nouvelles observations et l'âge à la lecture sont échantillonnés ; seul le compteur de versions B-03 est exhaustif.",
        "L'écart réception − source mélange l'horloge de l'exchange, son délai de publication et le réseau : ce n'est pas une latence réseau.",
        "Horloge locale (chrony) non mesurée en I1 : un horodatage source « futur » n'est pas qualifiable au-delà de l'incohérence constatée.",
        "Quantiles donnés par classes fixes [bas, haut] ms ; absents sous 20 valeurs.",
    ],
}


def _share(num, den):
    return {"num": num, "den": den}


def _pct(s):
    return "—" if not s["den"] else f"{100 * s['num'] / s['den']:.1f} %"


def _q(rows, q):
    return quantile(rows, q)


def _hhmm(ms):
    return time.strftime("%H:%M", time.gmtime(ms // 1000))


def _ranges(minutes):
    out = []
    for m in minutes:
        if out and m - out[-1][1] == 60_000:
            out[-1][1] = m
        else:
            out.append([m, m])
    return out


def build(day, records):
    """day 'AAAAMMJJ', records = an iterable of minute records of that day, in any order.

    One pass, one record in memory at a time (GPT-I1-03): every aggregate is a commutative sum or a fixed-bin
    histogram merge, so the result does not depend on the order and memory does not grow with the day."""
    start = calendar.timegm(time.strptime(day, "%Y%m%d")) * 1000
    natures = set()
    seen = set()
    formats = {}
    reads = {"attempted": 0, "states": {}, "clock_regressions": 0, "clock_steps": 0}
    pub_age = Histogram()
    partial = []
    venues = {v: {"fresh": 0, "attempted": 0, "observable": 0, "states": {}, "not_ok": {}, "new_obs": 0,
                  "without_source": 0, "source_invalid": 0, "inversions": 0, "offset": Histogram(),
                  "age": Histogram(), "versions": 0, "versions_span": 0, "versions_minutes": 0,
                  "versions_complete_minutes": 0,
                  "breaks": {"session_changes": 0, "generation_changes": 0, "sequence_regressions": 0},
                  "counters": {}, "counter_minutes": 0, "assets": {a: _share(0, 0) for a in ASSETS}}
               for v in VENUES}
    policies = set()
    for r in records:
        minute = r["minute_start_ms"]
        if minute in seen:
            raise ValueError("DUPLICATE_MINUTE")
        if not start <= minute < start + 86_400_000:
            raise ValueError("MINUTE_OUTSIDE_DAY")
        seen.add(minute)
        natures.add(r["nature"])
        if len(natures) > 1:
            raise ValueError("MIXED_NATURE")
        policies.add(json.dumps(r["policy"], sort_keys=True))
        formats[r["input_format"]] = formats.get(r["input_format"], 0) + 1
        att = r["reads"]["attempted"]
        if att < PARTIAL_READS:
            partial.append(r["minute_start_ms"])
        reads["attempted"] += att
        reads["clock_regressions"] += r["reads"]["clock_regressions"]
        reads["clock_steps"] += r["reads"]["clock_steps"]
        for k, n in r["reads"]["states"].items():
            reads["states"][k] = reads["states"].get(k, 0) + n
        pub_age.merge(r["publication_age_ms"])
        counters = r.get("counters")
        for v in VENUES:
            agg = venues[v]
            agg["policy"] = r["pairs"][v][ASSETS[0]]["policy"]
            for a in ASSETS:
                p = r["pairs"][v][a]
                fresh = p["states"].get("FRESH", 0)
                agg["fresh"] += fresh
                agg["attempted"] += att
                agg["observable"] += p["observable_reads"]
                agg["assets"][a]["num"] += fresh
                agg["assets"][a]["den"] += att
                for k, n in p["states"].items():
                    agg["states"][k] = agg["states"].get(k, 0) + n
                for k, n in p["not_ok"].items():
                    agg["not_ok"][k] = agg["not_ok"].get(k, 0) + n
                agg["new_obs"] += p["new_observations_sampled"]
                agg["without_source"] += p["without_source"]
                agg["source_invalid"] += p["source_invalid"]
                agg["inversions"] += p["source_inversions"]
                agg["offset"].merge(p["offset_rcv_minus_src_ms"])
                agg["age"].merge(p["age_at_read_ms"])
                if p["versions_exhaustive"] is not None:
                    agg["versions"] += p["versions_exhaustive"]["within_minute"]
                    agg["versions_span"] += (p["versions_exhaustive"]["spanning"] or {}).get("count", 0)
                    agg["versions_minutes"] += 1
                    agg["versions_complete_minutes"] += p["versions_exhaustive"]["complete"]
                if p["breaks"] is not None:
                    for k in agg["breaks"]:
                        agg["breaks"][k] += p["breaks"][k]
            if counters and counters["state"] == "OK":
                agg["counter_minutes"] += 1
                for k, n in counters["delta"][v].items():
                    agg["counters"][k] = agg["counters"].get(k, 0) + n
    missing = sorted(set(range(start, start + 86_400_000, 60_000)) - seen)
    partial.sort()
    policies = sorted(policies)
    out_venues = {}
    for v in VENUES:
        a = venues[v]
        off, age = a["offset"].rows(), a["age"].rows()
        out_venues[v] = {
            "policy": a.get("policy", pol.POLICY["venues"].get(v)),
            "fresh_share": _share(a["fresh"], a["attempted"]),
            "observable_share": _share(a["observable"], a["attempted"]),
            "states": dict(sorted(a["states"].items())),
            "not_ok": dict(sorted(a["not_ok"].items())),
            "new_observations_sampled": a["new_obs"],
            "without_source_share": _share(a["without_source"], a["new_obs"]),
            "source_invalid": a["source_invalid"],
            "source_inversions": a["inversions"],
            "offset_rcv_minus_src_ms": {"n": sum(x[2] for x in off), "p50": _q(off, .5), "p95": _q(off, .95),
                                        "bins": off},
            "age_at_read_ms": {"n": sum(x[2] for x in age), "p50": _q(age, .5), "p95": _q(age, .95),
                               "bins": age},
            "versions_exhaustive": ({"within_minutes": a["versions"], "spanning_minutes": a["versions_span"],
                                     "pair_minutes": a["versions_minutes"],
                                     "complete_pair_minutes": a["versions_complete_minutes"]}
                                    if a["versions_minutes"] else None),
            "breaks": a["breaks"] if formats.get("B03") else None,
            "counters": ({"minutes": a["counter_minutes"], "delta": dict(sorted(a["counters"].items()))}
                         if a["counter_minutes"] else None),
            "by_asset_fresh_share": a["assets"],
        }
    by_asset = {}
    for asset in ASSETS:
        num = den = 0
        for v in VENUES:
            if out_venues[v]["policy"] == pol.ACTIVE:
                num += out_venues[v]["by_asset_fresh_share"][asset]["num"]
                den += out_venues[v]["by_asset_fresh_share"][asset]["den"]
        by_asset[asset] = _share(num, den)
    fmts = sorted(formats)
    limits = [x for f in fmts for x in LIMITS.get(f, [])] + LIMITS["ALL"]
    return {
        "schema": SCHEMA, "day": day, "nature": next(iter(natures)) if natures else None,
        "decision_use": False, "input_formats": formats, "policies": [json.loads(p) for p in policies],
        "minutes": {"expected": 1440, "recorded": len(seen),
                    "not_recorded": [{"from": _hhmm(a), "to": _hhmm(b), "minutes": (b - a) // 60_000 + 1,
                                      "cause": "NOT_RECORDED_CAUSE_UNKNOWN"} for a, b in _ranges(missing)],
                    "partial": [{"from": _hhmm(a), "to": _hhmm(b), "minutes": (b - a) // 60_000 + 1}
                                for a, b in _ranges(partial)]},
        "reads": dict(reads, states=dict(sorted(reads["states"].items()))),
        "publication_age_ms": {"p50": _q(pub_age.rows(), .5), "p95": _q(pub_age.rows(), .95)},
        "venues": out_venues,
        "coverage_by_asset_active_venues": by_asset,
        "limits": limits,
    }


def _bin(b):
    if b is None:
        return "—"
    lo, hi = b
    return f"[{'−∞' if lo is None else lo}, {'+∞' if hi is None else hi}[ ms"


def _versions(ver):
    if not ver:
        return "non disponible"
    total = ver["within_minutes"] + ver["spanning_minutes"]
    text = f"{total} dont {ver['spanning_minutes']} non datées à la minute"
    if ver["complete_pair_minutes"] < ver["pair_minutes"]:
        return f"≥ {text} (incomplet sur {ver['pair_minutes'] - ver['complete_pair_minutes']} couple-minutes)"
    return text


def markdown(rep):
    names = {"okx": "OKX", "bitget": "Bitget", "gate": "Gate", "kucoinfutures": "KuCoin", "htx": "HTX",
             "bitfinex": "Bitfinex", "mexc": "MEXC", "binanceusdm": "Binance"}
    d = rep["day"]
    m = rep["minutes"]
    lines = [f"# Observatoire MEO · rapport du {d[6:8]}/{d[4:6]}/{d[:4]} (UTC)", "",
             f"Nature : **{rep['nature']}** · usage décisionnel : **non** · formats : "
             + ", ".join(f"{k} ({n} min)" for k, n in rep["input_formats"].items()), "",
             f"Minutes enregistrées : **{m['recorded']} / {m['expected']}**"]
    if m["not_recorded"]:
        lines.append("Non enregistrées (cause inconnue, aucune continuité supposée) : "
                     + ", ".join(f"{r['from']}–{r['to']} ({r['minutes']})" for r in m["not_recorded"][:20])
                     + (" …" if len(m["not_recorded"]) > 20 else ""))
    if m["partial"]:
        lines.append("Minutes partielles (< 55 lectures) : "
                     + ", ".join(f"{r['from']}–{r['to']}" for r in m["partial"][:20]))
    r = rep["reads"]
    lines += ["", f"Lectures : {r['attempted']} · " + ", ".join(f"{k} {n}" for k, n in r["states"].items())
              + f" · reculs d'horloge {r['clock_regressions']} · sauts {r['clock_steps']}", "",
              "## Par plateforme", "",
              "| Plateforme | Politique | Frais | Observable | Silencieux | Réception seule | Source en retard | Écart réception − source p50 / p95 | Âge à la lecture p95 | Observations (échant.) | Versions (exhaustif) |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for v, x in rep["venues"].items():
        att = x["fresh_share"]["den"]
        st = x["states"]
        ver = x["versions_exhaustive"]
        lines.append(
            f"| {names[v]} | {'active' if x['policy'] == pol.ACTIVE else 'exclue (politique)'} | {_pct(x['fresh_share'])} "
            f"| {_pct(x['observable_share'])} | {_pct(_share(st.get('SILENT', 0), att))} "
            f"| {_pct(_share(st.get('RECEIPT_ONLY', 0), att))} | {_pct(_share(st.get('LAGGED_SOURCE', 0), att))} "
            f"| {_bin(x['offset_rcv_minus_src_ms']['p50'])} / {_bin(x['offset_rcv_minus_src_ms']['p95'])} "
            f"| {_bin(x['age_at_read_ms']['p95'])} | {x['new_observations_sampled']} "
            f"| {_versions(ver)} |")
    lines += ["", "## Couverture fraîche par actif (plateformes actives seulement)", "",
              "Les plateformes exclues par politique sont montrées à part et ne comptent pas dans la colonne Frais.", "",
              "| Actif | Frais (actives) | " + " | ".join(
                  names[v] + ("" if rep["venues"][v]["policy"] == pol.ACTIVE else " (exclue)") for v in VENUES) + " |",
              "|---|---|" + "---|" * len(VENUES)]
    for a, s in rep["coverage_by_asset_active_venues"].items():
        cells = [_pct(rep["venues"][v]["by_asset_fresh_share"][a]) for v in VENUES]
        lines.append(f"| {a} | {_pct(s)} | " + " | ".join(cells) + " |")
    lines += ["", "## Ruptures et refus", ""]
    for v, x in rep["venues"].items():
        bits = []
        if x["not_ok"]:
            bits.append("états non OK : " + ", ".join(f"{k} {n}" for k, n in x["not_ok"].items()))
        if x["breaks"]:
            bits.append("changements de session {session_changes}, de génération {generation_changes} (somme des 5 actifs)"
                        .format(**x["breaks"]))
        if x["source_inversions"]:
            bits.append(f"inversions d'horodatage source {x['source_inversions']}")
        if x["counters"]:
            bits.append("compteurs : " + ", ".join(f"{k} {n}" for k, n in x["counters"]["delta"].items()))
        if bits:
            lines.append(f"- {names[v]} : " + " ; ".join(bits))
    lines += ["", "## Limites", ""] + [f"- {x}" for x in rep["limits"]]
    return "\n".join(lines) + "\n"
