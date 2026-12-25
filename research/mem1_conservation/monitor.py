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
REPORT_QUIET = ("REPORT_VERIFIED", "REPORT_ABSENT", "REPORT_VERSION_UNKNOWN", "RETRY")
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
    "LINK_LOST": ("un maillon du coffre distant a disparu, ce qui en dépend n'est plus restaurable",
                  "Relancer le vérificateur, qui recopie les maillons manquants s'il garde un coffre local, sinon les "
                  "remettre depuis une copie, puis relancer une restauration complète."),
    "LINK_ALTERED": ("un maillon du coffre distant est altéré",
                     "Remettre ce maillon depuis une copie saine, puis relancer une restauration complète."),
    "LINK_INCOMPLETE": ("un maillon du coffre distant est vide ou coupé, aucun nouveau reçu n'est possible",
                        "Ne rien effacer. Garder ce maillon comme preuve, puis décider comment le remettre depuis une "
                        "copie saine."),
    "MIRROR_INCOMPLETE": ("la copie distante contient un maillon vide ou coupé, le vérificateur n'y ajoute plus rien",
                          "Ne rien effacer. Garder ce maillon comme preuve, puis décider comment le remettre depuis une "
                          "copie saine."),
    "MIRROR_DIVERGENT": ("la copie distante diffère du coffre du vérificateur", "Comparer les deux coffres avant toute reprise."),
    "VAULT_BEHIND_RECEIPTS": ("le coffre du vérificateur a perdu un maillon déjà reçu, plus rien n'y est ajouté",
                              "Restaurer le coffre du vérificateur depuis une copie complète."),
    "HEAD_MISMATCH": ("la restauration ne retrouve pas le dernier dépôt",
                      "Réparer la copie distante, puis relancer une restauration complète."),
    "RESTORATION_DUE": ("copie distante réparée, restauration complète pas encore prouvée",
                        "Relancer une restauration complète."),
    "REPORT_MISMATCH": ("le rapport reçu ne correspond pas aux minutes scellées, il est gardé à part",
                        "Les minutes sont intactes. Refaire le rapport I1 de cette journée ; il sera repris tout seul."),
    "RECEIPT_DAMAGED": ("reçu illisible ou altéré", "Examiner le reçu ; les minutes sont toujours dans le lot."),
    "LEDGER_INCOMPATIBLE": ("le registre I1 ne prolonge pas celui du coffre", "Examiner le registre avant toute reprise."),
    "SEALED_NOT_UNIQUE": ("plusieurs scellements pour la même journée", "Examiner le registre I1."),
    "STORE_UNREACHABLE": ("le stockage distant n'a pas répondu ou a refusé l'accès, le dépôt n'est pas établi",
                          "La reprise est automatique ; si cela dure, vérifier l'identité et les droits du producteur."),
    "LEDGER_HALF_FULL": ("le registre I1 a dépassé la moitié de son plafond",
                         "Prévoir la mission I1 : une fois plein, plus aucune journée n'est scellée."),
    "LEDGER_FULL": ("le registre I1 est plein ou presque, les scellements s'arrêtent", "Agir sur I1 sans attendre."),
    "ARCHIVE_OBJECT_LOST": ("un objet d'un mois clos a disparu", "Le remettre depuis une copie ; le mois sera relu en entier."),
    "ARCHIVE_OBJECT_ALTERED": ("un objet d'un mois clos a changé", "Comparer avec une copie avant toute réparation."),
    "LATE_AFTER_CLOSE": ("un objet est arrivé après la clôture du mois, il n'est pas repris", "Décision nécessaire sur cette pièce."),
    "INVENTORY_LOST": ("l'inventaire d'un mois clos a disparu ou changé", "Le remettre depuis une copie."),
    "REDEPOSIT_EXHAUSTED": ("trois copies altérées de suite", "Contrôler le transfert et le stockage."),
}
REPLAY_FAILED = ("la restauration d'essai a échoué", "Examiner la copie distante, puis relancer une restauration complète.")
OTHER = ("pas encore de reçu, cause non établie", "La reprise est automatique au prochain passage de l'export.")


def check(store, state_dir, *, start, now_ms):
    store, state_dir = store.role(**RIGHTS), Path(state_dir)
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    said = {r: d.latest_state(store, f"status/{r}/") for r in ("producer", "verifier")}
    silent = silent_roles(said, now_ms)
    seen = observe(store, d.expected_days(start, now_ms), said, silent)
    doc = dict(summary(seen["days"]), schema="cat-mem1-monitor/1", at_ms=now_ms, start=start,
               last_seen={r: (said[r] or {}).get("at_ms") for r in said}, silent=silent, vault=seen["vault"],
               last_replay=seen["replay"], chain=seen["chain"])
    open_now = dict(seen["open"], **{f"SILENCE/{r}": r.upper() + "_SILENT" for r in silent})
    doc["incidents"] = _incidents(state_dir, open_now, seen["closable"], seen["restored_ms"], now_ms)
    doc.update(verdict(doc["days"], doc["incidents"]))
    write_atomic(state_dir / "state.json", vlt.canonical(doc))
    return doc


def silent_roles(said, now_ms):
    today = vlt.day_start_ms(day_of(now_ms))
    return [r for r in said if (said[r] or {"at_ms": 0})["at_ms"] < today]


def summary(days):
    return {"days": days, "unresolved": [x["day"] for x in days if x["status"] != VERIFIED],
            "last_verified_day": max((x["day"] for x in days if x["status"] == VERIFIED), default=None),
            "minutes": {"recorded": sum(x["recorded"] or 0 for x in days), "expected": d.MINUTES_PER_DAY * len(days),
                        "unknown_days": sum(x["recorded"] is None for x in days)}}


def verdict(days, incidents):
    return {"all_clear": bool(days) and not incidents,
            "all_conserved": bool(days) and not [k for k in incidents if not k.startswith(("REPORT/", "LEDGER/"))]}


def observe(store, expected, said, silent):
    """Facts of one vault and of the days it must hold, read from the store alone. Decides nothing about incidents."""
    receipts = {day: d.load_signed(store, f"receipts/{day}.json") for day in expected}
    links = d.receipted_links(store)               # receipts before the chain: a running verifier writes them after it
    shas, records, broken = d.read_chain(store)
    chain = dict(enumerate(zip(shas, records), 1))
    broken = broken or _missing_link(links, chain, said["verifier"])
    days = [_day(store, day, receipts[day], said, silent, chain) for day in expected]
    replays = [x for x in (d.load_signed(store, n)[0] for n in store.list("replays/result-")) if x]
    replay = replays[-1] if replays else None
    vault = (said["verifier"] or {}).get("vault")
    open_now = {f"DAY/{x['day']}": x["reason"] for x in days if x["status"] in (NO_RECEIPT, DEGRADED, "CONFLICT")}
    open_now.update({f"LOSS/{x['day']}": x["reason"] for x in days if x["status"] == LOST})
    open_now.update({f"REPORT/{x['day']}": x["report_state"] for x in days if x["report_state"] not in REPORT_QUIET})
    if vault and not vault["ok"]:
        open_now["VAULT"] = vault["refusal"].split(":")[0]
    if broken:
        open_now["CHAIN"] = broken
    if replay and replay["status"] not in REPLAY_OK:
        open_now["REPLAY"] = replay["status"]
    closable = {f"{kind}/{x['day']}" for x in days for kind, ok in
                (("DAY", x["status"] == VERIFIED), ("LOSS", x["status"] == VERIFIED), ("REPORT", x["report"])) if ok}
    # CHAIN and REPLAY close on a complete restoration made after they opened, not on a repaired copy
    restored_ms = replay["at_ms"] if replay and replay["status"] in REPLAY_OK else None
    return {"days": days, "vault": vault, "replay": replay, "open": open_now, "closable": closable,
            "restored_ms": restored_ms, "shas": shas,
            "chain": {"links": len(shas), "head_sha256": shas[-1] if shas else None, "broken": broken}}


def _missing_link(links, chain, verifier):
    """Every receipted accession and the last head the verifier announced must still be in the mirrored chain."""
    links = dict(links)
    head = (verifier or {}).get("vault") or {}
    if head.get("head_seq"):
        links[head["head_seq"]] = head["head_sha256"]
    if any(seq not in chain for seq in links):
        return "LINK_LOST"
    return "LINK_ALTERED" if any(chain[seq][0] != sha for seq, sha in links.items()) else None


def _report_state(store, day, verifier):
    receipt, damaged = d.load_signed(store, f"report-receipts/{day}.json")
    if receipt:
        return "REPORT_VERIFIED"
    if damaged:
        return "RECEIPT_DAMAGED"
    said = [x["state"] for x in (verifier or {}).get("reports", []) if x["day"] == day]
    return next((x for x in said if x not in REPORT_QUIET), said[0] if said else "REPORT_ABSENT")


def _day(store, day, held, said, silent, chain):
    out = {"day": day, "status": NO_RECEIPT, "reason": "CAUSE_UNKNOWN", "declared_by": None, "detail": None,
           "recorded": None, "coverage": None, "receipt": None, "waiting": bool(store.list(f"waiting/{day}/")),
           "report_state": _report_state(store, day, said["verifier"]),
           "report_copies": len(store.list(f"reports/{day}/"))}
    out["report"] = out["report_state"] == "REPORT_VERIFIED"
    lots = store.list(f"lots/{day}/")
    receipt, damaged = held
    if receipt:
        out.update(receipt={k: receipt[k] for k in ("gz_sha256", "raw_sha256", "verified_at_ms", "gz_bytes")},
                   coverage=receipt["coverage"], recorded=receipt["coverage"]["recorded"])
    if len({n.split("/")[2][:64] for n in lots}) > 1:
        return dict(out, status="CONFLICT", reason="CONFLICT")
    if damaged:
        return dict(out, status=DEGRADED, reason="RECEIPT_DAMAGED")
    if receipt:
        reason = _reread(store, receipt, lots, chain)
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


def _reread(store, receipt, lots, chain):
    """None if one intact lot, the mirrored vault object and the accession of the receipt still agree; else a reason."""
    sha, (link, record) = receipt["gz_sha256"], chain.get(receipt["vault"]["seq"], (None, None))
    if link is None:
        raw = store.read(d.accession_name(receipt["vault"]["seq"]))
        return "LINK_LOST" if raw is None else "LINK_INCOMPLETE" if vlt.incomplete(raw) else "LINK_ALTERED"
    if link != receipt["vault"]["accession_sha256"] or not any(
            it["key"] == f"I1_DAY/{receipt['day']}" and it["sha256"] == sha for it in record["items"]):
        return "LINK_ALTERED"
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


def _incidents(state_dir, open_now, closable, restored_ms, now_ms):
    """Open and close incidents, one notification each. The notification is saved with the state before it is sent:
    after a crash it is sent at the next run, and its id prevents a second one."""
    path, log = state_dir / "incidents.json", state_dir / "alerts.jsonl"
    saved = json.loads(path.read_bytes()) if path.exists() else {"open": {}, "outbox": []}
    _send(log, saved["outbox"])
    book, outbox = transition(saved["open"], open_now, closable, lambda _what: restored_ms, now_ms)
    write_atomic(path, vlt.canonical({"open": book, "outbox": outbox}))
    _send(log, outbox)
    return book


def transition(book, open_now, closable, restored_ms, now_ms):
    """(open incidents, notifications) from the previous book and what is seen now. ``restored_ms(what)``: time of
    the last complete restoration of the vault concerned."""
    open_now, gone = dict(open_now), set()
    for key in set(book) - set(open_now):          # an incident closes on a proof, never by omission
        kind, _, what = key.partition("/")
        if kind in ("CHAIN", "REPLAY"):
            at_ms = restored_ms(what)
            proven = at_ms is not None and at_ms > book[key]["since_ms"]
        else:
            proven = key in closable or kind not in ("DAY", "LOSS", "REPORT", "ARCHIVE")
        if proven:
            gone.add(key)
        elif not (kind in ("DAY", "LOSS") and {f"DAY/{what}", f"LOSS/{what}"} & set(open_now)):
            open_now[key] = "RESTORATION_DUE" if kind == "CHAIN" else book[key]["reason"]
    outbox = []
    for kind, keys in (("ALERT", sorted(set(open_now) - set(book))), ("RECOVERY", sorted(gone))):
        if keys:
            reasons = {k: open_now.get(k) or book[k]["reason"] for k in keys}
            others = sorted(set(open_now) - set(keys))
            note = {"at_ms": now_ms, "kind": kind, "incidents": reasons, "still_open": others,
                    "text": message(kind, reasons, others)}
            outbox.append(dict(note, id=vlt.sha256(vlt.canonical(note))))
    return {k: {"since_ms": book.get(k, {}).get("since_ms", now_ms), "reason": r} for k, r in open_now.items()}, outbox


def _send(log, notes):
    sent = {json.loads(x)["id"] for x in log.read_bytes().splitlines()} if log.exists() else set()
    with open(log, "ab") as f:
        for note in notes:
            if note["id"] not in sent:
                f.write(vlt.canonical(note) + b"\n")


def meaning(reason):
    return MEANING.get(reason) or (REPLAY_FAILED if reason.startswith(("REFUSED:", "RESULT_", "CODE_")) else OTHER)


def fr(day):
    return f"{day[6:]}/{day[4:6]}/{day[:4]}"


def label(key):
    kind, _, what = key.partition("/")
    return {"DAY": f"Journée du {fr(what)}" if what else "", "LOSS": f"PERTE de la journée du {fr(what)}" if what else "",
            "SILENCE": {"producer": "Machine source", "verifier": "Vérificateur"}.get(what, what),
            "VAULT": "Coffre", "CHAIN": "Chaîne du coffre distant", "REPLAY": "Restauration",
            "REPORT": f"Rapport du {fr(what)}" if what else "", "LEDGER": "Registre I1",
            "ARCHIVE": f"Archive de {what[4:]}/{what[:4]}"}[kind]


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
