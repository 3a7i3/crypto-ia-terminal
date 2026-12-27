# EX-MKT-18 · DOM + Tape en direct

DOM + Tape, dans le même bloc que le Footprint et juste sous ses bougies, pour BTC, ETH et SOL. Depuis EX-MKT-23, l'écran montre cinq prix de chaque côté et les dernières transactions ; les autres cryptos ont la même vue, tirée de `orders` et `live`. Il lit l'historique continu d'[EX-MKT-17](EX_MKT_17_CARNETS.md).
Route : `GET /api/operator/v1/market/tape/dom?symbol&source&step&size`, schéma `market-tape-dom/1`. Observation seule :
aucun signal, aucune décision, aucune écriture.

| Paramètre | Valeurs |
| --- | --- |
| `source` | `ALL` ou un des six exchanges |
| `step` | 1, 2 ou 5 tranches par ligne (BTC 1 $, ETH 0,05 $, SOL 0,01 $) |
| `size` | `all`, `big` (10 % des plus gros ordres de la fenêtre), `huge` (1 %) |

## Règles

- **Source.** Le fichier de l'heure en cours, lu par ses seules lignes nouvelles. Fenêtre de 5 minutes, un relevé par seconde.
- **Un exchange** : vrais prix. Une vente est rangée au bord haut de sa ligne, un achat au bord bas.
- **`ALL`** : distance au milieu de chaque carnet, car les prix bruts diffèrent d'un exchange à l'autre. Une tranche entre dans la
  ligne où elle est contenue en entier : un cumul ne contient jamais un ordre plus éloigné que sa distance, et le rang d'une ligne
  est exact à une tranche près.
- **Inconnu** : `usdt` nul au-delà des tranches relevées, `partial` quand un exchange manque à cette ligne, `total_partial` ensuite.
- **Fraîcheur** : un carnet de plus de 5 s sort de l'échelle et passe dans `missing`. `late` : état du collecteur de plus de 15 s, ou
  disque plein.
- **Mur** : ligne complète d'au moins 4 fois la médiane de son côté. Disparu quand il perd la moitié : `executed` si au moins 50 % de la
  baisse s'est échangée à ce prix, `withdrawn` sous 20 %, `mixed` entre les deux. Estimation. Une coupure du carnet efface les murs
  suivis, sans verdict.
- **Transactions** : même exchange, même milliseconde, même sens = une ligne. `trades_partial` : lecture coupée depuis moins d'une minute.
- **Pression** : somme sur 10 s de la pression au meilleur prix, calculée message par message par le collecteur.

Contrôle : `research/market_books/juge_dom.py` refait échelle et montants en fractions exactes, sans les fonctions de la route.
