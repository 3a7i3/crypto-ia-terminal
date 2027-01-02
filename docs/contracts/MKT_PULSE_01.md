# MKT-PULSE-01 · contrat `market-pulse/1`

Indice, volume et participation d'un panier fixe de contrats perpétuels. Observation seulement : `decision_allowed` vaut
toujours `false`. **Source seulement : rien n'est installé.**

`GET /api/operator/v1/market/pulse?interval=15m&weights=equal` · intervalles `1m 5m 15m 30m 1h` · poids `equal` ou `volume`.
Exemple lisible par un agent : [`examples/market_pulse_1.json`](examples/market_pulse_1.json).

## Source

Les fichiers [`market-candles/2`](EX_MKT_04_BOUGIES.md) déjà publiés par le Radar, minutes closes seulement. Aucun appel aux
exchanges. Un seul calcul en mémoire dans l'API : un fichier n'est relu que s'il a changé, une bougie n'est refaite que si une
de ses minutes change. Aucun cache sur disque, aucune écriture.

## Calcul

| Élément | Règle |
| --- | --- |
| Panier | `CAT-PULSE-8` version 1, fixé dans `observability/market_pulse/index.py` : BTC, ETH, DOGE, ADA sur OKX, SOL sur MEXC, LINK, XRP, AVAX sur Gate. Indépendant du classement et des choix de collecte |
| Source d'un actif | exchange **et** contrat fixés par le panier. Si le Radar change d'exchange, l'actif devient `SOURCE_CHANGED`, jamais remplacé |
| Indice | `I(t) = 100 × Σ w × P(t) / P(t0)` ; `P(t)` = clôture de la minute qui finit à `t` |
| Ancrage `t0` | chaque lundi 00:00 UTC, avec la clôture qui le précède |
| Poids `equal` | 1/8 chacun |
| Poids `volume` | part du montant USDT des 24 h **avant** `t0`, figée jusqu'au lundi suivant ; un quart d'heure absent rend les poids inconnus |
| Changement de base | bougies d'avant et d'après ont des `base_ms` différents : leurs niveaux ne se comparent pas, et l'écran coupe le tracé |
| Nouveau panier | nouvelle version, effective à un ancrage seulement |
| Bougie de 15 min | 16 clôtures synchrones, borne initiale comprise, et 15 volumes neufs |
| Haut, bas | extrêmes des instants synchrones (`resolution_s` = 60). À 1 min, seules les deux bornes sont connues. Ce ne sont pas des mèches de transactions |
| Contribution | `100 × w × (P(fin) − P(début)) / P(t0)`, en points. Leur somme vaut clôture − ouverture avant arrondi |
| `leader` | plus forte contribution en valeur absolue ; `null` si une seule manque. Ni cause, ni premier à bouger |
| Participation | actifs en hausse, en baisse, stables, et `unknown` |
| `top3_share_pct` | trois plus forts volumes de la période ; `null` si le volume est nul ou incomplet |

## Absences

| Cas | Effet |
| --- | --- |
| Une clôture manque | `ohlc` nul, `state` `INCOMPLETE`, motif par actif dans `reasons`. Ni interpolation, ni poids redistribués |
| Une minute de volume manque | `volume_usdt` nul ; `volume_read_usdt` est un minimum |
| Source en retard | la dernière bougie attend 240 s au plus, puis paraît incomplète |
| Motifs | `FILE_MISSING`, `FILE_INVALID`, `SOURCE_CHANGED`, `LATE`, `MINUTE_MISSING`, `ANCHOR_MISSING`, `WEIGHT_UNKNOWN` |
| `retrospective` | base ancrée avant la définition du panier (`defined_ms`) : description du passé, pas un résultat hors échantillon |

## Heures

**Une version calculée ne peut servir qu'à partir de `available_at_ms`. S'il est nul, elle ne doit pas servir.** C'est la seule
règle, rejeu compris ; aucun autre champ ne la remplace, seul ou combiné.

`available_at_ms` est le plus tardif des instants où ce serveur a observé chaque valeur **telle qu'il la tient**, corrigée ou
non : toutes les clôtures et tous les montants de la bougie, les prix d'ancrage et, en poids `volume`, les 96 quarts d'heure
qui fixent les poids. Il est nul si la bougie est `INCOMPLETE`, ou si une seule de ces heures n'est pas prouvée : fichier lu
« avant » la lecture du collecteur, horloge du serveur qui recule, heure antérieure à la fin de la bougie ou postérieure à la
réponse. Une valeur relue à l'identique sous une horloge cohérente redevient prouvée à partir de cette relecture, jamais avant.
Par prudence, la correction d'un montant lu avec une clôture utile compte aussi : elle peut retarder l'instant, jamais l'avancer.

Les autres heures décrivent la provenance. Une bougie, sa base comprise, prend celles de sa valeur arrivée en dernier ; elles
sont nulles tant qu'une valeur manque.

| Champ | Ce qu'il mesure |
| --- | --- |
| `end_ms` | l'évènement : fin de la bougie |
| `collector_read_ms` | lecture par le collecteur, inscrite dans le document où ce serveur a trouvé la valeur |
| `published_ms` | écriture de ce fichier, d'après le système de fichiers ; `null` si elle précède la lecture du collecteur ou suit celle du serveur (fichier copié) |
| `first_observed_ms` | première observation effective : horloge du serveur **après** lecture du fichier. Une republication ou une correction ne la change pas |
| `observed_at_start` | `true` : la valeur était déjà dans le fichier au démarrage. Elle était disponible plus tôt, on ne sait pas depuis quand ; `first_observed_ms` reste l'heure du démarrage |
| `available_at_ms` | disponibilité de la version servie, définie ci-dessus |
| `corrected_ms` | dernière correction observée d'une valeur déjà servie ; `null` si aucune n'a été vue. Les corrections antérieures au démarrage sont inconnues |

`corrected_ms` et `first_observed_ms` peuvent venir de deux valeurs différentes. Exemple : une composante observée à 62 000 ms,
corrigée à 75 000 ms, et la dernière observée à 125 000 ms donnent `corrected_ms` = 75 000 et `first_observed_ms` = 125 000.
`available_at_ms` vaut 125 000. La règle précédente, `corrected_ms` s'il existe, anticipait de 50 000 ms : elle est retirée.
Le serveur lit les fichiers à la demande : sans visite, l'observation est plus tardive que la publication, jamais plus tôt.
Rien n'est gardé sur disque : après un redémarrage, les observations passées sont perdues et toutes les heures repartent.

Erreurs : `PULSE_BAD_REQUEST` (400), `PULSE_NOT_CONFIGURED`, `PULSE_MISSING`, `PULSE_TOO_OLD` (503).

## Limites

Un seul exchange par actif : le volume n'est pas celui du marché entier. Huit grandes cryptos, pas « le marché ». L'historique
s'arrête à 24 h. Le volume du panier et la profondeur d'une seule source ne disent rien sur la cause d'un mouvement.

## Ajouts aux vues de transactions

`market/candles` accepte `interval=30m` : deux quarts d’heure publiés réunis ; s’il en manque un, la demi-heure manque. `market/tape/*` accepte `interval=30m`. `market/tape/footprint` accepte `end` (ms) : même fenêtre, finissant dans le passé gardé.
