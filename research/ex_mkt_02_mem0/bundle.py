"""Deterministic bundle writer (the same format the VPS extractor produces): tar + gzip, mtime 0, sorted members."""
from __future__ import annotations

import gzip
import io
import tarfile

from research.ex_mkt_02_mem0 import vault as vlt


def manifest(source, nature, files, *, extracted_at_ms, extracted_at_basis, extractor, meta=None):
    """files: {path: (role, bytes)}."""
    return {"schema": vlt.BUNDLE_SCHEMA, "source": source, "nature": nature, "extracted_at_ms": extracted_at_ms,
            "extracted_at_basis": extracted_at_basis, "extractor": extractor, "meta": meta or {},
            "files": [{"path": p, "role": r, "sha256": vlt.sha256(b), "bytes": len(b)}
                      for p, (r, b) in sorted(files.items())]}


def write(path, source, nature, files, **kw):
    man = manifest(source, nature, files, **kw)
    members = {"bundle.json": vlt.canonical(man), **{p: b for p, (_r, b) in files.items()}}
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name in sorted(members):
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode, info.uid, info.gid = len(members[name]), 0, 0o644, 0, 0
            tar.addfile(info, io.BytesIO(members[name]))
    data = gzip.compress(raw.getvalue(), compresslevel=6, mtime=0)
    vlt._write_new(path, data, 0o444)
    return vlt.sha256(data)
