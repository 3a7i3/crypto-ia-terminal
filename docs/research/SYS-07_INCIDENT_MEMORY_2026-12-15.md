# SYS-07 — Recherche : mémoire opérationnelle des incidents

**15 décembre 2026 UTC · complément à la PR documentaire #696 et aux dossiers SYS-04–08 et SYS-06.**
Recherche exclusivement. Aucune implémentation, fusion, installation, action sur service, configuration ou donnée de production. Les options et budgets ci-dessous sont des hypothèses à qualifier, pas un mandat de développement.

## 1. Mandat et frontières

SYS-07 doit rendre reconstructibles les défaillances observées : quoi, quand, quelle preuve, quel impact connu, quelle résolution vérifiée. Ne pas créer un second système de logs bruts, un agent, un moteur de décision, une autorité MKT/PAPER ou un mécanisme d'auto-réparation. SYS-06 observe ; SYS-05 valide/transporte les preuves ; SYS-07 conserve les transitions et leur contexte ; SYS-04 affiche ; SYS-08 mesure les ressources et l'overhead. Les données de marché et décisions historiques restent sous leurs autorités actuelles. Une mémoire de supervision n'est pas la mémoire scientifique du marché.

## 2. Méthode et observations réelles

Audit direct en lecture seule sur le VPS le 15/12 ~21:09–21:11 UTC : recherche ciblée des fichiers de code effectivement déployés, GET HTTP locaux, inspection de pilotes de publication, paramètres journald non sensibles, journal d'un incident et échantillons JSON bornés. Aucun sudo, aucun test de panne, aucun fichier de production modifié. Le dépôt étant public, pas de journal brut, IP, chemin privé absolu, compte système, cursor, identifiant boot/invocation réel ou secret. Les relevés sont datés. Les tests ci-dessous sont proposés, non exécutés.

| Source | État relevé |
|---|---|
| /api/operator/v1/events | HTTP 503 EVENT_CENTER_MISSING |
| /api/operator/v1/system-health | HTTP 503 SNAPSHOT_MISSING |
| /api/operator/v1/chain-health | HTTP 200, contrat v1, 7 maillons |
| Pilote Health | 33 956 octets, 169 passages OK, premier 08/12 23:21:27 UTC, dernier achevé 15/12 21:03:30 UTC |
| journald | 3,9 G selon journalctl --disk-usage ; répertoires persistants et volatils présents ; liste de boots accessible avec un boot et journaux depuis 04/12 23:37:23 UTC |
| Disque | ~69 % occupé, ~31 GiB disponibles au relevé |
| SQLite | version 3.37.2 accessible via Python système ; disponibilité technique, pas choix architectural |

Aucun paramètre actif Storage/SystemMaxUse/SystemKeepFree/SystemMaxFileSize/MaxRetentionSec/MaxFileSec/RateLimitIntervalSec/RateLimitBurst n'a été retourné par le filtre de configuration journald ; valeurs commentées (Storage=auto notamment) et manuel local inspectés. Ne pas en déduire une rétention garantie ou une configuration exhaustive ; limites effectives, politiques par unité, rotation et pertes restent à vérifier. Journald peut limiter le débit, faire tourner les fichiers et supprimer des archives ; un curseur devenu inaccessible est possible. Un seul boot accessible ne prouve pas un seul boot historique. Pas de purge ni modification journald.

## 3. Existant Event Center et Pilote Health à réutiliser avec prudence

Code déployé : observability/event_center_snapshot.py, event_center_contract.py, event_center_artifact.py, operator_api/event_center_reader.py. Contrat EventCenterSnapshot 1.0.0/1.1.0, autorité OBSERVATIONAL_PRESENTATION, READ_ONLY, exactement 3 sources (p12_alerts, supervision_alerts, ppl_lifecycles). Projection passive, pas registre d'incidents. 100 événements/source, 300 max, 10000 lignes source au plus, limite 2097152 octets, fenêtre de fin bornée 1048576 octets pour les JSONL volumineux ; couverture FULL/PARTIAL_TAIL explicite selon version. Les horodatages sans fuseau restent inconnus, événements futurs refusés par le producteur, sources invalides exclues avec statut explicite. Empreinte SHA-256 des octets lus (pas forcément tout le fichier), identifiants événement, ordre déterministe, validation fermée, projection atomique (fichier temporaire, fsync fichier, replace), reader sans lecture directe des journaux, seuil fraîcheur 90 s pour le snapshot. Ces propriétés sont des constatations du code, pas un test de durabilité après coupure électrique.

Risque à reproduire : pour les sources alertes, event_id incorpore le hash de ligne et le numéro de ligne dans la fenêtre lue ; déplacement de fenêtre peut changer le numéro et l'identité d'un même événement. Ne pas réutiliser cette identité telle quelle comme identifiant stable d'incident. Pas d'identité de cycle de vie d'incident, de fermeture, de récurrence ou de preuve de résolution dans ce contrat. Ne pas étendre silencieusement un schéma fermé ni réactiver P12/PPL/Advisor pour SYS-07. Aucun ancien publisher Event Center identifiable dans le listing des unités consulté ; ne pas conclure à l'absence de tout autre mécanisme hors périmètre.

Pilote Health : observability/pilote_health.py, historique 7 jours à partir du dernier passage, plafond MAX_HISTORY=192, last_run/last_ok_at/consecutive_failures/history, publication atomique, code_sha et étapes. C'est une source bornée utile, pas un registre permanent. Le code record ajoute un passage et filtre les dates après le nouveau started_at, et repart d'une liste vide si précédent absent/invalide ; étudier doublon, ordre temporel et perte de continuité sur fixtures, sans modifier ce producteur. Les 169 OK observés ne prouvent pas l'absence d'incident informationnel (MEO UNKNOWN).

## 4. Cas réels à utiliser comme oracles

### EX01 — Indicateurs MEO
- 13/12 03:28:57.309876 UTC : Starting.
- 03:29:52.467645 : start operation timed out.
- 03:29:52.510393 : processus tué, status 15/TERM ; 03:29:52.510590 Failed with result timeout.
- 15/12 ~21:09 : ActiveState=failed, Result=timeout, timer disabled/inactive, API indicators 503 MISSING au relevé SYS-05.
- Cause opérationnelle confirmée = dépassement du délai ; cause racine inconnue. Désactivation observée mais date/intention non démontrées. Résolution fonctionnelle non prouvée. Ne pas créer un nouvel incident à chaque lecture de cet ancien échec ni effacer l'incident car timer disabled. Impact démontré : publication d'indicateurs indisponible ; conséquences sur stratégies non établies.

### EX02 — Disponibilité MEO → PAPER
Référence MKT-01B : source écrite avant tick, archive copiée après tick, 640 UNKNOWN/ABSTAIN S-ADV-1M sur fenêtre, 62 paires de fichiers identiques source/archive après copie. Cause informationnelle fortement étayée, rejeu complet causal non certifié par ce dossier. Tick et archive OK indépendamment. Incident de dépendance à documenter sans corriger MKT ni inventer des trades contrefactuels.

### EX03 — OR Live : événement prévu, pas automatiquement incident
SYS-06 : 23 transitions normales en 6 h, médiane 46,83 s, cumul 1080,45 s de transitions systemd. Ne pas assimiler à une perte de marché certaine. Le compteur de 1010 redémarrages au relevé n'est pas un compteur d'incidents. Une transition devient anomalie si un contrat attendu est violé (durée, résultat, couverture) avec preuve. RuntimeMax des carnets (6 h) doit être distingué de crash ; timeout systemd par politique n'est pas à lui seul une cause racine applicative.

### EX04 — Supervision indisponible
/events et /system-health sont 503 ; /chain-health est 200. Une absence de publication de supervision ne prouve ni panne des producteurs, ni bonne santé. Ne pas ouvrir un incident pour un composant volontairement hors inventaire ; qualifier la perte de couverture attendue avec la politique approuvée.

## 5. Preuves de journald réellement disponibles

Échantillons JSON bornés (au plus 60 entrées par unité entre 13/12 00:00 et 15/12 21:00 UTC, pas un historique exhaustif). Sous-ensemble messages du gestionnaire PID 1 uniquement :

| Unité | lignes échantillon | lignes gestionnaire | MESSAGE_ID présent | JOB_RESULT présent | EXIT_CODE/EXIT_STATUS présents |
|---|---:|---:|---:|---:|---:|
| indicators | 6 | 6 | 5 | 1 | 1/1 |
| perp-depth | 60 | 28 | 24 | 8 | 0/0 |
| OR collector | 60 | 47 | 47 | 13 | 0/0 |

Dans ces sous-ensembles, __CURSOR, __REALTIME_TIMESTAMP, __MONOTONIC_TIMESTAMP, _BOOT_ID, INVOCATION_ID et UNIT sont présents sur toutes les lignes gestionnaire ; _SYSTEMD_INVOCATION_ID et RESULT absents. Ne pas supposer ces champs universels, ni confondre les champs du gestionnaire avec ceux des processus. Exploiter les identifiants structurés disponibles et les corréler avec preuves SYS-06 ; texte libre = contexte/diagnostic, pas seule autorité de classification. Curseur/boot/invocation restent dans un stockage privé, jamais dans la projection publique brute. Étudier références opaques, source, intervalle, couverture et digest de preuve minimale. Un hash établit intégrité relative au contenu retenu, pas authenticité ni exhaustivité sans chaîne de confiance.

## 6. Modèle de recherche : événement, anomalie, incident, résolution

Un événement est un fait observé ; une anomalie est un écart à une politique attendue ; un incident est une dégradation établie avec preuve ; une résolution est un rétablissement fonctionnel prouvé. Ne pas confondre gravité et certitude, cause opérationnelle et cause racine, date événement et date de découverte.

Proposition de cycle (noms non définitifs) : candidat/observation → OPEN si preuve suffisante → mise à jour si changement matériel → RESOLVED uniquement après preuve de rétablissement ; état de suivi UNKNOWN si supervision perdue, sans fermer ni transformer automatiquement l'incident ouvert. Une récidive après résolution donne une nouvelle occurrence liée à la précédente. ACK opérateur, si un jour retenu, n'est pas résolution ; aucun mécanisme d'action dans ce lot. Les cycles attendus sont événements, éventuellement agrégés, pas incidents par défaut. Les incidents antérieurs importés doivent porter l'heure historique et l'heure de découverte ; ne pas inventer un début si absent.

Champs conceptuels à étudier : incident_id durable, occurrence_id et fingerprint de regroupement séparés, component_id/host logique (inventaire approuvé), contrat/version, cause_code, statut/gravité/confiance indépendants, first_observed_at, occurred_at nullable, last_observed_at, resolved_at nullable, horloge/boot et couverture, état avant/après, nombre d'observations, impact vérifié/limites, liens de dépendances, evidence_ref/digest et disponibilité de preuve, origine et version de classification. Une cause peut être affinée par ajout d'une transition motivée, pas réécriture silencieuse. Fingerprint stable sans index de ligne glissant, sans heure de polling ni PID seul. Identité source stable + occurrence/invocation lorsqu'établie, gestion de collision et de doublons à tester. Pas de raw payloads marché ni de logs généraux.

## 7. Options architecturales (aucun choix définitif)

A — Journal JSONL privé append-only de transitions + projection atomique bornée, réutilisant les primitives Event Center. Simple à relire/exporter ; nécessite stratégie explicite single writer, rotation, checkpoint/cursor et reprise idempotente (transaction entre progression du curseur et écriture), validation de fin de ligne et durabilité.

B — SQLite local à écrivain unique, événements/occurrences/état de progression transactionnels + projection passive. Contraintes d'unicité et requêtes temporelles facilitent déduplication, corrélation et reprise ; tester verrouillage, WAL/checkpoint, sauvegarde cohérente, corruption, croissance et migration. SQLite disponible ne suffit pas à sélectionner B.

C — Journald seul + projection Event Center. Minimal en nouvelle écriture, mais rétention/rotation/rate limiting, absence de cycle de vie persistant et dépendance aux logs anciens : ne satisfait pas a priori une mémoire indépendante et durable. À conserver comme source de preuves, pas comme unique registre.

Comparer A/B selon simplicité réelle, crash consistency, budget disque/CPU, export/rejeu, droits et testabilité ; ne pas introduire une base réseau ni nouvel agent. Le collecteur SYS-06 fournit observations validées ; un écrivain incident hors chemin GET consomme des changements matériels, pas chaque GET ; projection SYS-05 en lecture seule ; SYS-04 visualise. Si une preuve historique a expiré, conserver une référence et qualifier EVIDENCE_UNAVAILABLE ; ne pas affirmer que son contenu est toujours vérifiable. Enregistrer une lacune de collecte (curseur perdu, reboot, rate limit, observation périmée) sans conclure qu'aucun incident n'a eu lieu.

## 8. Rétention et coût : hypothèses pour le banc

Préférer enregistrer ouverture/changement significatif/résolution, non chaque polling. Exemple théorique (pas une mesure production) : 100 transitions/jour × 2048 octets × 90 jours = 18 432 000 octets (~17,6 MiB) hors index, WAL, projections, preuves et backups ; 1000/jour = ~175,8 MiB. Étudier enveloppe initiale de 64 MiB pour la mémoire logique avec 90 jours d'historique cible, uniquement si le banc démontre faisabilité ; définir budget total incluant index, preuves et copies, réserve disque et politique de pression. Ce n'est ni un quota accepté ni une garantie de rétention. Ne jamais supprimer un incident ouvert pour respecter une cible d'âge ; si espace insuffisant, politique explicite de dégradation et signalement de lacunes. Rétention séparée événements bruts (sources existantes), preuves minimales, incidents clos et agrégats ; pas de purge de journaux de marché/PAPER ni journald. Tester reprise après crash avant/après commit, rotation et corruption. Distinguer publication atomique de persistance durable (fsync répertoire si nécessaire).

## 9. Séquence de recherche et qualification

07A inventaire HEAD exact, contrats Event Center/Pilote Health et SYS-05/06, autorité et couverture. 07B définir sémantique d'incident, identités, déduplication, preuves, récurrence et perte de supervision. 07C comparer A/B/C en isolation (mêmes fixtures, budgets et pannes). 07D projection versionnée, droits, rétention, migration/rollback. 07E qualification et revue indépendante. Sous-lots proposés, pas chantier nouveau.

Matrice proposée (aucun test exécuté) :
- même événement observé 100 fois : une occurrence, pas 100 incidents ; fenêtre de log qui glisse, doublon de curseur et rotation ;
- événements réordonnés, datés dans le futur ou sans timestamp ; reboot/horloge corrigée/compteur remis à zéro ;
- défaillance persistante, changement de gravité, résolution prouvée, récidive ; ACK ne ferme pas ; source non observée ne résout pas ;
- timer désactivé avec dernier échec historique ; OR cycle attendu et dépassement de politique ; MKT deux services OK et dépendance non satisfaite ;
- crash entre lecture source et écriture, entre commit et publication, double écrivain, troncature/JSON invalide, DB corrompue/lock si B, disque plein, permissions refusées ;
- expiration preuve et curseur journald inaccessible : lacune explicite, pas historique vide prétendument exhaustif ; rotation/rétention bornée sans effacer incidents ouverts ;
- même suite d'observations rejouée deux fois : projection logique identique pour une horloge de référence fixée ; mutation cause/digest détectée ; mesure du volume/CPU/latence, récupération et export ;
- API GET sans effet d'écriture, aucune commande mutante, no secrets, compatibilité SYS-04/05/06, non-régression PAPER/MKT.

Critères : incident reconstructible avec preuves/limites ; aucune fermeture sans preuve ; aucune multiplication artificielle des incidents ; source manquante et historique incomplet explicites ; budget mesuré, reprise testée, identité stable ; aucune écriture hors stockage dédié autorisé. Ne pas exiger le choix définitif de SQLite/JSONL ni de durée de rétention avant validation.

## 10. Passation SYS-08 et verdict

Journald 3,9 G, durée accessible non garantie ; mémoire incident doit rester compacte et chiffrer stockage/IO/CPU sur un banc. Les redémarrages doivent être analysés selon motif et coût, pas comptés aveuglément. SYS-08 approfondira mesures par unité, saturation, journal et croissance, sans charge ni purge en production.

SYS-07 : audit ciblé et cas d'étude réels disponibles, modèle et comparaison proposés, architecture/budget et tests non validés. La PR #696 demeure documentaire. Aucune fusion, aucun déploiement. Prochaine recherche SYS-08.
