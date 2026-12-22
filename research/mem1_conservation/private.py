"""Validation on the operator's real pieces (T03 real part, T18). Reads the originals, writes only under ``--out``.

Expected in ``--lot``: SHA256SUMS, I1-*.tar.gz (a MEM-0 I1 bundle) and MEM0-*.tar.gz (a vault and its report.json).
"""
from __future__ import annotations

import json
import shutil
import tarfile
import time
from pathlib import Path

from research.ex_mkt_02_mem0 import recompute, restore, vault as vlt
from research.mem1_conservation import bench, day as d, monitor, producer, verifier
from research.mem1_conservation.store import Store

EXPECTED = {"i1_archive_sha256": "6ae2e77304ea023bb46237ede63fbef2240410706afd3d0178fef5d29d1d7ea2",
            "result_sha256": "a675592c8ca9a8a799f49f5cc8c123bd8e30eb7bb4b491eafbee15ad48c7b14e",
            "day": "20261220", "minutes": 213, "gz_bytes": 123333, "now": ("20261221", "23:59")}


def _checked(lot):
    """Every file but the manifest is listed and carries the listed SHA-256."""
    sums = {}
    for line in (lot / "SHA256SUMS").read_text().splitlines():
        if line.strip():
            sha, name = line.split(maxsplit=1)
            sums[name.lstrip("*").removeprefix("./")] = sha
    for name, sha in sums.items():
        path = lot / vlt._safe_name(name)
        if path.is_symlink() or vlt.sha256(path.read_bytes()) != sha:
            raise vlt.Refusal(vlt.BUNDLE_CORRUPT, f"SHA256SUMS:{name}")
    return sums


def _extract(archive, target):
    """Regular files and directories only, inside a new directory."""
    target.mkdir(mode=0o700)
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        for m in members:
            vlt._safe_name(m.name.removeprefix("./").rstrip("/") or "root")
            if not (m.isreg() or m.isdir()):
                raise vlt.Refusal(vlt.BUNDLE_CORRUPT, f"NOT_A_REGULAR_FILE:{m.name}")
        tar.extractall(target, members=members, filter="data")
    return target


def _one(paths, what):
    paths = sorted(paths)
    if len(paths) != 1:
        raise vlt.Refusal(vlt.INPUT_REFUSED, f"{what}:{len(paths)}")
    return paths[0]


def run(lot, out, expected=EXPECTED):
    bench.forbid_network()
    lot, out = Path(lot).resolve(), Path(out).resolve()
    if d.ROOT in out.parents or lot == out or lot in out.parents:
        raise SystemExit("REFUS : la sortie doit être hors du dépôt et hors du lot")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    sums = _checked(lot)
    i1_archive = _one((lot / n for n in sums if Path(n).name.startswith("I1-")), "I1_ARCHIVE")
    base = _extract(i1_archive, out / "i1")
    nature = json.loads((base / "bundle.json").read_bytes())["nature"]
    held = _extract(_one((lot / n for n in sums if Path(n).name.startswith("MEM0-")), "MEM0_ARCHIVE"), out / "mem0")
    vault_dir = _one(held.rglob("vault.json"), "VAULT").parent
    references = [p for p in held.rglob("report.json") if json.loads(p.read_bytes())["result_sha256"] == expected["result_sha256"]]
    reference = _one(references, "REFERENCE_REPORT")

    t = time.monotonic()
    drill = restore.drill(vault_dir, reference, out / "restored")
    t18 = {"status": drill["status"], "result_sha256": drill.get("result_sha256"), "seconds": round(time.monotonic() - t, 2)}
    t18["ok"] = drill["status"] in monitor.REPLAY_OK and drill["result_sha256"] == expected["result_sha256"]

    now, results = d.at(*expected["now"]), {}
    for name in ("new_vault", "copy_of_reference_vault"):
        root = out / name
        if name == "new_vault":
            vlt.init(root / "vault", nature)
        else:
            shutil.copytree(vault_dir, root / "vault")
        vault, store = vlt.Vault(root / "vault"), Store(root / "store")
        before = len(vault.knowledge()[0].get(f"I1_DAY/{expected['day']}", []))
        producer.run(base, store, start=expected["day"], nature=nature, now_ms=now)
        verifier.run(store, vault, start=expected["day"], now_ms=now)
        state = monitor.check(store, root / "monitor", start=expected["day"], now_ms=now)
        receipt, _bad = d.load_signed(store, f"receipts/{expected['day']}.json")
        revisions = vault.knowledge()[0].get(f"I1_DAY/{expected['day']}", [])
        ok = bool(receipt) and state["all_conserved"] and receipt["coverage"]["recorded"] == expected["minutes"] \
            and receipt["gz_bytes"] == expected["gz_bytes"] and len(store.list("receipts/")) == 1 \
            and len(revisions) == max(before, 1)
        results[name] = {"ok": ok, "receipt": receipt, "day_status": state["days"][0]["status"],
                         "reason": state["days"][0]["reason"], "revisions_before_after": [before, len(revisions)]}
        if name != "new_vault":
            as_of = json.loads(reference.read_bytes())["result"]["params"]["as_of_ms"]
            again = recompute.recompute(vault, as_of)["result_sha256"]
            results[name].update(result_at_reference_cut=again, ok=ok and again == expected["result_sha256"])
    doc = {"schema": "cat-mem1-private/1", "nature": nature, "sha256sums": sums,
           "i1_archive_is_the_expected_one": vlt.sha256(i1_archive.read_bytes()) == expected["i1_archive_sha256"],
           "T03_real": results, "T18": t18, "originals_unchanged": _checked(lot) == sums}
    doc["ok"] = doc["i1_archive_is_the_expected_one"] and t18["ok"] and all(r["ok"] for r in results.values())
    (out / "validation-privee.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False))
    print(json.dumps(doc, indent=1, ensure_ascii=False))
    return 0 if doc["ok"] else 1
