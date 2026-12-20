# MEO_OBSERVATORY_01 — Observatoire temporel MEO (EX-MKT-01 I1)

**Statut : source seulement, non installé.** GO de développement Mathieu 2026-12-20 05:04Z (contre-expertise GPT,
décisions 1–4, point bloquant EX-MKT-I1-01). Aucun usage décisionnel. Ne modifie ni le collecteur, ni l'API,
ni l'interface, ni B-05, ni PAPER.

Code : `observability/meo_observatory/`. Tests : `tests/meo_observatory/`. Banc hors CI : `research/ex_mkt_01_i1/`.
Modèles systemd non installés : `deploy/meo_observatory/`.

## 1. Rôle

Mesurer en continu, par plateforme et par actif, la qualité temporelle de réception des carnets perp publiés par le
collecteur de profondeur : disponibilité fraîche, silences, réception seule, retard de la source, écart réception − source,
âge à la lecture, nouvelles versions, ruptures prouvées. Les imperfections sont mesurées et rendues visibles ; elles ne
bloquent pas les mesures des autres plateformes.

## 2. Entrée : deux formats stricts, choisis par configuration

| | `HISTORICAL` | `B03` |
|---|---|---|
| Producteur | `observability/perp_depth.py` de `d5049bd` (SHA-256 `eddd219b…638cd`, observé sur l'hôte en P5) | `observability/perp_depth.py` de `main` (V04-FINAL / B-03) |
| Racine | exactement `{published_ms, assets}` | exactement `{published_ms, assets, stats}` |
| Ligne OK | exactement `status, bid, ask, spread_bp, buy, sell, exchange_ms, received_ms` | idem + `book_ref` (contrôlé par la règle stricte du lecteur API), `since_ms`, `fresh_at_receipt` |
| Ligne non OK | exactement `{status: <nom d'exception>}` | `status` ∈ `SAFE_REASONS`, champs ⊆ `phase, since_ms, error_ms, attempt, exhausted` |
| Verrou producteur | **aucune garantie** (`lock_guarantee: NONE`) | **obligatoire** : inode lu verrouillé, sinon `UNLOCKED` (rien n'est observé) |
| Identité d'observation | `(received_ms, exchange_ms)` : limitée, deux versions identiques sur ces deux temps sont confondues | `book_ref` = `(session, génération, séquence)` |
| Versions exhaustives | non disponibles (`null`) | `séquence` : nombre exact de versions publiées entre deux lectures OK consécutives d'une même session. `within_minute` = versions datées dans la minute (deux lectures OK consécutives dans la même minute) ; `spanning` = delta prouvé mais non daté à la minute (après un trou, une lecture non OK ou une frontière de minute), avec `[from_ms, to_ms]` ; `complete=false` dès qu'une lecture de la minute n'a pas vu la séquence. Aucun volume n'est réparti arbitrairement ; total = within + spanning |
| Ruptures | **non démontrables** (`breaks: null`) : aucun trou n'est attribué à un redémarrage | changement de session, de génération, recul de séquence |
| Compteurs | non publiés (`counters: null`) | delta par minute de `connects, arrivals, accepted, rejected, errors` ; `COUNTER_RESET` si un compteur recule |
| Usage | observation expérimentale, aucun usage décisionnel | aucun usage décisionnel en I1 |

Un document qui ne satisfait pas le format configuré est refusé pour cette lecture (`FORMAT_MISMATCH` ou `INVALID`).
**Un document B-03, même invalide, n'est jamais accepté comme historique.** Une ligne B-03 invalide reste `INVALID_ROW`
dans un document B-03. Les prix ne sont jamais conservés.

## 3. Trois temps, trois notions

- `t_src` = `exchange_ms` (horloge de l'exchange, peut manquer) ; `t_rcv` = `received_ms` (horloge de l'hôte du collecteur) ;
  `t_read` = instant de lecture de l'observatoire (même hôte).
- `t_rcv − t_src` est l'**écart réception − source** : horloge de l'exchange + délai de publication + réseau. **Ce n'est pas une latence réseau.**
- **Observation** : nouvelle version vue par l'échantillonneur à 1 Hz (identité changée). Relire la même version n'ajoute rien.
  Les écarts réception − source ne sont comptés que sur les nouvelles versions : aucune observation n'est multipliée.
- **Disponibilité** : état de chaque couple à chaque lecture (§5). C'est un échantillon systématique à 1 Hz.
- **Qualification** : ce que le format prouve (§2). Fréquence échantillonnée (`new_observations_sampled`) ≠ fréquence exhaustive (`versions_exhaustive`, B-03 seulement).

## 4. Conventions

Durées en ms entières. Histogrammes à classes fixes `[0,1,2,5,10,20,50,100,200,500,1000,2000,5000,10000,20000,60000,+∞[`,
symétriques pour les valeurs négatives, publiés en lignes `[bas, haut, effectif]` (`null` = non borné). Quantile = classe
qui contient le rang `⌈q·n⌉`, publié comme intervalle, absent si `n < 20`. Seuil de fraîcheur = `MAX_AGE_MS` du
collecteur (2 000 ms, borne inclusive comme le lecteur API). Inconnu = `null` + raison, jamais 0.

## 5. États

Lecture (publication) : `OK`, `MISSING`, `UNREADABLE`, `OVERSIZE`, `INVALID`, `FORMAT_MISMATCH`, `UNLOCKED` (B-03),
`PUBLICATION_STALE` (âge de publication > 2 000 ms), `PUBLICATION_FUTURE`. Un recul de l'horloge locale est compté
(`clock_regressions`) et rien n'est observé ; un saut en avant de plus de 1 s par rapport à l'horloge monotone est compté
(`clock_steps`). Seules les lectures `OK` rendent les couples observables.

Couple, à chaque lecture observable : `FRESH` (âge réception ≤ 2 000 et âge source ≤ 2 000), `RECEIPT_ONLY` (pas
d'horodatage source), `LAGGED_SOURCE` (réception fraîche, source > 2 000), `SILENT` (âge réception > 2 000),
`SOURCE_AFTER_RECEIPT` (`t_src > t_rcv`), `FUTURE_ROW` (`t_rcv > t_read`), `NOT_OK` (avec le motif du producteur),
`INVALID_ROW`, `NO_ROW`.

## 6. Politique des plateformes

`meo-venue-policy/1`, publiée avec son SHA-256 dans chaque enregistrement : Binance USDM et Bitfinex `EXCLUDED_POLICY`
(doctrine 2026-12-16), les six autres `ACTIVE`. Une plateforme exclue reste observée sur sa propre ligne ; elle n'entre
jamais dans les dénominateurs par actif et n'est ni couverte ni indisponible. **Exclusion volontaire ≠ indisponibilité.**
La tuple `VENUES` du collecteur n'est pas modifiée.

## 7. Sorties (sous la base, `/var/lib/cat-meo-observatory` par défaut)

| Fichier | Schéma | Contenu | Rétention |
|---|---|---|---|
| `minutes/AAAAMMJJ.jsonl` → `.jsonl.gz` | `meo-observatory-minute/1` | une ligne par minute UTC fermée | 7 jours |
| `reports/AAAAMMJJ.{json,md}` | `meo-observatory-daily/1` | rapport J−1 | 30 jours |
| `current.json` | `meo-observatory-current/1` | dernière lecture, états par couple, archive, processus | remplacé toutes les 10 s |
| `ledger.jsonl` | — | `SEALED`, `PURGED`, `PURGED_CAP`, `TRUNCATED_PARTIAL_LINE`, `DUPLICATE_MINUTE` avec empreintes | conservé (~300 o/jour) |

Enregistrement minute : `minute_start_ms`, `nature` (`OBSERVATION` | `SYNTHETIC`), `input_format`, `lock_guarantee`,
`identity`, `decision_use: false`, `policy`, `reads` (tentatives, états, reculs, sauts), `publication_age_ms`, `counters`,
`coverage.by_venue` et `coverage.by_asset` (lectures fraîches / observables / tentées), `pairs[venue][asset]` (politique,
lectures observables, états, motifs non OK, nouvelles observations échantillonnées, sans source, source invalide,
inversions de source, histogramme écart réception − source, histogramme âge à la lecture, versions exhaustives, ruptures).

Couverture publiée par actif (plateformes actives) et par plateforme, toujours en numérateur / dénominateur.

## 8. Bornes et intégrité

- Minute en cours non archivée à l'arrêt (déclarée `abandoned_minute_start_ms`) ; minute déjà archivée refusée (`DUPLICATE_MINUTE`).
- Ligne partielle laissée par un arrêt brutal tronquée au redémarrage, avec trace au registre.
- Jour scellé en gzip déterministe (mtime 0) ; empreintes du gzip et du brut au registre.
- Plafond dur 100 Mio commun, découpé en budgets : rapports min(4 Mio, plafond/8), registre min(256 Kio, plafond/16), données = reste. Minutes : purge du jour scellé le plus ancien, sinon `SATURATED DATA_BUDGET` et minutes perdues comptées. Scellement borné par le budget données (sinon jour brut conservé, `SATURATED SEAL_BUDGET`, nouvel essai après 1 h). Rapport refusé (`REPORT_BUDGET_EXCEEDED`, code 3, rien écrit) s'il dépasse son budget. Registre plein : aucune purge sans trace (`SATURATED LEDGER_BUDGET`). Usage et saturation exposés dans `current.json`.
- Mémoire : rapport et scellement lus ligne à ligne (≈ 23 Mio RSS pour un jour de 34 Mo brut, contre 262 Mio en 55c8496).
- Un seul écrivain par base (verrou `.writer`).
- Aucune interpolation : une minute sans enregistrement est `NOT_RECORDED_CAUSE_UNKNOWN` dans le rapport.
- Aucun flux brut de marché stocké (doctrine 2026-12-16).

## 9. Limites (voir aussi le rapport de livraison)

Horloge locale (chrony) non mesurée en I1 ; échantillonnage 1 Hz ; identité historique limitée ; sémantique de
`timestamp` propre à chaque exchange (heure moteur, envoi ou absente) ; l'observatoire mesure ce que le collecteur publie,
pas ce que l'exchange émet.
