"""Deterministic text reports of one slice, one per MEO observer (cat.meo.expert-publication/0.2).

No LLM, no score. The producer of each publication is the observer that measured it (kind OBSERVER,
B02 §6 "tâches spécialisées"); this module is only the central reporter that formats them. There is
no Expert Agent: format 0.1 wrongly labelled the A02 report EXPERT_AGENT (operator remark 2026-12-06).
Every number is copied from the MEO-03 reading or from ``observers`` (exact decimal texts). Windows
before or overlapping the subscription (the 50-trade snapshot, already seen by the previous slice)
are left out so that two slices never count the same trades.

Each publication also carries ``facts`` (É5 V4): a small machine-readable copy of what its text says
about coverage and unknowns (and, for A06, the capture and quality states), so that a reader such as
the Expert Agent never parses French text. ``facts`` holds no market value. Optional in 0.2: the
publications made before it simply have none.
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
    "A01, A02, A04, A05 et A06 ne lisent que les trades ; le carnet d'ordres n'est lu que par A03, depuis sa "
    "propre capture.",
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
A05_LIMITS = (
    "Volatilité : variance réalisée de rendements simples entre deux minutes observées adjacentes, sans "
    "remplissage ; ni logarithme, ni racine carrée, ni annualisation, ni seuil (B02 §4.4 : la volatilité en "
    "rendements log reste UNKNOWN tant que la série n'est pas qualifiée).",
    "Rendements exacts, arrondis une seule fois à 12 décimales à la publication (ROUND_HALF_EVEN).",
    "Aucune comparaison avec d'autres tranches ou d'autres jours.",
)
A03_LIMITS = (
    "Liquidité : carnet Kraken top 10 relu toutes les 10 s sur l'axe de réception de l'hôte (UTC), CRC32 vérifié "
    "à chaque message. Un échantillon sans carnet synchronisé, sans signe de vie depuis plus de 2 s (politique de "
    "silence héritée de CH1, non normative), à un seul côté ou croisé reste inconnu, jamais rempli.",
    "Le CRC prouve l'égalité du top 10 après un message, pas l'absence d'un message perdu ni ce qui est sous le top 10.",
    "Bornes de fenêtre sur l'axe natif des trades, échantillons sur l'axe de réception : l'écart est borné par le "
    "contrôle d'horloge de la capture (2 s).",
    "Déséquilibre sur la somme des 10 niveaux ; mid pondéré sur les meilleures tailles. Valeurs exactes arrondies "
    "une seule fois à 12 décimales. Aucun seuil, aucun signal, aucune comparaison avec d'autres tranches.",
)
A07_LIMITS = (
    "Flux comparé : rang de chaque valeur parmi les fenêtres gardées des 24 h et 7 jours précédents enregistrées par "
    "ce collecteur (même paire, même plateforme). Rang = part des fenêtres en dessous, plus la moitié des égales.",
    "Aucun seuil, aucun signal, aucune étiquette « inhabituel » : un rang élevé ou bas n'énonce aucune cause.",
    "Moins de 36 fenêtres comparables : rang inconnu (HISTORY_TOO_SHORT), jamais un rang partiel.",
    "Les trous entre tranches et les fenêtres non gardées ne sont pas dans la population ; la population est "
    "donnée à côté de chaque rang. Heures sur l'axe natif Kraken (non attesté UTC).",
)
RANK_LABELS = {"volume_base": "volume", "trade_count": "trades", "mean_trade_size": "taille moyenne",
               "delta": "delta", "close_depth_imbalance": "déséquilibre carnet", "spread_bps_median": "spread médian"}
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


def _volatility_line(row) -> str:
    if row["realized_variance"] is None:
        return f"{_span(row)} : aucune valeur ({row['reason']})."
    broken = f", {row['broken_pairs']} paire(s) de minutes sans rendement" if row["broken_pairs"] else ""
    return (f"{_span(row)} : {row['return_count']} rendement(s) d'une minute "
            f"({' / '.join(signed(r) for r in row['returns'])}), variance réalisée {row['realized_variance']}, "
            f"plus grand rendement absolu {row['max_abs_return']}{broken}.")


def _volatility_run_line(run) -> str:
    span = f"{hhmm(run['start_ns'])}–{hhmm(run['end_ns'])}"
    if run["realized_variance"] is None:
        return f"Sur {span} ({run['windows']} fenêtre(s) contiguës) : aucune valeur ({run['reason']})."
    return (f"Sur {span} ({run['windows']} fenêtre(s) contiguës) : {run['return_count']} rendement(s), "
            f"variance réalisée {run['realized_variance']}, plus grand rendement absolu {run['max_abs_return']}.")


def _liquidity_line(row) -> str:
    unknown = ", ".join(f"{k} {v}" for k, v in row["unknown_samples"].items())
    if row["samples_valid"] is None:
        return f"{_span(row)} : aucun carnet ({row['reason']}), aucune valeur."
    head = f"{_span(row)} : {row['samples_valid']}/{row['samples_expected']} échantillons valides"
    if row["spread_bps_median"] is None:
        return f"{head} ({unknown}), aucune valeur."
    line = (f"{head}, spread min {row['spread_bps_min']} / médian {row['spread_bps_median']} / "
            f"max {row['spread_bps_max']} pb")
    if row["close_mid"] is not None:
        line += (f" ; à la clôture : mid {row['close_mid']}, spread {row['close_spread_bps']} pb, profondeur top 10 "
                 f"achat {row['close_bid_depth']} BTC / vente {row['close_ask_depth']} BTC, déséquilibre "
                 f"{signed(row['close_depth_imbalance'])}, mid pondéré {row['close_weighted_mid']}")
    else:
        line += f" ; clôture inconnue ({row['close_reason']})"
    return line + (f" (inconnus : {unknown})." if unknown else ".")


def _rank_line(row) -> str:
    if row["reason"] is not None:
        return f"{_span(row)} : aucun rang ({row['reason']})."
    parts = []
    for metric, label in RANK_LABELS.items():
        r = row["ranks"][metric]
        a, b = r["24h"], r["7d"]
        if r["value"] is None:
            parts.append(f"{label} inconnu")
            continue
        txt = f"{label} {r['value']} : "
        txt += f"{a['rank_pct']} % sur 24 h (n={a['population']})" if a["rank_pct"] is not None \
            else f"24 h inconnu ({a['reason']}, n={a['population']})"
        txt += f", {b['rank_pct']} % sur 7 j (n={b['population']})" if b["rank_pct"] is not None \
            else f", 7 j inconnu ({b['reason']}, n={b['population']})"
        parts.append(txt)
    return f"{_span(row)} : " + " ; ".join(parts) + "."


def _facts(observer: str, rows: list, value_key: str | None) -> dict:
    """Coverage and unknowns of one observer, as its text says them. No market value."""
    reasons: dict = {}
    with_values = 0
    for row in rows:
        if value_key is not None and row.get(value_key) is not None:
            with_values += 1
        else:
            why = row.get("reason") or "WINDOW_NOT_COVERED"
            reasons[why] = reasons.get(why, 0) + 1
    m = ob.METHODS[observer]
    return {"observer": observer, "method": f"{m['id']} v{m['version']}", "windows": len(rows),
            "windows_with_values": with_values, "unknown_reasons": dict(sorted(reasons.items()))}


def _a07_facts(rows: list) -> dict:
    """A07 facts + ``latest``: ranks of the last kept window as the text says them, no market value (F3 card)."""
    facts = _facts("A07", rows, "known")
    last = rows[-1] if rows else None
    facts["latest"] = None if last is None else {
        "start_ns": str(last["start_ns"]), "end_ns": str(last["end_ns"]), "reason": last["reason"],
        "ranks": {m: {"24h": dict(r["24h"]), "7d": dict(r["7d"])} for m, r in last["ranks"].items()}}
    return facts


def _quality_facts(q) -> dict:
    cap = q["capture"]
    m = ob.METHODS["A06"]
    return {"observer": "A06", "method": f"{m['id']} v{m['version']}", "capture_status": cap.get("status"),
            "stop_code": cap.get("stop_code"), "frames": cap.get("frames"), "failure": q.get("failure"),
            "quality_state": q.get("state"), "quality_reason_codes": list(q.get("reason_codes") or [])}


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


def _pub(observer, slice_id, published_ns, nature, refs, limits, body, period=None, facts=None) -> dict:
    pub = {"schema_version": SCHEMA, "report_id": f"MEO-BTC-{slice_id}-{observer}", "producer": producer(observer),
           "market": dict(MARKET), "published_at": iso(published_ns - published_ns % 1_000_000_000), "nature": nature,
           "slice_id": slice_id, "content": {"media_type": "text/plain", "body": body},
           "references": list(refs), "limitations": list(limits)}
    if facts is not None:
        pub["facts"] = facts
    if period:
        pub["analysis_period"] = period
    return pub


def build(*, slice_id: str, published_ns: int, synthetic: bool, capture: dict, reading: dict | None,
          memory: dict | None, failure: str | None, report: dict | None = None,
          book: dict | None = None, history: list | None = None) -> list[dict]:
    """Publications of one slice: A06 always; A02, A01, A03, A04, A05 and A07 when the slice was read.

    ``capture`` = sealed manifest facts; ``report`` = verified replay report; ``failure`` = reason when
    nothing was read; ``book`` = {"capture": ledger facts, "samples": {t_ns: sample} | None,
    "reason": why no sample} (None: no book capture for this slice); ``history`` = the
    ``observers.flow_rows`` of earlier slices (A07; None or empty: every rank says HISTORY_TOO_SHORT)."""
    nature = "FICTIVE" if synthetic else "REAL"
    head = "Rapport fictif. " if synthetic else ""
    refs = [(f"Tranche {slice_id} · capture {capture.get('status')} · arrêt {capture.get('stop_code') or 'aucun'}"
             f" · {capture.get('frames')} trames")]
    for key in ("manifest_sha256", "events_sha256", "frames_sha256", "code_digest"):
        if capture.get(key):
            refs.append(f"{key} {capture[key]}")
    if failure is not None or reading is None or report is None:
        q = ob.quality(None, None, capture, failure or "LECTURE_ABSENTE")
        return [_pub("A06", slice_id, published_ns, nature, refs, OWN_LIMITS, _quality_body(q, slice_id, head),
                     facts=_quality_facts(q))]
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
    a02_rows = [{"value": True if w["status"] == "COVERED" else None,
                 "reason": None if w["status"] == "COVERED" else "WINDOW_NOT_COVERED"} for w in live]
    pubs = [_pub("A02", slice_id, published_ns, nature, refs, limits, "\n".join(lines), period,
                 facts=_facts("A02", a02_rows, "value"))]

    st = ob.structure(report, reading)
    pubs.append(_pub("A01", slice_id, published_ns, nature, refs, limits + list(A01_LIMITS),
                     f"{head}Prix et structure · tranche {slice_id} (méthode STRUCT-OHLC-1 v1, PROBATION).\n"
                     + "\n".join(_structure_line(r) for r in st["windows"]) if st["windows"] else
                     f"{head}Prix et structure · tranche {slice_id} : aucune fenêtre après abonnement.", period,
                     facts=_facts("A01", st["windows"], "close")))
    bk = book or {}
    liq = ob.liquidity_of(report, reading, book)
    bcap = bk.get("capture") or {}
    book_refs = list(refs) + ([f"Carnet · capture {bcap.get('status')} · arrêt {bcap.get('stop_code') or 'aucun'}"
                               f" · {bcap.get('frames')} trames · resynchronisations {bcap.get('resyncs')}"]
                              if bcap else ["Carnet non capturé pour cette tranche"])
    for key in ("manifest_sha256", "events_sha256", "frames_sha256", "code_digest"):
        if bcap.get(key):
            book_refs.append(f"carnet {key} {bcap[key]}")
    pubs.append(_pub("A03", slice_id, published_ns, nature, book_refs, limits + list(A03_LIMITS),
                     f"{head}Liquidité · tranche {slice_id} (méthode LIQ-BBO-10S-1 v1, PROBATION).\n"
                     + "\n".join(_liquidity_line(r) for r in liq["windows"]) if liq["windows"] else
                     f"{head}Liquidité · tranche {slice_id} : aucune fenêtre après abonnement.", period,
                     facts=_facts("A03", liq["windows"], "spread_bps_median")))
    act = ob.activity(report, reading)
    pubs.append(_pub("A04", slice_id, published_ns, nature, refs, limits + list(A04_LIMITS),
                     f"{head}Activité · tranche {slice_id} (méthode ACT-GRID-1M-1 v1, PROBATION).\n"
                     + "\n".join(_activity_line(r) for r in act["windows"]) if act["windows"] else
                     f"{head}Activité · tranche {slice_id} : aucune fenêtre après abonnement.", period,
                     facts=_facts("A04", act["windows"], "trades_per_minute")))
    vol = ob.volatility(report, reading)
    pubs.append(_pub("A05", slice_id, published_ns, nature, refs, limits + list(A05_LIMITS),
                     f"{head}Volatilité · tranche {slice_id} (méthode VOL-RV-1M-1 v1, PROBATION).\n"
                     + "\n".join([_volatility_line(r) for r in vol["windows"]]
                                 + [_volatility_run_line(r) for r in vol["runs"] if r["windows"] > 1])
                     if vol["windows"] else
                     f"{head}Volatilité · tranche {slice_id} : aucune fenêtre après abonnement.", period,
                     facts=_facts("A05", vol["windows"], "realized_variance")))
    rank = ob.flow_rank(ob.flow_rows(reading, liq), history or [])
    pubs.append(_pub("A07", slice_id, published_ns, nature, book_refs, limits + list(A07_LIMITS),
                     f"{head}Flux comparé · tranche {slice_id} (méthode FLOW-RANK-1 v1, PROBATION), "
                     "rang parmi les fenêtres des 24 h et 7 jours précédents.\n"
                     + "\n".join(_rank_line(r) for r in rank["windows"]) if rank["windows"] else
                     f"{head}Flux comparé · tranche {slice_id} : aucune fenêtre gardée.", period,
                     facts=_a07_facts(rank["windows"])))
    qual = ob.quality(report, reading, capture, None)
    pubs.append(_pub("A06", slice_id, published_ns, nature, refs, limits, _quality_body(qual, slice_id, head), period,
                     facts=_quality_facts(qual)))
    return pubs
