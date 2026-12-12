"""Q08.2 · Phases B, C et F : régimes causaux par minute, puis matrice de qualification par capacité et régime.

    python3 -B research/quant_lab/q08-2-v1/matrix.py --reports DIR --calib-end 2026-12-11T00:14:39Z --out NOUVEAU

Les seuils (P50, P90, P99) sont calculés sur les minutes de calibration J1 (strictement avant ``--calib-end``),
écrits dans ``calibration.json`` avec leur sha256, puis appliqués tels quels aux minutes d'évaluation J2. Seule
J2 porte des verdicts. Les régimes ne s'excluent pas : une minute peut en porter plusieurs.

Unité statistique : la minute native complète, regroupée par tranche (dépendance temporelle). Une minute
partielle, en bord de tranche, est exclue et comptée. Bornes exactes de Clopper-Pearson unilatérales à 95 %
sur les minutes, jamais sur les transactions. Les verdicts portent sur une capacité dans un régime.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

S = 1_000_000_000
MIN = 60 * S
FEATURES = ("trades", "btc", "book_messages", "level_changes", "best_changes", "spread_changes", "ret_bp",
            "range_bp", "accel_bp", "spread_bp_max", "span10_bp_min", "abs_imbalance")
REGIMES = ("1_calme", "2_normal", "3_forte_activite_trades", "4_carnet_agite_sans_deplacement",
           "5_acceleration_directionnelle", "6_forte_volatilite", "7_profondeur_degradee", "8_extreme")
MIN_MINUTES, MIN_SLICES = 60, 5
VERIFIED, DEGRADED, INVALID, UNKNOWN = "VERIFIED", "DEGRADED", "INVALID", "UNKNOWN"


# ----------------------------------------------------------------------------------- statistics

def _binom_cdf(k, n, p):
    if p <= 0:
        return 1.0
    if p >= 1:
        return 0.0 if k < n else 1.0
    total, lp, lq = 0.0, math.log(p), math.log1p(-p)
    for i in range(0, k + 1):
        total += math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * lp + (n - i) * lq)
    return min(1.0, total)


def cp_lower(k, n, alpha=0.05):
    """Borne basse unilatérale exacte : plus petit p tel que P(X >= k | p) >= alpha."""
    if n == 0:
        return None
    if k == 0:
        return 0.0
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if 1 - _binom_cdf(k - 1, n, mid) < alpha:
            lo = mid
        else:
            hi = mid
    return lo


def cp_upper(k, n, alpha=0.05):
    if n == 0:
        return None
    if k == n:
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if _binom_cdf(k, n, mid) > alpha:
            lo = mid
        else:
            hi = mid
    return hi


def nearest_rank(xs, p):
    xs = sorted(xs)
    if not xs:
        return None
    return xs[min(len(xs) - 1, max(0, math.ceil(p * len(xs) / 100) - 1))]


def hist_pct(h, ps=(50, 90, 95, 99)):
    items = sorted((int(k), v) for k, v in h.items())
    n = sum(v for _, v in items)
    if not n:
        return None
    out, acc, i = {"n": n}, 0, 0
    for p in ps:
        need = math.ceil(p * n / 100)
        while acc < need:
            acc += items[i][1]
            i += 1
        out[f"p{p}_ms"] = items[i - 1][0]
    out["max_ms"] = items[-1][0]
    return out


# ---------------------------------------------------------------------------------- minute table

def minute_table(reports):
    """Une ligne par minute native complète, avec ses mesures de qualité."""
    rows, partial = {}, 0
    slice_flags = {}
    for name, rep in reports:
        mins = sorted(int(k) for k in rep["minutes"])
        complete = set(mins[1:-1])               # première et dernière minute : partielles
        partial += len(mins) - len(complete)
        c1 = rep["c1_trades"]
        slice_flags[name] = {"id_gaps": c1["coverage"]["id_gaps_count"], "conflicts": c1["ledger"]["conflicts_count"],
                             "decoder_conflicts": len(c1["decoder"]["conflicts"]),
                             "status": rep["capture_status"]}
        per_c6 = rep["c6_liquidity"]["per_minute"]
        groups = defaultdict(list)
        for g in rep["c5_groups"]["groups"]:
            groups[g["t_ns"] // MIN * MIN].append(g)
        cov = {w: (st, n) for w, st, n in rep["c4_delta"]["60"]["covered"]}
        for m in mins:
            if m not in complete:
                continue
            f = rep["minutes"][str(m)]
            gs = groups.get(m, [])
            exe = sum((Decimal(g["qty_total"]) for g in gs), Decimal(0))
            n_tr = sum(g["n"] for g in gs)
            mid0 = Decimal(f["mid_first"]) if f["mid_first"] else None
            row = {"slice": name, "minute": m,
                   "trades": n_tr, "btc": float(exe),
                   "book_messages": f["book_messages"], "level_changes": f["level_changes"],
                   "best_changes": f["best_changes"], "spread_changes": f["spread_changes"],
                   "ret_signed_bp": None if mid0 is None else float((Decimal(f["mid_last"]) - mid0) / mid0 * 10_000),
                   "range_bp": None if mid0 is None else float((Decimal(f["mid_max"]) - Decimal(f["mid_min"])) / mid0
                                                               * 10_000),
                   "spread_bp_max": None if f["spread_bp_max"] is None else float(f["spread_bp_max"]),
                   "span10_bp_min": None if f["span10_bp_min"] is None else float(f["span10_bp_min"]),
                   "abs_imbalance": None if f["imbalance_last"] is None else abs(float(f["imbalance_last"])),
                   "unknown_messages": f["unknown_messages"], "lat_hist_ms": f["lat_hist_ms"],
                   "groups": len(gs), "groups_status": dict(Counter(g["status"] for g in gs)),
                   "avail_ns": [g["available_locally_ns"] for g in gs if "available_locally_ns" in g],
                   "c6": per_c6.get(str(m)), "c4": cov.get(m),
                   "groups_missing_levels": sum(1 for g in gs if not g["levels"])}
            row["ret_bp"] = None if row["ret_signed_bp"] is None else abs(row["ret_signed_bp"])
            prev = rows.get(m - MIN)
            row["accel_bp"] = None if (prev is None or prev["slice"] != name or prev["ret_signed_bp"] is None
                                       or row["ret_signed_bp"] is None) \
                else abs(row["ret_signed_bp"] - prev["ret_signed_bp"])
            rows[m] = row
    return rows, partial, slice_flags


# ------------------------------------------------------------------------------------- regimes

def calibrate(rows, calib_end):
    j1 = [r for m, r in rows.items() if m < calib_end]
    th = {}
    for f in FEATURES:
        xs = [r[f] for r in j1 if r[f] is not None]
        th[f] = {"n": len(xs), "p50": nearest_rank(xs, 50), "p90": nearest_rank(xs, 90), "p99": nearest_rank(xs, 99)}
    return th


def labels(r, th):
    def over(f, p):
        return r[f] is not None and th[f][p] is not None and r[f] > th[f][p]

    def under(f, p):
        return r[f] is not None and th[f][p] is not None and r[f] <= th[f][p]
    out = set()
    if r["unknown_messages"] or r["ret_bp"] is None:
        out.add("0_etat_inconnu")
    if under("trades", "p50") and under("book_messages", "p50") and under("range_bp", "p50"):
        out.add("1_calme")
    if over("trades", "p90") or over("btc", "p90"):
        out.add("3_forte_activite_trades")
    if over("book_messages", "p90") and under("range_bp", "p50"):
        out.add("4_carnet_agite_sans_deplacement")
    if over("accel_bp", "p90") and over("ret_bp", "p90"):
        out.add("5_acceleration_directionnelle")
    if over("range_bp", "p90"):
        out.add("6_forte_volatilite")
    if over("spread_bp_max", "p90") or over("span10_bp_min", "p90"):
        out.add("7_profondeur_degradee")
    if any(over(f, "p99") for f in FEATURES):
        out.add("8_extreme")
    if not any(over(f, "p90") for f in FEATURES) and "1_calme" not in out:
        out.add("2_normal")
    return sorted(out)


# ----------------------------------------------------------------------------------- verdicts

def _rate_verdict(k, n, slices):
    lo, hi = cp_lower(k, n), cp_upper(k, n)
    base = {"n_minutes": n, "success_minutes": k, "rate": None if not n else k / n, "cp95_lower": lo,
            "cp95_upper": hi, "slices": slices}
    if n < MIN_MINUTES or slices < MIN_SLICES:
        return {**base, "verdict": UNKNOWN, "why": f"effectif < {MIN_MINUTES} minutes ou < {MIN_SLICES} tranches"}
    if lo >= 0.95:
        return {**base, "verdict": VERIFIED}
    if hi < 0.80:
        return {**base, "verdict": INVALID}
    if lo >= 0.80:
        return {**base, "verdict": DEGRADED}
    return {**base, "verdict": UNKNOWN, "why": "intervalle à cheval sur 80 %"}


def qualify_regime(rs, slice_flags):
    slices = len({r["slice"] for r in rs})
    out = {"minutes": len(rs), "slices": slices, "trades": sum(r["trades"] for r in rs),
           "btc_executed": round(sum(r["btc"] for r in rs), 8)}
    # C1 : transactions (au niveau tranche, rapporté aux minutes de la tranche)
    bad = [r for r in rs if slice_flags[r["slice"]]["id_gaps"] or slice_flags[r["slice"]]["conflicts"]
           or slice_flags[r["slice"]]["decoder_conflicts"]]
    c1 = _rate_verdict(len(rs) - len(bad), len(rs), slices)
    if any(slice_flags[r["slice"]]["conflicts"] or slice_flags[r["slice"]]["decoder_conflicts"] for r in rs):
        c1 = {**c1, "verdict": INVALID, "why": "conflit de contenu sur un identifiant"}
    out["C1_transactions"] = c1
    # C2 : carnet synchronisé toute la minute
    ok = [r for r in rs if not r["unknown_messages"] and not (r["c6"] or {}).get("groups_unknown")]
    out["C2_carnet_synchronise"] = _rate_verdict(len(ok), len(rs), slices)
    # C3 : disponibilité locale du pré-état (groupes avec trades) et latence carnet
    av = [a for r in rs for a in r["avail_ns"]]
    lat = Counter()
    for r in rs:
        lat.update({k: v for k, v in r["lat_hist_ms"].items()})
    p99 = nearest_rank(av, 99)
    c3 = {"groups": len(av), "available_p50_ms": None if not av else nearest_rank(av, 50) / 1e6,
          "available_p99_ms": None if p99 is None else p99 / 1e6,
          "available_max_ms": None if not av else max(av) / 1e6, "book_native_to_receipt": hist_pct(lat)}
    if len({r["slice"] for r in rs if r["avail_ns"]}) < MIN_SLICES or len(av) < MIN_MINUTES:
        c3["verdict"], c3["why"] = UNKNOWN, "trop peu de groupes ou de tranches"
    else:
        c3["verdict"] = VERIFIED if p99 <= 500e6 else DEGRADED if p99 <= 2e9 else INVALID
    out["C3_temps"] = c3
    # C4 : delta par côté sur fenêtres d'une minute couvertes
    cov = [r for r in rs if r["c4"] is not None]
    mism = [r for r in cov if r["c4"][0] != "MATCH"]
    c4 = {"covered_minutes": len(cov), "coverage": None if not rs else len(cov) / len(rs), "mismatch": len(mism),
          "slices": len({r["slice"] for r in cov}), "trades_in_covered": sum(r["c4"][1] for r in cov)}
    if len(cov) < MIN_MINUTES or c4["slices"] < MIN_SLICES:
        c4["verdict"], c4["why"] = UNKNOWN, "couverture insuffisante"
    elif mism:
        c4["verdict"] = INVALID
    else:
        c4["verdict"] = VERIFIED if c4["coverage"] >= 0.95 else DEGRADED
        if c4["verdict"] == DEGRADED:
            c4["why"] = "aucune divergence, mais couverture < 95 % des minutes"
    out["C4_delta"] = c4
    # C5 : pré-état avant groupe, niveau visible et baisse couvrant l'exécution (minute réussie si tous MATCHED)
    tg = [r for r in rs if r["groups"]]
    succ = [r for r in tg if r["groups_status"] == {"MATCHED": r["groups"]}]
    c5 = _rate_verdict(len(succ), len(tg), len({r["slice"] for r in tg}))
    c5["groups_status"] = dict(sum((Counter(r["groups_status"]) for r in tg), Counter()))
    out["C5_pre_etat_groupe"] = c5
    # C6 : descriptif ; aucune cause
    c6 = Counter()
    for r in rs:
        for k, v in (r["c6"] or {}).items():
            if k not in ("groups", "groups_unknown"):
                c6[k] += Decimal(v)
    exe = c6["execution_compatible"] + c6["executed_not_visible"]
    out["C6_liquidite"] = {"qty": {k: str(v) for k, v in sorted(c6.items())},
                           "executed_explained_share": None if not exe else float(c6["execution_compatible"] / exe),
                           "verdict_causal": UNKNOWN,
                           "note": "Quantités affichées top 10 ; aucune cause (annulation, absorption) déduite."}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--reports", required=True)
    ap.add_argument("--calib-end", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=False)
    calib_end = int(datetime.fromisoformat(a.calib_end.replace("Z", "+00:00")).timestamp()) * S
    files = sorted(Path(a.reports).glob("*.q082.json"))
    reports = [(p.name, json.loads(p.read_bytes())) for p in files]
    rows, partial, flags = minute_table(reports)
    th = calibrate(rows, calib_end)
    cal = json.dumps({"calib_end_ns": calib_end, "thresholds": th, "features": FEATURES,
                      "reports": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}},
                     sort_keys=True, indent=1).encode()
    (out / "calibration.json").write_bytes(cal)
    j2 = {m: r for m, r in rows.items() if m >= calib_end}
    lab = {m: labels(r, th) for m, r in j2.items()}
    regimes = {}
    for name in ("0_etat_inconnu",) + REGIMES + ("toutes_minutes_J2",):
        rs = [j2[m] for m in sorted(j2) if name == "toutes_minutes_J2" or name in lab[m]]
        regimes[name] = qualify_regime(rs, flags) if rs else {"minutes": 0, "verdict": UNKNOWN}
    result = {"schema": "cat.research.q08-2.matrix/0.1", "calibration_sha256": hashlib.sha256(cal).hexdigest(),
              "minutes_total": len(rows), "minutes_partial_excluded": partial,
              "minutes_J1_calibration": len(rows) - len(j2), "minutes_J2_evaluation": len(j2),
              "slices": len(reports), "regime_overlap": dict(Counter(len(v) for v in lab.values())),
              "regimes": regimes,
              "slices_with_flags": {k: v for k, v in flags.items() if v["id_gaps"] or v["conflicts"]
                                    or v["decoder_conflicts"]}}
    (out / "matrix.json").write_text(json.dumps(result, sort_keys=True, indent=1, default=str))
    print(json.dumps({"calibration_sha256": result["calibration_sha256"], "J2": len(j2)}))


if __name__ == "__main__":
    main()
