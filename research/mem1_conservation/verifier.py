"""Verifier role (never on the producer's host): re-reads the stored bytes, feeds the MEM-0 vault, issues receipts.

A receipt exists only after: the lot re-read from the store passes every check of ``day.check_day``; MEM-0 holds a
SEALED revision of exactly these bytes that is itself attested by the I1 ledger; that revision has been copied to
the store mirror and read back. ACCEPTED or NO_OP from MEM-0 is never enough (MEM-1-01). The mirror takes only
accessions already checked in the vault chain, and a mirror found incomplete stops everything (GPT-MEM1-04).
"""
from __future__ import annotations

import gzip
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from observability.meo_observatory import report as i1report
from observability.meo_observatory.policy import canonical as i1_canonical
from research.ex_mkt_02_mem0 import restore, vault as vlt
from research.mem1_conservation import day as d
from research.mem1_conservation.monitor import REPLAY_OK
from research.mem1_conservation.remote import StoreError
from research.mem1_conservation.store import EXISTS, no_hook

RIGHTS = {"create": ("receipts/", "report-receipts/", "rejects/", "mirror/", "replays/", "status/verifier/"),
          "read": ("",)}
RECEIPT_SCHEMA = "cat-mem1-receipt/1"
BLOCKED_UNATTESTED = "BLOCKED_UNATTESTED_REVISION"
REVISION_MISMATCH = "REVISION_MISMATCH"
MIRROR_DIVERGENT = "MIRROR_DIVERGENT"
MIRROR_INCOMPLETE = "MIRROR_INCOMPLETE"
VAULT_BEHIND_RECEIPTS = "VAULT_BEHIND_RECEIPTS"
REPLAY_TIMEOUT = "REFUSED:TIMEOUT_600S"
REPORT_MISMATCH = "REPORT_MISMATCH"
REPORT_VERSION_UNKNOWN = "REPORT_VERSION_UNKNOWN"


def run(store, vault, *, start, now_ms, hook=no_hook):
    store = store.role(**RIGHTS, hook=hook)
    doc = {"schema": "cat-mem1-verifier-status/1", "at_ms": now_ms,
           **run_days(store, vault, d.expected_days(start, now_ms), now_ms, hook)}
    store.put_new(f"status/verifier/{now_ms:013d}.json", d.signed(doc))
    return dict(doc, bytes_put=store.bytes_put)


def run_days(store, vault, expected, now_ms, hook=no_hook):
    """One pass over the days of one vault; writes receipts and mirror, not the status."""
    days, reports = [], []
    try:                                           # nothing is added to a vault that forgot an accession already receipted
        _holds(store, vault)
        _sound_mirror(store, vault)                # nor beside a mirror that can no longer be restored
        fixity = {"ok": True}
    except vlt.Refusal as exc:
        fixity = {"ok": False, "refusal": str(exc)}
        days = [{"day": day, "state": exc.category, "detail": exc.detail} for day in expected]
    if fixity["ok"]:
        with tempfile.TemporaryDirectory(prefix="mem1-") as tmp:
            for day in expected:
                days.append(dict(day=day, **_guard(_day, store, vault, day, now_ms, tmp, hook)))
            for name in store.list("reports/"):
                day = name.split("/")[1]
                if store.read(f"receipts/{day}.json") is not None:
                    reports.append(dict(day=day, **_guard(_report, store, vault, day, name, now_ms, tmp)))
        try:
            fixity.update(vault.verify())
            mirror(store, vault)
        except vlt.Refusal as exc:
            fixity = {"ok": False, "refusal": str(exc)}
    return {"days": days, "reports": reports, "vault": fixity}


def _holds(store, vault):
    links = d.receipted_links(store)               # read first: another verifier may be adding to both
    held = {rec["seq"]: sha for rec, sha in vault.accessions()}
    for seq, sha in sorted(links.items()):
        if held.get(seq) != sha:
            raise vlt.Refusal(VAULT_BEHIND_RECEIPTS, f"seq={seq}")


def _guard(step, *args):
    """One day in trouble never stops the others; the reason is kept, never turned into a success."""
    try:
        state, detail = step(*args)
    except StoreError as exc:                      # nothing is known about the object: neither absent nor refused
        state, detail = "RETRY", str(exc)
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
    if not receipt:
        _restorable(store, vault, revision["seq"])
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


def mirror(store, vault):
    """Copy the new vault files to the store (creation only). An accession that differs means two vaults.

    The chain is read and checked first, then its objects are copied, then exactly the accessions of that chain: one
    accepted meanwhile waits for the next run, and an interrupted mirror never shows an accession without its objects."""
    chain, there = vault.accessions(), set(store.list("mirror/"))
    if "mirror/vault.json" not in there:
        store.put_new("mirror/vault.json", (vault.root / "vault.json").read_bytes())
    for f in sorted((vault.root / "objects").rglob("*/*")):
        name = "mirror/" + f.relative_to(vault.root).as_posix()
        if name not in there:
            store.put_new(name, vault.read_object(f.name))
    for rec, sha in chain:
        name = d.accession_name(rec["seq"])
        if name not in there:
            raw = (vault.root / "accessions" / Path(name).name).read_bytes()
            if vlt.sha256(raw) != sha:
                raise vlt.Refusal(vlt.CHAIN_BROKEN, f"CHANGED_SINCE_CHECKED:{rec['seq']}")
            store.put_new(name, raw)
        _same_link(name, store.read(name), sha)


def _same_link(name, raw, sha):
    if raw is None:
        raise vlt.Refusal(MIRROR_INCOMPLETE, f"{name}:ABSENT")
    if vlt.sha256(raw) != sha:
        if vlt.incomplete(raw):
            raise vlt.Refusal(MIRROR_INCOMPLETE, f"{name}:{len(raw)}_BYTES")
        raise vlt.Refusal(MIRROR_DIVERGENT, name)


def _sound_mirror(store, vault):
    """Every accession already in the mirror is whole and is the vault's own. Absent ones are copied later; a bad one is
    named and left as it is: the store cannot overwrite it, and it is evidence."""
    kept = {n: store.read(n) for n in store.list("mirror/accessions/")}     # read first: another verifier may add to both
    own = {d.accession_name(rec["seq"]): sha for rec, sha in vault.accessions()}
    for name, raw in sorted(kept.items(), key=lambda x: x[1] is not None and not vlt.incomplete(x[1])):  # incomplete first
        _same_link(name, raw, own.get(name))


def _restorable(store, vault, seq):
    """Last reading before a receipt: the mirrored chain up to this accession, and every object the latter names."""
    chain = vault.accessions()[:seq]
    for rec, sha in chain:
        name = d.accession_name(rec["seq"])
        _same_link(name, store.read(name), sha)
    for sha in vlt._named_objects(chain[-1][0]):
        kept = store.read(f"mirror/objects/{sha[:2]}/{sha}")
        if kept is None or vlt.sha256(kept) != sha:
            raise vlt.Refusal(vlt.OBJECT_CORRUPT, f"MIRROR:{sha}")


def _mirrored(store, vault, revision):
    accession = f"accessions/{revision['seq']:08d}.json"
    if store.read("mirror/" + accession) is None:
        mirror(store, vault)
    sha, raw = revision["sha256"], store.read("mirror/" + accession)
    kept = store.read(f"mirror/objects/{sha[:2]}/{sha}")
    _same_link("mirror/" + accession, raw, vlt.sha256((vault.root / accession).read_bytes()))
    if kept is None or vlt.sha256(kept) != sha or vlt.sha256(vault.read_object(sha)) != sha:
        raise vlt.Refusal(vlt.OBJECT_CORRUPT, sha)
    return vlt.sha256(raw)


def _report(store, vault, day, name, now_ms, tmp):
    """Receipt a daily report only if I1's own code, applied to the sealed minutes, gives the same two files."""
    held, _damaged = d.load_signed(store, f"report-receipts/{day}.json")
    if held and held["lot"] == name:
        return "REPORT_VERIFIED", None
    data = store.read(name)
    files = d.open_lot(data, vault.nature)
    if set(files) != {"bundle.json", f"reports/{day}.json", f"reports/{day}.md"}:
        raise vlt.Refusal(vlt.BUNDLE_CORRUPT, "REPORT_LOT_CONTENT")
    _same_as_minutes(store, vault, day, files, name)
    if held:                                       # the same content under another name: nothing to add
        return "REPORT_VERIFIED", None
    path = Path(tmp) / "ingest.tar.gz"
    path.write_bytes(data)
    _accept(vault, path)
    mirror(store, vault)
    for p in (f"{day}.json", f"{day}.md"):
        revision = _last(vault, f"I1_REPORT/{p}")
        accession = _mirrored(store, vault, revision)
        _restorable(store, vault, revision["seq"])
    store.put_new(f"report-receipts/{day}.json", d.signed(
        {"schema": "cat-mem1-report-receipt/1", "day": day, "lot": name, "lot_sha256": vlt.sha256(data),
         "vault": {"seq": revision["seq"], "accession_sha256": accession}, "code_sha256": d.code_sha256(),
         "verified_at_ms": now_ms}))
    return "REPORT_VERIFIED", "REPORT_RECEIPT_ISSUED"


def _same_as_minutes(store, vault, day, files, name):
    """The rejected files stay in ``reports/``, outside the vault; the day itself is not concerned."""
    try:
        schema = vlt.strict_json(files[f"reports/{day}.json"]).get("schema")
    except (vlt.Refusal, AttributeError):
        raise vlt.Refusal(REPORT_MISMATCH, f"{name}:JSON_UNREADABLE") from None
    if schema != i1report.SCHEMA:
        raise vlt.Refusal(REPORT_VERSION_UNKNOWN, f"{name}:{schema}")
    receipt, _damaged = d.load_signed(store, f"receipts/{day}.json")
    if not receipt:
        raise vlt.Refusal(vlt.OBJECT_CORRUPT, f"RECEIPT:{day}")
    raw = gzip.decompress(vault.read_object(receipt["gz_sha256"]))
    doc = i1report.build(day, (json.loads(x) for x in raw.splitlines()))
    wrong = [ext for ext, data in (("json", i1_canonical(doc).encode()), ("md", i1report.markdown(doc).encode()))
             if files[f"reports/{day}.{ext}"] != data]
    if wrong:
        raise vlt.Refusal(REPORT_MISMATCH, f"{name}:" + ",".join(wrong))


def replay(store, vault, work, *, now_ms, mirror_dir=None):
    """Restore the store mirror into new directories, recompute there in fresh interpreters, compare twice.

    ``current``: the restored chain must end at the head the verifier's vault holds (sequence and SHA-256), contain
    every receipted accession and give the result of that head. ``historical``: an older reference must still give
    its own result; it says nothing about the last deposit. Only a verified current head becomes a reference.
    ``mirror_dir``: a copy of the mirror already downloaded by the caller (remote store)."""
    mirror_dir = Path(mirror_dir) if mirror_dir else store.root / "objects" / "mirror"
    store, work = store.role(**RIGHTS), Path(work)
    work.mkdir(parents=True, exist_ok=False)
    current, historical, head, days = None, None, {"seq": None, "sha256": None}, []
    try:
        _holds(store, vault)
        rec, sha = vault.accessions()[-1]
        head = {"seq": rec["seq"], "sha256": sha}
        own = f"replays/reference-{rec['seq']:08d}.json"
        older = [n for n in store.list("replays/reference-") if n < own]
        reference = store.read(own)
        if reference is None:
            _recompute(vault.root, work / "head")
            reference = (work / "head" / "report.json").read_bytes()
        current = _drill(mirror_dir, reference, work / "current")
        if current["status"] in REPLAY_OK:
            chain = vlt.Vault(work / "current" / "vault").accessions()
            if (chain[-1][0]["seq"], chain[-1][1]) != (head["seq"], head["sha256"]):
                current["status"] = "HEAD_MISMATCH"
            days = sorted(it["key"][7:] for r, _sha in chain for it in r["items"] if it["key"].startswith("I1_DAY/"))
        if older:
            historical = _drill(mirror_dir, store.read(older[-1]), work / "historical")
        status = next((x["status"] for x in (current, historical) if x and x["status"] not in REPLAY_OK), current["status"])
        if status in REPLAY_OK:
            store.put_new(own, reference)
    except vlt.Refusal as exc:
        status = f"REFUSED:{exc.category}"
    except OSError as exc:                         # the mirror itself cannot be read
        status = f"REFUSED:{exc.__class__.__name__}"
    doc = {"schema": "cat-mem1-replay/2", "at_ms": now_ms, "status": status, "head": head, "current": current,
           "historical": historical, "last_day": days[-1] if days and status in REPLAY_OK else None}
    store.put_new(f"replays/result-{now_ms:013d}.json", d.signed(doc))
    return doc


def _recompute(vault_root, out):
    """The MEM-0 command in its own interpreter: a dense full month needs about 1.1 GiB, given back when it ends."""
    runner = ("import sys; sys.path.insert(0, sys.argv[1]); "
              "from research.ex_mkt_02_mem0.__main__ import main; sys.exit(main(sys.argv[2:]))")
    try:
        p = subprocess.run([sys.executable, "-I", "-B", "-c", runner, str(d.ROOT), "recompute", "--vault", str(vault_root),
                            "--out", str(out)], capture_output=True, text=True, env={}, timeout=600)
    except subprocess.TimeoutExpired:
        raise vlt.Refusal("TIMEOUT_600S", "REFERENCE") from None
    if p.returncode:
        raise vlt.Refusal("REFERENCE_NOT_COMPUTED", p.stdout.strip()[-200:])


def _drill(mirror_dir, reference, work):
    ref = work.with_name(work.name + "-reference.json")
    ref.write_bytes(reference)
    try:
        r = restore.drill(mirror_dir, ref, work)
    except subprocess.TimeoutExpired:              # the MEM-0 limit is kept; going over it is a result, not a crash
        r = {"status": REPLAY_TIMEOUT}
    return {"status": r["status"], "detail": r.get("detail"), "result_sha256": r.get("result_sha256"),
            "reference_sha256": vlt.sha256(reference)}
