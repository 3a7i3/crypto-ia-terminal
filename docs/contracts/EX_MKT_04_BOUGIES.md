# EX-MKT-04 · Microstructure : contrat `market-candles/1`

Bougies MEXC des actifs classés par le [Scanner Radar](EX_MKT_04_SCANNER_RADAR.md). Observation seulement :
ni signal, ni ordre, ni lien avec PAPER. GO de développement de Mathieu le 2026-12-24 (09:38Z).
**Source seulement : rien n'est installé.**

## Calcul

| Élément | Règle |
| --- | --- |
| 1 min | bougies `Min1` de MEXC, 1 500 au plus (25 h) |
| 5 min | somme de 5 minutes, 300 au plus (25 h) |
| 15 min | bougies `Min15` de MEXC à la première lecture, puis somme de 15 minutes ; 960 au plus (10 jours) |
| 1 h | somme de 4 quarts d'heure, 240 au plus (10 jours) |
| Valeurs | textes décimaux exacts ; volume = `amount`, en USDT, unité contrôlée par le Scanner |
| Close | fin de la bougie + 15 s, à l'heure notée **avant** l'appel ; sinon « en cours » |
| Trou | une minute passée absente retire toutes les bougies qui la contiennent ; seule la minute en cours peut manquer |
| Accord | minutes et quarts d'heure MEXC doivent donner les mêmes prix, et le même volume à 10⁻⁶ près ; sinon rien n'est écrit |
| Variation 24 h | dernier prix ÷ ouverture de la même minute la veille − 1 ; `null` si cette minute manque |

## Chaîne

1. `python -m observability.scanner_radar.collect --output FICHIER --candles DOSSIER`, une fois par minute.
   Un appel par actif classé, sous la même limite de 9 appels par seconde que le Scanner. Les bougies sont
   lues avant le classement : la passe longue du quart d'heure ne les retarde pas. Un nouvel actif classé
   est lu après, en deux appels.
2. Lecture suivante : dernières minutes seulement, avec 5 minutes de recouvrement. Un recouvrement différent,
   un fichier invalide ou un arrêt de plus de 25 h provoque une relecture complète.
3. Un fichier par actif, remplacé d'un bloc. Une panne ne touche que son actif : l'ancien fichier reste et vieillit.
   Un actif sorti du classement garde ses bougies deux heures, puis son fichier est supprimé.
4. `GET /api/operator/v1/market/candles?symbol=BTC_USDT&interval=5m` lit `OPERATOR_MARKET_CANDLES_DIR`, valide le
   contrat et rend au plus 500 bougies avec `served_ms` et `late` (plus de 180 000 ms). Refus (503) : absent,
   invalide, futur, plus de 2 h, non configuré. Paramètre inconnu : 400.
5. L'interface lit toutes les 30 s, ignore une réponse plus ancienne et ne recalcule aucune bougie.

## Affichage

- 60 bougies visibles au départ, de 15 à 240 par le zoom. Glisser déplace, deux doigts zooment, toucher lit une bougie.
  Le défilement vertical reste celui de la page. Clavier : flèches, `+`, `-`, `Fin`, `Échap`.
- Une vue déplacée ne bouge pas quand une bougie arrive. « Dernières » revient au présent.
- La couleur suit le sens de la bougie, jamais un côté agresseur : MEXC ne le donne pas dans ses bougies.
- Retard ou coupure : l'heure du prix remplace la variation de 24 h, en ambre.
- Flux exécuté, zones de volume et grosses transactions restent « Indisponible » tant que les transactions ne sont
  pas collectées.

## Limites

- Seuls les actifs classés ont des bougies.
- Un volume non nul mais faux chez MEXC ne serait pas détecté : la source est unique.
- À décider avant installation : dossier (en mémoire, `/run`, conseillé : environ 13 Mo réécrits chaque minute), unité
  systemd, supervision.
