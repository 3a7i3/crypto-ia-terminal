"""Lecture de l'état du coffre publié par observability.key_vault : jamais une clé, jamais un chemin."""

from __future__ import annotations

import os
import time
from pathlib import Path

from observability.key_vault import valid
from observability.runtime_service_artifact import read_document

PATH_ENV = "OPERATOR_KEY_VAULT_PATH"
DEFAULT_PATH = "/run/cat-coffre/etat.json"
STALE_AFTER_S = 900  # trois publications de cinq minutes
MAX_BYTES = 65_536


def read_keys(*, now_fn=time.time):
    """(document, None) ou (None, code d'erreur)."""
    try:
        doc, _ = read_document(Path(os.getenv(PATH_ENV) or DEFAULT_PATH), max_bytes=MAX_BYTES)
    except FileNotFoundError:
        return None, "KEY_VAULT_NOT_INSTALLED"
    except (OSError, ValueError, TypeError, RecursionError):
        return None, "KEY_VAULT_INVALID"
    age = now_fn() - doc["observed_s"] if valid(doc) else None
    if age is None or age < -60:
        return None, "KEY_VAULT_INVALID"
    return {"schema": "cat.operator.key-vault/1", "status": "STALE" if age > STALE_AFTER_S else "FRESH",
            "age_s": max(0, int(age)), "keys": doc["keys"]}, None  # fmt: skip
