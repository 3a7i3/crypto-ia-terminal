"""Coffre des clés d'exchanges : publie l'état de chaque clé, jamais la clé.

Lancé par ``cat-coffre.service`` (root, sans réseau). Les fichiers de clés ne sont pas ouverts : seuls leur présence, leur
date et leurs droits sont regardés. La dernière lecture vient de l'état publié par le service qui utilise la clé ; aucun
texte de ce service n'est recopié, seulement des heures.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

SCHEMA = "cat.key-vault/1"
STATES = ("ABSENT", "PRESENT", "UNSAFE")
# « demo » et « real » sont prévus par le format ; aucune clé de ce type n'est inscrite au registre.
ENVIRONMENTS = ("data", "demo", "real")
RIGHTS = ("public_data", "read_account", "trade")
MAX_BYTES = 1_048_576
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")


class Key(NamedTuple):
    id: str
    label: str
    purpose: str
    environment: str
    rights: str
    service: str
    file: str  # chemin sur la machine, jamais publié
    live: str  # état publié par le service, clé « shared »


KEYS = (
    Key("coinalyze", "Coinalyze", "Positions, coût et liquidations de Binance et Bybit", "data", "public_data",
        "cat-market-tape", "/etc/cat-market-tape/coinalyze.key", "/run/cat-market-tape/etat.json"),
)  # fmt: skip


def file_state(path: Path, owner: int = 0) -> tuple[str, int | None]:
    """État et date du fichier, sans l'ouvrir. ``UNSAFE`` : un autre compte que root peut l'atteindre."""
    try:
        found, folder = os.lstat(path), os.lstat(path.parent)
    except FileNotFoundError:
        return "ABSENT", None
    safe = (
        stat.S_ISREG(found.st_mode) and found.st_uid == owner and not found.st_mode & 0o077
        and stat.S_ISDIR(folder.st_mode) and folder.st_uid == owner and not folder.st_mode & 0o077
    )  # fmt: skip
    return ("PRESENT" if safe else "UNSAFE"), int(found.st_mtime)


def _ms(value) -> int | None:
    return value if type(value) is int and 0 <= value < 2**53 else None


def last_use(path: Path) -> tuple[int | None, int | None]:
    """Dernière lecture réussie par toutes les sources, et dernière erreur, en millisecondes."""
    try:
        with open(path, "rb") as source:
            raw = source.read(MAX_BYTES + 1)
        rows = json.loads(raw)["shared"] if len(raw) <= MAX_BYTES else None
        rows = list(rows.values())
        read = [_ms(row["read_ms"]) for row in rows]
        failed = [_ms(row["error"][0]) for row in rows if row["error"]]
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
        return None, None
    return (min(read) if read and None not in read else None), max((ms for ms in failed if ms is not None), default=None)


def collect(keys=KEYS, *, now: float, owner: int = 0) -> dict:
    rows = []
    for key in keys:
        state, added = file_state(Path(key.file), owner)
        read_ms, error_ms = last_use(Path(key.live)) if state != "ABSENT" else (None, None)
        rows.append({
            "id": key.id, "label": key.label, "purpose": key.purpose, "environment": key.environment, "rights": key.rights,
            "service": key.service, "state": state, "added_s": added, "read_ms": read_ms, "error_ms": error_ms,
        })  # fmt: skip
    return {"schema": SCHEMA, "observed_s": int(now), "keys": rows}


def _optional(value) -> bool:
    return value is None or (type(value) is int and 0 <= value < 2**53)


def valid(doc) -> bool:
    fields = {"id", "label", "purpose", "environment", "rights", "service", "state", "added_s", "read_ms", "error_ms"}
    if type(doc) is not dict or set(doc) != {"schema", "observed_s", "keys"} or doc["schema"] != SCHEMA:
        return False
    if type(doc["observed_s"]) is not int or type(doc["keys"]) is not list or len(doc["keys"]) > 32:
        return False
    for row in doc["keys"]:
        if type(row) is not dict or set(row) != fields:
            return False
        if not all(type(row[name]) is str and 0 < len(row[name]) <= 120 for name in ("id", "label", "purpose", "service")):
            return False
        if not _ID.fullmatch(row["id"]) or row["state"] not in STATES:
            return False
        if row["environment"] not in ENVIRONMENTS or row["rights"] not in RIGHTS:
            return False
        if not all(_optional(row[name]) for name in ("added_s", "read_ms", "error_ms")):
            return False
        if (row["state"] == "ABSENT") != (row["added_s"] is None):
            return False
    return len({row["id"] for row in doc["keys"]}) == len(doc["keys"])


def publish(doc: dict, out: Path) -> None:
    if not valid(doc):
        raise ValueError("INVALID_DOCUMENT")
    handle, name = tempfile.mkstemp(dir=out.parent, prefix=f".{out.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as target:
            json.dump(doc, target, ensure_ascii=False)
            os.fchmod(target.fileno(), 0o644)
        os.replace(name, out)
    except BaseException:
        os.unlink(name)
        raise


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    publish(collect(now=time.time()), parser.parse_args().out)


if __name__ == "__main__":
    main()
