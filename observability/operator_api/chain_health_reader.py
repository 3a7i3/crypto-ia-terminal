"""STAB-1 : santé de la chaîne MEO → Pilote, maillon par maillon (GET /api/operator/v1/chain-health).

Lecture seule de ce que chaque producteur publie déjà ; aucun producteur n'est contacté, aucune
donnée de marché n'est recalculée. Chaque maillon reçoit un état explicite :
  OK      — le producteur a publié dans son délai normal ;
  LATE    — publication en retard ou état dégradé annoncé par le producteur lui-même ;
  DOWN    — publication absente depuis trop longtemps, illisible ou dernier passage en échec ;
  UNKNOWN — maillon non configuré ou pas encore installé (UNKNOWN ≠ OK, UNKNOWN ≠ 0).
Aucune santé globale n'est déduite : la page affiche chaque maillon.

La mesure de stabilité reprend les valeurs déjà calculées par leur autorité : drawdown du ledger
PAPER (pilote-state.json) et passages du tick (pilote-health.json, observability.pilote_health).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from observability import pilote_health
from observability.event_center_contract import utc_seconds

SCHEMA = "cat.operator.chain-health/1"
MAX_BYTES = 4_000_000


def _paths():
    env = os.getenv
    return {
        "overview": Path(env("CHAIN_MEO_OVERVIEW_PATH", "/var/lib/cat-meo-overview/overview.json")),
        "states": Path(env("CHAIN_MEO_STATES_INDEX", "/var/lib/cat-meo-overview/states/index.json")),
        "pilote_state": Path(env("CHAIN_PILOTE_STATE_PATH", "/var/lib/cat-mdl-paper/pilote-state.json")),
        "pilote_health": Path(env("CHAIN_PILOTE_HEALTH_PATH", "/var/lib/cat-mdl-paper/pilote-health.json")),
    }


def _json(path: Path):
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("size")
    return json.loads(data)


def _link(key, label, status, detail, observed_at=None, age_s=None):
    return {"key": key, "label": label, "status": status, "detail": detail,
            "observed_at": observed_at, "age_s": None if age_s is None else max(0, int(age_s))}


def _by_age(age, ok_s, late_s):
    return "OK" if age <= ok_s else "LATE" if age <= late_s else "DOWN"


def _iso(seconds: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def meo_btc_link(reader, now):
    res = reader.read()
    if not res.ok:
        status = "UNKNOWN" if res.error_code.endswith("NOT_CONFIGURED") else "DOWN"
        return _link("meo_btc", "MEO BTC · tranches scellées", status, res.error_code)
    at = utc_seconds(res.snapshot.get("generated_at"))
    if at is None:
        return _link("meo_btc", "MEO BTC · tranches scellées", "DOWN", "date de publication illisible")
    age = now - at
    return _link("meo_btc", "MEO BTC · tranches scellées", _by_age(age, 20 * 60, 60 * 60),
                 f"{len(res.snapshot.get('originals') or [])} publications", _iso(at), age)


def meo_live_link(reader, now):
    res = reader.read()
    if not res.ok:
        status = "UNKNOWN" if res.error_code.endswith("NOT_CONFIGURED") else "DOWN"
        return _link("meo_live", "MEO BTC · ruban en direct", status, res.error_code)
    doc = res.snapshot
    at = utc_seconds(doc.get("generated_at"))
    age = None if at is None else now - at
    if doc["state"] == "RECEIVING":
        return _link("meo_live", "MEO BTC · ruban en direct", "OK", "réception en cours", doc["generated_at"], age)
    return _link("meo_live", "MEO BTC · ruban en direct", "LATE", f"interrompu : {doc['state_reason']}",
                 doc["generated_at"], age)


def overview_link(path: Path, now):
    label = "MEO multi-exchange · Kraken × MEXC"
    try:
        doc = _json(path)
        if doc.get("schema") != "meo-spot-overview/1":
            raise ValueError("schema")
        at = doc["received_ms"] / 1000
    except FileNotFoundError:
        return _link("meo_overview", label, "DOWN", "aucune publication")
    except (OSError, ValueError, KeyError, TypeError):
        return _link("meo_overview", label, "DOWN", "publication illisible")
    age = now - at
    return _link("meo_overview", label, _by_age(age, 90, 10 * 60), "vue spot comparée", _iso(at), age)


def states_link(path: Path, now):
    label = "MEO · états de marché scellés (5 min)"
    try:
        doc = _json(path)
        entries = doc["entries"]
        if doc.get("schema") != "meo-market-states-index/1" or not entries:
            raise ValueError("index")
        at = max(e["bucket_start_ms"] for e in entries) / 1000 + 300
    except FileNotFoundError:
        return _link("meo_states", label, "DOWN", "aucun état scellé")
    except (OSError, ValueError, KeyError, TypeError):
        return _link("meo_states", label, "DOWN", "index illisible")
    age = now - at
    return _link("meo_states", label, _by_age(age, 10 * 60, 30 * 60), f"{len(entries)} états sur 24 h",
                 _iso(at), age)


def tick_link(health, now):
    label = "Pilote · tick horaire"
    if health is None:
        return _link("pilote_tick", label, "UNKNOWN", "constat de santé absent (timer pas encore installé)")
    run = health["last_run"]
    ended = utc_seconds(run["ended_at"])
    if run["status"] == "FAIL":
        return _link("pilote_tick", label, "DOWN",
                     f"dernier passage en échec à l'étape {run['step']} (code {run['exit_code']})",
                     run["ended_at"], now - ended)
    age = now - utc_seconds(health["last_ok_at"])
    pairs = "" if run["pairs_ok"] is None else f" · {run['pairs_ok']} paires"
    return _link("pilote_tick", label, _by_age(age, 75 * 60, 135 * 60), f"dernier passage réussi{pairs}",
                 health["last_ok_at"], age)


def state_link(state, error, now):
    label = "Pilote · état PAPER publié"
    if state is None:
        return _link("pilote_state", label, "DOWN", error)
    at = state.get("written_ms")
    if type(at) is not int:
        return _link("pilote_state", label, "DOWN", "date d'écriture illisible")
    age = now - at / 1000
    return _link("pilote_state", label, _by_age(age, 75 * 60, 135 * 60),
                 f"{state.get('paper_epoch_id', '?')} · MEO {state.get('meo_status', '?')}", _iso(at / 1000), age)


def disks_link(hosts_doc, error):
    label = "VM · disques et mesures"
    if hosts_doc is None:
        return _link("disks", label, "UNKNOWN", error)
    alerts = [f"{h['host']} {f['mount']}" for h in hosts_doc["hosts"] if h["snapshot"]
              for f in h["snapshot"]["filesystems"] if f["usage_alert"]]
    unseen = [f"{h['host']} {h['status']}" for h in hosts_doc["hosts"] if h["status"] != "FRESH"]
    if alerts or unseen:
        parts = []
        if alerts:
            parts.append("occupé ≥ 80 % : " + ", ".join(alerts))
        if unseen:
            parts.append("mesure : " + ", ".join(unseen))
        return _link("disks", label, "LATE", " · ".join(parts))
    return _link("disks", label, "OK", f"{len(hosts_doc['hosts'])} VM mesurées, aucune alerte")


def stability(state, health, now):
    cap = (state or {}).get("capital") or {}
    out = {"drawdown_pct": cap.get("drawdown_pct"), "max_drawdown_pct": cap.get("max_drawdown_pct"),
           "ticks_24h": None, "ticks_7d": None, "consecutive_failures": None, "last_failure": None}
    if health is None:
        return out
    for key, window in (("ticks_24h", 86_400), ("ticks_7d", 7 * 86_400)):
        runs = [r for r in health["history"] if now - utc_seconds(r["started_at"]) <= window]
        out[key] = {"ok": sum(r["status"] == "OK" for r in runs), "failed": sum(r["status"] == "FAIL" for r in runs)}
    out["consecutive_failures"] = health["consecutive_failures"]
    fail = next((r for r in reversed(health["history"]) if r["status"] == "FAIL"), None)
    if fail:
        out["last_failure"] = {"at": fail["ended_at"], "step": fail["step"], "exit_code": fail["exit_code"]}
    return out


def read_chain(publications_reader, live_reader, hosts_reader, *, now_fn=time.time):
    now = now_fn()
    p = _paths()
    health = pilote_health.load(p["pilote_health"])
    try:
        state, state_error = _json(p["pilote_state"]), None
        if state.get("schema") != "pilote-state/1":
            state, state_error = None, "schéma inattendu"
    except FileNotFoundError:
        state, state_error = None, "aucun état publié"
    except (OSError, ValueError):
        state, state_error = None, "état illisible"
    hosts_doc, hosts_error = hosts_reader()
    links = [
        meo_btc_link(publications_reader, now),
        meo_live_link(live_reader, now),
        overview_link(p["overview"], now),
        states_link(p["states"], now),
        tick_link(health, now),
        state_link(state, state_error, now),
        disks_link(hosts_doc, hosts_error),
    ]
    return {"schema": SCHEMA, "observed_at": _iso(now), "links": links, "stability": stability(state, health, now)}
