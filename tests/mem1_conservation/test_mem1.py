"""MEM-1: the bench scenarios T01–T17 run as tests (short synthetic days), plus the private command on a synthetic lot."""
import hashlib
import json
import shutil
import tarfile

import pytest

from research.ex_mkt_02_mem0 import recompute, vault as vlt
from research.mem1_conservation import bench, day as d, page, private
from research.mem1_conservation.store import EXISTS, Store


@pytest.mark.parametrize("ident", bench.SCENARIOS)
def test_scenario(tmp_path, ident):
    obtained, _evidence = bench.SCENARIOS[ident][0](tmp_path)
    assert obtained


def test_store_gives_a_role_no_way_to_overwrite_or_leave_its_prefixes(tmp_path):
    s = Store(tmp_path).role(create=("lots/",), read=("receipts/",))
    s.put_new("lots/a", b"1")
    assert s.put_new("lots/a", b"2") == EXISTS and (tmp_path / "objects/lots/a").read_bytes() == b"1"
    for forbidden in (lambda: s.put_new("receipts/a", b""), lambda: s.read("lots/a"), lambda: s.list("")):
        with pytest.raises(PermissionError):
            forbidden()
    with pytest.raises(vlt.Refusal):
        s.put_new("lots/../receipts/a", b"")
    assert not any(hasattr(s, x) for x in ("delete", "replace", "overwrite"))


def test_a_lot_made_earlier_but_verified_later_does_not_roll_the_vault_ledger_back(tmp_path):
    w = bench.two_days(tmp_path)
    hidden = w.sealed("20261220").rename(tmp_path / "hidden")       # unreadable the first night, back the second
    w.run("producer")
    hidden.rename(w.sealed("20261220"))
    w.observe("20261223", [0])
    assert w.night("20261223")["all_conserved"]                    # the verifier only runs now: 20 (long ledger), 21 (short)
    ledgers = w.vault.knowledge()[0]["I1_LEDGER"]
    assert w.vault.read_object(ledgers[-1]["sha256"]) == w.ledger().read_bytes()


def test_page_says_what_is_late_and_what_to_do(tmp_path):
    _w, views = bench._outage(tmp_path)
    ok, late, back = (page.body(views[x]) for x in ("normal", "panne", "reprise"))
    assert "Toutes les journées attendues sont sauvegardées" in ok and "Toutes les journées attendues" in back
    assert "2 journées ne sont pas sauvegardées" in late and "Le rattrapage est automatique" in late
    assert "Minutes enregistrées : inconnues" in late and "identique" in back


def test_private_command_on_a_synthetic_lot(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "forbid_network", lambda: None)      # an audit hook cannot be removed after the test
    w = bench.World(tmp_path / "w")
    w.observe("20261220", range(1430, 1440))
    w.observe("20261221", range(5))
    lot = tmp_path / "lot"
    lot.mkdir()
    files = {"minutes/20261220.jsonl.gz": ("I1_SEALED_DAY", w.sealed("20261220").read_bytes()),
             "minutes/20261221.jsonl": ("I1_OPEN_DAY", (w.base / "minutes/20261221.jsonl").read_bytes()),
             "ledger.jsonl": ("I1_LEDGER", w.ledger().read_bytes())}
    (lot / "I1-x.tar.gz").write_bytes(d.lot_bytes(bench.SYN, files, w.now, tmp_path))
    w.vault.ingest(lot / "I1-x.tar.gz")
    ref = recompute.recompute(w.vault)
    recompute.write_outputs(ref, tmp_path / "ref")
    with tarfile.open(lot / "MEM0-x.tar.gz", "w:gz") as tar:
        tar.add(w.vault.root, "coffre")
        tar.add(tmp_path / "ref", "rapport")
    names = ("I1-x.tar.gz", "MEM0-x.tar.gz")
    sums = {n: hashlib.sha256((lot / n).read_bytes()).hexdigest() for n in names}
    (lot / "SHA256SUMS").write_text("".join(f"{s}  {n}\n" for n, s in sums.items()))
    expected = {"i1_archive_sha256": sums[names[0]], "result_sha256": ref["result_sha256"], "day": "20261220", "minutes": 10,
                "gz_bytes": len(files["minutes/20261220.jsonl.gz"][1]), "now": ("20261221", "23:59")}
    assert private.run(lot, tmp_path / "out", expected) == 0
    doc = json.loads((tmp_path / "out/validation-privee.json").read_text())
    assert doc["T18"]["status"] == "IDENTICAL" and doc["T03_real"]["copy_of_reference_vault"]["revisions_before_after"] == [1, 1]
    bad = tmp_path / "bad"
    shutil.copytree(lot, bad)
    bench.flip(bad / "I1-x.tar.gz")
    with pytest.raises(vlt.Refusal):
        private.run(bad, tmp_path / "out2", expected)
