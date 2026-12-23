# EX-MKT-03 — Contrat des flux de marché

**Statut : source seulement, rien n'est installé.** GO de développement de Mathieu le 2026-12-23. Usage décisionnel :
aucun. Ne modifie ni P1, ni P2, ni PAPER, ni un collecteur actif. Aucune valeur prédictive n'est établie.

Code : `market_data/connectors/mexc.py`, `mexc_book.py`, `market_data/models.py`, `market_data/metrics/flow.py`,
`coverage.py`, `market_data/replay_engine.py`. Lecteurs protégés : `trade_analysis/`,
`observability/market_microstructure_snapshot.py`, `scripts/dashboard_api.py`.
Tests : `tests/test_ex_mkt_03_flux_*.py`. Jeux synthétiques : `tests/fixtures/ex_mkt_03_flux/` (`MANIFEST.json`).

## 1. Règle générale

Une valeur inconnue reste `null` et porte son motif. Elle ne devient ni 0, ni une vente, ni « quiet ».

| Donnée | Règle |
|---|---|
| Sens | `buy`, `sell`, `unknown`. L'inconnu borne le delta : `delta_min` à `delta_max`. |
| Heure | Heure source, sinon `null`. Jamais l'horloge locale. Réception et détection sont d'autres champs. |
| Quantité | Brute en contrats (`raw_qty`), puis en base. Multiplicateur inconnu ou contrat inverse : base `null`, `conversion` = `REFUSED:…`. Table statique : `DEGRADED`, résultat non qualifié. |
| Identité | Identifiant natif, ou vide. Jamais fabriqué. |
| Auto-transaction | `M` brut, et oui, non ou inconnu. Total, total sans les signalées et part non classée côte à côte. |
| Bougie | Close seulement si une bougie postérieure est dans la même réponse. Répartition acheteurs/vendeurs absente = `null`. |
| Isolation | Place, symbole, produit, cotation, règlement, session. |

## 2. Carnet MEXC

Un niveau est `[prix, contrats, ordres]`. La page MEXC du canal depth décrit les deux dernières colonnes dans l'autre ordre.
Preuve retenue, indépendante de cette page : les exécutions. Sur les niveaux touchés par une transaction et encore présents
ensuite, la deuxième colonne baisse souvent exactement de la quantité exécutée, la troisième jamais. La quantité
exécutée dépasse presque toujours la troisième colonne, ce qui serait impossible si c'était la quantité disponible.
Garde-fou : plus d'ordres que de contrats bloque le carnet (`COLUMN_ORDER_VIOLATION`).

`push.depth` est un incrément. Le carnet part d'un instantané REST, applique les versions contiguës et supprime les
quantités nulles. Trou, contradiction, croisement ou message illisible : blocage, nouvel instantané, nouvelle époque.
Un message déjà appliqué ne change rien et **ne publie rien**. Au plus huit demandes d'instantané de suite.

## 3. Sens agresseur

`T = 1` est lu comme un acheteur agresseur. La documentation ne le dit pas, donc `side_basis = UNATTESTED` et chaque
instantané porte `SIDE_CONVENTION_NOT_ATTESTED`. La comparaison avec le carnet antérieur soutient cette lecture ; elle ne
l'atteste pas.

## 4. Cinq faits de collecte

| Champ | Ce qu'il dit | Ce qu'il ne dit pas |
|---|---|---|
| `connection` | la connexion répond | que toutes les transactions sont arrivées |
| `subscription` | la source a confirmé l'abonnement | que le flux est complet |
| `book_continuity` | les versions du carnet se suivent | rien sur les transactions |
| `trade_exhaustiveness` | toujours `NOT_ATTESTED`, ou perte démontrée | un ping ne la certifie jamais |
| `loss` | message illisible ou donnée refusée | qu'il n'y en a pas d'autre |

Une déconnexion donne `CONNECTION_LOST` : l'intervalle n'est pas couvert, sans prouver qu'une transaction a existé.
Un silence donne `NO_TRADE_RECEIVED_ON_LIVE_CONNECTION` ou `SILENCE_NOT_ATTESTED`, jamais un volume nul.

## 5. Calculs

- Fenêtres `[début, fin)` alignées sur l'époque UTC ; vides résumées ; première et dernière marquées partielles.
- Sommes en décimal exact. `build_bars` (`observability/market_flow/trades.py`) sert de juge indépendant dans les tests
  seulement : ce paquet reste isolé, `market_data/` ne l'importe pas.
- Absorption, balayage et murs : aucun seuil par défaut. Sans seuil, `THRESHOLD_NOT_CONFIGURED`, et les mesures
  descriptives continuent. Une détection est un `CANDIDATE`.
- Un mur disparu est `undetermined` sauf carnet contigu, profondeur suffisante et transactions présentes. Même alors,
  l'attribution reste `NOT_DEMONSTRATED`.

## 6. Liquidité indisponible dans le LMI

Carnet absent, seul, incrémental, bloqué, d'une autre époque ou mesure de plus de 5 s : `liquidity = null`,
`state = null`. Seul `quiet` reste possible, car il ne dépend que du volume. Le tableau de bord, le message radar et la
projection opérateur affichent l'indisponibilité et ne comptent pas d'événement. Sortie versionnée `lmi/2` : ses valeurs ne
se comparent pas à celles d'avant, calculées sur des incréments pris pour des carnets.

## 7. Rejeu

Chaque ligne reçoit un sort (`stats.fates`) et leur somme égale les lignes lues. Doublon, contradiction, retard, heure
absente et conversion refusée sont comptés, et leurs volumes restent visibles dans la fin de fichier. Un carnet ne sert
que s'il précède la transaction, était déjà reçu et a moins de 5 s. Deux passages donnent les mêmes octets, et ajouter la
suite d'un fichier ne change aucune sortie passée. Les lignes sans `schema_version` sont lues mais non qualifiées.

## 8. Limites connues

- Hyperliquid : le flux ne dit pas si un carnet est complet, donc pas de liquidité LMI. Son heure absente et la clôture de
  ses bougies ne sont pas corrigées ici.
- Un balayage dont toutes les transactions portent la même milliseconde n'est pas relevé (comportement antérieur).
- `LiquidityTracker` retranche 5 s de transactions à chaque différence de carnet, et les seuils propres à
  `trade_analysis/` restent en place : décisions à part.
- Les pertes sont datées par l'horloge locale, les transactions par la source.
- Un fichier d'état LMI écrit par l'ancienne version garde ses zéros fabriqués jusqu'à sa réécriture.
