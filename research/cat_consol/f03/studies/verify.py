"""Run from this directory after replay03.py. Inputs in chronological order."""

import csv
from pathlib import Path


def rows(name):
    return [
        line.split() for line in Path(name).read_text().splitlines() if line.strip()
    ]


expected = rows("reference.txt")
audit = rows("audit00.txt")
assert [r[:8] for r in expected[:18]] == audit and len(audit) == 18
actual = rows("13.txt") + rows("14.txt")
assert len(expected) == len(actual) == 36
with open("series.csv", "w", newline="") as f:
    out = csv.writer(f)
    out.writerow(
        "heure_UTC actif place cles presents absents doublons avance plus_2s max_ms mediane_affichages_pb mediane_prix_pb descriptifs admissibles erreurs absences_dans_coupure marqueurs secondes_marqueurs empreinte_resultat_16".split()
    )
    for i, (e, a) in enumerate(zip(expected, actual)):
        assert a[:2] == e[:2] and a[2] == "3600" and a[3] == e[2] and a[4] == "0", a
        assert int(a[3]) + int(e[3]) == 3600 and a[5:8] == e[4:7] and a[8] == e[10], (
            a,
            e,
        )
        assert a[9] == a[3] and a[10:13] == ["0", "0", "None"], a
        assert e[8] == e[3], e
        out.writerow(
            [13 + i // 18]
            + a[:4]
            + [e[3]]
            + a[4:9]
            + [e[7]]
            + a[9:12]
            + e[8:10]
            + [a[13], a[15]]
        )
print("36 séries conformes aux contrôles descriptifs")
