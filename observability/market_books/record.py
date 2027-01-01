"""Historique sur disque : un fichier par crypto et par heure UTC, une ligne JSON par relevé, compressé une fois l'heure close.

Première ligne : ``{"schema", "symbol", "hour_ms", "unit", ...}``. Ensuite, dans l'ordre d'écriture :

- ``["b", lu, exchange, heure_exchange, achat, achat_usdt, vente, vente_usdt, pression, messages, premier, achats, ventes, reçu]`` :
  un carnet par seconde ; ``premier`` × ``unit`` est le bas de la première tranche, montants en USDT ; ``reçu`` est l'heure où la
  machine a lu le dernier message appliqué ;
- ``["t", heure_exchange, exchange, prix, usdt, achat, nombre, reçu, id, dernier_id]`` : transactions ; ``dernier_id`` : nul sauf si
  plusieurs exécutions sont réunies ;
- ``["o", lu, exchange, quoi]`` et ``["x", lu, exchange, quoi, raison]`` : lecture ouverte, lecture fermée (``carnet`` ou ``transactions``).
  Une fermeture des transactions ajoute ``dernière_heure_exchange, dernière_réception`` ;
- ``["m", lu, exchange, quoi, raison, nombre]`` : relevés manqués avant cette heure, ou doublons écartés ;
- ``["c", lu, exchange, bas, haut]`` : horloge de l'exchange moins celle de la machine, en ms, entre ces deux bornes.

``market-books/1`` n'a ni ``m``, ni ``c``, ni ``reçu``, ni numéros : ses lignes ``b`` ont 13 champs, ses ``t`` 7, ses ``x`` 5. Les deux
formats se lisent, et les champs communs gardent leur place.

Entre ``x`` et ``o``, rien n'est connu : ce n'est pas un marché calme.
"""

from __future__ import annotations

import gzip
import json
import os
import shutil
from collections.abc import Iterator
from pathlib import Path

HOUR_MS = 3_600_000
LATE_MS = 60_000
SCHEMA = "market-books/2"
READABLE = ("market-books/1", SCHEMA)


class Journal:
    """Écrit les lignes d'une crypto. Un redémarrage reprend le fichier de l'heure en cours."""

    def __init__(self, folder: Path, head: dict):
        self.folder, self.head = folder, {"schema": SCHEMA, **head}
        self.folder.mkdir(parents=True, exist_ok=True)
        self._hour: int | None = None
        self._file = None

    def write(self, at_ms: int, rows: list[list]) -> int:
        hour = at_ms // HOUR_MS * HOUR_MS
        if hour != self._hour:
            self.close()
            path = self.folder / f"{hour}.jsonl"
            cut = path.exists() and path.stat().st_size > 0
            self._file, self._hour = path.open("ab"), hour
            if cut:
                self._file.write(b"\n")  # une ligne coupée par un arrêt brutal reste seule
            self._file.write(_line({**self.head, "hour_ms": hour}))
        raw = b"".join(map(_line, rows))
        self._file.write(raw)
        self._file.flush()
        return len(raw)

    def close(self) -> None:
        if self._file:
            self._file.close()
        self._file = self._hour = None


def _line(row) -> bytes:
    return json.dumps(row, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def pack(root: Path, now_ms: int) -> int:
    """Compresse les heures closes ; l'original n'est retiré qu'une fois la copie relue en entier."""
    done = 0
    for path in sorted(root.glob("*/*.jsonl")):
        if not path.stem.isdigit() or int(path.stem) + HOUR_MS + 60_000 > now_ms:
            continue
        # Un arrêt entre la copie et le retrait laisse les deux : la copie est refaite.
        target, draft = path.with_suffix(".jsonl.gz"), path.with_name(f".{path.name}.gz")
        with path.open("rb") as source, gzip.open(draft, "wb", compresslevel=5) as out:
            shutil.copyfileobj(source, out, 1 << 20)
        with gzip.open(draft, "rb") as copy:
            size = sum(len(piece) for piece in iter(lambda: copy.read(1 << 20), b""))
        if size != path.stat().st_size:
            draft.unlink()
            raise OSError("copie compressée incomplète")
        with draft.open("rb") as copy:
            os.fsync(copy.fileno())
        draft.chmod(0o644)
        draft.replace(target)
        path.unlink()
        done += 1
    return done


def prune(root: Path, oldest_ms: int) -> None:
    for path in root.glob("*/*.jsonl*"):
        stem = path.name.split(".")[0]
        if stem.isdigit() and int(stem) + HOUR_MS <= oldest_ms:
            path.unlink(missing_ok=True)


def read(root: Path, symbol: str, start_ms: int, end_ms: int) -> Iterator[dict | list]:
    """Rejoue l'historique : en-têtes puis lignes lues entre les deux heures. Une ligne coupée est sautée, jamais réparée.

    Une transaction peut arriver après son heure : elle est cherchée jusqu'à ``LATE_MS`` plus loin."""
    for hour in range(start_ms // HOUR_MS * HOUR_MS, end_ms + LATE_MS, HOUR_MS):
        path = root / symbol / f"{hour}.jsonl"
        packed = path.with_suffix(".jsonl.gz")
        if not path.exists() and not packed.exists():
            continue
        with path.open("rb") if path.exists() else gzip.open(packed, "rb") as rows:
            for raw in rows:
                try:
                    row = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    if row.get("schema") not in READABLE:
                        raise ValueError("schéma inconnu")
                    if hour < end_ms:
                        yield row
                elif start_ms <= row[1] < end_ms:
                    yield row
                elif row[0] == "b" and row[1] >= end_ms + LATE_MS:
                    return
