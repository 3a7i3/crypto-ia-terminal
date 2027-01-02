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
| `b` | heure de lecture, exchange, heure de l'exchange, meilleur achat et son montant, meilleure vente et son montant, pression, nombre de messages, première tranche, achats et ventes par tranche, heure de lecture du dernier message |
| `t` | heure de l'exchange, exchange, prix, montant, sens de l'agresseur, nombre d'exécutions réunies (même milliseconde, même prix, même sens), heure de lecture, premier et dernier numéro |
| `o`, `x` | lecture ouverte, lecture fermée avec sa raison ; pour les transactions, dernière heure de l'exchange reçue et son heure de lecture |
| `m` | relevés manqués (`relevé sauté`, `carnet croisé`) ou transactions répétées et écartées (`doublon`), avec leur nombre |
| `c` | horloge de l'exchange moins celle de la VM, en deux bornes, toutes les dix minutes |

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
- **Heures.** `b` et `t` portent l'heure de l'exchange et celle où la VM a lu le message. Les horloges ne sont pas alignées :
  `c` borne leur écart, mesuré sur le serveur HTTPS, qui n'est pas forcément celui qui date les transactions.
- **Retard.** Quand la VM lit en retard (jusqu'à 40 s mesurées le 2026-12-28), le carnet est écrit avec son âge, jamais effacé.
  `quality.stale` le dit périmé au-delà d'une seconde, le pas du relevé : borne technique, pas un seuil validé.
  Une heure à plus d'une seconde dans le futur est refusée de même : elle ne prouve aucune fraîcheur.
- **Trou des transactions.** Il va de la dernière transaction reçue avant la coupure à la première reçue après, en heure de
  l'exchange (`quality.Trades`). Un message de carnet manquant compte aussi : l'exchange a jeté des messages de cette connexion.
  Une perte sans aucun signe reste invisible ici ; seul le rapprochement avec les bougies officielles la montre.
- **HTX** : moitié des quantités et échanges annulés écartés, comme dans EX-MKT-10.
- **Transactions pendant une coupure** : perdues ici. Les volumes par minute d'EX-MKT-10 les rattrapent quand l'exchange le permet.

## Format

`market-books/2` ajoute des champs en fin de ligne et les lignes `m` et `c`. Les fichiers `market-books/1` restent lisibles, et les
coupures y sont datées avec la même règle. **Ordre d'installation : l'API opérateur d'abord, le collecteur ensuite.** Une API plus
ancienne refuse le nouveau format, donc le DOM serait indisponible.

## Lecture

`record.read(dossier, "BTC_USDT", debut_ms, fin_ms)` rejoue les lignes, compressées ou non.
`python -m observability.market_books.minutes <dossier> BTC_USDT <debut_ms> <fin_ms>` donne un relevé par minute et par
exchange : achats, ventes, delta, volume relatif, amplitude, écart achat-vente, pression, quantités proches, et ce qui a été lu. Les
mesures du carnet n'emploient que ses relevés non périmés ; l'écart achat-vente est rapporté au milieu.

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

Heures réelles relues le 2026-12-28 (BTC 05 h, SOL 07 h UTC, six exchanges), contre les bougies officielles d'une minute :

- **Minutes dites complètes et fausses de plus de 0,1 % et de plus de 5 USDT** : 8 avant ; aucune après. Deux étaient amputées
  de 59 % en pleine heure ; les six autres sont la dernière minute de la copie, dont la fin n'avait pas été lue. HTX est
  comparé à la moitié de son volume officiel. Deux heures ne valent pas une validation : sept jours sont prévus.
- **Carnets frais** : MEXC n'a 55 relevés de moins d'une seconde que dans 5 minutes sur 60 (SOL) et 18 (BTC). Ses mesures par minute
  sont alors nulles, au lieu d'être fausses.
- **Coût du format 2** sur 121 232 transactions d'une heure de BTC : 0,2 s de processeur en plus, fichiers compressés 12 % plus gros.
