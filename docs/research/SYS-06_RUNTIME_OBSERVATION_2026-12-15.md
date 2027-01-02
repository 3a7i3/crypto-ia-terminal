# SYS-06 — Recherche : surveillance réelle des services et minuteries

**15 décembre 2026 UTC · complément à SYS-04-08_RESEARCH_HANDOFF_2026-12-15.md, PR #696.**
Recherche uniquement. Aucune modification des services, timers, stratégies, configuration, déploiement ou code fonctionnel. Les propositions ci-dessous ne valent pas GO d'implémentation.

## 1. Mandat et existant GitHub

SYS-06 doit observer les composants réels de l'infrastructure ; SYS-05 porte le contrat API et SYS-04 la représentation. SYS-07 conserve les incidents et SYS-08 quantifie ressources, saturation et redémarrages. Ne pas corriger les stratégies ni le transport MKT ici. #695 est le chantier frontend ; sa description mentionne un chantier SYS-06 séparé. La liste des PR ouvertes consultée à cette date montre #696, #695, #693 et #691, aucune SYS-06 identifiable par titre. Cela ne prouve pas l'absence d'une branche ou d'un travail local Claude. Réconcilier avant toute implémentation.

## 2. Méthode et limites des preuves

Audit direct en lecture seule à ~21:05 UTC : systemctl list-unit-files, list-units, show (propriétés sélectionnées), journaux bornés du 15/12 15:00–21:00 UTC, deux GET locaux, inspection du code déployé et du manuel systemd installé (version 249). Aucune injection de panne, aucune modification, aucun sudo. Ne pas publier de logs bruts, chemins privés, identifiants de boot/invocation, IP ou secrets dans ce dépôt public. Les nombres sont des observations datées, non un SLA ni une certification historique exhaustive. Les compteurs du journal reposent sur les messages systemd accessibles au compte opérateur ; les huit tâches périodiques sont distinguées des services permanents. La fabrique n'avait aucune échéance dans la fenêtre de six heures. Aucun test automatisé nouveau n'a été exécuté.

## 3. Inventaire au moment du relevé

18 timers CAT installés : 8 enabled, 10 disabled, confirmé par comptage des unit files. Correction du comptage préliminaire de 9 désactivés. Huit services applicatifs permanents running, un service oneshot failed (indicators).

| Service permanent | Type | Restart | Délai | RuntimeMax | NRestarts |
|---|---|---|---:|---|---:|
| crypto-operator-api | simple | on-failure | 10 s | infinity | 0 |
| crypto-operator-web | simple | on-failure | 10 s | infinity | 0 |
| cat-meo-btc | simple | on-failure | 120 s | infinity | 0 |
| cat-meo-live | simple | on-failure | 10 s | infinity | 0 |
| cat-meo-perp-depth | simple | always | 20 s | 6 h | 14 |
| cat-or-live-api | simple | on-failure | 15 s | infinity | 0 |
| cat-or-live-web | simple | on-failure | 15 s | infinity | 0 |
| cat-or-live-collector | simple | always | 15 s | 15 min 30 s | 1010 |

Tous ont TimeoutStartSec=90 s au relevé. Les compteurs NRestarts sont des valeurs systemd observées, pas des totaux historiques garantis ni des nombres de crashs.

| Timer (préfixe cat-) | Horloge / échéance | AccuracySec | Persistent | TimeoutStart du service |
|---|---|---:|---|---:|
| meo-overview | OnCalendar chaque minute à :10 s | 1 s | no | 45 s |
| scanner-universe | OnCalendar minutes 07/22/37/52 | 1 s | no | 180 s |
| mdl-paper-tick | OnCalendar HH:02 UTC | 10 s | yes | 50 min |
| mdl-archive-states | OnCalendar HH:07 UTC | 10 s | yes | 10 min |
| mdl-factory | OnCalendar 03:20 UTC | 60 s | yes | 50 min |
| host-capacity | OnBootSec=1 min, OnUnitActiveSec=5 min | 30 s | no | 30 s |
| storage-refresh | OnBootSec=1 min, OnUnitActiveSec=1 min | 5 s | no | 25 s |
| storage-history-refresh | OnBootSec=1 min, OnUnitActiveSec=1 min | 5 s | no | 25 s |
| meo-indicators (disabled) | OnCalendar chaque minute à :20 s | 1 s | no | 55 s |

RandomizedDelaySec=0 au relevé. Tous les services ci-dessus sont oneshot, Restart=no. Les autres timers disabled : agent-report-inventory, agents-on-commit, agents-pull, meo-pull, obs-cartographer, obs-dpa, obs-expert-meo, obs-expert, obs-market. Leur désactivation observée ne suffit pas à prouver l'intention de l'opérateur : l'inventaire cible doit porter une politique approuvée. Pas de réactivation.

Cas important : indicators a deux faits distincts : timer disabled/inactive et dernier service failed/timeout, SIGTERM après 55 s le 13/12. Il faut conserver les deux sans prétendre qu'une panne vient de se produire maintenant.

## 4. Historique borné : six heures (15:00–21:00 UTC)

| Tâche | Starting | Finished | Intervalle réel démarrages min/max |
|---|---:|---:|---|
| PAPER tick | 6 | 6 | 3600 / 3600 s |
| Archive MEO | 6 | 6 | 3599,99 / 3600,01 s |
| Overview | 360 | 360 | 59,85 / 60,15 s |
| Scanner | 24 | 24 | 899,98 / 900,02 s |
| Capacité | 71 | 71 | 300,01 / 329,07 s |
| Stockage | 343 | 343 | 60,01 / 65,03 s |
| Historique stockage | 343 | 343 | 60,01 / 65,02 s |
| Total | 1153 | 1153 | — |

Aucun message systemd Failed with result pour ces sept tâches dans cette fenêtre ; toutes les échéances attendues des quatre timers calendaires observés ont été exécutées. Les deux types de timer ne doivent pas partager une formule naïve de cadence : OnCalendar dépend de l'heure civile, OnUnitActiveSec est relatif à la dernière activation ; AccuracySec permet de coalescer les échéances. Les champs NextElapseUSecRealtime peuvent être vides pour les timers monotones alors qu'ils sont actifs et waiting. Utiliser NextElapseUSecMonotonic et le domaine d'horloge correct. Persistent=yes (calendaires) provoque un rattrapage si au moins une échéance a été manquée, pas la preuve que chacune est rejouée. Une unité déjà active ne doit pas être supposée relancée à chaque échéance ; distinguer attente, exécution en cours et échéance non consommée. Références : manuel systemd.timer de la version installée et configuration relevée.

La dernière exécution PAPER supplémentaire (hors fenêtre), 21:02:03–21:03:30 UTC, a réussi pour 32 paires ; le fichier santé contient alors 169 entrées et l'état PAPER porte encore MEO UNKNOWN. Ne pas assimiler la réussite du processus à l'exploitabilité des dépendances.

### OR Live et Perp Depth

Sur six heures : 23 arrêts normaux OR, 23 redémarrages programmés, 23 transitions complètes. Délai de sortie à Starting : min 15,02, médiane 15,14, max 15,22 s. Starting à Started : 27,98 / 31,67 / 36,27 s. Sortie à Started : 43,02 / 46,83 / 51,42 s, total 1080,45 s (~18 min). Intervalle entre Starting : 945–953,75 s. Les journaux précédents montrent BOUNDED_PILOT_COMPLETE (exit 0). Attention : les transitions systemd ne mesurent pas directement la perte de messages marché ni la disponibilité API ; ne pas transformer ces 18 minutes en perte de données certifiée. Le résultat Started pour Type=simple n'est pas une attestation de disponibilité fonctionnelle du produit.

Perp-depth : un runtime limit, un Failed with result timeout, un redémarrage dans cette fenêtre. RuntimeMax=6 h, restart always 20 s. Ne pas interpréter un arrêt imposé par la politique comme un crash spontané. L'exception Bitfinex est distincte ; aucune causalité entre elle et l'arrêt runtime n'est démontrée.

## 5. Dépendances systemd et dépendances des données

Dans les propriétés Requires/Wants/After/Before/BindsTo/PartOf examinées, filtrées aux unités CAT/crypto, aucune dépendance explicite entre tick PAPER, archive MEO et MEO Overview ; chaque oneshot est ordonné après son timer. MEO Live est After MEO BTC (ordre seulement, pas preuve de disponibilité continue). Operator Web est ordonné après Operator API. Ce relevé n'est pas un graphe exhaustif de toutes les dépendances OS et applicatives.

Le cas MKT-01B démontre une dépendance de données non représentée dans systemd : le tick HH:02 lit l'archive mise à jour à HH:07. Les horodatages réels et l'identité des états ont déjà été consignés dans le dossier principal. Le rejeu causal complet reste à faire par MKT. SYS-06 doit exposer les limites de son observation ; ne pas ajouter de Requires/After ni déplacer les timers pour corriger MKT.

## 6. Existant U2b retrouvé — priorité à la réutilisation

Code installé :
- observability/runtime_service_snapshot.py : collecteur externe, commande fixe systemctl show, allowlist de 7 propriétés, environnement borné, timeout 3 s, stdout max 4096 octets, sans shell, publication d'un artefact.
- observability/runtime_service_contract.py : RuntimeServiceSnapshot, schema_version 1.0.0, authority HOST_SYSTEMD_OBSERVATION, contrat fermé, unité unique crypto-advisor.service, limite 16384 octets.
- observability/operator_api/runtime_service_reader.py : lecture/validation d'artefact, future timestamp refusé, âge et FRESH/STALE (90 s par défaut), sans subprocess.
- deploy/passive_publishers/crypto-publish-runtime-service.service : présent dans le code, pas installé en production.

GET /healthz : 200, readiness du transport API uniquement. GET /api/operator/v1/runtime-service : 503 RUNTIME_SERVICE_MISSING. systemctl show confirme crypto-advisor.service et crypto-publish-runtime-service.service/.timer not-found. Il s'agit d'un ancien mécanisme, pas d'une surveillance complète active. Étudier la réutilisation de ses primitives de sécurité et de publication, sans réactiver Advisor ni écraser son contrat. Examiner aussi cat-host-capacity (SYS-08), pilote_health et les preuves producteurs existantes. Pas de second collecteur concurrent avant inventaire HEAD.

## 7. Architecture de recherche proposée (non validée)

Modèle à cinq niveaux : existence, configuration/intention, exécution, production, consommation. Observer les faits systemd et les preuves producteur séparément ; SYS-05 les transporte avec cause/âge/couverture ; SYS-04 les affiche. La qualification scientifique reste aux producteurs MKT et PAPER.

Comparer A) extension compatible des primitives U2b à un collecteur externe multi-unités et artefact borné, B) petit collecteur distinct si extension incompatible, C) lecture systemd directe depuis API (à déconseiller a priori : latence, droits, charge proportionnelle aux GET et rupture de la séparation actuelle). Pas de choix final sans inspection du HEAD, compatibilité des contrats, tests de charge et budget. Préférence de recherche : réutiliser A si démontré possible. Aucun sudo, aucune action systemd, aucun environnement/argv, ni PID/InvocationID bruts exposés publiquement. Allowlist d'unités et de propriétés, délais/tailles bornés, publication atomique privée, pas de scan global à chaque GET, dégradation explicite quand la mesure ne peut être obtenue.

Étudier les champs : unité/type/présence, politique attendue approuvée (active/disabled/non couvert), état et sous-état observés, dernière invocation et résultat/exit/signal si pertinents, début/fin/durée, échéance précédente/prochaine et nature de l'horloge, tolérance, redémarrage et politique, preuve producteur (date, nature, état), dépendance consommateur non vérifiée ou preuve existante, date/expiration de l'observation et cause structurée. Un compteur et une heure ne suffisent pas à prouver un incident. Les observations absentes restent inconnues, ne pas inventer un état disabled à partir d'un fichier absent.

## 8. Séquence de recherche et critères de qualification

06A Inventaire : rapprocher HEAD, anciennes unités, #695, politique attendue, cibles effectivement installées. 06B Temps et exécutions : calendaires/monotones, échéances, tolérance, oneshot, rattrapage. 06C Dépendances et preuves : distinguer santé OS/production/consommation ; réutiliser contrats SYS-05. 06D Architecture : comparer options, droits, budget, fréquence, atomicité, migration et rollback. 06E Banc isolé et revue indépendante : cas ci-dessous. Ces subdivisions ne changent pas la roadmap et ne sont pas des tâches codées.

Matrice proposée (non exécutée) :
- oneshot terminé et en attente de prochaine échéance : pas de panne ;
- oneshot en cours, dépassement de durée normale, échec/timeout : distinguer ;
- timer actif sans publication et timer désactivé avec ancienne panne : deux axes distincts ;
- unité attendue absente, non couverte, masquée, query refusée, timeout, propriétés malformées ;
- cadence OnCalendar et OnUnitActiveSec, NextElapseRealtime absent mais monotone valide ;
- reboot, changement d'heure, Persistent et échéances manquées, chevauchement d'un service déjà actif ;
- NRestarts remis à zéro, changement d'invocation, cycle normal, runtime limit, crash, cause inconnue ;
- service simple running sans publication, publication fraîche mais producteur en panne, état PAPER OK et MEO UNKNOWN ;
- observation partielle ou périmée, API disponible avec collecteur indisponible, snapshot atomique concurrent ;
- charge bornée et absence de commandes mutantes ; aucun secret ; GET ne déclenche pas de collecte ;
- concordance Accueil/Système et rétrocompatibilité SYS-05, tests croisés sans modifier les producteurs.

Acceptation : chaque assertion a une preuve et une limite ; aucun faux sain par absence de données ; aucun faux incident par oneshot normal ou politique explicitement désactivée ; cause et horloge conservées ; distinction de l'état OS et du résultat fonctionnel ; mesure de l'overhead ; aucune action sur services depuis l'API. Seuils, cadences et architecture finale à valider avec Mathieu.

## 9. Transmission SYS-07 et SYS-08

Journal système : 3,9 G affichés par journalctl --disk-usage ; liste de boots accessible ne montrait qu'un boot dont journaux disponibles depuis le 4 décembre 23:37 UTC. Cela ne prouve ni rétention configurée ni date réelle de boot ; la mémoire d'incidents ne peut dépendre d'un journal supposé éternel. SYS-07 doit étudier références/empreintes, rétention et transitions, pas copier chaque ligne. SYS-08 doit mesurer durée et coût des transitions OR/Depth, distinguer CPU cumulatif et delta, resets et couverture. Ces missions restent à approfondir.

**Verdict :** audit ciblé SYS-06 documenté ; architecture et tests restent à valider. Aucun changement production, aucun test de panne en production, aucune fusion. Prochaine recherche SYS-07 après validation de la progression par Mathieu.
