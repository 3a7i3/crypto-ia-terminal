"""Essais de falsification de la capture L5. Chaque cas part de la capture complète et n'y met qu'un défaut, chaîne refaite.

``build(nom, lignes, dossier)`` écrit la capture abîmée. ``CASES`` : nom -> (numéro du mandat, attendu, ce que le verdict doit nommer).
"""

import json

from radar_l5_world import save, seal

U, OK = "NON_CONCLUANT", "OK"
CASES = {
    "vide": (1, U, "aucun fichier de capture"),
    "fichier vide": (1, U, "sans début"),
    "deux lignes, cas de la contre-revue": (2, U, "durée observée trop courte"),
    "deux lignes bien formées": (2, U, "durée observée trop courte"),
    "durée de 25 h": (3, U, "durée observée trop courte"),
    "26 h entières, sans ligne de fin": (4, U, "sans fin"),
    "26 h entières, arrêt à la main": (21, U, "arrêt avant la durée"),
    "fin à 3 h annoncée durée": (4, U, "fin annoncée démentie par la durée"),
    "trou de deux heures": (5, U, "trou sans observation"),
    "trou de trois minutes": (6, U, "trou sans observation"),
    "trous de 80 s répétés": (6, U, "trous cumulés trop longs"),
    "trou entre le dernier tour et la fin": (6, U, "trou sans observation"),
    "un tour calme sur seize jamais fait": (9, U, "trop peu de tours"),
    "horloge murale qui recule": (7, U, "horloge qui recule"),
    "horloge murale avancée, durée fausse": (7, U, "horloges en désaccord"),
    "horodatages identiques": (8, U, "horodatages identiques ou en recul"),
    "dernier tour inachevé": (9, U, "dernier tour inachevé"),
    "numéros de ligne manquants": (9, U, "numéros de ligne manquants"),
    "tour effacé, lignes renumérotées": (9, U, "tour manquant ou répété"),
    "dernier tour retiré, lignes renumérotées": (9, U, "nombre de tours démenti par la fin"),
    "chaîne rompue": (10, U, "chaîne rompue"),
    "gzip coupé": (11, U, "fichier compressé abîmé"),
    "gzip altéré au milieu": (11, U, "fichier compressé abîmé"),
    "ligne JSON invalide": (12, U, "ligne illisible"),
    "champ files absent": (13, U, "ligne illisible"),
    "champ state absent": (13, U, "champ absent ou de forme inattendue"),
    "champ mono absent": (13, U, "champ absent ou de forme inattendue"),
    "champ cpu_s absent": (13, U, "champ absent ou de forme inattendue"),
    "heure en toutes lettres": (13, U, "ligne illisible"),
    "ressources absentes de la fin": (13, U, "champ absent ou de forme inattendue"),
    "liste de disparus illisible": (13, U, "ligne de forme inattendue"),
    "aucun instrument": (14, U, "aucun instrument observé"),
    "état initial sans un fichier du disque": (15, U, "actif non observé"),
    "état initial sans un actif classé": (15, U, "état initial incomplet"),
    "actif classé sans fichier pendant des heures": (15, U, "univers attendu mal couvert"),
    "actif disparu sans un mot": (16, U, "état différent de celui que la capture a vu"),
    "actif classé déclaré parti": (16, U, "disparition sans explication"),
    "actif jamais vu déclaré parti": (16, U, "disparition d'un actif jamais vu"),
    "fichier non lu pendant dix minutes": (16, U, "actif non observé trop longtemps"),
    "écart impossible à reconstruire": (17, U, "fichier impossible à reconstruire"),
    "version manquée, vue par la copie entière": (17, U, "version manquée"),
    "version retirée d'un tour": (17, U, "état différent de celui que la capture a vu"),
    "mémoire dépassée, fin annoncée durée": (19, U, "mémoire dépassée"),
    "mémoire dépassée en cours de route": (19, U, "mémoire dépassée"),
    "processeur dépassé, fin annoncée durée": (20, U, "processeur dépassé"),
    "plusieurs erreurs": (22, U, "chaîne rompue"),
    "ligne après la fin": (22, U, "ligne après la fin"),
    "deux débuts": (22, U, "début mal placé"),
    "premier tour non déclaré": (22, U, "premier tour mal placé"),
    "ancien format": (22, U, "format de capture inattendu"),
    "capture prévue pour 3 h": (22, U, "capture prévue autrement"),
    "classement illisible en route": (22, U, "classement illisible"),
    "publications manquantes": (24, U, "versions vues et publications de la production en désaccord"),
    "complète": (24, OK, ""),
}


def _copy(rows):
    return json.loads(json.dumps(rows))


def _turn(rows, number):
    return next(i for i, r in enumerate(rows) if r.get("turn") == number and r.get("last"))


def _late(rows, start, seconds, keys=("at", "mono")):
    for row in rows[start:]:
        for key in keys:
            row[key] = round(row[key] + seconds, 3)


def _drop(rows, symbol):
    """Retire toute trace de l'actif, sauf du compte et de l'empreinte d'état, que la capture a écrits à l'heure même."""
    for row in rows:
        row["files"].pop(symbol, None)
        if isinstance(row["gone"], dict):
            row["gone"].pop(symbol, None)


def build(name: str, rows: list, folder):
    rows = _copy(rows)
    end, raws = rows[-1], None
    if name == "vide":
        folder.mkdir(parents=True)
        return folder
    if name == "fichier vide":
        return save(folder, [])
    if name == "deux lignes, cas de la contre-revue":
        rows = [{"at": 1, "start": True, "files": {}, "gone": []}, {"at": 7201, "end": "durée", "files": {}, "gone": []}]
    elif name == "deux lignes bien formées":
        rows = [rows[0], end]
    elif name == "durée de 25 h":
        rows = [*rows[: _turn(rows, 25 * 180) + 1], {**end, **{k: rows[_turn(rows, 25 * 180)][k] for k in ("at", "mono")}, "end": "demande"}]
    elif name == "fin à 3 h annoncée durée":
        cut = _turn(rows, 540)
        rows = [*rows[: cut + 1], {**end, **{k: rows[cut][k] for k in ("at", "mono")}}]
    elif name == "trou de deux heures":
        _late(rows, _turn(rows, 2000), 7200)
    elif name == "trou de trois minutes":
        _late(rows, _turn(rows, 2000), 160)
    elif name == "trous de 80 s répétés":
        for i in range(30):
            _late(rows, _turn(rows, 1000 + 50 * i), 60)
    elif name == "horloge murale qui recule":
        _late(rows, _turn(rows, 2000), -300, ("at",))
    elif name == "horloge murale avancée, durée fausse":
        rows = rows[: _turn(rows, 4000) + 1] + [{**end, **{k: rows[_turn(rows, 4000)][k] for k in ("at", "mono")}}]
        _late(rows, _turn(rows, 2000), 4 * 3600, ("at",))
    elif name == "horodatages identiques":
        a, b = _turn(rows, 2000), _turn(rows, 2001)
        rows[b].update(at=rows[a]["at"], mono=rows[a]["mono"])
    elif name == "numéros de ligne manquants":
        for row in rows[2000:]:
            row["passe"] += 3
        raws = seal(rows, numbers=False)
    elif name == "tour effacé, lignes renumérotées":
        quiet = next(i for i, r in enumerate(rows) if i > 2000 and not r["files"])
        rows.pop(quiet)
    elif name == "dernier tour retiré, lignes renumérotées":
        del rows[-2]
    elif name == "chaîne rompue":
        raws = seal(rows)
        raws[2000] = raws[2000].replace(b'"rss_kb":80000', b'"rss_kb":80001')
    elif name in ("gzip coupé", "gzip altéré au milieu"):
        path = sorted(save(folder, seal(rows)).glob("capture-*"))[10]
        raw = path.read_bytes()
        path.write_bytes(raw[:-5000] if name == "gzip coupé" else raw[:9000] + bytes(b ^ 255 for b in raw[9000:9060]) + raw[9060:])
        return folder
    elif name == "ligne JSON invalide":
        raws = seal(rows)
        raws[2000] = raws[2000][:-20]
    elif name == "champ files absent":
        del rows[2000]["files"]
    elif name == "champ state absent":
        del rows[_turn(rows, 2000)]["state"]
    elif name == "aucun instrument":
        for row in rows:
            row["files"] = {}
            row["gone"] = {}
            if row.get("last"):
                row.update(seen=0, state="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
    elif name == "état initial sans un fichier du disque":
        _drop(rows, "CALME_USDT")
    elif name == "état initial sans un actif classé":
        rows[_turn(rows, 0)]["ranking"].append("ABSENT_USDT")
    elif name == "actif disparu sans un mot":
        for row in rows:
            row["gone"] = {}
    elif name == "actif classé déclaré parti":
        rows[_turn(rows, 2000)]["gone"]["CALME_USDT"] = 99_999
    elif name == "fichier non lu pendant dix minutes":
        for i in range(2000, 2030):
            row = rows[_turn(rows, i)]
            row["missed"] = {"CALME_USDT": "PermissionError"}
    elif name == "écart impossible à reconstruire":
        row = next(r for r in rows[2000:] if any("series" in f for f in r["files"].values()))
        next(f for f in row["files"].values() if "series" in f)["series"][0][1] -= 1
    elif name == "version retirée d'un tour":
        row = next(r for r in rows[2000:] if "A_USDT" in r["files"])
        row["files"].pop("A_USDT")
    elif name == "mémoire dépassée, fin annoncée durée":
        end["rss_kb"] = 250_000
    elif name == "processeur dépassé, fin annoncée durée":
        for i, row in enumerate(rows[_turn(rows, 2000) :]):
            row["cpu_s"] += min(i, 60)
    elif name == "26 h entières, sans ligne de fin":
        rows.pop()
    elif name == "26 h entières, arrêt à la main":
        end["end"] = "demande"
    elif name == "trou entre le dernier tour et la fin":
        _late(rows, len(rows) - 1, 3600)
    elif name == "un tour calme sur seize jamais fait":
        calm = [i for i, r in enumerate(rows) if r.get("last") and not r["files"] and not r["gone"] and "ranking" not in r]
        gone = set(calm[:: len(calm) // 300])
        rows, number = [r for i, r in enumerate(rows) if i not in gone], -1
        for row in rows[1:-1]:
            row["turn"] = number + 1
            number += row.get("last", False)
        rows[-1]["turns"] = number + 1
    elif name == "dernier tour inachevé":
        rows[-2]["last"] = False
    elif name == "ressources absentes de la fin":
        del end["cpu_s"]
    elif name == "liste de disparus illisible":
        rows[_turn(rows, 2000)]["gone"] = [[]]
    elif name == "actif classé sans fichier pendant des heures":
        row = rows[_turn(rows, 2000)]
        row["ranking"] = ["A_USDT", "B_USDT", "CHANGE_USDT", "CALME_USDT", "ENTRE_USDT", "ABSENT_USDT"]
    elif name == "champ mono absent":
        del rows[2000]["mono"]
    elif name == "champ cpu_s absent":
        del rows[_turn(rows, 2000)]["cpu_s"]
    elif name == "heure en toutes lettres":
        rows[2000]["at"] = "midi"
    elif name == "version manquée, vue par la copie entière":
        next(f for r in rows[2000:] for f in r["files"].values() if "series" in f)["again"] = True
    elif name == "actif jamais vu déclaré parti":
        rows[_turn(rows, 2000)]["gone"]["INCONNU_USDT"] = 99_999
    elif name == "mémoire dépassée en cours de route":
        rows[_turn(rows, 2000)]["rss_kb"] = 250_000
    elif name == "ligne après la fin":
        rows.append({**rows[-2], "files": {}, "turn": 4681})
    elif name == "deux débuts":
        rows.insert(2000, {**rows[0], **{k: rows[1999][k] for k in ("at", "mono")}})
    elif name == "premier tour non déclaré":
        rows[_turn(rows, 0)]["first"] = False
    elif name == "ancien format":
        rows[0]["format"] = "radar-l5-capture/1"
    elif name == "capture prévue pour 3 h":
        rows[0]["hours"] = 3
    elif name == "classement illisible en route":
        rows[_turn(rows, 2000)]["ranking_error"] = "ValueError"
    elif name == "plusieurs erreurs":
        _late(rows, _turn(rows, 1000), 900)
        rows[_turn(rows, 3000)]["gone"]["A_USDT"] = 1
        raws = seal(rows)
        del raws[2500]
        raws[3600] = b"{"
    return save(folder, raws or seal(rows))
