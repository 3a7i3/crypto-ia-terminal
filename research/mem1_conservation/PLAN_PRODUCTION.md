# MEM-1 · plan de mise en production et de retrait (rien n'est créé)

Chaque étape demande un GO de Mathieu, hors campagne B-05 : une nouvelle minuterie change l'inventaire que relève
`b05_creneau.py`.

**P3 (22 décembre 2026).** Mathieu a retenu le dépôt direct avec un jeton temporaire de la VM. Le banc local est écrit
(contrat §8) ; rien n'est installé. Les choix P3 ci-dessous remplacent ceux du plan initial quand ils diffèrent.

## 1. Cible proposée

| Élément | Choix proposé | Pourquoi |
|---|---|---|
| Stockage | un bucket Cloud Storage privé, us-central1, classe Standard, accès uniforme, accès public interdit, règle de rétention | création sans écrasement par les droits ; même région que le VPS |
| Producteur | minuterie systemd sur `cat-operators`, utilisateur système dédié en lecture seule d'I1 ; identité Google par fédération limitée à cette instance | seul endroit où I1 est lisible ; ni clé, ni arrêt de la VM |
| Vérificateur | tâche Cloud Run planifiée ; coffre du mois reconstruit depuis `mirror/AAAAMM/` à chaque passage ; deux exécutions simultanées sont sans danger | hors VPS, sans machine à entretenir |
| Surveillant | seconde tâche Cloud Run, autre compte de service | aucune dépendance au VPS ni au vérificateur |
| Arrêt du surveillant | règle Cloud Monitoring d'absence de mesure, 20 h | deux contrôles par jour, écart maximal 19 h ; plafond de Google : 23 h 30 |
| Alertes | canal à choisir par Mathieu ; courriel Cloud Monitoring par défaut | aucun secret à gérer |

Travail restant avant installation : la fonction d'envoi HTTPS (`send`), les unités systemd, les images des deux tâches,
l'envoi réel des alertes. Aucun n'est écrit. Repli si l'essai de fédération échoue : relais Cloud Run authentifié, sans
changer le vérificateur, le surveillant ni la restauration.

## 2. Droits minimaux

Droits posés par préfixe (dossiers gérés), aucune clé. Le producteur est l'instance fédérée, sans compte de service ; le
vérificateur et le surveillant ont chacun le leur.

| Compte | Création seule (`objectCreator`) | Lecture (`objectViewer`) |
|---|---|---|
| producteur | `lots/`, `waiting/`, `reports/`, `status/producer/` | `receipts/`, `report-receipts/`, `rejects/`, `waiting/` |
| vérificateur | `receipts/`, `report-receipts/`, `rejects/`, `mirror/`, `replays/`, `inventory/`, `status/verifier/` | tout |
| surveillant | `monitor/` (journal en création seule : la rétention interdit un état remplaçable) | tout |

`objectCreator` ne permet ni de lire, ni de supprimer, ni d'écraser. À vérifier avant le GO : le compte de service actuel
du VPS ne doit pas porter de droit plus large sur le projet, sinon la séparation est fictive.

## 3. Volumes et budget

| Grandeur | Valeur | Nature |
|---|---|---|
| Journée partielle réelle du 20 (213 min) | 123 333 octets | annoncé par le mandat, non revérifié |
| Journée pleine déduite | ≈ 0,83 Mo | projection (× 1 440 / 213) |
| Journée pleine dense du banc | 1,25 Mo gzip, 25,7 Mo brut | mesuré, SYNTHETIC |
| Stockage par journée | ≈ 3 × le gzip (lot, puis archive et fichier dans le coffre) | mesuré |
| Après un an | 0,9 à 1,4 Go | projection |

Budget après un an, estimé : stockage ≈ 0,03 $/mois (0,020 $/Go) ; opérations ≈ 0,6 $/mois (environ 90 000 créations ou
listages à 0,005 $ le mille et 420 000 lectures à 0,0004 $ le mille) ; une restauration complète vers l'extérieur ≈ 0,17 $
(0,12 $/Go) ; planification : 0,10 $ par tâche et par mois au-delà de trois. Ordre de grandeur : **moins de 2 $/mois**, en
partie couvert par l'offre gratuite. Cloud Run et la surveillance n'ont pas été chiffrés ; prix à relire au moment du GO.
Sources : [tarifs Cloud Storage](https://cloud.google.com/storage/pricing),
[rôles](https://docs.cloud.google.com/storage/docs/access-control/iam-roles),
[absence de mesure](https://docs.cloud.google.com/monitoring/alerts/metric-absence),
[Cloud Scheduler](https://cloud.google.com/scheduler/pricing).

**Mesures P3 (service simulé, SYNTHETIC, sans réseau).** Une nuit au jour 30 : 27 créations, 122 listes, 2 848 lectures ;
au jour 60, avec un mois clos, 2 869 appels en tout (comptes refaits après GPT-MEM1-04 ; durées et mémoire mesurées avant). Le nombre d'appels ne suit plus l'âge de l'archive. Journées denses
(1,25 Mo gzip), jour 30 : restauration de nuit 293 s pour deux recalculs, 1,1 Gio de mémoire et 219 Mio de fichiers
temporaires ; vérificateur 3,4 s et 72 Mio de fichiers ; surveillant 0,2 s. Avec la coupure antérieure en plus, compter
trois recalculs, environ 440 s (projection), chacun sous la limite de 600 s. Dimensionnement : 1 vCPU et 2 Gio.

| Poste, USD/mois hors franchises | Année 1 | Année 10 | Nature |
|---|---|---|---|
| Stockage | 0,02 | 0,18 | projection |
| Opérations | 0,05 | 0,12 | appels mesurés au jour 30, puis pages, inventaires et relecture tournante projetés |
| Calcul Cloud Run | 0,47 | 0,47 | six passages de 60 s à 1 Gio, 380 s de restauration par jour en moyenne à 2 Gio |
| Planification, alertes, images | 1,06 | 1,06 | alertes facturées au plus tôt en septembre 2027 |
| **Total** | **1,60** | **1,83** | estimation, tarifs à relire au GO |

Le temps réseau de Cloud Run n'est pas mesuré.

## 4. Aller

0. Essai réel et isolé, GO séparé : jeton d'instance obtenu avec les portées actuelles, échange accepté, autre instance
   refusée, droits par dossier et réponses 412 / 403 constatés. Tout échec mène au repli.
1. Mathieu tranche les points du contrat §6 et le canal d'alerte. Contre-expertise de l'adaptateur.
2. Relevé en lecture seule : compte de service du VPS, droits effectifs, droits de lecture de `/var/lib/cat-meo-observatory`, place disque.
3. Créer bucket et comptes ; prouver les refus (écraser, supprimer, lire hors préfixe) avec le compte producteur.
4. Reprendre le coffre de référence dans `mirror/202612/`, le restaurer et retrouver son empreinte.
5. Lancer producteur, vérificateur et surveillant à la main une nuit, puis installer les minuteries.
6. Essai de panne convenu : minuterie du producteur arrêtée une nuit, alerte reçue, rattrapage, rétablissement.

Arrêt immédiat si I1, le collecteur ou l'API changent de comportement, ou si un compte peut écraser une preuve.

## 5. Absences

I1 garde sept jours. Une panne du seul export est rattrapable pendant environ sept jours. Un VPS éteint n'observe rien : la
lacune reste affichée. Une purge anticipée sous pression du plafond reste possible et apparaît comme perte.

## 6. Retrait

1. Désactiver la minuterie du producteur et retirer son unité ; vérifier I1 et l'API inchangés.
2. Désactiver le fournisseur d'identité et retirer les droits du producteur ; un jeton déjà émis vaut encore une heure au
   plus. Suspendre les deux tâches et la règle d'absence.
3. Garder le bucket en lecture seule. Sa suppression est une décision séparée ; la rétention la retarde volontairement.

Aucune donnée d'I1 n'est modifiée à l'aller ni au retour.

## 7. Clôture opérationnelle

Trois dépôts quotidiens autonomes réellement observés, une restauration identique depuis le bucket, une alerte de panne
démontrée.
