"""One MEM-0 vault per UTC month, so that no pass, list or replay grows with the age of the archive.

``Snapshot`` lists each prefix once and pins every read to the generation it saw. ``MonthView`` shows one month under
the names that the MEM-1 roles already use, so their rules are applied unchanged. A closed month has an inventory:
name, size, MD5, generation and SHA-256 of every object, the head of its vault, and the SHA-256 of the inventory of
the month before. A late object never enters a closed month: it is reported.
"""
from __future__ import annotations

from pathlib import Path

from research.ex_mkt_02_mem0 import vault as vlt
from research.mem1_conservation import day as d
from research.mem1_conservation.store import no_hook

INVENTORY = "cat-mem1-inventory/1"
GRACE_DAYS = 10                    # I1 erases a day after seven days: nothing can still arrive from it
BY_DAY = ("lots/", "waiting/", "reports/", "rejects/", "receipts/", "report-receipts/")
BY_MONTH = ("mirror/", "replays/")


def month_of(day):
    return day[:6]


def months(expected):
    return sorted({month_of(x) for x in expected})


def prefixes(month):
    # receipts before the mirror: a running verifier writes a receipt after its accession
    return tuple(p + month for p in ("report-receipts/", "receipts/", "lots/", "waiting/", "reports/", "rejects/")) \
        + tuple(p + month + "/" for p in BY_MONTH)


class Snapshot:
    """A store whose lists are taken once. An object absent from its list is absent; a read is pinned to its
    generation. What this process creates is added; its reads are then live."""

    def __init__(self, store, wanted, *, _items=None):
        self.store, self.hook, self.wanted = store, no_hook, tuple(wanted)
        self.items = _items if _items is not None else {
            it["name"]: it for p in self.wanted for it in store.list_items(*((p,) if isinstance(p, str) else p))}
        self._covered = tuple(p if isinstance(p, str) else p[0] for p in self.wanted)

    @property
    def bytes_put(self):
        return self.store.bytes_put

    def role(self, *, create=(), read=(), hook=no_hook):
        out = Snapshot(self.store, self.wanted, _items=self.items)
        out.hook = hook
        return out

    def _known(self, name):
        if not name.startswith(self._covered):
            raise PermissionError(f"NOT_LISTED:{name}")

    def put_new(self, name, data):
        done = self.store.put_new(name, data)
        self.items.setdefault(name, {"name": name, "generation": None, "bytes": None, "md5": None})
        return done

    def read(self, name):
        self._known(name)
        it = self.items.get(name)
        return None if it is None else self.store.read(name, it["generation"])

    def list(self, prefix):
        self._known(prefix)
        return sorted(n for n in self.items if n.startswith(prefix))


class MonthView:
    def __init__(self, store, month):
        self.store, self.month, self.hook = store, month, getattr(store, "hook", no_hook)

    @property
    def bytes_put(self):
        return self.store.bytes_put

    def role(self, **kw):
        return MonthView(self.store.role(**kw), self.month)

    def _in(self, name):
        for p in BY_MONTH:
            if name.startswith(p):
                return f"{p}{self.month}/{name[len(p):]}"
        for p in BY_DAY:
            if name == p:
                return p + self.month
            if name.startswith(p) and not name.startswith(p + self.month):
                raise PermissionError(f"OTHER_MONTH:{name}")
        return name

    def _out(self, name):
        for p in BY_MONTH:
            if name.startswith(p):
                return p + name[len(p) + len(self.month) + 1:]
        return name

    def put_new(self, name, data):
        return self.store.put_new(self._in(name), data)

    def read(self, name):
        return self.store.read(self._in(name))

    def list(self, prefix):
        return [self._out(n) for n in self.store.list(self._in(prefix))]


def fetch(view, dest):
    """Copy the mirrored vault into a new directory. Returns the number of files; judges nothing."""
    dest = Path(dest)
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    names = view.list("mirror/")
    for name in names:
        data = view.read(name)
        if data is None:
            raise vlt.Refusal(vlt.OBJECT_MISSING, name)
        path = dest / name[len("mirror/"):]
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        vlt._write_new(path, data, 0o400)
    if names:
        for sub in ("objects", "accessions", "tmp"):
            (dest / sub).mkdir(mode=0o700, exist_ok=True)
    return len(names)


def open_vault(view, dest, nature, clock_ms=None):
    """The month's vault rebuilt from the store alone, or a new empty one if the complete list shows none."""
    if not fetch(view, dest):
        vlt.init(dest, nature)
    vault = vlt.Vault(dest, clock_ms=clock_ms)
    if vault.nature != nature:
        raise vlt.Refusal(vlt.NATURE_MISMATCH, vault.nature)
    return vault


def inventory_name(month):
    return f"inventory/{month}.json"


def read_inventories(store):
    """({month: (document, sha256)}, {month: reason}): closed months, and those whose inventory cannot be believed."""
    good, bad, previous = {}, {}, None
    for name in store.list("inventory/"):
        month, raw = name[len("inventory/"):-len(".json")], store.read(name)
        try:
            doc = d.unsign(raw or b"")
        except vlt.Refusal:
            doc = {}
        sha = vlt.sha256(raw or b"")
        if doc.get("schema") != INVENTORY or doc.get("month") != month or doc.get("previous_sha256") != previous:
            bad[month] = "INVENTORY_LOST"
        else:
            good[month] = (doc, sha)
        previous = sha
    return good, bad


def close(store, month, *, days, absent, head, previous_sha256, now_ms):
    """Write the inventory of a finished month, after reading every one of its objects once more."""
    objects = []
    for p in prefixes(month):
        for it in store.list_items(p):
            data = store.read(it["name"], it["generation"])
            if data is None or len(data) != it["bytes"]:
                raise vlt.Refusal(vlt.OBJECT_CORRUPT, it["name"])
            objects.append(dict(it, sha256=vlt.sha256(data)))
    doc = {"schema": INVENTORY, "month": month, "closed_at_ms": now_ms, "previous_sha256": previous_sha256,
           "head": head, "days": days, "absent": absent, "objects": sorted(objects, key=lambda x: x["name"])}
    return store.put_new(inventory_name(month), d.signed(doc))
