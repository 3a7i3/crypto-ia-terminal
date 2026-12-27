# EX-MKT-24 · Dérivés unifiés

Demandé par Mathieu le 2026-12-27 (09:39Z) : un seul graphique, un bouton pour la bookmap de tous les exchanges réunis, avec
les leviers. Observation seulement. **Une fusion n'installe rien.**

## Exchanges

Mesuré le 2026-12-27 depuis `cat-workers01` (États-Unis), sans clé.

| Exchange | Lu | Sorties de force |
| --- | --- | --- |
| MEXC, KuCoin | oui | aucun flux public pour tout le marché |
| OKX, Gate, HTX | oui | oui |
| Bitget | oui | oui, connexion continue : la plus grosse de chaque côté, par contrat et par seconde, donc un minimum |
| Hyperliquid | oui, transactions en connexion continue | pas de flux pour tout le marché ; prix de liquidation des adresses suivies |
| Coinbase | oui, sur Deribit, où ses perpétuels se négocient depuis le 1er octobre 2026 | oui |
| Kraken | oui (Futures) | oui |
| Binance | **non** : HTTP 451, pays du serveur refusé | non |
| Bybit | **non** : HTTP 403, pays du serveur refusé | non |

Un refus de pays n'est pas contourné : ni proxy, ni relais. Un contrat des trois nouveaux n'est admis que si son prix est à
moins de 3 % des autres : le même nom peut désigner deux cryptos.

- **Bitget** : `side` est le côté de la position sortie. Vérifié sur quatre cas : le prix de faillite publié est du côté
  attendu du marché (au-dessus pour un short, au-dessous pour un long).
- **Deribit** : BTC et ETH sont lus sur les contrats inverses, en dollars, où se trouve la liquidité ; les autres en USDC.

## Vue `bookmap`

`columns` : par bougie, `[début, premier rang, achats, ventes, exchanges]`, ou `null` sans relevé. Rang × `price_step` donne le
bas du niveau. `exchanges` compte ceux qui publiaient ce prix ; à 0, la quantité est **inconnue**, pas nulle. Un exchange ne
montre qu'une partie de son carnet : loin du prix, la somme est un minimum. Chaque relevé garde 100 pas de prix de chaque
côté (40 avant EX-MKT-24). `now` est le carnet du moment. `exits` liste les plus grosses sorties de force, `exits_total` les compte
toutes. `funding` donne, par bougie, le coût médian par jour, le plus bas et le plus haut avec leur exchange.

## Leviers

`levers.zones` est une **estimation** (règle dans [EX_MKT_10_TRANSACTIONS.md](EX_MKT_10_TRANSACTIONS.md)) : `force` compare les zones
entre elles et aucun montant n'est rendu. `levers.real` vient des prix de liquidation que publie Hyperliquid pour les adresses
suivies : un échantillon, pas tout le marché. Les deux ne sont jamais additionnés.

## Mesures

Essai de 11 minutes sur `cat-workers01`, sans installation, trois cryptos et neuf exchanges : aucune erreur de lecture, 8 à 10 %
d'un processeur, 105 Mo. Vue `bookmap` : 1,7 s au plus. Le service installé, avec six exchanges et plus de cryptos, en prend
33 % et touche souvent sa limite de 40 %. Limites portées à 80 % d'un processeur et 64 tâches.
