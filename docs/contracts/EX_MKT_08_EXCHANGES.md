# EX-MKT-08 · Le Marché sur six exchanges : contrat `market-radar/4`

Demandé par Mathieu le 2026-12-25 (05:22Z) : voir tous les exchanges, pas un seul. Observation seulement : ni signal, ni
ordre, ni lien avec PAPER. **Source seulement : rien n'est installé.** Ce document complète le
[Scanner Radar](EX_MKT_04_SCANNER_RADAR.md), dont la règle (même heure, plancher, ordre) ne change pas.

## Exchanges

MEXC, OKX, Bitget, Gate, KuCoin et HTX, par leurs adresses publiques, sans clé. Seuls les perpétuels crypto en USDT et
ouverts sont lus ; actions, matières premières et indices sont écartés par l'étiquette de chaque exchange.

**Absents** : Binance n'envoie rien au serveur (0 message constaté) et Bybit documente le refus des adresses des
États-Unis, où il se trouve. L'écran le dit. Aucun contournement.

| Particularité vérifiée le 2026-12-25 | Traitement |
| --- | --- |
| HTX compte l'achat et la vente de chaque échange (5 096 volumes pairs sur 5 096) | moitié du volume |
| Gate rend vide la dernière bougie demandée, même close | une bougie de plus demandée ; sans elle, un vide est « absent » |
| KuCoin ne publie pas de bougie sans échange | zéro, si l'exchange a eu 60 s pour publier et si le contrat existait déjà |
| OKX, KuCoin et Gate ouvrent parfois la minute à la clôture d'avant | l'ouverture n'est pas comparée ; l'étendue des minutes peut seulement contenir celle du quart d'heure |
| Gate ne date pas ses derniers prix | heure de la lecture ; ne sert jamais à vérifier l'horloge |
| 8 contrats Gate au volume incompatible avec des USDT | `UNIT_UNKNOWN`, laissés de côté |

## Addition

| Élément | Règle |
| --- | --- |
| Même crypto | même nom, après retrait du lot (`1000BONK` = 1 000 BONK) et 14 noms différents relevés à la main (`PUMPFUN` = PUMP), confirmés par le prix et la corrélation des volumes |
| Contrôle | l'exchange au plus fort volume des 7 jours fait référence ; un prix à plus de 20 % du sien est écarté (`PRICE_MISMATCH`) |
| Volume et habitude | somme, quart d'heure par quart d'heure, des **mêmes** exchanges. L'habitude est celle de la somme. Un exchange en panne sort des deux : il ne crée pas de fausse baisse |
| Plancher | 10 000 USDT de médiane sur la somme |
| Prix, courbe, variation, bougies | un seul exchange, `lead` : la référence, ou le suivant si ses minutes ne redonnent pas son quart d'heure |
| Classement d'un exchange | `venues[].rank`, calculé par le serveur sur ses seuls volumes, avec le même plancher |

Chaque ligne publie `venues` (part, volume, habitude, rang, du plus gros au plus petit), `left_out` (contrats écartés et
motif) et `positions` (contrat MEXC dont les positions ouvertes sont relevées, sinon `null`). Le document publie l'état de
chaque exchange : `listed`, contrats, contrats lus, contrats classés. Le contrat refuse un total différent de la somme,
un exchange en double ou un rang faux.

## Chaîne

- `volumes.json`, à côté du classement (18 Mo) : volumes déjà lus. Un quart d'heure clos ne change plus ; la passe relit
  les dernières bougies avec un recouvrement qui doit être identique, sinon elle relit tout. Sans ce fichier, tout se
  reconstruit depuis les exchanges.
- Les exchanges sont lus en parallèle, chacun à son débit : 9 appels par seconde pour MEXC, 14 pour les autres. Une
  réponse « trop d'appels » ralentit tout l'exchange de 2 s.
- Un exchange perdu n'arrête pas les autres. S'ils manquent tous, rien n'est publié.
- Bougies : `market-candles/2`, avec `venue` et `contract`. Un changement de référence relit tout, sans mélanger.
- Positions et historique : `market-context/2`. Les positions restent celles de MEXC. Le prix qui suit une entrée est
  relevé sur l'exchange de l'entrée, même si la référence change. Les relevés d'avant gardent leurs positions ; leurs
  rangs, d'une autre règle, sont oubliés.

## Mesures du 2026-12-25

| Mesure | Résultat |
| --- | --- |
| Classées, fenêtre de 06:00 UTC | 215 cryptos (604 lues), contre 58 avec MEXC seul une heure plus tôt |
| Recalcul séparé, un actif classé sur trois | 72 cryptos, 352 contrats, 0 écart |
| Bougies | 215 actifs classés sur 215 |
| Passe d'un nouveau quart d'heure, limitée à un demi-cœur | 111 s, 18 s de calcul, 242 Mio |
| Passe de chaque minute, même limite | 17 s, 7 s de calcul, 104 Mio |
| Toute première passe, sans mémoire, même limite | 240 s : 185 bougies sur 215, le reste à la passe suivante (avant l'allègement du calcul) |

Mesuré depuis l'espace de travail, pas depuis le serveur, dont le processeur est différent.

## Limites

- Six exchanges ne sont pas tout le marché : sans Binance ni Bybit, les volumes et les parts sont partiels.
- La part d'un exchange vient du volume qu'il déclare. Rien ne détecte un volume gonflé par l'exchange lui-même.
- Un nouveau nom différent pour une même crypto donne deux lignes tant qu'il n'est pas ajouté à la table.
- Des adresses publiques peuvent changer ou refuser le serveur ; l'exchange apparaît alors « non lu ».
- Aucun essai depuis le serveur n'a été fait pour OKX, Bitget, Gate, KuCoin et HTX en lecture de bougies : ses flux
  de carnets y arrivent, ses adresses de bougies restent à vérifier à l'installation.
- Le collecteur, l'API et l'écran changent de contrat ensemble : installer le collecteur, puis l'API et l'écran aussitôt.
