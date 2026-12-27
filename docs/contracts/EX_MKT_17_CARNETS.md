# EX-MKT-17 · Historique des carnets et lecture en continu

Demandé par Mathieu le 2026-12-26 (17:36Z), après le rapport sur le footprint et le DOM : garder l'historique des carnets,
que la machine effaçait au bout de 60 minutes, et lire en continu. Observation seulement : ni signal, ni ordre, ni lien
avec PAPER. **Une fusion n'installe rien.**

## Deux historiques

| | Toutes les cryptos suivies | BTC, ETH et SOL |
| --- | --- | --- |
| Service | `cat-market-tape`, déjà installé, à mettre à jour | `cat-market-books`, nouveau |
| Lecture | HTTPS, un relevé par minute | WebSocket publics, en continu |
| Exchanges | MEXC, OKX, Bitget, Gate, KuCoin, HTX | les mêmes |
| Contenu | 40 tranches de chaque côté, au pas du footprint ; meilleurs prix ; quantités de 0,05 à 1 % du prix | un carnet par seconde, 40 tranches fines de chaque côté (BTC 1 $, ETH 0,05 $, SOL 0,01 $), et toutes les transactions |
| Dossier | `/var/lib/cat-market-tape/carnets/<actif>/<heure>.jsonl` | `/var/lib/cat-market-books/carnets/<actif>/<heure>.jsonl` |
| Durée | 60 jours | 60 jours |

Une heure close est compressée (`.jsonl.gz`). L'original de `cat-market-books` n'est retiré qu'une fois la copie relue. Sous
20 Go libres, ce service n'écrit plus et le dit dans `/run/cat-market-books/etat.json` ; il n'efface jamais plus tôt que prévu.

## Une ligne de l'historique continu

| Ligne | Contenu |
| --- | --- |
| `b` | heure de lecture, exchange, heure de l'exchange, meilleur achat et son montant, meilleure vente et son montant, pression, nombre de messages, première tranche, achats et ventes par tranche |
| `t` | heure de l'exchange, exchange, prix, montant, sens de l'agresseur, nombre d'exécutions réunies (même milliseconde, même prix, même sens) |
| `o`, `x` | lecture ouverte, lecture fermée avec sa raison |

Montants en USDT, prix par unité de crypto. **Pression** : somme, à chaque message, de ce qui s'ajoute ou se retire au meilleur
prix, positive côté achat (Cont, Kukanov et Stoikov, arXiv 1011.6402). Chaque exchange groupe ses messages à sa façon : elle se
compare dans le temps pour un exchange, pas d'un exchange à l'autre.

## Ce qui est exact, ce qui ne l'est pas

- **Suite.** Chaque message porte un numéro. S'il en manque un, le carnet se ferme (`x`) et ne reprend qu'après une photo
  complète (`o`). Entre les deux, rien n'est connu : ce n'est pas un marché calme. Une seconde sans ligne `b` non plus.
- **Profondeur.** Seules les tranches lues en entier sont écrites. Au-delà, la quantité est inconnue, jamais zéro. KuCoin et
  MEXC ne complètent pas leur photo plus loin : elle est redemandée avant que le prix n'atteigne son bord.
- **Exchanges différents.** Les prix bruts ne s'additionnent pas : KuCoin cotait BTC environ 45 $ plus haut que les autres le
  2026-12-26. Il faut aligner chaque carnet sur son propre milieu.
- **Heures.** `b` porte l'heure de la VM et celle de l'exchange ; `t` porte celle de l'exchange seule.
- **HTX** : moitié des quantités et échanges annulés écartés, comme dans EX-MKT-10.
- **Transactions pendant une coupure** : perdues ici. Les volumes par minute d'EX-MKT-10 les rattrapent quand l'exchange le permet.

## Lecture

`record.read(dossier, "BTC_USDT", debut_ms, fin_ms)` rejoue les lignes, compressées ou non.
`python -m observability.market_books.minutes <dossier> BTC_USDT <debut_ms> <fin_ms>` donne un relevé par minute et par
exchange : achats, ventes, delta, volume relatif, amplitude, écart achat-vente, pression, quantités proches, et ce qui a été lu.

## Ce qu'un agent lit

| Gardé | Rôle |
| --- | --- |
| Transactions, carnets, pression, écart achat-vente | faits |
| Volume relatif | agitation, pas le sens |
| Delta, CVD, VWAP, zone de valeur | contexte : décrit la bougie écoulée |

Retirés du format « Pour un futur agent » (`market-tape-footprint/2`) : POC non revisité, enchères inachevées, zones empilées,
absorption, divergence et repères proches, murs compris. EX-MKT-23 les a retirés de l'écran ; l'API les publie toujours. Mesuré sur 14 heures seulement : à reprendre après deux à
quatre semaines d'historique, frais compris.

## Mesures

Essai du 2026-12-26 sur `cat-workers01`, sans installation, à basse priorité :

- **Justesse.** Pendant 100 secondes, les 20 meilleurs prix de chaque côté sont comparés au carnet publié par HTTPS au même
  numéro : 42 comparaisons sur MEXC, OKX, Gate et KuCoin, toutes identiques. HTX et Bitget
  n'ont pas de numéro commun aux deux voies : 36 lectures sur 43 sont identiques à un de nos états récents sur dix prix de
  chaque côté, les 7 autres en diffèrent de 1 à 8 lignes, sans que la cause soit établie. Outil : `research/market_books/juge.py`.
- **Charge.** Sept minutes sur les six exchanges : aucun trou, environ 9 % d'un processeur et 60 Mo. Limites du service : 30 % et 256 Mo.
- **Place.** Environ 14 Ko par seconde avant compression, 2,4 après : 0,2 Go par jour, donc 12 Go pour 60 jours.
