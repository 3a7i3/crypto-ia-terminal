# SYS-08 — Recherche : CPU, saturation, mémoire et redémarrages

**15 décembre 2026 UTC · complément à PR #696, dossiers SYS-04–08, SYS-06 et SYS-07.**
Audit de recherche, aucune implémentation, aucune fusion, aucune installation. La demande de Mathieu est de terminer la recherche SYS-08 puis de passer à l'interface, sauf lacune de recherche réellement bloquante.

## 1. Mandat et frontières

Mesurer les ressources réelles de l'hôte et de ses composants, distinguer utilisation, contention, limites configurées, échecs, redémarrages et tendances. SYS-06 observe les unités et leur politique ; SYS-08 fournit mesures et contexte de ressources ; SYS-05 transporte les preuves ; SYS-07 mémorise les incidents significatifs ; SYS-04 présente une vue compréhensible. Ne pas modifier quotas, mémoire, restart, cadence, stratégie, stockage ou journaux pour améliorer un chiffre. Aucun stress test en production. Aucun nouvel agent.

## 2. Méthode et limitations

Audit direct sans sudo sur VPS vers 21:12–21:13 UTC : /proc, /sys/fs/cgroup, systemctl show (propriétés sélectionnées), GET locaux hosts/storage-inventory, lecture du collecteur host_capacity et journaux bornés. Mesure CPU par deux lectures séparées d'environ 5,07 s, vérification InvocationID et monotonie usage_usec ; aucune charge artificielle. Les identifiants, chemins privés, IP, journaux bruts et informations sensibles sont exclus du dépôt public. Aucune écriture de production. Une fenêtre courte ne donne ni pic journalier, ni SLA, ni diagnostic causal complet. Aucune suite de tests nouvelle exécutée.

## 3. Ressources hôte réellement observées

À 21:12:40 UTC : 2 vCPU, uptime 12 jours 3h15, load avg 0,43 / 0,72 / 0,83. free -m : total 15991 Mio, used 1529 Mio, available 13958 Mio (~87,3 %), swap 0. used de free et total-available ne sont pas la même métrique ; ne pas les mélanger. df -h : 97 G, 67 G utilisés, 31 G disponibles, 69 % ; inodes 995114/12902400 (8 %). cgroup v2 disponible (cgroup2fs).

PSI /proc/pressure au relevé, en % du temps sur les fenêtres indiquées :

| Ressource | some avg10/60/300 | full avg10/60/300 |
|---|---|---|
| CPU | 3,05 / 5,21 / 8,87 | 0 / 0 / 0 |
| Mémoire | 0 / 0 / 0 | 0 / 0 / 0 |
| IO | 1,50 / 2,36 / 2,95 | 0,97 / 1,73 / 2,06 |

Ces chiffres mesurent la pression, pas le taux d'utilisation. CPU full au niveau hôte n'est pas une preuve d'absence de contention. PSI mémoire à zéro sur ces fenêtres ne prouve pas l'absence de pression historique ou locale au cgroup. Ne pas imposer de seuil global sans baseline.

Delta /proc/stat sur ~5 s : user+nice 23,27 %, system 2,38 %, idle 69,01 %, iowait 2,67 %, steal 0 %, autres catégories non détaillées. Non-idle inclut iowait et ne doit pas être appelé CPU exécuté sans définition. Pas de preuve de saturation globale dans cette mesure. nproc=2 ; load average n'est pas un pourcentage CPU.

## 4. Mesures cgroup par service et limites

| Unité | CPU moyen en % d'un vCPU (~5,07 s) | Quota vCPU | Mémoire cgroup Mio | MemoryMax Mio | Périodes throttled / actives sur fenêtre |
|---|---:|---:|---:|---:|---:|
| Operator API | 0,15 | sans quota propre | 74,6 | sans plafond propre | 0/0 |
| Operator Web | 0,02 | sans quota propre | 62,8 | sans plafond propre | 0/0 |
| MEO BTC | 2,59 | 0,25 | 468,6 | 512 | 0/49 |
| MEO Live | 1,25 | 0,10 | 12,4 | 256 | 3/13 |
| MEO Perp Depth | 41,10 | 0,75 | 402,9 | 1200 | 2/51 |
| OR Live API | 0,19 | 0,50 | 42,1 | 512 | 0/18 |
| OR Live Web | 0,01 | 0,50 | 17,2 | 512 | 0/0 |
| OR Live Collector | 0,02 | 0,50 | 91,8 | 512 | 0/0 |

Les unités sans quota spécifique restent limitées par l'hôte et potentiellement leurs ancêtres cgroup ; pas de ressource infinie. CPUAccounting et MemoryAccounting=yes sur toutes les unités lues, IOAccounting=no, MemoryHigh=infinity ; io.stat existe pour plusieurs unités, parfois vide, sans mesure de delta IO réalisée. TasksMax=64 pour les trois OR Live, 19114 pour les autres unités relevées. Pour les oneshots arrêtés, MemoryCurrent/TasksCurrent=[not set], ne pas convertir en zéro. Quotas tick/factory 0,8 vCPU chacun, limites 1500/2048 Mio. Les plafonds ne sont pas des réservations et ne s'additionnent pas comme une utilisation réelle.

CPU service = delta usage_usec / (delta monotonic_s * 1e6) en vCPU. Exemple depth 0,411 vCPU, soit ~20,55 % de la capacité théorique hôte 2 vCPU et ~54,8 % de son quota 0,75 vCPU. Ne pas confondre les trois dénominateurs. Throttling : MEO Live delta throttled_usec 123933 ; Depth 14047 ; périodes throttled 3/13 et 2/51. Ces observations prouvent une limitation ponctuelle du temps CPU, pas une perte de données ou un incident. Ratio périodes throttled calculable seulement si delta périodes >0 ; 0/0 = non applicable, pas 0 %. throttled_usec peut avoir des sémantiques de cumul par threads ; ne pas l'interpréter directement comme durée d'indisponibilité.

### MEO BTC : limite locale malgré RAM hôte disponible

Au second relevé : memory.current=492572672 octets (~469,8 Mio), memory.max=536870912 (512 Mio), ~91,75 % du plafond. memory.events et memory.events.local : max=28751, low/high/oom/oom_kill/oom_group_kill=0. Le compteur max était aussi 28751 dans la mesure précédente (aucune hausse observée entre ces relevés). memory.stat : anon=180178944 (~171,8 Mio), file=287518720 (~274,2 Mio), inactive_file=284594176, kernel=24875008, workingset_refault_file=25272, pgmajfault=7. PSI mémoire locale some/full avg10/60/300 = 0. Les événements max sont des tentatives de franchissement du plafond / reclaim, non des crashes. Le cache reclaimable explique une partie de memory.current ; pas de preuve de fuite mémoire. Distinguer pression actuelle et historique, compteurs locaux et hiérarchiques, mémoire anonyme/cache, delta et plafond. Aucun relèvement de quota proposé.

### OOM : fait vérifié, attribution limitée

/proc/vmstat oom_kill=3 au relevé (compteur depuis boot), pswpin/pswpout=0. Journal noyau accessible, recherche bornée sur boot : deux lignes relatives à un événement le 13/12 à 07:04:28 UTC ; contrainte CONSTRAINT_MEMCG, unité transitoire run-*.service (identifiant non publié). Ce n'est pas une preuve d'OOM global ni d'implication d'un service permanent CAT. Les deux autres OOM du compteur non reconstruits. Ne pas faire correspondre compteur global et événements accessibles sans vérifier couverture et reset. Cas de recherche SYS-07/SYS-08 : preuve d'une limite locale, impact et cause racine inconnus.

## 5. Tâches périodiques : coût réel et durée

Fabrique MDL : six exécutions terminées avec succès systemd, sans certification scientifique :

| Date UTC décembre 2026 | Durée murale | Temps CPU |
|---|---:|---:|
| 10 | 22 min 20 s | 15 min 0,983 s |
| 11 | 21 min 45 s | 14 min 29,370 s |
| 12 | 25 min 57 s | 17 min 30,449 s |
| 13 | 25 min 25 s | 16 min 38,053 s |
| 14 | 26 min 18 s | 17 min 50,863 s |
| 15 | 27 min 13 s | 18 min 33,354 s |

Dernier passage : ~0,682 vCPU moyen (CPU/wall), ~85,2 % du quota 0,8 vCPU. TimeoutStart=50 min. Variation observée de 21:45 à 27:13 ; six points ne suffisent pas à démontrer une dérive, les workloads ne sont pas comparés. Dernier tick 21:02:03–21:03:30, CPUUsageNSec 29,526 s au relevé, résultat success. Ne pas sommer des CPUUsageNSec de services d'âges différents pour calculer un pourcentage. OR collector NRestarts=1011 à 21:12 (1010 à 21:05), depth=14 ; se référer aux causes et aux transitions du rapport SYS-06. Pas de mesure de coût intégral d'un cycle OR ni de perte marché.

## 6. Capacité hôte existante DATA-04 et stockage

observability/host_capacity.py : collecteur existant cat.host-capacity/1, publication atomique, lecture /proc/meminfo et mounts, /sys/block et statvfs, CPU count, mémoire total/available, disques/filesystems, observed_at. Contrat fermé, max 32 disques/filesystems, aucun CPU usage, PSI, quotas, mémoire par unité, inodes, OOM, taux IO ni séries de tendances. Timer déjà actif OnUnitActiveSec=5 min (SYS-06). /hosts lecteur v1 : stale_after_s=900, disk_alert_ratio=0,8, couverture une seule VM. Au GET ~21:13, mesure FRESH âge 302 s, mémoire total 16767832064, available 14636445696 ; fs ext4 total 103865303040, used 71567204352, available 32281321472. /storage-inventory HTTP 200 ; autre mesure 21:12:39.027386 UTC total 103865303040, used 71520321536, available 32328204288. Ce sont deux horodatages/sources différents, pas une série longitudinale homogène. df pourcentage vs used/total et réserves FS : conserver dénominateur et disponible opérateur, ne pas mélanger sans définition.

Journald ~3,9 G (SYS-07), scanner et archives déjà inventoriés partiellement (dossier principal). Le relevé précédent de l'inventaire donnait ~71,41 milliards d'octets utilisés à 20:48–20:50, ici ~71,52 ; ne pas extrapoler en croissance journalière ni attribuer la différence à un composant. Extraits temporaires MKT et collecte normale peuvent contribuer ; aucune attribution établie. Audit du stockage par répertoire incomplet, pas de purge. Pas de date de disque plein démontrable. Il faut une série de mesures homogènes, fenêtre et couverture, taille/rotation par classe de données, espace disponible et inodes, variabilité et réserve. Aucun seuil de purge autorisé.

## 7. Architecture de recherche proposée

Réutiliser DATA-04 et les primitives collecteur SYS-06. Séparer capacité statique/instantanée (mémoire, stockage, vCPU), compteurs bruts (CPU ticks, usage_usec, memory.events, PSI total, IO), mesures dérivées (delta / durée monotone, reset explicite), politique/quota, historique agrégé et preuves d'incident. Garder les chemins GET passifs ; aucun échantillonnage déclenché par GET. Contrat versionné (v1 fermé : migration additive distincte ou v2 à étudier), publication bornée, droits lecture seule, unité/horodatage/fenêtre/source/couverture, source manquante ou delta impossible = UNKNOWN.

Deux niveaux possibles : collecteur hôte DATA-04 enrichi/compatible + observations cgroup du collecteur SYS-06 pour allowlist d'unités. Comparer extension et collecteur distinct uniquement si nécessaire ; éviter double collecte. Pour CPU, calculer delta avec compteur monotone et identités host/boot/invocation ; refuser durée <=0, compteur régressif, quota changé ou cgroup recréé ; ne pas utiliser le premier point comme 0 %. Pour PSI, exposer some/full et fenêtres, sans confondre avec consommation. IO : delta par périphérique/secteur et attribution contrôlée, pas de double comptage partitions/parents. Mémoire : total/available hôte, current/max et anon/file, événements locaux/hiérarchiques, pression et OOM. Disque : bytes/inodes, réserves et croissance observée, non extrapolation naïve. Pour redémarrages : cause, cadence attendue, durée, reset du compteur, preuve fonctionnelle de reprise séparée.

Hypothèses de banc : comparer cadence 30/60 s pour mesures locales et conserver 5 min pour capacité lente ; comparer conservation d'agrégats 5 min et 1 h, sans promettre de capter tous les pics. Seuils et fréquence non validés. Ex. 1000 octets/min × 1440 × 30 = 43,2 Mo par série brute, hors overhead ; agrégation 5 min divise le nombre de points par cinq. Évaluer budget CPU/disque/IO total avec SYS-06/07, pas un nouveau budget arbitraire par composant. Les ressources de supervision elles-mêmes sont mesurées. Préserver les limites existantes avant mesure.

## 8. Qualification et critères

08A inventorier DATA-04, unités, cgroups, API, limites et sources réellement disponibles au HEAD et VPS ; 08B temporalité, mesures et dénominateurs ; 08C contention/quotas/mémoire/OOM, relation SYS-06 ; 08D historique, agrégats, tendances et budget ; 08E qualification isolée et interface SYS-04/05. Sous-lots de recherche, non nouvelles missions.

Matrice proposée (non exécutée) : premier échantillon sans delta, reset boot/invocation, cgroup disparu, compteur régressif, changement de quota, host à 2 vCPU et service limité à 0,25, CPU throttlé malgré CPU hôte disponible, mémoire proche de max mais cache reclaimable, memory.events max sans OOM, OOM local/global, données PSI absentes, pression IO avec CPU idle, oneshot terminé sans memory.current, inode saturé, disque faible, rupture de série, seuil exact, projection périmée, démarrage cyclique vs crash, historique tronqué, permissions refusées, coût de supervision et panne de publication. Vérifier non-régression des services, aucun GET mutateur, pas de stress test sur VPS. Mesurer overhead avec fixtures et environnement isolé. Acceptation : aucune valeur fictive, dénominateurs explicites, preuve et couverture datées, signal de saturation distingué d'alerte de quota, aucun incident sans preuve, budget et rétention validés.

## 9. Passation finale et interface

Les cinq missions SYS-04 à SYS-08 sont maintenant documentées dans #696 ; cela ne signifie pas qu'elles sont développées, testées ou terminées. Ne pas lancer un nouveau chantier de supervision. Avant de passer aux maquettes, relire #695 au HEAD exact, les règles SYS-03 et les captures réelles ; distinguer captures sur API simulée et production. L'interface devrait présenter d'abord synthèse de santé et couverture (fonctionnement/intégrité), état des services et timers, ressources hôte et alertes locales, incidents actifs/résolus avec preuve, détails repliables. Ne pas afficher simultanément tous les compteurs bruts ; préserver l'accès aux preuves sans encombrer l'écran mobile. Une mesure inconnue ne doit pas être affichée comme 0 ; afficher âge et périmètre de mesure. Ne pas ajouter de contrôle de redémarrage, ni promettre que les futurs champs existent déjà. Les décisions de design restent à valider par Mathieu ; pas d'implémentation dans #696.

Limites restantes : historique de ressources longitudinal non disponible/certifié, attribution complète des OOM non reconstruite, tailles par répertoire non exhaustives, tests isolés et contrats futurs non exécutés. Ces points doivent être intégrés aux mandats existants SYS-05 à SYS-08 et ne bloquent pas la recherche d'interface, à condition de signaler les champs futurs et les limites. Les tests et les seuils doivent être validés avant développement. Aucune fusion/déploiement.

**Verdict : recherche SYS-08 approfondie et dossier de passation SYS-04–08 complet pour cette phase. La prochaine étape autorisée est l'étude d'interface, pas la modification de production.**
