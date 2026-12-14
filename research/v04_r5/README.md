# V04-R5 · banc d'audit hors ligne (mandat A, #690 §3)

Nature RESEARCH. Aucun service, aucune installation, aucun redémarrage, aucune relance de R5, aucune écriture
exchange. Rien ici n'est appelé par la production. Rapport courant : [docs/research/v04_r5/AUDIT_A_R1_20261214.md](../../docs/research/v04_r5/AUDIT_A_R1_20261214.md).

| Module | Rôle | Entrée → sortie |
|---|---|---|
| `events_audit.py` | Analyseur déterministe d'un journal d'essai, compteur de garde historique, T01–T10 | journal (`r51c` vérifié, `r5` enveloppe seulement) → JSON canonique + Markdown |
| `proc_probe.py` | Sépare la charge de l'hôte, celle de chaque collecteur et le reste (« other ») | `/proc` ou cgroup v2 d'unité → JSONL borné (`open("x")`, jamais d'écrasement) |
| `guard.py` | PROPOSITION de politique future (pas la garde historique) ; pas d'action RESTART | lignes de sonde + budget figé avant l'essai → verdicts, premier arrêt |
| `snapshot_audit.py` | Fraîcheur par politique nommée : `r4` (miroir de health._row) ou `main_ui` | JSONL d'instantanés ou captures → rapport JSON |
| `cpu_bench.py` | Descriptif seulement, aucune exclusion causale | carnets synthétiques → µs par appel et courbe retard/utilisation |

```bash
# sonde (préférer --cgroup pour une unité systemd : enfants compris)
python -I -m research.v04_r5.proc_probe --cgroup prod=/sys/fs/cgroup/system.slice/cat-meo-perp-depth.service \
    --pid candidate=<PID réel> --interval 5 --count 720 --out /tmp/probe.jsonl
python -I -m research.v04_r5.events_audit data --format r51c --json out.json --markdown out.md
python -m research.v04_r5.snapshot_audit captures.jsonl --policy r4
python -m research.v04_r5.cpu_bench --repeat 3000      # ccxt facultatif (sinon delta = null)
pytest tests/v04_r5 -q
```

Limites : run.py et le journal events de R5 n'ont pas été lus ; l'adaptateur `r5` ne lit que l'enveloppe.
Aucun journal brut n'est versionné.
