"""Deterministic text reports of one slice, one per MEO observer (cat.meo.expert-publication/0.2).

No LLM, no score. The producer of each publication is the observer that measured it (kind OBSERVER,
B02 §6 "tâches spécialisées"); this module is only the central reporter that formats them. There is
no Expert Agent: format 0.1 wrongly labelled the A02 report EXPERT_AGENT (operator remark 2026-12-06).
Every number is copied from the MEO-03 reading or from ``observers`` (exact decimal texts). Windows
before or overlapping the subscription (the 50-trade snapshot, already seen by the previous slice)
are left out so that two slices never count the same trades.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from . import observers as ob

SCHEMA = "cat.meo.expert-publication/0.2"
REPORTER = "meo-btc-rapporteur-deterministe/2"


def producer(observer: str) -> dict:
    m = ob.METHODS[observer]
    return {"kind": "OBSERVER", "id": f"{observer} {m['name']}", "method": f"{m['id']} v{m['version']}",
            "family": m["family"], "reporter": REPORTER}
MARKET = {"venue": "Kraken", "market_type": "Spot", "instrument_id": "BTC/USDT"}
OWN_LIMITS = (
    "Tranche scellée de 15 minutes lue après sa fermeture : donnée HISTORICAL, jamais LIVE.",
    "Trades seulement : le carnet d'ordres n'est pas capturé par cette chaîne.",
    "Les fenêtres d'avant l'abonnement (snapshot de 50 trades) sont exclues pour ne pas compter "
    "deux fois les mêmes trades entre deux tranches.",
    "Les trous entre deux tranches (reconnexion) ne sont pas comblés.",
    "Heures de fenêtre sur l'axe natif Kraken (non attesté UTC) ; l'heure de publication est "
    "l'horloge de l'hôte de collecte.",
)
A01_LIMITS = (
    "Structure : description exacte des prix observés, sans détecteur de rupture, de tendance ni de figure.",
    "La variation depuis la fenêtre précédente n'est donnée qu'entre deux fenêtres couvertes de la même tranche.",
)
A04_LIMITS = (
    "Activité : comptes sur la grille fixe d'une minute du moteur source, sans seuil ni accélération.",
    "Aucune comparaison avec d'autres tranches ou d'autres jours.",
)
ALIGNMENT = {"ALIGNED": "prix et flux dans le même sens", "DIVERGENT": "prix et flux en sens opposés"}


def canonical(doc) -> bytes:
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def iso(ns) -> str:
    sec, frac = divmod(int(ns), 1_000_000_000)
    return datetime.fromtimestamp(sec, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") + \
        (f".{frac // 1_000_000:03d}Z" if frac else "Z")


def hhmm(ns) -> str:
    return datetime.fromtimestamp(int(ns) // 1_000_000_000, timezone.utc).strftime("%H:%M")


def signed(text) -> str:
    return text if text.startswith("-") or text.strip("0.") == "" else "+" + text


def _window_line(w) -> str:
    span = f"{hhmm(w['start_ns'])}–{hhmm(w['end_ns'])}"
    if w["status"] != "COVERED":
        return f"{span} : fenêtre non couverte ({w['status']}), aucune valeur."
    parts = [f"{span} : {w['trade_count']} trades", f"volume {w['volume_base']} BTC "
             f"(achats agresseurs {w['buy_volume']}, ventes agresseuses {w['sell_volume']}"
             + (f", côté inconnu {w['unknown_volume']}" if w.get("unknown_volume") not in (None, "0") else "") + ")"]
    if w.get("price_first") is not None:
        parts.append(f"prix {w['price_first']} → {w['price_last']} ({signed(w['price_change'])})")
    if w.get("delta") is not None:
        parts.append(f"delta {signed(w['delta'])} BTC ({w.get('delta_status')})")
    parts.append(ALIGNMENT.get(w["alignment"], f"alignement inconnu ({w.get('alignment_reason')})"))
    return ", ".join(parts) + "."


def _span(row) -> str:
    return f"{hhmm(row['start_ns'])}–{hhmm(row['end_ns'])}"


def _structure_line(row) -> str:
    if row["open"] is None:
        return f"{_span(row)} : aucune valeur ({row['reason']})."
    line = (f"{_span(row)} : ouverture {row['open']}, plus haut {row['high']}, plus bas {row['low']}, "
            f"clôture {row['close']} (variation {signed(row['change'])}, amplitude {row['range']})")
    if row["change_from_previous_close"] is not None:
        line += f", {signed(row['change_from_previous_close'])} depuis la clôture de la fenêtre précédente"
    return line + "."


def _activity_line(row) -> str:
    if row["trade_count"] is None:
        return f"{_span(row)} : aucune valeur ({row['reason']})."
    if row["trades_per_minute"] is None:
        return (f"{_span(row)} : {row['trade_count']} trades, volume {row['volume_base']} BTC ; "
                f"détail par minute indisponible ({row['reason']}).")
    return (f"{_span(row)} : {row['trade_count']} trades, volume {row['volume_base']} BTC, "
            f"trades par minute {' / '.join(str(n) for n in row['trades_per_minute'])} "
            f"(moyenne {row['mean_trades_per_minute']}, minute la plus active {row['busiest_minute_trades']}, "
            f"minutes sans trade {row['minutes_without_trade']}).")


def _quality_body(q, slice_id, head) -> str:
    cap = q["capture"]
    lines = [(f"{head}Qualité de la tranche BTC/USDT Kraken Spot {slice_id}. Capture {cap.get('status')}, "
              f"arrêt {cap.get('stop_code') or 'aucun'}, {cap.get('frames')} trames.")]
    if q["state"] == "NOT_AVAILABLE":
        lines.append(f"Aucune lecture : {', '.join(q['reason_codes'])}. Aucune valeur de marché n'est publiée pour "
                     "cette période ; ce n'est pas une absence d'activité.")
        return "\n".join(lines)
    tc = q["trade_coverage"]
    lines.append(f"Continuité du transport : {q['transport_spans']} segment(s). Couverture des identifiants de trades : "
                 f"{tc.get('state')}, {tc.get('runs')} série(s), {tc.get('id_gaps_count')} trou(s), "
                 f"{tc.get('missing_ids_total')} identifiant(s) manquant(s), {tc.get('time_inversions')} inversion(s) "
                 f"de temps, {tc.get('ambiguous_spans')} zone(s) ambiguë(s).")
    led = q["ledger"]
    lines.append(f"Trades acceptés {led.get('accepted')}, doublons {led.get('duplicates')}, conflits "
                 f"{led.get('conflicts_count')}, comptés dans les barres {led.get('counted_in_bars')}.")
    lines.append("Fenêtres : " + ", ".join(f"{k} {v}" for k, v in q["window_statuses"].items())
                 + " ; écartées : " + ", ".join(f"{k} {v}" for k, v in q["window_exclusions"].items()) + ".")
    sides = [f"{hhmm(s['start_ns'])} {s['known_count']}/{s['total_count']}" for s in q["side_coverage"]
             if s["total_count"] is not None]
    if sides:
        lines.append("Côté agresseur connu (trades) : " + ", ".join(sides) + ".")
    lines.append(f"État : {q['state']} ({', '.join(q['reason_codes'])}). Admission : {q['admission']}. "
                 f"Base de temps {q['time_basis']}.")
    return "\n".join(lines)


def _pub(observer, slice_id, published_ns, nature, refs, limits, body, period=None) -> dict:
    pub = {"schema_version": SCHEMA, "report_id": f"MEO-BTC-{slice_id}-{observer}", "producer": producer(observer),
           "market": dict(MARKET), "published_at": iso(published_ns - published_ns % 1_000_000_000), "nature": nature,
           "slice_id": slice_id, "content": {"media_type": "text/plain", "body": body},
           "references": list(refs), "limitations": list(limits)}
    if period:
        pub["analysis_period"] = period
    return pub


def build(*, slice_id: str, published_ns: int, synthetic: bool, capture: dict, reading: dict | None,
          memory: dict | None, failure: str | None, report: dict | None = None) -> list[dict]:
    """Publications of one slice: A06 always; A02, A01 and A04 when the slice was read.

    ``capture`` = sealed manifest facts; ``report`` = verified replay report; ``failure`` = reason when
    nothing was read."""
    nature = "FICTIVE" if synthetic else "REAL"
    head = "Rapport fictif. " if synthetic else ""
    refs = [(f"Tranche {slice_id} · capture {capture.get('status')} · arrêt {capture.get('stop_code') or 'aucun'}"
             f" · {capture.get('frames')} trames")]
    for key in ("manifest_sha256", "events_sha256", "frames_sha256", "code_digest"):
        if capture.get(key):
            refs.append(f"{key} {capture[key]}")
    if failure is not None or reading is None or report is None:
        q = ob.quality(None, None, capture, failure or "LECTURE_ABSENTE")
        return [_pub("A06", slice_id, published_ns, nature, refs, OWN_LIMITS, _quality_body(q, slice_id, head))]
    refs.append(f"lecture {reading.get('schema')} sha256 {memory.get('reading_sha256') if memory else '?'}")
    if memory:
        refs.append(f"mémoire MEO-04 {memory.get('result')} · import {memory.get('import_sha256')}"
                    f" · séquence {memory.get('knowledge_seq')}")
    limits = list(reading.get("limits") or []) + list(OWN_LIMITS)
    windows = reading["windows"]
    live = [w for w in windows if w.get("exclusion_reason") is None]
    covered = [w for w in live if w["status"] == "COVERED"]
    period = {"start_at": iso(live[0]["start_ns"]), "end_at": iso(live[-1]["end_ns"])} if live else None

    lines = [(f"{head}Flux · tranche BTC/USDT Kraken Spot {slice_id}. Fenêtres de 5 minutes après abonnement : "
              f"{len(live)} (dont {len(covered)} couvertes).")]
    lines += [_window_line(w) for w in live]
    first = reading.get("first_desalignment")
    if first:
        lines.append(f"Premier désalignement observé : fenêtre {hhmm(first['start_ns'])} "
                     "(ce n'est pas l'instant où il s'est formé).")
    q = reading.get("quality") or {}
    lines.append(f"Qualité : {q.get('state')} ({', '.join(q.get('reason_codes') or [])}). "
                 f"Admission : {(reading.get('admission') or {}).get('instrument_admission')}. "
                 f"Règle {reading['rule']['id']} v{reading['rule']['version']}, base de temps {reading.get('time_basis')}.")
    pubs = [_pub("A02", slice_id, published_ns, nature, refs, limits, "\n".join(lines), period)]

    st = ob.structure(report, reading)
    pubs.append(_pub("A01", slice_id, published_ns, nature, refs, limits + list(A01_LIMITS),
                     f"{head}Prix et structure · tranche {slice_id} (méthode STRUCT-OHLC-1 v1, PROBATION).\n"
                     + "\n".join(_structure_line(r) for r in st["windows"]) if st["windows"] else
                     f"{head}Prix et structure · tranche {slice_id} : aucune fenêtre après abonnement.", period))
    act = ob.activity(report, reading)
    pubs.append(_pub("A04", slice_id, published_ns, nature, refs, limits + list(A04_LIMITS),
                     f"{head}Activité · tranche {slice_id} (méthode ACT-GRID-1M-1 v1, PROBATION).\n"
                     + "\n".join(_activity_line(r) for r in act["windows"]) if act["windows"] else
                     f"{head}Activité · tranche {slice_id} : aucune fenêtre après abonnement.", period))
    qual = ob.quality(report, reading, capture, None)
    pubs.append(_pub("A06", slice_id, published_ns, nature, refs, limits, _quality_body(qual, slice_id, head), period))
    return pubs
