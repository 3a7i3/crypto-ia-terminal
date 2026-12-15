# Domaine Système — vision cible et plan d'interface

**15 décembre 2026 UTC · PR documentaire #696 · proposition à valider par Mathieu.**
Complément aux rapports SYS-04 à SYS-08. Document de conception uniquement. Aucun code, aucune modification VPS, aucune fusion ou installation autorisés par ce plan.

## 1. Finalité et périmètre

Système est le centre de supervision opérationnelle de Crypto AI Terminal : comprendre rapidement si la machine remplit ses fonctions, identifier les limites de ce diagnostic, localiser une dégradation, remonter aux preuves et à l'historique. Ce n'est ni un terminal de trading, ni un tableau de rentabilité, ni un gestionnaire de services, ni un nouveau moteur de décision.

Trois profondeurs de lecture : immédiate (objectif UX de compréhension en cinq secondes, à mesurer), diagnostic (composant, nature, conséquences connues), preuve (source, version, temporalité, couverture, limites). Une seule page mobile, sections repliables et ancres ; pas de duplication des domaines, pas de prolifération de pages ou d'agents. Les nouvelles capacités sont intégrées au fil des missions déjà approuvées, pas toutes simulées comme disponibles dès SYS-04.

## 2. Existant et sources de vérité

PR #695, ouverte en brouillon, non fusionnée lors du contrôle, HEAD cd10206082d12d56ea794ceee88296e19593efc1. Inspection de sa description, du diff de frontend/src/lib/systemHealth.ts et frontend/src/views/SystemHealthView.tsx, des fichiers PaperLiveRoutes.tsx et system-health.css. Le code se réfère aux règles SYS-03 v3 / 04_REGLES.md et D1 ; le texte intégral de ces livrables n'a pas été rouvert dans cet audit, donc toute divergence doit être arbitrée à leur lecture avant changement. Les tests déclarés par Claude ne sont pas reproduits ici.

Le frontend de production est un service actif, artefact dist/index.html, processus démarré le 14/12. Les références de source antérieures sont documentées dans le dossier général. Le HEAD de #695 n'est pas le frontend déployé ; aucune capture réelle de l'écran mobile n'a été réalisée durant cette phase. Les sources de l'ancienne route dans le répertoire API installé montrent SystemOverview et placard ; ceci ne certifie pas visuellement le bundle déployé.

À préserver dans #695 : SystemHealthView, HomeSystemLine, useSystemHealth, synthèse unique avec inventaire attendu et compteurs uniques, usePassiveSnapshot, sections Modules/Données/Ressources/Incidents, preuves consultables, outils historiques montés seulement à l'ouverture du placard, design tokens de l'application, clair par défaut et support sombre. Les 14 identités attendues du code incluent 13 évaluées (OR Live à criticité indéterminée). Ne pas transformer ce nombre en vérité d'inventaire définitive ; rapprocher de SYS-06 et de la politique approuvée.

Les rapports de #696 documentent observations VPS du 15/12, routes API, cas d'incidents et contraintes matérielles. Ce sont des preuves datées, pas des valeurs à coder en dur. Aucun faux état live, aucun compteur inventé.

## 3. Frontières avec les autres domaines

| Information | Propriétaire | Système |
|---|---|---|
| Prix, flux, carnets, indicateurs, comparaisons venues | Marché | Etat du flux/transport et disponibilité, lien vers Marché |
| Signal, stratégie, décision, qualification de recherche | Décision / MDL | Dernière exécution, dépendances, couverture des preuves, lien vers propriétaire |
| Capital, PnL, positions, ordres, historiques financiers | Wallet/Pilote | Pas de duplication ; conservation du garde-fou PAPER et de la preuve de disponibilité du ledger, pas un dashboard de performance |
| Santé OS, timers, publications, dépendances observables | Système | Propriétaire de la présentation de supervision |
| CPU, mémoire, stockage, pression et redémarrages | Système / SYS-08 | Propriétaire de la vue opérationnelle |
| Incidents techniques et preuves de résolution | Système / SYS-07 | Propriétaire de la mémoire opérationnelle |
| Données historiques et artefacts de recherche | Archives / producteurs selon inventaire | Lien ou détail technique, pas de copie générale |

L'intégrité scientifique dans Système est la disponibilité/validité des preuves et des dépendances selon les contrats autorisés, pas un verdict de rentabilité, qualité prédictive ou intégrité du marché recalculée par le frontend.

## 4. Composition cible

Conserver D1 : une page Système, en-tête et quatre ancres Modules, Données, Ressources, Incidents, placard en dernier. Les captures futures devront prouver que l'ordre et la densité sont adaptés au S24+, pas ajouter une cinquième ancre si un détail suffit.

### 4.1 En-tête — état de la machine

Premier écran : titre, état global selon modèle commun SYS-04 (Normal, Dégradé, Défaillance, Incomplet, Supervision perdue), dernière réponse valide et limite de couverture, deux dimensions fonctionnement/intégrité scientifique, compteurs uniques vérifiés/anomalies/contrôles impossibles/non évalués, problème prioritaire et accès à sa preuve. Préserver les règles de priorité/criticité SYS-03 plutôt que créer un score arbitraire. Une synthèse globale n'est valide que dans son périmètre et sous une observation valide. Normal ne signifie pas tout le VPS certifié ; expliciter périmètre et angles morts. Un état inconnu ou désactivé intentionnellement n'est pas une panne.

Accueil : ligne compacte qui utilise la même synthèse et les mêmes compteurs, lien vers Système. Ne pas dupliquer calcul, seuils ou requêtes. L'indicateur de sécurité PAPER existant reste distinct. Pas de dashboard de ressources complet sur Accueil.

### 4.2 Modules — fonctionnement et minuteries (SYS-06)

Conserver les quatre familles existantes comme organisation initiale : Collecte MEO ; Décision et PAPER ; API et interface ; Tâches et autres services. Revoir leur inventaire/criticité avec SYS-06, ne pas modifier unilatéralement la table de vérité. Présenter une ligne compacte par famille et permettre expansion des composants. À l'ouverture d'une famille : état observé, raison courte, âge ou date, prochaine échéance si connue, distinction service permanent/oneshot, dernière exécution et résultat, politique attendue et preuve de production. Les timers peuvent figurer dans le détail de leur tâche pour éviter une seconde liste redondante. Les services/VM hors périmètre restent explicitement non évalués, pas en panne.

Détail : présence, enabled/disabled, active/substate, mode d'horloge, exécution prévue/réalisée, durée, timeout, redémarrage et cause, dépendance et preuve. Les dépendances de données ne sont pas équivalentes à After/Requires. Ne jamais étiqueter un oneshot terminé comme arrêté en panne ; ne pas affirmer intention à partir d'un seul état disabled. Le détail SYS-06 définit la source autorisée, pas le frontend.

### 4.3 Données — disponibilité des chaînes et des preuves (SYS-05/06 et MKT)

Une synthèse compacte des sources déjà affichées (ruban, overview spot, états MEO, carnets, scanner, bougies Pilote, indicateurs selon inventaire) ; ne pas répéter toutes les cartes Marché. Pour chaque chaîne : source/producteur, destination, âge de publication ou réception, état de preuve et limite, couverture (ex. venues reçues/attendues uniquement si connue). Pour un flux rapide, distinction dernier contrôle et état présent non garanti. Une donnée fraîche n'est pas nécessairement exploitée au bon moment.

Cas de référence : MEO source -> archive -> PAPER ; tick OK, publication OK, dépendance UNKNOWN. Afficher le problème informationnel séparément, sans inventer une panne du tick ni conclure à une causalité non certifiée. Les détails instruments, prix, comparaisons, unités et désactivation Binance/Bitfinex relèvent de Marché. Lien vers Marché, pas de doublon de heatmap ou carnet.

### 4.4 Ressources — capacité, consommation, pression (SYS-08)

Priorité à la VM opérateur ; autres VM prévues uniquement si inventaire validé et preuve de couverture. Aucune machine non observée n'est vide ou en panne par défaut. Trois indicateurs principaux : CPU (utilisation mesurée, fenêtre et dénominateur), RAM (disponible ou non disponible / total, définition constante), disque (occupé/disponible/total). Inodes, PSI, throttling, OOM et redémarrages par cause accessibles dans le détail et signalés en surface si significatifs selon politique validée. Montrer une alerte locale même si la VM a des ressources globalement disponibles ; ne pas afficher un seuil de repère visuel comme une alerte publiée.

Détail par composant : CPU en vCPU ou % d'un vCPU, part du quota si applicable, mémoire current/max, cache/anon quand disponible, événements de plafond et OOM, pression et historique agrégé. Trier par anomalie et importance, pas par volume seul. Un compteur cumulé n'est pas un taux, un compteur NRestarts n'est pas un compteur de crashs. Les oneshots terminés n'ont pas nécessairement de mesure mémoire courante. Les séries/graphes historiques ne sont visibles qu'avec couverture, période, échantillons et agrégats réellement publiés ; rupture de mesure = trou, pas zéro ni interpolation trompeuse. Avant SYS-08, CPU usage/PSI/historique affichés non disponibles ou masqués avec limite explicite ; /hosts v1 ne fournit que capacité et mémoire/disque.

### 4.5 Incidents — état actuel et mémoire (SYS-07)

Avant SYS-07, garder la liste actuelle d'anomalies et contrôles impossibles en la nommant explicitement « observations actuelles » ou équivalent ; aucun historique d'incident n'est publié. Après SYS-07 : incidents ouverts, historique des occurrences résolues, filtre simple par composant/état/période ; suivi non garanti distinct de résolution. Une occurrence = une identité stable, pas une ligne par GET. Fiche de preuve : événement/découverte, état, cause opérationnelle, cause racine si établie, durée, impact connu, observations et preuves de résolution, limites. Pas de closure automatique par perte de supervision, pas de fausse précision sur durée de début inconnu.

Exemples d'oracles : indicators timeout historique et timer actuellement disabled ; MKT dépendance UNKNOWN ; OR redémarrage planifié ne constitue pas par défaut incident ; OOM local avec attribution limitée. Compteurs d'anomalies instantanées et incidents historiques sont des populations différentes, nommées séparément.

### 4.6 Placard — détails et outils hérités

Conserver les accès SystemOverview/ChainHealthView/HostCapacityView/DataCatalogueView/RuntimeServiceView/StorageView/ancien diagnostic Advisor et lien journal existants tant que leur retrait n'est pas explicitement approuvé. Identifier les outils hérités, non couverts ou non disponibles comme tels (anciennes routes events/runtime-service/system-health 503 au relevé). Pas de réactivation des producteurs pour remplir un widget. Placard fermé par défaut selon politique existante ; contenu non monté et aucune lecture additionnelle quand fermé. Les preuves d'un composant principal ne doivent pas imposer l'ouverture du placard. Le placard n'est pas la mémoire SYS-07.

## 5. Matrice capacités réelles / futures

| Vue | SYS-04 / API actuelle | Enrichissement autorisé après mission et qualification |
|---|---|---|
| En-tête | synthèse commune et couverture partielle, limites explicites | causes structurées/fraîcheur/couverture SYS-05 ; faits SYS-06 |
| Modules | états des publications, pas état complet des unités | systemd, timers, politiques et preuves SYS-06 |
| Données | observations des routes existantes avec limites | temporalité, codes, couverture et dépendances SYS-05/06 ; MKT pour données qualifiées |
| Ressources | /hosts v1, vCPU count, RAM, disque, une VM observée | delta CPU/PSI/cgroup/tendances SYS-08 |
| Incidents | anomalies présentes et contrôles impossibles | registre durable et preuve de résolution SYS-07 |
| Placard | outils historiques, disponibilité variable | accès diagnostic, sans duplication ni réactivation implicite |

Aucun composant futur simulé comme opérationnel en production. Maquettes et fixtures clairement marquées simulation. Ne pas confondre HTTP 200, mesure fraîche, intégrité de source, santé de service et réussite de la fonction.

## 6. Règles de langage et interaction

Couleurs sobres et jetons existants ; clair par défaut, sombre compatible. Rouge = défaillance constatée selon contrat ; ambre = dégradation/retard, non automatiquement danger ; gris = inconnue/non couverte ; vert = preuve positive dans son périmètre ; bleu/neutre = attente prévue selon modèle. Toujours texte + icône, jamais couleur seule. Conserver la nomenclature SYS-03/04 tant qu'elle n'a pas été révisée. Désactivé intentionnellement : distinct de panne, nécessite preuve de politique. Examiner le fait que le modèle #695 place DISABLED dans FAULT avant d'exposer des vrais états désactivés avec SYS-06. Pas de modification du modèle dans cette PR.

Une action « Voir la preuve » déplie ou conduit à la bonne source et conserve le contexte. « Réessayer » est lecture seule, pas restart. Aucun bouton start/stop/restart, aucune action d'auto-réparation ni commande VPS. Une mesure expirée ou dernière valeur connue est explicitement non garantie. Perte de supervision signifie état machine inconnu, pas VPS éteint ; préserver règle existante 130 s tant que contrat/validation ne la modifient pas. Ne pas prétendre que l'app fermée alerte en arrière-plan.

## 7. Design mobile et parcours de validation

Conserver la grille et les jetons CSS actuels (largeur max 640 px, texte >=12 px, cibles >=44 px selon CSS de #695). Cibles de qualification : 360/390/412 px CSS, portrait S24+, paysage et desktop, clair/sombre, zoom texte et clavier/accessibilité. Pas de défilement horizontal du document, tableaux techniques transformés en détails verticaux sur mobile. En-tête compact et problème prioritaire visible rapidement ; détails repliés sans perdre accès aux preuves. La taille en pixels physiques du téléphone n'est pas la largeur CSS ; mesurer le rendu réel. Valider lisibilité des nombres, unités, dates, phrases longues, état réseau, contenu expiré, retour depuis Marché et conservation de la position si possible. Les cibles tactiles et contrastes doivent être effectivement contrôlés, pas simplement déclarés.

Parcours à qualifier : (1) ouverture Accueil puis Système, identifier état et problème sans scroller inutilement ; (2) diagnostic composant puis preuve ; (3) contrôle des ressources et alerte locale ; (4) consulter incident passé et résolution ; (5) perte réseau, veille puis reprise, ne pas confondre dernière mesure et live. Objectif de compréhension 5 s sur une maquette testée avec l'opérateur, pas un SLA déjà obtenu.

## 8. Revue de cohérence et arbitrages avant implémentation

- Budget SYS-04 rapporté <=3,5 GET/min placard fermé (10 min simulées), à préserver comme référence et requalifier après nouveaux contrats. Mesurer octets, CPU, requêtes partagées et lecture sur ouverture/fermeture ; pas de polling accéléré pour faire verdir un flux. Les lectures passives doivent rester bornées et interrompues lorsque cachées selon comportement existant.
- L'interface #695 indique « SYS-07 : 30 jours, 50 Mio ». Notre rapport de recherche SYS-07 évoque 90 jours/64 Mio logiques comme hypothèse de banc, non validée. Ne pas remplacer la référence existante ni promettre une rétention : rapprocher SYS-03, puis arbitrer avec preuves de coût et GO Mathieu.
- Le repère RAM 85 % de #695 est un repère visuel, pas un seuil de panne. /hosts utilise une alerte disque 80 % publiée ; ne pas fixer de nouveaux seuils PSI/CPU/mémoire sans baseline. Ne pas transformer 69 % disque, OOM historique ou quota touché en verdict instantané.
- Contrat perp-depth?contract=3 de #695 n'est pas géré par l'API déployée au relevé SYS-05 ; ne pas affirmer compatibilité sans audit du HEAD et travaux MKT/#693. /hosts ne rapporte qu'une VM actuellement. Les trois VM attendues des fixtures ne sont pas preuve de production.
- Distinguer les limites actuelles de #695 et la cible : aucun historique SYS-07 ni mesures SYS-08 ne doivent être présentés comme implémentés. Revoir les états fixes/expirants et la sémantique de DISABLED avec le futur contrat ; pas de correctifs ici.

## 9. Plan de réalisation dans les missions existantes

P0 (interface, recherche) : audit des captures/maquettes SYS-03 et #695 sur HEAD exact, produire maquettes de la cible clairement annotées actuel/futur, valider avec Mathieu. Ne pas changer la route ou architecture D1 sans raison et validation.
P1 (SYS-04) : contre-expertise et qualification du frontend existant, preuve Accueil=Système, responsive, réseau/veille, lecture paresseuse, contrat actuel. Fusion et déploiement séparés et autorisés individuellement.
P2 (SYS-05) : intégrer causes/fraîcheur/provenance/compatibilité uniquement après contrat qualifié. Ne pas coder de nouvelles couleurs ou seuils à partir de chaînes libres.
P3 (SYS-06) : enrichir Modules et Données avec observations passives et politique approuvée.
P4 (SYS-07) : enrichir Incidents avec registre durable qualifié et preuve, pas journal brut.
P5 (SYS-08) : enrichir Ressources avec mesures et tendances qualifiées. Requalifier l'interface globale avec toutes les sources disponibles.
Ces étapes sont une séquence d'intégration UI dans SYS-04–08, pas une nouvelle roadmap ni une autorisation de développement. L'ordre technique doit respecter les branches/mandats Claude déjà en cours.

Matrice de qualification proposée : normal couvert, anomalie critique, dégradation locale, contrôle impossible, composant absent/doublon, future timestamp, source expirée, API 503/500/JSON invalide, hors ordre, veille/reprise, oneshot en attente, timer disabled prouvé, tick OK/MEO UNKNOWN, quota local malgré RAM globale, OOM historique non attribué, incident ouvert/résolu/récidive/perte de suivi, VM non couverte, aucune série, rupture d'historique. Tests visuels et runtime au HEAD exact, résultats bruts, mutations faux sain, vérification de GET-only, absence de régression Wallet/Marché/PAPER, budget de ressources. Ne pas injecter de pannes sur VPS. Toute valeur de fixture explicitement illustrative.

## 10. État de la passation

Dossier #696 : documentation seulement. Vision proposée, non validée en maquette ni implémentée. Aucun travail de Claude remplacé, aucune fusion ni modification de production. Limites : SYS-03 intégral et captures réelles non inspectés ici, pas de tests navigateur ou mobile exécutés, compatibilité des futurs contrats à établir. Les cinq missions de recherche sont documentées ; ce n'est pas une certification d'implémentation.

**Décision à prendre par Mathieu :** confirmer la hiérarchie et le principe de conserver les quatre ancres et le placard. Ensuite, valider les maquettes d'interface sur les scénarios de preuve avant tout changement fonctionnel. 
