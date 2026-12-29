"""Texte JSON gardé d'objets qui ne changent plus après leur création (SYS-02-A2). Calcul pur."""

from __future__ import annotations

import json
from collections.abc import Iterable


def encode(value) -> bytes:
    """Les octets qu'écrit le collecteur ; un nombre infini ou absent (NaN) est refusé."""
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode()


class Texts:
    """Un texte par clé, valable tant que la clé désigne le **même objet**.

    Convient aux objets toujours remplacés, jamais modifiés sur place. L'objet est gardé avec son texte : son identité ne
    peut donc pas être reprise par un autre. Une clé absente du dernier appel est oubliée : la mémoire suit le contenu."""

    def __init__(self):
        self.held: dict = {}

    def of(self, items: Iterable[tuple]) -> list[bytes]:
        kept, out = {}, []
        for key, value in items:
            found = self.held.get(key)
            if found is None or found[0] is not value:
                found = (value, encode(value))
            kept[key] = found
            out.append(found[1])
        self.held = kept
        return out
