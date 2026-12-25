# EX-MKT-04 · Scanner Radar : contrat `market-radar/4`

Depuis le contrat 4, les volumes de six exchanges sont additionnés : [règles et format](EX_MKT_08_EXCHANGES.md). Ce qui suit
décrit la règle appliquée à cette somme ; les mesures datées portent sur MEXC seul.

Classement des perpétuels par activité inhabituelle. Observation seulement :
ni signal, ni ordre, ni lien avec PAPER. Règles validées par Mathieu le
2026-12-24 (05:39Z) ; comparaison à la même heure décidée le 2026-12-25 (05:06Z). **Source seulement : rien n'est installé.**

## Calcul

| Élément | Règle |
| --- | --- |
| Univers | contrats perpétuels crypto ouverts, cotés et réglés en USDT, de six exchanges. Un contrat au nom ou à la taille illisible est compté dans `coverage.unclassified`. |
| Volume | montant des bougies 15 min, en USDT. Admis seulement s'il tient entre `vol × contractSize × low` et `× high`, pour les 677 bougies. |
| Multiple | dernier quart d'heure UTC clos ÷ volume habituel de l'actif **à la même heure** : médiane de 63 quarts d'heure, soit, pour chacun des 7 jours précédents, le même quart d'heure et les 4 de chaque côté (± 1 h). Le jour même n'y entre pas. Ce volume habituel est ramené entre la moitié et le double de la médiane des 7 jours. `volume_usdt` et `usual_usdt` sont publiés en chaînes exactes ; `multiple` est leur rapport arrondi au flottant, pour l'affichage. |
| Plancher | médiane des 672 quarts d'heure précédents (`median_7d_usdt`) ≥ 10 000 USDT, à toute heure ; en dessous, l'actif reste visible hors classement. |
| Ordre | rapport exact `volume_usdt ÷ usual_usdt` décroissant, puis symbole. Deux rapports distincts restent ordonnés même si leurs flottants sont égaux. |
| Variation | (clôture ÷ ouverture − 1) × 100 du même quart d'heure. |
| Amplitude | (plus haut ÷ plus bas − 1) × 100. Seule observation publiée : grosses exécutions et agressivité attendent P3. |
| Mini-courbe | `open`, puis 15 clôtures d'une minute : 16 points, du même prix de départ que la variation (RADAR-01). Le contrat refuse une courbe qui ne redonne pas la variation. |
| Accord des minutes | les 15 minutes doivent redonner le volume, le plus haut, le plus bas et la clôture du quart d'heure ([exceptions](EX_MKT_08_EXCHANGES.md)) ; sinon l'exchange suivant, puis `WINDOW_INCOMPLETE`. |
| Prix | dernier prix, en chaîne native, avec l'heure donnée par l'exchange de référence, ramené à une unité de la crypto. |

Exemple de contrôle : des volumes habituels de 100 à cette heure et un volume de 480 donnent ×4,8.
Un volume nul observé est un vrai ×0 ; une fenêtre ou une minute absente ne vaut jamais zéro.

| Motif hors classement | Sens |
| --- | --- |
| `FEED_INTERRUPTED` | contrat non lu pendant la passe ; relu à la minute suivante |
| `WINDOW_INCOMPLETE` | quart d'heure absent, minute manquante ou sommes différentes ; relu à la minute suivante |
| `HISTORY_SHORT` | moins de 676 quarts d'heure (7 jours et 1 h) : actif récent ou trou |
| `UNIT_UNKNOWN` | volume incompatible avec des USDT |
| `MEDIAN_ZERO`, `BELOW_FLOOR` | médiane des 7 jours nulle, ou sous le plancher |

### Effet mesuré de la même heure

58 actifs, 3 250 quarts d'heure (34 jours), bougies publiques MEXC lues le 2026-12-25, plancher appliqué. Pour chaque quart
d'heure, on prend le multiple médian des actifs, puis sa médiane pour chaque heure UTC. Sans effet horaire, les deux
premières colonnes seraient égales.

| Référence | Heure la plus creuse | Heure la plus pleine | Actifs à ×2 ou plus, selon l'heure | Habitude ÷ médiane 7 jours |
| --- | --- | --- | --- | --- |
| 7 jours, toutes heures (avant) | ×0,58 | ×1,45 | 5,4 à 19,1 | 1 |
| même heure, sans borne | ×0,81 | ×0,99 | 8,2 à 11,9 | 0,02 à 4,43 |
| **même heure, bornée (retenue)** | ×0,81 | ×0,99 | 8,3 à 11,9 | 0,5 à 2 |

La borne ne coûte rien à la correction et limite les faux premiers. Exemple réel, HOME_USDT le 2026-12-25 à 04:45 UTC : volume
réveillé depuis trois jours, 1 107 USDT de médiane à cette heure contre 18 594 sur 7 jours, soit ×23,7 sans borne, ×2,8 avec,
×1,4 avant. En moyenne, 18 des 20 premiers restent ceux de l'ancienne règle. Mesure descriptive : elle ne dit rien d'un gain.

## Chaîne

1. `python -m observability.scanner_radar.collect --output FICHIER`, prévu une fois par minute.
   Avec `--candles DOSSIER`, la passe publie aussi les [bougies](EX_MKT_04_BOUGIES.md) des actifs classés.
   Après un quart d'heure clos (délai de 15 s), la passe lit les dernières bougies de chaque contrat. Sinon elle lit
   seulement les prix, en un appel par exchange.
2. Un fichier d'environ 450 Ko, remplacé d'un bloc, et la mémoire des volumes. Aucune archive : après un arrêt, la
   passe suivante reconstruit tout. Une passe en échec sort en erreur et laisse le fichier précédent.
   **Une seule passe à la fois.** La passe complète dépasse une minute. Un verrou du noyau est pris sur le fichier
   publié (`.FICHIER.lock`) et sur le dossier des bougies (`.lock`), avant de relire l'état précédent. Un lancement
   qui trouve une passe en cours s'arrête aussitôt : aucun appel, aucune écriture, `RADAR_PASS_SKIPPED`, code 0. Il
   n'est pas mis en attente ; le lancement suivant reprend. Le noyau rend le verrou même après un arrêt brutal, et la
   commande est tuée à 300 s, pour qu'une réponse sans fin ne bloque pas les suivantes. Les fichiers de verrou
   restent en place : ne pas les supprimer.
   **Une destination demandée est toujours verrouillée** (INT-02). Avec `--candles`, un dossier absent, invalide ou
   non accessible en écriture, ou un verrou inutilisable, refuse la passe : `RADAR_CONFIG_INVALID` et son motif,
   code 2, aucun appel, aucune publication. Le dossier n'est jamais créé par la commande.
3. `GET /api/operator/v1/market/scanner-radar` lit `OPERATOR_SCANNER_RADAR_PATH`, valide le contrat et
   ajoute `served_ms` et `late`. Retard : 20 min après la fin de la fenêtre. Refus (503) : au-delà
   de 2 h, fichier absent, invalide, futur ou route non configurée.
4. L'interface fait une seule lecture partagée, toutes les 30 s. Elle ignore une réponse plus ancienne
   que celle affichée et ne recalcule ni valeur ni ordre. Elle ne bascule jamais vers la démo.

## Affichage

- **En haut** : actifs classés et analysés (`coverage.ranked`, `coverage.read`), période UTC, heure de publication
  (`generated_ms`), puis deux états séparés. Un avertissement s'ajoute si des contrats n'ont pas été lus.

| Classement, du plus grave au plus léger | Condition |
| --- | --- |
| Lecture interrompue | la dernière lecture a échoué ; heure de la dernière réponse affichée |
| Classement en retard | `late` : quart d'heure suivant absent 20 min après la fin de la période |
| Classement partiel | `coverage.read` < `coverage.contracts` |
| Classement complet | aucun des cas précédents |

Les prix sont comptés **sur les seuls actifs classés** (RADAR-02) : un prix récent hors classement ne compte pas.
Récent = 180 000 ms au plus, à l'heure du serveur ; pendant une coupure, les prix continuent de vieillir.

| Prix | Condition |
| --- | --- |
| Prix à jour | tous récents |
| N prix anciens ou absents | au moins un récent ; nombres d'anciens et d'absents affichés |
| Aucun prix récent | aucun récent |
| Aucun actif classé | classement vide |

Ce seuil de 3 min convient à l'observation. Il est à réévaluer avant tout usage pour une décision d'exécution rapide.

- **Carte** : `volume_usdt` abrégé ; un appui long montre la valeur publiée. Un prix de plus de 3 min porte son heure.
- **Hors classement** : section repliée, nombre d'actifs par motif, filtre et recherche. L'ordre publié est gardé.
- **Logos** : fichiers locaux relus un par un ([règle](../../frontend/src/market/assets/README.md)), sinon trois lettres.

## Limites

- Le nouveau classement arrive environ deux minutes après la fin du quart d'heure.
- Seule l'heure est corrigée. Le week-end et les jours fériés restent comparés aux 7 derniers jours : tout le marché
  peut alors paraître faible. 63 quarts d'heure font une référence plus bruitée que 672.
- À une heure creuse, le volume habituel peut descendre à 5 000 USDT (moitié du plancher) : un multiple élevé peut alors
  venir d'un montant modeste, visible sur la carte.
- Fichier d'une règle précédente (`market-radar/2` ou `3`) : le collecteur le reconstruit, l'API et l'interface le refusent.
  Installer le collecteur puis l'API et l'interface dans la foulée. Les rangs de l'historique relevés avant
  l'installation suivent l'ancienne règle ; ils sortent de l'écran en 24 h.
- MEXC ouvre chaque bougie à la clôture précédente : la variation part donc de cette clôture.
- L'étiquette qui écarte actions et matières premières vient de chaque exchange et n'est pas vérifiée ailleurs.
- Le Spot, et un classement sur 5 min ou 1 h, ne sont pas branchés. Bougies : [contrat séparé](EX_MKT_04_BOUGIES.md).
- Le verrou vaut pour une machine et pour les mêmes destinations. Deux collecteurs vers des sorties différentes
  s'additionneraient chez les exchanges : n'en installer qu'un.
- Le verrou suit le dossier, pas son chemin. Si le dossier des bougies est supprimé pendant une passe, celle-ci
  publie le classement, ne recrée rien et finit en `CANDLES_PASS_FAILED`, code 1. S'il est remplacé, une seconde
  passe peut verrouiller le nouveau dossier et écrire en même temps ; chaque fichier reste entier. Arrêter la
  collecte avant de déplacer ou de vider ce dossier.
- Cadence conseillée : une passe par minute, à la seconde 20, juste après le délai de clôture du quart d'heure. Une
  passe de 120 s au plus garde bougies et prix sous leur limite de 3 min ; au-delà, l'écran affiche le retard.
- Positions ouvertes, financement et historique : [contrat séparé](EX_MKT_06_CONTEXTE.md).
- À décider avant installation : compte et unité systemd, supervision, place sur le VPS.
