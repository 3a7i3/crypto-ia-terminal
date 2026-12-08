"""Encodage canonique et empreintes : une même entrée donne toujours les mêmes octets."""

from __future__ import annotations

import hashlib
import json


def encode(obj) -> bytes:
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
