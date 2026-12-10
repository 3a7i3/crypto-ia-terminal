"""Étape 2 : rejouer une vraie capture scellée du carnet Kraken (BTC/USDT, profondeur 10) et produire un
reçu par ordre simulé. Hors ligne, lecture seule : aucun réseau, aucune horloge, aucune écriture hors du
fichier de sortie demandé.

Le carnet est reconstruit par ``kraken_book_replay`` (sceau, sha256, CRC32 Kraken à chaque message),
sans aucune modification. À l'instant d'arrivée d'un ordre (décision + latence), le carnet est soit
``VALID`` et le reçu est calculé, soit ``UNKNOWN`` et le reçu est ``INDETERMINATE`` avec sa raison.
Si la capture elle-même est refusée (sceau, hash, journal), le verdict de la tranche est ``INDÉTERMINÉE``.
"""
from __future__ import annotations

import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path

from observability.radar_composite import kraken_book_replay as kbr

from . import receipts as rc

SCHEMA = "cat.research.execution-receipts/0.1"
EVIDENCE = ("manifest.json", "events.jsonl", "frames.bin")
VERDICT_REPLAYED = "REJOUÉE"
VERDICT_UNKNOWN = "INDÉTERMINÉE"
S = 1_000_000_000


def read_members(capture_dir) -> dict:
    """Lit les trois fichiers sans suivre de lien symbolique ; n'écrit rien."""
    members = {}
    for name in EVIDENCE:
        fd = os.open(Path(capture_dir) / name, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as fh:
            members[name] = fh.read()
    return members


def grid(events, *, every_s: int, size: dict, twins: bool, warmup_s: int = 10, latency_ns: int = 0) -> list:
    """Ordres de test réguliers : à chaque instant un ACHAT puis une VENTE (doublés si ``twins``)."""
    times = [e["recv_wall_ns"] for e in events]
    if not times:
        return []
    t, end, out, n = times[0] + warmup_s * S, times[-1] - latency_ns, [], 0
    while t <= end:
        for side in (rc.BUY, rc.SELL):
            for k in ((1, 2) if twins else (1,)):
                n += 1
                out.append({"id": f"G{n:04d}-{side}{'-' + str(k) if twins else ''}", "t_ns": t, "side": side,
                            **size})
        t += every_s * S
    return out


def replay(members: dict, orders: list, *, latency_ms: int, fee_rate) -> dict:
    digests = {n: hashlib.sha256(members.get(n, b"")).hexdigest() for n in EVIDENCE}
    params = {"latency_ms": latency_ms, "fee_rate": str(Decimal(str(fee_rate))), "depth_visible": kbr.DEPTH,
              "liveness_ms": kbr.LIVENESS_NS // 1_000_000,
              "envelope_rule": "PRICE_DEDUCTED_UNTIL_IT_VANISHES_INSIDE_VISIBLE_WINDOW",
              "lot": str(rc.LOT)}
    try:
        manifest, events = kbr.read_capture(members)
    except kbr.JournalRefusal as exc:
        return {"schema": SCHEMA, "verdict": VERDICT_UNKNOWN, "reason": f"CAPTURE_REFUSED:{exc}",
                "capture": {"sha256": digests}, "parameters": params, "receipts": [], "summary": None}
    lat = latency_ms * 1_000_000
    ordered = sorted(enumerate(orders), key=lambda io: (io[1]["t_ns"] + lat, io[0]))
    instants = sorted({o["t_ns"] for _, o in ordered} | {o["t_ns"] + lat for _, o in ordered})
    samples, counters = kbr.sample(events, instants)
    at = {s["t_ns"]: s for s in samples}
    env = rc.Envelope()
    out = []
    for _, o in ordered:
        dec, arr = at[o["t_ns"]], at[o["t_ns"] + lat]
        if arr["state"] != "VALID":
            r = rc.indeterminate(o, arr["reason"])
        else:
            r = rc.execute(o, arr["bids"], arr["asks"], env, fee_rate=fee_rate)
            if dec["state"] == "VALID":
                touch_dec = Decimal(dec["asks"][0][0] if o["side"] == rc.BUY else dec["bids"][0][0])
                r["touch_at_decision"] = str(touch_dec)
                r["cost_bp"]["latency_drift"] = rc._r(rc._cost_bp(o["side"], Decimal(r["reference"]["touch"]),
                                                                  touch_dec))
            else:
                r["touch_at_decision"] = None
                r["cost_bp"]["latency_drift"] = None
        out.append({"order_id": o.get("id"), "decision_ns": o["t_ns"], "arrival_ns": o["t_ns"] + lat, **r})
    summary = summarize(out)
    verdict = VERDICT_REPLAYED if summary["computed"] else VERDICT_UNKNOWN
    return {"schema": SCHEMA, "verdict": verdict,
            "reason": None if summary["computed"] else "NO_ORDER_ARRIVED_ON_A_VALID_BOOK",
            "capture": {"sha256": digests, "evidence_kind": manifest.get("evidence_kind"),
                        "status": manifest.get("status"), "events": len(events),
                        "first_ns": events[0]["recv_wall_ns"] if events else None,
                        "last_ns": events[-1]["recv_wall_ns"] if events else None,
                        "replay_counters": {k: counters[k] for k in sorted(counters)}},
            "parameters": params, "receipts": out, "summary": summary}


def _q(vals, q):
    if not vals:
        return None
    vals = sorted(vals)
    return str(vals[min(len(vals) - 1, int(q * (len(vals) - 1) + Decimal("0.5")))])


def summarize(receipts: list) -> dict:
    by = {}
    for r in receipts:
        by[r["status"]] = by.get(r["status"], 0) + 1
    computed = [r for r in receipts if r["status"] != rc.INDETERMINATE]
    totals = [Decimal(r["cost_bp"]["total_vs_mid"]) for r in computed if r["cost_bp"]["total_vs_mid"] is not None]
    shared = sum(1 for r in computed if any(Decimal(lv["already_taken_by_earlier_orders"]) > 0 for lv in r["levels"]))
    reasons = {}
    for r in receipts:
        if r["status"] == rc.INDETERMINATE:
            reasons[r["reason"]] = reasons.get(r["reason"], 0) + 1
    return {"orders": len(receipts), "computed": len(computed), "by_status": dict(sorted(by.items())),
            "indeterminate_reasons": dict(sorted(reasons.items())),
            "orders_that_met_liquidity_already_taken": shared,
            "total_cost_bp_vs_mid": {"median": _q(totals, Decimal("0.5")), "p90": _q(totals, Decimal("0.9")),
                                     "max": str(max(totals)) if totals else None}}


def text(report: dict) -> str:
    """Résumé court en français pour l'opérateur."""
    lines = [f"Verdict de la tranche : {report['verdict']}"]
    if report.get("reason"):
        lines.append(f"Raison : {report['reason']}")
    s = report.get("summary")
    if s:
        lines.append(f"Ordres simulés : {s['orders']} ; reçus calculés : {s['computed']}")
        for k, v in s["by_status"].items():
            lines.append(f"  {k} : {v}")
        for k, v in s["indeterminate_reasons"].items():
            lines.append(f"  indéterminé car {k} : {v}")
        lines.append(f"Ordres tombés sur une liquidité déjà prise par un autre ordre simulé : "
                     f"{s['orders_that_met_liquidity_already_taken']}")
        t = s["total_cost_bp_vs_mid"]
        lines.append(f"Coût total vs milieu (glissement + frais), en points de base : "
                     f"médiane {t['median']}, p90 {t['p90']}, max {t['max']}")
    p = report["parameters"]
    lines.append(f"Paramètres : latence {p['latency_ms']} ms, frais {p['fee_rate']}, carnet visible "
                 f"{p['depth_visible']} niveaux")
    return "\n".join(lines)


def dumps(report: dict) -> bytes:
    return json.dumps(report, ensure_ascii=False, sort_keys=True, indent=1).encode()
