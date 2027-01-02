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
| Binance | **non** en direct : HTTP 451, pays du serveur refusé | par Coinalyze, avec une clé |
| Bybit | **non** en direct : HTTP 403, pays du serveur refusé | par Coinalyze, avec une clé |

Un refus de pays n'est pas contourné : rien n'est demandé à Binance ni à Bybit, ni par proxy, ni par relais. Un contrat des trois nouveaux n'est admis que si son prix est à
moins de 3 % des autres : le même nom peut désigner deux cryptos.

- **Bitget** : `side` est le côté de la position sortie. Vérifié sur quatre cas : le prix de faillite publié est du côté
  attendu du marché (au-dessus pour un short, au-dessous pour un long).
- **Deribit** : BTC et ETH sont lus sur les contrats inverses, en dollars, où se trouve la liquidité ; les autres en USDC.

## Binance et Bybit, par Coinalyze

Choisi par Mathieu le 2026-12-27 (15:44Z). [Coinalyze](https://api.coinalyze.net/v1/doc/) est un service de données qui publie
lui-même positions ouvertes, financement et liquidations. Il demande une clé gratuite et accepte 40 appels par minute, chaque
contrat comptant pour un. **Sans clé, rien n'est lu et l'écran le dit.**

- Ces deux exchanges entrent dans les positions, le coût et les liquidations de `derivatives` et de `history`, et dans la courbe
  du coût, seulement quand tous les exchanges sont réunis. Jamais dans les transactions, les carnets, ni les autres onglets.
- **Unité** : publiée dans l'unité du contrat. Elle est déduite du prix (valeur en dollars ÷ quantité), comparé à 3 % près aux
  exchanges lus directement ; sinon le contrat est écarté.
- **Retard** : un tour dure de une à cinq minutes selon le nombre de cryptos. La dernière quantité connue est gardée dix minutes
  au plus dans les relevés récents ; après, inconnu. La variation de la dernière bougie peut donc encore changer.
- **Liquidations** : totaux par minute, sans prix ; elles comptent dans les barres, pas dans les points posés sur le prix.
- **Durée de la période de financement** : non publiée, lue dans l'historique de cinq jours, un taux réglé ne changeant qu'au
  règlement (8, 4, 2 ou 1 h). Le taux de Binance arrive en retard chez Coinalyze (constaté le 2026-12-28 : même demande peu après
  08:00Z, Bybit à jour, Binance pas encore pour ETH, SUI et TAO). Chaque changement est donc rattaché à l'échéance passée depuis
  moins d'une heure, une demi-heure pour une période d'une heure ; plusieurs changements après la même échéance comptent pour un.
  Il faut six échéances distinctes, dont quatre écarts d'exactement une période, et aucun changement ailleurs. Sous huit heures,
  la dernière échéance attendue et la précédente doivent aussi avoir été vues : un taux identique ne se distingue pas d'une période
  devenue plus longue. Sinon la durée et le coût restent inconnus. Après un allongement, l'ancienne durée peut rester affichée
  jusqu'à une heure après la première échéance manquée. Ces bornes sont techniques, pas validées.
- **Limite d'appels** : au plus 39 sur toute minute glissante. Sur un refus HTTP 429, aucun appel avant la fin du délai demandé par
  Coinalyze (`Retry-After`, durée ou date), sans plafond et même après un redémarrage ; puis la même demande est refaite et le tour
  continue. Un lot en échec pour une autre raison n'empêche pas de lire les suivants.
- **Délai enregistré** : écrit dès le refus, avant toute attente, dans `coinalyze-delai.json` du dossier d'état (remplacement
  atomique, forcé sur le disque), et recopié dans `etat.json` (`resume_ms`, `resume_saved`). Au démarrage, la copie la plus tardive
  l'emporte ; un délai encore applicable n'est jamais raccourci.
  - Écriture impossible : le délai tient en mémoire et dans `etat.json`, l'écriture est retentée chaque minute, un message va au
    journal. Si les deux écritures échouent et que le service s'arrête, le délai est perdu.
  - Copie illisible : le délai est inconnu, pas absent. Une heure est attendue, ou plus si l'autre copie le demande. Fichier absent :
    aucun délai. Un `etat.json` illisible est ignoré quand le fichier d'état est lisible.
  - Seuls Binance et Bybit attendent ; les autres exchanges ont leurs propres fils.
- **Clé** : `sudo cat-cles ajouter coinalyze` (coffre, voir [SECURITY_SECRETS.md](../SECURITY_SECRETS.md)). Fichier lisible par root
  seul, remis au service par systemd, envoyé en en-tête. Ni dans GitHub, ni dans un journal, ni dans l'API. Elle ne donne accès à
  aucun compte d'exchange et ne permet aucun ordre : données de marché seulement.
- **En service sur `cat-workers01` depuis le 2026-12-28** : clé acceptée, 26 cryptos lues chez Binance et 30 chez Bybit à la
  première lecture. Les totaux ne peuvent pas être comparés aux chiffres officiels depuis la machine, que Binance et Bybit refusent.

## Taux de financement : prévu, réglé, observé

| `rate_kind` | Ce que c'est | Exchanges |
| --- | --- | --- |
| `PREDICTED` | taux de la période en cours, qui bouge jusqu'au règlement | MEXC, OKX, Bitget, Gate, KuCoin, HTX, Hyperliquid |
| `SETTLED` | dernier taux réglé, rendu par Coinalyze, période prouvée | Binance, Bybit |
| `OBSERVED` | taux lu, nature non prouvée (période inconnue) ; moyenne des huit dernières heures (Deribit) ; taux de l'heure en cours, publié à côté d'une prévision (Kraken) | Binance, Bybit, Coinbase, Kraken |

`per_day_pct` est une **extrapolation** (`funding.basis` = `EXTRAPOLATED`) : dernier taux × 24 h ÷ période, supposé constant. Ce n'est
ni un coût payé, ni un historique de paiements. La médiane réunit des taux prévus et réglés ; elle décrit un ordre de grandeur.
Le taux réglé des autres exchanges n'est pas affiché : F06 (`marks`, OKX et KuCoin) et son contrôle de recherche le lisent à part.
Le passé de Binance et Bybit d'avant la mise en service n'a pas de taux : il reste absent, sans reconstitution.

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
