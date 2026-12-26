# EX-MKT-05 · mise en service du Marché sur `cat-operators` (depuis le 2026-12-26 : `cat-workers01`)

L'opérateur lance chaque script lui-même (CLAUDE.md §3). Chaque étape vérifie son résultat et revient seule à l'état
précédent en cas d'échec. Aucune clé, aucun ordre, aucun changement PAPER, aucun `git pull` sur le serveur.

| Étape | Commande | Ce qui change | Retour arrière |
|---|---|---|---|
| 1. Collecteur | `sudo bash install.sh <sha>` | compte `cat-market`, `/opt/cat-market-radar`, une passe par minute à la seconde 20 | `sudo bash install.sh --uninstall` |
| 1 bis. Transactions | `sudo bash market_tape/install.sh <sha>` | `/opt/cat-market-tape`, service continu `cat-market-tape` (compte `cat-market`) | `sudo bash market_tape/install.sh --uninstall` |
| 2. API et interface | `sudo bash bascule.sh <sha>` | les deux drop-ins `…-main.conf` et `42-market-radar.conf`, redémarrage de l'API et du web | `sudo bash bascule.sh --rollback` |
| 3. Profondeur | `sudo bash profondeur.sh <sha>` | un drop-in pour `cat-meo-perp-depth`, un pour `cat-meo-observatory` (format B03) | `sudo bash profondeur.sh --rollback` |

`<sha>` est un commit de `main`. L'archive livrée ajoute à ces scripts `SHA`, `dist/` (interface construite depuis ce
commit) et `DIST_SHA256SUMS`.

## À savoir

- Entre les étapes 2 et 3, la profondeur du carnet répond 503 : l'API refuse un collecteur sans verrou.
- Après `profondeur.sh --rollback`, elle reste à 503. Pour retrouver l'ancien écran, lancer ensuite `bascule.sh --rollback`.
- Pour tout retirer : étape 3, puis 2, puis 1.
- Les bougies vivent en mémoire (`/run`). Après un redémarrage du serveur, elles reviennent à la première passe.
- Les relevés de positions ouvertes (`/var/lib/cat-market-radar/contexte`, 30 jours) ne se rattrapent pas : MEXC n'en
  publie pas d'historique connu. Une mise à jour ou un retour arrière les garde.
- Une mise à jour lance l'étape 1, l'étape 1 bis puis l'étape 2. L'étape 2 s'arrête si l'un des deux collecteurs ne publie
  pas encore.
- Les transactions (`/var/lib/cat-market-tape`, 8 jours, quelques centaines de Mio) commencent à l'installation. Chaque redémarrage du
  service laisse un trou de quelques secondes, visible à l'écran.
- Le classement et les anciennes versions restent sur le disque. Rien n'est effacé par un retour arrière.

## Surveillance

    sudo bash install.sh --status
    journalctl -u cat-market-radar -n 20 --no-pager
    systemctl show cat-meo-perp-depth -p NRestarts,MemoryCurrent

## Critères d'arrêt

Revenir en arrière si : trois passes de suite échouent ; le classement a plus de 20 minutes ; la mémoire disponible du
serveur passe sous 2 Gio ; une route qui répondait avant ne répond plus ; la profondeur redémarre en boucle.

## Limites

- Essayé en local avec un systemd simulé. Le durcissement de l'unité et la profondeur sur les vraies plateformes ne se
  vérifient que sur le serveur, par les contrôles des scripts.
- La tenue du nouveau collecteur de profondeur sur plusieurs jours n'est pas démontrée.
