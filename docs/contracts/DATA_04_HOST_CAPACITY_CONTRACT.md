# DATA-04 — Capacités par VM (contrat v1)

Producteur : `observability/host_capacity.py`, une instance par VM (timer 5 min,
`deploy/host_capacity/`). Lit `/proc/meminfo`, `/proc/mounts`, `/sys/block` et
`statvfs` des systèmes de fichiers réels ; n'ouvre aucun fichier de données,
aucun réseau (`PrivateNetwork`). L'identifiant d'hôte et le rôle sont déclarés
à l'installation, jamais déduits du hostname.

Document `cat.host-capacity/1` : `host`, `role` (operator | agents | laboratory),
`observed_at`, `cpu_count`, `memory{total,available}`, `disks[]` (y compris
attachés non montés), `filesystems[]` (total/occupé/libre). Clés exactes ;
tout écart = document invalide.

Transport : cat-operators écrit `/var/lib/cat-host-capacity/cat-operators.json` ;
la VM agents écrit dans `/srv/cat-agents/reports/host-capacity/`, déjà
rapatrié en GET par `cat-agents-pull`. Aucune nouvelle porte réseau.

Lecture : `GET /api/operator/v1/hosts` (GET seul, `no-store`). Les hôtes
attendus viennent de `OPERATOR_HOST_CAPACITY_FILES` ; chacun est toujours
listé avec un état FRESH | STALE (> 15 min) | MISSING | INVALID |
FUTURE_TIMESTAMP. Un hôte sans mesure n'est jamais un hôte vide
(UNKNOWN ≠ 0). `usage_alert` = occupé ≥ 80 % : un drapeau affiché, qui ne
déclenche aucune action.

Hors périmètre : laboratoir (pas d'accès), montage du disque sdb de la VM
agents, sauvegardes (DATA-02), toute purge.
