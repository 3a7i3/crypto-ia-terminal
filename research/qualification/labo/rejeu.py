"""Rejeu : ce que la machine savait à un instant, contrôle d'un historique, et recherche de fuites du futur.

Le fichier est écrit dans l'ordre où la machine a appris les choses. Le couper à un instant donne donc ce qu'elle savait alors : c'est
l'horloge virtuelle, sans hypothèse sur les retards.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path

from observability.market_books.record import HOUR_MS

AHEAD_MS = 1_000


def empreinte(path: Path) -> str:
    """SHA-256 du contenu décompressé : la même heure donne la même empreinte, compressée ou non."""
    digest = hashlib.sha256()
    with gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb") as rows:
        for piece in iter(lambda: rows.read(1 << 20), b""):
            digest.update(piece)
    return digest.hexdigest()


def canonique(value) -> str:
    """Empreinte d'un résultat : deux calculs égaux donnent les mêmes octets."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def lignes(path: Path) -> Iterator[tuple[bytes, dict | list | None]]:
    """Chaque ligne brute, et son contenu ; ``None`` si elle est coupée."""
    with gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb") as rows:
        for raw in rows:
            try:
                yield raw, json.loads(raw)
            except ValueError:
                yield raw, None


def heures(root: Path, symbol: str) -> list[Path]:
    """Une heure par fichier. Si l'original et sa copie existent, l'original seul compte, comme pour ``record.read``."""
    found = {path.name.split(".")[0]: path for path in sorted((root / symbol).glob("*.jsonl.gz"))}
    found |= {path.name.split(".")[0]: path for path in (root / symbol).glob("*.jsonl")}
    return [found[name] for name in sorted(found) if name.isdigit()]


def appris(row: list) -> int | None:
    """Heure de la machine quand elle a su cette ligne ; ``None`` pour une transaction de l'ancien format."""
    if row[0] == "t":
        return row[7] if len(row) > 7 else None
    return row[1]


def jusqua(root: Path, out: Path, symbol: str, at_ms: int) -> int:
    """Copie de l'historique tel qu'il était connu à ``at_ms`` : tout ce qui précède la première ligne apprise plus tard."""
    kept = 0
    (out / symbol).mkdir(parents=True, exist_ok=True)
    for path in heures(root, symbol):
        if int(path.name.split(".")[0]) > at_ms:
            break
        with (out / symbol / f"{path.name.split('.')[0]}.jsonl").open("wb") as copy:
            for raw, row in lignes(path):
                if isinstance(row, list) and (known := appris(row)) is not None and known > at_ms:
                    break
                copy.write(raw)
                kept += 1
    return kept


def controle(root: Path, symbol: str) -> dict:
    """Ce que l'historique révèle de lui-même. Rien n'est réparé. Une perte sans trace n'apparaît pas ici."""
    seen: dict[str, set] = {}
    count, last, sessions, files = Counter(), {}, 0, {}
    for path in heures(root, symbol):
        files[path.name] = empreinte(path)
        for _, row in lignes(path):
            if row is None:
                count["lignes coupées"] += 1
            elif isinstance(row, dict):
                sessions += 1
            elif row[0] == "b":
                venue = row[2]
                if row[3] - row[1] > AHEAD_MS:
                    count["carnets datés dans le futur"] += 1
                if row[4] >= row[6]:
                    count["carnets croisés"] += 1
                if last.get(venue, (0, 0))[1] > row[3]:
                    count["carnets qui reculent"] += 1
                if last.get(venue, (0, 0))[0] >= row[1]:
                    count["relevés répétés ou en désordre"] += 1
                last[venue] = row[1], row[3]
            elif row[0] == "t":
                count["transactions"] += 1
                if len(row) < 10 or row[8] is None:
                    count["transactions sans identifiant"] += 1
                else:
                    held = seen.setdefault(row[2], set())
                    # Le même identifiant peut revenir pour un autre prix : seule la ligne entière est un doublon.
                    key = row[8], row[1], row[3], row[4], row[5]
                    count["transactions en double"] += key in held
                    held.add(key)
                if len(row) > 7 and row[7] is not None and row[1] - row[7] > AHEAD_MS:
                    count["transactions datées dans le futur"] += 1
            elif row[0] in "xo":
                count["fermetures" if row[0] == "x" else "ouvertures"] += 1
    return {"fichiers": files, "entetes": sessions, "comptes": {k: v for k, v in sorted(count.items()) if v}}


def fuites(measure: Callable[[Path, int | None], dict], root: Path, work: Path, symbol: str, cuts: list[int]) -> list[dict]:
    """Rejoue ``measure`` à chaque instant. Une valeur déjà donnée qui change quand la suite arrive est une fuite ou une révision.

    ``measure(dossier, instant)`` rend ``{clé: valeur}`` ; l'instant vaut ``None`` pour l'historique entier. Une valeur ``None`` veut dire
    « pas encore connu », ce qui n'est pas une fuite."""
    whole, out = measure(root, None), []
    for n, at in enumerate(cuts):
        folder = work / str(n)
        jusqua(root, folder, symbol, at)
        for key, value in measure(folder, at).items():
            if value is not None and whole.get(key) != value:
                out.append({"instant_ms": at, "cle": key, "alors": value, "ensuite": whole.get(key)})
    return out


def pas(start_ms: int, end_ms: int, count: int = 12) -> list[int]:
    """Instants de rejeu : répartis, et jamais posés sur une minute ronde, où une fuite d'une seconde ne se verrait pas."""
    wide = (end_ms - start_ms) / (count + 1)
    return [int(start_ms + wide * n) // 1000 * 1000 + 17_500 for n in range(1, count + 1)]


__all__ = ["HOUR_MS", "appris", "canonique", "controle", "empreinte", "fuites", "heures", "jusqua", "lignes", "pas"]
