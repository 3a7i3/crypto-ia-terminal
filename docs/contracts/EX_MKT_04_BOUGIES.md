# EX-MKT-04 · Microstructure : contrat `market-candles/2`

Bougies des actifs classés par le [Scanner Radar](EX_MKT_04_SCANNER_RADAR.md). Chaque actif est lu sur son exchange de référence
(`venue`, `contract`, voir [six exchanges](EX_MKT_08_EXCHANGES.md)), au prix d'une unité de la crypto. Observation seulement :
ni signal, ni ordre, ni lien avec PAPER. GO de développement de Mathieu le 2026-12-24 (09:38Z).
**Source seulement : rien n'est installé.**

## Calcul

| Élément | Règle |
| --- | --- |
| 1 min | bougies de l'exchange, 1 500 au plus (25 h) |
| 5 min | somme de 5 minutes, 300 au plus (25 h) |
| 15 min | bougies de l'exchange à la première lecture, puis somme de 15 minutes ; 960 au plus (10 jours) |
| 1 h | somme de 4 quarts d'heure, 240 au plus (10 jours) |
| Valeurs | textes décimaux exacts ; volume en USDT, unité contrôlée par le Scanner |
| Close | fin de la bougie + 15 s, à l'heure notée **avant** l'appel ; sinon « en cours » |
| Trou | une minute passée absente retire toutes les bougies qui la contiennent ; seule la minute en cours peut manquer. Même règle à la première lecture et aux suivantes (MICRO-01) |
| Quart d'heure natif | gardé s'il commence avant les 1 500 minutes demandées ; à l'intérieur, il ne remplace jamais une minute absente |
| Durée gardée | comptée en heures, pas en nombre de bougies : un trou ne fait pas remonter une bougie plus ancienne |
| Accord | minutes et quarts d'heure doivent donner la même clôture, les mêmes extrêmes ([exceptions](EX_MKT_08_EXCHANGES.md)) et le même volume à 10⁻⁶ près ; sinon rien n'est écrit |
| Variation 24 h | dernier prix ÷ ouverture de la même minute la veille − 1 ; `null` si cette minute manque |

## Chaîne

1. `python -m observability.scanner_radar.collect --output FICHIER --candles DOSSIER`, une fois par minute.
   Un appel par actif classé, sous la même limite de débit que le Scanner. Les bougies sont
   lues avant le classement : la passe longue du quart d'heure ne les retarde pas. Un nouvel actif classé
   est lu après, en deux appels sur MEXC et jusqu'à 15 sur les exchanges à petites pages.
2. Lecture suivante : dernières minutes seulement, avec 5 minutes de recouvrement ; s'il manque une minute, lecture
   depuis celle-ci, toujours en un appel, pour la reprendre si l'exchange la rend. Un recouvrement différent, un fichier
   invalide, un arrêt de plus de 25 h, ou un quart d'heure troué qui sort des 1 500 minutes : relecture complète.
3. Un fichier par actif, remplacé d'un bloc. Une panne ne touche que son actif : l'ancien fichier reste et vieillit.
   Un actif sorti du classement garde ses bougies deux heures, puis son fichier est supprimé.
4. `GET /api/operator/v1/market/candles?symbol=BTC_USDT&interval=5m` lit `OPERATOR_MARKET_CANDLES_DIR`, valide le
   contrat et rend au plus 500 bougies avec `served_ms` et les heures ci-dessous. Refus (503) : absent,
   invalide, futur, plus de 2 h, non configuré. Paramètre inconnu : 400.
5. L'interface lit toutes les 30 s, ignore une réponse plus ancienne et ne recalcule aucune bougie.

### Deux heures séparées (MICRO-02)

| Champ | Sens |
| --- | --- |
| `read_ms`, `late` | heure de la lecture ; en retard au-delà de 180 000 ms |
| `price_minute_ms` | début de la minute dont `price` est la clôture |
| `price_until_ms` | heure la plus récente possible du prix : fin de cette minute, ou lecture si elle est en cours |
| `price_late` | `served_ms` − `price_until_ms` au-delà de 180 000 ms, même si la lecture est récente |

L'heure exacte du dernier échange n'est pas publiée dans les bougies. Elle n'est ni estimée, ni remplacée
par l'heure de lecture.

## Affichage

- 60 bougies visibles au départ, de 15 à 240 par le zoom. Glisser déplace, deux doigts zooment, toucher lit une bougie.
  Le défilement vertical reste celui de la page. Clavier : flèches, `+`, `-`, `Fin`, `Échap`.
- Une vue déplacée ne bouge pas quand une bougie arrive. « Dernières » revient au présent.
- La couleur suit le sens de la bougie, jamais un côté agresseur : les bougies ne le donnent pas.
- Prix ancien ou coupure : la minute du prix remplace la variation de 24 h, en ambre. Le graphique reste affiché.
- Flux exécuté, zones de volume et grosses transactions restent « Indisponible » tant que les transactions ne sont
  pas collectées.

## Limites

- Seuls les actifs classés ont des bougies.
- Un volume non nul mais faux chez l'exchange ne serait pas détecté.
- À décider avant installation : dossier (en mémoire, `/run`, conseillé : environ 45 Mo réécrits chaque minute), unité
  systemd, supervision.
