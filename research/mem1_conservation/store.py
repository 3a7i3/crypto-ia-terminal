"""Local stand-in for a private object store: exclusive creation, no overwrite and no delete operation at all.

``Store.role(...)`` gives a view limited to name prefixes, so that the bench proves which rights each role needs.
An object appears whole or not at all (temporary file, fsync, exclusive link); an interrupted copy only leaves a
temporary that no listing shows. What a remote store would still have to prove is listed in the contract (§7).
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

from research.ex_mkt_02_mem0 import vault as vlt

CREATED, EXISTS = "CREATED", "EXISTS"


def no_hook(step):
    """Fault injection point used by the bench only; production callers never pass another hook."""


class Store:
    def __init__(self, root, *, create=("",), read=("",), hook=no_hook):
        self.root, self.create, self.readable, self.hook = Path(root), tuple(create), tuple(read), hook
        self.bytes_put = 0

    def role(self, *, create=(), read=(), hook=no_hook):
        return Store(self.root, create=create, read=read, hook=hook)

    def _path(self, name, allowed):
        vlt._safe_name(name)
        if not name.startswith(allowed):
            raise PermissionError(name)
        return self.root / "objects" / name

    def put_new(self, name, data):
        path = self._path(name, self.create)
        if path.exists():
            return EXISTS
        tmp = self.root / "tmp" / uuid.uuid4().hex
        for d in (tmp.parent, path.parent):
            d.mkdir(mode=0o700, parents=True, exist_ok=True)
        with open(tmp, "xb") as f:
            f.write(data[:len(data) // 2])
            f.flush()
            self.hook("copy_partial:" + name)
            f.write(data[len(data) // 2:])
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o400)
        try:
            os.link(tmp, path)
        except FileExistsError:
            return EXISTS
        finally:
            tmp.unlink()
        vlt._fsync_dir(path.parent)
        self.bytes_put += len(data)
        return CREATED

    def read(self, name):
        """Bytes of an object, or None if it does not exist."""
        try:
            return self._path(name, self.readable).read_bytes()
        except FileNotFoundError:
            return None

    def list(self, prefix):
        if not prefix.startswith(self.readable):
            raise PermissionError(prefix)
        base = self.root / "objects"
        top = base / prefix.rpartition("/")[0]
        names = (p.relative_to(base).as_posix() for p in top.rglob("*") if p.is_file()) if top.is_dir() else ()
        return sorted(n for n in names if n.startswith(prefix))
