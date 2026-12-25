# EX-MKT-06 · Positions ouvertes, financement et historique : contrat `market-context/2`

Demandé par Mathieu le 2026-12-25 (02:55Z et 02:56Z) pour mieux observer le marché. Observation seulement : ni signal,
ni seuil, ni ordre, ni lien avec PAPER. **Source seulement : rien n'est installé.**

## Pourquoi un relevé

La réponse `ticker` de MEXC, déjà lue à chaque passe du [Scanner](EX_MKT_04_SCANNER_RADAR.md), donne les positions
ouvertes, le financement et l'indice ; ils étaient ignorés. Aucun historique public des positions ouvertes n'a été
trouvé chez MEXC : ce qui n'est pas relevé est perdu. Le classement, lui, était remplacé à chaque passe.

## Valeurs

| Valeur | Règle |
| --- | --- |
| `held_contracts` | `holdVol`, nombre de contrats ouverts, texte exact |
| `held_usdt` | `holdVol × contractSize × fairPrice`, arrondi au centime |
| `held_changes` | variation du **nombre de contrats** entre deux relevés, à 15 min, 1 h, 4 h et 24 h. Un mouvement de prix n'y entre pas. Taille de contrat modifiée ou base nulle : `ABSENT`. |
| `funding_pct` | `fundingRate × 100`. Positif : les acheteurs paient les vendeurs. La durée de la période varie selon le contrat et n'est pas publiée ici. |
| `gap_pct` | (`fairPrice` ÷ `indexPrice` − 1) × 100 |
| `entries` | entrées dans les 10 premiers, sur 24 h, avec le prix relevé ensuite à 15 min, 1 h, 4 h et 24 h |

Une valeur illisible vaut `null`, seule. Une mesure est `READ`, `PENDING` (heure à venir, ou plus ancienne que le
premier relevé) ou `ABSENT` (relevé manquant). Jamais zéro par défaut.

**Entrée** : l'actif est dans les 10 premiers et ne l'était pas au quart d'heure précédent. Il faut les deux relevés, et
que l'actif ait été lu dans le premier, sur tous les exchanges ; sinon la présence est comptée dans `history.unverified`. Le prix d'entrée est
relevé **après** la publication du classement : c'est un prix que l'opérateur pouvait voir. Entrée et suites sont lues sur le même exchange, publié dans `venue`. `partial` signale un
classement où des contrats n'avaient pas été lus. Le chiffre 10 fixe l'étendue affichée, rien d'autre.

## Chaîne

1. `collect --context DOSSIER`, avec le dossier existant et durable. Même verrou et mêmes refus que `--candles`.
   Aucun appel de plus à MEXC, sauf `detail` tant qu'aucun relevé ne donne la taille des contrats.
2. `quarts/<fin de fenêtre>.json` : un relevé par quart d'heure pour tous les contrats MEXC et les prix suivis, jamais modifié, environ 31 Ko,
   gardé 30 jours (environ 90 Mo). Il attend 5 min les contrats en panne. Au-delà de 10 min, il n'est plus pris.
3. `contexte.json`, remplacé à chaque passe : valeurs des actifs classés, variations et entrées.
   Le classement est publié avant. Une panne du contexte donne `CONTEXT_PASS_FAILED` et le code 1, sans le retenir.
4. `GET /api/operator/v1/market/context` lit `OPERATOR_MARKET_CONTEXT_PATH`, valide et ajoute `served_ms` et `late`
   (plus de 3 min). Refus (503) au-delà de 2 h, ou si le fichier est absent, invalide ou futur.
5. L'interface lit une fois par minute, dans Microstructure et Historique seulement. Elle ne recalcule rien.

## Limites

- Les variations et l'historique commencent à l'installation ; la colonne 24 h se remplit après un jour.
- Les relevés sont pris une à cinq minutes après la fin du quart d'heure ; chaque heure exacte est publiée.
- Les positions ouvertes sont celles de MEXC seulement, telles que MEXC les déclare. Elles ne disent pas qui achète ou vend.
- Une hausse après une entrée ne prouve rien : ni coûts, ni comparaison avec le reste du marché, et des entrées
  voisines ne sont pas indépendantes. Toute étude demande un protocole séparé.
