# EX-MKT-10 · Transactions, footprint, carnets, dérivés et adresses

Demandé par Mathieu le 2026-12-25 (10:08Z), après validation de la maquette V2.7 : la page Marché unifiée sur données
réelles. Observation seulement : ni signal, ni ordre, ni lien avec PAPER, P1, P2 ou P3. **Une fusion n'installe rien.**

## Collecte

`observability.market_tape.collect` est un service continu, sans clé, limité à 80 % d'un processeur et 512 Mio. Il lit
les adresses publiques de MEXC, OKX, Bitget, Gate, KuCoin et HTX pour dix cryptos : BTC, ETH, SOL, XRP, DOGE, SUI, ADA,
TAO, HYPE et LINK, sur leurs perpétuels en USDT. Hyperliquid, Deribit (Coinbase) et Kraken s'y ajoutent depuis
EX-MKT-24 : voir [EX_MKT_24_DERIVES.md](EX_MKT_24_DERIVES.md).

Depuis EX-MKT-15, les premières cryptos du Radar s'y ajoutent : voir [EX_MKT_15_SUIVI_RADAR.md](EX_MKT_15_SUIVI_RADAR.md).
Les adresses Hyperliquid restent limitées aux dix cryptos fixes.

| Donnée | Rythme | Exchanges |
| --- | --- | --- |
| Transactions | 2 à 15 s, selon l'activité | neuf |
| Prix, positions ouvertes, financement | 1 min, un relevé gardé toutes les 5 min | neuf |
| Liquidations réelles | 1 min | OKX, Gate, HTX, Bitget (un minimum), Deribit et Kraken ; MEXC, KuCoin et Hyperliquid n'en publient pas pour tout le marché |
| Carnets d'ordres | 15 s environ, un relevé gardé par minute | neuf |
| Positions d'adresses | en continu, 850 unités de poids par minute au plus (limite publiée : 1 200) | Hyperliquid |

| Fichier | Contenu | Durée |
| --- | --- | --- |
| `/var/lib/cat-market-tape/heures/<actif>/<heure>.json` | `market-tape-hour/1` : par exchange et par minute, prix, montants acheteurs et vendeurs par niveau de prix, cinq plus grosses exécutions | 8 jours |
| `/var/lib/cat-market-tape/derives/<actif>.json` | `market-tape-derivatives/1` : relevés et liquidations | 8 jours |
| `/var/lib/cat-market-tape/passe/<actif>.json` | `market-tape-past/1` : passé public d'OKX et de Gate (bougies, positions, sorties de force de Gate), relu une fois par heure | 8 jours par 5 min, 60 jours par heure |
| `/run/cat-market-tape/` | heure en cours, 300 dernières exécutions et au moins 60 par exchange, état de chaque exchange | mémoire |
| `/run/cat-market-tape/carnet-<actif>.json`, `carnets-<actif>.json` | `market-tape-orders/1` : dernier carnet de chaque exchange ; un relevé par minute | mémoire, une heure |
| `/var/lib/cat-market-tape/carnets/<actif>/<heure>.jsonl` | un relevé par minute de chaque carnet, compressé une fois l'heure close : voir [EX_MKT_17_CARNETS.md](EX_MKT_17_CARNETS.md) | 60 jours |
| `/run/cat-market-tape/traders.json` | `market-tape-traders/1` : adresses et positions ; copie sur disque à l'arrêt du service | 400 adresses |

Les transactions une par une ne sont pas gardées. Rien n'existe avant l'installation : le footprint et les courbes se
remplissent à partir de là.

## Ce qui est exact, ce qui ne l'est pas

- **Trou.** Chaque exchange garde ses intervalles lus sans interruption (`cover`). Si une lecture ne rejoint pas la
  précédente, l'intervalle se ferme. Une bougie qui touche un trou nomme l'exchange dans `gaps` : ses montants sont des
  minimums, jamais présentés comme complets. MEXC et KuCoin ne permettent pas de remonter au-delà de 100 transactions.
- **Bougie.** Elle suit un seul exchange, le premier disponible de OKX, Bitget, Gate, MEXC, KuCoin, HTX. Seuls les
  montants s'additionnent.
- **Sens.** Achat : l'agresseur achète. Le champ de MEXC a été observé, pas documenté.
- **HTX** compte l'achat et la vente de chaque échange : la moitié est gardée. Il ne publie pas la durée de sa période de
  financement : aucun coût par jour n'est calculé pour lui.
- **Gate** arrondit à zéro les quantités sous un contrat, sauf avec l'en-tête `X-Gate-Size-Decimal`, envoyé ici.
- **OKX** publie ses liquidations au prix de faillite, pas au prix d'exécution.
- **Max et min du delta** : pris à la fin de chaque minute, pas à chaque transaction.
- **OKX** numérote ses transactions sans saut. En forte activité, sa page récente en omet pendant quelques secondes que
  son historique donne déjà : les numéros absents y sont relus, et un numéro introuvable ouvre un trou déclaré. Avant le
  2026-12-27, ces minutes pouvaient manquer jusqu'à 6 % du volume tout en étant dites complètes.
- **HTX** publie ses transactions de la plus ancienne à la plus récente, à l'inverse des cinq autres. Avant le
  2026-12-27, les prix d'un même ordre étaient donc lus à l'envers dans leur milliseconde : ouverture et clôture d'une
  minute pouvaient en dépendre ; montants, sens, plus haut et plus bas étaient justes.
- **HTX** marque `cancel` un échange annulé : il ne compte ni comme achat ni comme vente. Avant le 2026-12-25 au soir, un
  seul de ces échanges faisait refuser toute la page.
- **Carnet.** Chaque exchange n'en publie qu'une partie, plus ou moins loin du prix (BTC : 0,1 % chez Bitget et Gate, plus
  de 1 % chez MEXC et KuCoin). Chaque relevé garde les tranches réellement couvertes ; au-delà, la quantité est inconnue.
  Un total qui ne réunit pas tous les exchanges est marqué « ≥ ». Les tranches ont le pas de prix du footprint.
- **Adresses.** Le serveur découvre une adresse quand elle échange une des dix cryptos (dix derniers échanges par appel),
  puis lit son compte public. Il garde les 400 plus grosses à partir de 25 000 $ de position. C'est un échantillon de
  comptes actifs, jamais tout le marché. Aucun nom n'est cherché. Le prix de liquidation est celui que publie Hyperliquid ;
  absent, il reste absent. Liste pleine, la plus petite position gardée (`smallest_usd`) dépasse 25 000 $.
- **Mouvement d'une adresse** : différence entre deux lectures, en quantité, au prix de la dernière. À la première lecture,
  il est inconnu. Sous 1 000 $, il n'est pas noté. Seules les adresses déjà suivies comptent : une adresse qui entre dans
  la liste ou la quitte ne crée aucun achat ni vente. Chaque mouvement est écrit dans `adresses/mouvements-<jour>.jsonl`
  (heure, lecture d'avant, adresse, crypto, genre, quantités, dollars), gardé 60 jours, et additionné par tranches de
  cinq minutes dans `adresses/<crypto>.json`. Après un arrêt de plus de 15 min, il est écrit mais pas additionné : son
  heure n'est pas connue.
- **Portefeuille** : chaque lecture garde toutes les positions du compte, pas seulement les dix cryptos, et la marge publiée.
  Exécutions : les 2 000 dernières à la première lecture, puis la suite quand une position a bougé, au plus toutes les dix
  minutes et une adresse à la fois. Le comptant et les marchés tiers sont écartés. Une durée non couverte reste `null`.
- **Alertes** : un seuil franchi entre deux lectures, dit une fois. Il est réarmé après un éloignement de 20 %. À la première
  lecture, l'état est connu mais rien n'est « franchi ». Gardées 7 jours. Une adresse au dernier seuil est relue en priorité.
- **Résultat d'une adresse** : celui que publie Hyperliquid, contrats perpétuels, relu toutes les six heures.
- **Variation des positions ouvertes** : calculée en quantité de crypto, pour qu'un mouvement de prix ne soit pas pris
  pour une ouverture.
- **Relevé isolé aberrant** : une quantité ouverte à plus de 10 % de ses deux voisines, elles-mêmes à moins de 2 % l'une
  de l'autre, est inconnue à cet instant (vu chez HTX). Le fichier garde la valeur publiée ; un vrai mouvement reste.

Mesuré le 2026-12-25 sur BTC, SOL et XRP : pour chaque minute lue en entier, la somme des transactions gardées égale le
volume de la bougie publiée par l'exchange, sur les six (écart maximal 0,01 %, HTX sur un petit volume).

## Lecture

`GET /api/operator/v1/market/tape/<vue>?symbol=BTC_USDT` ; `source` vaut `ALL` ou un exchange, `interval` 1m, 5m, 15m, 1h
ou 4h. Aucune route n'écrit.

| Vue | Contenu |
| --- | --- |
| `assets` | cryptos lues en ce moment, fixes puis suivies ; seule vue sans `symbol` |
| `live` | dernières exécutions, prix, état de chaque exchange ; `per_second` : transactions par seconde sur la dernière minute lue |
| `micro` | bougies, flux sur 1, 5, 15 et 60 min, zones de fort volume, plus grosses exécutions de l'heure |
| `executions` | plus grosses exécutions d'une bougie (`from`, `to`) ; avec `min_usd`, `latest` : 60 au plus d'au moins ce montant, la plus récente d'abord |
| `footprint` | ventes et achats par prix, delta, CVD depuis minuit UTC, VWAP, zone de valeur, lectures (`ratio`). `fit` (bougies affichées, 1 à 48) et `rows` (6 à 120) : prix regroupés pour que ces bougies tiennent ensemble en `rows` prix ; sans `fit`, regroupement habituel. `profile` : rang, volume, achats ; `nodes` : rangs au moins 1,5 fois et au plus 0,5 fois la moyenne ; `profile_delta`. Par bougie : liquidations publiées, `oi_kind` (positions et prix en hausse : nouveaux longs ; positions en hausse, prix en baisse : nouveaux shorts ; positions en baisse : shorts rachetés si le prix monte, longs sortis s'il baisse), `net_longs` et `net_shorts` cumulés depuis la première bougie. C'est une convention de lecture, pas un fait publié ; une variation inconnue reste `null` et n'entre pas dans le cumul |
| `profile` | `kind` volume, tpo ou delta ; `range` séances, bougies ou heures fixes ; `rows` prix au plus (6 à 120). TPO : `shape` (P, D ou b selon le tiers où se trouve le prix le plus fréquenté, une convention) et `poc_open` (jamais revu depuis ; `null` pour le dernier bloc ou si une lecture a un trou) |
| `derivatives` | positions ouvertes, financement, liquidations publiées, delta et CVD par bougie, zones de levier et liquidations réelles (`levers`) |
| `bookmap` | ordres en attente de tous les exchanges réunis, par bougie et par prix ; coût par bougie, sorties de force : [EX_MKT_24_DERIVES.md](EX_MKT_24_DERIVES.md) |
| `history` | bougies closes de tout l'historique des dérivés : prix, positions, variation, sorties de force |
| `orders` | carnet par niveau de prix (`step` en pas, ou `levels` : plus petit pas où chaque côté montre des ordres sur la majorité de ces prix, sinon celui qui montre le plus de prix occupés), distances de 0,05 à 1 %, une heure de relevés, murs (`strength`) ; `depth` : cumul en s'éloignant du prix, sans les ordres d'un exchange décalé restés de l'autre côté, 1 si un exchange manque sur le chemin ; `spread` de l'exchange de référence ; `balance` : part des achats sur la plus large distance publiée par tous |
| `traders` | positions des adresses, camps, groupes, achats et ventes, prix d'entrée, liquidations par distance ; les filtres `side`, `who`, `event`, `address`, `min_*`, `max_*` ne changent que `rows` |
| `portfolio` | un portefeuille (`address`) : marge, santé, toutes ses positions, leurs sorties posées (`exits` : TP, SL), les bougies d'une heure de l'actif demandé (`coin`), ordres en attente (`waiting`) et positions du marché XYZ (`third`) avec leur heure de lecture, alertes, exécutions, PnL réalisé |
| `signals` | la lecture courte pour un agent : les seuls constats de `traders`, ou de `portfolio` si `address` est donné, avec les alertes. Chaque constat a une clé, un état (`long`, `short`, `buy`, `sell`, `split`, `none`, `unknown`, `ok`, `watch`, `danger`), une couleur et une valeur. L'écran affiche les mêmes. `exposure` est pesé en dollars : signalé quand 1 % des montants lus est à 5 % ou moins de sa liquidation. Un constat décrit, il ne conseille ni achat ni vente |
| `signals-history` | les mêmes constats toutes les cinq minutes, avec les montants et le prix (`days` : 1 à 7) ; gardés 180 jours dans `adresses/signaux-<jour>.jsonl`. Une lecture arrêtée laisse un trou |
| `venues` | prix à la même minute, volumes, positions, financement, écart de financement net de coûts |

Réponses : 400 demande refusée, 404 actif ou exchange non collecté, 503 pour une panne (`TAPE_NOT_CONFIGURED`,
`TAPE_MISSING`, `TAPE_UNREADABLE`, `TAPE_INVALID`, `TAPE_FUTURE`, `TAPE_EMPTY`). Si le collecteur s'arrête, `late` devient vrai et
les vues s'arrêtent à sa dernière écriture.

## Règles des lectures

| Lecture | Règle |
| --- | --- |
| Déséquilibre | achats d'un prix contre ventes du prix juste en dessous, et l'inverse, au moins × `ratio`. Rien en face : aucun rapport |
| Zone empilée | 3 déséquilibres de suite ou plus, jusqu'à ce que le prix la traverse |
| Enchère inachevée | achats et ventes au dernier prix d'un extrême, pas dépassé depuis |
| Absorption | à un extrême, volume d'au moins 1,3 × la moyenne et 55 % agressif, clôture de l'autre côté |
| Divergence | bougie et delta opposés, delta d'au moins 10 % du volume |
| Mur | tranche d'un exchange au moins × `strength` la tranche médiane de son côté. Présence : relevés de suite au-dessus de ce seuil |
| Activité (`activity`) | volume de la dernière bougie contre la médiane des 20 d'avant ; absente si une lecture manque |
| Repère proche | niveau désigné par le plus de lectures ; s'y ajoutent les murs présents depuis 5 min et le plus gros niveau de liquidation des adresses lues, à moins de 2 % |
| Zone de valeur | 70 % du volume, étendue depuis le prix le plus échangé |
| Zones de levier (`levers.zones`) | **estimation** : chaque bougie ouvre des positions à son prix moyen, à parts fixes de levier (×10 30 %, ×25 35 %, ×50 20 %, ×100 15 %), avec 0,4 % de marge de maintien |
| Lecture des dérivés (`reading`) | sens du prix et des positions sur la période affichée ; 0 (« calme ») sous la moitié de la variation habituelle |
| Historique des dérivés (`history`) | `wide` vrai : nos relevés, sur tous les exchanges choisis ; faux : passé public, OKX et Gate seulement, jamais additionné aux relevés. Une période non lue vaut `null`. À 1 min : huit heures, tirées des heures lues |
| Habituel (`usual_pct`) | médiane, sans le signe, des variations sur la même durée dans tout l'historique gardé ; absent sous 24 h ou trois périodes d'historique, le seuil est alors de 0,1 % |
| Ouvert ou fermé (`oi_flow`) | variation de quantité pendant la bougie, au prix de sa fin |
| Camp des adresses (`lean`) | 1 ou −1 à partir de 60 % du montant d'un côté, sinon 0 ; même règle pour achats contre ventes et pour les liquidations proches |
| Part lue (`read_pct`) | longs ou shorts des adresses lues, divisés par les positions ouvertes d'Hyperliquid |
| Rythme (`turnover`, `fast`) | volume d'un mois divisé par les positions du moment ; rapide à partir de 30, soit une fois par jour |
| Levier réel (`real_leverage`) | toutes les positions du compte divisées par sa valeur ; le levier réglé n'est qu'un plafond |
| Santé (`health`) | valeur qui garantit les positions croisées divisée par la marge de maintien ; liquidation à 1, alertes à 2 et 1,25 |
| Distance à la liquidation | écart entre le prix publié par Hyperliquid et le prix de liquidation ; alertes à 10, 5 et 2 % |
| PnL réalisé (`realized`) | somme des `closedPnl` publiés, avant frais, par jours UTC |
| Coût (`funding.level`) | comparé au taux de base de 0,03 % par jour : moins du tiers, jusqu'à 1,5 fois, moins de 3 fois, au-delà |

Ces lectures décrivent le passé. Aucune n'a d'autorité de décision.

## Écran

Six onglets : Radar (Classement, Historique, Favoris, Machine), Microstructure (Vue d'ensemble avec les achats et ventes,
Ruban, Grosses transactions), Footprint avec le Profil, Dérivés, Traders, Exchanges. L'écran met en forme ce que l'API publie ; il ne
recalcule ni volume, ni delta, ni zone. Les graphiques prennent le thème inverse de la page.

- Une lecture incomplète est nommée par exchange, et la bougie porte « ! ». Une variation de positions sur une bougie
  plus courte que cinq minutes n'existe pas : elle s'affiche « — ».
- Un carnet de plus d'une minute n'est pas montré comme actuel. Une source absente affiche sa panne, sans valeur simulée.
- Les adresses suivies (★) et leurs noms restent dans le navigateur ; l'API ne lit qu'une adresse à la fois et n'écrit rien.
- La démo n'appelle jamais ces lectures. Les favoris et réglages restent dans le navigateur.

## Limite mesurée

Lors d'une forte hausse (2026-12-25, 10:29 à 10:39Z), MEXC et KuCoin, qui ne rendent que leurs 100 dernières transactions,
ont eu des manques de 1 à 15 secondes sur BTC, ETH et SOL. OKX aussi, avec 20 pages d'historique ; la limite est
passée à 60. Ces manques sont publiés et affichés ; les supprimer demande un flux WebSocket.
