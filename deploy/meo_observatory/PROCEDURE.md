# EX-MKT-01 I1 · procédure d'installation et de retour arrière de l'observatoire temporel

**Statut : procédure préparée, rien n'est installé.** Chaque étape sur `cat-operators` exige le GO explicite de
l'opérateur, après la décision de fusion (distincte) et une revue de sécurité (CLAUDE.md §3). Une fusion ne vaut pas
déploiement. Cette procédure ne touche ni au collecteur, ni à l'API, ni au relais, ni à l'interface, ni à B-05, ni à PAPER.

## 0. Ce que l'installation ajoute, et rien d'autre

- une livraison `/opt/cat-meo-observatory/releases/<sha>` (`git archive <sha> observability`) et le lien `current` ;
- trois unités : `cat-meo-observatory.service`, `cat-meo-observatory-report.service`, `cat-meo-observatory-report.timer` ;
- un répertoire d'état `/var/lib/cat-meo-observatory` (créé par systemd, plafonné à 100 Mio par le programme, budgets données/rapports/registre ; rapport en flux ≈ 23 Mio RSS mesuré).

**Interaction B-05 :** le nouveau timer modifie l'inventaire des minuteries que capture `b05_creneau.py`. Ne pas installer
pendant une campagne B-05 (prévol à rollback-verif). Installer avant le prévol suivant ou après la clôture.

## 1. Relevés en lecture seule (à consigner avant toute substitution)

| Inconnue | Commande |
|---|---|
| Chemin de la publication | `systemctl show -p ExecStart --value cat-meo-perp-depth` (argument `output`) |
| Propriétaire et droits | `stat -c '%U %G %a %s %y' <publication>` et `stat -c '%U %G %a' $(dirname <publication>)` |
| Format du producteur | `sha256sum /proc/$(systemctl show -p MainPID --value cat-meo-perp-depth)/cwd/observability/perp_depth.py` : `eddd219b…638cd` → `HISTORICAL` ; empreinte de `main` B-03 → `B03` ; autre → **ne pas installer** |
| Python | `/usr/bin/python3 -V` (≥ 3.10 ; bibliothèque standard seulement) |
| Disque | `df -k /var/lib` (≥ 1 Gio libre) |
| Aucune unité homonyme | `systemctl list-unit-files 'cat-meo-observatory*'` doit être vide |

**Refuser l'installation** si le format ne peut pas être établi, si le compte propriétaire de la publication est `root`,
ou si une unité homonyme existe.

## 2. Préparer (hors chemin actif)

1. `git archive <sha> observability | tar -x -C /opt/cat-meo-observatory/releases/<sha>` puis vérifier :
   `git -C <dépôt> show <sha>:observability/meo_observatory/timing.py | sha256sum` = `sha256sum <livraison>/observability/meo_observatory/timing.py` (même chose pour les huit fichiers du paquet, plus `observability/perp_depth.py` et `observability/operator_api/depth_health.py` dont il importe des constantes et la règle `book_ref`).
2. Substituer les `@@…@@` des deux modèles : compte et groupe = propriétaire de la publication (relevé §1), `@@LIVRAISON_OBSERVATOIRE@@` = `/opt/cat-meo-observatory/current`, chemin et répertoire de la publication, format relevé.
3. `systemd-analyze verify` sur les deux services et le timer.
4. Essai sans service, sur une copie : `python3 -B -s -E -m observability.meo_observatory run --input <copie> --input-format <format> --base /tmp/obs-essai --nature OBSERVATION --seconds 70` ; attendu : `current.json` avec `last_read_state` `PUBLICATION_STALE` (copie figée), aucun fichier hors `/tmp/obs-essai`.

## 3. Aller

1. Installer les unités, `systemctl daemon-reload`, `systemctl enable --now cat-meo-observatory.service`.
2. Contrôles à 30 s : `current.json` existe ; `input_format` attendu ; `lock_guarantee` = `NONE` (historique) ou
   `B03_PRODUCER_LOCK_CHECKED` ; `last_read_state` = `OK` ; `decision_use` = `false`.
3. Non-effet : `MainPID` du collecteur inchangé ; publication toujours remplacée (`stat -c %Y` progresse) ; `GET …/meo/perp-depth` inchangé (même code HTTP qu'avant).
4. Après 10 min : `systemctl show -p CPUUsageNSec,MemoryCurrent cat-meo-observatory` → CPU moyen ≤ 5 % d'un vCPU, mémoire ≤ 64 Mio ; `minutes/AAAAMMJJ.jsonl` contient ~10 lignes.
5. `systemctl enable --now cat-meo-observatory-report.timer`. Le lendemain après 00:05 UTC : `reports/AAAAMMJJ.md` présent.

Seuils d'arrêt : bridage CPU en hausse 3 fenêtres de 60 s ; mémoire ≥ 80 % de `MemoryMax` ; toute écriture hors
`/var/lib/cat-meo-observatory` ; tout effet sur le collecteur ou l'API → retour arrière immédiat.

## 4. Changement de format (au moment de l'installation B-03, plus tard)

Arrêter l'observatoire, remplacer `--input-format HISTORICAL` par `B03` (drop-in), redémarrer. La minute en cours est
abandonnée et déclarée ; aucune minute n'est dupliquée. Un mauvais format est visible (`FORMAT_MISMATCH` ou `UNLOCKED`), jamais
accepté en silence.

## 5. Retour arrière

1. `systemctl disable --now cat-meo-observatory-report.timer cat-meo-observatory.service`.
2. Retirer les trois fichiers d'unité, `systemctl daemon-reload`, `systemctl reset-failed 'cat-meo-observatory*'`.
3. Vérifier : `systemctl list-unit-files 'cat-meo-observatory*'` vide ; collecteur et API inchangés (mêmes contrôles qu'au §3.3).
4. Données : `/var/lib/cat-meo-observatory` peut être conservé pour lecture ou supprimé après téléchargement ; aucune autre unité ne le lit.
Aucune donnée d'un autre composant n'est touchée par l'aller ou le retour.

## 6. Revue de sécurité (points à examiner)

- Le service tourne sous le compte qui peut lire la publication 0600 : il hérite de ses droits de lecture. Atténuations :
  `ProtectSystem=strict`, `ProtectHome=true`, `PrivateNetwork=true`, `IPAddressDeny=any`, `NoNewPrivileges=true`, écriture
  limitée au `StateDirectory`. Une publication lisible par groupe éviterait ce partage mais modifie le collecteur (hors I1).
- Aucune clé, aucun secret, aucun appel réseau, aucun prix conservé.
