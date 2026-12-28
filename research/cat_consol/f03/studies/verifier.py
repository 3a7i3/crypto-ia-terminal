import csv
import math
from pathlib import Path

data = [r.split() for r in Path("observations.txt").read_text().splitlines()]
cal = {}
tests = []
hashes = set()
for k, a, v, *fields in data:
    if k == "H":
        assert len(fields[0]) == 64
        hashes.add((a, v))
    elif k == "C":
        n, p50, p95, p99, L = map(int, fields)
        assert (
            0 < n <= 21600
            and 0 < p50 <= p95 <= p99
            and L == min(1000, 50 * math.ceil(p99 / 50))
        )
        cal[a, v] = [a, v, n, p50, p95, p99, L]
    else:
        h, miss, session, bad, ahead, back, old, ok, pairs, o, x = map(int, fields)
        if h == 1:
            assert o == 1 and x == 0
            continue
        assert (
            miss + session + bad + ahead + back + old + ok == 3600
            and 0 <= pairs <= min(3599, ok)
        )
        tests.append(
            [
                a,
                v,
                h,
                miss,
                session,
                bad,
                ahead,
                back,
                old,
                ok,
                pairs,
                o,
                x,
                round(ok / 36, 3),
                round(pairs / 36, 3),
                int(ok >= 3420 and pairs >= 3240),
            ]
        )
assert len(cal) == 18 and len(hashes) == 33 and len(tests) == 54
for key, row in cal.items():
    results = [r for r in tests if tuple(r[:2]) == key and r[2] in [9, 10]]
    assert len(results) == 2
    row.extend(
        [round(sum(r[i] for r in results) / 72, 3) for i in (9, 10)]
        + [min(r[-1] for r in results)]
    )
for name, cols, rows in [
    (
        "seuils",
        "actif place n_positifs p50_ms p95_ms p99_ms limite_ms secondes_pct paires_pct passe_2h",
        cal.values(),
    ),
    (
        "controle",
        "actif place heure_utc manque session invalide avance recul ancien retenu paires ouvertures fermetures secondes_pct paires_pct passe",
        tests,
    ),
]:
    with open(name + ".csv", "w") as f:
        w = csv.writer(f)
        w.writerow(cols.split())
        w.writerows(rows)
for v in sorted(set(r[1] for r in tests)):
    z = [r for r in tests if r[1] == v and r[2] < 11]
    print(
        v,
        *[cal[a, v][6] for a in ["BTC", "ETH", "SOL"]],
        round(sum(r[9] for r in z) / 216, 2),
        round(sum(r[10] for r in z) / 216, 2),
        sum(r[-1] for r in z),
    )
print("totaux", *[sum(r[i] for r in tests if r[2] < 11) for i in range(3, 11)])
