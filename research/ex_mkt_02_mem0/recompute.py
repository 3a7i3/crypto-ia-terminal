"""MEM-0 versioned historical recompute (M3): what the vault knew at ``as_of``, recomputed, nothing more.

Population = for every logical object, its last revision whose accession ``t_known_ms`` <= as_of. Each I1 day is
recomputed with the I1 daily report itself (``observability.meo_observatory.report.build``, unchanged) and with a
descriptive minute pass (per day, per venue, per asset, per UTC hour, per policy segment). The I1 CSV extract
(derived, GPT) is a separate population and is never merged with the minute files.

Six times are kept apart (GPT-MEM-02). ``t_known`` drives the selection. ``t_avail`` is never proven by these
inputs and stays null; ``t_sealed`` (I1 ledger SEALED) is not ``t_avail``. No historical decision is reproduced
(``decision_reproduction = NOT_CLAIMED``).

Days are described one by one (GPT-MEM-03). Within a day, an interval comes from a bootstrap of consecutive
5-minute blocks (seeded). Across days nothing is pooled and no interval is computed: the assumptions it would need
are listed and not tested here.
"""
from __future__ import annotations

import calendar
import hashlib
import json
import random
import sys
import time
from pathlib import Path

from research.ex_mkt_02_mem0 import vault as vlt

SCHEMA = "cat-mem0-recompute/1"
BLOCK_MINUTES = 5
BOOTSTRAP = 2000
SEED = 20261221
PARTIAL_DAY_SHARE = (9, 10)        # a day with < 90 % of its 1 440 minutes is described but flagged PARTIAL_DAY
ROOT = Path(__file__).resolve().parents[2]
CODE_FILES = ("research/ex_mkt_02_mem0/vault.py", "research/ex_mkt_02_mem0/recompute.py",
              "observability/meo_observatory/report.py", "observability/meo_observatory/timing.py",
              "observability/meo_observatory/policy.py", "observability/perp_depth.py")
COUNTS = ("attempted", "fresh", "silent", "lagged_source", "other", "observable")

TIMES = {
    "t_src": "Temps de l'exchange. I1 : seulement l'histogramme écart réception − source par couple et par minute ; "
             "extrait CSV : absent.",
    "t_rcv": "Réception par l'hôte du collecteur. I1 : seulement l'histogramme d'âge à la lecture ; CSV : absent.",
    "t_avail": "Instant où un consommateur pouvait lire l'enregistrement. Non enregistré par I1 ni par l'extrait : "
               "null partout. Ni SEALED ni l'extraction ne le prouvent.",
    "t_sealed": "Scellement du jour I1 (événement SEALED du registre I1, horloge du VPS non attestée). "
                "Prouve des octets scellés, pas une disponibilité.",
    "t_known": "Acceptation dans le coffre (horloge de l'hôte du coffre). Seul temps utilisé pour la coupure as-of ; "
               "toujours postérieur à la réalité, jamais antérieur.",
    "t_decision": "Instant d'une décision historique. Non applicable : aucune décision n'est rejouée.",
}
CROSS_DAY_ASSUMPTIONS = [
    "Des journées consécutives ne sont pas des observations indépendantes : régime de marché, état du collecteur et "
    "pannes de plateforme peuvent persister d'un jour à l'autre.",
    "Un intervalle entre journées exigerait au minimum : journées échangeables (pas de tendance ni de rupture), "
    "même politique de plateformes, même format et même code producteur, couverture comparable, et un nombre de "
    "journées suffisant ; aucune de ces conditions n'est testée ici.",
    "Une journée partielle (début d'I1, trou, extraction en cours) n'est pas comparable à une journée complète : "
    "elle est décrite, marquée PARTIAL_DAY, jamais extrapolée.",
    "Les lectures à 1 Hz d'une même minute relisent souvent le même carnet ; à l'intérieur d'une journée l'intervalle "
    "vient d'un bootstrap par blocs de 5 minutes consécutives, qui suppose des blocs échangeables dans la journée.",
]


def code_identity():
    files = {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in CODE_FILES}
    return {"files": files, "sha256": hashlib.sha256(vlt.canonical(files)).hexdigest()}


def _iso(ms):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms // 1000)) if ms is not None else None


def _day_of(ms):
    return time.strftime("%Y%m%d", time.gmtime(ms // 1000))


def _csv_ms(s):
    return calendar.timegm(time.strptime(s[:16], "%Y-%m-%dT%H:%M")) * 1000


def _share(num, den):
    return {"num": num, "den": den}


def _fmt(x):
    return f"{x:.6f}"


# ---- minute cells -----------------------------------------------------------------------------------

def i1_cells(record):
    """(policy_id, venue, asset, venue_policy, counts) for one I1 minute record, as the I1 report counts them."""
    att = record["reads"]["attempted"]
    pid = record["policy"]["sha256"] if isinstance(record.get("policy"), dict) else None
    for v, assets in sorted(record["pairs"].items()):
        for a, p in sorted(assets.items()):
            st = p["states"]
            fresh, silent, lag = st.get("FRESH", 0), st.get("SILENT", 0), st.get("LAGGED_SOURCE", 0)
            yield pid, v, a, p["policy"], {"attempted": att, "fresh": fresh, "silent": silent, "lagged_source": lag,
                                           "other": att - fresh - silent - lag, "observable": p["observable_reads"]}


def csv_cells(rows):
    """CSV rows grouped by minute; the policy id is the venue → policy map of that minute (no hash in the CSV)."""
    by_min = {}
    for r in rows:
        by_min.setdefault(_csv_ms(r["minute_utc"]), []).append(r)
    for m in sorted(by_min):
        rs = by_min[m]
        pid = "CSV:" + ",".join(sorted({f"{r['venue']}={r['policy']}" for r in rs}))
        yield m, [(pid, r["venue"], r["asset"], r["policy"], {c: r[c] for c in COUNTS}) for r in rs]


# ---- descriptive day ------------------------------------------------------------------------------

class _Day:
    def __init__(self, day):
        self.day, self.minutes = day, {}

    def add(self, minute, cells):
        if minute in self.minutes:
            raise vlt.Refusal(vlt.DUPLICATE, f"MINUTE_TWICE_IN_POPULATION:{minute}")
        self.minutes[minute] = list(cells)

    def describe(self, seed, scope="DAY"):
        """scope DAY: the 1 440 minutes are expected. OPEN_DAY: minutes after the last extracted one are not yet
        known (not missing). EXTRACT_WINDOW: only the extract's own [first, last] window is expected."""
        start = calendar.timegm(time.strptime(self.day, "%Y%m%d")) * 1000
        mins = sorted(self.minutes)
        lo, hi = start, start + 86_400_000
        if scope == "EXTRACT_WINDOW" and mins:
            lo, hi = mins[0], mins[-1] + 60_000
        elif scope == "OPEN_DAY" and mins:
            hi = mins[-1] + 60_000
        venues, cells_va, hours, segs = {}, {}, {}, {}
        series = {"ACTIVE": {}}
        for m in mins:
            for pid, v, a, vp, c in self.minutes[m]:
                seg = segs.setdefault(pid, {"policy_id": pid, "first_minute": _iso(m), "minutes": set(),
                                            "active_fresh": _share(0, 0)})
                seg["minutes"].add(m)
                seg["last_minute"] = _iso(m)
                x = venues.setdefault(v, {"policies": set(), **{k: 0 for k in COUNTS}})
                x["policies"].add(vp)
                y = cells_va.setdefault(f"{v}|{a}", {k: 0 for k in COUNTS})
                for k in COUNTS:
                    x[k] += c[k]
                    y[k] += c[k]
                s = series.setdefault(v, {})
                f, n = s.get(m, (0, 0))
                s[m] = (f + c["fresh"], n + c["attempted"])
                if vp == "ACTIVE":
                    seg["active_fresh"]["num"] += c["fresh"]
                    seg["active_fresh"]["den"] += c["attempted"]
                    f, n = series["ACTIVE"].get(m, (0, 0))
                    series["ACTIVE"][m] = (f + c["fresh"], n + c["attempted"])
                    h = hours.setdefault(time.strftime("%H", time.gmtime(m // 1000)), [0, 0])
                    h[0] += c["fresh"]
                    h[1] += c["attempted"]
        missing = sorted(set(range(lo, hi, 60_000)) - set(mins))
        outside = (lo - start + start + 86_400_000 - hi) // 60_000
        rng = random.Random(seed + int(self.day))
        out_series = {}
        for name, s in sorted(series.items()):
            out_series[name] = _series_stats(s, rng)
        recorded = len(mins)
        partial = recorded * PARTIAL_DAY_SHARE[1] < 1440 * PARTIAL_DAY_SHARE[0]
        return {
            "day": self.day,
            "scope": scope,
            "minutes": {"expected": (hi - lo) // 60_000, "day_minutes": 1440, "recorded": recorded,
                        "outside_scope": outside, "outside_scope_meaning": {
                            "DAY": None, "OPEN_DAY": "NOT_YET_KNOWN_AT_EXTRACTION",
                            "EXTRACT_WINDOW": "OUTSIDE_EXTRACT_WINDOW"}[scope], "first": _iso(mins[0]) if mins else None,
                        "last": _iso(mins[-1]) if mins else None,
                        "not_recorded": _ranges(missing), "not_recorded_cause": "NOT_RECORDED_CAUSE_UNKNOWN"},
            "flags": (["PARTIAL_DAY"] if partial else []) + (["OPEN_DAY"] if scope == "OPEN_DAY" else []) + (["POLICY_CHANGE_WITHIN_DAY"] if len(segs) > 1 else []),
            "policy_segments": [{**{k: v for k, v in s.items() if k != "minutes"}, "minutes": len(s["minutes"])}
                                for s in sorted(segs.values(), key=lambda s: s["first_minute"])],
            "active_fresh": out_series["ACTIVE"],
            "venues": {v: {"policies": sorted(x["policies"]), "fresh_share": _share(x["fresh"], x["attempted"]),
                           "counts": {k: x[k] for k in COUNTS}, "series": out_series[v]}
                       for v, x in sorted(venues.items())},
            "venue_asset": {k: {"fresh_share": _share(y["fresh"], y["attempted"]), "counts": y}
                            for k, y in sorted(cells_va.items())},
            "active_by_hour_utc": {h: _share(f, n) for h, (f, n) in sorted(hours.items())},
        }


def _series_stats(s, rng):
    mins = sorted(s)
    num, den = sum(s[m][0] for m in mins), sum(s[m][1] for m in mins)
    out = {"share": _share(num, den), "minutes": len(mins)}
    if not den or len(mins) < 2:
        return dict(out, interval=None, interval_reason="TOO_FEW_MINUTES", lag1_autocorr_minute=None)
    x = [s[m][0] / s[m][1] if s[m][1] else 0.0 for m in mins]
    mu = sum(x) / len(x)
    var = sum((v - mu) ** 2 for v in x)
    ac = None
    if var > 0:
        pairs = [(x[i], x[i + 1]) for i in range(len(x) - 1) if mins[i + 1] - mins[i] == 60_000]
        ac = _fmt(sum((a - mu) * (b - mu) for a, b in pairs) / var) if pairs else None
    blocks = {}
    for m in mins:
        b = blocks.setdefault(m // (BLOCK_MINUTES * 60_000), [0, 0])
        b[0] += s[m][0]
        b[1] += s[m][1]
    bl = [blocks[k] for k in sorted(blocks)]
    if len(bl) < 2:
        return dict(out, interval=None, interval_reason="ONE_BLOCK", lag1_autocorr_minute=ac)
    est = []
    for _ in range(BOOTSTRAP):
        f = n = 0
        for _k in range(len(bl)):
            b = bl[rng.randrange(len(bl))]
            f += b[0]
            n += b[1]
        est.append(f / n if n else 0.0)
    est.sort()
    lo, hi = est[int(0.025 * BOOTSTRAP)], est[int(0.975 * BOOTSTRAP) - 1]
    return dict(out, interval={"level": "0.95", "method": f"bootstrap_blocks_{BLOCK_MINUTES}min_within_day",
                               "replicates": BOOTSTRAP, "blocks": len(bl), "low": _fmt(lo), "high": _fmt(hi)},
                min_minute=_fmt(min(x)), max_minute=_fmt(max(x)), lag1_autocorr_minute=ac)


def _ranges(minutes):
    out = []
    for m in minutes:
        if out and m - out[-1][1] == 60_000:
            out[-1][1] = m
        else:
            out.append([m, m])
    return [{"from": _iso(a), "to": _iso(b), "minutes": (b - a) // 60_000 + 1} for a, b in out]


# ---- recompute -----------------------------------------------------------------------------------

def recompute(v: vlt.Vault, as_of_ms=None, *, seed=SEED):
    keys, used = v.knowledge(as_of_ms)
    if not used:
        raise vlt.Refusal(vlt.INPUT_REFUSED, "NOTHING_KNOWN_AT_AS_OF")
    if as_of_ms is None:                  # pinned: the same command later, on a larger vault, gives the same result
        as_of_ms = used[-1]["t_known_ms"]
    from observability.meo_observatory import report as i1report
    inputs, pops = [], {"I1_MINUTES": {}, "I1_EXTRACT_CSV": {}}
    i1_daily, sealed_times = {}, {}
    for key in sorted(keys):
        revs = keys[key]
        it = revs[-1]
        if not (key.startswith("I1_DAY/") or key.startswith("I1_EXTRACT_CSV/")):
            continue
        inputs.append({"key": key, "sha256": it["sha256"], "raw_sha256": it["raw_sha256"], "change": it["change"],
                       "state": it.get("state"), "seq": it["seq"], "revision": len(revs),
                       "t_known_ms": it["t_known_ms"], "t_known": _iso(it["t_known_ms"]),
                       "extracted_at_ms": it["extracted_at_ms"],
                       "superseded": [r["sha256"] for r in revs[:-1]],
                       "correction_reason": it.get("correction_reason")})
        raw = v._raw_of(it)
        if key.startswith("I1_DAY/"):
            day = key.split("/")[1]
            records = [json.loads(x) for x in raw.splitlines()]
            try:
                i1_daily[day] = i1report.build(day, records)
            except ValueError as exc:
                raise vlt.Refusal(vlt.INPUT_REFUSED, f"I1_REPORT:{day}:{exc}") from None
            d = pops["I1_MINUTES"].setdefault(day, _Day(day))
            for r in records:
                d.add(r["minute_start_ms"], i1_cells(r))
            sealed_times[day] = {"state": it.get("state"),
                                 "t_sealed_ms": (it.get("attest") or {}).get("t_sealed_ms"),
                                 "ledger_sealed": (it.get("attest") or {}).get("ledger_sealed")}
        else:
            rows, _s = vlt.csv_rows(raw)
            for m, cells in csv_cells(rows):
                day = _day_of(m)
                pops["I1_EXTRACT_CSV"].setdefault(day, _Day(day)).add(m, cells)
    if not inputs:
        raise vlt.Refusal(vlt.INPUT_REFUSED, "NO_I1_INPUT_AT_AS_OF")
    populations = {}
    for name, days in pops.items():
        if not days:
            continue
        described = [days[d].describe(seed, scope=("EXTRACT_WINDOW" if name == "I1_EXTRACT_CSV" else
                                                    "OPEN_DAY" if sealed_times[d]["state"] == "OPEN" else "DAY"))
                     for d in sorted(days)]
        populations[name] = {"days": described, "cross_day": _cross(described)}
    result = {
        "schema": SCHEMA,
        "nature": v.nature,
        "decision_use": False,
        "decision_reproduction": "NOT_CLAIMED",
        "populations": populations,
        "i1_daily_reports": i1_daily,
        "times": {"definitions": TIMES,
                  "values": {"t_avail": None, "t_avail_reason": "NOT_RECORDED_BY_PRODUCER",
                             "t_sealed_by_day": sealed_times,
                             "t_known_by_input": {i["key"]: i["t_known_ms"] for i in inputs},
                             "t_extract_by_input": {i["key"]: i["extracted_at_ms"] for i in inputs},
                             "t_extract_basis": "VPS_WALL_CLOCK_UNATTESTED", "t_decision": None}},
        "inputs": inputs,
        "params": {"as_of_ms": as_of_ms, "seed": seed, "block_minutes": BLOCK_MINUTES, "bootstrap": BOOTSTRAP,
                   "partial_day_share": "9/10"},
        "limits": _limits(populations),
    }
    head = used[-1]
    return {
        "envelope": {"vault": {"nature": v.nature, "head_seq": head["seq"], "head_sha256": head["sha256"],
                               "head_t_known_ms": head["t_known_ms"]},
                     "code": code_identity(), "python": sys.version.split()[0]},
        "result": result,
        "result_sha256": hashlib.sha256(vlt.canonical(result)).hexdigest(),
    }


def _cross(days):
    return {
        "inference": "NOT_PERFORMED",
        "days": [{"day": d["day"], "minutes_recorded": d["minutes"]["recorded"], "flags": d["flags"],
                  "active_fresh": d["active_fresh"]["share"], "interval_within_day": d["active_fresh"].get("interval")}
                 for d in days],
        "consecutive_days": all(int(_next(a["day"])) == int(b["day"]) for a, b in zip(days, days[1:])),
        "policies": sorted({s["policy_id"] for d in days for s in d["policy_segments"]}),
        "assumptions_not_tested": CROSS_DAY_ASSUMPTIONS,
    }


def _next(day):
    return time.strftime("%Y%m%d", time.gmtime(calendar.timegm(time.strptime(day, "%Y%m%d")) + 86400))


def _limits(populations):
    out = ["Usage décisionnel : aucun. Aucune décision historique n'est reproduite (t_avail et t_decision inconnus).",
           "Aucune minute absente n'est remplie ; sa cause reste inconnue.",
           "Une journée est un bloc ; plusieurs journées consécutives ne sont pas des observations indépendantes."]
    if "I1_EXTRACT_CSV" in populations:
        out.append("Extrait CSV (dérivé, GPT) : ni prix, ni profondeur, ni ordre intraminute, ni temps de "
                   "disponibilité, ni motif des « other », ni hash de politique par ligne.")
    if "I1_MINUTES" in populations:
        out.append("Minutes I1 HISTORICAL : ruptures du collecteur non démontrables, identité d'observation limitée.")
    return out


# ---- markdown --------------------------------------------------------------------------------------

def _pct(s):
    return "—" if not s["den"] else f"{100 * s['num'] / s['den']:.2f} %".replace(".", ",")


def _ci(iv):
    if not iv:
        return "—"
    return f"[{100 * float(iv['low']):.2f} ; {100 * float(iv['high']):.2f}] %".replace(".", ",")


def markdown(out):
    r, e = out["result"], out["envelope"]
    lines = ["# MEM-0 · rapport scientifique recalculé depuis le coffre", "",
             f"Nature **{r['nature']}** · usage décisionnel **non** · reproduction de décision **{r['decision_reproduction']}**",
             f"Coffre : tête n° {e['vault']['head_seq']} `{e['vault']['head_sha256'][:16]}…` · as-of "
             f"`{r['params']['as_of_ms']}` · code `{e['code']['sha256'][:16]}…` · résultat `{out['result_sha256']}`", "",
             "## Entrées (dernière révision connue à la coupure)", "",
             "| Objet | Révision | Changement | Connu (t_known) | Octets SHA-256 |", "|---|---|---|---|---|"]
    for i in r["inputs"]:
        lines.append(f"| {i['key']} | {i['revision']} | {i['change']} | {i['t_known']} | `{i['sha256'][:16]}…` |")
    for name, pop in r["populations"].items():
        lines += ["", f"## Population {name}", ""]
        for d in pop["days"]:
            m = d["minutes"]
            lines += [f"### {d['day'][6:]}/{d['day'][4:6]}/{d['day'][:4]} · {m['recorded']} / {m['expected']} minutes attendues "
                      f"(portée {d['scope']}, {m['outside_scope']} min hors portée) "
                      f"({m['first']} → {m['last']})" + (" · " + ", ".join(d["flags"]) if d["flags"] else ""), "",
                      f"Fraîcheur des places actives : **{d['active_fresh']['share']['num']:,} / "
                      f"{d['active_fresh']['share']['den']:,} ({_pct(d['active_fresh']['share'])})**, IC 95 % "
                      f"intra-journée {_ci(d['active_fresh'].get('interval'))}, autocorrélation minute "
                      f"{d['active_fresh'].get('lag1_autocorr_minute')}".replace(",", "\u202f", 2), ""]
            if m["not_recorded"]:
                lines.append(f"Minutes non enregistrées dans la portée (cause inconnue, non remplies) : {len(m['not_recorded'])} plage(s), "
                             f"{sum(x['minutes'] for x in m['not_recorded'])} minutes.")
            lines += ["", "| Plateforme | Politique | Fraîches / tentées | IC 95 % intra-journée | S | R | Autres |",
                      "|---|---|---|---|---|---|---|"]
            for v, x in d["venues"].items():
                c = x["counts"]
                lines.append(f"| {v} | {'/'.join(x['policies'])} | {c['fresh']} / {c['attempted']} "
                             f"({_pct(x['fresh_share'])}) | {_ci(x['series'].get('interval'))} | {c['silent']} "
                             f"| {c['lagged_source']} | {c['other']} |")
            if len(d["policy_segments"]) > 1:
                lines.append("")
                lines.append("Segments de politique : " + " ; ".join(
                    f"{s['policy_id'][:24]} {s['first_minute']}→{s['last_minute']} ({s['minutes']} min, actives "
                    f"{_pct(s['active_fresh'])})" for s in d["policy_segments"]))
        cd = pop["cross_day"]
        lines += ["", f"**Entre journées : inférence {cd['inference']}** (journées consécutives : "
                      f"{'oui' if cd['consecutive_days'] else 'non'} ; politiques : {len(cd['policies'])}). "
                      "Hypothèses non testées :", ""] + [f"- {a}" for a in cd["assumptions_not_tested"]]
    lines += ["", "## Six temps", ""] + [f"- **{k}** — {t}" for k, t in r["times"]["definitions"].items()]
    lines += ["", "## Limites", ""] + [f"- {x}" for x in r["limits"]]
    return "\n".join(lines) + "\n"


def write_outputs(out, directory):
    """Write report.json and report.md as new files (refuses to overwrite)."""
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    js = json.dumps(out, sort_keys=True, ensure_ascii=False, indent=1).encode() + b"\n"
    md = markdown(out).encode()
    vlt._write_new(d / "report.json", js, 0o444)
    vlt._write_new(d / "report.md", md, 0o444)
    return {"report.json": hashlib.sha256(js).hexdigest(), "report.md": hashlib.sha256(md).hexdigest(),
            "result_sha256": out["result_sha256"]}
