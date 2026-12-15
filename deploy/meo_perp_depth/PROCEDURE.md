# B-03 · projet de procédure de livraison réversible de la profondeur perp

**Statut : procédure préparée et répétée en bac à sable. Rien n'est installé.** Chaque étape sur
`cat-operators` exige le GO explicite de l'opérateur, après la décision de fusion, qui est distincte, et
une revue de sécurité (CLAUDE.md §3). Une fusion ne vaut pas déploiement. Cette procédure ne touche ni
au Pilote, ni au Wallet, ni aux ordres, ni au capital, ni aux seuils R4, ni à une autre unité.

Ce qui change :
- le collecteur `observability/perp_depth.py` ;
- le lecteur strict `observability/operator_api/depth_health.py` et la route `GET /api/operator/v1/meo/perp-depth?contract=3` ;
- la vue `AssetMarket.tsx`, avec `lib/depthAge.ts`.

`chain-health` garde ses sept liens.

Les chiffres historiques ci-dessous proviennent de #692. La vérification du masquage et de flock dans la sandbox réelle reste ouverte. Ne pas utiliser ce document comme autorisation.

## 0. Inconnues à relever avant toute décision d'installation

Ces valeurs ne figurent pas dans le dépôt. Il faut les relever, pas les supposer.

| Inconnue | Commande en lecture seule (cat-operators) |
|---|---|
| Unité réelle du collecteur | `systemctl cat cat-meo-perp-depth.service` |
| Python et version ccxt du collecteur | `systemctl show -p ExecStart --value cat-meo-perp-depth` puis `<python> -c 'import ccxt; print(ccxt.__version__)'` |
| Livraison active du collecteur (kit : `e9f125889db8`) | `readlink -f /proc/$(systemctl show -p MainPID --value cat-meo-perp-depth)/cwd` |
| Livraison active de l'API (kit : `7b5a56e5424a`) | `readlink -f /proc/$(systemctl show -p MainPID --value crypto-operator-api)/cwd` |
| Compte, droits et chemin de la publication | `stat -c '%U %a %n' /var/lib/cat-meo-depth /var/lib/cat-meo-depth/books.json` et `systemctl show -p User cat-meo-perp-depth crypto-operator-api` |
| Variable de l'API | `systemctl cat crypto-operator-api \| grep MEO_PERP_DEPTH_PATH` (drop-in `41-meo-perp-depth.conf`) |
| Sandbox de l'API : `flock` partagé sur un fichier qu'elle ne peut qu'ouvrir en lecture | `systemctl show -p ProtectSystem,ReadOnlyPaths,PrivateTmp crypto-operator-api` |
| Cœurs, mémoire, disque | `nproc; free -k; df -k /var/lib` |
| Empreintes sur disque des trois fichiers contrôlés | `git hash-object` sur chaque fichier de la livraison active |

Valeurs du kit (INDEX.md) à recontrôler : CPUQuota 75 %, MemoryMax 1 200 Mio, RuntimeMaxSec 6 h, Restart
always, RestartSec 20 s, SIGTERM, TimeoutStopSec 90 s. Le modèle
[`cat-meo-perp-depth.service.template`](cat-meo-perp-depth.service.template) garde ces valeurs et laisse en
`@@…@@` tout ce qui est inconnu.

**Refuser la bascule** si l'une de ces conditions se présente :
- une empreinte diffère de la base `d5049bd` ;
- le compte de l'API n'est pas celui du collecteur ;
- la restauration n'a pas pu être répétée sur copie (§2).

## 1. Préparer, hors du chemin actif

1. Figer et consigner :
   - le SHA de fusion ;
   - les versions de Python et de ccxt ;
   - la configuration effective, expurgée ;
   - les trois livraisons précédentes (collecteur, API, web) et leurs empreintes.
2. Préparer la nouvelle livraison par `git archive <sha> observability`, comme `deploy/operator_meo/install.sh`, dans un répertoire neuf. Ne toucher ni à `current` ni aux unités. Vérifier :

       git -C <dépôt> show <sha>:observability/perp_depth.py | sha256sum
       sha256sum <livraison>/observability/perp_depth.py <livraison>/observability/operator_api/depth_health.py

3. API et web : passer par le mécanisme CAT-MAIN existant (`02b-upgrade.sh`, hors dépôt). Le drop-in `41-meo-perp-depth.conf` n'est pas réécrit par ce mécanisme (#681). Le vérifier après la bascule.

## 2. Répéter le retour arrière sur copie (obligatoire)

Depuis le dépôt, à la révision candidate, sans réseau :

    python research/v04_final/sandbox_rehearsal.py --out /tmp/v04-rehearsal --cycles 2

Résultat attendu (`f08_rehearsal.json`) :
- l'intrus est refusé tant que l'ancien producteur écrit ;
- un 503 `UNLOCKED` explicite apparaît pendant les bascules ;
- l'ancienne API et l'ancien collecteur sont restaurés ;
- `chain-health` garde ses sept liens ;
- aucune réponse 200 n'est servie à partir d'un instantané sans producteur.

## 3. Aller (ordre imposé)

Pour toute sonde utiliser ?contract=3. Sans ce paramètre le refus 503 UPGRADE_REQUIRED est attendu sur B-03. La répétition de laboratoire ne teste pas le masquage en amont.

Sonder toutes les 5 s pendant les transitions : code HTTP de perp-depth, `coverage.ok`, sept liens, PID,
`MemoryCurrent`, charge. Ces sondes ne sont pas automatisées et ne déclenchent rien.

1. **Vue d'abord.** Déployer le web contenant `AssetMarket` et Accueil v3. Les deux refusent une réponse plus ancienne. Un ancien onglet pourra conserver des données déjà chargées. Avant la transition, masquer la route en amont, faire fermer les anciennes vues et vérifier la purge des clients.
2. **Lecteur strict.** Basculer l'API. L'ancien producteur ne pose aucun verrou, donc la route répond **503 `DEPTH_UNAVAILABLE` / `UNLOCKED`**. Ce 503 bref et explicite est attendu (en bac à sable : 3,3 s par cycle).
3. **Arrêter l'ancien producteur** avec `systemctl stop cat-meo-perp-depth`. Confirmer la sortie : `systemctl show -p MainPID --value` vaut 0, et `books.json` n'est plus remplacé (`stat -c %i` stable pendant 3 s). L'ancien code n'a pas de gestionnaire SIGTERM : il meurt sans nettoyage et peut laisser un `tmp*` dans le répertoire.
4. **Basculer le collecteur** par un drop-in réversible `/etc/systemd/system/cat-meo-perp-depth.service.d/50-v04-final.conf`. Il contient `WorkingDirectory` et `ExecStart` vers la nouvelle livraison, rien d'autre. Ne modifier ni l'unité d'origine ni les limites. Ensuite : `systemctl daemon-reload`, puis `systemctl start cat-meo-perp-depth`.
5. **Vérifier :**
   - Un seul écrivain : `flock -n /var/lib/cat-meo-depth/.books.json.writer true` doit échouer tant que le service tourne.
   - Première publication valide (`schema` = `perp-depth/3`) en moins de 90 s. En bac à sable : 3,6 s, dont 2,5 s de contrôle d'écrivain étranger.
   - `chain-health` garde sept liens.
   - Un second lancement manuel est refusé : « un autre collecteur écrit déjà ».

**Proposer le retour arrière** dans l'un de ces cas :
- aucune publication valide dans les 90 s ;
- régression de l'API ;
- donnée invalide servie ;
- deux écrivains ;
- OOM ;
- boucle de redémarrages.

Garder les protections historiques, à l'état de projet et sans automatisation : huit contrôles à ~15 s avec
charge 1 min > 3 ou un lien dégradé, MemAvailable < 2 000 000 Kio, disque < 15 Gio, RSS > 1 100 Mio,
traces 160 Mio. Ne jamais arrêter d'autres services pour sauver l'essai.

## 4. Retour (ordre imposé, répété deux fois en bac à sable)

1. **Masquer :** bloquer la route en amont et contrôler le refus côté client avant tout retour. Ensuite, `systemctl stop cat-meo-perp-depth`. Le nouveau lecteur répond aussitôt 503 `UNLOCKED`, car le verrou est relâché à la sortie, sous 0,02 s en bac à sable.
2. **Confirmer l'absence d'écrivain :** `flock -n /var/lib/cat-meo-depth/.books.json.writer true` réussit, et `MainPID` vaut 0.
3. **Restaurer :** supprimer le drop-in `50-v04-final.conf`, puis lancer `systemctl daemon-reload`.
4. **Relancer uniquement l'ancien producteur :** `systemctl start cat-meo-perp-depth`. Attendre une publication *nouvelle*, c'est-à-dire un changement d'inode de `books.json` après le redémarrage. Tant qu'elle n'est pas là, le nouveau lecteur reste à 503 (le producteur historique ne verrouille pas).
5. **Rétablir l'ancienne API, puis l'ancienne vue** par le mécanisme CAT-MAIN. Contrôler les sept liens. Maintenir la profondeur masquée en amont. Le couple historique API et interface réintroduit A-11. Ne jamais rouvrir la route sur ce couple.
6. **Si la fraîcheur ne peut pas être établie,** garder l'indisponibilité explicite. Conserver la chronologie expurgée.

Les fichiers `.books.json.writer` et `.books.json.*.tmp` peuvent rester après un retour arrière. Ils sont
inertes pour l'ancien code ; le nouveau collecteur nettoie les `.tmp` dès qu'il détient le verrou.

## 5. Après installation (décision distincte)

- Toutes les 6 h, `RuntimeMaxSec` relance le service. Le renouvellement prend environ 20 s (`RestartSec`), plus 2,5 s de contrôle d'écrivain étranger, plus 1 s jusqu'à la première publication. Pendant cette fenêtre, 503 explicite.
- À H+6, contrôler :
  - l'arrêt effectif ;
  - le nouveau PID ;
  - la nouvelle session dans `book_ref` ;
  - le refus résiduel ;
  - la première publication fraîche.
- Observer encore 30 min, puis jusqu'à H+24 si c'est autorisé.
- Publier séparément la santé des services, la qualité sur 40 et la reprise. Ne jamais inscrire un succès d'endurance par simple écoulement du temps.
- La mesure de coût par cgroup se fait sur l'unité, enfants compris (`/sys/fs/cgroup/system.slice/cat-meo-perp-depth.service/cpu.stat`, `memory.peak`, PSI). Elle reste séparée de toute garde. La garde proposée dans #691 n'est pas branchée.
