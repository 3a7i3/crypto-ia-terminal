# `cat-workers01` : ce qui tourne sans être décrit dans le dépôt

Lu sur la machine le 2 janvier 2027 à 03:42 UTC, sans rien modifier. Ce document ne vaut pas demande d'installation.
Il sert à ne pas casser ces services et à pouvoir les reconstruire.

## Règle tant que ce n'est pas réglé

**Ne supprimer aucun ancien dossier de version, à la main ou par script.** Plusieurs services lisent encore des
dossiers qui paraissent périmés :

| Dossier | Qui s'en sert |
|---|---|
| `/opt/cat-app/releases/CAT-MAIN-257e14f851f5` | `cat-f01`, qui y lance son programme |
| `/opt/cat-app/releases/CAT-FOOTPRINT-FINANCE-V6-RC1` | unité de base de `crypto-operator-web` |
| `/home/lecanada26/crypto-install/releases/85376c5e7725c9fa45f8d05fb0051f25a127aba4` | l'environnement Python de `crypto-operator-api` |
| `/home/lecanada26/flux-btc-multi-lab/venv` | l'environnement Python de `cat-meo-perp-depth` |
| `/home/lelapacifij/cat-hist-v1` | `cat-trials` |
| `/home/lecanada26/mdl` | le PAPER, la fabrique et l'archive des états |

La liste vient d'une recherche dans les unités systemd. Un script lancé autrement n'y paraîtrait pas.

## 1. `cat-f01` : relevé de qualité F01 et MICRO-01B

- **Programme** : `research/micro_01a/quality.py`, présent dans main ; les sept fichiers installés lui sont identiques.
- **Lit** : `/run/cat-market-tape` et `/var/lib/cat-micro-01b-24h`. **Écrit** : `/run/cat-f01/quality.json`.
- **Lu par** : l'application, par un lien `f01/quality.json` dans le dossier de l'interface. `bascule.sh` garde ce lien
  d'une version à l'autre.
- **Dépendance à l'ancien dossier** : l'unité fixe `WorkingDirectory` sur la version du 27 décembre. L'interface actuelle
  est ailleurs. Supprimer l'ancien dossier ne se verrait pas tout de suite : le programme est déjà en mémoire, et
  l'échec viendrait au prochain redémarrage.
- **Si F01 s'arrête** : le tableau de qualité disparaît de l'application après 30 secondes, et l'historique MICRO-01B
  avec lui. Aucune collecte ni le PAPER n'en dépendent.

Unité installée, 511 octets, SHA-256 `6dd480629b234164163e7cab3eda3773f13bfdb51665f3972baa3b532bf247e5` :

```ini
[Unit]
Description=CAT F01 - measured market quality (read only)
After=local-fs.target
[Service]
User=lecanada26
WorkingDirectory=/opt/cat-app/releases/CAT-MAIN-257e14f851f5
ExecStart=/usr/bin/python3 -B -s -m research.micro_01a.quality
RuntimeDirectory=cat-f01
RuntimeDirectoryMode=0750
UMask=0027
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateNetwork=yes
NoNewPrivileges=yes
CapabilityBoundingSet=
MemoryMax=256M
CPUQuota=10%
Restart=on-failure
RestartSec=15
[Install]
WantedBy=multi-user.target
```

**Correction proposée, non faite** : un dossier à lui, `/opt/cat-f01/releases/<commit>`, avec son unité et un petit
installateur dans `deploy/`, sur le modèle de `deploy/market_tape/`. Cela demande un redémarrage de `cat-f01`, donc un
accord séparé.

## 2. `cat-trials` : Suivi des essais

- **Programme** : `/home/lelapacifij/cat-hist-v1/publish_trials.py`. Sa version dans le dépôt est
  `research/experiments/publish_trials.py`. **L'égalité n'est pas prouvée** : le dossier est privé.
- **Importe aussi** `watch08`, `progress08` et `check8` depuis ce même dossier. Dans le dépôt :
  `research/hist08/watch08.py`, `research/hist08/progress08.py`, `research/cat_consol/history/check8.py`, rangés à trois
  endroits différents.
- **Lit** : les bases `hist07.db` et `hist08.db` du dossier, `/var/lib/cat-micro-01b-24h`, l'état de services.
  **Écrit** : `/run/cat-trials/status.json`.
- **Aucun installateur** : `bascule.sh` ne le met pas à jour. La PR #772 demande donc deux opérations.
- Les bases sont des données d'expérience : une nouvelle machine les perdrait si seul le programme était recopié.

Unité installée, 540 octets, SHA-256 `e8e17c39ddd86340346bfef35445ee2931a656f51478317f45b93497e1c37712` :

```ini
[Unit]
Description=CAT experiment summaries
[Service]
User=lelapacifij
WorkingDirectory=/home/lelapacifij/cat-hist-v1
RuntimeDirectory=cat-trials
RuntimeDirectoryMode=0755
ExecStart=/usr/bin/python3 -B /home/lelapacifij/cat-hist-v1/publish_trials.py /run/cat-trials/status.json
Restart=on-failure
RestartSec=15
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=/home/lelapacifij/cat-hist-v1
RestrictAddressFamilies=AF_UNIX
PrivateTmp=true
MemoryMax=192M
CPUQuota=20%
Nice=15
[Install]
WantedBy=multi-user.target
```

**Correction proposée, non faite** : réunir les quatre programmes dans un seul dossier versionné, laisser les bases où
elles sont, et ajouter unité et installateur dans `deploy/`.

## 3. Fabrique nocturne : durée permise

- L'unité du dépôt, `deploy/mdl_paper/cat-mdl-factory.service`, arrête la fabrique après 50 minutes.
- La machine porte en plus `/etc/systemd/system/cat-mdl-factory.service.d/60-duree.conf`, 29 octets, SHA-256
  `b71277acb492d943f388aed4f8a66231c48bf9804be96bda1329b74c83a8988d`, créé le 26 décembre à 07:32 UTC :

```ini
[Service]
TimeoutStartSec=3h
```

- **Sans ce réglage**, la fabrique serait coupée en route : SYS-01 a mesuré des passages d'environ 60 à 72 minutes sur
  cette machine.

**Correction proposée, non faite** : porter la durée à `3h` dans l'unité du dépôt, puis retirer le réglage local lors de
la prochaine installation du PAPER, avec un accord séparé.

## Ce qui reste inconnu

Les programmes du PAPER (`/home/lecanada26/mdl`) et de `cat-trials`, le dossier de l'API et le contenu de
`/run/cat-f01` ne sont pas lisibles avec le compte d'accès. Leur égalité avec le dépôt n'est ni prouvée ni démentie.
