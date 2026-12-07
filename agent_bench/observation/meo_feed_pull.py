"""Copie locale du flux MEO pour l'Expert Agent (É5 V4) — VM agents, GET seulement.

Lit `GET /api/operator/v1/meo/publications` de cat-operators à travers le proxy local déjà en place
(127.0.0.1:8090 → relais GET-only 10.128.0.2:18090) et l'écrit, s'il est valide, dans
`<dest>/feed.json`. N'écrit rien sur l'opérateur. Échec réseau ou flux invalide : le fichier
précédent reste tel quel (l'Expert ne revoit alors rien de nouveau), jamais un flux vide.

L'Expert lui-même reste sans réseau (PrivateNetwork) : seul ce petit transport parle à l'opérateur.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import urllib.request
from pathlib import Path

from observability.operator_api.meo_publications_reader import _strict, check_feed

DEFAULT_URL = "http://127.0.0.1:8090/api/operator/v1/meo/publications"
MAX_BYTES = 8 * 1024 * 1024
TIMEOUT_S = 20


def fetch(url: str = DEFAULT_URL) -> bytes:
    req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    # Pas de proxy d'environnement : seule l'adresse locale est autorisée par l'unité.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=TIMEOUT_S) as resp:
        if resp.status != 200:
            raise ValueError(f"HTTP_{resp.status}")
        body = resp.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("TOO_LARGE")
    return body


def validate(body: bytes) -> dict:
    doc = _strict(body.decode("utf-8"))
    check_feed(doc)
    if doc["evidence_kind"] != "HISTORICAL":
        raise ValueError("NOT_HISTORICAL")
    return doc


def write(dest: Path, body: bytes) -> Path:
    if dest.is_symlink() or not dest.is_dir():
        raise ValueError("DEST_INVALID")
    fd, tmp = tempfile.mkstemp(prefix=".feed.", suffix=".partial", dir=dest)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(body)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o640)
        os.replace(tmp, dest / "feed.json")
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return dest / "feed.json"


def main(argv=None, fetcher=fetch) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m agent_bench.observation.meo_feed_pull")
    ap.add_argument("--dest", required=True)
    ap.add_argument("--url", default=DEFAULT_URL)
    a = ap.parse_args(argv)
    try:
        body = fetcher(a.url)
        doc = validate(body)
        path = write(Path(a.dest), body)
    except (OSError, ValueError, UnicodeError, RecursionError) as exc:
        print(json.dumps({"outcome": "KEPT_PREVIOUS", "reason": (str(exc) or type(exc).__name__)[:80]}))
        return 2
    print(json.dumps({"outcome": "UPDATED", "path": str(path), "publications": len(doc["originals"]),
                      "generated_at": doc["generated_at"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
