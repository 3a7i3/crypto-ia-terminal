# F06 · Positions, financement et écart à l'indice

Collecte : `observability/market_tape`. Contrôle : calcul de recherche, hors de la machine, sur des copies. Rien n'est qualifié ici.

## Ce que le fichier `derives/<actif>.json` gagne

`samples` et le schéma `market-tape-derivatives/1` ne changent pas : un ancien lecteur ignore les deux champs ajoutés.

| Champ | Contenu |
| --- | --- |
| `marks` | par relevé et par exchange : `[heure de lecture, prix de marque, indice, dernier taux réglé en %, période en heures]` |
| `refused` | `[heure, exchange, "positions", quantité refusée, dernière quantité admise]` |

`null` : non publié ou non lu, jamais zéro. HTX ne publie pas le prix de marque avec le reste. Le taux réglé vient d'OKX et de KuCoin
seulement. Si la lecture facultative de l'indice échoue, les positions restent lues.

## Positions refusées (HTX)

HTX publie par moments, autour de l'heure et de la demie, une quantité fausse d'environ 20 %. Un saut de plus de 5 % devient inconnu tant
qu'il ne dure pas dix minutes. La valeur n'est ni corrigée ni remplacée, et le refus est écrit. Ces bornes sont techniques, pas validées.

- Un vrai saut brutal est admis avec dix minutes de retard.
- Si le collecteur démarre sur une valeur fausse, il refuse d'abord les bonnes, pendant dix minutes au plus.
- Une valeur fausse qui dure plus de dix minutes serait admise ; aucune n'a été vue dans les 643 relevés.
- Pendant un refus au dernier relevé, HTX sort du total affiché et l'écran ne le compte plus parmi les exchanges lus.

## Mesures

| Mesure | Définition | Quand elle manque |
| --- | --- | --- |
| Rapport des positions | quantité relevée / quantité officielle ; critère proposé : 0,99 à 1,01 | plus de 15 min entre les deux : `NON COMPARABLE` |
| Variation | en quantité et en USDT ; `trompeur` si les deux n'ont pas le même sens | sans relevé assez ancien : `null` |
| Écart à l'indice | prix de marque / indice du même exchange, en points de base ; ce n'est pas un prix comptant échangeable | `null` |
| Prévu contre réglé | dernier taux prévu avant le règlement, moins le taux publié ensuite | règlement sans relevé avant lui : non compté |

`python -m research.qualification.f06_derives DOSSIER_DERIVES BTC_USDT`

## Mesuré le 2026-12-28

- **Positions**, relevé de 12:00 UTC contre lecture publique cinq minutes après, BTC et SOL, six exchanges : 11 rapports sur 12 entre 0,99
  et 1,01. Le douzième, Gate BTC (0,987), est un vrai mouvement : l'historique
  officiel de Gate passe de 44 259 à 44 921 BTC entre 12:04 et 12:05, et donne 44 334 BTC à 12:00 contre 44 326 relevés.
- **Convention de Gate** : son historique (`contract_stats`) compte les deux côtés, soit le double de `position_size`. Il est divisé par
  deux ci-dessus ; le collecteur utilise `position_size`, compté une fois.
- **HTX** : 48 relevés de BTC refusés sur 643, aucun pour SOL.
- **Taux prévu contre réglé** : 0,0016 point d'écart au plus, sept règlements par exchange.
- **Indice** : BTC, KuCoin +11,6 points de base ; les autres entre −4,6 et −5,6. Un seul instant.

Un relevé ne vaut pas les 14 jours prévus.
