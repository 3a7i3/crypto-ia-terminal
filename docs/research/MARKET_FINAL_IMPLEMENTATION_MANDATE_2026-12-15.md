# Marché — 07 Mandat final de réalisation et qualification

**15 décembre 2026 UTC · PR #697 · destinataires Claude Code ou GPT Work.**
Statut : dossier de recherche consolidé, prêt pour reprise PLAN FIRST. Ce document n'est ni qualification du système ni GO de modification fonctionnelle, fusion, installation ou réactivation. Mathieu valide l'orientation d'un observatoire live autonome, la mémoire de travail temporaire, l'absence de nouveau registre exhaustif, Binance/Bitfinex temporairement inactifs et les enquêtes humaines assistées par IA. Le détail des maquettes, choix de transport, contrats, seuils, durées et budgets reste à valider. La présente numérotation EX-MKT organise l'exécution du dossier, ne remplace pas les identités des mandats MKT/B-01/R4/R5/R6 existants.

## 1. Mission impérative et limites
Tu es responsable de réaliser progressivement un observatoire de marché fiable qui reçoit et qualifie les données publiques réellement disponibles, actualise tous les modules concernés (prix, BBO/carnets, transactions, flux, OHLCV, funding, Open Interest, MEO Indicators), détecte ses limites, se resynchronise selon le protocole et présente des observations honnêtes. Live = actualisé selon rythme natif, pas forcément 1s pour toute donnée. Une absence technique ou une source ne fournissant pas un canal doit être explicite ; ne jamais remplacer la donnée par zéro, par un résultat simulé ou par une ancienne valeur déguisée. Funding et OI sont des familles demandées à qualifier et intégrer selon disponibilité ; ils ne sont plus un simple backlog optionnel comme dans les premiers rapports. Liquidations et extension à tout le catalogue restent hors périmètre initial.

Univers initial perps : OKX, Bitget, Gate, KuCoin Futures, HTX, MEXC, BTC ETH SOL DOGE SUI (30 couples maximum théorique, catalogue effectif à vérifier). Spot Kraken/MEXC selon instruments et budget validés, préserver référence native Kraken BTC. Binance et Bitfinex temporairement inactifs : ne plus les solliciter dans les nouveaux collecteurs/canaux actifs après GO, exclure du dénominateur attendu et des agrégations, conserver adaptateurs, références et historique ; aucun contournement d'accès. Distinguer politique, état de connexion, validité, couverture et intégrité. Ne pas assimiler 539 actifs du catalogue à autant de flux admis.

Aucun nouveau registre durable de toutes les données collectées, pas de nouveau broker/DB/agent par principe. Mémoire de travail bornée en RAM ou fichiers temporaires si justifiés ; TTL scientifique séparé de rétention ; effacement automatique limité aux nouveaux tampons autorisés. Conserver preuves, archives, données et contrats historiques existants, expériences gelées, v1/golden, comptabilité et mécanismes PAPER. Pilote futur prendra des snapshots sélectifs selon mandat séparé : ne pas ouvrir ce chantier, ne pas modifier son moteur, son ledger, ses seuils, stratégies ni calendrier de tick/archive sur le présent mandat. MKT-01B (décalage temporel) reste dépendance de recherche ; requalification par mandat propriétaire, pas un prétexte pour débloquer les décisions. Les données historiques exchange ne permettent pas toujours de reconstruire ce que la machine connaissait à t. Aucun objectif de profit, nombre de trades ou passage réel d'ordres.

Séparer acquisition et distribution : collecteurs actifs indépendamment de l'app ; GET passifs et pas d'accès exchange par carte ; quand l'app est fermée, arrêter les lectures/sockets UI, pas les producteurs. Autorité scientifique en amont de l'UI. Conserver accès et preuves aux données anciennes mais jamais live après expiration. Système reçoit état compact honnête ; Wallet/Pilote inchangés. Tout accès public à des données de marché respecte restrictions, quotas, authentification et sécurité ; aucun secret dans ce dépôt public, aucune nouvelle ouverture réseau non autorisée.

## 2. Référentiel exact des neuf rapports
Relus via GitHub à la révision documentaire 96a76a80cfb1ecfb334c3f430e9c95f980d32782, base de #697 823c6a05a604c421179e41dd62b834d351c9ee64. Le tableau donne le blob SHA Git, pas un digest de preuve d'artefact en production. Fichiers sous docs/research/, suffixe _2026-12-15.md.

| Rapport | Blob SHA | Usage |
|---|---|---|
| MARKET_LIVE_RESEARCH_HANDOFF | 43568ea4c5e65e5446283fc3740d5a03d2b40978 | Cadrage et audit initial |
| MARKET_DATA_INVENTORY | a794b11cd874da22a7ed7a215065f771dec9a81d | Champs/canaux/lecteurs, R01–08 |
| MARKET_TEMPORAL_QUALITY_AND_INDICATORS | 5880f9f6488143463b93ff64689a4df8ba37f747 | Mesure et B-01, origine MEO-INST-01 |
| MARKET_DIRECT_EXCHANGE_APIS | bc67667aeb6fce349e56a77360a6d0233d628761 | Documentation native, adaptateurs et banc C0–C5 |
| MARKET_SCIENTIFIC_QUALIFICATION | 943c7d1ed5b37837d42930da9b9870725670e036 | Unités, side, formules et comparabilité |
| MEO_INDICATORS_RECOVERY_QUALIFICATION | d0e90c36498ec1c1e99862b3ef47e08259aeaa6c | Reproductions QI01–09, risques QI10–14, R0–R6 |
| MARKET_LIVE_DISTRIBUTION | 92cbede6a215e95fe544cc19c7366779c390e164 | Mesures GET, proxy, REST/SSE/WS, D0–D6 |
| MARKET_DOMAIN_INTERFACE_VISION | c670103f4e27cf96d05db1c02d4f4c35b0dfd400 | UI, responsabilités et mémoire temporaire |
| MARKET_AUTONOMY_AND_INVESTIGATION_POLICY | fa243bbef34ca7d47572fb2fcbb8c72ac23cbe22 | Enquêtes à demande, preuve interne/externe |

Dépendances contrôlées lors consolidation :
- #693 B-01, draft, non merged, HEAD 5f5422f72e7e19c77aa038fd83bffd8a67c5789b, base différente d5049bd210c4. Relire docs/research/B01_DEPTH.md et diff. B-01 assessed_ms et main served_ms/book_ref ne sont pas présumés compatibles ; préserver les protections R4/R5/R6 et mandats, rebaser/réconcilier après audit. Pas de fusion automatique. Les 227 tests Python et 1102 tests frontend rapportés par #693 ne sont pas reproduits dans consolidation ; test différentiel R4 dépend de V04_HEALTH_DIR, absent = ignoré, pas PASS.
- #695 SYS-04, draft non merged, HEAD e1c38bc31c92dc03f5005a109e4ada750b921e61 (a avancé depuis cd10206082d12d56ea794ceee88296e19593efc1 utilisé dans nos recherches). Description rapporte résultats au SHA cd10206 : 1326 frontend, 58 ignorés, 33 runtime, 17 mutants détectés. Ne pas attribuer ces résultats au nouveau HEAD ; reprendre diff et CI exacts. 
- #696 dossier Système draft non merged HEAD e53c4ab139244872a2bb054c28aa48f9b6a1a7ef : synthèse/contrats SYS-05–08, canaux, UI et shell. Respecter frontière d'autorité, coordonner compact health, cadence et budget. 
- CAT-SIGNALS-01 / MEO-INST-01, docs/contracts/SIGNALS_INDICATORS_V2.md au main audité, v1/v2 et golden, collection/calcul/projection passive. Identifier nouveaux commits et versions déployées avant réalisation.
- MKT-01B : source archive décalée par rapport tick, hypothèse fortement étayée mais rejeu causal réel non certifié. Ne pas interpréter UNKNOWN/ABSTAIN comme défaut de stratégie à corriger ici. Vérifier autres PR MKT/mandats actifs au HEAD actuel.

Ordre de préséance : garde-fous et contrats gelés / décisions utilisateur explicites les plus récentes / mandat propriétaire validé / ce plan de consolidation / propositions des rapports. Si contradiction, signaler et arbitrer, pas de remplacement silencieux. La décision de mémoire temporaire et les objectifs funding/OI mettent à jour les propositions plus anciennes de rétention durable ou backlog. REST+SSE est une hypothèse à tester, pas une décision d'implémentation obligatoire. UI deux niveaux et quatre sections proposées, validation visuelle encore requise.

## 3. Baseline des recherches (observations datées, pas état actuel garanti)

15/12/2026 UTC : deux vCPU VPS ; CCXT Pro 4.5.97 dans environnement du collecteur audité. Carnets 8 venues x 5 actifs, WS watch_order_book, payload legacy publié ~1s, seule bande +/-5pb, pas trades perp/flow ni garanties explicites par ligne, contrat 3 ignoré en prod. MEO Kraken BTC capture native, CRC32 carnet depth10 selon mécanismes existants, tap live 500 trades et 30 minutes au relevé ; continuité et admission par session à qualifier. Spot Kraken/MEXC REST minute, 2777 lignes, 78 comparables déclarées, 0/1338 source timestamps Kraken, 1517/1517 MEXC closeTime (pas preuve heure BBO), skew réception 73ms. Scanner 539 actifs, 0 paires strictes, VERIFIED_EMPTY n'est pas panne. 12 états historiques rehashés. Relevé temporel court : 288/300 lignes des six venues cibles satisfont conditions temporelles B-01, 12 MEXC périmées, âge source max 5921ms malgré publication récente ; pas test d'intégrité ni SLA.
Indicators release 326d16568928, service failed timeout 55s le 13/12, 17.060s CPU, 0.4vCPU/512 Mio, timer disabled ; cinq GET 503. Sept comportements à risque reproduits sur fixtures en processus séparé, deux garde-fous confirmés, deux builds identiques (0.1804s CPU un build, non quota et sans réseau). Cause racine timeout inconnue. QI10–14 uniquement lecture de code. Jusqu'à 325 OHLCV/passe théoriques (275 cible 11 marchés), pas mesure d'appels. 
Distribution direct loopback 3 GET/route : depth 7010B / médiane 2.38ms, live 91823B /7.74ms, spot 977481B /37.21ms, publications 1780759B /67.33ms. Pas de benchmark téléphone ni proxy externe ; compression hors ligne, pas activée. Node gateway GET/HEAD, timeout socket amont 10s, pipe, pas Upgrade identifié, headers requête amont host seul, PWA runtime network-only. usePassiveSnapshot candidat #695, autres lecteurs indépendants, archive details masque sans démontage. Aucun prototype SSE/WS construit. 
Ce qui est **non qualifié** : nouvelles connexions externes, flux perps trades, unités/side par venue/canal, quotas précis, historique OHLCV, funding/OI, cohérence B-01/main, architecture indicators, transport UI, limite mémoire et cadence, tests complets, téléphone réel, déploiement. Ne pas annoncer Marché prêt à fonctionner.

## 4. Ordre unique de réalisation — dépendances et sorties obligatoires

Chaque étape : PLAN FIRST, SHA exact, périmètre, état déployé vs source, risques, coût, expériences, critères d'acceptation, plan rollback. Validation opérateur avant code du lot ; ensuite corrections locales justifiées/testées dans périmètre validé sans confirmation pour chaque ligne. Une seule mission prioritaire à la fois. Les étapes suivantes constituent des livrables proposés, pas un ordre de fusion ou de déploiement. Réutiliser résultats existants valides au SHA exact plutôt que répéter les travaux.

| Lot | Dépend de | Mission et sortie | Gate |
|---|---|---|---|
| EX-MKT-00 | aucun | Audit initial actualisé main/PR/VPS, mandats, inventaire producteurs/routes/consommateurs, ressources, baseline de mesures et risques ; décision de périmètre précise et plan | G0 plan validé |
| EX-MKT-01 | 00 | Contrat temporalité et admission : B-01/main/R4, identity/native timestamps, TTL/receipt-only, politique venues, types/nature, coverage, compatibilité SYS-05 | G1 contrat prouvé sur fixtures, pas de régression |
| EX-MKT-02 | 01 | Qualification collecte directe et unités : adapter registry, metadata contract, side, séquence et resync ; banc natif vs CCXT, puis un instrument BTC/une venue en isolé sur GO réseau ; extension venue par venue puis actifs ; conserver Kraken natif | G2 admission par venue/instrument/canal |
| EX-MKT-03 | 02 pour entrées utilisées | Mémoire temporaire et calculs déterministes : fenêtres, OHLCV bootstrap/close, trades/flux, profondeur couverte, conservation unités, delta/CVD/dominance, OI/funding selon disponibilité ; budget RAM/disque et nettoyage limité | G3 exactitude et bornes démontrées |
| EX-MKT-04 | 01–03 pour inputs admis | MEO Indicators : R0–R5, QI01–14, diagnostic timeout, comparer A/B, v1/v2, projection, funding/OI, reprise en isolation ; marché global calculs à partir d'univers qualifié | G4 calculateur et collecte qualifiés, pas timer prod |
| EX-MKT-05 | 01 et sorties 02–04 | Distribution : optimiser REST et lecteurs, prototype SSE isolé, comparaison même trace/charge, choix motivé, expiration et resync, security, PWA, mesure | G5 transport et budgets validés |
| EX-MKT-06 | 03–05 | UI marché global, fiche actif, indicateurs et archives ; maquettes à valider, coordination shell/SYS, lecture à demande, mobile/web | G6 contrats réels et UX qualifiés |
| EX-MKT-07 | 00–06 | Contre-expertise intégrée, tests complets, preuves d'endurance/reprise, rapport d'admission, plan installation/rollback | G7 candidat prêt pour demande de fusion |
| EX-MKT-08 | G7 + GO distincts | Fusion autorisée, installation contrôlée et qualification runtime, réactivation Indicators seulement après GO ; contrôle après bascule | G8 admission production ou rollback |

Les labels G0–G8 sont internes au mandat et ne remplacent aucune admission R6 existante. Les lots 04 et 05 peuvent préparer leurs oracles dès audit sans lancer chantier autonome, mais aucune intégration anticipée sur inputs non admis. Ne pas bloquer la publication d'une famille valide sur une famille non applicable ; état PARTIAL et dénominateur exact. Ne pas déclarer mission complètement atteinte si un canal applicable demandé reste indisponible sans arbitrage explicite. Chaque extension doit être bornée, pas de 539 actifs en parallèle. G7 n'autorise pas G8.

## 5. Registre des anomalies de travail (sans nouveau registre runtime)

Les identifiants MKT-R01–08 reprennent la synthèse du rapport d'inventaire ; QI01–14 reprennent rapport 04B. Classification : observé = audit réel/code, reproduit = probe synthétique ciblé, risque = lecture seulement, garde = comportement à préserver. Ne pas traiter tous comme incidents de production.

| ID | Défaut/limite | Evidence | Lot |
|---|---|---|---|
| MKT-R01 | source time spot manquant/ambigu, réception != alignement | observé | 01–02 |
| MKT-R02 | contract=3 non reconnu en production et divergences B-01/main | observé | 01 |
| MKT-R03 | flux perps attendu mais non publié | observé | 02–03 |
| MKT-R04 | 6 bandes UI, seulement +/-5pb publié ; buy/sell passif | observé | 03/06 |
| MKT-R05 | lecteurs feed/spot/state indépendants | code, coût mesuré partiellement | 05 |
| MKT-R06 | archive repliée mais montée | code, navigateur à reproduire | 05/06 |
| MKT-R07 | /8 fixe, politique 6 non appliquée | code/runtime | 01/06 |
| MKT-R08 | indicators timeout et 503 | observé, cause inconnue | 04 |
| QI01 | None volume -> 0 | reproduit | 04 |
| QI02 | timestamp absent -> horloge locale | reproduit | 01/04 |
| QI03 | B+S>V accepté (même unité) | reproduit | 03/04 |
| QI04 | CVD/VWAP session incomplet | reproduit | 03/04 |
| QI05 | funding vieux 30j accepté par helper | reproduit | 04 |
| QI06 | identité/quote incompatible VERIFIED | reproduit | 01/04 |
| QI07 | top10 avec un seul niveau, couverture | reproduit | 03/04 |
| QI08 | frontière close -> STALE_BARS | garde reproduite ; améliorer collecte, ne pas supprimer refus | 03/04 |
| QI09 | pas buy_v/sell_v -> INPUT_MISSING | garde reproduite, conserver | 03/04 |
| QI10 | générations mixtes/ancienne publication/succès processus ambigu | risque code | 04 |
| QI11 | reader sans expiry/identité complète, nature | risque code | 04/05 |
| QI12 | VERIFIED/COMPLETE de portée différente | risque code | 04/06 |
| QI13 | fermeture clients/deadline/catalogue | risque code | 02/04 |
| QI14 | commentaire fixture vs heure réelle | observé code, faible | 04 |

Autres risques à suivre : bootstrap venue load_markets sans retry interne ; provenance cache adaptateur/received_ms ; MEXC 12/50 stale temporel dans échantillon ; changement protocoles MEXC/OKX/Bitget/KuCoin ; native CRC Kraken à préserver ; HTX fenêtre 1d mal alignée ; proxy timeout SSE, headers, annulation ; ancien StreamBus queue drop, PWA. Tous sont décrits dans rapports sources. N'introduire pas de nouveau tracker applicatif pour ce tableau : journal de décisions et rapport PR suffisent.

## 6. Expériences obligatoires et oracles de qualification

Les fixtures et les messages natifs autorisés doivent être identifiables, datés, sans secrets et conservés comme artefacts de test selon mandat (pas flux permanent). Horloge injectée, versions épinglées, tests hors réseau en premier, comparaison différentiel, échecs attendus et mutations. Expériences avec vrai réseau uniquement isolées, publiques et bornées sur GO distinct, pas de panne injectée ou stress en production. Toute absence de donnée ou dépendance entraîne verdict non qualifié, pas skip silencieux. 

| Série | Expérience / oracle | Gate |
|---|---|---|
| T01 temps | source <= rx <= pub <= assess ; bornes B-01 1999/2000/2001ms, future, missing, bool/non fini, republication figée, trajet conservateur, retour veille, horloge monotone/boot, source time différent de fenêtre ticker | G1/G5 |
| T02 contrat | B-01 vs main, anciennes/nouvelles API, assessed/served, book_ref, nature historique/synthétique, mismatch version/asset ; aucun faux valide | G1 |
| T03 protocole | snapshot/delta natif, delete, gap, duplicate, out-of-order, seq reset documenté, checksum applicable, heartbeat, buffer overflow, 429, timeout, socket close/restart ; oracle reconstruction par canal et adaptateur | G2 |
| T04 unité et side | métadonnées exactes, contrat/base/quote, pas double conversion, signe/abs, native/inferred/unknown, agrégats count et IDs, exemple 1000×0.001=1 BTC, 50k USDT à 50k ; limites précision | G2/G3 |
| T05 preuve live | un perp BTC et Kraken référence préservée, réception réelle et session, latence/âge, resync ; extension venue puis actifs selon budget ; preuve par canal, pas flag has True seul | G2 |
| T06 fenêtre | OHLCV closes/forming, absence vs vrai zéro et bougie sans trade prouvée, trou, close frontière/minuit, correction tardive, HTX 1d, warm-up, session tronquée, 12x5m contiguës, zéro denominator | G3 |
| T07 flux/liquidité | conservation B+S+U, coverage, delta/CVD, ratio agrégé vs médiane, prix last vs mid, bande insuffisante, topN effectif, spread et tick, cohortes/quotes incompatibles | G3 |
| T08 mémoire | limites octets/nombre/âge, overflow visible, cache eviction, restart et resync sans faux CVD, nettoyage exclusivement nouveaux buffers, archives et preuves inchangées, aucune croissance non bornée | G3 |
| T09 Indicators | QI01–14, golden v1/v2, mêmes inputs+SHA/horloge -> octets identiques, full vs incremental, 1/2/3 venues consensus, OI/funding horizons, projection cellule valide ou refus, ancienne génération après crash | G4 |
| T10 coût Indicators | profile fake collector par phase, timeouts/close, appels et rate limit, CPU/throttle/RSS/IO/temps, 1 actif/venue puis périmètre admis ; comparer A/B dans budget approuvé, no overlap, échéances et refus honnêtes | G4 |
| T11 marché global | univers versionné et cohortes, couverture expected/used, breadth hausse/baisse/neutre, dispersion/volume quote compatible, pas de capitalisation inventée ni score | G4/G6 |
| T12 distribution | REST baseline vs compact partagé vs SSE même trace/payload/périmètre, 1/2/5 clients isolés si validé ; p50/p95/p99 et n, bytes/headers, CPU/RAM, resync/expiry, gap/reset/cursor, slow client/backpressure, proxy flush/close/timeout, auth/origin, no mutations | G5 |
| T13 interface | 360/390/412 CSS portrait/paysage/web, S24+ réel, clair/sombre, six destinations, bandeau haut unique, selected asset/TF/group, indicateurs indispo, disabled venue, changement cohorte, provenance, no horizontal scroll, touche >=44px, archive/placard fermé zéro GET propre, pause/reprise, offline shell sans faux live | G6 |
| T14 intégration | suites Python/frontend/runtime/build et compatibilité API, contre-expertise des mutants, budgets combinés Système/Marché, aucune régression PAPER/Wallet/preuves, hashes/version, endurance et reprise isolées, rollback démontré | G7 |
| T15 production | seulement GO installation : preflight, versions/hashes, activation contrôlée, santé collecte, couverture réel par canal, erreurs/ressources, preuve API→téléphone, vérification après bascule, rollback si seuil/contrat/garde non respecté | G8 |

Ne pas confondre une heure de fonctionnement avec garantie H24. Proposer fenêtre d'endurance et marges en G0, après baseline ; durée représentative des cadences (inclure cycles/clôtures pertinentes et redémarrage) et critères écrits avant expérience. Pas de stress VPS. Mesures source→rx→pub→serve→render avec incertitude des horloges ; aucune latence réseau fictive. Conserver preuves agrégées et résultats bruts de tests hors production, pas données privées dans PR.

## 7. Critères GO / NO-GO mesurables

G0 : HEAD et diff exacts, état réel des services, périmètre validé, sources/contrats et dépendances recensés, budget et plan expérimental approuvés. 
G1 : 100% cas déterministes de matrice temporelle/compatibilité passés, zéro faux frais dans ces tests ; source sans date RECEIPT_ONLY exclue du consensus depth selon B-01 ; seuil inclusif 2s depth conservé sauf arbitrage ; nature et preuve book_ref/R4 préservées. Ne pas transformer tests en preuve universelle.
G2 : fiche d'admission pour chaque venue/instrument/canal avec documentation, version, unité, side, timestamp, preuve de continuité disponible, cas invalidité/resync, mesure et limites. Canal non prouvé NON ADMIS. Binance/Bitfinex policy cible vérifiée (zéro sollicitation active des nouveaux collecteurs concernés, dénominateur explicite). N'exiger aucune donnée inexistante, distinguer non applicable/indisponible.
G3 : mêmes entrées et référence -> résultat déterministe, conservation unités/volumes, aucun calcul complet sur fenêtre trouée, aucun zéro inventé, bornes de mémoire/TTL/nettoyage testées ; références historiques intactes.
G4 : QI01–07 corrigés ou limités par garde explicite, QI08/09 maintenus, QI10–14 investigués avec verdict et tests, v1/golden préservés, v2 migration approuvée si besoin, génération et expiry sûres. Timeout : mesure et cause ou mécanisme de maîtrise démontré, budget approuvé, collecte/calcul isolés, no overlap, publication et statut réel. Chaque famille demandée fonctionnelle sur sources admises ou limite explicite et arbitrage ; jamais déclarer COMPLETE si champ critique non couvert. Pas de réactivation timer prod en G4.
G5 : zéro faux live sur matrice de pannes, aucun lecteur redondant pour scope/contrat compatible hors raison documentée, arrêt hors vue, mémoire/queues bornées, transport choisi avec preuve comparative, budget et sécurité approuvés. Si REST suffit, ne pas imposer SSE/WS. PWA API network-only.
G6 : validation visuelle opérateur et test navigateur réel ; toutes cellules reliées à contrat réel, source/temps/unité/couverture explicites, archive accessible mais fermée zéro GET propre, bandeau unique et navigation selon #696, aucun faux graphique/valeur live.
G7 : suite complète au SHA exact, zéro échec non accepté, tests ignorés recensés avec justification (tout contrôle requis non exécuté = NO-GO), revue indépendante, preuve de non-régression, budget/endurance/rollback, risques résiduels approuvés. Aucun nouveau faux sain dans matrice de mutations. Rapport GO/NO-GO signé par opérateur pour passer à fusion.
G8 : installation seulement sur GO distinct, versions réellement déployées contrôlées, preuves producteurs/API/app, Système cohérent, absence dégradation services existants sur fenêtre approuvée ; si échec critique, arrêt extension/rollback selon plan, préserver données. Aucune déclaration « prêt H24 » sans preuve d'endurance et limites.

Les seuls chiffres déjà définis par contrat sont conservés (depth 2000ms, indicateurs v2 min2 consensus et min3 cohérence même type, etc.). Les budgets de production nouveaux (latence p95/p99, CPU, RAM, disque temporaire, débit, cadence, SLA et durée d'endurance) ne sont pas inventés : fixer G0 sur baseline, faire approuver et mesurer. Budget SYS-04 rapporté <=3.5 GET/min sur 10min simulées hors ticker, ne pas promettre ce coût global ; vérifier nouveau HEAD et réel navigateur. Objectif zéro GET propre archive/placard fermé et zéro faux valide dans matrice, non promesse d'absence de défaut dans le monde réel.

## 8. UI et alimentation, rappel d'acceptation

Marché global : univers, spot/perp distinct, participation, mouvement/dispersion/activité et couverture ; fiches actives via catalogue, non suivis explicites, prix de référence nommé. Fiche actif : vue d'ensemble, liquidité passive, flux agressif, indicateurs et détail venue. MEO Indicators conserve catégories, TF 5m/15m/1h/4h/1d, consensus/détail/dispersion, limites explicites, priorité utilisateur order flow ; pas de suppression implicite. Archives existantes historiques en accès à demande, pas nouveau journal. Shell #696 : clair/sombre, bandeau écarts Kraken–MEXC en haut, bottom nav mobile/sidebar web, six destinations. Pas de duplication de canal ou d'info métier. Les futures routes restent à définir dans contrat, aucune route fictive, aucun clic ne lance collecteur exchange. Système santé technique et scientifique, pas seconde vue Marché. Pilote snapshots futur, aucun développement ici.

## 9. Rapport obligatoire à la fin de chaque lot
Livrer dans PR fonctionnelle distincte ou journal de décision lié : identifiant lot/gate, objectif/périmètre, SHA base et HEAD testé, versions runtime (si inspection), sources et contrats, fichiers modifiés et raisons, défauts reproduits vs risques, tests exacts/commandes/données/n/échecs/ignorés, mesures et unités, comparaison baseline, verdict par critère, limites et inconnues, sécurité, rollback, dépendances, prochaine action unique. Ne pas annoncer résultat sans preuve. Ne pas publier secrets, IP/chemins privés, journaux bruts ou fichiers de production dans repo public. Maintenir la PR #697 comme référence documentaire, pas branche de développement du runtime. Une PR, une fusion et un déploiement sont des étapes distinctes. Si anomalie hors périmètre : consigner et proposer arbitrage, ne pas changer architecture ou stratégies silencieusement.

## 10. Message de démarrage à transmettre tel quel

Claude / GPT Work : tu reprends le domaine Marché du dépôt 3a7i3/crypto-ia-terminal. Lis les neuf rapports de #697 à la révision 96a76a80cfb1ecfb334c3f430e9c95f980d32782 et ce mandat final. Lis aussi #696, #693, #695 et les mandats actifs exacts. Les décisions utilisateur sont contraignantes, les hypothèses architecturales doivent être testées. Commence exclusivement EX-MKT-00 en lecture seule : audit GitHub et VPS, actualise l'inventaire, confirme les écarts source/déploiement et les dépendances, propose une baseline et des budgets vérifiables, identifie les changements à réutiliser. Fournis le plan détaillé EX-MKT-01, périmètre, tests et critères G1. N'écris aucun code fonctionnel avant validation de ce plan. Tu es autorisé à identifier et proposer les corrections des erreurs ; une fois le lot validé, réalise les corrections justifiées dans son périmètre, avec reproduction et non-régression. Ne touche pas PAPER, Wallet, stratégies, expériences gelées, archives, services production ou timers sans autorisation correspondante. N'ouvre pas de nouveau chantier agent, stockage permanent ou snapshots Pilote. Ne fusionne ni ne déploie sans GO explicite distinct. Une mission à la fois, preuves au SHA exact, aucune fausse assurance. Première réponse attendue : rapport EX-MKT-00 et plan EX-MKT-01, pas une implémentation.

**Verdict de consolidation : GO passation documentaire / NO-GO admission technique en l'état.** Neuf rapports relus et dixième mandat ajouté. Aucun nouvel audit VPS, test fonctionnel, changement de production ou activation durant lot 07 ; les mesures et probes datés restent ceux des recherches précédentes. L'orientation générale est validée, les détails UI, architecture, budgets et nouveaux canaux restent à qualifier. La phase de préparation Marché est close, le chantier de réalisation commence sur validation du plan EX-MKT-00/01, et la qualification finale effective est future.
