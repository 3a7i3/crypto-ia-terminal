# F04 · Déséquilibres et leur durée

Calcul de recherche sur des copies. Aucune étiquette, aucun signal. Rien n'est qualifié ici.

| Mesure | Définition | Quand elle manque |
| --- | --- | --- |
| Diagonale du Footprint | achats d'un prix contre ventes du prix juste dessous ; trois largeurs et trois rapports ensemble | bougie de 5 min avec un trou : refusée ; case sous 1 000 USDT : non jugée |
| Rang sous le hasard | probabilité d'un excès au moins aussi grand quand les sens sont redistribués dans la bougie | — |
| Meilleur prix | (achat − vente) / (achat + vente) | carnet périmé : `null` |
| Bandes de 1, 2, 5 et 10 points de base | même part, sur des tranches entières | bande non couverte, ou moins de deux tranches par côté : `null` |
| Durée | secondes jusqu'au premier passage par zéro ou à l'opposé | début ou fin non vus : `cut`, compté à part |

**Hasard de référence** : chaque exécution garde son prix et son montant, et les sens sont redistribués par ordre supposé (même milliseconde, même
sens). Deux pièges trouvés par les tests : traiter les morceaux d'un ordre comme indépendants multiplie les fausses alertes par quatre ou plus, et
une case doit être comparée aux seuls tirages où elle est remplie.

**Hypothèse réfutable** : la part des cases rares (5 % sous le hasard) dépasse nettement 5 %, sur trois largeurs. Sinon la diagonale n'apporte
rien de plus que le hasard.

La divergence entre prix et delta (F04-M07) n'est pas codée : son protocole reste à écrire. Les zones empilées (F04-M05) attendent le verdict de la diagonale.

`python -m research.qualification.f04_desequilibres CARNETS BTC_USDT DEBUT_MS FIN_MS`

## Mesuré le 2026-12-28

- **Un rapport de 3 est la norme, même au hasard.** Largeur la plus fine, BTC, OKX : 77 % des cases le dépassent, contre 74 % sous le hasard.
  Avec 1 000 USDT au moins par case et par exchange seul, ces parts ne se comparent pas aux 36 à 41 % de l'écran, qui réunit les exchanges.
- **Cases rares** : 5 à 17 % selon l'exchange et la largeur, contre 5 % attendus. L'excès est faible et n'est établi sur aucun exchange : une heure
  par actif, et 36 essais non corrigés.
- **Meilleur prix** : son sens dure 2 à 4 secondes (médiane). Après 30 s, l'autocorrélation est sous 0,12 sauf chez KuCoin (0,34 et 0,50).

**Pour qualifier** : fausses alertes de 5 % ± 1 sur le hasard, résultat stable sur trois largeurs, 14 jours, trois actifs.
