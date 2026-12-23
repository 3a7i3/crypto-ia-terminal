"""MEM-1 P3: every scenario of the simulated remote bench, plus adoption of an existing vault and the command line."""
import json

import pytest

from research.ex_mkt_02_mem0 import restore, vault as vlt
from research.mem1_conservation import __main__ as cli, bench, day as d, months as mth, remote, remote_bench as rb, verifier


@pytest.mark.parametrize("ident", [x for x in rb.SCENARIOS if x != "P3-12"])
def test_scenario(tmp_path, ident):
    obtained, _evidence = rb.SCENARIOS[ident][0](tmp_path)
    assert obtained


def test_calls_do_not_grow_with_the_archive(tmp_path):
    assert rb.p12(tmp_path, horizons=(1, 7, 30))[0]


def test_an_existing_vault_with_an_open_day_is_adopted_and_keeps_its_history(tmp_path):
    w = rb.World(tmp_path)
    w.observe("20261220")
    w.observe("20261221", range(3))
    old = vlt.init(tmp_path / "coffre", bench.SYN)
    lot = tmp_path / "lot.tar.gz"
    lot.write_bytes(d.lot_bytes(bench.SYN, {
        "minutes/20261220.jsonl.gz": ("I1_SEALED_DAY", w.sealed("20261220").read_bytes()),
        "minutes/20261221.jsonl": ("I1_OPEN_DAY", (w.base / "minutes/20261221.jsonl").read_bytes()),
        "ledger.jsonl": ("I1_LEDGER", w.ledger().read_bytes())}, w.now, tmp_path))
    vlt.Vault(old.root, clock_ms=lambda: w.now).ingest(lot)
    verifier.mirror(mth.MonthView(w.stores["verifier"], "202612"), old)
    first = w.names("mirror/202612/accessions/")[0]
    kept = w.google.objects[first]["data"]
    w.observe("20261221", range(3, 6))
    w.observe("20261222", [0])
    assert w.night("20261222")["all_clear"] and w.google.objects[first]["data"] == kept
    assert w.restored("neuf")["ok"]
    v = vlt.Vault(tmp_path / "neuf/202612/coffre")
    assert [r["change"] for r in v.knowledge()[0]["I1_DAY/20261221"]] == ["NEW", "SEAL"]
    assert len(v.knowledge()[0]["I1_DAY/20261220"]) == 1


def test_a_replay_over_the_mem0_limit_is_a_result_and_an_incident(tmp_path, monkeypatch):
    import subprocess
    w = rb.two_days(tmp_path)

    def slow(*_a, **_k):
        raise subprocess.TimeoutExpired("recompute", 600)
    monkeypatch.setattr(restore, "drill", slow)
    s = w.night("20261222")
    assert s["incidents"]["REPLAY/202612"]["reason"] == verifier.REPLAY_TIMEOUT and s["days"][0]["status"] == "VERIFIED"


def test_the_condition_names_the_machine_and_no_answer_text_reaches_an_error(tmp_path):
    text = remote.federation_condition("p", "z", "1")
    assert all(x in text for x in ("project_id == 'p'", "zone == 'z'", "instance_id == '1'"))

    def send(_m, url, _h, _b):
        return (200, {}, b"SECRET-PROOF") if "identity?" in url else (400, {}, b"SECRET-PROOF refused")
    store = remote.RemoteStore(send, "b", remote.InstanceIdentity(send, lambda: 0, "//x"))
    with pytest.raises(remote.StoreError) as exc:
        store.read("receipts/a")
    assert exc.value.kind == remote.UNAUTHENTICATED and "SECRET" not in str(exc.value)


def test_restore_command_reads_a_plain_copy(tmp_path, capsys):
    w = rb.two_days(tmp_path)
    w.night("20261222")
    w.google.export(tmp_path / "copie")
    assert cli.main(["restore", "--export", str(tmp_path / "copie"), "--out", str(tmp_path / "r")]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    wrong = ["--head", "202612:1:" + "0" * 64]
    assert cli.main(["restore", "--export", str(tmp_path / "copie"), "--out", str(tmp_path / "r2"), *wrong]) == 1


def test_a_read_is_pinned_to_the_generation_that_was_listed(tmp_path):
    w = rb.two_days(tmp_path)
    w.night("20261222")
    name = w.names("receipts/")[0]
    snap = mth.Snapshot(w.stores["monitor"], ("receipts/",))
    assert snap.read(name) == w.google.objects[name]["data"]
    w.google.put(name, b"replaced")
    assert snap.read(name) is None and w.stores["monitor"].read(name) == b"replaced"
    with pytest.raises(PermissionError):
        snap.list("lots/")


@pytest.mark.parametrize("which", ["archive_sha256", "manifest_sha256", "ledger"])
def test_no_remote_receipt_while_an_object_of_the_accession_is_altered_in_the_store(tmp_path, which):
    """GPT-MEM1-04 with the remote connector: the object goes bad between its copy and the receipt."""
    w = rb.two_days(tmp_path)
    w.run("producer")
    real, hit = verifier._restorable, []

    def restorable(store, vault, seq):
        if not hit:                                    # the first day only: the second one names no new ledger
            rec = vault.accessions()[seq - 1][0]
            sha = rec["bundle"].get(which) or next(x["sha256"] for x in rec["items"] if x["key"] == "I1_LEDGER")
            w.google.rot(f"mirror/202612/objects/{sha[:2]}/{sha}")
            hit.append(sha)
        real(store, vault, seq)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(verifier, "_restorable", restorable)
        day = w.run("verifier")["months"]["202612"]["days"][0]
    assert (day["state"], day["detail"]) == ("OBJECT_CORRUPT", f"MIRROR:{hit[0]}") and "20261220" not in w.receipts()


def test_a_link_listed_then_gone_is_lost_not_a_crash(tmp_path):
    w = rb.two_days(tmp_path)
    w.night("20261222")
    view = mth.MonthView(mth.Snapshot(w.stores["operator"], ("mirror/",)), "202612")
    name = w.names("mirror/202612/accessions/")[-1]
    w.google.put(name, w.google.objects[name]["data"])         # replaced: the generation that was listed is gone
    assert d.read_chain(view)[2] == "LINK_LOST"
    with pytest.raises(vlt.Refusal) as e:
        verifier._sound_mirror(view, mth.open_vault(mth.MonthView(w.stores["operator"], "202612"), tmp_path / "v", bench.SYN))
    assert str(e.value).endswith(":ABSENT") and e.value.category == verifier.MIRROR_INCOMPLETE
