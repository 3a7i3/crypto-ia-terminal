# EX-MKT-14 — Signaux du Radar (`market-signals/1`)

Volume en plus, propagation entre exchanges, cycle de vie et état du marché, calculés par le collecteur du Marché.
**Observation seulement** : aucune décision, aucun ordre et aucune expérience PAPER ne lit cette publication.

- **Producteur** : `observability/scanner_radar/signals.py`, appelé par `collect.py --context`, juste avant l'écriture du
  classement. Source : `volumes.json` (sept jours de quarts d'heure par contrat) et le classement de la même passe.
- **Fichier** : `signaux.json`, à côté de `contexte.json`. Réécrit seulement si l'empreinte `basis` du classement change.
- **Lecture** : `GET /api/operator/v1/market/signals`, sans calcul ; `503` avec un motif si le fichier manque, est
  invalide ou a plus de deux heures. L'écran ne l'associe qu'au classement du même quart d'heure.

| Valeur | Définition |
| --- | --- |
| `excess_usdt` | volume du quart d'heure moins volume habituel publié ; peut être négatif |
| `history` | multiple des 96 derniers quarts d'heure, même règle que le classement ; `null` = inconnu |
| `episode` | suite en cours de quarts d'heure à ×2 ou plus ; `since_known: false` si son début n'est pas prouvé |
| `phase` | `NEW` : premier quart d'heure ; `RISING` : au moins +25 % sur le précédent ; `FADING` : moitié du plus haut ou moins ; sinon `STEADY` |
| `venues` | `ACTIVE` à ×2 ou plus, `QUIET` en dessous, `TOO_SMALL` sous 1 000 USDT habituels par quart d'heure (non jugé) |
| `spread` | `ONE`, `SEVERAL`, `ALL`, `NONE` parmi les exchanges jugés ; `UNKNOWN` s'il y en a moins de deux |
| `rank_excess`, `rank_recent` | ordres publiés ; l'interface ne reclasse rien |

**Limites.** ×2, +25 %, moitié et 1 000 USDT sont des repères d'affichage choisis, non calibrés. Plus un quart d'heure est
ancien, plus sa référence est courte (six jours au moins au lieu de sept) : les multiples passés sont recalculés et
peuvent s'écarter de ceux publiés à l'époque. Le nombre de « nouvelles » ne prouve aucun signal.
