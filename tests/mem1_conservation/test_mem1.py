"""MEM-1: the bench scenarios T01–T17 run as tests (short synthetic days), plus the private command on a synthetic lot."""
import hashlib
import json
import shutil
import tarfile

import pytest

from observability.meo_observatory import report as i1report
from research.ex_mkt_02_mem0 import recompute, vault as vlt
from research.mem1_conservation import bench, day as d, page, private, verifier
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


# ---- GPT-MEM1-02: the last accession of the remote vault ---------------------------------------------------

def _two_nights(tmp_path):
    """One day conserved and restored, then a second one. The second accession is the newest remote link."""
    w = bench.World(tmp_path)
    w.observe("20261220")
    w.observe("20261221", [0])
    w.night("20261221", report=False)
    assert _replay(w)["status"] == "IDENTICAL"
    cut = recompute.recompute(w.vault)
    w.observe("20261221", range(1, 6))
    w.observe("20261222", [0])
    assert w.night("20261222", report=False)["all_clear"]
    return w, cut, w.store.root / "objects/mirror/accessions/00000002.json"


def _replay(w):
    w.now += 1000
    return verifier.replay(w.store, w.vault, w.root / f"replay-{w.now}", now_ms=w.now)


def _look(w):
    w.now += 1000
    return w.run("monitor")


def _cut_is_stable(w, cut):
    return recompute.recompute(w.vault, cut["result"]["params"]["as_of_ms"])["result_sha256"] == cut["result_sha256"]


@pytest.mark.parametrize("harm", ["lost", "altered", "altered_but_well_formed"])
def test_newest_link_lost_or_altered_is_seen_at_the_first_check_and_until_restored(tmp_path, harm):
    w, cut, link = _two_nights(tmp_path)
    good = link.read_bytes()
    link.chmod(0o600)
    if harm == "lost":
        link.unlink()
    elif harm == "altered":
        bench.flip(link)
    else:
        link.write_bytes(vlt.canonical(dict(json.loads(good), t_known_ms=json.loads(good)["t_known_ms"] + 1)))
    reason = "LINK_LOST" if harm == "lost" else "LINK_ALTERED"
    s = _look(w)                                       # the monitor alone: neither verifier nor replay has run again
    assert not s["all_conserved"] and s["incidents"]["CHAIN"]["reason"] == reason
    assert [(x["status"], x["reason"]) for x in s["days"]] == [("VERIFIED", None), ("DEGRADED", reason)]
    r = _replay(w)                                     # the first replay, not the next one
    assert r["status"] not in ("IDENTICAL", "CODE_CHANGED_SAME_RESULT") and r["last_day"] is None
    assert r["head"] == {"seq": 2, "sha256": vlt.sha256(good)} and r["current"]["status"] == r["status"]
    if harm != "altered":
        assert r["historical"]["status"] == "IDENTICAL"      # the old cut alone still passes, and is reported apart
    assert w.store.list("replays/reference-") == ["replays/reference-00000001.json"]     # nothing unproven is promoted
    if harm == "lost":
        w.now += 1000
        w.run("verifier")                              # copies the missing link again by itself
    else:
        w.now += 1000
        assert w.run("verifier")["vault"]["ok"] is False and link.read_bytes() != good   # never overwritten
        link.write_bytes(good)                         # the operator puts the true link back
        w.now += 1000
        w.run("verifier")
    assert link.read_bytes() == good
    s = _look(w)
    assert s["unresolved"] == [] and not s["all_conserved"] and s["incidents"]["CHAIN"]["reason"] == "RESTORATION_DUE"
    r = _replay(w)
    assert r["status"] == r["current"]["status"] == r["historical"]["status"] == "IDENTICAL" and r["last_day"] == "20261221"
    assert _look(w)["all_clear"] and _cut_is_stable(w, cut)
    assert "replays/reference-00000002.json" in w.store.list("replays/")


def test_verifier_vault_restored_from_a_truncated_mirror_adds_nothing(tmp_path):
    w, _cut, link = _two_nights(tmp_path)
    link.unlink()
    (w.vault.root / "accessions/00000002.json").unlink()         # both copies forgot the receipted accession
    w.observe("20261222", range(1, 6))
    w.observe("20261223", [0])
    s = w.night("20261223", report=False)
    assert s["incidents"]["VAULT"]["reason"] == "VAULT_BEHIND_RECEIPTS" and not link.exists()
    assert w.vault.verify()["accessions"] == 1 and "20261222" not in w.receipts()
    assert _replay(w)["status"] == "REFUSED:VAULT_BEHIND_RECEIPTS"


# ---- GPT-MEM1-03: the daily report against the sealed minutes ------------------------------------------------

def _late_report(tmp_path, change):
    w = bench.World(tmp_path)
    w.observe("20261220")
    w.observe("20261221", [0])
    w.night("20261221", report=False)
    w.report("20261220")
    good = {x: (w.base / f"reports/20261220.{x}").read_bytes() for x in ("json", "md")}
    change(w.base / "reports")
    return w, good


def _send(w):
    w.now += 1000
    w.run("producer")
    w.now += 1000
    said = w.run("verifier")["reports"]
    return said, _look(w)


def _wrong_btc(reports):
    doc = json.loads((reports / "20261220.json").read_bytes())
    btc = doc["coverage_by_asset_active_venues"]["BTC"]
    assert btc["num"] > 0
    btc["num"] = 0
    (reports / "20261220.json").write_bytes(vlt.canonical(doc))


def _wrong_markdown(reports):
    (reports / "20261220.md").write_bytes((reports / "20261220.md").read_bytes() + b"x")


@pytest.mark.parametrize("change,part", [(_wrong_btc, "json"), (_wrong_markdown, "md")])
def test_report_that_differs_from_the_minutes_is_kept_apart_until_the_right_one_comes(tmp_path, change, part):
    w, good = _late_report(tmp_path, change)
    receipt = w.receipts()["20261220"]
    said, s = _send(w)
    assert [x["state"] for x in said] == ["REPORT_MISMATCH"] and said[0]["detail"].endswith(":" + part)
    day = s["days"][0]
    assert day["status"] == "VERIFIED" and s["all_conserved"] and not s["all_clear"] and not day["report"]
    assert s["incidents"]["REPORT/20261220"]["reason"] == "REPORT_MISMATCH"
    assert not w.store.list("report-receipts/") and len(w.store.list("reports/20261220/")) == 1
    assert not [k for k in w.vault.knowledge()[0] if k.startswith("I1_REPORT/")]
    assert "un rapport est à examiner" in page.body(s) and "rapport reçu, non validé" in page.body(s)
    _send(w)
    assert len(w.alerts("ALERT")) == 1 and len(w.store.list("reports/20261220/")) == 1       # no repetition
    for ext, data in good.items():
        (w.base / f"reports/20261220.{ext}").write_bytes(data)
    for _ in range(2):
        said, s = _send(w)
    assert s["all_clear"] and s["days"][0]["report"] and s["days"][0]["report_copies"] == 2
    assert sorted(x["state"] for x in said) == ["REPORT_MISMATCH", "REPORT_VERIFIED"]
    assert len(w.store.list("report-receipts/")) == 1 and w.receipts()["20261220"] == receipt
    held = w.vault.knowledge()[0]["I1_REPORT/20261220.json"]
    assert len(held) == 1 and w.vault.read_object(held[0]["sha256"]) == good["json"]
    assert len(w.alerts("RECOVERY")) == 1


def test_wrong_version_after_a_verified_report_is_kept_and_shown_without_replacing_it(tmp_path):
    w, good = _late_report(tmp_path, lambda reports: None)
    assert _send(w)[1]["days"][0]["report"]
    _wrong_btc(w.base / "reports")
    _said, s = _send(w)
    assert s["days"][0]["report"] and s["days"][0]["report_copies"] == 2 and "une autre version gardée à part" in page.body(s)
    held = w.vault.knowledge()[0]["I1_REPORT/20261220.json"]
    assert len(held) == 1 and w.vault.read_object(held[0]["sha256"]) == good["json"]


def test_report_of_an_unknown_version_is_said_unverified(tmp_path):
    def other(reports):
        doc = dict(json.loads((reports / "20261220.json").read_bytes()), schema="meo-observatory-daily/2")
        assert doc["schema"] != i1report.SCHEMA
        (reports / "20261220.json").write_bytes(vlt.canonical(doc))
    w, _good = _late_report(tmp_path, other)
    said, s = _send(w)
    assert said[0]["state"] == "REPORT_VERSION_UNKNOWN" and not s["days"][0]["report"] and not w.store.list("report-receipts/")
    assert "contenu non vérifié" in page.body(s) and s["all_conserved"]
