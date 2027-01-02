# Accueil V3 · contrat de lecture (SYS-TRIALS-02, étape A)

Décisions de Mathieu du 2 janvier 2027. L'Accueil lit, nomme et date. Il n'agit sur rien et ne rend aucun verdict.
Exchanges reste en place : son retrait est une seconde PR, après vérification de l'Accueil sur la machine.

| Bloc | Sources (GET) | Rythme |
| --- | --- | --- |
| Interventions nécessaires | les quatre suivantes | aucun de plus |
| Santé de la machine | `/host-vitals`, `/hosts`, `/chain-health` | 60 s |
| Fraîcheur des données | `/data-freshness` ; `/f01/quality.json` et `/meo/perp-depth` si leur pli est ouvert | 30 s ; 10 s et 30 s |
| Suivi des essais et Burn-in | `/experiments/status.json`, `/pilote/state` | inchangé |

Aucune lecture quand la page est cachée. Une lecture ratée garde les dernières valeurs avec leur heure ; après trois
périodes, l'état devient « Inconnu ». Les âges suivent l'heure du serveur. « Rien à vérifier » exige que toutes les
sources aient été lues.

## `cat.operator.data-freshness/1`

Recopie des `etat.json` que les collecteurs écrivent déjà. Aucun exchange n'est interrogé.

| Cause | Preuve exigée |
| --- | --- |
| `EXCHANGE` | réponse explicite (HTTP 401, 403, 451, 5xx, maintenance), programme actif, au moins trois autres exchanges lus au même moment et, pour une erreur passée, aucun autre échec à moins de 60 s |
| `LOCAL` | service absent à deux relevés de suite, état absent ou plus écrit depuis 3 min, disque plein |
| `OFF` | arrêt écrit d'avance. Aucune source ne le prouve encore |
| `UNKNOWN` | tout le reste |

« fermée par l'exchange » n'est jamais une preuve : `market_books/socket_client.py` l'écrit aussi sur une coupure muette.
Le texte brut d'une erreur n'est jamais rendu. Seule la dernière erreur de chaque source existe.
Les refus de Binance (451) et de Bybit (403) sont des constats manuels datés du 2026-12-27, pas des mesures.

## `cat.host-vitals/1`

Écrit par `observability/host_vitals.py` toutes les 5 min, à côté de `cat.host-capacity/1` dont le contrat fermé ne
change pas. 289 points au plus. Premier passage, redémarrage ou trou de plus de 30 min : `null`, jamais 0.
Le processeur par service n'est pas publié : un essai en aveugle peut porter dessus.

## Installation (accord séparé, rien n'est fait par la fusion)

1. `deploy/host_capacity/10-vitals.conf` dans `cat-host-capacity.service.d/`, avec le code de ce commit.
2. `OPERATOR_HOST_VITALS_PATH=/var/lib/cat-host-capacity/cat-operators-vitals.json` pour l'API.
3. API puis écran. L'écran accepte une API plus ancienne : il écrit « non publié » ou « inconnu ».
