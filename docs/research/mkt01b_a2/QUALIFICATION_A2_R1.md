# MKT-01B-A2-R1 · Qualification corrective de la PR #698

Mandat : GO opérateur du 2026-12-15 22:57Z, après la contre-expertise GPT de `beaa701`.
Portée : source et tests seulement. Aucune fusion, installation, intervention VPS, suppression de minuterie,
ni modification de stratégie, de seuil ou de risque.
Qualification des constats : **V** vérifié, **I** inféré, **U** inconnu, **P** proposé.

## Verdicts

| Point | Verdict | Résumé |
|---|---|---|
| A01 | LEVÉ (V) | Six statuts distincts. `--strict` est utilisé par le tick seul ; la minuterie de :07 garde le code 0. |
| A02 | LEVÉ (V) | 8/8 cas testés. Le statut de copie et le contexte utilisé sont séparés. |
| A03 | LEVÉ dans le périmètre (V) ; preuve historique partielle (U) | L'état admis pour T=10:00 a été reçu à 09:55:11. Une garde rejette tout état reçu après T. |
| A04 | LEVÉ (V) | Verrou, copie atomique, reprise après SIGKILL, aucune ligne en double. La minuterie reste en place. |
| A05 | PROPOSÉ (P) | Contrat ci-dessous, à valider par le domaine Système. `pilote-health` n'est pas modifié. |
| A06 | QUALIFIÉ (V) ; conséquences PAPER non simulées (U) | Code corrigé : 3 840/3 840 reproduits et sortie canonique identique au code historique. |
| Défaut supplémentaire | CORRIGÉ (V) | `STEP=ARCHIVE` (beaa701) n'existe pas dans `pilote_health.STEPS`. |

Le défaut supplémentaire : si le service s'arrête pendant la copie, l'enregistrement de santé est refusé et l'échec devient invisible.

## A01 · Résultat réel de l'archivage

Constat GPT reproduit (V) sur `beaa701`. Un registre source absent donnait `MDL-ARCHIVE-OK`. Une empreinte fausse donnait aussi `MDL-ARCHIVE-OK`, avec `sha_mismatch=1` et le code 0.

Correction dans `mdl_collect.cmd_archive` : `status` ∈

| Statut | Code `--strict` | Sens |
|---|---|---|
| `OK` | 0 | Au moins un état copié, aucune anomalie. |
| `UP_TO_DATE` | 0 | Rien de nouveau, aucune anomalie. |
| `SOURCE_ABSENT` | 3 | Registre du producteur introuvable. |
| `INTEGRITY_ERROR` | 4 | Empreinte source fausse, ou copie d'archive fausse mise en quarantaine puis recopiée. |
| `PARTIAL` | 5 | Fichier du registre absent, ou ligne de registre illisible (source ou archive). |
| `LOCKED` | 6 | Verrou non obtenu en 120 s : aucune écriture. |

L'absence d'état admissible n'est pas un statut de copie : elle se juge par décision (A02).

Compatibilité :
- Sans `--strict`, la commande sort toujours avec le code 0. La minuterie installée n'est donc pas modifiée.
- La ligne `MDL-ARCHIVE-OK` reste écrite pour `OK` et `UP_TO_DATE`. Tout autre statut écrit `MDL-ARCHIVE-DEGRADED status=…`.
- Le retour Python garde les quatre compteurs historiques. Il y ajoute `status`, `repaired`, `ledger_invalid_lines`, `source_invalid_lines`, `latest_bucket_start_ms` et `total`.
- Le test existant compare désormais seulement les quatre compteurs historiques, plus le statut.

## A02 · Échec d'actualisation et archive précédente

Le tick lit toujours `~/mdl/archive/meo-states`. La validité est jugée décision par décision par `inputs._meo_at` : tranche finie avant ou à T, âge d'au plus 600 s, réception avant ou à T. Elle n'est jamais jugée sur le statut de la copie. Le journal des décisions garde déjà l'état utilisé : `meo_state.file`, `sha256`, `bucket_start_ms`. Son schéma n'est pas modifié.

Cas testés dans `tests/test_mkt01b_a2.py` (V) :

| Cas | Résultat |
|---|---|
| Archive vide | UNKNOWN |
| Archive antérieure valide + copie `SOURCE_ABSENT` | VERIFIED : la tranche 09:55 est déjà archivée |
| Archive antérieure périmée (fin 09:45) | UNKNOWN par l'âge |
| Archive partiellement corrompue | `SHA_MISMATCH`, repli sur 09:50 |
| Copie interrompue (fichier à moitié écrit, ligne tronquée) | Avant reprise : repli et `LEDGER_LINE_INVALID`. Après reprise : quarantaine, recopie, 09:55 |
| Empreinte source fausse | Jamais copiée |
| Doublon avec repli admissible | `DUPLICATE_BUCKET` ×2, repli sur 09:50 |
| Doublon sans repli | UNKNOWN |

Correction associée : `load_meo_states` arrêtait le tick sur une ligne de registre tronquée (`json.loads`). Il la refuse maintenant avec le motif `LEDGER_LINE_INVALID`.

## A03 · Causalité

Horodatages (V : extrait du 15/12, 62/62 états) :

| Grandeur | Définition | Exemple, tick de 10:02 |
|---|---|---|
| Fin théorique de tranche | `bucket_start + 300 s` | tranche 09:55 : 10:00:00 |
| Production / réception | `received_ms`, dans la tranche (`seal_state` : `bucket = received // 5 min`) | 09:55:10,6 à 09:55:11,3 |
| Publication (registre source) | quelques ms après la réception (écriture atomique) | ≈ 09:55:11 |
| Disponibilité dans l'archive | `archived_ms` (nouveau, A2) | 10:02:0x |
| `as_of_ms` (T) | clôture de la bougie 1h | 10:00:00 |
| Heure réelle du calcul (D) | début du service (journald) | 10:02:03 (20/20 ticks réguliers) |
| Décision effective | ordre PAPER posé avec `placed_ms = T` et rempli sur les bougies suivantes | — |

Le cas cité par la contre-expertise est la tranche 10:00 :
- elle est scellée à 10:00:11 et copiée à 10:02 ;
- elle n'est **jamais** admise pour T = 10:00, car sa fin théorique (10:05) est postérieure à T ;
- l'état admis est la tranche 09:55, reçue à 09:55:11 (≈ 289 s avant T) et archivée avant D.

Le test `test_a03_tick_at_1002_uses_bucket_received_before_as_of` le reproduit.

Condition d'admissibilité causale :

    received_ms ≤ T  et  fin de tranche ≤ T  et  T − fin ≤ 600 s  et  archived_ms ≤ D

- Les trois premières conditions sont maintenant appliquées par le code (garde `received_ms` ajoutée, V).
- La quatrième est garantie en exploitation par l'ordre du script : copie, puis calcul.

Rejeux historiques (U, limite) :
- Les registres actuels n'ont pas d'horodatage de mise à disposition.
- Le banc MKT-01B reconstruit cette disponibilité à partir de journald (J) et de l'heure de naissance des fichiers (B). Les niveaux M et R restent des bornes faibles.
- `archived_ms` est écrit pour chaque nouvelle ligne d'archive. Les rejeux futurs pourront exiger `archived_ms ≤ D`.
- Les lignes antérieures n'ont pas ce champ : leur disponibilité ne se prouve que par J ou B.
- Proposé (P) : un paramètre `available_by_ms` dans `build_cases`, pour les rejeux. Lot séparé, non fait ici.

Limite résiduelle (I) :
- L'ordre PAPER est posé à T, mais le calcul a lieu à D, soit environ 2 min plus tard.
- Le remplissage s'évalue sur des bougies postérieures à T. Ce décalage est hérité et ne vient pas d'A2.

## A04 · Concurrence avec la minuterie de :07

- Un verrou `flock` sur `dst/.archive.lock` sérialise le tick et la minuterie. Le délai est de 120 s, puis le statut devient `LOCKED`, sans écriture.
- La copie est atomique (`.tmp`, `fsync`, `rename`). Le registre est écrit en une seule opération avec `fsync`, et une ligne tronquée n'est jamais recollée.

| Épreuve | Résultat (V) |
|---|---|
| 4 processus simultanés, 60 états | 60 copies au total, 60 lignes uniques, aucun rejet |
| Verrou tenu | `LOCKED`, aucune écriture ; reprise `OK` |
| SIGKILL à 50, 100 et 150 ms sur 300 états | Avant reprise : fichiers copiés sans ligne de registre, un `.tmp` résiduel. Après reprise : 300 lignes uniques, 300 états admis |

Mesure manuelle de la dernière épreuve : 31 puis 258 fichiers, 0 ligne, 1 `.tmp`.

Minuterie de :07 : **conservée**. Sa responsabilité est la conservation scientifique : le producteur purge ses états à 7 jours, et seule l'archive les garde.
- Consommateurs identifiés dans le dépôt : le tick (`--meo-states`), `bench`/`paper` en lecture, `install.sh` (unités).
- Inconnu (U) : un consommateur hors dépôt sur le VPS. Son retrait exige un inventaire VPS et un GO distinct.

## A05 · Proposition de contrat pour le domaine Système (P)

Aucune modification de `pilote-health` ici. Proposition à valider dans le chantier SYS-05/SYS-06 : un bloc facultatif `meo_context` dans `last_run`, ou un fichier passif `meo-archive-health.json` écrit par le tick.

```json
{
  "schema": "meo-archive-health/1",
  "tick_started_at": "2026-12-16T10:02:03Z",
  "as_of": "2026-12-16T10:00:00Z",
  "refresh": {"status": "OK", "exit_code": 0, "copied": 1, "already": 287, "missing": 0,
              "sha_mismatch": 0, "repaired": 0, "ledger_invalid_lines": 0, "lock_wait_s": 0.0,
              "latest_bucket_start": "2026-12-16T10:00:00Z"},
  "load": {"states": 288, "rejected": {"DUPLICATE_BUCKET": 0, "SHA_MISMATCH": 0, "MISSING": 0,
                                       "LEDGER_LINE_INVALID": 0, "SCHEMA_OR_BUCKET_MISMATCH": 0}},
  "context": {"status": "VERIFIED", "bucket_start": "2026-12-16T09:55:00Z", "received_at": "2026-12-16T09:55:11Z",
              "age_s": 0, "file": "20261216/meo-market-state-20261216T0955Z.json", "sha256": "…"},
  "abstentions": {"MEO_CONTEXT_UNKNOWN": 0}
}
```

Règles :
- `refresh.status` ne colore jamais à lui seul la synthèse : un `SOURCE_ABSENT` avec un contexte `VERIFIED` est un incident de copie, pas un contexte invalide.
- `context.status = UNKNOWN` porte un motif : `NO_STATE`, `TOO_OLD`, `DUPLICATE_ONLY` ou `RECEIVED_AFTER_AS_OF`.
- L'âge se calcule par rapport à T, pas à l'heure d'affichage.
- Écriture atomique, producteur passif, lecture GET seule.

## A06 · Qualification comparative

Banc MKT-01B (`unshare -n`, `python3.11 -I`, extrait du 15/12, SHA `af0e9365…`). Il a été rejoué avec le **code corrigé** de cette PR, en deux passages (ordre normal et inversé).
- Les deux passages sont identiques. Sortie canonique `89449c45…`, **identique à celle du code historique `b1412b66`**.
- Les corrections (garde `received_ms`, `DUPLICATE_BUCKET`, registre tolérant) ne modifient donc aucune décision ni aucun scénario sur ces données. Aucun doublon n'est présent : 254 lignes en archive, 256 en source.
- Ressources : environ 241 s CPU et 122 Mio par passage.

| Scénario (disponibilité simulée à D) | Contexte S-ADV-1M | Décisions S-ADV-1M (640) |
|---|---|---|
| TÉMOIN : archive de :07 vue à D (ancien calendrier) | 20/20 heures UNKNOWN | 640 ABSTAIN `MEO_CONTEXT_UNKNOWN` |
| A2 : copie dans le tick, avant D | 20/20 VERIFIED, 0 tranche future | 608 NO_ENTRY, 32 ENTER_LONG |

Autres mesures :
- Témoin contre journal réel : 3 840/3 840 `REPRODUIT_INTEGRAL`.
- Changements de signal : 608 ABSTAIN deviennent NO_ENTRY, 32 ABSTAIN deviennent ENTER_LONG. Il reste 0 abstention MEO.
- Les 32 entrées concernent 4 actifs, sur des heures consécutives : MANA 16, ETH 8, DOGE 4, FARTCOIN 4. Ce sont les mêmes signaux que S-ADV-1 (2 560/2 560 égalités).
- Les 5 autres stratégies sont inchangées.

Conséquences PAPER : **non simulées (U)**.
- Les 32 signaux passeraient par `try_open` : capital commun, positions maximales, corrélation, liquidité, bancs.
- Signaux répétés sur un même actif : (I) une position déjà ouverte en absorberait la plupart.
- Mesurer ces conséquences demande un rejeu du carnet PAPER depuis l'état du 15/12 00:00. C'est un lot séparé, proposé.
- Aucun réglage n'a été fait pour augmenter le nombre de trades.

## Tests

- `tests/test_mkt01b_a2.py` : 15 tests.
- `tests/test_decision_lab.py`, `tests/test_pilote_health.py` : 81 passés au total avec le fichier ci-dessus (py3.13).
- Fichiers de tests du domaine (decision, pilote, paper, mdl, meo) : 14 échecs, **identiques avant et après** le changement (environnement local, hors domaine).

## Retour arrière

- Revenir au commit précédent de la branche.
- Aucune donnée n'est migrée : `archived_ms` est un champ ajouté et ignoré par les lecteurs. `.archive.lock` et `.quarantine/` peuvent rester.
