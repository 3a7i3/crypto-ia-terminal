# EX-MKT-04 · Scanner Radar : contrat `market-radar/2`

Classement des perpétuels MEXC par activité inhabituelle. Observation seulement :
ni signal, ni ordre, ni lien avec PAPER. Règles validées par Mathieu le
2026-12-24 (05:39Z). **Source seulement : rien n'est installé.**

## Calcul

| Élément | Règle |
| --- | --- |
| Univers | contrats MEXC ouverts, cotés et réglés en USDT, sans l'étiquette TradFi (`conceptPlate`). Sans champ d'étiquettes, le contrat est compté dans `coverage.unclassified`. |
| Volume | `amount` des bougies 15 min, en USDT. Admis seulement s'il tient entre `vol × contractSize × low` et `× high`, pour les 673 bougies. |
| Multiple | dernier quart d'heure UTC clos ÷ médiane des 672 précédents, sans recouvrement. `volume_usdt` et `median_usdt` sont publiés en chaînes exactes ; `multiple` est leur rapport arrondi au flottant, pour l'affichage. |
| Plancher | médiane ≥ 10 000 USDT ; en dessous, l'actif reste visible hors classement. |
| Ordre | rapport exact `volume_usdt ÷ median_usdt` décroissant, puis symbole. Deux rapports distincts restent ordonnés même si leurs flottants sont égaux. |
| Variation | (clôture ÷ ouverture − 1) × 100 du même quart d'heure. |
| Amplitude | (plus haut ÷ plus bas − 1) × 100. Seule observation publiée : grosses exécutions et agressivité attendent P3. |
| Mini-courbe | `open`, puis 15 clôtures d'une minute : 16 points, du même prix de départ que la variation (RADAR-01). Le contrat refuse une courbe qui ne redonne pas la variation. |
| Accord des minutes | les 15 minutes doivent redonner le volume, l'ouverture, le plus haut, le plus bas et la clôture du quart d'heure ; sinon `WINDOW_INCOMPLETE`. |
| Prix | dernier prix, en chaîne native, avec l'heure donnée par MEXC. |

Exemple de contrôle : 672 volumes de 100 et un volume de 480 donnent ×4,8.
Un volume nul observé est un vrai ×0 ; une fenêtre ou une minute absente ne vaut jamais zéro.

| Motif hors classement | Sens |
| --- | --- |
| `FEED_INTERRUPTED` | contrat non lu pendant la passe ; relu à la minute suivante |
| `WINDOW_INCOMPLETE` | quart d'heure absent, minute manquante ou sommes différentes ; relu à la minute suivante |
| `HISTORY_SHORT` | moins de 672 fenêtres : actif récent ou trou |
| `UNIT_UNKNOWN` | volume incompatible avec des USDT |
| `MEDIAN_ZERO`, `BELOW_FLOOR` | médiane nulle, ou sous le plancher |

## Chaîne

1. `python -m observability.scanner_radar.collect --output FICHIER`, prévu une fois par minute.
   Avec `--candles DOSSIER`, la passe publie aussi les [bougies](EX_MKT_04_BOUGIES.md) des actifs classés.
   Après un quart d'heure clos (délai de 15 s), la passe relit tout : environ 600 appels publics,
   9 par seconde au plus. Sinon elle lit seulement les prix, en un appel.
2. Un seul fichier d'environ 160 Ko, remplacé d'un bloc. Aucune archive : après un arrêt, la passe
   suivante reconstruit tout. Une passe en échec sort en erreur et laisse le fichier précédent.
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
- L'effet horaire n'est pas corrigé : à une heure creuse, beaucoup de multiples sont sous ×1.
- MEXC ouvre chaque bougie à la clôture précédente : la variation part donc de cette clôture.
- L'étiquette TradFi vient de MEXC et n'est pas vérifiée ailleurs.
- Le Spot, et un classement sur 5 min ou 1 h, ne sont pas branchés. Bougies : [contrat séparé](EX_MKT_04_BOUGIES.md).
- Le verrou vaut pour une machine et pour les mêmes destinations. Deux collecteurs vers des sorties différentes
  s'additionneraient chez MEXC : n'en installer qu'un.
- Le verrou suit le dossier, pas son chemin. Si le dossier des bougies est supprimé pendant une passe, celle-ci
  publie le classement, ne recrée rien et finit en `CANDLES_PASS_FAILED`, code 1. S'il est remplacé, une seconde
  passe peut verrouiller le nouveau dossier et écrire en même temps ; chaque fichier reste entier. Arrêter la
  collecte avant de déplacer ou de vider ce dossier.
- Cadence conseillée : une passe par minute, à la seconde 20, juste après le délai de clôture du quart d'heure. Une
  passe de 120 s au plus garde bougies et prix sous leur limite de 3 min ; au-delà, l'écran affiche le retard.
- Positions ouvertes, financement et historique : [contrat séparé](EX_MKT_06_CONTEXTE.md).
- À décider avant installation : compte et unité systemd, supervision, place sur le VPS.
