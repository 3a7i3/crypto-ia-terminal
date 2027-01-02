#!/usr/bin/env python3
"""Essais du bilan de la 768 sur des journaux fabriqués : python3 essai_bilan.py"""
import io
import json
import sys
from contextlib import redirect_stdout

import bilan_768 as bilan

T = 1798848000  # un début d'heure


def journal(start, cpu=25.0, quarter=52.0, last=58.0, hole=None, lost=None, drop=None, ranked=208, said="RADAR_PASS_FAILED x", few=900):
    out, at, n, seen = [], start, 0, None
    while at < start + 86400:
        window = (at - 30) // 900 * 900 * 1000
        heavy, seen = window != seen, window
        n += 1
        mine = (quarter if heavy else cpu) * (1 + (n % 7 - 3) / 100)
        out.append(f"{at:.3f} vm systemd[1]: Starting CAT Market Radar - une passe...")
        end = at + last * (2 if heavy else 1)
        if not (hole and hole <= at < hole + few):
            doc = {"window_end_ms": window, "contracts": 594, "ranked": ranked, "venues": {"OKX": [287 - (1 if lost and n % lost == 0 else 0), 287]},
                   "candles_written": 207, "candles_failed": ["A"] if drop and n % drop == 0 else []}
            out.append(f"{end - .2:.3f} vm cat-market-radar[9]: {json.dumps(doc)}")
            out.append(f"{end - .1:.3f} vm systemd[1]: Finished CAT Market Radar - une passe.")
        else:
            out.append(f"{end - .2:.3f} vm cat-market-radar[9]: {said}")
            out.append(f"{end - .1:.3f} vm systemd[1]: cat-market-radar.service: Failed with result 'exit-code'.")
        cpu_text = f"{int(mine // 60)}min {mine % 60:.3f}s" if mine >= 60 else f"{mine:.3f}s"
        out.append(f"{end:.3f} vm systemd[1]: cat-market-radar.service: Consumed {cpu_text} CPU time.")
        at = end
    return out


def run(**after):
    text = io.StringIO()
    with redirect_stdout(text):
        code = bilan.main([str(T), str(T + 86400), str(T + 86400), str(T + 172800)], journal(T) + journal(T + 86400, **after))
    return code, text.getvalue()


CASES = [
    ("gain de 20 %", {"cpu": 20.0, "quarter": 48.0}, 0, "BILAN-768 TENU"),
    ("gain de 10 % seulement", {"cpu": 22.5}, 1, "NON TENU      gain de calcul"),
    ("quart d'heure plus lourd de 10 %", {"cpu": 20.0, "quarter": 57.2}, 1, "NON TENU      P95 de calcul, quarts"),
    ("durée allongée", {"cpu": 20.0, "last": 63.0}, 1, "NON CONCLUANT P95 de durée, ordinaires"),
    ("panne de cause inconnue", {"cpu": 20.0, "hole": T + 86400 + 40200, "few": 60}, 1, "BILAN-768 NON CONCLUANT"),
    ("panne dans le code changé", {"cpu": 20.0, "hole": T + 86400 + 40200, "few": 60, "said": 'File "/x/scanner_radar/bars.py", line 9'}, 1, "NON TENU      passes en échec"),
    ("panne d'exchange déjà connue", {"cpu": 20.0, "hole": T + 86400 + 40200, "few": 60, "said": "CONTEXT_PASS_FAILED prix non lus"}, 0, "BILAN-768 TENU"),
    ("trop de pannes connues", {"cpu": 20.0, "hole": T + 86400 + 40200, "few": 1800, "said": "CONTEXT_PASS_FAILED prix non lus"}, 1, "NON CONCLUANT passes en échec"),
    ("quarts absents vus", {"cpu": 20.0, "hole": T + 86400 + 40000, "few": 2000}, 1, "NON TENU      quarts d'heure publiés"),
    ("contrats non lus", {"cpu": 20.0, "lost": 2}, 1, "NON TENU      contrats non lus"),
    ("bougies en échec", {"cpu": 20.0, "drop": 2}, 1, "NON TENU      bougies en échec"),
    ("univers différent", {"cpu": 15.0, "quarter": 48.0, "ranked": 180}, 1, "BILAN-768 NON CONCLUANT"),
    ("calcul de plus d'une minute lu", {"cpu": 20.0, "quarter": 75.0}, 1, "NON TENU      P95 de calcul, quarts"),
]
bad = 0
for name, after, code, want in CASES:
    got, text = run(**after)
    ok = got == code and want in text
    bad += not ok
    print("OK  " if ok else "RATÉ", name)
    if not ok:
        print(text)
print("ECHECS =", bad)
sys.exit(bad > 0)
