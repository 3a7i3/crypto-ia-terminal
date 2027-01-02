"""Ce dont dépend chacune des 62 mesures. Une dépendance écrite ici est bloquante : son défaut retire la confiance en la suite.

``PARTIELS`` : le défaut ne touche qu'une partie de la mesure ; il est nommé, sans la condamner.
"""

from __future__ import annotations

GRAPHE: dict[str, tuple[str, ...]] = {
    "F01-M01": (), "F01-M02": ("F01-M01",), "F01-M03": (), "F01-M04": (), "F01-M05": ("F01-M04",), "F01-M06": (), "F01-M07": (),
    "F01-M08": (), "F01-M09": ("F01-M04", "F01-M05"),
    "F02-M01": ("F01-M05", "F01-M06"), "F02-M02": ("F01-M04", "F01-M06", "F01-M09"), "F02-M03": ("F02-M02",), "F02-M04": ("F02-M03",),
    "F02-M05": ("F02-M03",), "F02-M06": ("F02-M02", "F02-M09"), "F02-M07": ("F02-M02",), "F02-M08": ("F02-M01",), "F02-M09": ("F01-M06",),
    "F03-M01": ("F01-M02",), "F03-M02": ("F02-M03",), "F03-M03": ("F02-M03", "F05-M01"), "F03-M04": ("F03-M03", "F05-M03"),
    "F03-M05": ("F02-M03",), "F03-M06": ("F03-M03",), "F03-M07": ("F02-M02", "F02-M09", "F05-M02"), "F03-M08": ("F02-M02", "F05-M02"),
    "F04-M01": ("F02-M02",), "F04-M02": ("F05-M01",), "F04-M03": ("F05-M02",), "F04-M04": ("F04-M02", "F04-M03"), "F04-M05": ("F04-M01",),
    "F04-M06": ("F04-M04",), "F04-M07": ("F02-M03",),
    "F05-M01": ("F01-M02",), "F05-M02": ("F01-M02",), "F05-M03": ("F05-M01", "F05-M02"), "F05-M04": ("F05-M03", "F06-M04"),
    "F05-M05": ("F05-M02",), "F05-M06": ("F05-M02", "F02-M02"), "F05-M07": ("F05-M01", "F05-M02"),
    "F06-M01": (), "F06-M02": ("F06-M01",), "F06-M03": (), "F06-M04": ("F06-M03",), "F06-M05": (), "F06-M06": (),
    "F06-M07": ("F06-M02", "F02-M03"), "F06-M08": ("F06-M01",),
    "F07-M01": ("F05-M01", "F07-M02"), "F07-M02": ("F01-M02", "F01-M03"), "F07-M03": ("F05-M01", "F07-M02"), "F07-M04": ("F01-M09",),
    "F07-M05": ("F07-M01",), "F07-M06": ("F07-M02", "F07-M03"),
    "F08-M01": ("F01-M09",), "F08-M02": ("F01-M09",), "F08-M03": ("F01-M09",), "F08-M04": ("F01-M09",), "F08-M05": ("F01-M09",),
    "F08-M06": ("F01-M09",), "F08-M07": ("F08-M01",), "F08-M08": ("F08-M01", "F08-M03"),
}  # fmt: skip
PARTIELS: dict[str, tuple[str, ...]] = {"F05-M04": ("F06-M03",), "F07-M01": ("F06-M06",), "F05-M02": ("F01-M08",), "F02-M07": ("F01-M07",)}


def ordre() -> list[str]:
    """Les mesures, chacune après ce dont elle dépend. Un cercle est refusé."""
    out: list[str] = []
    doing: set[str] = set()

    def visit(name: str) -> None:
        if name in out:
            return
        if name in doing:
            raise ValueError(f"dépendance circulaire : {name}")
        doing.add(name)
        for cause in GRAPHE[name]:
            visit(cause)
        out.append(name)

    for name in GRAPHE:
        visit(name)
    return out


def suites(name: str) -> list[str]:
    """Toutes les mesures qu'un défaut de ``name`` invalide, directement ou non."""
    hit = {name}
    for other in ordre():
        if hit & set(GRAPHE[other]):
            hit.add(other)
    return sorted(hit - {name})


def critiques() -> list[tuple[str, int, int]]:
    """``(mesure, mesures invalidées, familles touchées)``, de la plus lourde de conséquences à la moins."""
    rows = [(name, len(found), len({other[:3] for other in found})) for name in GRAPHE if (found := suites(name))]
    return sorted(rows, key=lambda row: (-row[1], row[0]))
