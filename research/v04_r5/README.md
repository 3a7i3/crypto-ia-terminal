# V04-R5 · banc d'audit hors ligne (mandat A, #690 §3)

Nature RESEARCH. Aucun service, aucune installation, aucun redémarrage, aucune relance de R5, aucune écriture
exchange. Rien ici n'est appelé par la production. Rapport : [docs/research/v04_r5/AUDIT_A_20261214.md](../../docs/research/v04_r5/AUDIT_A_20261214.md).

| Module | Rôle | Entrée → sortie |
|---|---|---|
| `proc_probe.py` | Sépare la charge de l'hôte, celle de chaque collecteur et le reste (« other ») | `/proc` ou cgroup v2 d'unité → JSONL borné (`open("x")`, jamais d'écrasement) |
| `guard.py` | Arrêt de protection conservé, avec cause par contrôle ; pas d'action RESTART | lignes de sonde + budget figé avant l'essai → verdicts, premier arrêt |
| `snapshot_audit.py` | Fraîcheur par couple, épisodes, HTTP ≠ validité, univers jamais réduit | JSONL d'instantanés perp-depth → rapport JSON avec empreinte de l'entrée |
| `cpu_bench.py` | Coût CPU par mise à jour (`measure()` de main, delta ccxt) et modèle de file | carnets synthétiques → µs par appel et courbe retard/utilisation |

```bash
# sonde (préférer --cgroup pour une unité systemd : enfants compris)
python -I -m research.v04_r5.proc_probe --cgroup prod=/sys/fs/cgroup/system.slice/cat-meo-perp-depth.service \
    --pid candidate=<PID réel> --interval 5 --count 720 --out /tmp/probe.jsonl
python -m research.v04_r5.snapshot_audit captures.jsonl --max-age-ms 10000 --warmup-ms 60000
python -m research.v04_r5.cpu_bench --repeat 3000      # ccxt facultatif (sinon delta = null)
pytest tests/v04_r5 -q
```

Limites : le candidat R4 et le journal events de R5 ne sont pas dans le dépôt ; ces outils n'ont été
exécutés que sur ce banc (conteneur 4 cœurs) et sur des données synthétiques.
