# EX-MKT-03 — Contrat des flux de marché

**Statut : source seulement, rien n'est installé.** GO de développement de Mathieu le 2026-12-23. Usage décisionnel :
aucun. Ne modifie ni P1, ni P2, ni PAPER, ni un collecteur actif. Aucune valeur prédictive n'est établie.

Code : `market_data/connectors/mexc.py`, `mexc_book.py`, `market_data/exact.py`, `market_data/models.py`, `market_data/metrics/flow.py`,
`coverage.py`, `market_data/quality.py`, `market_data/replay_engine.py`. Lecteurs protégés : `trade_analysis/`,
`observability/market_microstructure_snapshot.py`, `scripts/dashboard_api.py`.
Tests : `tests/test_ex_mkt_03_flux_*.py`. Jeux synthétiques : `tests/fixtures/ex_mkt_03_flux/` (`MANIFEST.json`).

## 1. Règle générale

Une valeur inconnue reste `null` et porte son motif. Elle ne devient ni 0, ni une vente, ni « quiet ».

| Donnée | Règle |
|---|---|
| Sens | `buy`, `sell`, `unknown`. L'inconnu borne le delta : `delta_min` à `delta_max`. |
| Heure | Heure source, sinon `null`. Jamais l'horloge locale. Réception et détection sont d'autres champs. |
| Quantité | Brute en contrats (`raw_qty`), puis en base. Multiplicateur inconnu ou contrat inverse : base `null`, `conversion` = `REFUSED:…`. Table statique : `DEGRADED`, résultat non qualifié. |
| Identité | Identifiant natif, ou vide. Jamais fabriqué. |
| Auto-transaction | `M` brut, et oui, non ou inconnu. Total, total sans les signalées et part non classée côte à côte. |
| Bougie | Close seulement si une bougie postérieure est dans la même réponse. Répartition acheteurs/vendeurs absente = `null`. |
| Isolation | Place, symbole, produit, cotation, règlement, session. |
| Précision | Le texte décimal reçu fait foi (`price_text`, `size_text`). Au-delà de 60 chiffres ou d'un exposant de 40 : refus motivé. |

### Quatre réponses séparées (`assessment`)

| Champ | Question |
|---|---|
| `structure` | Le carnet est-il continu et utilisable ? |
| `conversion` | Les quantités viennent-elles d'une fiche de contrat réelle ? Absente = `UNKNOWN`, jamais `OK`. |
| `causality` | L'ordre de connaissance est-il attesté ? `ATTESTED`, `NOT_ATTESTED` ou `RETROSPECTIVE`. |
| `scientific` | `QUALIFIED_WITH_RESERVATIONS`, `DESCRIPTIVE_ONLY`, `NOT_QUALIFIED`, ou `UNAVAILABLE` si rien n'est publié. |

Une bonne réponse à une question n'en remplace pas une autre.

### Portée et familles

`families` donne un statut et ses motifs à chaque famille de mesures. `scope` liste **toutes** celles qui sont publiées ; les
autres sont `UNAVAILABLE` avec leur motif. `scientific` est le statut le moins sûr de la portée. `qualified` n'est vrai que si
toutes les familles publiées sont qualifiées. Une portée vide n'est jamais qualifiée.

Le rejeu répond à deux questions distinctes :

| Champ | Porte sur | Cadence |
|---|---|---|
| `assessment.cut` | les mesures à la coupure : tout sauf `windows` et `wall_closures` | n'en dépend pas |
| `qualified`, `scientific`, `scope` | **tout le lot livré**, y compris les fenêtres et les murs fermés rendus depuis la publication précédente | peut en dépendre après un silence |

Exemple : une fenêtre douteuse close il y a plus de 300 s, encore jamais livrée, déqualifie le lot lent qui la rend et pas le
lot rapide qui l'a déjà rendue. Les lots diffèrent ; `cut` est identique. Un vieil élément n'est ni blanchi ni supprimé : chacun
garde ses `doubts`. Qui lit seulement les mesures du moment lit `cut` ; qui lit les éléments lit `qualified`, ou les `doubts` de chacun.

| Rejeu | Dépend de |
|---|---|
| `trades_1m`, `trades_5m` | transactions des 60 et 300 dernières secondes |
| `detectors` | transactions de la durée d'affichage d'une détection, plus la plus longue fenêtre de détection |
| `book` | carnet du moment, et réception de la transaction qui date la coupure |
| `walls` | tous les carnets que les murs encore suivis ont traversés |
| `windows`, `wall_closures` | éléments du lot, et ceux rendus (fenêtres) ou détectés (murs) depuis moins de 300 s ; chacun porte aussi ses propres `doubts` |

| LMI | Dépend de |
|---|---|
| `flow` | transactions de la plus longue fenêtre (flux et résistance) |
| `acceleration` | les mêmes, plus la fenêtre du champ précédent |
| `liquidity` | les deux carnets comparés, les exécutions retranchées, et la réception de la transaction qui date la coupure |
| `state` | toutes les précédentes |

`acceleration` est le débit de la fenêtre moins celui du **champ précédent publié** : sa base est donc l'heure de ce champ, et
sa valeur, son statut et celui de `state` dépendent par définition de la cadence. Aucune autre famille n'en dépend.

### Ce qu'un doute retire (`market_data/quality.py`, règle unique du rejeu et du LMI)

Une transaction est jugée **à son arrivée** ; un carnet, **quand il devient admissible** : un carnet encore inconnu à l'instant T
ne change rien à la sortie de T. Une rupture connue agit tout de suite. Le doute dure tant que la mesure en dépend.

| Doute | Transaction | Carnet |
|---|---|---|
| Réception inconnue | descriptif | descriptif |
| Conversion inconnue, ou `OK` sans fiche | descriptif | non qualifié |
| Fiche de contrat reçue après l'événement, ou non datée | descriptif | descriptif |
| Multiplicateur de secours, quantité arrondie | non qualifié ; aucun état LMI | non qualifié ; aucune liquidité ni état LMI |
| Transaction refusée, sans taille | non qualifié ; aucun état LMI | |
| Transaction en retard (`LATE_TRADES`) | comptée dans aucune mesure ; non qualifié ; aucun état LMI | |
| `REFUSED` avec une quantité, ou `OK` avec une autre source que l'API | ligne refusée (`CONVERSION_CONTRADICTION`), non qualifié | idem |

Une fiche est disponible si `contract_fetched_at_ms <= received_ms`, égalité comprise. Un multiplicateur qui change ferme les
murs (`CONTRACT_SIZE_CHANGED`) et interdit toute différence au LMI : deux quantités d'unités différentes ne se comparent pas.
Au rejeu, une ligne contradictoire est comptée sous `CONVERSION_CONTRADICTION` dans `stats.fates` et ne touche que son marché.
Une transaction refusée ainsi touche toutes les mesures ; un carnet, seulement le carnet et ses murs, dès qu'il aurait été admis.

## 2. Carnet MEXC

Un niveau est `[prix, contrats, ordres]`. La page MEXC du canal depth décrit les deux dernières colonnes dans l'autre ordre.
Preuve retenue, indépendante de cette page : les exécutions. Sur les niveaux touchés par une transaction et encore présents
ensuite, la deuxième colonne baisse souvent exactement de la quantité exécutée, la troisième jamais. La quantité
exécutée dépasse presque toujours la troisième colonne, ce qui serait impossible si c'était la quantité disponible.
Garde-fou : plus d'ordres que de contrats bloque le carnet (`COLUMN_ORDER_VIOLATION`).

`push.depth` est un incrément. Le carnet part d'un instantané REST, applique les versions contiguës et supprime les
quantités nulles. Trou, contradiction, croisement ou message illisible : blocage, nouvel instantané, nouvelle époque.
Un message déjà appliqué ne change rien et **ne publie rien**. Au plus huit demandes d'instantané de suite.

Le carnet porte la provenance de son multiplicateur, comme une transaction. `status` ne parle que de la continuité. Avec un
multiplicateur de secours, les prix et l'écart restent publiés, les quantités sont signalées (`BOOK_CONVERSION_DEGRADED`)
et le LMI ne classe pas. Un prix que le flottant ne redonne pas, ou répété dans un message, bloque le carnet : deux niveaux
pourraient se confondre. Une quantité arrondie donne `precision = LOSSY` : ni mur, ni mesure LMI.

## 3. Sens agresseur

`T = 1` est lu comme un acheteur agresseur. La documentation ne le dit pas, donc `side_basis = UNATTESTED` et chaque
instantané porte `SIDE_CONVENTION_NOT_ATTESTED`. La comparaison avec le carnet antérieur soutient cette lecture ; elle ne
l'atteste pas.

## 4. Cinq faits de collecte

| Champ | Ce qu'il dit | Ce qu'il ne dit pas |
|---|---|---|
| `connection` | la connexion répond | que toutes les transactions sont arrivées |
| `subscription` | la source a confirmé l'abonnement | que le flux est complet |
| `book_continuity` | les versions du carnet se suivent | rien sur les transactions |
| `trade_exhaustiveness` | toujours `NOT_ATTESTED`, ou perte démontrée | un ping ne la certifie jamais |
| `loss` | message illisible ou donnée refusée | qu'il n'y en a pas d'autre |

Une déconnexion donne `CONNECTION_LOST` : l'intervalle n'est pas couvert, sans prouver qu'une transaction a existé.
Un silence donne `NO_TRADE_RECEIVED_ON_LIVE_CONNECTION` ou `SILENCE_NOT_ATTESTED`, jamais un volume nul.

## 5. Calculs

- Fenêtres `[début, fin)` alignées sur l'époque UTC ; vides résumées ; première et dernière marquées partielles.
- Sommes en décimal exact. `build_bars` (`observability/market_flow/trades.py`) sert de juge indépendant dans les tests
  seulement : ce paquet reste isolé, `market_data/` ne l'importe pas.
- Absorption, balayage et murs : aucun seuil par défaut. Sans seuil, `THRESHOLD_NOT_CONFIGURED`, et les mesures
  descriptives continuent. Une détection est un `CANDIDATE`.
- Un mur disparu est `undetermined` sauf carnet contigu, profondeur suffisante et transactions présentes. Même alors,
  l'attribution reste `NOT_DEMONSTRATED`.

## 6. Liquidité dans le LMI

Une mesure compare deux carnets du même marché, de la même session et de la même époque, de versions croissantes. Elle ne
sert à une transaction que si son heure source est antérieure ou égale, si tous ses éléments étaient déjà reçus, et si elle a
au plus 5 s. Quand une mesure plus récente est postérieure à la transaction, la dernière mesure antérieure sert
(`liquidity_status = FALLBACK`) ; son âge, ses deux versions et son époque sont publiés.

Une exécution n'explique la baisse d'un carnet que si elle est du même marché (bourse, symbole, produit, cotation, règlement)
et de la même session, avec une heure source dans `[heure du carnet − 5 000 ms, heure du carnet]`, bornes comprises. La durée
se compte depuis le carnet : une exécution se périme même si aucune transaction n'arrive ensuite. Les transactions restent
gardées 5 s de plus, pour les carnets reçus après elles. Celles qui manquent, après un changement de marché ou pour un carnet
encore plus en retard, sont dites (`EXECUTIONS_FORGOTTEN`) et retirent tout état.

Les doutes sur les exécutions suivent la même règle : leur marché, leur durée. Appris après une mesure qu'ils touchent, un
refus, un retard, un conflit ou une perte la marquent aussi : elle n'est plus publiée sans eux. Une perte sans session connue touche tout
marché. Sans heure source, un doute date du premier carnet de son marché qui le suit. Un doute ancien, ou d'un autre marché,
ne garde que sa première et sa dernière heure par motif : il peut couvrir un peu trop, jamais trop peu. Au plus 64 marchés
gardent leur nom ; au-delà, le doute du plus ancien touche tout marché, jusqu'à sa péremption.

Une exécution comptée peut arriver après une mesure qui aurait dû la retrancher : même marché, même session, heure source dans
les cinq secondes du carnet, bornes comprises. À la même milliseconde, le rang d'arrivée décide. À partir de cette transaction,
elle comprise, chaque publication de cette mesure porte `EXECUTIONS_AFTER_MEASURE` : `liquidity` n'est pas qualifiée et aucun
état n'en dépend (`quiet` reste possible, non qualifié). `flow` garde son verdict. Les montants de la mesure restent ceux du
carnet, les sorties déjà publiées ne changent pas et rien n'attend une transaction future. La mesure suivante l'intègre.

Une perte de transactions ou une déconnexion (`TRADE_LOSS`, `TRADE_DISCONNECTED`) porte une heure locale, qui ne date rien. Les
transactions manquantes sont tenues pour antérieures à la prochaine comptée de leur session : c'est elle qui date le doute, une
fois, quelle que soit la durée du silence et avec ou sans carnet. `flow` le porte de cette transaction à 10 000 ms plus tard,
borne comprise. Les autres sessions n'en portent rien, sauf si la perte ne nomme pas la sienne. Pour la liquidité, elle suit la
règle des doutes ci-dessus et date du carnet. Au plus 64 sessions attendent ; au-delà, la perte la plus ancienne perd son nom,
pas son doute, et touche la prochaine transaction comptée.

Une transaction refusée sans heure source suit la même règle : elle a pu avoir lieu jusqu'à la reprise. Son doute touche tout de
suite la session en cours, attend sa prochaine transaction comptée et date d'elle, une fois. Si une autre session s'ouvre entre
les deux, elle n'en porte rien et ne le consomme pas. L'heure de la reprise ne sert qu'au doute : la transaction refusée reste
sans heure et n'entre dans aucun volume.

Un carnet refusé pour lui-même (multiplicateur de secours, contradiction, conversion refusée, quantité arrondie, un seul côté)
ou d'un autre multiplicateur ne change rien avant d'être admissible : la dernière mesure valable sert encore. Dès qu'il est
admis, il la remplace par son motif, `last_state` compris. Plus ancien que le carnet courant, il est ignoré.

À une transaction sans heure de réception, rien ne dit que la mesure était déjà connue : `liquidity` est descriptive à cette
coupure, et à elle seule.

`BOOK_BROKEN`, la déconnexion du carnet, un carnet de statut inutilisable, un incrément seul, un carnet sans heure ou une nouvelle époque effacent immédiatement la mesure,
son historique et l'état déjà publié, dont le verdict est refait sur ce qui reste. Un carnet de l'époque rompue est refusé. Il faut deux nouveaux carnets. `run_live`
demande donc toujours les faits de collecte.

Sans mesure : `liquidity = null`, `state = null` et un motif. Seul `quiet` reste possible, car il ne dépend que du volume.
Une transaction convertie avec un multiplicateur de secours, arrondie ou sans quantité retire tout état, `quiet` compris, tant
qu'elle est dans une fenêtre ; un carnet refusé pour ses quantités aussi. Un identifiant répété n'est compté qu'une fois ; avec
d'autres faits, c'est un conflit, non qualifié. Une transaction d'heure source antérieure à la dernière comptée est en retard :
comme au rejeu, elle n'entre dans aucun volume, prix, résistance ni exécution. Son doute porte sa propre date : seules les
fenêtres qui auraient dû la contenir, bornes comprises, le disent. La même milliseconde n'est pas un retard. Seules les
transactions comptées sont retenues par identifiant, le temps de la plus longue fenêtre : une transaction rejetée n'occupe pas
la mémoire et ne change le sort d'aucune autre. Refusée et d'un autre marché ou d'une autre session, elle ne ferme pas les
fenêtres en cours : son doute attend l'ouverture de son propre marché et n'en touche aucun autre. Il y sert une seule fois
aux volumes, s'il est encore dans la fenêtre ; sans heure source, il prend l'heure de cette ouverture. Les carnets de son
marché, eux, en tiennent compte dès sa réception, comme les mesures déjà prises. Au plus 64 marchés attendent ; au-delà, le doute du plus ancien perd son nom et touche les ouvertures
suivantes jusqu'à sa péremption, au plus une fenêtre après la première. Un carnet sans provenance (`UNKNOWN`) laisse un état, jamais qualifié. Sortie versionnée `lmi/2`.

## 7. Rejeu

Chaque ligne reçoit un sort (`stats.fates`) et leur somme égale les lignes lues. Chaque champ est contrôlé avant usage : une
valeur mal formée est refusée avec un motif et le rejeu continue. Un identifiant répété avec un fait différent est un
`CONFLICT`, jamais un doublon ; seules les données de réception peuvent différer.

| | `CAUSAL` (défaut) | `RETROSPECTIVE` |
|---|---|---|
| Ordre | celui du fichier, donc de la réception | heure source |
| Usage | ce qui était connu à l'instant T | reconstruction après coup |
| Qualification | possible | jamais (motif `RETROSPECTIVE`) ; le fichier entier est lu en mémoire |

Rejouer un enregistrement avec une fiche lue après lui contrôle l'arithmétique, pas ce qui était connu : ses transactions ne
sont jamais qualifiées. Seule une fiche présente dans l'enregistrement à son heure de lecture permet d'en juger.

Une transaction refusée sans heure source, une perte, une déconnexion ou une ligne illisible touche tout de suite les fenêtres
de sa session, puis attend sa prochaine transaction comptée et date d'elle, une fois, comme au LMI (§ 6). Après un silence plus
long que ces fenêtres, les volumes d'une et cinq minutes et le verdict de coupure le disent donc encore. L'heure de la reprise
ne sert qu'au doute : volumes et heures ne changent pas. Une ligne illisible touche toutes les sessions du fichier.

Toutes les mesures du carnet suivent une seule horloge : un carnet attend qu'une transaction le rende antérieur et reçu.
Sans carnet utilisable, déséquilibre, pression, écart et nombres de murs valent `null`, avec le motif. Une fermeture de mur
n'est publiée qu'à partir de son heure de détection. Au plus 2 048 carnets attendent ; au-delà,
`PENDING_BOOKS_DROPPED`. Deux passages donnent les mêmes octets, et ajouter la suite d'un fichier ne change aucune sortie
passée. Les lignes sans `schema_version` sont lues mais non qualifiées.

## 8. Limites connues

- Hyperliquid n'écrit aucune conversion : ses transactions restent descriptives en attendant sa mission dédiée. Le flux ne dit
  pas si un carnet est complet, donc pas de liquidité LMI. Son heure absente et la clôture de
  ses bougies ne sont pas corrigées ici.
- Un balayage dont toutes les transactions portent la même milliseconde n'est pas relevé (comportement antérieur).
- `LiquidityTracker` retranche à chaque différence de carnet les 5 s de transactions qui précèdent ce carnet, même déjà
  retranchées à la différence d'avant : changement de formule inscrit au backlog, EX-MKT-03-LMI-01. Cette formule et les seuils propres à
  `trade_analysis/` restent en place : décisions à part.
- La fiche de contrat n'est lue qu'une fois par processus : un changement chez MEXC n'est vu qu'au redémarrage.
- Les calculs du carnet restent en flottant ; un seuil atteint à l'arrondi près est refait en exact.
- Une perte est annoncée à l'heure locale. Avant la reprise de sa session, les sorties ne la disent pas : elles ont déjà été
  publiées. Une transaction perdue plus récente que la première reçue ensuite échappe à cette borne ; son doute couvre
  néanmoins les 10 s qui suivent cette première transaction.
- Une session perdue qui ne revient jamais reste parmi les 64 en attente. À partir de la 65e, chaque nouvelle perte fait donc
  douter 10 s de `flow` dans une session saine : précaution, jamais silence. Le connecteur MEXC garde une seule session par
  processus.
- Un fichier d'état LMI écrit par l'ancienne version garde ses zéros fabriqués jusqu'à sa réécriture.
- Un identifiant sorti de la mémoire du LMI et réutilisé avec une heure récente est une nouvelle transaction : le conflit ne se
  voit plus.
- Une transaction acceptable d'une autre session ouvre de nouvelles fenêtres au LMI, même si elle vient d'une session plus
  ancienne : le moteur ne connaît pas l'ordre des sessions. Un connecteur n'en a qu'une à la fois.

## 9. Backlog

Constaté en R4, non corrigé sur décision (R4-d). Aucun de ces cas n'a été observé dans les relevés.

| Référence | Constat | Pourquoi plus tard |
|---|---|---|
| EX-MKT-03-LMI-02 | Après un carnet de statut inutilisable sans fait `BOOK_BROKEN`, le LMI accepte de nouveau la même époque. Le rejeu répond `BROKEN_EPOCH`. | Le connecteur MEXC ferme le flux au lieu de poursuivre cette époque. |
| EX-MKT-03-LMI-03 | Même version, autre contenu : le LMI ignore le second carnet. Le rejeu bloque (`VERSION_CONFLICT`). | Le connecteur MEXC n'émet que des versions croissantes. |
| EX-MKT-03-LMI-04 | Une transaction datée à tort dans le futur devient la référence : toutes les suivantes sont en retard, et ni le LMI ni le rejeu ne publient plus avant cette heure. | Il faut une tolérance entre heure source et réception, donc un seuil à décider. |
