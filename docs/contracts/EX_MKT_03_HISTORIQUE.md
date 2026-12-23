# EX-MKT-03 · Contrat P1, lecture historique du marché

Laboratoire hors ligne (`research/ex_mkt_03`), nature RESEARCH. Il décrit ce que des bougies closes montrent
entre D − W et D. Il ne prédit rien, ne donne aucun ordre et n'est relié à aucun service, à l'API, à PAPER,
PPL ou FIN. Schéma de sortie : `marche-historique/2`.

## 1. Entrées

| Lot | Lecteur | Identité produite |
| --- | --- | --- |
| Bougies 1 min MEXC, perpétuels linéaires | `series.lire_lot_mexc` | `MEXC:PERP:BASE/USDT` |
| `decision-lab-candles/1`, Kraken spot, 1 h | `decision_lab.inputs.load_candles`, réutilisé tel quel | `KRAKEN:SPOT:BASE/USDT` |

- Une série réunit des lots de même instrument, même taille de contrat et même pas, sinon refus.
- Les données réelles restent hors de Git. `lire-mexc` est une lecture manuelle, bornée à 31 jours, jamais réécrite.

## 2. Bougies

- Une bougie couvre `[ts, ts + pas)` en UTC. Elle compte si `ts + pas ≤ D` et `ts + pas ≤ heure de lecture`.
- Doublon identique : compté une fois. Deux valeurs closes différentes : bougie inconnue (`CONFLIT`).
- Volume nul : prix reporté, donc bougie comptée mais jamais mesurée.
- Consolidation 5 min, 10 min, 15 min, 1 h, 4 h, 1 j : toutes les bougies élémentaires sont exigées.
- Une variation existe seulement si toutes les bougies entre ses deux clôtures sont utilisables.
- Chaque rejet a un compteur. Aucune valeur inconnue ne devient zéro.

## 3. Fenêtre et référence

- Analyse `[D − W, D)`, W = 24, 48, 72 ou 168 h. Référence `[D − W − 168 h, D − W)`, toujours disjointe.
- Les deux couvertures sont contrôlées séparément, au seuil **expérimental** de 95 %.
- Sous le seuil : `ANALYSE_INSUFFISANTE` (actif hors classement, listé) ou `REFERENCE_INSUFFISANTE` (aucun score).
- Une durée exige aussi 20 durées indépendantes en référence. Sept jours ne suffisent donc pas pour l'horizon 1 j.

## 4. Mouvements

- **Horizons fixes** : variations glissantes de clôture à clôture. Les plus fortes sont gardées sans recouvrement.
- **Suites** : variations consécutives de même signe, à partir de 5 min. Une variation nulle ou un trou les termine.
  `debut_tronque` et `en_cours` signalent une suite coupée par un bord.
- **Scores** : `racine` = |v| / (médiane d'un pas × √n) ; `empirique` = |v| / médiane des variations de même durée ;
  `rang` = part de la référence inférieure ou égale. Les classements utilisent le score empirique.
- **Population comparée** : toutes les variations glissantes de même durée des 168 h de référence du même instrument.
  `reference_effectif` donne leur nombre, `reference_au_moins_egales` combien égalent ou dépassent le mouvement.
- **Récents** : uniquement les mesures de rang ≥ 0,95. La part qui passe ce filtre n'est jamais supposée :
  `frequences_notables` la mesure par méthode et par échelle, ou vaut `null` sans référence.
- **Épisodes** : mesures notables d'un même actif et de même sens, à partir de 5 min, partageant au moins la moitié
  de la durée la plus courte avec l'ancre. Les bornes affichées sont celles de l'ancre.
- **Dynamique** : deux durées égales consécutives, z = variation / médiane habituelle, seuil s = 0,5.
  Dans l'ordre : donnée absente → `DONNEES_INSUFFISANTES` ; |z1| < s → `STABILISATION` ; signes opposés et |z0| ≥ s →
  `RETOURNEMENT` ; |z1| − |z0| ≥ s → `ACCELERATION` ; ≤ −s → `DECELERATION` ; sinon `VITESSE_COMPARABLE`,
  c'est-à-dire égale à la tolérance s près.

Biais connu : une suite est choisie après coup pour son sens constant, puis comparée à toutes les variations de même
durée. Son rang n'est donc pas une probabilité, et le seuil 0,95 ne fixe pas la part des mouvements retenus. Comparer
les suites à des suites de même longueur est obligatoire avant P6.

## 5. Indice collectif

Par panel (même place, nature, cotation et pas) et par horizon : médiane, dispersion (écart absolu médian, étendue),
parts en hausse, en baisse et stables, couverture, classement, contribution = variation / somme des |variations|.
Un instant sous 95 % de couverture est écarté et compté. L'univers reste celui des lots fournis : jamais « le marché ».

## 6. Causalité et reproductibilité

- Ajouter ou falsifier des bougies après D ne change aucune mesure à D.
- `disponibilite` vaut `RETROSPECTIVE` dès qu'un lot a été lu après D : CAT ne connaissait pas ces bougies à D.
- Mêmes lots, même coupure, mêmes paramètres : mêmes octets et même `empreinte`, sans horloge dans le document.

## 7. Hors périmètre

Absorption, agression et flux ne se déduisent pas des bougies. ZigZag adaptatif reporté. Aucune interprétation
prédictive d'un score, d'une impulsion ou d'un nombre d'observations I1.
