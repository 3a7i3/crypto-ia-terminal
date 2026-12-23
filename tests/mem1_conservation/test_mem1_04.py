"""GPT-MEM1-04: an accession is published whole or not at all, and nothing incomplete reaches the mirror or a receipt.

Processes are synchronised by events, never by delays: the writer is stopped while its accession is being written, the
readers copy the mirror at that exact moment. The hooks patch ``os`` in the child, so the same test runs on older code.
"""
import json
import multiprocessing
import os
from pathlib import Path

import pytest

from research.ex_mkt_02_mem0 import vault as vlt
from research.mem1_conservation import bench, day as d, verifier

FORK = multiprocessing.get_context("fork")
WAIT = 60                                              # a deadlock fails the test; no result depends on this delay
FIRST = "00000001.json"


class HalfWriter:
    """File whose single write stops half-way, once the first half has reached the disk."""

    def __init__(self, f, stop):
        self.f, self.stop = f, stop

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.f.close()

    def __getattr__(self, name):
        return getattr(self.f, name)

    def write(self, data):
        self.f.write(data[:len(data) // 2])
        self.f.flush()
        self.stop()
        self.f.write(data[len(data) // 2:])


def _intercept(moment, stop, before=lambda: None):
    """In a child only: call ``stop`` when the bytes of the first accession are empty or half written."""
    real_open, real_fdopen, mine = os.open, os.fdopen, set()

    def open_(path, flags, *args, **kw):
        target = flags & os.O_CREAT and Path(path).name.startswith(FIRST)
        if target:
            before()
        fd = real_open(path, flags, *args, **kw)
        if target and moment == "empty":
            stop()
        elif target:
            mine.add(fd)
        return fd

    def fdopen(fd, *args, **kw):
        f = real_fdopen(fd, *args, **kw)
        return HalfWriter(f, stop) if fd in mine else f

    os.open, os.fdopen = open_, fdopen


def _start(fn):
    def body():
        code = 1
        try:
            fn()
            code = 0
        finally:
            os._exit(code)
    p = FORK.Process(target=body)
    p.start()
    return p


def _reach(event):
    if not event.wait(WAIT):
        raise TimeoutError("synchronisation")


def _codes(processes):
    for p in processes:
        p.join(WAIT)
        if p.is_alive():
            p.kill()
            p.join()
    return [p.exitcode for p in processes]


def _tree(root):
    root = Path(root)
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _proofs(vault_root):
    return {k: v for k, v in _tree(vault_root).items() if k.startswith(("accessions/", "objects/", "vault.json"))}


def _conserved_once(w):
    """Two days: one accession, one revision and one receipt each, and a mirror equal to the vault byte for byte."""
    assert w.vault.verify()["accessions"] == 2 and set(w.receipts()) == {"20261220", "20261221"}
    assert all(len(w.revisions(x)) == 1 for x in w.receipts())
    assert _tree(w.store.root / "objects/mirror") == _proofs(w.vault.root)
    w.now += 1000
    assert w.run("monitor")["all_conserved"]


def _restored_identical(w):
    w.now += 1000
    r = verifier.replay(w.store, w.vault, w.root / f"replay-{w.now}", now_ms=w.now)
    assert r["status"] == r["current"]["status"] == "IDENTICAL" and r["last_day"] == "20261221"
    assert _proofs(w.root / f"replay-{w.now}/current/vault") == _proofs(w.vault.root)


@pytest.mark.parametrize("processes", [2, 4, 8])
@pytest.mark.parametrize("moment", ["empty", "half"])
def test_mirrors_copied_while_an_accession_is_being_written(tmp_path, moment, processes):
    """One verifier is stopped inside the publication; all the others copy the mirror at that moment."""
    w = bench.two_days(tmp_path)
    w.run("producer")
    locked, at_mirror, writing, copied = (FORK.Event() for _ in range(4))
    readers = processes - 1
    gather, done = FORK.Barrier(readers), FORK.Barrier(readers)

    def writer():
        def before():
            locked.set()                               # the writer holds the vault lock, the accession does not exist yet
            _reach(at_mirror)

        def stop():
            writing.set()
            _reach(copied)
        _intercept(moment, stop, before)
        w.run("verifier")

    def reader(k):
        real = verifier.mirror

        def mirror(*args):
            if gather.wait(WAIT) == 0:
                at_mirror.set()
            _reach(writing)
            try:
                real(*args)
            finally:
                if done.wait(WAIT) == 0:
                    copied.set()
        verifier.mirror = mirror
        w.now += k
        w.run("verifier")

    first = _start(writer)
    _reach(locked)
    others = [_start(lambda k=k: reader(k)) for k in range(1, processes)]
    assert _codes([first, *others]) == [0] * processes
    for name in w.store.list("mirror/accessions/"):    # nothing empty or cut was ever copied
        assert w.store.read(name) == (w.vault.root / "accessions" / Path(name).name).read_bytes(), name
    w.now = d.at("20261222", "00:35")
    w.run("verifier")
    _conserved_once(w)
    _restored_identical(w)


def _killed(w, step):
    """The verifier dies for good at one step of the publication of the first accession."""
    def body():
        def die():
            os._exit(9)
        if step in ("empty", "half"):
            _intercept(step, die)
        else:
            real = os.link

            def link(src, dst, **kw):
                target = Path(dst) == w.vault.root / "accessions" / FIRST
                if target and step == "before_link":
                    die()
                real(src, dst, **kw)
                if target:
                    die()
            os.link = link
        w.run("verifier")
    return _codes([_start(body)])[0]


@pytest.mark.parametrize("step", ["empty", "half", "before_link", "after_link"])
def test_killed_during_the_publication_then_resumed(tmp_path, step):
    w = bench.two_days(tmp_path)
    w.run("producer")
    assert _killed(w, step) == 9
    published = _tree(w.vault.root / "accessions")
    assert set(published) == ({FIRST} if step == "after_link" else set())
    assert not w.receipts() and not w.store.list("mirror/")         # no false receipt, nothing copied
    orphans = _tree(w.vault.root / "tmp")
    assert len(orphans) == 1
    w.now = d.at("20261222", "00:35")
    said = w.run("verifier")
    assert said["vault"]["ok"] and [x["state"] for x in said["days"]] == ["VERIFIED"] * 2
    assert {k: v for k, v in _tree(w.vault.root / "accessions").items() if k in published} == published
    assert _tree(w.vault.root / "tmp") == orphans      # kept: nothing is erased automatically
    _conserved_once(w)
    _restored_identical(w)


def test_publication_never_replaces_an_accession(tmp_path, monkeypatch):
    w = bench.two_days(tmp_path)
    w.night("20261222", report=False)
    before = _proofs(w.vault.root)
    assert all((w.vault.root / k).stat().st_mode & 0o777 == 0o400 for k in before)
    with pytest.raises(FileExistsError):
        w.vault._publish(w.vault.root / "accessions" / FIRST, b"{}")
    monkeypatch.setattr(vlt.Vault, "accessions", lambda self: [])   # a writer that does not see the existing chain
    lot = w.store.root / "objects" / w.store.list("lots/20261220/")[0]
    with pytest.raises(vlt.Refusal) as e:
        w.vault.ingest(lot)
    assert str(e.value) == "WRITER_BUSY:ACCESSION_ALREADY_PUBLISHED:1"
    assert _proofs(w.vault.root) == before and not _tree(w.vault.root / "tmp")


def test_bytes_are_synced_before_the_name_exists_and_the_name_after(tmp_path, monkeypatch):
    w = bench.two_days(tmp_path)
    w.run("producer")
    seen, sync, link = [], os.fsync, os.link
    target = w.vault.root / "accessions" / FIRST

    def fsync(fd):
        path = Path(os.readlink(f"/proc/self/fd/{fd}"))
        if path.name.startswith(FIRST) or path == target.parent:
            seen.append((path.parent.name if path.is_file() else path.name, path.is_file() and path.stat().st_mode & 0o777,
                         target.exists()))
        sync(fd)

    def link_(src, dst, **kw):
        if Path(dst) == target:
            seen.append("link")
        link(src, dst, **kw)
    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "link", link_)
    w.vault.ingest(w.store.root / "objects" / w.store.list("lots/20261220/")[0])
    assert seen == [("tmp", 0o400, False), "link", ("accessions", False, True)]


def test_an_accession_accepted_during_the_copy_waits_for_its_objects(tmp_path):
    w = bench.two_days(tmp_path)
    w.run("producer")
    lots = [w.store.root / "objects" / w.store.list(f"lots/{day}/")[0] for day in ("20261220", "20261221")]
    w.vault.ingest(lots[0])

    def hook(step):
        if step.startswith("copy_partial:mirror/objects/") and w.vault.verify()["accessions"] == 1:
            w.now += 1000
            w.vault.ingest(lots[1])
    store = w.store.role(**verifier.RIGHTS, hook=hook)
    verifier.mirror(store, w.vault)
    assert w.vault.verify()["accessions"] == 2
    assert w.store.list("mirror/accessions/") == ["mirror/accessions/" + FIRST]
    vlt.Vault(w.store.root / "objects/mirror").verify()              # what is there can be restored
    verifier.mirror(store, w.vault)
    assert _tree(w.store.root / "objects/mirror") == _proofs(w.vault.root)


def _cut(path, keep):
    good = path.read_bytes()
    path.chmod(0o600)
    path.write_bytes(good[:keep(len(good))])
    return good


@pytest.mark.parametrize("keep", [lambda n: 0, lambda n: n // 2, lambda n: n - 1], ids=["empty", "half", "last_byte"])
@pytest.mark.parametrize("receipted", [False, True])
def test_mirror_already_incomplete_is_named_and_left_as_it_is(tmp_path, receipted, keep):
    w = bench.two_days(tmp_path)
    w.run("producer")
    if receipted:
        w.run("verifier")
    else:                                              # what the race left behind: a mirrored accession, no receipt
        assert bench.child(lambda: w.run("verifier", hook=bench.dies_at("copy_partial:receipts/"))) == 9
    name = w.store.list("mirror/accessions/")[-1]
    link = w.store.root / "objects" / name
    good = _cut(link, keep)
    bad, vault, receipts = link.read_bytes(), _proofs(w.vault.root), w.receipts()
    w.observe("20261222", range(1, 6))
    w.observe("20261223", [0])
    w.now = d.at("20261223", "00:15")
    w.run("producer")
    before = _tree(w.store.root / "objects")
    for _ in range(2):
        w.now += 1000
        said = w.run("verifier")
        assert said["vault"] == {"ok": False, "refusal": f"MIRROR_INCOMPLETE:{name}:{len(bad)}_BYTES"}
        assert {x["state"] for x in said["days"]} == {"MIRROR_INCOMPLETE"}
    assert w.receipts() == receipts and _proofs(w.vault.root) == vault and link.read_bytes() == bad
    after = _tree(w.store.root / "objects")
    assert {k: after[k] for k in before} == before     # no proof erased or rewritten
    s = w.run("monitor")
    assert not s["all_conserved"] and s["incidents"]["CHAIN"]["reason"] == "LINK_INCOMPLETE"
    assert s["incidents"]["VAULT"]["reason"] == "MIRROR_INCOMPLETE"
    if receipted:
        assert (s["days"][1]["status"], s["days"][1]["reason"]) == ("DEGRADED", "LINK_INCOMPLETE")
    assert "Ne rien effacer" in w.alerts("ALERT")[-1]["text"]
    link.write_bytes(good)                             # a person puts the true link back
    w.now += 1000
    assert w.run("verifier")["vault"]["ok"] and len(w.receipts()) == 3
    w.now += 1000
    assert verifier.replay(w.store, w.vault, w.root / "replay", now_ms=w.now)["status"] == "IDENTICAL"
    w.now += 1000
    assert w.run("monitor")["all_conserved"]


def test_vault_accession_cut_by_the_old_code_is_named(tmp_path):
    w = bench.two_days(tmp_path)
    w.night("20261222", report=False)
    _cut(w.vault.root / "accessions/00000002.json", lambda n: 0)
    with pytest.raises(vlt.Refusal) as e:
        w.vault.verify()
    assert str(e.value) == "CHAIN_BROKEN:ACCESSION_INCOMPLETE:2:0_BYTES"


@pytest.mark.parametrize("which", ["archive_sha256", "manifest_sha256", "ledger"])
def test_no_receipt_while_a_mirrored_object_of_the_accession_is_altered(tmp_path, which):
    w = bench.two_days(tmp_path)
    w.run("producer")
    assert bench.child(lambda: w.run("verifier", hook=bench.dies_at("copy_partial:receipts/"))) == 9
    rec = json.loads((w.vault.root / "accessions" / FIRST).read_bytes())
    sha = rec["bundle"].get(which) or next(x["sha256"] for x in rec["items"] if x["key"] == "I1_LEDGER")
    bench.flip(w.store.root / f"objects/mirror/objects/{sha[:2]}/{sha}")
    w.now += 1000
    day = w.run("verifier")["days"][0]
    assert (day["state"], day["detail"]) == ("OBJECT_CORRUPT", f"MIRROR:{sha}") and "20261220" not in w.receipts()
