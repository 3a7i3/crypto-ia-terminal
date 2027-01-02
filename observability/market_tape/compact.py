"""Relevés de dérivés et liquidations rangés de façon compacte : mêmes lignes, même ordre, mêmes octets publiés.

Huit jours de listes et de nombres Python coûtaient environ 2 000 octets par relevé et 250 par liquidation. Ici un relevé
est gardé sous la forme du texte publié, et une liquidation tient dans des colonnes de nombres (27 octets). Rien n'est
arrondi : le texte JSON d'un nombre redonne ce nombre, et les colonnes gardent les 64 bits et le genre (absent, décimal,
entier). Lire ou comparer un de ces objets rend des listes ordinaires. L'appelant tient le verrou de l'actif.
"""

from __future__ import annotations

import json
from array import array
from bisect import bisect_left

from . import shared
from .cells import encode

ROWS_AT_ONCE = 2_000  # liquidations mises en texte à la fois : pas de grosse liste passagère
EXACT = 2**53  # au-delà, un entier ne tient pas dans un décimal de 64 bits
ABSENT, DECIMAL, WHOLE = range(3)


class _Rows:
    """Se lit et se compare comme la liste de listes remplacée."""

    def __eq__(self, other) -> bool:
        return list(self) == list(other) if isinstance(other, (list, _Rows)) else NotImplemented

    __hash__ = None

    def __repr__(self) -> str:
        return repr(list(self))


class Samples(_Rows):
    """``[heure, {exchange: [mesures]}]``, un texte par relevé : prix, dollars et taux, ou les mesures à part de F06 (``marks``)."""

    def __init__(self, rows=()):
        self.at, self._texts = array("q"), []
        for row in rows:
            self.append(row)

    def __len__(self) -> int:
        return len(self.at)

    def __iter__(self):
        return map(json.loads, list(self._texts))

    def append(self, row: list) -> None:
        text = encode(row)  # d'abord : une valeur refusée ne laisse rien derrière elle
        self.at.append(row[0])
        self._texts.append(text)

    def forget(self, oldest: int) -> None:
        kept = [n for n, at in enumerate(self.at) if at >= oldest]
        if len(kept) < len(self.at):
            self._texts = [self._texts[n] for n in kept]
            self.at = array("q", [self.at[n] for n in kept])

    def fill(self, venue: str, opened: dict[int, float], per: int, rate: float | None, rate_from_ms: int) -> bool:
        """``shared.fill`` sur les seuls relevés concernés, les seuls remis en texte."""
        changed = False
        for n, at in enumerate(self.at):
            if at in opened and shared.fill([row := json.loads(self._texts[n])], venue, opened, per, rate, rate_from_ms):
                self._texts[n], changed = encode(row), True
        return changed

    def text(self) -> bytes:
        return b"[" + b",".join(self._texts) + b"]"


def _kind(value) -> int:
    if value is None:
        return ABSENT
    if type(value) is float:
        return DECIMAL
    if type(value) is int and abs(value) <= EXACT:
        return WHOLE
    raise ValueError(f"nombre attendu : {value!r}"[:80])


class Liquidations(_Rows):
    """``[heure, exchange, long, prix ou rien, dollars]``, toujours triées, en colonnes."""

    def __init__(self, rows=()):
        self.at, self._venue, self._long, self._price, self._usdt, self._kinds = (array(kind) for kind in "qbbddb")
        self._names: list[str] = []
        self._replace_from(0, sorted(rows))

    def _columns(self):
        return self.at, self._venue, self._long, self._price, self._usdt, self._kinds

    def _replace_from(self, start: int, rows: list[list]) -> None:
        packed = []  # tout est contrôlé avant de toucher aux colonnes
        for at, venue, long, price, usdt in rows:
            if venue not in self._names:
                self._names.append(venue)
            packed.append((at, self._names.index(venue), long, 0.0 if price is None else price, 0.0 if usdt is None else usdt, 3 * _kind(price) + _kind(usdt)))
        fresh = [array(column.typecode, values) for column, values in zip(self._columns(), zip(*packed))]
        for column in self._columns():
            del column[start:]
        for column, values in zip(self._columns(), fresh):
            column.extend(values)

    def __len__(self) -> int:
        return len(self.at)

    def __iter__(self):
        return iter(self._rows(0, len(self.at)))

    def _rows(self, start: int, stop: int) -> list[list]:
        back = (lambda value: None, float, int)
        return [
            [at, self._names[venue], long, back[kinds // 3](price), back[kinds % 3](usdt)]
            for at, venue, long, price, usdt, kinds in zip(*(column[start:stop] for column in self._columns()))
        ]

    def add(self, rows: set[tuple], since: int) -> None:
        """Ajoute les lignes jamais vues, puis oublie ce qui est plus vieux que ``since``."""
        if rows:
            start = bisect_left(self.at, min(row[0] for row in rows))  # une ligne plus ancienne ne peut être un doublon
            tail = self._rows(start, len(self.at))
            if fresh := rows - {tuple(row) for row in tail}:
                self._replace_from(start, sorted(tail + [list(row) for row in fresh]))
        if gone := bisect_left(self.at, since):
            for column in self._columns():
                del column[:gone]

    def replace(self, venue: str, start_ms: int, rows: list[list]) -> None:
        """Remplace tout ce qu'un exchange a donné depuis ``start_ms`` ; les lignes reçues sont de cette période."""
        start = bisect_left(self.at, start_ms)
        kept = [row for row in self._rows(start, len(self.at)) if row[1] != venue]
        self._replace_from(start, sorted(kept + rows))

    def text(self) -> bytes:
        parts = (encode(self._rows(n, n + ROWS_AT_ONCE))[1:-1] for n in range(0, len(self.at), ROWS_AT_ONCE))
        return b"[" + b",".join(parts) + b"]"


class Derivatives(dict):
    """Le document gardé d'un actif. Relevés, mesures à part et liquidations y sont toujours compacts, d'où qu'ils viennent."""

    KINDS = {"samples": Samples, "marks": Samples, "liquidations": Liquidations}

    def __init__(self, **values):
        super().__init__()
        self.update(samples=[], liquidations=[], liquidations_since={})
        self.update(**values)

    def __setitem__(self, name: str, value) -> None:
        kind = self.KINDS.get(name)
        super().__setitem__(name, value if kind is None or isinstance(value, kind) else kind(value))

    def setdefault(self, name: str, value):
        if name not in self:
            self[name] = value
        return self[name]

    def update(self, **values) -> None:
        for name, value in values.items():
            self[name] = value


def encode_document(doc: dict) -> bytes:
    """Mêmes octets que ``json.dumps`` sur le document rendu en listes ordinaires."""
    parts = (encode(name) + b":" + (value.text() if isinstance(value, _Rows) else encode(value)) for name, value in doc.items())
    return b"{" + b",".join(parts) + b"}"
