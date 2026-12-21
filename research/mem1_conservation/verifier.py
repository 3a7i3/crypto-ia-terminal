"""Verifier role (never on the producer's host): re-reads the stored bytes, feeds the MEM-0 vault, issues receipts.

A receipt exists only after: the lot re-read from the store passes every check of ``day.check_day``; MEM-0 holds a
SEALED revision of exactly these bytes that is itself attested by the I1 ledger; that revision has been copied to
the store mirror and read back. ACCEPTED or NO_OP from MEM-0 is never enough (MEM-1-01).
"""
from __future__ import annotations

import tempfile
import time
from pathlib import Path

from research.ex_mkt_02_mem0 import recompute, restore, vault as vlt
from research.mem1_conservation import day as d
from research.mem1_conservation.monitor import REPLAY_OK
from research.mem1_conservation.store import EXISTS, no_hook

RIGHTS = {"create": ("receipts/", "report-receipts/", "rejects/", "mirror/", "replays/", "status/verifier/"),
          "read": ("",)}
RECEIPT_SCHEMA = "cat-mem1-receipt/1"
BLOCKED_UNATTESTED = "BLOCKED_UNATTESTED_REVISION"
REVISION_MISMATCH = "REVISION_MISMATCH"
MIRROR_DIVERGENT = "MIRROR_DIVERGENT"


def run(store, vault, *, start, now_ms, hook=no_hook):
    store, days, reports = store.role(**RIGHTS, hook=hook), [], []
    with tempfile.TemporaryDirectory(prefix="mem1-") as tmp:
        for day in d.expected_days(start, now_ms):
            days.append(dict(day=day, **_guard(_day, store, vault, day, now_ms, tmp, hook)))
        for name in store.list("reports/"):
            day = name.split("/")[1]
            if store.read(f"receipts/{day}.json") is not None:
                reports.append(dict(day=day, **_guard(_report, store, vault, day, name, now_ms, tmp)))
    try:
        fixity = {"ok": True, **vault.verify()}
        mirror(store, vault)
    except vlt.Refusal as exc:
        fixity = {"ok": False, "refusal": str(exc)}
    doc = {"schema": "cat-mem1-verifier-status/1", "at_ms": now_ms, "days": days, "reports": reports,
           "vault": fixity}
    store.put_new(f"status/verifier/{now_ms:013d}.json", d.signed(doc))
    return dict(doc, bytes_put=store.bytes_put)


def _guard(step, *args):
    """One day in trouble never stops the others; the reason is kept, never turned into a success."""
    try:
        state, detail = step(*args)
    except vlt.Refusal as exc:
        state, detail = ("RETRY" if exc.category == vlt.WRITER_BUSY else exc.category), exc.detail or None
    return {"state": state, "detail": detail}


def _day(store, vault, day, now_ms, tmp, hook):
    names = store.list(f"lots/{day}/")
    contents = {d.split_lot(n)[1] for n in names}
    if len(contents) > 1:
        return vlt.CONFLICT, ",".join(sorted(contents))
    receipt, damaged = d.load_signed(store, f"receipts/{day}.json")
    if damaged:
        return "RECEIPT_DAMAGED", None
    facts, good, bad = None, None, []
    for name in names:
        data = store.read(name)
        try:
            files = d.open_lot(data, vault.nature)
            gz, ledger = files.get(f"minutes/{day}.jsonl.gz"), files.get("ledger.jsonl")
            if gz is None or vlt.sha256(gz) != d.split_lot(name)[1]:
                raise vlt.Refusal(vlt.BUNDLE_CORRUPT, "LOT_NAME_DOES_NOT_MATCH_CONTENT")
            if receipt and name == receipt["lot"]["name"] and vlt.sha256(data) != receipt["lot"]["sha256"]:
                raise vlt.Refusal(vlt.BUNDLE_CORRUPT, "LOT_CHANGED_AFTER_RECEIPT")
            if receipt and vlt.sha256(gz) == receipt["gz_sha256"]:
                facts = receipt                    # same bytes as those already checked: no second reading of the minutes
            else:
                facts = d.check_day(day, gz, ledger, vault.nature, now_ms)
        except vlt.Refusal as exc:
            if exc.category != vlt.BUNDLE_CORRUPT:
                raise                              # the content itself is refused: another copy would not help
            bad.append(name)
            store.put_new(f"rejects/{day}/{Path(name).name[:-7]}.json", d.signed(
                {"lot": name, "reason": str(exc), "sha256_read": vlt.sha256(data), "at_ms": now_ms}))
            continue
        good = {"name": name, "sha256": vlt.sha256(data), "bytes": len(data)}
        break
    if good is None:
        return ("LOT_CORRUPT", ",".join(bad)) if bad else ("NO_LOT", None)
    key = f"I1_DAY/{day}"
    revision = _last(vault, key)
    if revision is None or revision["sha256"] != facts["gz_sha256"] or revision["state"] != "SEALED":
        _ingest(vault, day, gz, ledger, data, now_ms, tmp)
        hook("after_ingest:" + day)
        revision = _last(vault, key)
    _attested(revision, facts)
    accession = _mirrored(store, vault, revision)
    if receipt:
        same = receipt["gz_sha256"] == facts["gz_sha256"] and receipt["vault"]["accession_sha256"] == accession
        return ("VERIFIED", None) if same else ("RECEIPT_CONTRADICTED", None)
    doc = {"schema": RECEIPT_SCHEMA, **facts, "lot": good, "verified_at_ms": now_ms,
           "vault": {"seq": revision["seq"], "accession_sha256": accession, "change": revision["change"],
                     "t_known_ms": revision["t_known_ms"], "attest": revision["attest"]},
           "ledger_sha256": vlt.sha256(ledger), "code_sha256": d.code_sha256()}
    if store.put_new(f"receipts/{day}.json", d.signed(doc)) == EXISTS:
        return "RETRY", "RECEIPT_ISSUED_MEANWHILE"  # another verifier: its receipt is compared at the next run
    return "VERIFIED", "RECEIPT_ISSUED"


def _last(vault, key):
    return (vault.knowledge()[0].get(key) or [None])[-1]


def _attested(revision, facts):
    """MEM-1-01: believe the revision MEM-0 really holds, not the status of the ingestion."""
    if revision["sha256"] != facts["gz_sha256"] or revision["raw_sha256"] != facts["raw_sha256"] \
            or revision["state"] != "SEALED":
        raise vlt.Refusal(REVISION_MISMATCH, f"{facts['day']}:seq={revision['seq']}")
    attest = revision.get("attest") or {}
    if attest.get("ledger_sealed") is not True or attest.get("t_sealed_ms") != facts["t_sealed_ms"]:
        raise vlt.Refusal(BLOCKED_UNATTESTED, f"{facts['day']}:seq={revision['seq']}:{attest.get('reason')}")


def _ingest(vault, day, gz, ledger, lot, now_ms, tmp):
    """Give MEM-0 the day and its ledger together. A ledger older than the vault's own is replaced by the latter
    (a lot verified late), never the other way round; a ledger that is neither is refused."""
    held = _last(vault, "I1_LEDGER")
    if held:
        latest = vault.read_object(held["sha256"])
        if latest != ledger and latest.startswith(ledger):
            d.check_day(day, gz, latest, vault.nature, now_ms)
            lot = d.lot_bytes(vault.nature, {f"minutes/{day}.jsonl.gz": ("I1_SEALED_DAY", gz),
                                             "ledger.jsonl": ("I1_LEDGER", latest)}, now_ms, tmp)
        elif not ledger.startswith(latest):
            raise vlt.Refusal(d.LEDGER_INCOMPATIBLE, day)
    path = Path(tmp) / "ingest.tar.gz"
    path.write_bytes(lot)
    _accept(vault, path)


def _accept(vault, path):
    for attempt in (1, 2, 3):
        try:
            return vault.ingest(path)
        except vlt.Refusal as exc:                 # MEM-0 refuses two accessions in the same millisecond
            if exc.category != vlt.T_KNOWN_COLLISION or attempt == 3:
                raise
            time.sleep(0.005)


def _files(vault):
    """Vault files in an order where an interrupted mirror never shows an accession without its objects."""
    yield vault.root / "vault.json"
    yield from sorted((vault.root / "objects").rglob("*/*"))
    yield from sorted((vault.root / "accessions").glob("*.json"))


def mirror(store, vault):
    """Copy the new vault files to the store (creation only). An accession that differs means two vaults."""
    there = set(store.list("mirror/"))
    for f in _files(vault):
        name = "mirror/" + f.relative_to(vault.root).as_posix()
        if name not in there:
            store.put_new(name, f.read_bytes())
        if f.parent.name == "accessions" and store.read(name) != f.read_bytes():
            raise vlt.Refusal(MIRROR_DIVERGENT, name)


def _mirrored(store, vault, revision):
    accession = f"accessions/{revision['seq']:08d}.json"
    if store.read("mirror/" + accession) is None:
        mirror(store, vault)
    sha, raw = revision["sha256"], store.read("mirror/" + accession)
    kept = store.read(f"mirror/objects/{sha[:2]}/{sha}")
    if raw != (vault.root / accession).read_bytes():
        raise vlt.Refusal(MIRROR_DIVERGENT, accession)
    if kept is None or vlt.sha256(kept) != sha or vlt.sha256(vault.read_object(sha)) != sha:
        raise vlt.Refusal(vlt.OBJECT_CORRUPT, sha)
    return vlt.sha256(raw)


def _report(store, vault, day, name, now_ms, tmp):
    held, _damaged = d.load_signed(store, f"report-receipts/{day}.json")
    if held:
        return ("REPORT_VERIFIED", None) if held["lot"] == name else (vlt.CONFLICT, name)
    data = store.read(name)
    files = d.open_lot(data, vault.nature)
    if set(files) != {"bundle.json", f"reports/{day}.json", f"reports/{day}.md"}:
        raise vlt.Refusal(vlt.BUNDLE_CORRUPT, "REPORT_LOT_CONTENT")
    path = Path(tmp) / "ingest.tar.gz"
    path.write_bytes(data)
    _accept(vault, path)
    mirror(store, vault)
    for p in (f"{day}.json", f"{day}.md"):
        _mirrored(store, vault, _last(vault, f"I1_REPORT/{p}"))
    store.put_new(f"report-receipts/{day}.json", d.signed(
        {"schema": "cat-mem1-report-receipt/1", "day": day, "lot": name, "lot_sha256": vlt.sha256(data),
         "verified_at_ms": now_ms}))
    return "REPORT_VERIFIED", "REPORT_RECEIPT_ISSUED"


def replay(store, vault, work, *, now_ms):
    """Restore the store mirror into a new directory, recompute there in a fresh interpreter, compare.

    The reference is the report kept by the previous successful replay (so an older cut is proven again after the
    vault has grown); the first time it is the report of the current head."""
    store, work = store.role(**RIGHTS), Path(work)
    work.mkdir(parents=True, exist_ok=False)
    recompute.write_outputs(recompute.recompute(vault), work / "head")
    head = (work / "head" / "report.json").read_bytes()
    references = store.list("replays/reference-")
    reference = store.read(references[-1]) if references else head
    (work / "reference.json").write_bytes(reference)
    result = restore.drill(store.root / "objects" / "mirror", work / "reference.json", work / "restored")
    if result["status"] in REPLAY_OK:
        store.put_new(f"replays/reference-{vault.accessions()[-1][0]['seq']:08d}.json", head)
    doc = {"schema": "cat-mem1-replay/1", "at_ms": now_ms, "status": result["status"],
           "detail": result.get("detail"), "result_sha256": result.get("result_sha256"),
           "reference_sha256": vlt.sha256(reference)}
    store.put_new(f"replays/result-{now_ms:013d}.json", d.signed(doc))
    return doc
