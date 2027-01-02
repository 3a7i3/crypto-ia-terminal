# Marché — inventaire des données, producteurs et consommateurs

**15 décembre 2026 UTC · PR #697 · étape A du dossier MARKET_LIVE_RESEARCH_HANDOFF_2026-12-15.md.**
Audit de recherche en lecture seule. Aucune modification de production, aucune collecte externe ajoutée, aucun test de panne. Inventaire exhaustif des familles et des principales routes effectivement identifiées dans le périmètre Marché, pas certification exhaustive de toutes les API des exchanges ni de tous les consommateurs historiques. Données chiffrées ponctuelles, non valeurs à coder en dur.

## 1. Décision utilisateur : politique temporaire des exchanges

Mathieu confirme Binance et Bitfinex temporairement inactifs. Politique cible à appliquer dans une future mission validée : conserver adaptateurs, métadonnées et historique, ne pas ouvrir de connexion active ni compter ces venues dans les agrégations/couverture des carnets perpétuels par défaut ; les afficher explicitement « temporairement inactif » si inventaire complet visible. Distinction policy=DISABLED_TEMPORARILY et état natif du dernier contrôle (ancien, non garanti). Ne pas effacer les erreurs historiques. Réactivation seulement sur GO et qualification, aucun contournement d'accès. La configuration actuellement installée sollicite encore les huit venues. Aucune désactivation effective n'a été réalisée par ce dossier.

Cible initiale : OKX, Bitget, Gate, KuCoin Futures, HTX, MEXC ; 5 actifs BTC ETH SOL DOGE SUI, 30 couples configurables sous réserve d'identité et disponibilité instrument. Kraken Spot conserve son rôle distinct (capture BTC et comparaison REST avec MEXC). Ne pas réduire les univers scanner/spot à ces 30 couples. Ne pas réutiliser le dénominateur fixe /8 du frontend après modification de politique ; publier liste attendue/admissible/exclue et motifs. Distinguer une venue volontairement inactive d'une panne, et un instrument absent d'une venue déconnectée.

## 2. Sources examinées et limites

Référence code GitHub main/base de #697 : 823c6a05a604c421179e41dd62b834d351c9ee64. Fichiers inspectés : frontend/src/views/MarketView.tsx, MeoTerminalView.tsx, AssetMarket.tsx, useDepth.ts, MeoSpotOverview.tsx, MeoFlowCard.tsx, MeoObserverBoard.tsx, MeoIndicators.tsx ; frontend/src/lib/meoSpot.ts, meoLive.ts, meoFeedClient.ts, meoIndicators.ts, depthAge.ts, scannerUniverseClient.ts. Inspection du code de la release Overview exécutée sur VPS et du collecteur perp lors de l'audit précédent. GET locaux le 15/12 à 21:53:44 UTC : meo/live, meo/perp-depth?contract=3, meo/spot-overview, meo/market-states, scanner-universe, complétés par un GET scanner. Les données viennent des publications réelles de production ; pas de connexion supplémentaire aux exchanges. Le code main inspecté n'est pas une preuve du bundle installé. #693 B-01 (5f5422f72e7e19c77aa038fd83bffd8a67c5789b) et #695 SYS-04 (cd10206082d12d56ea794ceee88296e19593efc1) restent à réconcilier, non fusionnées au dernier contrôle. Voir dossier principal de #697 pour transports, routes historiques et erreurs 503. Aucun test automatique ni navigateur exécuté. API externes et sémantique native de chaque venue restent à vérifier sur documentation officielle dans le lot collecte. Ne pas publier données brutes ou secrets.

## 3. Inventaire natif et dérivé — Kraken BTC spot

Source : Kraken WS v2 trade BTC/USDT ; capture MEO BTC bornée ; tap MEO Live suit la capture et publie environ 1 s. Le carnet Kraken associé est capturé séparément selon code existant, depth 10, validation CRC32 et raison si preuve manquante. Référence de capture et continuité à vérifier à chaque session. /meo/live cat.meo.live-trades/0.2, HTTP 200, LIVE_RAW/LIVE/RECEIVING au relevé : generated_at 21:53:44.325, last_frame_at 21:53:44.060, 500 trades, 30 minutes, 188 buy/312 sell dans les 500 derniers enregistrements ; ce sont des comptes, pas des volumes ni une dominance de marché. Les 500 et 30 sont les plafonds du client, pas une preuve d'exhaustivité du flux. Valeurs décimales exactes conservées en chaînes.

| Famille | Champs réellement publiés | Nature / limite |
|---|---|---|
| Trade | trade_id, price, qty, side, time, received_at, snapshot | événement natif projeté ; côté buy/sell/UNKNOWN et snapshot distingués ; sémantique agresseur et déduplication à vérifier |
| Minute | minute, open, high, low, close, trades, buy_qty, sell_qty, unknown_side_qty, partial | agrégat calculé ; fenêtre partielle distincte de clôture ; volume inconnu non réattribué |
| A01 Structure | open, high, low, last, reason | valeurs directes calculées par tap sur observations |
| A02 Flux | buy_qty, sell_qty, delta, reason | flux de transactions, pas liquidité du carnet |
| A03 Liquidité | bid, ask, mid, spread_bps, bid_depth, ask_depth, depth_imbalance, weighted_mid, reason | carnet depth 10 ; preuve CRC et état nécessaires |
| A04 Activité | trades_minute, trades_5m, minutes_5m, reason | compte et couverture de fenêtre |
| A05 Volatilité | returns_1m, realized_variance, reason | calcul de rendement/variance, pas prix natif |
| A06 Qualité | trades_state, trades_reason, book_state, book_reason, checksum_ok, checksum_mismatch, book_snapshots, refused_frames, reason | compteurs de qualité, pas un verdict universel |
| Enveloppe | venue, instrument_id, market_type, evidence_kind, nature, slice_id, generated_at, last_frame_at, state, state_since, state_reason, counts | provenance et temps ; réception seule ne garantit pas intégrité |

Les six objets observers ont reason=null au relevé, ce qui ne certifie pas chaque valeur. A07 /meo/publications historique : rang des fenêtres de flux BTC, pas signal ; le journal est distinct du live. Feed cat.meo.publication-feed/0.1, historique scellé, environ 15 min par tranche, rétention selon contrat existant. Le client accepte aussi SYNTHETIC : ne jamais étiqueter comme live réel sans evidence_kind. Le composant MeoObserverBoard affiche un badge LIVE brut non certifié sans vérifier lui-même nature/âge ; audit de ce chemin et des interruptions nécessaire avant modification. Le composant MeoLiveTape reste archivé, pas réactivation implicite.

## 4. Inventaire des carnets perpétuels réellement publiés

Producteur cat-meo-perp-depth, CCXT Pro watch_order_book, publication ~1 s. /meo/perp-depth?contract=3 renvoie HTTP 200 mais seulement published_ms et assets dans production. Champs des lignes : status, bid, ask, spread_bp, buy, sell, exchange_ms, received_ms. Aucune séquence, checksum, book_ref, bande étendue, transaction ni flow dans cette réponse réelle. 35/40 ok au relevé, 5 Binance ExchangeNotAvailable ; Bitfinex 5 ok mais aucun timestamp exchange ; les six venues maintenues ont 5 ok et 5 timestamps chacune. Aucun buy/sell null dans les 35 lignes ok de cet instant. Cela ne certifie pas les 30 couples cibles. Ne pas confondre status natif ok et FRESH/VERIFIED.

| Champ | Définition producteur | Limite |
|---|---|---|
| bid/ask | meilleurs prix du carnet | validation bid>0 et ask>bid, autres garanties à inspecter |
| mid | (bid+ask)/2 | dérivé, non dernier trade |
| spread_bp | (ask-bid)/mid ×10000 | dérivé |
| buy/sell | somme quantités × contractSize dans bande locale mid +/-5 pb | liquidité passive ; unité base à démontrer par venue ; null si profondeur insuffisante |
| exchange_ms | timestamp fourni par adaptateur | peut manquer, sémantique native à vérifier |
| received_ms | heure UTC de traitement du carnet | pas latence réseau |
| published_ms | heure de réécriture globale | ne rafraîchit pas les observations individuelles |

Frontend main useDepth demande perp-depth/3 avec served_ms, freshness, remaining_ms, time_basis=exchange, book_ref pour admettre les prix. La production ne fournit pas cette enveloppe. Ne pas rétrograder les gardes frontend pour faire apparaître des valeurs. B-01 #693 est candidat à qualifier ; examiner divergence exacte entre sa réponse (assessed_ms dans dossier B01, champs et schéma à vérifier dans diff) et main qui attend served_ms/book_ref. La compatibilité doit être démontrée, pas présumée.

## 5. Inventaire spot multi-exchange

Producteur Overview REST parallèle Kraken Ticker et MEXC ticker/24hr, catalogue REST, cadence ~1 min, meo-spot-overview/1. Relevé : 2777 lignes, 78 comparables déclarées, 1338 observations Kraken, 1517 MEXC, 73 ms d'écart de réception, aligned=true. 0/1338 Kraken ont source_time_ms ; 1517/1517 MEXC ont source_time_ms (closeTime, timestamp de fermeture du ticker 24 h, pas automatiquement l'heure du BBO ou de la dernière transaction). Donc aucun alignement événementiel commun démontré ; uniquement réception alignée selon la règle producteur (deux sources dans <=5000 ms). aggressor_flow=UNAVAILABLE_FROM_TICKERS.

| Donnée | Champs | Nature/méthode |
|---|---|---|
| Identité | pair, books par venue | catalogue normalisé XBT->BTC, XDG->DOGE ; vérifier identité économique, jamais fusionner devises |
| Prix | books [bid,ask], observations.last | snapshot REST, pas transactions individuelles |
| Volume base 24h | volume_base_24h | volume glissant source |
| Volume quote 24h | volume_quote_24h, volume_quote_method | Kraken BASE_VOLUME_X_VWAP_24H ; MEXC VENUE_QUOTE_VOLUME_24H ; méthodes à préserver |
| Amplitude | range_pct_24h = (high/low-1)*100 | pas rendement directionnel |
| Spread | spread_bp = 20000*(ask-bid)/(ask+bid) | calcul |
| Quantités | bbo_qty [bid,ask] | unités base annoncées par code, vérifier contrat natif |
| Ecart brut | gap_bp = max(MEXC bid/Kraken ask-1, Kraken bid/MEXC ask-1)*10000 | avant frais, latence, profondeur et exécution, pas profit garanti |
| Direction | direction | sens du meilleur écart brut, non signal de prix |
| Ecart des mid | mid_diff_bp=(mid MEXC/mid Kraken-1)*10000 | signé ; distinct de gap_bp |
| Persistance | streak | nombre de relevés positifs successifs même direction, pas durée continue garantie |
| Quantité/notionnel | top_qty_base = min(q des deux jambes), top_notional_quote = qty × prix achat | au meilleur prix affiché, pas exécution certifiée |
| Couverture | missing, coverage, source_errors, receipt_by_venue, receipt_skew_ms, aligned, started_ms, received_ms | nature réception, pas heure exchange garantie |
| Résumé | comparable, mexc_above, mexc_above_pct, median_mid_diff_bp, p90_abs_mid_diff_bp, positive_gaps, persistent_gaps, identity_checks, by_quote | comparaisons producteur ; ne pas mêler cotations |

Historique spot /meo/spot-history?pair= : meo-spot-history/1, points [received_ms,gap_bp,direction], fenêtre code 24 h, historique d'écarts, pas bougies ni historique de trades. /meo/market-states : meo-market-states/1 HISTORICAL, 12 entrées toutes verified=true par API au relevé, bucket_start_ms/file/sha256/verified/state/comparable/flow_summary. Etats scellés toutes les 5 min ; distinction bucket, réception, publication, disponibilité consommateur (MKT-01B). SHA valide = intégrité relative aux octets référencés, pas certification scientifique générale. Le classement de flux spot A07/flow_summary correspond à variation du volume 24h glissant, pas achats agressifs ni CVD.

## 6. Scanner Universe : identité, pas flux de prix

scanner-universe/1.1.0, GET 200, statut VERIFIED_EMPTY, 539 assets, 0 pairs strictes, 54 exclusions dans la liste publiée, 0 blocking_sources, quatre sources COMPLETE : MEXC_SPOT, MEXC_PERPETUAL, KRAKEN_SPOT, KRAKEN_PERPETUAL. Règle publiée : intersection stricte des quatre marchés sur BASE/QUOTE ; assets groupés par BASE avec >=1 spot et >=1 perpétuel, quotes listées et jamais assimilées. Donc VERIFIED_EMPTY ne signifie ni catalogue vide ni collecte en panne. Inventaire des instruments et admissibilité sont distincts ; les 539 assets ne sont pas 539 connexions WS, ni 539 paires inter-exchange admises. Cadence producteur 15 min, borne 35 min selon contrat existant. Extension du catalogue aux venues perpétuelles cibles à étudier, pas changement automatique de la règle stricte.

## 7. Indicateurs et données encore indisponibles

/meo/indicators meo-indicators-view/1 HTTP 503 INDICATORS_MISSING au relevé précédent, service failed/timer disabled. Code MeoIndicators lit à l'ouverture du détail et changement asset/timeframe/group, pas de polling périodique interne. Timeframes 5m/15m/1h/4h/1d, groupes all/perp/spot. Le contrat contient catégories, valeurs par venue, consensus, dispersion, méthodes et raisons NOT_AVAILABLE, notamment RSI/ADX/MACD/EMA/ATR/VWAP, volume relatif, delta, funding et OI ; présence dans le code ne prouve pas disponibilité. Ne pas réactiver tout ce catalogue ni imposer ces indicateurs : priorité utilisateur order flow et données natives. Inventorier sources OHLCV et preuve de fenêtres avant sélection. Funding/OI/liquidations restent non vérifiés en production. CVD, dominance multi-venue et flux de trades perp ne sont pas publiés par le collecteur observé. Ne pas synthétiser ces valeurs depuis carnets ou volumes glissants.

## 8. Carte exacte des lecteurs frontend et défauts de cohérence

MarketView monte MeoTerminalRoute ; RadarPanel/SignalsDemo/Scanner historique conservés dans code mais retirés de la navigation Marché principale. RETIRED_MARKET_SLUGS radar/lmi/meo/venues/flow redirigés vers Terminal. Ne pas remettre les démos dans le live. Le Terminal affiche AssetMarket, puis details « Univers spot · Kraken et MEXC & rapports BTC ». Le HTML details fermé masque le contenu mais ne démonte pas ses enfants : les effets continuent. Inventaire au main exact, non mesure navigateur.

| Section | Composant/route (préfixe /api/operator/v1) | Cadence UI | Publication / état |
|---|---|---|---|
| Actif, vue globale | AssetMarket/useDepth, meo/perp-depth?contract=3 | 1 s après réponse, timeout 4s | producteur 1s ; contrat installé incompatible |
| Profondeur | même lecteur, champs bands / buy/sell | partagé dans AssetMarket | seul ±5 pb disponible ; autres bandes non publiées |
| Flux | même lecteur, flow.buy/sell/count/end | partagé | flow absent dans payload ; UI doit dire non reçu |
| Historique actif | mémoire navigateur 300 frames max | chaque frame admise | session locale, pas registre durable ; comparaison seulement mêmes venues et trous <=3s dans variation |
| Indicateurs | MeoIndicators, meo/indicators?asset/timeframe/group | ouverture/changement | 503 ; pas de reactivation automatique |
| Overview / heatmap / shortlist / univers | MeoSpotOverview, meo/spot-overview | 15s | REST 60s, heatmap amplitude 24h non directionnelle |
| Etats scellés | MarketStatePanel, meo/market-states | max(4*15s,60s) si monté | historique 5min |
| Détail paire | GapHistory, meo/spot-history?pair= | au choix paire (cadence à vérifier intégralement) | historique écarts |
| Flux inhabituel | MeoFlowCard, meo/publications + meo/market-states | 60s | historique BTC/rangs volume spot, pas signal |
| Rapports BTC | MeoTerminalRoute/fetchMeoFeed, meo/publications | 60s | historique |
| Observateurs A01-A06 | MeoTerminalRoute/fetchMeoLive, meo/live | 2s, skip si document.hidden | tap 1s |
| Bandeau global | GapTickerBar, meo/spot-overview | 15s indépendant | duplication potentielle avec overview, #696 |
| Synthèse Système | chain-health, depth, scanner, indicators | 60/120/300/120s | voir #696 ; ne pas dupliquer les contrats |

Risques identifiés par lecture, non reproduits : archive fermée mais montée => appels spot/rapports/observateurs/flow continuent ; feed et states ont des lecteurs indépendants (MeoFlowCard + autres vues) ; useDepth charge tous actifs même si sélection d'un actif ; fixed /8 et liste des huit venues dans AssetMarket ; UI propose plages ±0,05/0,25/1/2,5/5/10 % alors que production ne publie que 0,05 % ; affichage Flux attend 60s et 100 trades max/source, aucun flow dans payload ; âge UI et politique de fraîcheur à réconcilier (B-01). Corriger uniquement dans périmètre validé, conserver preuves et accès archives. Mesurer réseau navigateur avant/après, pas de simple suppression de contenu.

## 9. Priorité des familles à valider avant interface

P1 obligatoire : identité instrument/source, BBO/last distingués, timestamps et nature, état par canal, politique venue, quantité/unité, validation de provenance et couverture. P2 : trades réels et côté, delta/volume/dominance sur fenêtres closes, carnet et profondeur réellement connue, comparabilité inter-venue. P3 : bougies historiques et agrégats, reprise MKT-01B, historique des écarts et preuves, diffusion mutualisée. P4 backlog : funding/OI/liquidations et extensions multi-actifs/venues après preuve du besoin, disponibilité et budget. Ne pas lancer plusieurs nouveaux collecteurs en parallèle.

Prochaine étape de recherche : temporalité et qualification. Comparer chaque horodatage natif, réception, publication, service, disponibilité et expiration ; démontrer qu'une republication ne rafraîchit pas les lignes ; relire #693 au HEAD exact, tester cas missing/future/stale/out-of-order/heartbeat/snapshot/resync et identité. Définir politique de deux venues inactives et dénominateur actif avant implémentation, sans la confondre avec preuve scientifique. Puis seulement étude des API officielles et collecte directe pour combler les manques. Les tableaux constituent un inventaire de ce qui est connu dans la chaîne actuelle, pas un choix de contrat définitif ni GO de développement.

**Verdict :** inventaire détaillé des données et des principaux lecteurs réalisé ; sources officielles externes, unités par venue, continuité complète, source OHLCV et certains consommateurs historiques restent à qualifier. Aucun changement production, aucune fusion, aucun test nouveau. Les valeurs de production ne doivent pas être intégrées comme constantes de maquette.
