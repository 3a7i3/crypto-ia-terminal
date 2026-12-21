"""EX-MKT-02 MEM-0: extractor (M1), vault (M2), as-of recompute (M3), Kraken witness (M4), restoration (M5).

Every input here is SYNTHETIC, built with the real I1 archive and the real Kraken dry-run pilots. No network, no VPS.
"""
import calendar
import gzip
import importlib.util
import json
import shutil
import tarfile
from pathlib import Path

import pytest

from observability.meo_observatory import archive as arc
from observability.meo_observatory import policy as pol
from observability.meo_observatory import source as src
from observability.meo_observatory.timing import Observatory
from research.ex_mkt_02_mem0 import bundle, recompute, restore, vault as vlt, witness
from tests.meo_observatory.helpers import hist_doc

ROOT = Path(__file__).resolve().parents[2]
D1 = calendar.timegm((2026, 12, 20, 0, 0, 0)) * 1000
D2 = D1 + 86_400_000
D3 = D2 + 86_400_000
MIN = 60_000
SYN = "SYNTHETIC"


def _load_extractor():
    spec = importlib.util.spec_from_file_location("mem0_extract", ROOT / "research/ex_mkt_02_mem0/vps/extract_readonly.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


EX = _load_extractor()


def rec(minute, nature=SYN, policy=None, rcv_lag=100):
    o = Observatory(src.HISTORICAL, nature, policy)
    o.ingest(src.classify(hist_doc(minute + 500, rcv_lag=rcv_lag), src.HISTORICAL), minute + 600, 0)
    return o.record()


class Clock:
    def __init__(self, t=1_800_000_000_000):
        self.t = t

    def __call__(self):
        self.t += 1000
        return self.t


def i1_base(path, minutes, **kw):
    a = arc.Archive(path, clock_ms=lambda: 1_797_900_000_000).open()
    for m in minutes:
        assert a.append(rec(m, **kw))
    a.close()
    return path


def extract_i1(base, out, nature=SYN):
    source, files, meta = EX.i1(str(base), EX.Budget())
    EX.write_bundle(str(out), source, files, meta, nature)
    return out


def vault(tmp_path, nature=SYN, name="vault"):
    vlt.init(tmp_path / name, nature)
    return vlt.Vault(tmp_path / name, clock_ms=Clock())


# 213 minutes sealed on D1 (I1 installed at 20:27), then the open day D2 (GPT-MEM-01).
D1_MINUTES = [D1 + (1227 + k) * MIN for k in range(213)]


def test_m1_m2_m3_progressive_days_sealed_and_open(tmp_path):
    base = i1_base(tmp_path / "i1", D1_MINUTES + [D2 + k * MIN for k in range(30)])
    v = vault(tmp_path)
    r1 = v.ingest(extract_i1(base, tmp_path / "x1.tar.gz"))
    assert r1["status"] == "ACCEPTED"
    assert dict(r1["items"])["I1_DAY/20261220"] == "NEW" and dict(r1["items"])["I1_DAY/20261221"] == "NEW"
    keys, _ = v.knowledge()
    sealed = keys["I1_DAY/20261220"][-1]
    assert sealed["state"] == "SEALED" and sealed["attest"]["ledger_sealed"] is True
    assert sealed["attest"]["t_sealed_ms"] == 1_797_900_000_000
    out1 = recompute.recompute(v)
    days = {d["day"]: d for d in out1["result"]["populations"]["I1_MINUTES"]["days"]}
    assert days["20261220"]["minutes"]["recorded"] == 213 and "PARTIAL_DAY" in days["20261220"]["flags"]
    assert days["20261220"]["minutes"]["not_recorded"][0]["minutes"] == 1227      # never filled, cause unknown
    assert days["20261221"]["scope"] == "OPEN_DAY" and days["20261221"]["minutes"]["not_recorded"] == []
    assert days["20261221"]["minutes"]["outside_scope"] == 1440 - 30
    assert out1["result"]["times"]["values"]["t_avail"] is None
    assert out1["result"]["decision_reproduction"] == "NOT_CLAIMED"
    assert out1["result"]["populations"]["I1_MINUTES"]["cross_day"]["inference"] == "NOT_PERFORMED"
    # the I1 daily report itself is reused, unchanged
    assert out1["result"]["i1_daily_reports"]["20261220"]["minutes"]["recorded"] == 213

    # Later: the open day grew, then D2 sealed and D3 opened. Each extraction is accepted as it comes.
    a = arc.Archive(base, clock_ms=lambda: 1_797_990_000_000).open()
    for k in range(30, 40):
        a.append(rec(D2 + k * MIN))
    a.close()
    r2 = v.ingest(extract_i1(base, tmp_path / "x2.tar.gz"))
    assert dict(r2["items"])["I1_DAY/20261221"] == "EXTENSION"
    assert {u["key"] for u in r2["unchanged"]} >= {"I1_DAY/20261220"}
    a = arc.Archive(base, clock_ms=lambda: 1_798_000_000_000).open()
    a.append(rec(D3))
    a.close()
    r3 = v.ingest(extract_i1(base, tmp_path / "x3.tar.gz"))
    assert dict(r3["items"])["I1_DAY/20261221"] == "SEAL" and dict(r3["items"])["I1_DAY/20261222"] == "NEW"
    # As-of the first accession: the first result again, bit for bit.
    again = recompute.recompute(v, out1["result"]["params"]["as_of_ms"])
    assert again["result_sha256"] == out1["result_sha256"]
    assert recompute.recompute(v)["result_sha256"] != out1["result_sha256"]
    # Re-extracting the same state is a NO_OP (duplicate refused as a second write).
    assert v.ingest(extract_i1(base, tmp_path / "x4.tar.gz"))["status"] == "NO_OP"
    assert v.verify()["accessions"] == 3


def test_open_day_snapshot_that_rewrites_history_is_a_conflict(tmp_path):
    base = i1_base(tmp_path / "i1", [D2 + k * MIN for k in range(5)])
    v = vault(tmp_path)
    v.ingest(extract_i1(base, tmp_path / "a.tar.gz"))
    raw = (base / "minutes/20261221.jsonl").read_bytes().splitlines(keepends=True)
    (base / "minutes/20261221.jsonl").write_bytes(b"".join(raw[:2] + raw[3:]))     # a minute vanished
    with pytest.raises(vlt.Refusal) as e:
        v.ingest(extract_i1(base, tmp_path / "b.tar.gz"))
    assert e.value.category == vlt.CONFLICT


def test_sealed_day_correction_is_a_new_revision_and_the_original_stays_reproducible(tmp_path):
    base = i1_base(tmp_path / "i1", [D1 + k * MIN for k in range(10)] + [D2])
    v = vault(tmp_path)
    v.ingest(extract_i1(base, tmp_path / "a.tar.gz"))
    first = recompute.recompute(v)
    gz = base / "minutes/20261220.jsonl.gz"
    lines = gzip.decompress(gz.read_bytes()).splitlines(keepends=True)
    fixed = arc.canonical(rec(D1 + 3 * MIN, rcv_lag=3000)).encode() + b"\n"     # a corrected minute
    gz.chmod(0o644)
    gz.write_bytes(arc.gzip_bytes(b"".join(lines[:3] + [fixed] + lines[4:])))
    (base / "ledger.jsonl").unlink()
    with pytest.raises(vlt.Refusal) as e:
        v.ingest(extract_i1(base, tmp_path / "b.tar.gz"))
    assert e.value.category == vlt.CONFLICT
    r = v.ingest(extract_i1(base, tmp_path / "c.tar.gz"),
                 corrections={"I1_DAY/20261220": "minute 00:03 re-emitted by the producer (test)"})
    assert dict(r["items"])["I1_DAY/20261220"] == "CORRECTION"
    keys, _ = v.knowledge()
    revs = keys["I1_DAY/20261220"]
    assert len(revs) == 2 and revs[1]["supersedes_sha256"] == revs[0]["sha256"]
    assert revs[1]["attest"]["ledger_sealed"] is False
    assert recompute.recompute(v, first["result"]["params"]["as_of_ms"])["result_sha256"] == first["result_sha256"]
    later = recompute.recompute(v)
    assert later["result_sha256"] != first["result_sha256"]
    inp = {i["key"]: i for i in later["result"]["inputs"]}["I1_DAY/20261220"]
    assert inp["revision"] == 2 and inp["superseded"] == [revs[0]["sha256"]] and inp["correction_reason"]
    with pytest.raises(vlt.Refusal) as e:                       # a correction nobody needs is refused
        v.ingest(extract_i1(base, tmp_path / "d.tar.gz"), corrections={"I1_DAY/20991231": "x"})
    assert e.value.category == vlt.INPUT_REFUSED


def test_policy_change_and_gaps_are_detected_never_filled(tmp_path):
    other = dict(pol.POLICY, id="meo-venue-policy/test-2",
                 venues={**pol.POLICY["venues"], "mexc": pol.EXCLUDED})
    mins = [D1 + k * MIN for k in range(10)]
    a = arc.Archive(tmp_path / "i1", clock_ms=lambda: 1).open()
    for m in mins[:4]:
        a.append(rec(m))
    for m in mins[6:]:                                         # 00:04 and 00:05 missing
        a.append(rec(m, policy=other))
    a.close()
    v = vault(tmp_path)
    v.ingest(extract_i1(tmp_path / "i1", tmp_path / "a.tar.gz"))
    d = recompute.recompute(v)["result"]["populations"]["I1_MINUTES"]["days"][0]
    assert "POLICY_CHANGE_WITHIN_DAY" in d["flags"] and len(d["policy_segments"]) == 2
    assert {"from": "2026-12-20T00:04:00Z", "to": "2026-12-20T00:05:00Z", "minutes": 2} in d["minutes"]["not_recorded"]
    assert d["venues"]["mexc"]["policies"] == ["ACTIVE", "EXCLUDED_POLICY"]
    assert d["minutes"]["recorded"] == 8


@pytest.mark.parametrize("case", ["duplicate_minute", "schema_v2", "non_canonical", "partial_line"])
def test_day_content_refusals(tmp_path, case):
    base = i1_base(tmp_path / "i1", [D2 + k * MIN for k in range(3)])
    p = base / "minutes/20261221.jsonl"
    lines = p.read_bytes().splitlines(keepends=True)
    if case == "duplicate_minute":
        lines.append(lines[-1])
    elif case == "schema_v2":
        r = json.loads(lines[0])
        r["schema"] = "meo-observatory-minute/2"
        lines[0] = arc.canonical(r).encode() + b"\n"
    elif case == "non_canonical":
        lines[0] = json.dumps(json.loads(lines[0])).encode() + b"\n"
    p.write_bytes(b"".join(lines))
    if case == "partial_line":
        files = {"minutes/20261221.jsonl": ("I1_OPEN_DAY", p.read_bytes()[:-5])}
        out = tmp_path / "x.tar.gz"
        bundle.write(out, "I1", SYN, files, extracted_at_ms=1, extracted_at_basis="TEST", extractor={})
    else:
        out = extract_i1(base, tmp_path / "x.tar.gz")
    with pytest.raises(vlt.Refusal) as e:
        vault(tmp_path).ingest(out)
    assert e.value.category == {"duplicate_minute": vlt.DUPLICATE, "schema_v2": vlt.UNKNOWN_SCHEMA_VERSION,
                                "non_canonical": vlt.INPUT_REFUSED, "partial_line": vlt.INPUT_REFUSED}[case]


def test_real_and_synthetic_never_mix(tmp_path):
    base = i1_base(tmp_path / "i1", [D2])
    with pytest.raises(vlt.Refusal) as e:                      # bundle says SYNTHETIC, vault is OBSERVATION
        vault(tmp_path, "OBSERVATION").ingest(extract_i1(base, tmp_path / "a.tar.gz"))
    assert e.value.category == vlt.NATURE_MISMATCH
    with pytest.raises(vlt.Refusal) as e:                      # bundle lies: records are SYNTHETIC
        vault(tmp_path, "OBSERVATION", "v2").ingest(extract_i1(base, tmp_path / "b.tar.gz", nature="OBSERVATION"))
    assert e.value.category == vlt.NATURE_MISMATCH


def test_ledger_sealed_hash_mismatch_is_refused(tmp_path):
    base = i1_base(tmp_path / "i1", [D1, D2])
    led = base / "ledger.jsonl"
    events = [json.loads(x) for x in led.read_text().splitlines()]
    for e in events:
        if e["event"] == "SEALED":
            e["sha256"] = "0" * 64
    led.write_text("".join(json.dumps(e) + "\n" for e in events))
    with pytest.raises(vlt.Refusal) as e:
        vault(tmp_path).ingest(extract_i1(base, tmp_path / "a.tar.gz"))
    assert e.value.category == vlt.SEALED_HASH_MISMATCH


def _retar(src_path, dst_path, edit):
    with tarfile.open(src_path) as t:
        members = {m.name: t.extractfile(m).read() for m in t.getmembers()}
    edit(members)
    import io
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for n, b in members.items():
            info = tarfile.TarInfo(n)
            info.size = len(b)
            t.addfile(info, io.BytesIO(b))
    dst_path.write_bytes(buf.getvalue())
    return dst_path


@pytest.mark.parametrize("edit,category", [
    (lambda m: m.__setitem__("ledger.jsonl", m["ledger.jsonl"] + b"{}\n"), vlt.BUNDLE_CORRUPT),
    (lambda m: m.__setitem__("extra.txt", b"x"), vlt.BUNDLE_CORRUPT),
    (lambda m: m.__setitem__("../evil", b"x"), vlt.BUNDLE_CORRUPT),
    (lambda m: m.pop("bundle.json"), vlt.BUNDLE_CORRUPT),
])
def test_corrupt_bundles_are_refused_whole(tmp_path, edit, category):
    base = i1_base(tmp_path / "i1", [D1, D2])
    good = extract_i1(base, tmp_path / "a.tar.gz")
    v = vault(tmp_path)
    with pytest.raises(vlt.Refusal) as e:
        v.ingest(_retar(good, tmp_path / "bad.tar.gz", edit))
    assert e.value.category == category
    assert v.verify()["accessions"] == 0 and not list((tmp_path / "vault/objects").rglob("*"))


def test_extractor_refuses_root_existing_output_and_cuts_partial_lines(tmp_path, monkeypatch):
    base = i1_base(tmp_path / "i1", [D2, D2 + MIN])
    with open(base / "minutes/20261221.jsonl", "ab") as f:
        f.write(b'{"partial')                                  # the writer is appending
    monkeypatch.setattr(EX.os, "geteuid", lambda: 0)
    assert EX.main(["i1", "--base", str(base), "--nature", SYN, "--out", str(tmp_path / "o.tar.gz")]) == 2
    monkeypatch.setattr(EX.os, "geteuid", lambda: 1000)
    assert EX.main(["i1", "--base", str(base), "--nature", SYN, "--out", str(base / "o.tar.gz")]) == 2     # inside the source
    assert EX.main(["i1", "--base", str(base), "--nature", SYN, "--out", str(tmp_path / "o.tar.gz")]) == 0
    assert EX.main(["i1", "--base", str(base), "--nature", SYN, "--out", str(tmp_path / "o.tar.gz")]) == 2     # exists
    with tarfile.open(tmp_path / "o.tar.gz") as t:
        man = json.loads(t.extractfile("bundle.json").read())
    assert man["meta"]["open_day_partial_bytes_dropped"] == len(b'{"partial')
    assert man["meta"]["sealed_days"] == [] and man["meta"]["open_days"] == ["20261221"]
    assert vault(tmp_path).ingest(tmp_path / "o.tar.gz")["status"] == "ACCEPTED"


# ---- M4 Kraken witness ------------------------------------------------------------------------------

KDAY = "20261119"
CHOSEN = "20261119T224000Z"       # dry-run start 22:40:00Z; rule slot for 20261119 is 04:30Z


def kraken_captures(tmp_path):
    from observability.radar_composite import kraken_book_pilot as kbp
    from observability.radar_composite import kraken_trade_pilot as ktp
    d = tmp_path / "captures" / KDAY
    assert ktp.dry_run(d / CHOSEN)[1] == 0
    assert kbp.dry_run(d / (CHOSEN + "-book"))[1] == 0
    for decoy in ("20261119T030000Z", "20261119T225500Z"):     # listed sealed slices before / after
        (d / decoy).mkdir()
        shutil.copy(d / CHOSEN / "manifest.json", d / decoy / "manifest.json")
    return tmp_path / "captures"


def test_m4_witness_rule_commitment_extraction_and_replay(tmp_path):
    assert witness.select(["20261119T030000Z", CHOSEN, "20261119T225500Z"], KDAY) == CHOSEN
    caps = kraken_captures(tmp_path)
    v = vault(tmp_path)
    com = tmp_path / "com.tar.gz"
    bundle.write(com, "WITNESS_COMMITMENT", SYN,
                 {f"commitment-{KDAY}.json": ("WITNESS_COMMITMENT", vlt.canonical(witness.commitment(KDAY)))},
                 extracted_at_ms=None, extracted_at_basis="RULE_RECOMPUTATION", extractor={})
    assert v.ingest(com)["status"] == "ACCEPTED"
    source, files, meta = EX.kraken(str(caps), KDAY, [], EX.Budget())
    assert meta["selected"] == [CHOSEN] and meta["listed_sealed_slices"] == 3
    EX.write_bundle(str(tmp_path / "k.tar.gz"), source, files, meta, SYN)
    assert v.ingest(tmp_path / "k.tar.gz")["status"] == "ACCEPTED"
    r1 = witness.replay(v, CHOSEN)
    assert r1["result"]["selection"] == "RANDOM"
    assert r1["result"]["book"]["samples_1hz"] >= 800 and r1["result"]["book"]["states"].get("VALID", 0) > 0
    assert r1["result"]["trades"]["events"] > 0
    assert witness.replay(v, CHOSEN)["result_sha256"] == r1["result_sha256"]


def test_m4_bad_commitment_incident_and_altered_frames(tmp_path):
    bad = dict(witness.commitment(KDAY), slot=0)
    with pytest.raises(vlt.Refusal):
        witness.check_commitment(bad, KDAY)
    caps = kraken_captures(tmp_path)
    v = vault(tmp_path)
    source, files, meta = EX.kraken(str(caps), KDAY, [CHOSEN], EX.Budget())     # no commitment: INCIDENT
    EX.write_bundle(str(tmp_path / "k.tar.gz"), source, files, meta, SYN)
    v.ingest(tmp_path / "k.tar.gz")
    assert witness.replay(v, CHOSEN)["result"]["selection"] == "INCIDENT"
    frames = caps / KDAY / (CHOSEN + "-book") / "frames.bin"
    data = bytearray(frames.read_bytes())
    data[100] ^= 1
    frames.write_bytes(bytes(data))
    source, files, meta = EX.kraken(str(caps), KDAY, [CHOSEN], EX.Budget())
    EX.write_bundle(str(tmp_path / "k2.tar.gz"), source, files, meta, SYN)
    with pytest.raises(vlt.Refusal) as e:
        vault(tmp_path, name="v2").ingest(tmp_path / "k2.tar.gz")
    assert e.value.category == vlt.INPUT_REFUSED and "FRAMES_SHA256_MISMATCH" in e.value.detail


# ---- M5 restoration ---------------------------------------------------------------------------------

@pytest.fixture()
def restored(tmp_path):
    base = i1_base(tmp_path / "i1", [D1 + k * MIN for k in range(20)] + [D2])
    v = vault(tmp_path)
    v.ingest(extract_i1(base, tmp_path / "a.tar.gz"))
    recompute.write_outputs(recompute.recompute(v), tmp_path / "ref")
    return tmp_path, tmp_path / "vault", tmp_path / "ref" / "report.json"


def _code_tree(dst, patch=None):
    for d in ("observability", "research/ex_mkt_02_mem0"):
        shutil.copytree(ROOT / d, dst / d, ignore=shutil.ignore_patterns("__pycache__"))
    if patch:
        p = dst / "research/ex_mkt_02_mem0/recompute.py"
        p.write_text(patch(p.read_text()))
    return dst


def test_m5_copy_restores_identically_in_a_fresh_interpreter(restored):
    tmp, v, ref = restored
    r = restore.drill(v, ref, tmp / "drill")
    assert r["status"] == "IDENTICAL", r


def test_m5_alteration_and_deletion_are_refused(restored):
    tmp, v, ref = restored
    obj = next(p for p in (v / "objects").rglob("*") if p.is_file())
    obj.chmod(0o600)
    data = bytearray(obj.read_bytes())
    data[0] ^= 1
    obj.write_bytes(bytes(data))
    assert restore.drill(v, ref, tmp / "d1")["status"] == "REFUSED:OBJECT_CORRUPT"
    obj.unlink()
    assert restore.drill(v, ref, tmp / "d2")["status"] == "REFUSED:OBJECT_MISSING"
    acc = v / "accessions" / "00000001.json"
    acc.chmod(0o600)
    acc.unlink()
    r = restore.drill(v, ref, tmp / "d3")
    assert r["status"] == "REFUSED:INPUT_REFUSED" and r["detail"] == "NOTHING_KNOWN_AT_AS_OF"


def test_m5_removed_last_accession_is_caught_by_the_reference_head(tmp_path):
    base = i1_base(tmp_path / "i1", [D1 + k * MIN for k in range(5)] + [D2])
    v = vault(tmp_path)
    v.ingest(extract_i1(base, tmp_path / "a.tar.gz"))
    a = arc.Archive(base, clock_ms=lambda: 1).open()
    a.append(rec(D2 + MIN))
    a.close()
    v.ingest(extract_i1(base, tmp_path / "b.tar.gz"))
    recompute.write_outputs(recompute.recompute(v), tmp_path / "ref")
    last = tmp_path / "vault" / "accessions" / "00000002.json"
    last.chmod(0o600)
    last.unlink()
    r = restore.drill(tmp_path / "vault", tmp_path / "ref" / "report.json", tmp_path / "d")
    assert r["status"] == "HEAD_MISMATCH"
    middle = tmp_path / "vault" / "accessions" / "00000001.json"
    middle.rename(tmp_path / "vault" / "accessions" / "00000002.json")
    assert restore.drill(tmp_path / "vault", tmp_path / "ref" / "report.json", tmp_path / "d2")["status"] \
        == "REFUSED:CHAIN_BROKEN"


def test_m5_code_version_change_is_reported(restored):
    tmp, v, ref = restored
    same = _code_tree(tmp / "code1", lambda s: s + "\n# version change without effect\n")
    r = restore.drill(v, ref, tmp / "d1", code_root=same)
    assert r["status"] == "CODE_CHANGED_SAME_RESULT" and r["code_files_changed"] == ["research/ex_mkt_02_mem0/recompute.py"]
    diff = _code_tree(tmp / "code2", lambda s: s.replace("BOOTSTRAP = 2000", "BOOTSTRAP = 1000"))
    assert restore.drill(v, ref, tmp / "d2", code_root=diff)["status"] == "CODE_CHANGED_RESULT_DIFFERS"


def test_chain_break_is_detected(restored):
    tmp, v, ref = restored
    vv = vlt.Vault(v, clock_ms=Clock(2_000_000_000_000))
    base = i1_base(tmp / "i1b", [D3])
    vv.ingest(extract_i1(base, tmp / "b.tar.gz"))
    first = v / "accessions" / "00000001.json"
    first.chmod(0o600)
    rec1 = json.loads(first.read_text())
    rec1["t_known_ms"] += 1
    first.write_bytes(vlt.canonical(rec1))
    with pytest.raises(vlt.Refusal) as e:
        vv.verify()
    assert e.value.category == vlt.CHAIN_BROKEN


def test_cli_and_vault_location_rules(tmp_path):
    from research.ex_mkt_02_mem0.__main__ import main
    assert main(["init", "--vault", str(ROOT / "tmp-vault"), "--nature", SYN]) == 4
    assert not (ROOT / "tmp-vault").exists()
    assert main(["init", "--vault", "relative", "--nature", SYN]) == 4
    assert main(["init", "--vault", str(tmp_path / "v"), "--nature", SYN]) == 0
    assert main(["init", "--vault", str(tmp_path / "v"), "--nature", SYN]) == 4       # not empty
    assert main(["recompute", "--vault", str(tmp_path / "v"), "--out", str(tmp_path / "o")]) == 4


def test_knowledge_time_never_goes_backwards(tmp_path):
    base = i1_base(tmp_path / "i1", [D2])
    v = vault(tmp_path)
    v.ingest(extract_i1(base, tmp_path / "a.tar.gz"))
    late = vlt.Vault(tmp_path / "vault", clock_ms=lambda: 1)            # vault host clock stepped back
    a = arc.Archive(base, clock_ms=lambda: 1).open()
    a.append(rec(D2 + MIN))
    a.close()
    with pytest.raises(vlt.Refusal) as e:
        late.ingest(extract_i1(base, tmp_path / "b.tar.gz"))
    assert e.value.category == vlt.CLOCK_REGRESSION
    v.ingest(extract_i1(base, tmp_path / "c.tar.gz"))
    last = tmp_path / "vault" / "accessions" / "00000002.json"           # forged, chain hashes still valid
    last.chmod(0o600)
    r = json.loads(last.read_text())
    r["t_known_ms"] = 5
    last.write_bytes(vlt.canonical(r))
    with pytest.raises(vlt.Refusal) as e:
        v.verify()
    assert e.value.category == vlt.CHAIN_BROKEN and "T_KNOWN_NOT_STRICTLY_INCREASING" in e.value.detail


def test_m4_slice_that_is_not_the_rule_choice_is_an_incident_witness(tmp_path):
    caps = kraken_captures(tmp_path)
    (caps / KDAY / "20261119T050000Z").mkdir()                        # sealed, after the slot, before CHOSEN
    shutil.copy(caps / KDAY / CHOSEN / "manifest.json", caps / KDAY / "20261119T050000Z" / "manifest.json")
    v = vault(tmp_path)
    com = tmp_path / "com.tar.gz"
    bundle.write(com, "WITNESS_COMMITMENT", SYN,
                 {f"commitment-{KDAY}.json": ("WITNESS_COMMITMENT", vlt.canonical(witness.commitment(KDAY)))},
                 extracted_at_ms=None, extracted_at_basis="RULE_RECOMPUTATION", extractor={})
    v.ingest(com)
    source, files, meta = EX.kraken(str(caps), KDAY, [CHOSEN], EX.Budget())
    EX.write_bundle(str(tmp_path / "k.tar.gz"), source, files, meta, SYN)
    v.ingest(tmp_path / "k.tar.gz")
    r = witness.replay(v, CHOSEN)["result"]
    assert r["selection"] == "INCIDENT" and r["selection_reason"] == "RULE_CHOSE:20261119T050000Z"


def test_m4_slice_id_must_match_the_capture_time(tmp_path):
    caps = kraken_captures(tmp_path)
    for sub in ("", "-book"):
        (caps / KDAY / (CHOSEN + sub)).rename(caps / KDAY / ("20261119T120000Z" + sub))
    source, files, meta = EX.kraken(str(caps), KDAY, ["20261119T120000Z"], EX.Budget())
    EX.write_bundle(str(tmp_path / "k.tar.gz"), source, files, meta, SYN)
    with pytest.raises(vlt.Refusal) as e:
        vault(tmp_path).ingest(tmp_path / "k.tar.gz")
    assert "SLICE_ID_TIME_MISMATCH" in e.value.detail


def test_gpt_mem_04_same_millisecond_accession_is_refused_and_the_cut_never_changes(tmp_path):
    """Counter-example GPT-MEM-04 (66255f1): two accessions at the same t_known_ms changed a past cut."""
    base = i1_base(tmp_path / "i1", [D2])
    v = vlt.Vault(vault(tmp_path).root, clock_ms=lambda: 1_800_000_000_000)        # frozen vault clock
    assert v.ingest(extract_i1(base, tmp_path / "a.tar.gz"))["status"] == "ACCEPTED"
    cut = recompute.recompute(v, 1_800_000_000_000)
    days = cut["result"]["populations"]["I1_MINUTES"]["days"]
    assert days[0]["minutes"]["recorded"] == 1
    assert v.ingest(extract_i1(base, tmp_path / "a2.tar.gz"))["status"] == "NO_OP"  # NO_OP kept
    a = arc.Archive(base, clock_ms=lambda: 1).open()
    a.append(rec(D2 + MIN))
    a.close()
    with pytest.raises(vlt.Refusal) as e:
        v.ingest(extract_i1(base, tmp_path / "b.tar.gz"))
    assert e.value.category == vlt.T_KNOWN_COLLISION
    assert v.verify()["accessions"] == 1                                            # nothing written
    assert recompute.recompute(v, 1_800_000_000_000)["result_sha256"] == cut["result_sha256"]
    later = vlt.Vault(v.root, clock_ms=lambda: 1_800_000_000_001)                   # a moment later
    assert later.ingest(extract_i1(base, tmp_path / "c.tar.gz"))["status"] == "ACCEPTED"
    assert recompute.recompute(later, 1_800_000_000_000)["result_sha256"] == cut["result_sha256"]
    assert recompute.recompute(later)["result"]["populations"]["I1_MINUTES"]["days"][0]["minutes"]["recorded"] == 2


def test_gpt_mem_04_forged_equal_t_known_in_the_chain_is_refused(tmp_path):
    base = i1_base(tmp_path / "i1", [D2])
    v = vault(tmp_path)
    v.ingest(extract_i1(base, tmp_path / "a.tar.gz"))
    a = arc.Archive(base, clock_ms=lambda: 1).open()
    a.append(rec(D2 + MIN))
    a.close()
    v.ingest(extract_i1(base, tmp_path / "b.tar.gz"))
    first = json.loads((v.root / "accessions" / "00000001.json").read_text())
    last = v.root / "accessions" / "00000002.json"
    last.chmod(0o600)
    r = json.loads(last.read_text())
    r["t_known_ms"] = first["t_known_ms"]
    last.write_bytes(vlt.canonical(r))
    with pytest.raises(vlt.Refusal) as e:
        v.verify()
    assert e.value.category == vlt.CHAIN_BROKEN and "T_KNOWN_NOT_STRICTLY_INCREASING" in e.value.detail
