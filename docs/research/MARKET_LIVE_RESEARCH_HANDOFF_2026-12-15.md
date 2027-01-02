# Domaine Marché — dossier de recherche : données directes et vue live

**15 décembre 2026 UTC · document de cadrage et passation pour Claude ou GPT Work.**

Statut : recherche initiale, architecture à valider, aucune implémentation dans cette PR. Demande de Mathieu : reprendre le domaine Marché après le dossier Système et préparer en amont les éléments de données ; priorité à une collecte directe par les API publiques des exchanges et à une interface alimentée par les observations effectivement reçues.

## 1. Mission et garde-fous

Marché est l'autorité de production et qualification des observations de marché, non un moteur de décisions. Objectif : fournir à l'interface, à Système et aux consommateurs de recherche des données identifiées, fraîches, comparables lorsque démontré possible, et accompagnées de leurs limites. Une publication récente ou un WebSocket connecté ne certifie pas son contenu. Aucun objectif de forcer les trades, d'améliorer artificiellement le taux de décisions, de changer les stratégies ou de passer des ordres.

PLAN FIRST : audit en lecture seule du HEAD, branches existantes, contrats, fichiers et services effectivement déployés ; présentation d'un plan avec dépendances, risques, tests, critères d'acceptation, coût et rollback ; validation opérateur avant changements fonctionnels. Réutiliser l'existant. Séparer développement, qualification, fusion et installation. Aucun GO de fusion, d'installation, de réactivation, de nouvelle collecte ou de modification du VPS dans cette PR documentaire.

Préserver les expériences gelées, la comptabilité PAPER, les captures brutes, les preuves d'ordres, les secrets et les garde-fous. Les données publiques d'exchange suffisent au périmètre d'observation ; aucun besoin de clés privées ni de canaux d'ordres. Ne pas contourner une restriction géographique, un accès refusé ou une limitation de débit. Ne pas publier de journaux bruts, IP, identifiants privés, chemins absolus d'exploitation ou secrets dans ce dépôt public. Les diagnostics ci-dessous sont datés et agrégés.

## 2. Travaux existants à reprendre, pas à dupliquer

- PR #696, HEAD e53c4ab139244872a2bb054c28aa48f9b6a1a7ef au relevé : dossier Système SYS-04–08, vision UI, cartographie des canaux, navigation mobile en bas/web latérale, bandeau Kraken–MEXC en haut, correction locale autorisée dans son périmètre. Dossier prêt pour passation, pas implémentation terminée.
- PR #695, HEAD cd10206082d12d56ea794ceee88296e19593efc1 : SYS-04 frontend et synthèse commune. Contrat depth=3 attendu ; ne pas modifier la présentation Système sans coordonner les contrats.
- PR #693 B-01, HEAD 5f5422f72e7e19c77aa038fd83bffd8a67c5789b, base d5049bd210c4deccfd39f0885bbb31de25bb2a59 : candidate isolée, brouillon non fusionné. Lire docs/research/B01_DEPTH.md. Elle qualifie la fraîcheur à la lecture en conservant statut natif ; FRESH exige chronologie source <= réception <= publication <= lecture et limite 2000 ms ; RECEIPT_ONLY exclu des prix, médianes et comptages frais ; autres états STALE/FUTURE/INVALID/UNAVAILABLE exclus. Ne pas changer ces règles sans contre-expertise. Le document rapporte 227 tests Python, 1102 tests frontend réussis, 147 ignorés, build et TypeScript OK, simulation Chromium mobile ; résultats non reproduits dans cet audit. Limites déclarées : book_ref/verrou producteur non certifiés, polling Accueil 1 s à qualifier, téléphone physique et consommateurs à vérifier. Aucun changement du collecteur ni admission R6.
- PR #691 V04-R5 mandat A : recherche sur analyseur events et garde Pilote, brouillon ouvert au relevé. Examiner les frontières avant intervention ; contenu non audité ici.
- MKT-01B : banc synthétique et extrait réel déjà préparés dans travaux Claude et dossier #696. Exemple : source MEO à HH-5 min disponible avant tick HH:02, archive copiée HH:07 ; 640/640 S-ADV-1M UNKNOWN/ABSTAIN sur fenêtre réelle, 62 fichiers source/archive identiques après copie. Cause temporelle fortement étayée, rejeu causal réel complet encore à certifier ; ne pas modifier l'horaire/lecture PAPER sur cette seule base. Les variantes A1/A2/B/C doivent rester comparées selon mandat existant. Ne pas publier l'extrait VPS brut.

Les numéros des nouveaux lots ci-dessous sont descriptifs, pas une renumérotation des missions MKT déjà approuvées. Réconcilier le plan MKT existant et les PR avant tout développement. Le dossier #696 est une dépendance documentaire ; la nouvelle PR doit rester indépendante, base main.

## 3. Audit de production du 15/12 vers 21:48 UTC

Sources : systemctl show et list-timers, GET locaux, lecture du code dans les releases réellement exécutées et une lecture de books.json. Horloge hôte UTC, NTP synchronisé au relevé ; cela ne garantit pas la précision des horloges exchange. Pas de capture externe supplémentaire, pas de test de panne, pas de benchmark ni d'écriture VPS. Les valeurs sont ponctuelles.

| Producteur | Mode actuel | Données / limites |
|---|---|---|
| cat-meo-btc | service running, 0 restart observé ; observability.meo_btc, boucle de captures bornées | Kraken Spot WS v2 trade BTC/USDT ; capture brute avec horloge murale et monotone, preuves scellées ; code pilote 15 min et reconnects_allowed=0 par capture ; continuité entre tranches non démontrée |
| cat-meo-live | running, 0 restart ; observability.meo_live tap | suit la tranche en capture, projection live/trades.json (intervalle par défaut 1 s), ne constitue pas une seconde connexion exchange autonome |
| cat-meo-perp-depth | running, 15 restarts ; observability/perp_depth.py | ccxt.pro watch_order_book, 8 venues x 5 actifs linéaires USDT perpétuels, publication atomique ~1 s, timeout attente 30 s, retry 5 s ; RuntimeMax 6 h selon SYS-06 |
| cat-meo-overview | oneshot success, timer 1 min à :10 | REST publique Kraken Ticker + MEXC ticker/24hr en parallèle ; comparaison des BBO, écarts, couverture, historique ; alignement de réception, pas simultanéité garantie des événements |
| cat-scanner-universe | oneshot success, timer 15 min | catalogue des actifs/instruments, GET publics, reçu à chaque collecte ; pas un flux prix continu |
| cat-meo-indicators | failed timeout historique, timer disabled/inactive | observability.meo_candles ; publication absente ; ne pas réactiver sans mandat |
| cat-or-live-collector | running, 1013 restarts | cycles bornés et transitions observés SYS-06 ; transport et contrat spécialisé à inventorier avant usage dans Marché |

Le code MEO BTC prévoit capture du carnet Kraken en processus séparé, CRC32 et preuves de capture déjà étudiées précédemment ; vérifier activation effective et disponibilité de l'artefact pour chaque session. Ne pas déduire une garantie d'intégrité actuelle à partir du code seul.

### 3.1 GET marché réellement accessibles

Préfixe /api/operator/v1/. Relevé unique :

| Route | HTTP | Taille réponse octets | Contrat / observation |
|---|---:|---:|---|
| market | 200 | 34468 | schema_version 1.1.0, generated_at_utc 2026-10-29T05:32:36Z : ancien snapshot, pas live |
| market-publication | 200 | 656 | schema_version 1.0.0 |
| market-flow | 503 | 43 | MARKET_FLOW_NOT_CONFIGURED |
| market-microstructure | 503 | 39 | MICROSTRUCTURE_MISSING |
| radar-projection | 503 | 48 | RADAR_PROJECTION_NOT_CONFIGURED |
| meo/publications | 200 | 1783200 | cat.meo.publication-feed/0.1, HISTORICAL |
| meo/live | 200 | 91859 | cat.meo.live-trades/0.2, RECEIVING, LIVE_RAW, LIVE |
| meo/spot-overview | 200 | 977260 | meo-spot-overview/1, 2777 lignes, 78 comparables |
| meo/perp-depth?contract=3 | 200 | 7091 | published_ms/assets, sans qualification de contrat 3 dans la release installée |
| meo/market-states | 200 | 28901 | meo-market-states/1, HISTORICAL |
| scanner-universe | 200 | 317947 | scanner-universe/1.1.0, VERIFIED_EMPTY (statut du producteur, pas à interpréter comme panne) |
| meo/indicators?asset=BTC&timeframe=1h&group=all | 503 | 35 | INDICATORS_MISSING |

Un 200 ne constitue pas une certification de fraîcheur. Une route historique ou non configurée ne doit pas être réactivée simplement pour remplir une carte. Microstructure reste hors interface principale selon décision antérieure ; composants et tests conservés. Vérifier les routes réellement montées dans le frontend avant consolidation.

### 3.2 Carnets perpétuels — observation et limites

Univers installé : BTC, ETH, SOL, DOGE, SUI ; okx, bitget, gate, kucoinfutures, htx, bitfinex, mexc, binanceusdm. 35/40 statuts natifs ok et 5 ExchangeNotAvailable (Binance) au premier relevé. Relevé BTC suivant : publication âgée de 117 ms localement.

| Venue | Statut natif BTC | Age réception locale au relevé | Timestamp exchange présent |
|---|---|---:|---|
| OKX | ok | 199 ms | oui |
| Bitget | ok | 171 ms | oui |
| Gate | ok | 145 ms | oui |
| KuCoin Futures | ok | 123 ms | oui |
| HTX | ok | 140 ms | oui |
| MEXC | ok | 338 ms | oui |
| Bitfinex | ok | 276 ms | non |
| Binance USDM | ExchangeNotAvailable | non disponible | non |

Ces âges sont calculés par now_ms - received_ms, pas des mesures de latence réseau ni âge source garanti. Bitfinex répond ici, contrairement à un relevé antérieur (TimeoutError). **Décision utilisateur déjà formulée : Binance et Bitfinex inactifs par défaut.** Elle n'est pas encore appliquée. Préserver les adaptateurs et l'information de politique, ne pas contourner l'indisponibilité Binance. Définir le dénominateur attendu après exclusion : 6 venues x 5 actifs = 30 couples théoriquement configurés, pas 30 admissibles garantis ; vérifier catalogue par instrument.

Le collecteur installé utilise ex.load_markets(), ex.market(asset/USDT:USDT), active/linear/swap et contractSize ; watch_order_book, bid/ask positifs non croisés ; buy/sell = somme de quantités * contractSize autour du mid +/- 0,05 % (5 pb), avec null si profondeur insuffisante pour couvrir la fenêtre. Ce sont des quantités de liquidité passive, pas des volumes de transactions agressives. Vérifier les unités exactes par venue et l'interprétation contractSize avant agrégation ; ne pas assimiler automatiquement base, contrats et notionnel quote. Le fichier est réécrit chaque seconde même en l'absence d'un nouveau carnet ; published_ms ne peut pas servir de preuve de fraîcheur individuelle. Le statut natif ok ne certifie pas séquence, checksum ou book_ref. Le code n'expose pas ici de preuve autonome de ces contrôles par venue. Inspecter l'adaptateur CCXT Pro et les garanties officielles des flux avant conclusion.

### 3.3 Spot Overview — observation et limites

Kraken et MEXC interrogés en REST parallèle : 1338/1517 instruments listés et BBO déclarés valides respectivement, 2777 lignes, 78 comparables au relevé. Receipt_skew_ms=215, aligned=true ; règle code : deux réceptions et fenêtre collecte <=5000 ms. Ce n'est pas la synchronisation des timestamps des événements exchange. MEXC closeTime utilisé comme source_time_ms quand présent ; Kraken date source à vérifier. Le code publie explicitement aggressor_flow=UNAVAILABLE_FROM_TICKERS ; conserver cette limite. Ne pas calculer CVD ou dominance agressive à partir de volumes 24 h ou de changements de carnet. Les écarts signés mid_diff_bp représentent des écarts entre venues, pas un rendement, ni un signal d'arbitrage exécutable. Vérifier identité de base/quote, marché spot/perp, actif exact, devises, taille de contrat et disponibilité avant toute comparaison.

## 4. Vision cible : collecte directe et vue live distinctes

Architecture proposée à contre-expertiser, non choix d'implémentation :

Exchanges publics (WebSocket lorsque adapté et supporté ; REST pour bootstrap, resynchronisation, catalogue, historique ou source sans flux admis) -> adaptateurs existants -> observations natives et normalisées avec provenance -> qualification par source/instrument/canal -> publication autoritative et éventuellement preuves brutes bornées -> Operator API -> lecteur partagé / transport UI -> Marché, bandeau global, supervision Système, consommateurs scientifiques autorisés.

« Direct live » signifie que l'observation vient d'une source exchange identifiée, non d'une simulation ou d'une ancienne archive présentée comme actuelle. Le navigateur ne doit pas ouvrir une connexion exchange indépendante pour chaque widget. Préférer collecte mutualisée côté infrastructure, respect des budgets et des limites des API. La diffusion à l'interface est un problème séparé : comparer GET compact et partagé, SSE pour diffusion unidirectionnelle, WebSocket interne si besoin démontré. Aucun nouveau transport imposé avant étude de charge, reconnexion, reprise de snapshot, sécurité, backpressure et compatibilité mobile. Une publication n'est pas une nouvelle transaction. Aucune interpolation d'un trou de collecte.

## 5. Inventaire des données à préparer

| Famille | Données minimales | Source actuelle / état | Cible de qualification |
|---|---|---|---|
| Identité instrument | venue, symbole natif, base, quote, spot/perp, actif/contrat, contractSize, tick/lot, statut | scanner/catalogues et load_markets | mapping vérifié, pas de collision de symboles |
| Transactions | ID, event time, prix, quantité, côté agresseur et provenance de classification | Kraken BTC spot WS, autres sources à inventorier | déduplication, continuité, unités et côté natif/inféré explicites |
| BBO/carnet | bid/ask, quantités, profondeur, snapshot/delta, séquence/checksum si fourni | perp WS et Kraken capture ; spot REST BBO | intégrité selon protocole, reset/resync, profondeur réellement couverte |
| Prix/écarts | last, mid si BBO valide, spread et écart inter-venue | perp depth et spot-overview | comparaison seulement sur instruments et temporalité compatibles |
| Flux agressif | volume buy/sell, delta, CVD, dominance sur fenêtre fermée | nécessite transactions classées, pas tickers | exactitude des fenêtres, exclusions, preuve des entrées |
| Bougies | OHLCV, intervalle, ouverture/fermeture, complet/provisoire, provenance | lecteurs historiques existants ; indicators absent | bougies closes distinctes de bougie en cours, trous et provenance, pas d'activation implicite |
| Liquidité passive | profondeur bid/ask par distance de prix, spread, quantité ou notionnel défini | perp depth buy/sell autour du mid | unités et profondeur vérifiées, pas assimilation au flux agressif |
| Contexte perpétuel | funding, open interest, liquidations si source admissible | non inventoriés ici | backlog, uniquement si objectif et API officiels confirmés ; pas de valeurs simulées |
| Couverture et santé | état connecté, données reçues, fraîcheur, intégrité, statut natif, raison | partiel ; B-01 candidat | un état par source/instrument/canal, preuves publiées vers Système |
| Historique | événements scellés, fenêtres clôturées et limites | MEO publications/market-states, archives PAPER distinctes | disponibilité au moment de la décision, rejeu sans futur, rétention et provenance |

Ordre proposé : identité/temporalité, transactions et carnets réellement disponibles, comparabilité des unités, flux dérivés et interface. Ne pas introduire de nouvelles familles d'indicateurs simplement pour remplir la page.

## 6. Contrat temporel et qualité

Etudier une enveloppe versionnée, non schéma validé : source_id/venue, instrument natif et canonique, market_type, channel, nature (LIVE/REST_SNAPSHOT/HISTORICAL/SYNTHETIC selon contrat), event_at nullable et sémantique, received_at UTC, horloge monotone interne, published_at, assessed_at, version, sequence/book_ref/checksum si disponible, statut natif, fraîcheur, intégrité, couverture, reason_code, limite de preuve. Distinguer event time exchange et réception locale, âge de publication et âge par ligne, fermeture de fenêtre et moment où elle devient accessible au consommateur. Source sans timestamp = réception seule, jamais timestamp fabriqué ; respecter B-01. Gérer horloge future, reset, ordre inverse, répétition de source, changement de session, heartbeat sans données et périodes naturellement sans trade. Les seuils sont spécifiques au canal et au contrat validé ; ne pas propager 2 s de B-01 à tous les flux.

Séparer quatre dimensions : politique attendue (activé/désactivé/non couvert), état transport, fraîcheur, intégrité. Une venue désactivée n'est pas une panne ; un WS connecté peut être périmé ; un carnet frais peut être invalide. Comparer uniquement observations admissibles et rendre visibles exclusions et dénominateur. Ne pas masquer une source derrière un agrégat. Pour chaque consommateur, fournir provenance et limites, ne pas modifier le moteur PAPER pour consommer automatiquement un nouveau contrat.

## 7. Lots de recherche proposés pour la reprise (à rapprocher de la roadmap MKT existante)

A. Inventaire : matrice complète producteur -> transport -> publication -> route -> lecteur -> widget -> consommateur ; HEAD/runtimes/versions, protections et dépendances. Identifier ce qui est réel, historique, non configuré, simulé. Relire mandats MKT et B-01 avant nouvelle correction.
B. Identité, horloges et qualification : unifier conventions temporelles sans perdre données natives ; vérifier B-01, tests différentiel et absence de faux frais, politique Binance/Bitfinex inactive par défaut et mapping des actifs. Coordonner SYS-05/06. Pas de fusion #693 automatique.
C. Collecte : étudier continuité WS existante, resync, trous, séquences, checksum, reconnect backoff/rate limit, catalogue REST. Vérifier documentation officielle de chaque venue à la date du travail (canaux, formats, limites, unités, droits). Comparer adaptation des collecteurs existants à éventuel remplacement ; pas de nouveau collecteur permanent sans preuve du besoin.
D. Données de recherche : normalisation des quantités, distinction flux agressif/passif, alignement inter-venue, fenêtres clôturées, vérification des preuves et disponibilité MKT-01B. Rejeu isolé à la version exacte ; aucune décision forcée.
E. Distribution live : mesure des latences source/réception/publication/service/rendu avec limites des horloges, débit et coût du JSON ; comparer lecteur partagé GET compact, SSE ou WS interne, reprise, cache et expiration. Préserver budget de Système, mutualiser bandeau/Marché seulement si contrats compatibles.
F. Interface finale : choisir les informations principales après certification des données ; provenance par instrument et venue, état live/retard/inconnu, couverture, détails à la demande. Navigation et bandeau selon #696. Les maquettes ne sont pas des preuves live.
G. Qualification et admission : tests isolés, rejeu déterministe, injection de défauts, revue indépendante, compatibilité, budget, preuve sur téléphone, plan de rollback ; fusion et déploiement uniquement sur GO distinct.

## 8. Critères d'acceptation proposés

- Chaque valeur visible est reliée à une observation réelle avec instrument, venue, type de marché, canal, date, nature, unité, statut et limite connus ; l'absence est explicite.
- Déconnexion, timestamp absent/futur, message hors ordre/dupliqué, trou de séquence, checksum invalide, carnet croisé, profondeur insuffisante, venue désactivée, source ancienne, heartbeat seul, fenêtre ouverte ou erreur réseau : aucun faux LIVE/FRESH/VERIFIED. Ne pas injecter ces défauts en production.
- Rejouer les mêmes entrées sur un moteur déterministe produit mêmes résultats pour un référentiel temporel fixé. Protéger preuve brute et scellés, ne pas faire passer données historiques pour direct.
- Affichage d'un actif : sources attendues, reçues, admissibles, exclues et cause, sans confondre quantités passives et volumes agressifs. Aucune moyenne/médiane de lignes non comparables ou périmées.
- Mesurer p50/p95/p99 et trous de continuité par canal lorsque les horloges et échantillons le permettent, charge CPU/RAM/IO/disque et réseau, budget de collecte et UI. Seuils à choisir après baseline ; aucune garantie temps réel absolu.
- Lecteurs partagés, arrêt des flux UI inutiles en arrière-plan, reprise correcte, interface mobile et desktop, pas de doublon ticker. Aucune requête exchange par widget. Pas de commande mutante via API de lecture.
- MKT-01B : certifier disponibilité au moment du calcul, pas seulement après archivage. Préserver la séparation des autorités MKT, Système, PAPER et recherche. Pas de requalification de stratégie ni modification du ledger hors mandat.
- Fournir SHA testé, contrats exacts, preuves, limites, tests bruts et comparaison état déployé. Ne pas assimiler tests simulés à disponibilité exchange réelle.

## 9. Prochaine tâche concrète

Audit détaillé des canaux du domaine Marché à partir de la présente base : pour chaque carte/section, retrouver le lecteur exact et son producteur ; distinguer source native WS/REST, cadence de publication, fréquence UI, timestamps, preuves, fraîcheur, unité et propriétaire. Vérifier particulièrement le passage REST -> observations directes pour les données spot qui requièrent une cadence live, sans promesse de flux disponible pour une venue non étudiée. Produire une matrice de données à valider avant développement. Les six venues actives par défaut envisagées sont une politique utilisateur, non garantie de couverture ; étendre multi-actifs progressivement selon ressources et catalogue.

**Verdict de cette PR :** base de recherche initiale constituée, trois transports/natures déjà identifiés, conflits de contrat et dépendances consignés. Aucun nouveau code, aucune collecte externe lancée, aucune modification du VPS, aucun choix définitif de transport UI. Les travaux B-01/MKT-01B restent distincts et doivent être repris au HEAD exact. La prochaine étape est l'audit approfondi, pas une reconstruction.
