# SYS-04 → SYS-08 — Dossier de recherche et passation à Claude

**Date : 2026-12-15 UTC · statut : document de recherche, non normatif, à contre-expertiser.**
**Mandat de Mathieu :** documenter les découvertes des audits et préparer les missions existantes. Aucune implémentation, fusion, installation ou modification de production n'est autorisée par ce dossier.

## 0. Reprise rapide

- SYS-01 Inventaire : validé selon la feuille de route de Mathieu.
- SYS-02 Architecture : validé selon la feuille de route.
- SYS-03 Maquettes et règles : validé sous réserves.
- SYS-04 Nouvelle interface fonctionnelle : PR [#695](https://github.com/3a7i3/crypto-ia-terminal/pull/695), ouverte en brouillon et non fusionnée lors du dernier contrôle ; HEAD `cd10206082d12d56ea794ceee88296e19593efc1`, base déclarée `823c6a05a604c421179e41dd62b834d351c9ee64`.
- SYS-05 Fiabilisation API : audit exploratoire effectué, propositions à étudier ; aucun correctif.
- SYS-06 Surveillance réelle des services et minuteries : observations initiales collectées ; audit ciblé à poursuivre.
- SYS-07 Mémoire des incidents : cas d'étude préparé, architecture non arrêtée.
- SYS-08 CPU, saturation, mémoire, redémarrages : premier relevé et causes de redémarrages collectés ; mesures longitudinales non réalisées.

Ordre de travail : conserver les branches de Claude ; relire les mandats et les PR existantes avant tout développement. La description de #695 signale un SYS-06 séparé ; une recherche par titre n'a pas retrouvé sa PR, ce qui ne prouve pas son absence. Ne pas dupliquer les travaux. Les frontières ci-dessous ne modifient pas la roadmap validée.

## 1. Provenance, sécurité et limites

Sources distinctes :
1. VPS : observations directes en lecture seule, le 15 décembre vers 20:48–20:50 UTC (systemd, fichiers de publication, journaux, horloge, ressources) puis vers 20:58–21:00 UTC (code déployé et GET locaux).
2. GitHub : métadonnées et description de #695 au HEAD indiqué, non reproduction indépendante de sa CI.
3. MKT-01B : analyse de l'extrait réel généré par le script de Claude à 20:55:44 UTC, sans sudo, vérification gzip et SHA-256 interne, comptages et comparaison source/archive. Le banc synthétique de Claude est rapporté, pas rejoué ici.

Les observations sont datées, pas des états actuels garantis. Code lu ≠ défaut reproduit ; statut HTTP ≠ intégrité scientifique ; présence d'un service ≠ preuve de disponibilité des données. Les tests à venir sont des propositions, aucun résultat n'est revendiqué.

Le dépôt étant public, ce dossier ne contient ni IP, compte système, chemins privés absolus, secrets, environnement complet, archives de marché ni journaux bruts. Les preuves détaillées restent côté opérateur. Ne pas publier les archives MKT. Aucun test de panne n'a été injecté sur le VPS. Aucun service, timer, stratégie, configuration ou fichier de production n'a été modifié par les audits. L'extraction MKT a seulement écrit des fichiers temporaires privés.

Le MCP CAT a renvoyé 429 durant le premier audit ; les observations ont donc été réalisées directement sur le VPS. L'inventaire de taille de certains répertoires a expiré (timeout 6 s), il n'est pas exhaustif. La compatibilité du HEAD GitHub, du frontend déployé et du backend doit être recontrôlée avant intégration.

## 2. SYS-04 — état et limites héritées

Selon la PR #695 :
- Frontend seul ; contrat `cat.operator.chain-health/1` inchangé. Aucun changement backend, MEO, MDL, PAPER, Wallet, Risk.
- Lecteur passif partagé, pause onglet caché, rejet des réponses annulées/hors ordre, erreurs typées, horloge monotone.
- Modèle commun Accueil/Système : inventaire attendu de 14 composants ; absence = Non couvert, doublon = Donnée invalide, état inconnu = Inconnu. Deux dimensions fonctionnement et intégrité scientifique.
- Supervision perdue après 130 s sans lecture valide ; horodatage futur de plus de 60 s invalidé côté écran (seuil v1 rapporté, non décision nouvelle).
- Placard monté à l'ouverture seulement. Le bouton de nouvelle lecture n'agit pas sur les services.
- Résultats déclarés au HEAD : 95 fichiers de tests, 1326 réussis, 58 ignorés, 0 échec ; 73 tests SystemHealth ; 17/17 mutants faux sain détectés ; build, runtime 33/33 et contrôles annoncés PASS. Non reproduits indépendamment.
- Budget déclaré : <=3,5 GET/min sur Système, placard fermé (contre 17,1). Les captures reposent sur API simulée.
- Limites reconnues : archive/fabrique/timers non couverts par le contrat actuel ; « Normal » inatteignable. Ruban 10 s relu toutes les 60 s, carnets ~2 s relus toutes les 120 s : observations expirées la plupart du temps ; ne pas assimiler à une panne. DOWN classé via détail textuel. Dépendance du Pilote non vérifiée en ligne.
- #695 demande `/meo/perp-depth?contract=3` et prévoit trois VM : à confronter au backend effectivement déployé (voir SYS-05).

Critères de reprise : refaire une revue indépendante de la PR au HEAD exact, distinguer fixtures et runtime, vérifier concordance Accueil/Système et absence de faux sain. Pas de fusion automatique.

## 3. SYS-05 — audit des contrats API

### 3.1 Relevé HTTP local

Base de routes : `/api/operator/v1/`. Mesures ponctuelles à ~20:59 UTC, pas un benchmark ni un SLO. Les dix réponses avaient Cache-Control: no-store. Neuf 200, une 503.

| Route | HTTP | Octets | Latence locale ms | Constat |
|---|---:|---:|---:|---|
| chain-health | 200 | 1389 | 98 | cat.operator.chain-health/1, sept maillons |
| hosts | 200 | 567 | 6 | cat.operator.host-capacities/1 ; une VM FRESH |
| meo/live | 200 | 91893 | 12 | cat.meo.live-trades/0.2, LIVE, INTERRUPTED/SLICE_SEALED à ce relevé |
| meo/perp-depth | 200 | 6326 | 2 | publication brute, pas de champ schema |
| meo/perp-depth?contract=3 | 200 | 6326 | 2 | même structure ; paramètre non traité dans le code installé |
| scanner-universe | 200 | 317947 | 38 | scanner-universe/1.1.0 ; VERIFIED_EMPTY au second relevé |
| meo/indicators?asset=BTC&timeframe=1h | 503 | 35 | 8 | INDICATORS_MISSING |
| meo/spot-overview | 200 | 977159 | 42 | meo-spot-overview/1 |
| meo/market-states | 200 | 28907 | 41 | HISTORICAL ; 12/12 empreintes vérifiées au second relevé |
| pilote/state | 200 | 29497 | 10 | pilote-state/1 ; MEO UNKNOWN |

Le schéma OpenAPI public est désactivé dans le code déployé. Le premier essai sur des routes sans le bon préfixe avait rendu 404 ; ce n'était pas une panne. Le relevé ne couvre pas toutes les routes de l'application.

Références de versions observées (références de répertoires lorsque non attestées par manifeste) : API 7b5a56e5424a ; frontend manifeste a213ad193a18 ; MEO BTC/Live 4b8e05eb6c40 ; Overview b0076144b5f4 ; Indicators 326d16568928 ; Scanner 107f084aae23. Ne pas assimiler ces références au HEAD main.

### 3.2 Registre des risques et constats

F = confirmé par réponse ou observation de production ; C = risque déduit du code déployé, à reproduire en isolation. La numérotation R01–R08 correspond à notre audit SYS-05.

| ID | Nature | Relevé / risque | Localisation |
|---|---|---|---|
| R01 | F+C | À 20:59:07, meo_states OK, observed_at 21:00:00, age_s=0. Fin théorique de tranche utilisée comme observation, âge négatif borné à zéro. | chain_health_reader.py: states_link, _link, _by_age |
| R02 | C | Le GET perp-depth ne valide ni JSON ni fraîcheur : un ancien fichier ou contenu invalide pourrait recevoir 200. | app.py:get_perp_depth |
| R03 | C | Le lecteur Live accepte LIVE et SYNTHETIC ; la synthèse RECEIVING => OK ne distingue pas explicitement la nature de preuve. Horodatage futur non refusé par le seul test d'âge >10 s. | meo_live_reader.py; chain_health_reader.py |
| R04 | F+C | Indicateurs manquants (503) ; si une publication ancienne existe, le lecteur projette as_of sans garde de fraîcheur explicite. | meo_indicators_reader.py:read/project |
| R05 | C | v1 expose un texte detail plutôt qu'un code de cause structuré ; interprétation UI fragile. | chain_health_reader.py; PR #695 |
| R06 | F+C | contract=3 et route sans paramètre donnent même structure ; le handler installé n'accepte pas ce paramètre. Compatibilité HEAD/production à vérifier, pas une preuve de bug dans le HEAD. | app.py:get_perp_depth |
| R07 | F | /hosts ne liste qu'une VM configurée et FRESH ; #695 annonce trois VM via fixtures/contrat. Une VM visible n'est pas une preuve de couverture des VM attendues. | host_capacity_reader.py:configured/read_hosts |
| R08 | F+C | /market-states vérifie les empreintes des 12 derniers états, mais chain-health se fonde sur l'index et sa date sans revérifier chaque publication. | app.py:get_meo_market_states; chain_health_reader.py:states_link |

Autres observations : `pilote_tick=OK`, `pilote_state=OK`, detail « MEO UNKNOWN » dans la même réponse. Ces OK attestent la récence du passage/publication, pas la validité de sa dépendance scientifique. Ne pas remplacer automatiquement ces OK par DOWN : exposer les dimensions séparément. `meo_live=LATE` pendant SLICE_SEALED peut représenter une transition normale ; investiguer durée et récurrence avant qualification incident. `disks=OK` ne concerne que la couverture configurée. `scanner-universe=VERIFIED_EMPTY` est un état publié ; ne pas traduire automatiquement en panne ou affirmer que le catalogue est vide.

Carnets : cinq actifs BTC, ETH, SOL, DOGE, SUI ; 30/40 couples status ok, 5 TimeoutError Bitfinex, 5 ExchangeNotAvailable Binance. Publication âgée de 142 ms au deuxième relevé ; âges de réception BTC ~143–242 ms. Ces chiffres ne certifient pas la comparabilité des unités, la séquence ou la validité scientifique des carnets. Décision utilisateur antérieure : Bitfinex et Binance inactifs par défaut ; non appliquée au moment de l'audit. Le lot Marché est propriétaire de la correction.

### 3.3 Existant à préserver

Fichiers de référence dans `observability/operator_api/` : app.py, chain_health_reader.py, host_capacity_reader.py, meo_live_reader.py, meo_indicators_reader.py, scanner_universe_reader.py, bounded_file.py. Tests repérés : `tests/test_pilote_health.py`, `tests/meo_live/test_meo_live.py`, `tests/test_host_capacity.py`, tests API et cross-stack. Tests inspectés par noms, non exécutés.

- Spot overview : garde 0 <= age <= 90 000 ms, taille limitée.
- Live : JSON strict (doublons, constantes non finies), taille/structure, refus d'ancienneté >10 s, fichier régulier et garde de liens symboliques.
- Hosts : âge limite 900 s, futur >60 s refusé, alerte disque à 80 %, états MISSING/INVALID/STALE. Seuils existants, non recommandations globales.
- Chain-health : BTC OK <=20 min, LATE <=60 min ; overview 90 s/10 min ; states 10/30 min ; tick/state 75/135 min. Ces seuils décrivent le code actuel, doivent être justifiés par cadence et contrat.
- Pilote state : contrôle schema/nature PAPER/execution_authority false, ancien état servi avec written_ms. Préserver nature historique et ne pas recalculer la comptabilité.
- Scanner : cadence 900 000 ms, limite de fraîcheur 2 100 000 ms dans la réponse mesurée.
- Préserver les erreurs typées existantes, le GET-only, la limitation des tailles et l'absence d'accès exchange depuis l'API de supervision.

### 3.4 Questions et architecture à évaluer (non validées)

Réutiliser les lecteurs existants ; pas de nouveau collecteur, base ou service permanent par défaut. Couche de lecture sûre → validation des preuves → enveloppe de supervision versionnée → modèle commun SYS-04. Autorité de qualification marché = producteur Marché, autorité comptable = ledger PAPER, supervision = observation des preuves, pas recalcul de stratégie.

Étudier des champs distincts : identité/source/version, état opérationnel, intégrité scientifique, couverture, code de cause stable, preuve et limites, temps événement/réception/publication/observation/expiration. Une tranche a une borne de fenêtre distincte de sa publication réelle. Le serveur doit exposer ce qu'il sait, et UNKNOWN pour le reste. Une nouvelle réponse HTTP ne rajeunit pas une preuve. Distinguer erreur de transport, erreur du contrat, source absente, source inaccessible, retard, non configuré, désactivé intentionnellement (preuve nécessaire), défaillance du service et indisponibilité de la supervision. Ne pas faire passer une dernière valeur valide pour une valeur fraîche.

Étudier compatibilité additive v1 versus contrat v2 explicite ; définir stratégie de migration, rétrocompatibilité et rollback avant code. Ne pas inventer de données de SYS-06. Un endpoint compact de supervision peut réduire les octets transférés, mais ne garantit pas une source saine entre mesures. Préserver le budget SYS-04 <=3,5 GET/min comme référence déclarée, et mesurer charge CPU/latence/taille en isolation ; toute modification du budget doit être argumentée. Pas de polling des flux rapides à 2 s par défaut.

### 3.5 Proposition de séquence et preuves d'acceptation

| Sous-lot proposé | Résultat attendu |
|---|---|
| 05A | Inventaire HEAD exact + comparaison production + contrats SYS-04 et MKT |
| 05B | Temporalité, expiration et garde des dates futures, sans faux sain |
| 05C | Codes de cause structurés et états non ambigus |
| 05D | Validation/provenance/couverture et limites d'autorité explicites |
| 05E | Compatibilité Accueil/Système, anciennes routes et versions |
| 05F | Banc isolé, mutations faux sain, non-régression, budget et preuves |

Matrice à exécuter (non testée) : fichier absent, illisible, tronqué, trop gros, JSON doublon/non fini, schéma/type incompatible, date future, limites exactes d'expiration, donnée synthétique comme live, SHA incorrect, index valide mais fichier manquant, couverture partielle, composant absent/doublon, PAPER OK avec MEO UNKNOWN, HTTP 500/503, réponse hors ordre, désynchronisation horloge, ancien contrat, lecture simultanée pendant remplacement atomique. Cas de sécurité additionnels à vérifier en isolation : chemins non réguliers, erreurs de lecture bornées, pas de fuite d'exception/secret. Les mutations doivent viser précisément la production d'un faux OK. Aucune injection en production.

## 4. SYS-06 — surveillance réelle des services et minuteries

### 4.1 Inventaire direct au 15 décembre

Huit services applicatifs en exécution : Operator API/Web, cat-meo-btc, cat-meo-live, cat-meo-perp-depth, cat-or-live-api/collector/web. Un échec : cat-meo-indicators. Huit timers actifs : overview (1 min), scanner (15 min), tick PAPER (1 h), archive MEO (1 h), factory (quotidien 03:20 UTC), inventaire stockage et historique (1 min chacun), capacité hôte (5 min). Les oneshot inactifs entre exécutions ne sont pas en panne.

- cat-meo-indicators : timeout le 13 décembre, SIGTERM après 55 s ; timer désactivé. Aucune réactivation proposée ici.
- cat-or-live-collector : 1009 redémarrages cumulés ; journaux récents montrent BOUNDED_PILOT_COMPLETE (60 cycles, 15 min), sortie 0, Restart=always et délai 15 s ; préparation avant redémarrage d'environ 30 s. Ne pas compter 1009 crashs, ne pas supposer que tous ont la même cause sans historique complet.
- cat-meo-perp-depth : 14 redémarrages cumulés ; RuntimeMaxSec=6h et Restart=always, délai 20 s ; journaux du 15 décembre confirment arrêts imposés à 03:31, 09:31, 15:32 UTC et résultat timeout. Exception Bitfinex NoneType dans traitement CCXT du carnet relevée ; pas de causalité démontrée avec ces redémarrages forcés.
- Tick : 168/168 exécutions OK dans la fenêtre du fichier santé, 32 paires à la dernière exécution, mais MEO UNKNOWN. Factory : dernière exécution 03:20–03:47:13 UTC, succès système (27 min 13 s). L'archive a aussi réussi. Succès processus ≠ succès fonctionnel de la chaîne.
- Anciens timers agents/observateurs spécialisés désactivés ; unités encore installées. Ne pas réactiver. Les autres VM apparaissaient hors ligne via Desktop Commander, ce qui n'est pas une preuve de panne de leur OS.

### 4.2 Recherche suivante et critères proposés

Identifier pour chaque unité l'autorité et le contrat : long-running ou oneshot, enabled/disabled, active/substate, result/exit status, dernière et prochaine échéance, durée, démarrage attendu, retard, timeout, redémarrage et cause, preuve de publication. Distinguer timer armé, exécution effectivement réalisée, exécution fonctionnellement réussie et consommation effective. Examiner Persistent, AccuracySec, redémarrage de boot et échéances manquées. Étudier les droits minimaux de lecture (pas de sudo depuis l'API, pas d'autorité de contrôle), collecte locale bornée et données expirées.

Tests à préparer : oneshot entre deux échéances, timer volontairement désactivé, unité absente, échec dernière exécution, exécution trop longue/en cours, reboot avec rattrapage, timer actif sans publication, publication valide alors que dépendance absente, indisponibilité d'une VM, arrêt planifié versus crash. Critère : une défaillance réelle et une absence de preuve ne doivent pas produire la même conclusion ; un composant volontairement arrêté ne doit pas être déclaré en panne. Les paramètres et la liste finale d'unités doivent être validés dans SYS-06 existant.

## 5. Cas transversal MKT-01B — disponibilité temporelle

Ce cas relie SYS-05/06/07 sans déplacer la responsabilité de MKT. Extrait réel 20:55:44 UTC, 38 120 632 octets, gzip et manifeste interne OK, REFUS vide, Python production 3.11.17 contre 3.13.18 dans le banc synthétique déclaré ; 3841 lignes (3840 cas + ancre), 32 actifs x 20 échéances x 6 stratégies, 20 archives de bougies, 62 états candidats source/archive identiques par SHA-256, aucune divergence de contenu constatée. Les 3840 cas ont meo_status UNKNOWN ; les 640 cas S-ADV-1M = UNKNOWN/ABSTAIN. Historique extrait de l'epoch : 5215 UNKNOWN/ABSTAIN, 32 VERIFIED/NO_ENTRY, 1 VERIFIED/ENTER_SHORT, total 5248 évaluations S-ADV-1M (~99,37 % UNKNOWN). Pas de preuve de rentabilité ou d'amélioration du signal.

Exemple du 15 décembre :
- Écriture des états candidats source à 18:45:12, 18:50:12, 18:55:12 UTC.
- Tick démarre 19:02:03 UTC ; se termine 19:03:34 UTC.
- Copie vers archive à 19:07:00 UTC (horodatages et journaux concordants).
- Le script de production du tick consulte l'archive, pas la source directe.
- Fichiers identiques après copie ; hypothèse fortement étayée : indisponibilité temporelle au moment du calcul. Le rejeu complet sur données réelles est encore nécessaire pour certifier la causalité sur les 20 échéances.

Claude rapporte un banc synthétique : 3840/3840 décisions reproduites ; 640/640 S-ADV-1M ; deux sorties identiques ; aucun futur admis ; neuf épreuves injectées conformes à l'attendu du banc, mais F6 substitution silencieuse de double version est non conforme au mandat. Le journal synthétique est produit par le même code : circularité. A2/B/C indiscernables à disponibilité égale, aucune sélection effectuée. Les archives brutes ne sont pas incluses dans cette PR.

## 6. SYS-07 — mémoire des incidents (recherche à poursuivre)

Problème : corréler un changement de santé et ses effets sans journaliser inutilement chaque GET ou chaque seconde. Cas réels : MEO→PAPER UNKNOWN ; MEO Indicators timeout ; arrêts bornés OR ; limite runtime des carnets ; supervision indisponible. Distinguer observation, anomalie, incident, hypothèse causale, incident confirmé et résolution vérifiée. Une répétition du même incident n'est pas nécessairement un nouvel incident.

Étudier une fiche minimale : identifiant, composant/contrat, début constaté et dernière observation, état précédent/nouveau, cause structurée, impact/couverture, référence à preuve durable et empreinte si disponible, version, confiance/limites, clôture/récurrence. Ne jamais déduire une cause définitive à partir de la seule corrélation. Comparer journal append-only, registre existant et projection bornée ; ne pas choisir SQLite ou un format avant inventaire. Étudier rotation, rétention, droits, reprise après écriture interrompue, idempotence, horloge et budget disque ; ne pas copier intégralement les données de marché ni les secrets. Aucun nouveau agent requis.

Qualification proposée : événement dupliqué, récurrence, résolution puis rechute, preuve indisponible, reboot, date incohérente, troncature/écriture partielle, limites de rétention, incident prolongé, classement erreur transport vs source. Vérifier que le cas MKT est reconstructible sans réécriture des décisions historiques. SYS-07 dépend des causes fiables de SYS-05 et des observations réelles SYS-06. Architecture et budget non arrêtés.

## 7. SYS-08 — ressources, saturation, redémarrages

Relevé ponctuel : 2 vCPU, load average 0,60/0,71/0,78, mémoire système 15991 MiB dont 1526 used et 13961 available, pas de swap, disque ~67/97 GiB (69 %, ~31 GiB disponibles), uptime ~12 jours. Horloge UTC, NTP synchronisé au relevé. Pas de preuve de saturation actuelle ni future. Le seuil disque 80 % du lecteur hosts est existant, pas un seuil universel de sécurité.

Détails relevés : MemoryCurrent perp-depth ~422 Mo et OR collector ~132 Mo au moment de la lecture ; CPUUsageNSec est cumulatif, pas un pourcentage instantané. L'inventaire stockage scanner est actualisé chaque minute ; ~235 Mo raw, ~123 Mo candles, ~17 Mo generations. Historique DecisionPackets : huit fichiers (~267 Mo), dernière modification observée 29 octobre ; ce relevé ne prouve pas une absence d'autres journaux. Mesure de taille partielle : MEO ~27 MiB, MDL ~1,7 GiB, autres tailles non certifiées (timeout). Ne supprimer aucun fichier.

Questions : différencier load, CPU réellement consommé sur intervalle, quota/throttling cgroup, contention CPU/IO/mémoire (PSI si disponible), mémoire disponible vs cache, OOM, occupation et débit de croissance disque, inodes, échec de mesure. Vérifier capacité déjà publiée par cat-host-capacity et /hosts ; ne pas dupliquer les collecteurs. Étudier moyennes et pics sur fenêtres définies, baseline de la VM, redémarrages par cause et durée de perte d'observation. Un compteur de redémarrages doit être interprété par boot, reset et cause ; distinguer cycle prévu, runtime limit, crash, OOM, redéploiement. Ne pas augmenter les ressources ni supprimer les limites sur la base d'un seul relevé.

Tests futurs : redémarrage et reset de compteur, ressource saturée sur banc isolé, absence de PSI/cgroup, mesure périmée, faible espace disque, seuil exact, croissance rapide, VM non couverte, CPU cumulatif sans échantillon précédent. Critères : aucune valeur inventée ; unité, fenêtre, provenance et couverture explicites ; budget de collecte mesuré et rétention bornée. Pas d'outil de charge sur le VPS.

## 8. Règles de passation / prochaines actions

1. Lire ce dossier et les mandats existants ; réconcilier toute divergence avec #695 et les travaux SYS-06/MKT en cours.
2. Relever le HEAD exact et l'état réellement installé ; ne pas considérer ce dossier daté comme preuve de l'état présent.
3. Pour SYS-05, partir de la matrice et des risques R01–R08 ; reproduire les défauts C sur fixtures isolées avant proposition de correctif. Présenter contrat, migration, périmètre, tests, rollback et budget.
4. Pour SYS-06/07/08, compléter les recherches spécifiques avant de choisir les architectures. Les observations ici sont un point de départ, pas des missions déclarées terminées.
5. Obtenir le GO de Mathieu pour tout développement fonctionnel ; séparer PR, fusion et installation. Préserver le burn-in, les états historiques, la comptabilité PAPER et les garde-fous. Aucun objectif de forcer des trades.
6. À chaque étape, rapporter le SHA testé, résultats bruts, limites, écarts, observations runtime et ce qui n'a pas été testé.

**Verdict de recherche :** SYS-04 est documenté au HEAD observé ; SYS-05 dispose d'un audit exploratoire réel et d'une matrice de qualification ; SYS-06 à SYS-08 disposent de cas de terrain et d'axes de recherche, pas de certification ni de mandat d'implémentation. Le dossier doit rester évolutif, avec preuves datées et décisions explicites.
