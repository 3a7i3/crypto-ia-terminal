# MEM-0 — Coffre scientifique et recalcul historique versionné (EX-MKT-02)

**Statut : prototype hors production, source seulement.** GO conditionnel de réalisation de Mathieu le 2026-12-21 06:30Z
(contre-expertise GPT, corrections GPT-MEM-01 à 03). Aucune installation, aucun service, aucun bucket, aucun accès VPS
par un agent. Rien ne modifie I1, I2, I3, B-05 ou PAPER. Usage décisionnel : aucun.

Code : `research/ex_mkt_02_mem0/`. Extracteur autonome à lancer par l'opérateur : `research/ex_mkt_02_mem0/vps/extract_readonly.py`.
Tests : `tests/ex_mkt_02_mem0/` (données SYNTHETIC produites par le vrai code I1 et les vrais pilotes Kraken en mode dry-run).

## 1. Question

Avec les seules informations connues à une date donnée, quel résultat peut-on reproduire, et comment le prouver plus tard
sur un autre hôte ?

## 2. Chaîne

| Étape | Où | Ce qui est fait | Ce qui n'est jamais fait |
|---|---|---|---|
| M1 extraction | VPS, par l'opérateur | lecture seule, compte opérateur (refus en root), un seul fichier écrit (`--out`, O_EXCL) : jours I1 scellés présents, jour ouvert coupé à la dernière ligne complète, registre I1, rapports ; ou liste des tranches Kraken scellées + tranche témoin | écrire ailleurs, suivre un lien symbolique, escalader, deviner un jour absent |
| M2 coffre | poste de l'opérateur | objets originaux immuables (0400, adressés par SHA-256, archive d'origine comprise), accession chaînée (`predecessor_sha256`), `t_known` | réécrire un objet, accepter une partie d'un lot |
| M3 recalcul | poste de l'opérateur | dernière révision connue à `as_of` ; rapport I1 quotidien réutilisé tel quel + description par journée | remplir une minute, regrouper des journées comme indépendantes |
| M4 témoin Kraken | règle dans le code, rejeu hors ligne | tirage déterministe publié avant les données, contrôle contre la liste extraite, rejeu 1 Hz du carnet (CRC32) et vérification des trades | reconstruire une file d'attente |
| M5 restauration | répertoire neuf, `python3 -I` | copie, `verify`, recalcul, comparaison au rapport de référence | accepter un objet altéré ou manquant |

## 3. Six temps (GPT-MEM-02)

| Temps | Source | Statut |
|---|---|---|
| `t_src` | horodatage exchange | I1 : histogrammes par couple et minute seulement ; CSV : absent |
| `t_rcv` | réception hôte collecteur | I1 : histogrammes d'âge seulement ; Kraken : `recv_wall_ns` par trame |
| `t_avail` | lecture possible par un consommateur | **non enregistré : null**. Ni `SEALED` ni l'extraction ne le prouvent |
| `t_sealed` | événement `SEALED` du registre I1 (horloge VPS) | octets scellés, pas une disponibilité |
| `t_known` | acceptation dans le coffre (horloge du poste) | **seul temps de coupure** ; postérieur à la réalité, jamais antérieur ; ne recule jamais (`CLOCK_REGRESSION`) |
| `t_decision` | décision historique | non applicable : `decision_reproduction = NOT_CLAIMED` |

L'instant d'extraction (`extracted_at_ms`, horloge VPS non attestée) est gardé comme borne descriptive, jamais comme `t_avail`.

## 4. Règles du coffre

- Un coffre a une seule nature (`OBSERVATION` ou `SYNTHETIC`) ; un lot ou une minute d'une autre nature : `NATURE_MISMATCH`.
- Un lot est accepté entier ou refusé entier : fichier non listé, empreinte fausse, chemin dangereux, membre non régulier → `BUNDLE_CORRUPT` ; rien n'est écrit.
- Minutes I1 : schéma `meo-observatory-minute/1` seulement (`UNKNOWN_SCHEMA_VERSION` sinon), ligne canonique, minutes strictement croissantes (`DUPLICATE`), `decision_use=false`, dernière ligne complète.
- Même contenu : `NO_OP`. Jour ouvert qui grandit : `EXTENSION`. Jour ouvert puis scellé avec le même préfixe : `SEAL`. Registre I1 prolongé : `EXTENSION`.
- Contenu différent sans préfixe : `CONFLICT`, sauf correction déclarée par l'opérateur (`--correct CLÉ=motif`) → `CORRECTION`, nouvelle révision ; l'ancienne reste lisible et tout résultat antérieur reste reproductible bit à bit.
- Jour scellé : `SEALED` du registre I1 au même SHA → `ledger_sealed=true` et `t_sealed` ; `SEALED` du même jour à un autre SHA → `SEALED_HASH_MISMATCH`.
- Objet et accession : écrits sous `tmp/`, synchronisés, puis liés à leur nom, sans remplacement possible (GPT-MEM1-04). Un reste dans `tmp/` n'est ni lu ni effacé. Accession vide ou coupée : `CHAIN_BROKEN:ACCESSION_INCOMPLETE`.
- Tranche Kraken : sceaux et SHA par trame (code de rejeu existant), nature cohérente, première réception dans les 20 min suivant l'identifiant de tranche (`SLICE_ID_TIME_MISMATCH`).

## 5. Rapport recalculé (GPT-MEM-01 et 03)

- Journées acceptées au fur et à mesure : une journée partielle (ex. 213 minutes) est décrite et marquée `PARTIAL_DAY` (< 90 % de 1 440) ; un jour ouvert est `OPEN_DAY` et ses minutes futures sont « pas encore connues », pas manquantes ; un extrait CSV n'est attendu que sur sa propre fenêtre.
- Minutes absentes : plages listées, cause `NOT_RECORDED_CAUSE_UNKNOWN`, jamais remplies.
- Segments de politique (hash par minute pour I1 ; carte plateforme→politique pour le CSV) ; `POLICY_CHANGE_WITHIN_DAY`.
- Par journée : fraîcheur des places actives, par plateforme, par couple, par heure UTC, numérateur/dénominateur ; intervalle 95 % par bootstrap de blocs de 5 min **dans la journée** (graine fixe) ; autocorrélation minute.
- Entre journées : `inference = NOT_PERFORMED` ; hypothèses nécessaires listées et non testées.
- `result_sha256` = SHA-256 du résultat canonique ; l'enveloppe porte la tête du coffre à `as_of`, le SHA de chaque fichier de code utilisé (dont le rapport I1 réutilisé) et la version de Python (informative).

## 6. Limites

Horloges VPS et poste non attestées ; I1 HISTORICAL (ruptures indémontrables) ; CSV dérivé (ni motif des `other`, ni hash de politique) ;
Kraken spot BTC/USDT top 10 (pas de perpétuel, pas de file) ; la lecture de `/srv/cat-meo/captures` (0700, `cat-meo`) n'est pas possible
au compte opérateur : l'extracteur s'arrête (code 3), une décision d'accès en lecture est nécessaire ; aucune garantie de continuité
au-delà de ce que les fichiers prouvent.
