# MEO_LEVELS_01 — liquidité affichée, profondeur et pression passive (EX-MKT-01 I3)

Statut : source seulement (PR brouillon). Aucun déploiement. Exige le collecteur B-03 (book_ref) : le producteur
historique d5049bd n'a pas de book_ref, donc pas de levels.json. Les volumes affichés ne garantissent aucune exécution.
**Unités réelles non vérifiées** : `contractSize` par instrument et profondeur livrée par plateforme sont à relever
(lecture seule, réseau) avant toute qualification sur données réelles.

## Calcul (`observability/meo_levels.py`)
- m = (meilleur bid + meilleur ask)/2 local ; plages cumulatives inclusives 5, 25, 100, 250, 500, 1000 pb.
  Bids prix ≥ m(1−b/10⁴), asks prix ≤ m(1+b/10⁴). Près d'une borne (écart relatif ≤ 1e-9), décision en Decimal sur
  la plus courte écriture décimale de chaque flottant (les chaînes de la plateforme).
- Q = Σ q·contractSize (unités de base), L = Σ p·q·contractSize (USDT) ; une seule conversion ; plages jamais additionnées.
- Couverture par côté : COVERED si le dernier niveau reçu est au-delà ou sur la borne ; couvert et vide = 0 ;
  sinon `null` + `NOT_COVERED`.
- Pression I = (B−A)/(B+A) sur notionnels de la même plage : `null` + `NOT_COVERED` ou `EMPTY_BOTH_SIDES`.
- Oracle : Decimal (tests/meo_levels/oracle.py) ; tolérance |x−o| ≤ 1e-9·max(1,|o|) dans l'unité de la valeur.

## Même version que le meilleur bid/ask
`Levels.offer` est appelé dans le même bloc synchrone que `measure` et `board.ok` (aucun `await`) : ccxt ne peut pas
modifier le carnet entre-temps. La ligne porte le `book_ref` publié. Calcul au plus une fois par seconde et par
couple (horloge monotone, au moment du message, jamais à la publication), **quelle que soit la génération**
(GPT-I3-03). Une nouvelle génération dans l'intervalle invalide aussitôt l'ancienne ligne et publie `THROTTLED`
(avec `retry_in_ms`) jusqu'au prochain calcul autorisé. Une recréation du client (I2) efface toutes les lignes de la
plateforme (`EPOCH_INVALIDATED`) avant toute attente.
Toute erreur ou absence du couple efface la ligne (jamais reconduite au-delà d'une rupture).
Jointure avec books.json : seulement si `book_ref` identique (`join_ok`), sinon refus (REF_MISMATCH).

## Agrégation (GPT-I3-01)
À chaque publication, pour chaque ligne : `time_state` réévalué maintenant, avec les contrôles d'I1 (GPT-I3-02) :
GENERATION_BROKEN (génération courante changée), FUTURE_ROW (réception > maintenant), CLOCK_REGRESSION (calcul >
maintenant), NO_SOURCE_TIME, SOURCE_AFTER_RECEIPT (source > réception), SILENT (réception > 2 s), LAGGED_SOURCE
(source > 2 s) ; seules les lignes FRESH sont éligibles, `carried`
(une version plus récente de la même génération a été vue sans recalcul) et `carried_ms`. Trois temps conservés :
`source_ms`, `received_ms`, `computed_ms`.
Agrégat par actif et plage = ratio des sommes sur un ensemble E identique pour les deux côtés : plateformes actives
de la politique, FRESH maintenant, deux côtés couverts. E vide → `null` (`NO_ELIGIBLE_VENUE`) ; dénominateur nul →
`null` (`EMPTY_BOTH_SIDES`). Publiés : `included`, `excluded` avec motif, `source_spread_ms` (max−min des temps
source inclus), `carried`, `composition_changed`. Un changement de composition n'est pas un retrait de liquidité.

## levels.json (`meo-levels/1`)
Fichier séparé à côté de books.json, remplacé atomiquement à chaque publication. books.json et son lecteur sont
inchangés. Pas d'historique ici (doctrine : mémoire bornée) ; des agrégats par minute seraient un lot séparé.
