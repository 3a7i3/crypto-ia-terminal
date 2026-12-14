# Q08.2 — Audit en lecture seule, contre-revue de Q08 et protocole proposé (v0.1)

Date : 2026-12-12, 06:33–07:05 UTC. Auteur : Claude (fil « Qualifier les mesures de flux Q08.2 »).
Statut : étapes 1 et 2 de la mission. **Aucun développement, aucune collecte, aucune modification de production.**
Tout ce qui suit a été lu ou recalculé sur `cat-operators` (utilisateur `lecanada26`, sans sudo).
Seule écriture effectuée : le dossier de travail `~/q08-2-audit-20261212/` (scripts et sorties d'audit).

---

## 0. Résumé

1. Q08 n'est **pas sur GitHub** (aucune branche, aucune PR ; main = `82922e7a`). Il n'existe que dans `~/q08-v1/` sur la VM.
2. Les résultats Q08 se **reproduisent bit à bit** (`rapport.txt` sha `bc4aa6f0…`, `book.json` sha `28e78ff3…`), et les empreintes des captures et du code sont conformes.
3. Les chiffres sont exacts, mais **plusieurs conclusions vont plus loin que la preuve** : 43 transactions forment 30 groupes dépendants dans une seule tranche de 15 minutes, d'activité ordinaire. Avec 0 échec sur 30 groupes, la borne basse à 95 % est d'environ **90 %** : le seuil de 95 % n'est **pas démontré**. Le delta repose sur **2 fenêtres** et devient tautologique dès que les identifiants et le contenu concordent.
4. Le carnet Kraken v2 (profondeur 10) **ne permet pas** de parler d'un carnet « avant une transaction individuelle ». Il permet seulement de parler d'un carnet avant un **groupe natif** (même microseconde). Les 4 265 BTC de « diminutions » sont un **chiffre brut de rotation** dans une fenêtre d'environ ±3,6 pb, et pas une mesure de liquidité.
5. Il n'y a **pas besoin d'un nouveau collecteur** pour un premier palier multi-régimes. MEO capture déjà environ 93 tranches de 15 minutes par jour (trades WS, carnet WS et contrôle REST). En revanche, le carnet brut est **purgé après 2 jours** et reste illisible sans sudo. La « campagne » proposée consiste donc à **conserver** des tranches existantes, pas à en collecter de nouvelles.

---

## 1. Provenance et distinction source / expérimental / production

| Élément | Emplacement | Preuve |
|---|---|---|
| Code Q08 | `~/q08-v1/` (VM seulement) | `checksums` : 96 lignes, `sha256sum -c` OK. `collect.py c3fdb93c…`, `compare.py 2234321c…`, `feeds.py 4c0bb5d3…`, `env.sh 399add69…`, `protocole.md 5d32b4b8…` (préenregistré : `precommit 47ed03e7…`) |
| Code importé par Q08 | `~/q07-v1/validation/` (arborescence complète, pas un dépôt git) | Ces fichiers ont le même sha que main `82922e7a` : `kraken_book_replay.py 291adb70…`, `bbo_book.py c9000740…`, `kraken_trades.py cae048e3…`, `l2.py ca5329f9…`, `q07-v1/audit.py fe6963b5…` |
| Production MEO | `/opt/cat-meo/current`, service `cat-meo-btc` (utilisateur `cat-meo`) | Processus : `meo_btc loop --code-sha256 194fcaea…`, `kraken_book_pilot --code-sha256 7cd89904…`. Le lien entre ces sha et un commit git n'a **pas été vérifié ici (UNKNOWN)** |
| GitHub | Aucune trace de Q08 | `git ls-remote` : aucune branche q08 ; aucune des 17 PR ouvertes ne porte sur Q08 |

Distinction respectée : Q08 lit des **copies** (`~/rejeu-…`) et non `/srv/cat-meo`. Deux réserves :
- R1 : `feeds.py` appelle des fonctions **privées** (`bk._apply`, `bk._state`) : un refactor de production peut casser Q08 sans le signaler.
- R2 : le dossier de copie des trades (`~/rejeu-…-trades.SekLOC`) est en **écriture** (`-rw-------`), alors que le carnet est en lecture seule (`-r--------`). L'intégrité reste contrôlée par les sha du manifeste (`audit.load` puis `verify_journal`).

## 2. Empreintes des captures (vérifiées)

| Fichier | SHA-256 |
|---|---|
| book `manifest.json` | `597aa01d7fe8f88ef9b46b8ae11d2a21ae0d087811bd3310bd713e69564e2209` (= `audit.BOOK`) |
| book `events.jsonl` | `a4220ddf6256c4a82a437a3aaf4a0a11bff44c818b2eb7be75e2e0d27244d05e` |
| book `frames.bin` | `4f50c26491f43db99b37544bd5aec99866dae04160c7aef14fcf36bc65d0effc` |
| trades `manifest.json` | `bc12ce51994ac0ae78dda86a02609f9ae4b0b8fadd2d172e27bd5ea4d45a4933` (= `audit.TRADES`) |
| trades `events.jsonl` | `3ec5429b96a40fef35595eca82f4afa6b454a5995b29a5df3a62d20807b804fd` |
| trades `frames.bin` | `216ad6222484acaf1953b4bfa8ebfa6b7f0df3601e00a1facded1a220de1251f` |

Les deux captures sont `COMPLETED`, `exit_code 0`, `resyncs 0`, avec 1 `ws_open` et 1 `closed_by_pilot` : aucune reconnexion.
Le carnet couvre 900,26 s et les trades 901,39 s, du 2026-12-10 02:03:25 au 02:18:26 UTC.

## 3. Reproduction

Commandes (lecture seule) :
```
cd ~/q08-v1 && source env.sh
nice -n 19 python3 -B compare.py   # -> sha bc4aa6f0… = rapport.txt
nice -n 19 python3 -B feeds.py     # -> sha 28e78ff3… = book.json = second.json
```
Résultat : **identique bit à bit** (Python 3.10.12).
Coût mesuré : `compare.py` 2,1 s et 59 Mo RSS ; `feeds.py` 33,8 s et 373 Mo RSS pour une tranche de 15 minutes.

Audit structurel complémentaire : `audit_q082.py` (sha `663f6d9a…`, copie dans `q08_2/audit/`). Sortie `~/q08-2-audit-20261212/audit.json` (sha `e38e8df5…`), 16 s et 335 Mo RSS.

## 4. Contre-revue des résultats Q08, point par point

| Affirmation Q08 | Reproduite ? | Ce qu'elle prouve réellement | Verdict |
|---|---|---|---|
| REST 85 pages, 83 418 trades, 0 trou, 0 inversion | Oui | Continuité des identifiants REST sur 7 jours | **Solide** |
| 84 chevauchements identiques | Oui | **Effet du protocole** : `since=last` est inclusif, d'où exactement 1 doublon par frontière (85 − 1). Ce n'est pas une preuve indépendante | Reformuler |
| 93 trades WS = REST, écart ≤ 1 µs | Oui | Le contenu concorde. Mais **84 sur 93 diffèrent en temps** : seuls 9 sont égaux, et **15 sont exactement à 1 000 ns, sur le seuil**. Le REST a jusqu'à 7 décimales (pas de 100 ns), le WS 6 (µs). 50 des 93 viennent du **snapshot WS**, donc de l'historique serveur et pas du flux temps réel | Solide pour le contenu ; voir anomalie A03 sur le temps |
| 43 trades, 30 instants, 43 pré-états valides, 43 correspondances | Oui | **30 groupes dépendants, une tranche, un régime.** Avec 0 échec, la borne haute d'échec à 95 % vaut 1 − 0,05^(1/30) ≈ **9,5 %**. Le seuil de 95 % n'est **pas atteint statistiquement**. Une « correspondance » signifie seulement qu'un niveau (côté, prix) change à la même microseconde | **Insuffisant** (UNKNOWN) |
| 20 arrivées du carnet avant le trade | Oui (20 carnet d'abord, 23 trade d'abord) | Écart de réception trade − carnet de −74,8 à +91,8 ms. Les deux canaux passent par **deux connexions TCP et deux processus distincts** : l'ordre de réception entre canaux n'a aucune signification causale | Confirmé |
| Delta : 2 fenêtres concordantes | Oui | 5 et 12 trades. Une fois les IDs et le contenu concordants, l'égalité du delta est **arithmétiquement garantie** : elle n'ajoute rien. Le vrai risque est la **couverture**, pas l'addition | **Insuffisant** (n = 2) |
| 39 581 diminutions, 4 265,12 BTC, 0,686 BTC compatibles | Oui | Somme brute des baisses par niveau et par groupe, avec oscillations comptées à chaque fois, dans une fenêtre de **±3,6 pb médian** (largeur top-10 bid→ask : P50 7,18 pb, max 24,4). Les 24 875 messages à 2 niveaux (sur 80 675) sont des suppressions suivies du remplacement venant du 11e niveau | À ne **pas** interpréter comme une liquidité retirée |

## 5. Structure fine des captures (faits mesurés)

- **Messages groupés** : 80 675 mises à jour du carnet forment 72 560 instants natifs. Taille des groupes : 64 449 × 1, 8 108 × 2, 2 × 3, 1 × 4. Messages à 1 niveau : 55 800 ; à 2 niveaux : 24 875. Un même niveau modifié deux fois dans un message : 0 dans cette tranche, mais la doc Kraken l'autorise explicitement.
- **Trades groupés** : 30 messages update (21 × 1, 6 × 2, 2 × 3, 1 × 4). Les égalités de timestamp correspondent à un même ordre agresseur ; le REST donne le même temps (exemple : ids 12566837–40, `…996.999893`).
- **Ordre natif** : 0 inversion du temps natif dans l'ordre de réception, pour le carnet comme pour les trades.
- **Délai natif → réception** (mélange de réseau, décalage d'horloge Kraken et file locale, non séparables ici) :
  - carnet : P50 68,2, P90 99,9, P95 122,1, P99 173,9, max 376,8 ms, min 59,9 ;
  - trades (n = 43) : P50 109, P90 247, P95 255, max 273 ms.
  - Le plancher d'environ 60 ms est stable. Le décalage d'horloge Kraken ne peut pas être isolé : `/0/public/Time` a une résolution d'une seconde (`kraken_offset_ms −890`).
- **Horloge locale** : chrony est synchronisé sur `metadata.google.internal` (offset 1,5 µs, RMS 4 µs). Dans la capture carnet, l'écart wall−mono reste stable (dérive totale de 17 µs), sauf **3 événements isolés à −0,64 / −2,01 / −2,02 ms** (seq 47987, 48601, 49065). Ce n'est pas un saut NTP, puisque l'écart revient aussitôt. L'hypothèse est une préemption entre les deux lectures d'horloge, sur une VM de 2 vCPU chargée (voir §8). Cause : UNKNOWN.
- **Silences** : écart maximal entre deux événements reçus de 1 000,6 ms (heartbeat d'environ 1 s) ; écart natif maximal entre deux mises à jour du carnet de 1 389 ms.
- **Synchronisation** : 80 676 CRC OK sur 80 676, 0 resync ; état VALID après chaque mise à jour ; toujours 10 × 10 niveaux. Une seule tranche, donc aucun cas de perte de synchronisation observé.
- **Précision décimale** : prix à 1 décimale, quantités à 8 décimales, tout est lu en `Decimal` (aucun float). Les 24 875 valeurs « exposant » relevées par l'audit sont des `0E-8`, c'est-à-dire des suppressions explicites : c'est un artefact d'affichage et pas une erreur.
- **Activité de la tranche** : 43 trades en 15 minutes. Sur les 7 jours REST, les trades par minute valent P50 3, P90 20, P95 33, P99 81, max 370, et **15 % des minutes (1 514) n'ont aucun trade**. La tranche Q08 est **ordinaire**. Kraken BTC/USDT est un **marché mince** : les régimes de forte activité sont rares.

## 6. Registre des anomalies (initial)

| ID | Gravité | Constat | Preuve | Conséquence |
|---|---|---|---|---|
| A01 | Haute (méthode) | Le seuil de 95 % est déclaré atteint avec n = 30 groupes, 1 tranche, 1 régime | §4 ; `book.json` stats | Q08-B ne qualifie que l'échantillon. Le verdict par régime est UNKNOWN |
| A02 | Haute (concept) | Le « pré-état d'une transaction » n'existe qu'au niveau du **groupe natif** (µs). L'ordre interne est inconnu, et la mise à jour du carnet au même instant mêle le trade et d'autres changements | §5 ; `feeds.py:66-87` | Il faut renommer la mesure en « carnet avant groupe » et conserver l'ambiguïté |
| A03 | Moyenne | Le temps natif REST (pas de 100 ns) diffère du temps WS (µs) : 84 sur 93 ne sont pas égaux, 15 sont exactement au seuil de 1 000 ns | `audit.json:rest_minus_ws_ns` | Ne **jamais** joindre le REST au carnet par le temps : seul l'axe WS est commun au carnet et aux trades. La tolérance doit être déclarée comme une règle d'arrondi, pas comme un seuil |
| A04 | Moyenne | L'égalité du delta est tautologique une fois les IDs et le contenu concordants | `compare.py:51` | Le critère utile est la couverture par fenêtre, suivie de la concordance par côté |
| A05 | Moyenne | « Diminutions » = churn brut (oscillations, sorties silencieuses au-delà du top-10). Kraken n'envoie **pas** de qty 0 pour les niveaux qui sortent du périmètre (doc checksum v2) | `feeds.py:88-101` ; doc Kraken | Les catégories C6 doivent séparer les sorties silencieuses, toujours ambiguës |
| A06 | Moyenne (robustesse) | `apply_until` repère l'événement par `recv_wall_ns` et non par `seq`. Il faudrait deux réceptions dans la même ns pour que cela casse : 0 cas ici, mais ce n'est pas garanti | `feeds.py:57-61` ; `book_rx_dup_events 0` | Corriger dans le nouveau code (utiliser `seq`) ; Q08 n'est pas modifié |
| A07 | Moyenne (robustesse) | Q08 **s'arrête sur `assert`** en cas de resync, de trou ou d'inversion, au lieu de classer la situation | `feeds.py:18,49,50` ; `compare.py:14-21` | Il est inapplicable tel quel aux tranches dégradées, précisément celles qu'il faut qualifier |
| A08 | Basse | Le chiffre « 93 comparés » inclut 50 trades du snapshot WS, qui viennent de l'historique serveur | `feeds.py:26` (`msg['type']`) | Il faut séparer le snapshot et le temps réel |
| A09 | Info | Les conditions Kraken de conflation des mises à jour du carnet ne sont **pas documentées** | doc Kraken book v2 | Le statut « chaque changement est visible » reste UNKNOWN. Proxy : la part des trades expliqués par le pré-niveau visible |
| A10 | Info | Excursions de 2 ms entre horloge murale et monotone (3 événements) | §5 | Les délais locaux ont une incertitude d'environ 2 ms. Il faut mesurer leur fréquence par tranche |
| A11 | Info (infra) | `perp_depth.py` (multi-plateformes, qualification #681 d'un autre fil) consomme environ **39 % d'un vCPU** sur une VM de **2 vCPU**, à côté de MEO | `ps` 06:35Z | La contention locale peut gonfler les délais de réception. C'est une variable à enregistrer, pas à modifier |

## 7. Archives disponibles et collecteurs existants

- **Collecteur existant** : `cat-meo-btc` (actif depuis 2026-12-08 04:05Z). Il produit une tranche de 15 minutes toutes les 15,3 à 15,5 minutes (vides d'environ 20 à 30 s entre tranches). Chaque tranche contient une connexion WS trades, une connexion WS carnet (profondeur 10, CRC, ≤ 3 resyncs, 0 reconnexion) et **un contrôle REST** d'au plus 3 pages (`kraken_trade_pilot.cross_check`). Publications par jour : 92 à 97 (`/srv/cat-meo/publications/items`, lisible).
- **Rétention** (`observability/meo_btc/slice.py:54-55`) : trades bruts 7 jours, **carnet brut 2 jours** (environ 41 Mo par tranche).
- **Accès** : `/srv/cat-meo/captures` et `ledger.jsonl` sont en `0700`/`0640` `cat-meo` : **illisibles sans sudo**.
- **Estimation (non vérifiable sans sudo)** : environ 180 à 190 tranches de carnet (48 h) et environ 650 tranches de trades (7 j) présentes aujourd'hui.
- **Hors VM ou copies** : 1 tranche carnet et 1 tranche trades (`~/rejeu-…`), plus 7 jours de REST (`~/q08-v1/page-*.json`).
- **Hors périmètre** : `perp_depth.py` (ccxt, valeurs float, `exchange_ms` facultatif, aucune preuve brute conservée) n'est **pas qualifiable** avec cette méthode et ne concerne pas Kraken spot.

**Les données suffisent-elles pour plusieurs régimes ?** Pour l'activité transactionnelle, oui : 7 jours de REST et 7 jours de trades WS. Pour le carnet, seules 48 h roulantes existent, et elles disparaissent si elles ne sont pas copiées. Les régimes rares (> P99, soit environ 1 % des minutes, environ 29 minutes sur 48 h) seront très probablement **UNKNOWN** au premier palier.

## 8. Ressources mesurées

| Poste | Mesure |
|---|---|
| VM | 2 vCPU, 16 Go RAM (13,9 Go disponibles), disque 97 Go dont 36 Go libres (64 % utilisés) |
| `cat-meo-btc` en continu | 13 207 s CPU en environ 4,1 jours, soit environ 3,7 % d'un vCPU ; MemoryCurrent 534 Mo (cache compris) |
| Volume brut carnet | 41,6 Mo par tranche (frames 15,6 Mo + events 27,0 Mo), soit environ 3,9 Go par jour ; 7,3 Mo compressé (gzip -6, mesuré), soit environ 0,7 Go par jour |
| Réseau entrant du carnet | environ 15,6 Mo de trames par 15 minutes, soit environ 1,5 Go par jour (déjà consommé par la production) |
| Rejeu hors ligne | environ 34 s CPU et 373 Mo RSS par tranche, soit environ 1 h 45 de CPU à `nice 19` pour 186 tranches |
| REST rétroactif | 85 pages pour 7 jours, ≥ 1,2 s entre requêtes, environ 5,8 Mo |

## 9. Duplications de code

- `compare.py` réimplémente `kraken_trades.compare_with_rest`. La version existante renvoie déjà `UNKNOWN` lorsque le REST n'encadre pas la fenêtre, et `window_boundary_only` pour l'arrondi temporel.
- `feeds.trade_feed` duplique la boucle de décodage de `kraken_trades.replay_journal` et de `q07-v1/audit.py`.
- MEO calcule déjà, par fenêtre de 5 minutes, le volume acheteur/vendeur, le delta et la couverture (observateurs A02/A04/A06).
- Les drafts #604/#605 (CH1, non fusionnés) proposent une **troisième** reconstruction Kraken (BOOK_STATE / QUALITY_REPORT). Q08.2 ne doit **pas** en ajouter une quatrième : réutiliser `kraken_book_replay.verify_journal` et `bbo_book.KrakenSource` sans les modifier.

---

## 10. Protocole Q08.2 proposé (v0.1, à valider)

**Unité d'analyse.** L'unité est le **groupe natif** (même timestamp WS µs), et jamais la transaction isolée. Les blocs d'incertitude sont des **blocs d'une minute** regroupés par tranche, pour tenir compte de la dépendance temporelle. Les intervalles sont calculés par bootstrap par blocs ou par borne exacte sur les clusters.

**Données.**
- D1 : copie des tranches MEO existantes (carnet sur 48 h, trades sur 7 j), vérifiée contre les sha du ledger.
- D2 : REST rétroactif sur la même période.
- D3 : le rejeu existant de Q08, comme référence.
- Aucune nouvelle connexion WebSocket.

**Phase B — régimes (causaux, sans exclusivité).** Une étiquette par minute, calculée uniquement à partir des 60 dernières minutes et de seuils fixés sur une **période de calibration disjointe** :
- calibration : jour J1 pour le carnet, et REST du 05/12 au 11/12 pour l'activité ;
- évaluation : jour J2.

Drapeaux B1 (trades/s, BTC/s, concentration), B2 (messages/s, changements de meilleur prix, de spread), B3 (|Δmid|, volatilité réalisée sur 1 min, accélération, sauts) et B4 (spread relatif, largeur top-10 en pb, déséquilibre, apparitions et disparitions de niveaux). Chaque drapeau est comparé à P50, P90 et P99 de la calibration. Les huit situations demandées deviennent des **combinaisons de drapeaux** déclarées à l'avance :
- calme : tout < P50 ;
- normal : sans drapeau P90 ;
- forte activité : B1 > P90 ;
- carnet agité sans déplacement : B2 > P90 et B3 < P50 ;
- accélération directionnelle : B3 accélération > P90 et signe constant ;
- forte volatilité : volatilité réalisée > P90 ;
- dégradation de profondeur : B4 > P90 ;
- extrême : n'importe quel drapeau > P99.

Les seuils sont gelés et hachés avant d'ouvrir J2.

**Phase C — mesures par régime.**
- C1 : continuité des IDs par tranche, doublons, conflits, inversions, concordance REST/WS. Le snapshot est compté à part, et les vides entre tranches comptent comme de la couverture, pas comme des erreurs.
- C2 : part du temps où le carnet est VALID, CRC, resyncs, durée des pertes de synchronisation, temps de récupération, et part du temps où la profondeur est inconnue.
- C3 : distributions séparées de native→réception pour le carnet et pour les trades ; écart de réception entre carnet et trade ; délai de disponibilité locale (`max(rx carnet, rx trade) − natif`) ; excursions wall−mono ; P50/P90/P95/P99/max.
- C4 : couverture par fenêtre (1 s, 5 s, 1 min, 5 min), puis volume acheteur et vendeur **séparément**, puis delta, puis CVD sur segments continus.
- C5 : pour chaque groupe, pré-état natif strictement antérieur, validité, âge, niveau présent ou non, quantité suffisante ou non, changements simultanés, et taille du groupe de trades.
- C6 : catégories exécution compatible, réduction inexpliquée, augmentation, sortie silencieuse (ambiguë), changement simultané ambigu, inconnu. Aucune interprétation causale.

**Phase D — tests de résistance.** Ils s'exécutent sur des **copies marquées SYNTHETIC**, dans un dossier séparé. On injecte chaque défaut, avec au moins 50 cas par classe : retard, doublon, perte, permutation, coupure, égalités, modifications multiples d'un niveau, CRC faux, snapshot manquant, profondeur tronquée, file saturée (horodatages de réception décalés). Critère : chaque défaut doit être **détecté** ou **prouvé neutre pour l'état**. Exemple : un doublon identique d'une mise à jour du carnet est indétectable par CRC mais sans effet ; il faut le démontrer plutôt que l'exiger « détecté ». On exige aussi **0 fausse alarme** sur les copies intactes.

## 11. Critères d'acceptation proposés (révision de la Phase F)

| Capacité | VERIFIED | DEGRADED | INVALID | UNKNOWN |
|---|---|---|---|---|
| Contenu trades (prix, qté, côté) | 0 conflit | — | ≥ 1 conflit inexpliqué | < 60 trades comparés dans le régime |
| Continuité des IDs dans une tranche | 0 trou | trous expliqués (fin de tranche, resync) | trou inexpliqué | — |
| Volume par côté et delta | 100 % des fenêtres couvertes concordent, ≥ 60 fenêtres | couverture < 95 % du temps | 1 divergence | < 60 fenêtres |
| Pré-état valide (par groupe) | borne basse 95 % ≥ 95 % | borne basse ≥ 80 % | borne haute < 80 % | n trop petit pour trancher |
| Correspondance native (niveau présent **et** qté ≥ exécuté) | borne basse ≥ 95 % | ≥ 80 % | < 80 % | idem |
| Disponibilité locale du pré-état | P99 ≤ 500 ms | P99 ≤ 2 s | > 2 s ou perte non détectée | — |
| Détection de défauts synthétiques | 100 % détectés ou neutres, 0 fausse alarme | — | 1 défaut non détecté qui modifie l'état | classe non testée |

Justification : avec 0 échec, une borne basse ≥ 95 % à 95 % de confiance exige **n ≥ 59 unités indépendantes** (« règle de trois »). Les unités sont les groupes, regroupés en clusters d'une minute ; l'effectif effectif est le nombre de clusters et pas le nombre de trades. Aucune moyenne globale ne peut valider un régime : chaque verdict porte sur **une capacité dans un régime**.

## 12. Critères de refus et d'arrêt (avant et pendant l'analyse)

- Une capture dont un sha ne correspond pas au ledger, ou dont le statut n'est pas `COMPLETED`, est exclue, comptée et publiée.
- Un CRC faux suivi d'aucune resync, ou une inversion native dans le carnet, fait passer le segment en INVALID pour C2 et C5.
- Disque libre < 20 Go : arrêt de la copie. Tout processus d'analyse > 1 Go RSS ou > 1 vCPU est arrêté (lancé en `nice 19`).
- Un seuil de régime modifié après ouverture de J2 annule la Phase C. Il faut alors une nouvelle calibration et une nouvelle période.
- Tout chiffre de liquidité (C6) présenté comme une intention (annulation, absorption) est refusé.

## 13. Dépendances, budget et ce que je demande

| # | Action | Qui | Budget |
|---|---|---|---|
| 1 | Copier en lecture seule les tranches existantes (carnet sur 48 h, trades sur 7 j) et le ledger vers `~/q08-2-data/`, puis vérifier les sha (commande `sudo` fournie à part, à lancer par Mathieu) | Mathieu | environ 1,4 Go compressé (carnet) + environ 0,25 Go (trades) ; 0 réseau ; quelques minutes de CPU |
| 2 | REST rétroactif sur la même période (réutilise `collect.py`, cadence ≥ 1,2 s) | moi, après GO | environ 100 pages, environ 7 Mo, 2 à 3 minutes |
| 3 | Développement isolé : `research/quant_lab/q08-2/` (réutilise `verify_journal`, `KrakenSource`, `compare_with_rest`) + tests + stress synthétiques, sur une branche dédiée, sans toucher à l'observabilité | moi, après GO | PR draft, aucune installation |
| 4 | Qualification sur J1 (calibration) puis J2 (évaluation) | moi | environ 2 h de CPU à `nice 19`, < 1 Go RSS |
| 5 | Campagne prospective de 24 h | — | **Non nécessaire au premier palier** : MEO collecte déjà. Si un régime manque, il suffira de répéter la copie (étape 1) 24 h plus tard, sans nouveau collecteur |

Contraintes respectées : aucun ordre, aucune stratégie, aucun Wallet, aucun moteur PAPER, aucune modification de MEO ni de Q01–Q08, aucune nouvelle VM, aucun nouvel exchange.

## Sources externes

- [Kraken Spot WS v2 — book](https://docs.kraken.com/exchange/api-reference/spot-websocket-v2/book.md) : « multiple updates to the same price level in a single update message » possibles ; checksum sur le top 10 ; aucune règle de conflation documentée.
- [Kraken — book checksum v2](https://docs.kraken.com/exchange/guides/websockets/book-checksum-v2.md) : tronquer le carnet à la profondeur souscrite, **aucun qty 0 n'est envoyé** pour les niveaux qui sortent du périmètre.
