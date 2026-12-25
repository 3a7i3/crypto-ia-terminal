"""Independent restoration: from the store alone (or a plain copy of it) into a new directory, month by month.

It needs neither the verifier's vault nor its disk. The expected head comes from the monitor's journal, which the
verifier cannot write, or from the operator; without one the result is ``HEAD_NOT_PROVEN``, never a success.
"""
from __future__ import annotations

import json
from pathlib import Path

from research.ex_mkt_02_mem0 import vault as vlt
from research.mem1_conservation import cloud, day as d, months as mth, verifier
from research.mem1_conservation.monitor import REPLAY_OK
from research.mem1_conservation.remote import StoreError, md5

OK = "RESTORED"


class Export:
    """A plain directory copy of the bucket (offline archive), read like the store itself."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise SystemExit("REFUS : copie du stockage introuvable")

    def read(self, name, _generation=None):
        vlt._safe_name(name)
        path = self.root / name
        return path.read_bytes() if path.is_file() and not path.is_symlink() else None

    def list_items(self, prefix, after=None):
        names = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())
        found = [n for n in names if n.startswith(prefix) and (after is None or n >= after)]
        return [{"name": n, "generation": None, "bytes": len(b), "md5": md5(b)} for n in found for b in (self.read(n),)]

    def list(self, prefix):
        return [it["name"] for it in self.list_items(prefix)]


def restore(store, out, *, heads=None, only=None):
    """Restore and prove every month held by the store. ``heads``: {month: {"seq", "sha256"}} from the operator."""
    out = Path(out)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    held, bad = mth.read_inventories(store)
    entry, _sha = cloud._journal(store)
    expected = dict((entry or {}).get("heads", {}), **{m: doc["head"] for m, (doc, sha) in held.items()
                                                       if (entry or {}).get("inventories", {}).get(m) == sha}, **(heads or {}))
    found = sorted({it["name"].split("/")[1] for it in store.list_items("mirror/")} | set(expected) | set(bad))
    rows = {}
    for month in found if only is None else [m for m in found if m in only]:
        try:
            rows[month] = {"status": bad[month]} if month in bad else _month(store, out / month, month, held, expected.get(month))
        except vlt.Refusal as exc:
            rows[month] = {"status": f"REFUSED:{exc.category}", "detail": exc.detail}
        except StoreError as exc:
            rows[month] = {"status": f"STORE:{exc.kind}", "detail": exc.detail}
    doc = {"schema": "cat-mem1-restoration/1", "ok": bool(rows) and all(r["status"] == OK for r in rows.values()), "months": rows}
    (out / "restauration.json").write_text(json.dumps(doc, indent=1, sort_keys=True))
    return doc


def _month(store, out, month, held, head):
    view = mth.MonthView(mth.Snapshot(store, mth.prefixes(month)), month)
    files = mth.fetch(view, out / "coffre")
    vault = vlt.Vault(out / "coffre")
    proof, chain = vault.verify(), {rec["seq"]: sha for rec, sha in vault.accessions()}
    row = {"files": files, "head": {"seq": proof["head_seq"], "sha256": proof["head_sha256"]}, "expected_head": head,
           "objects_checked": proof["objects_checked"]}
    if head is None:
        return dict(row, status="HEAD_NOT_PROVEN")
    if chain.get(head["seq"]) != head["sha256"] or (month in held and row["head"] != head):
        return dict(row, status="HEAD_MISMATCH")
    if any(chain.get(seq) != sha for seq, sha in d.receipted_links(view).items()):
        return dict(row, status="RECEIPT_WITHOUT_LINK")
    if month in held:
        for it in held[month][0]["objects"]:
            if vlt.sha256(store.read(it["name"]) or b"") != it["sha256"]:
                return dict(row, status="INVENTORY_MISMATCH", detail=it["name"])
    days = {}
    for name in view.list("receipts/"):
        receipt, _damaged = d.load_signed(view, name)
        if receipt is None:
            return dict(row, status="RECEIPT_DAMAGED", detail=name)
        vault.read_object(receipt["gz_sha256"])
        days[receipt["day"]] = receipt["gz_sha256"]
    references = view.list("replays/reference-")
    row.update(days=days, current=None, historical=None)
    if not references or references[-1] != f"replays/reference-{row['head']['seq']:08d}.json":
        return dict(row, status="HEAD_WITHOUT_REFERENCE")  # a deposit newer than the last nightly restoration
    row["current"] = verifier._drill(out / "coffre", view.read(references[-1]), out / "actuel")
    if len(references) > 1:
        row["historical"] = verifier._drill(out / "coffre", view.read(references[-2]), out / "anterieur")
    wrong = next((x["status"] for x in (row["current"], row["historical"]) if x and x["status"] not in REPLAY_OK), None)
    return dict(row, status=wrong or OK)
