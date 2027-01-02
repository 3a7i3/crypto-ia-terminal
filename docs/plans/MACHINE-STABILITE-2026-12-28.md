# Machine cat-workers01 : stabilité, fraîcheur et préparation des chantiers

Relevé du 2026-12-28 entre 10 h 33 et 10 h 55 UTC, en lecture seule, avec le compte `cat-acces`
(sans droits d'administrateur). Rien n'a été installé, arrêté ni modifié sur la machine.
Ces chiffres sont une photo de vingt minutes, pas une mesure sur la durée.

## 1. Ce que montre la machine

| Mesure | Valeur | Commentaire |
|---|---|---|
| Processeurs | 2 | `nproc` |
| Charge moyenne | 5,8 à 6,0 | trois fois le nombre de processeurs |
| Temps processeur libre | 0 à 8 % | `vmstat 1 3` |
| Attente du processeur (PSI `cpu some`) | 65 % sur 5 min, 76 % sur 10 s | une tâche prête attend son tour les deux tiers du temps |
| Mémoire | 7,9 Go, 5,5 Go disponibles, pas de swap | aucune alerte de mémoire dans le journal |
| Disque | 194 Go, 10 % utilisés | carnets : environ 270 Mo par jour, soit plus d'un an de place |
| Fraîcheur des fichiers | 0 à 8 s | radar, carnets, transactions, essais : publiés à l'heure |

### Qui consomme le processeur

| Processus | Part d'un processeur | Remarque |
|---|---|---|
| `observability.perp_depth` (`cat-meo-perp-depth`) | 50 % environ | ancien carnet MEO par ccxt.pro, lancé depuis `/home/lecanada26/flux-btc-multi-lab/venv` (ancien compte), plafonné à 75 %, arrêté par sa limite de 6 h puis relancé (2 fois depuis 21 h 17) |
| `observability.market_tape.collect` (`cat-market-tape`) | 45 % | transactions de neuf exchanges, plafonné à 80 % |
| `observability.scanner_radar.collect` (`cat-market-radar`) | 25 à 51 s de processeur par passe, une passe par minute | un nouveau processus Python chaque minute ; 208 fichiers de bougies (43 Mo) réécrits dans `/run` |
| `observability.market_books.collect` | 14 % | carnets de six exchanges |
| `watch08.py` (HIST-08) | 13 % | essai en cours |

Total : environ 1,9 processeur occupé en permanence sur 2. La machine n'a aucune marge : chaque passe du
Radar retarde tous les autres collecteurs.

### Lien avec la fraîcheur

Le fil F01 (#753) a prouvé des carnets lus avec 33 à 40 s de retard et écrit que la cause n'était pas trouvée.
Un processeur saturé à 65 % d'attente en est une cause probable : la boucle du collecteur des carnets reçoit
ses messages mais n'a pas le processeur pour les traiter à temps. Ce n'est pas prouvé : il faut comparer le
retard F01 minute par minute avec la passe du Radar (voir 3.4).

## 2. Autres constats

- **SSH ouvert à Internet.** Le port 22 écoute sur toutes les adresses ; le journal montre des essais de mots de
  passe depuis des adresses inconnues (07 h 17 à 07 h 20 UTC, plusieurs dizaines). L'accès normal passe par
  Tailscale. Fermer le port 22 public (pare-feu Google Cloud) est un choix de sécurité du compte : à toi de décider.
- **Le journal garde le contenu des appels Desktop Commander.** Le service `node[23459]` écrit dans `journalctl`
  les commandes reçues et leurs réponses, en entier. Un secret affiché par une commande y resterait. Baisser son
  niveau de journal ou en limiter la durée serait plus sûr.
- **Accueil « relevé indisponible ».** Sur ta capture de 10 h 17 UTC, tous les essais étaient « Suivi interrompu ».
  À 10 h 48, `/run/cat-trials/status.json` était frais (27 s) et valide (HIST-08 en cours). Je n'ai pas pu ouvrir la
  page servie depuis la machine (socket réservée à root) : à revérifier sur le téléphone. Si le défaut revient,
  regarder si le service web voit bien `/run/cat-trials` depuis son espace protégé (`ProtectSystem=strict`).

## 3. Corrections proposées, de la plus utile à la moins utile

Aucune n'est faite. Chacune demande ton accord ; les deux premières coûtent ou changent la production.

### 3.1 Donner de l'air au processeur (le levier principal)

Passer la VM de 2 à 4 processeurs (par exemple `e2-standard-2` → `e2-standard-4`, si c'est bien son type actuel).
Cela double à peu près le prix de la machine. Arrêt de quelques minutes, données gardées.

### 3.2 Retirer ou alléger l'ancien carnet MEO (`cat-meo-perp-depth`)

Il prend à lui seul un quart de la machine. Depuis EX-MKT-17, `cat-market-books` lit les carnets de six exchanges.
Avant tout arrêt : lister qui lit `/var/lib/cat-meo-depth/books.json` (au moins `cat-meo-observatory`, et la vue
Machine du Marché) et décider si ces lecteurs passent sur les carnets de `cat-market-books`.

### 3.3 Faire passer les collecteurs avant le reste (sans dépense)

Les collecteurs dont dépend la fraîcheur (carnets, transactions) doivent garder la main quand le Radar passe.
Avec systemd, c'est un réglage de poids, réversible, sans changement de code :

```
sudo systemctl set-property cat-market-books.service CPUWeight=400
sudo systemctl set-property cat-market-tape.service CPUWeight=300
sudo systemctl set-property cat-market-radar.service CPUWeight=50
sudo systemctl set-property cat-meo-perp-depth.service CPUWeight=50
```

Retour en arrière : la même commande avec `CPUWeight=100`. À ne lancer qu'avec ton accord, et de préférence
pendant que le fil F01 mesure le retard des carnets, pour voir l'effet.

### 3.4 Prouver la cause du retard avant d'en corriger davantage

Comparer, sur une heure, le retard des carnets mesuré par F01 avec les débuts et fins de passe du Radar
(`journalctl -u cat-market-radar -o short-iso`) et la pression processeur (`/proc/pressure/cpu`, relevée chaque
seconde). Si les retards tombent pendant les passes, 3.3 et 3.5 sont les bonnes corrections.

### 3.5 Radar : une passe moins chère (code, PR à venir)

- Un processus qui reste lancé au lieu d'un nouveau Python chaque minute (imports, relecture des fichiers).
- N'écrire que les fichiers de bougies qui ont changé, au lieu de 43 Mo par minute.

### 3.6 Sécurité (ton choix)

Fermer le port 22 public, garder Tailscale ; limiter ce que Desktop Commander écrit dans le journal.

## 4. Préparer les chantiers du protocole de recherche (cartes 01 à 06)

Ce que la machine sait déjà faire pour chaque étape, et ce qui manque. « À vérifier » : vu dans le code, pas
encore contrôlé sur des données réelles.

| Étape | Besoin | Déjà là | Manque |
|---|---|---|---|
| 01 · F01→F08/B01 · Observer une mesure | données brutes, heure du marché, de réception, de disponibilité ; rejeu | transactions de neuf exchanges, carnets de six exchanges chaque seconde ; heure de lecture ajoutée par #753 | règle de conservation écrite (combien de jours on garde le brut) ; une machine stable, sinon les trous se multiplient (§ 3) |
| 02 · B02→B03 · Suivre un événement | prix à +30 s, +5 min, +1 h ; témoins sans événement | transactions à la seconde, bougies d'une minute | un registre des détections écrit **au moment** de la détection (heure, identifiant), séparé du résultat |
| 03 · B04→B05 · Évaluer une hypothèse | assez de périodes, une période réservée au test | collecte complète depuis le 26/12 (nouvelle VM) ; prix et positions publics sur 60 jours ; volume d'un exchange sur 60 jours avec #757 | du temps : le delta et le CVD n'existent que depuis le début de la collecte. Chaque jour de panne retarde ce chantier |
| 04 · B06→B07 · Décider à blanc | choix notés avant la suite, règle simple contre agent | pilote PAPER et son tic horaire (`cat-mdl-paper-tick`) | un journal des choix à blanc, écrit avant le résultat et scellé (empreinte), commun à la règle et aux agents |
| 05 · B08→B09 · Tester le risque | carnet rejoué après la latence, frais, glissement | carnets par tranches chaque seconde (à vérifier : profondeur suffisante pour une taille donnée) | un simulateur d'arrivée d'ordre sur les carnets gardés ; un carnet trop vieux doit bloquer, comme F01 l'impose |
| 06 · B10→B11 · Évaluer le PAPER | témoin figé, traçage mesure → décision → exécution simulée | pilote PAPER, comptabilité FIN | relier chaque décision PAPER aux mesures qui l'ont produite (identifiants de F01 et B04) |

Premier pas commun à tous : une machine qui ne prend pas de retard. Sans marge processeur, les carnets vieillissent,
les mesures F01 sortent des minutes, et chaque chantier hérite de trous.

## 5. Travaux livrés le même jour

- #755 · Accueil en un seul bloc plein écran.
- #756 · Graphiques : plein écran réel, gestes des Dérivés, indicateurs du bas distincts, sans grille.
- #757 · Passé des volumes pour le graphique V3 (touche le collecteur `cat-market-tape` : à installer avec accord).
