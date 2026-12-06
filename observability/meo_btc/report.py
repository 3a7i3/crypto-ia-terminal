"""Deterministic text report of one slice (cat.meo.expert-publication/0.1). No LLM, no score.

Every number is copied from the MEO-03 reading stored by the MEO-04 memory; this module only
formats. Windows before or overlapping the subscription (the 50-trade snapshot, already seen by
the previous slice) are left out so that two slices never count the same trades.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

SCHEMA = "cat.meo.expert-publication/0.1"
PRODUCER = {"kind": "EXPERT_AGENT", "id": "meo-btc-rapporteur-deterministe/1"}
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


def build(*, slice_id: str, published_ns: int, synthetic: bool, capture: dict, reading: dict | None,
          memory: dict | None, failure: str | None) -> dict:
    """One publication. ``capture`` = sealed manifest facts; ``failure`` = reason when nothing was read."""
    nature = "FICTIVE" if synthetic else "REAL"
    head = "Rapport fictif. " if synthetic else ""
    pub = {"schema_version": SCHEMA, "report_id": f"MEO-BTC-{slice_id}", "producer": dict(PRODUCER),
           "market": dict(MARKET), "published_at": iso(published_ns - published_ns % 1_000_000_000),
           "nature": nature}
    refs = [f"Tranche {slice_id} · capture {capture.get('status')} · arrêt {capture.get('stop_code') or 'aucun'}"
            f" · {capture.get('frames')} trames"]
    for key in ("manifest_sha256", "events_sha256", "frames_sha256", "code_digest"):
        if capture.get(key):
            refs.append(f"{key} {capture[key]}")
    if failure is not None or reading is None:
        pub["content"] = {"media_type": "text/plain", "body": (
            f"{head}Tranche BTC/USDT Kraken Spot {slice_id} sans lecture : {failure or 'LECTURE_ABSENTE'}. "
            "Aucune valeur de marché n'est publiée pour cette période ; ce n'est pas une absence d'activité.")}
        pub["references"], pub["limitations"] = refs, list(OWN_LIMITS)
        return pub
    windows = reading["windows"]
    live = [w for w in windows if w.get("exclusion_reason") is None]
    covered = [w for w in live if w["status"] == "COVERED"]
    lines = [f"{head}Tranche BTC/USDT Kraken Spot {slice_id}. Fenêtres de 5 minutes après abonnement : "
             f"{len(live)} (dont {len(covered)} couvertes)."]
    lines += [_window_line(w) for w in live]
    first = reading.get("first_desalignment")
    if first:
        lines.append(f"Premier désalignement observé : fenêtre {hhmm(first['start_ns'])} "
                     "(ce n'est pas l'instant où il s'est formé).")
    q = reading.get("quality") or {}
    lines.append(f"Qualité : {q.get('state')} ({', '.join(q.get('reason_codes') or [])}). "
                 f"Admission : {(reading.get('admission') or {}).get('instrument_admission')}. "
                 f"Règle {reading['rule']['id']} v{reading['rule']['version']}, base de temps {reading.get('time_basis')}.")
    pub["content"] = {"media_type": "text/plain", "body": "\n".join(lines)}
    if live:
        pub["analysis_period"] = {"start_at": iso(live[0]["start_ns"]), "end_at": iso(live[-1]["end_ns"])}
    refs.append(f"lecture {reading.get('schema')} sha256 {memory.get('reading_sha256') if memory else '?'}")
    if memory:
        refs.append(f"mémoire MEO-04 {memory.get('result')} · import {memory.get('import_sha256')}"
                    f" · séquence {memory.get('knowledge_seq')}")
    pub["references"] = refs
    pub["limitations"] = list(reading.get("limits") or []) + list(OWN_LIMITS)
    return pub
