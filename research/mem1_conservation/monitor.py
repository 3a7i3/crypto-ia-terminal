"""Monitor role (a third place): decides from the store alone whether every expected day is conserved.

It never needs the producer: a missing receipt is enough. What producer or verifier declared is shown as their
declaration, never as a proven cause. Incidents survive between runs; one incident gives one alert and, once the
monitor itself has re-read the bytes, one recovery. Alerts are only appended to a local file (simulated channel).
"""
from __future__ import annotations

import json
from pathlib import Path

from observability.meo_observatory.archive import day_of, write_atomic
from research.ex_mkt_02_mem0 import vault as vlt
from research.mem1_conservation import day as d

RIGHTS = {"create": (), "read": ("",)}
REPLAY_OK = ("IDENTICAL", "CODE_CHANGED_SAME_RESULT")
VERIFIED, LOST, NO_RECEIPT, DEGRADED = "VERIFIED", "LOST", "NO_RECEIPT", "DEGRADED"

# reason -> (what Mathieu reads, what to do). Unlisted reasons fall back to the last line.
MEANING = {
    "PRODUCER_SILENT": ("aucun compte rendu de sauvegarde depuis le dernier créneau, export arrêté ou machine éteinte",
                        "Vérifier que le VPS tourne. Le rattrapage est automatique au retour, mais I1 ne garde "
                        "que sept jours."),
    "VERIFIER_SILENT": ("le vérificateur n'a pas tourné au dernier créneau", "Relancer le vérificateur."),
    "NOT_SEALED_YET": ("journée terminée mais pas encore scellée par I1",
                       "Vérifier qu'I1 écrit toujours : il scelle la veille à sa première minute du jour."),
    "AWAITING_PROOF": ("minutes conservées en attente, preuve de scellement absente",
                       "Retrouver le registre I1 (ledger.jsonl). Le lot en attente sera repris tout seul."),
    "PURGED_AT_SOURCE": ("journée purgée par I1 avant toute sauvegarde", "Aucune reprise possible : perte à consigner."),
    "ABSENT_CAUSE_UNKNOWN": ("aucun fichier pour cette journée à la source, cause inconnue",
                             "Chercher une copie. Rien n'est inventé pour combler ce jour."),
    "SOURCE_UNREADABLE": ("dossier I1 illisible", "Vérifier les droits et le disque de la machine source."),
    "BLOCKED_UNATTESTED_REVISION": ("le coffre détient déjà ces minutes sans leur preuve, il ne peut pas les réattester",
                                    "Décision nécessaire : l'historique du coffre ne se réécrit pas."),
    "CONFLICT": ("deux contenus différents pour cette journée, les deux sont gardés",
                 "Comparer les deux lots et décider lequel fait foi."),
    "LOT_CORRUPT": ("copie altérée, rejetée", "Une nouvelle copie part automatiquement tant que la source existe."),
    "BUNDLE_CORRUPT": ("copie altérée après le reçu", "Une nouvelle copie part automatiquement tant que la source existe."),
    "OBJECT_CORRUPT": ("un objet du coffre est altéré", "Restaurer le coffre depuis l'autre copie."),
    "RECEIPT_DAMAGED": ("reçu illisible ou altéré", "Examiner le reçu ; les minutes sont toujours dans le lot."),
    "LEDGER_INCOMPATIBLE": ("le registre I1 ne prolonge pas celui du coffre", "Examiner le registre avant toute reprise."),
    "SEALED_NOT_UNIQUE": ("plusieurs scellements pour la même journée", "Examiner le registre I1."),
    "REDEPOSIT_EXHAUSTED": ("trois copies altérées de suite", "Contrôler le transfert et le stockage."),
}
OTHER = ("pas encore de reçu, cause non établie", "La reprise est automatique au prochain passage de l'export.")


def check(store, state_dir, *, start, now_ms):
    store, state_dir = store.role(**RIGHTS), Path(state_dir)
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    said = {r: d.latest_state(store, f"status/{r}/") for r in ("producer", "verifier")}
    today = vlt.day_start_ms(day_of(now_ms))
    silent = [r for r in said if (said[r] or {"at_ms": 0})["at_ms"] < today]
    days = [_day(store, day, said, silent) for day in d.expected_days(start, now_ms)]
    replays = [x for x in (d.load_signed(store, n)[0] for n in store.list("replays/result-")) if x]
    vault = (said["verifier"] or {}).get("vault")
    open_now = {f"DAY/{x['day']}": x["reason"] for x in days if x["status"] in (NO_RECEIPT, DEGRADED, "CONFLICT")}
    open_now.update({f"LOSS/{x['day']}": x["reason"] for x in days if x["status"] == LOST})
    open_now.update({f"SILENCE/{r}": r.upper() + "_SILENT" for r in silent})
    if vault and not vault["ok"]:
        open_now["VAULT"] = "OBJECT_CORRUPT"
    if replays and replays[-1]["status"] not in REPLAY_OK:
        open_now["REPLAY"] = replays[-1]["status"]
    doc = {"schema": "cat-mem1-monitor/1", "at_ms": now_ms, "start": start, "days": days,
           "unresolved": [x["day"] for x in days if x["status"] != VERIFIED],
           "last_verified_day": max((x["day"] for x in days if x["status"] == VERIFIED), default=None),
           "minutes": {"recorded": sum(x["recorded"] or 0 for x in days), "expected": d.MINUTES_PER_DAY * len(days),
                       "unknown_days": sum(x["recorded"] is None for x in days)},
           "last_seen": {r: (said[r] or {}).get("at_ms") for r in said}, "silent": silent, "vault": vault,
           "last_replay": replays[-1] if replays else None}
    verified = {x["day"] for x in days if x["status"] == VERIFIED}
    doc["incidents"] = _incidents(state_dir, open_now, verified, now_ms)
    doc["all_conserved"] = bool(days) and not doc["incidents"]
    write_atomic(state_dir / "state.json", vlt.canonical(doc))
    return doc


def _day(store, day, said, silent):
    out = {"day": day, "status": NO_RECEIPT, "reason": "CAUSE_UNKNOWN", "declared_by": None, "detail": None,
           "recorded": None, "coverage": None, "receipt": None, "waiting": bool(store.list(f"waiting/{day}/")),
           "report": store.read(f"report-receipts/{day}.json") is not None}
    lots = store.list(f"lots/{day}/")
    receipt, damaged = d.load_signed(store, f"receipts/{day}.json")
    if receipt:
        out.update(receipt={k: receipt[k] for k in ("gz_sha256", "raw_sha256", "verified_at_ms", "gz_bytes")},
                   coverage=receipt["coverage"], recorded=receipt["coverage"]["recorded"])
    if len({n.split("/")[2][:64] for n in lots}) > 1:
        return dict(out, status="CONFLICT", reason="CONFLICT")
    if damaged:
        return dict(out, status=DEGRADED, reason="RECEIPT_DAMAGED")
    if receipt:
        reason = _reread(store, receipt, lots)
        return dict(out, status=DEGRADED if reason else VERIFIED, reason=reason)
    for role in ("verifier", "producer"):
        line = next((x for x in (said[role] or {}).get("days", []) if x["day"] == day), None)
        # a declaration made before the silence says nothing about the present
        if line and (role not in silent or line["state"] == "PURGED_AT_SOURCE") and line["state"] not in ("NO_LOT", "DEPOSITED", "ALREADY_DEPOSITED", "RECEIPTED"):
            reason = line["state"] if line["state"] != "REFUSED" else (line["detail"] or "").split(":")[0]
            out.update(reason=reason, declared_by=role, detail=line["detail"])
            break
    if out["reason"] == "PURGED_AT_SOURCE" and not lots and not out["waiting"]:
        out["status"] = LOST
    return out


def _reread(store, receipt, lots):
    """None if one intact lot and the mirrored vault object still carry the receipted bytes; else a reason."""
    sha = receipt["gz_sha256"]
    kept = store.read(f"mirror/objects/{sha[:2]}/{sha}")
    if kept is None or vlt.sha256(kept) != sha:
        return "OBJECT_CORRUPT"
    for name in lots:
        data = store.read(name)
        if name == receipt["lot"]["name"]:
            if vlt.sha256(data) == receipt["lot"]["sha256"]:
                return None
            continue
        try:                                       # a repair copy, made by the producer after a rejection
            if vlt.sha256(d.open_lot(data, receipt["nature"])[f"minutes/{receipt['day']}.jsonl.gz"]) == sha:
                return None
        except (vlt.Refusal, KeyError):
            continue
    return "BUNDLE_CORRUPT"


def _incidents(state_dir, open_now, verified, now_ms):
    """Open and close incidents, one notification each. The notification is saved with the state before it is sent:
    after a crash it is sent at the next run, and its id prevents a second one."""
    path, log = state_dir / "incidents.json", state_dir / "alerts.jsonl"
    saved = json.loads(path.read_bytes()) if path.exists() else {"open": {}, "outbox": []}
    book = saved["open"]
    _send(log, saved["outbox"])
    for key in set(book) - set(open_now):          # a day leaves the list only once verified, never by omission
        kind, _, what = key.partition("/")
        if kind in ("DAY", "LOSS") and what not in verified and not {f"DAY/{what}", f"LOSS/{what}"} & set(open_now):
            open_now[key] = book[key]["reason"]
    gone = {k for k in set(book) - set(open_now) if k.partition("/")[0] not in ("DAY", "LOSS")
            or k.partition("/")[2] in verified}
    outbox = []
    for kind, keys in (("ALERT", sorted(set(open_now) - set(book))), ("RECOVERY", sorted(gone))):
        if keys:
            reasons = {k: open_now.get(k) or book[k]["reason"] for k in keys}
            others = sorted(set(open_now) - set(keys))
            note = {"at_ms": now_ms, "kind": kind, "incidents": reasons, "still_open": others,
                    "text": message(kind, reasons, others)}
            outbox.append(dict(note, id=vlt.sha256(vlt.canonical(note))))
    book = {k: {"since_ms": book.get(k, {}).get("since_ms", now_ms), "reason": r} for k, r in open_now.items()}
    write_atomic(path, vlt.canonical({"open": book, "outbox": outbox}))
    _send(log, outbox)
    return book


def _send(log, notes):
    sent = {json.loads(x)["id"] for x in log.read_bytes().splitlines()} if log.exists() else set()
    with open(log, "ab") as f:
        for note in notes:
            if note["id"] not in sent:
                f.write(vlt.canonical(note) + b"\n")


def meaning(reason):
    return MEANING.get(reason, OTHER)


def fr(day):
    return f"{day[6:]}/{day[4:6]}/{day[:4]}"


def label(key):
    kind, _, what = key.partition("/")
    return {"DAY": f"Journée du {fr(what)}" if what else "", "LOSS": f"PERTE de la journée du {fr(what)}" if what else "",
            "SILENCE": {"producer": "Machine source", "verifier": "Vérificateur"}.get(what, what),
            "VAULT": "Coffre", "REPLAY": "Restauration"}[kind]


def message(kind, reasons, others):
    if kind == "ALERT":
        lines = ["CAT · conservation : action à prévoir"] + [f"• {label(k)} : {meaning(r)[0]}." for k, r in reasons.items()]
        lines += ["À faire : " + x for x in dict.fromkeys(meaning(r)[1] for r in reasons.values())]
    else:
        lines = ["CAT · conservation : rétabli et vérifié"] + [
            f"• {label(k)} : " + ("sauvegardée, octets relus." if k.startswith("DAY/") else "de nouveau en ordre.") for k in reasons]
    if others:
        lines.append("Toujours ouvert : " + ", ".join(label(k) for k in sorted(others)) + ".")
    return "\n".join(lines)
