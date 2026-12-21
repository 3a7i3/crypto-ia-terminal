# MEO_RECOVERY_01 — reprise autonome du collecteur de profondeur (EX-MKT-01 I2)

Statut : source seulement (PR brouillon). Aucun déploiement. Le producteur en service (d5049bd) n'est pas concerné ;
I2 se greffe sur le collecteur B-03 du dépôt et attend sa qualification.

## Garanties
1. **Plus d'abandon.** Après la rafale de démarrage (t, t+1 s, t+4 s), une plateforme est réessayée avec recul
   exponentiel ; elle reprend dès son retour, sans rotation de 6 h. Les lignes de `books.json` gardent
   `attempt` 1..3 / `exhausted` (sémantique de la rafale, lecteur inchangé).
2. **Borne effective (GPT-I2-01).** Une *tentative* = un nouveau client + un `load_markets`. Au plus
   `ATTEMPTS_PER_HOUR` = 12 tentatives par plateforme sur toute heure glissante, rafale et recréations incluses
   (fenêtre glissante appliquée avant chaque tentative). Recul = min(300 s, 5 s × 2^k) × (1 + U[0 ; 0,2]) :
   l'aléa ne fait qu'allonger, le plateau est ≥ 300 s. k revient à 0 après 10 min sans échec.
   *Requêtes réseau* : une tentative = 1 `load_markets`, soit R_v requêtes HTTP publiques selon la plateforme
   (R_v **à mesurer**, dépend de ccxt) ; s'y ajoute au plus 1 contrôle de catalogue par 30 min et par plateforme
   tant qu'un couple est absent. Borne REST : ≤ (12 + 2) × R_v par heure et par plateforme. Les réabonnements
   WebSocket d'un couple suivent leur propre recul (5 s → 300 s).
3. **Reprise ciblée.** Expiration, erreur réseau ou carnet invalide d'un couple : nouveau `watch` du seul couple
   après recul ; sur expiration, `un_watch_order_book` d'abord (sauf kucoinfutures et bitfinex, sans un_watch).
   Un retard de source ou une absence de message ne déclenchent rien.
4. **Recréation du client** sur preuve seulement : tous les couples vivants en échec ≥ 2 fois de suite sans
   carnet valide (`ALL_PAIRS_FAILING`), ou, pour kucoinfutures/bitfinex, un couple en expiration 3 fois de suite
   (`PAIR_STALLED`), au plus une par 10 min glissantes (refus comptés `recreations_deferred`).
5. **Époque (GPT-I2-02).** L'époque est invalidée *avant* toute attente d'annulation ou de fermeture de l'ancien
   client ; tout carnet livré ensuite est rejeté (`late_rejected`) et jamais publié.
6. **book_ref.** Une `BookIdentity` par couple pour tout le processus : recréation d'observateur ou de client =
   génération + 1, même session, séquence continue ; aucun `book_ref` réémis. Le contrat I1 (versions non datées
   à la minute après interruption, totaux conservés) est respecté.
7. **Huit plateformes.** Toutes restent actives ; la politique d'analyse (6) n'est pas modifiée.

## recovery.json (`meo-recovery/1`)
Fichier séparé à côté de `books.json`, remplacé atomiquement à chaque publication, sans verrou (diagnostic, hors
contrat B-03). Par plateforme : `state`, `epoch`, `connect_attempts`, `connect_failures`, `attempts_last_hour`,
`attempts_bound_per_hour`, `window_waits`, `backoff_k`, `next_attempt_in_ms`, `client_recreations`,
`last_recreation_reason`, `recreations_deferred`, `catalog_reloads`, `catalog_errors`, `late_rejected`, `tasks`,
`connections`. Par couple : `attempts`, `recoveries`, `errors`, `consecutive_failures`, `absent`, `retry_k`,
`time_to_first_valid_ms`, `time_to_first_fresh_ms` (premier carnet valide ≠ première observation fraîche),
`unavailable_ms`, `down`. Aucun prix, aucun secret.
