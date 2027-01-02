"""Local CAT experiment summaries. Never exports market data or account records."""

import json
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from progress08 import status
from watch08 import DAY, ROOT, M, now


def read(name):
    return sqlite3.connect((ROOT / name).as_uri() + "?mode=ro", uri=True, timeout=4)


def row(phase, proof, text, start=None, stop=None):
    return dict(phase=phase, proof=proof, evidence=text, start=start, stop=stop)


def campaign(t):
    if not (ROOT / "hist08.db").exists():
        return row("waiting", None, ["En attente du lancement de la campagne de 48 h."])
    with closing(read("hist08.db")) as db:
        s = status(db, t)
    c = s["counts"]
    p = {
        "WAITING": "waiting",
        "RUNNING": "running",
        "STALE": "stale",
        "CONSOLIDATING": "running",
        "REVIEW": "review",
    }[s["state"]]
    lines = [
        f"{c['read']} reçues sur {s['due']} attendues à cette heure",
        f"{c['missing']} absentes · {c['late']} tardives · {c['rated']} classées",
        f"{c['candidates']} candidates · {s['shared']} anomalies partagées",
        f"{c['matched']} identiques · {c['changed']} signaux modifiés · {c['revised']} révisions",
        f"{c['pending']} à comparer · {c['unverified']} sans archive",
    ]
    if s["state"] == "CONSOLIDATING":
        lines.insert(0, "Collecte terminée, consolidation en cours.")
    return row(p, s["heartbeat"], lines, s["start"], s["stop"])


def live(t):
    with closing(read("hist07.db")) as db:
        first, last = db.execute("select min(end),max(witness) from obs").fetchone()
        n, k = db.execute(
            "select count(*),sum(status='CANDIDATE') from obs where end>? and witness is not null",
            (t - DAY,),
        ).fetchone()
    return row(
        "continuous" if 0 <= t - last < 150000 else "stale",
        last,
        [f"Sur les dernières 24 h · {n} lignes, dont {k or 0} candidates"],
        first,
    )


def micro(t):
    p = Path("/var/lib/cat-micro-01b-24h")
    stamps = [
        f.stat().st_mtime_ns // 1000000 for f in p.glob("*.json") if f.stem.isdigit()
    ]
    start = (p / "plan.json").stat().st_mtime_ns // 1000000
    stop = start + DAY
    last = max(stamps, default=start)
    code = subprocess.run(
        ["systemctl", "is-active", "--quiet", "cat-micro-01b-24h.service"],
        timeout=4,
        check=False,
    ).returncode
    active = code == 0
    phase = "running" if active and t - last < 75 * M else "stale"
    if t >= stop and last >= stop - 75 * M:
        phase = "review"
    out = row(
        phase,
        last,
        [
            f"{len(stamps)} fichiers horaires observés · durée estimée depuis le plan",
            "Contenu et verdict non vérifiés.",
        ],
        start,
        stop,
    )
    # 3 = unité connue et arrêtée. Tout autre code ne prouve pas un arrêt.
    if code in (0, 3):
        out["service"] = "active" if active else "inactive"
    return out


# Une heure archivée ne change plus : chaque actif est relu une fois par démarrage, puis une fois par heure s'il échoue.
RETRY = 60 * M
_held = {}


def retention(t):
    due = int(datetime(2027, 1, 4, tzinfo=timezone.utc).timestamp() * 1000)
    if t < due:
        return row(
            "waiting",
            None,
            [
                "Contrôle prévu le 4 janvier 2027 à 00 h UTC, après expiration des sources."
            ],
        )
    import check8

    assets = _held.setdefault("assets", tuple(check8.ASSETS))
    seen = _held.setdefault("seen", {})
    todo = [
        a for a in assets if a not in seen or not seen[a][1]["passed"] and t - seen[a][0] >= RETRY
    ]
    if todo:
        # Un seul actif, soit 21 archives, par passage : les autres essais restent publiés à l'heure.
        a = min(todo, key=lambda x: seen[x][0] if x in seen else 0)
        check8.ASSETS = (a,)
        with closing(read("hist.db")) as db:
            db.execute("begin")
            seen[a] = (t, check8.verify(db, check8.DISK, t)[a])
    found = [x for _, x in seen.values()]
    k, total = sum(x["passed"] for x in found), 21 * len(assets)
    lines = [
        f"{k} actifs sur {len(assets)} vérifiés à J+8.",
        f"{sum(x['replayed'] for x in found)} heures rejouées sur {total}"
        f" · {sum(x['present'] for x in found)} sources pas encore expirées · {sum(x['failed'] for x in found)} échecs",
    ]
    if len(found) < len(assets):
        lines.insert(0, f"Relecture en cours, actifs lus : {len(found)} sur {len(assets)}.")
    elif k < len(assets):
        lines.append("Les actifs non vérifiés sont relus une fois par heure.")
    # Un contrôle automatique n'est pas un verdict : la décision reste humaine (SYS-TRIALS-02).
    lines.append("Verdict humain attendu.")
    phase = "running" if len(found) < len(assets) else "review"
    return row(phase, max(at for at, _ in seen.values()), lines)


def build():
    rows = []
    for fn, key, title, goal, next_step in [
        (
            campaign,
            "F02 · HIST-08",
            "Transactions sur 6 plateformes",
            "Les anomalies des 42 flux subsistent-elles après consolidation des archives ?",
            "Comparer les révisions et les lacunes avant de donner un verdict.",
        ),
        (
            micro,
            "Microstructure · MICRO-01B",
            "Continuité des mesures",
            "Les relevés restent-ils disponibles pendant 24 heures ?",
            "Vérifier les relevés horaires et le bilan de fin.",
        ),
        (
            live,
            "F02 · HIST-07",
            "Observateur OKX",
            "Quel délai sépare la clôture de la première observation ?",
            "Contrôler les fenêtres après chaque anomalie.",
        ),
        (
            retention,
            "Archives · J+8",
            "Relecture après expiration",
            "Les heures archivées restent-elles exploitables après la purge du collecteur ?",
            "Rejouer 21 heures pour chacun des sept actifs.",
        ),
    ]:
        try:
            data = fn(now())
        except Exception as ex:
            print(key, type(ex).__name__, file=sys.stderr)
            data = row("unknown", None, ["Preuve indisponible."])
        rows.append(dict(id=key, title=title, goal=goal, next=next_step, **data))
    return dict(schema="cat.trials/1", at=now(), rows=rows)


if __name__ == "__main__":
    target = Path(sys.argv[1])
    while True:
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps(build(), allow_nan=False))
        os.chmod(temp, 0o644)
        temp.replace(target)
        if "--once" in sys.argv:
            break
        time.sleep(30)
