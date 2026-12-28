# F07 · Écarts, corrélations et précédence entre exchanges

Calcul de recherche sur des copies. Rien n'est qualifié ici. Le comptant n'est pas collecté : F07-M05 n'est pas mesurable.

| Mesure | Définition | Quand elle manque |
| --- | --- | --- |
| Écart de prix | milieu contre celui d'OKX, à la même seconde, en points de base | carnet absent ou périmé, ou heures éloignées de plus de 500 ms : paire refusée, motif compté |
| Corrélation sur grille | variations de 1 à 60 s, intervalle par blocs d'une minute | moins de dix blocs : pas d'intervalle |
| Hayashi et Yoshida | variations qui se chevauchent, sans grille ; l'estimateur peut dépasser 1 | moins de 30 variations : `null` |
| Précédence | lien avec la suite de l'autre moins lien inverse, sur cinq secondes | sans sonde d'horloge : `NON JUGEABLE` |
| Entre actifs | corrélation sur les instants communs qui se suivent | — |

Une avance n'est annoncée que si l'intervalle exclut zéro, si le meilleur décalage n'est pas nul et s'il dépasse l'incertitude des horloges.
La résolution est d'une seconde. Une asymétrie peut aussi venir d'exchanges qui publient plus ou moins souvent.

**Hypothèse réfutable** : un exchange précède OKX. Elle est réfutée si, sur 14 jours, l'intervalle contient zéro ou si l'avance reste sous l'incertitude
des horloges.

`python -m research.qualification.f07_relations CARNETS BTC_USDT DEBUT_MS FIN_MS`

## Mesuré le 2026-12-28

- **Données artificielles** : une avance d'une seconde est retrouvée avec son sens. Une demi-seconde de décalage fait passer la grille sous 0,6 ;
  Hayashi et Yoshida gardent le lien à 0,05 près.
- **Une heure de BTC, une de SOL, contre OKX** : 0,50 à 0,78 sur une seconde, 0,96 à 1,00 sur une minute.
- **KuCoin** reste au-dessus d'OKX : +13,3 points de base sur BTC, +6,8 sur SOL. HTX : +6,7 sur SOL. Cause non établie.
- **Précédence** : non jugeable partout. L'historique actuel n'a pas de sonde d'horloge ; elle arrive avec F01.
- **Entre actifs**, 60 jours de bougies MEXC de cinq minutes : BTC/ETH 0,88 (entre 0,87 et 0,90); BTC/SOL 0,84 (entre 0,83 et 0,85); ETH/SOL 0,87 (entre 0,85 et 0,88).

**Pour qualifier** : 14 jours avec la sonde d'horloge installée.
