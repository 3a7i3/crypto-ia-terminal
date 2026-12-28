"""Comparaison de deux calculs sur les mêmes entrées : écarts, couverture, cas non comparables. Aucun des deux n'est dit vrai.

Deux versions d'un même calcul qui s'accordent ne prouvent rien : ``independant`` doit être rempli par celui qui compare, et il est gardé.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from io import BytesIO
from pathlib import Path

from ..stats import spread_of


def compare(one: dict, other: dict, absolute: float = 0.0, relative: float = 1e-9, independant: bool = False) -> dict:
    """``one`` et ``other`` : ``{clé: nombre, texte ou None}``. Une divergence dépasse à la fois les deux tolérances."""
    gaps, shares, differ, reasons, equal = [], [], [], Counter(), 0
    for key in sorted(one.keys() | other.keys(), key=str):
        a, b = one.get(key), other.get(key)
        if key not in one or key not in other:
            reasons["absent du premier" if key not in one else "absent du second"] += 1
        elif a is None and b is None:
            reasons["inconnu des deux"] += 1
        elif a is None or b is None:
            reasons["inconnu du premier seulement" if a is None else "inconnu du second seulement"] += 1
        elif isinstance(a, (bool, str)) or isinstance(b, (bool, str)):
            if a == b:
                equal += 1
            else:
                differ.append([str(key), a, b])
        else:
            gap = abs(a - b)
            gaps.append(gap)
            if b:
                shares.append(gap / abs(b))
            if gap > absolute and gap > relative * abs(b):
                differ.append([str(key), a, b])
            else:
                equal += 1
    judged = equal + len(differ)
    whole = judged + sum(reasons.values())
    return {
        "compares": judged, "egaux": equal, "divergences": len(differ), "couverture": judged / whole if whole else None,
        "non_comparables": dict(reasons), "ecart_absolu": spread_of(gaps), "ecart_relatif": spread_of(shares),
        "exemples": differ[:20], "calcul_independant": independant,
    }  # fmt: skip


def aplat(rows: list[dict], keys: tuple[str, ...]) -> dict:
    """``{(clés, champ): valeur}`` à partir de lignes JSON."""
    return {(*(row[k] for k in keys), field): value for row in rows for field, value in row.items() if field not in keys}


def version(repo: Path, revision: str, module: str, args: list[str]) -> list[dict]:
    """Lignes JSON rendues par un module tel qu'il était à une révision, dans un dossier à part. Rien n'est changé dans le dépôt."""
    pack = subprocess.run(["git", "-C", str(repo), "archive", revision, "observability", "research"], capture_output=True, check=True).stdout
    with tempfile.TemporaryDirectory() as folder:
        with tarfile.open(fileobj=BytesIO(pack)) as files:
            files.extractall(folder, filter="data")
        done = subprocess.run([sys.executable, "-B", "-m", module, *args], cwd=folder, capture_output=True, check=True)
    return [json.loads(line) for line in done.stdout.splitlines()]


def versions(repo: Path, old: str, new: str, module: str, args: list[str], keys: tuple[str, ...]) -> dict:
    one, other = (aplat(version(repo, revision, module, args), keys) for revision in (old, new))
    fields = sorted({key[-1] for key in one.keys() | other.keys()})
    out = {field: compare({k: v for k, v in one.items() if k[-1] == field}, {k: v for k, v in other.items() if k[-1] == field}) for field in fields}
    return {"ancienne": old, "nouvelle": new, "module": module, "champs": out}
