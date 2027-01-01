# F03 · Pression, réaction du prix, absorption, épuisement, balayage

Calcul de recherche sur des copies. Aucun signal : toutes les mesures décrivent la fenêtre écoulée. Rien n'est qualifié ici.

| Mesure | Définition | Quand elle manque |
| --- | --- | --- |
| Pression | Cont, Kukanov et Stoikov, au meilleur prix, en USDT | moins de 80 % des secondes connues : `null` |
| Agressivité | (A − V) / (A + V), avec volume et nombre | aucun volume : `null` |
| Réaction | pente du milieu (points de base) sur le volume net (million USDT), fenêtres disjointes de 5, 10, 30 et 60 s | fenêtre avec un trou ou un carnet périmé à un bout : refusée |
| Absorption | déplacement obtenu / attendu d'après la pente, sans étiquette | pente nulle : `null` |
| Balayage | même milliseconde, même sens, au moins deux prix ; montant rapporté au carnet d'avant | carnet d'avant absent : compté à part |

**Collecteur** : une photo rechargée sur un carnet encore ouvert (KuCoin, MEXC) compte maintenant dans la pression, comme un message. Après une
coupure, elle ne compte toujours pas. C'est le seul changement hors de la recherche ; LMI-01 n'est pas touché.

## Épuisement : définition préenregistrée le 2026-12-28

Trois fenêtres de 30 s de suite dans le même sens, volume net de même sens et croissant, déplacement décroissant. **Hypothèse** : la quatrième fenêtre
repart en sens contraire plus souvent qu'après toute autre série de trois fenêtres dans le même sens. Jugement sur 14 jours non encore lus, trois
actifs, intervalle par blocs. Elle est réfutée si l'intervalle de la différence contient zéro. La définition ne change plus après lecture.

## Statistiques

Intervalles par blocs de cinq minutes. Hasard : l'une des séries est décalée, ce qui garde sa mémoire. Tous les essais d'un actif sont corrigés ensemble (Holm).

`python -m research.qualification.f03_microstructure CARNETS BTC_USDT DEBUT_MS FIN_MS`

## Mesuré le 2026-12-28

- **Données artificielles** : pente retrouvée à 5 % près, absence d'effet reconnue, et un carnet en retard de cinq secondes cache l'effet.
- **Une heure de BTC, une heure de SOL** : la réaction va dans le sens attendu presque partout (OKX BTC, 10 s : 1,6 point de base par million, entre 1,2 et
  2,4). **Après correction des 54 essais, aucun résultat ne passe 5 %.** Une heure n'offre pas assez de décalages indépendants pour conclure.
- **Épuisement** : trois cas en deux heures. Rien ne peut en être dit.

**Pour qualifier** : signe stable sur 14 jours et trois actifs, et effet qui résiste à la correction.
