# F05 · Écart, coût, concentration et murs

Calcul de recherche sur des copies. Aucun ordre, aucun lien avec le pilote PAPER. Rien n'est qualifié ici.

| Mesure | Définition | Quand elle manque |
| --- | --- | --- |
| Écart | (vente − achat) / milieu, en points de base | carnet absent, périmé (1 s) ou croisé : `null` |
| Coût d'un montant | prix moyen contre le milieu, demi-écart compris, de la borne basse à la borne haute | carnet connu trop court : aucun coût, et la part servie |
| Coût total | frais, demi-écart, reste du coût, financement, chacun à part | un terme inconnu rend le total inconnu |
| Concentration | indice de Herfindahl des tranches d'un côté | côté vide : `null`. Dépend de la largeur des tranches |
| Murs | tranche d'au moins k fois la médiane de son côté, k = 3, 4 et 6 ensemble : durée, et part exécutée de la dernière baisse | tranche sortie de la zone connue ou relevé manquant : `lost`, pas une disparition |

L'historique range le carnet par tranches, donc le coût exact n'y est pas : il est encadré. Disponibilité : heure de lecture du carnet.
Le calcul ignore la latence, et personne n'est obligé de servir une quantité affichée. Les frais dépendent du compte : ils sont fournis
par celui qui calcule, avec leur source.

**Hypothèse réfutable** : le coût exact, calculé sur le carnet complet du même instant, est toujours entre les deux bornes. Un seul cas
hors des bornes, au-delà de l'arrondi, réfute la mesure.

`python -m research.qualification.f05_liquidite CARNETS BTC_USDT DEBUT_MS FIN_MS`

## Mesuré le 2026-12-28

- **Encadrement** : 452 coûts sur 452, carnets complets publics de MEXC, OKX, Gate, KuCoin et HTX, sur BTC, ETH et SOL, de 1 000 à 1 000 000 USDT ; 28 refus,
  carnet trop court. Largeur maximale 1,7 point de base. Bitget n'est pas contrôlé : son carnet public est déjà arrondi.
- **Murs** (une heure de BTC, une de SOL) : la médiane de la part exécutée est nulle partout. Au plus 4 % des disparitions sont
  exécutées pour moitié. Une tranche qui disparaît est donc presque toujours retirée. Seule la dernière baisse est jugée : un mur mangé peu à peu
  avant de passer sous la limite n'est pas reconnu.
- **KuCoin BTC** : 100 000 USDT servis dans 80 % des relevés, 1 000 000 jamais.

**Pour qualifier** : 14 jours, trois actifs, encadrement de 100 %, Bitget contrôlé par un autre moyen.
