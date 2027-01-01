# F02 · Contrôle des transactions

Calcul de recherche, hors de la machine, sur des copies. Ni service, ni décision. Rien n'est qualifié ici.

| Mesure | Définition | Quand elle manque |
| --- | --- | --- |
| Rapprochement | montant lu dans la minute contre la bougie officielle ; égal à 0,1 % ou 5 USDT près | sans bougie officielle : `SANS OFFICIEL` |
| Écart non annoncé | minute dite complète et pourtant différente : la seule alarme | jamais remplacé par un écart annoncé |
| Delta cumulé | bornes basse et haute : ce qui manque a pu être tout acheteur ou tout vendeur | `null` jusqu'à la fin si le total officiel manque |
| Accord du sens | part du montant dont le sens publié correspond au carnet, entre deux relevés aux mêmes meilleurs prix | non jugé, avec la part jugée |
| Unités | exécution de l'exchange, ligne écrite, ordre supposé (même milliseconde, même sens) | — |

`python -m research.qualification.f02_transactions CARNETS HEURES BTC_USDT DEBUT_MS FIN_MS`, heures entières. Une page de bougies
publiques par heure et par exchange, sans clé.

## Mesuré le 2026-12-28

BTC 05 h et SOL 07 h UTC, six exchanges, écoute et HTTPS.

- **Écart non annoncé : aucun** sur les 24 séries de 60 minutes.
- **Sens, prix stable** : BTC, accord de 98,0 à 100 % sur les six. SOL : MEXC 96,5 %, KuCoin 99,4 %, HTX 93,1 %, Bitget 90,0 %, Gate 88,3 %, OKX 85,0 %.
  Le critère proposé (95 %) est donc atteint sur BTC et seulement par deux exchanges sur SOL.
- **Part jugée** : 3 à 39 % du montant. Un carnet par seconde ne voit pas un prix qui part et revient dans la seconde ; c'est
  l'explication la plus simple pour SOL, elle n'est pas prouvée.

Deux heures ne valent pas les 14 jours prévus. HIST-08 sera lu après sa fin (2026-12-29 08:51Z), sans rien relancer.
