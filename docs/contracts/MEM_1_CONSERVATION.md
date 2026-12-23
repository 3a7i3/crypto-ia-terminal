# MEM-1 — Conservation autonome des journées I1

**Statut : prototype hors production, simulation locale, rien n'est installé.** GO de développement de Mathieu le
2026-12-21 (mandat GPT MEM-1). Usage décisionnel : aucun. Ne modifie ni MEM-0, ni I1, I2, I3, B-05, PAPER, Kraken,
l'API ou l'interface. L'extracteur manuel de MEM-0 n'est pas programmé : MEM-1 est un mode distinct, limité aux jours clos.

Code : `research/mem1_conservation/`. Tests : `tests/mem1_conservation/`. Plan : `research/mem1_conservation/PLAN_PRODUCTION.md`.

## 1. Commandes

```
python3 -B -m research.mem1_conservation bench   --out /tmp/mem1-banc       # T01–T17, synthétique, réseau interdit
python3 -B -m research.mem1_conservation private --lot "$LOT" --out /tmp/mem1-prive   # T03 réel et T18, hors Git
python3 -B -m research.mem1_conservation measure --out /tmp/mem1-mesures    # octets, durée, mémoire
```

`unshare -rn` devant la commande retire en plus tout réseau au niveau du noyau. `--out` doit être neuf et hors du dépôt.

## 2. Trois rôles, un stockage

| Rôle | Où (cible) | Lit | Crée | Ne peut pas |
|---|---|---|---|---|
| producteur | VPS, à côté d'I1 | I1 ; `receipts/`, `rejects/`, `waiting/` | `lots/`, `waiting/`, `reports/`, `status/producer/` | valider, écraser, supprimer |
| vérificateur | hors VPS | tout le stockage ; coffre MEM-0 | `receipts/`, `report-receipts/`, `rejects/`, `mirror/`, `replays/`, `status/verifier/` | écraser, supprimer |
| surveillant | troisième lieu | tout le stockage | rien (état et alertes chez lui) | modifier une preuve |

Le stockage n'a ni suppression ni réécriture. Un objet apparaît entier ou pas du tout.

## 3. Ce qui vaut reçu

Jours attendus : de la date initiale (20 décembre 2026) à J−1, du plus ancien au plus récent ; jamais le jour ouvert.
Un reçu n'existe qu'après, dans cet ordre :

1. relecture du lot depuis le stockage ; un seul contenu pour ce jour ;
2. un **unique** `SEALED` du registre I1, égal en taille, SHA-256 gzip, SHA-256 brut et nombre de lignes ; schéma, nature,
   date UTC, ordre et doublons contrôlés par le code de MEM-0 ;
3. registre compatible avec celui du coffre : il le prolonge, ou il en est un état antérieur (celui du coffre est alors
   employé) ; sinon `LEDGER_INCOMPATIBLE` ;
4. **MEM-1-01** : relecture de la révision réellement détenue par MEM-0, scellée, de mêmes empreintes et **attestée**.
   `ACCEPTED` et `NO_OP` ne suffisent jamais ;
5. copie du coffre (`mirror/`) relue : la chaîne jusqu'à cette accession et chaque objet qu'elle nomme (lot, manifeste,
   journée, registre). Le reçu signifie donc « restaurable sans le VPS ni le vérificateur ».

Sans preuve : `AWAITING_PROOF`, octets gardés sous `waiting/`, hors coffre. La preuve revenue, le lot est repris seul,
même si I1 a purgé la source. Révision identique déjà non attestée : `BLOCKED_UNATTESTED_REVISION`, sans réécriture.

**Rapport quotidien (GPT-MEM1-03).** Rattaché une fois, plus tard, sans toucher au reçu du jour. Son reçu exige que le code
d'I1, appliqué aux minutes scellées, redonne exactement les mêmes fichiers JSON et Markdown. Sinon `REPORT_MISMATCH` : pas
de reçu de rapport, version gardée sous `reports/` hors coffre, incident ouvert jusqu'à l'arrivée d'un rapport juste ; les
minutes restent conservées. Schéma inconnu : `REPORT_VERSION_UNKNOWN`, affiché « contenu non vérifié », sans reçu ni
alerte. Une version divergente arrivée après un rapport vérifié est gardée et affichée, sans alerte.

**Chaîne et restauration (GPT-MEM1-02).** À chaque passage, le surveillant relit toute la chaîne distante : suite des
maillons, maillon nommé par chaque reçu et son lien au jour, dernière tête annoncée par le vérificateur. Un maillon perdu
ou altéré est donc vu sans nouvelle exécution du vérificateur (`LINK_LOST`, `LINK_ALTERED`). Le rejeu donne deux résultats
séparés : `current`, qui doit retrouver la tête du coffre (séquence et SHA-256), et `historical`, une coupure plus ancienne.
Seule une tête restaurée devient référence. Les incidents de chaîne et de restauration ne se ferment qu'après une
restauration complète réussie, postérieure à leur ouverture (`RESTORATION_DUE` en attendant). Un vérificateur dont le
coffre ne contient plus un maillon déjà reçu n'ajoute rien (`VAULT_BEHIND_RECEIPTS`).

**Publication atomique (GPT-MEM1-04).** Une accession est écrite sous `tmp/`, mise en lecture seule, synchronisée, puis liée
à son nom définitif : elle apparaît entière ou pas du tout, et un nom existant n'est jamais remplacé (`WRITER_BUSY`). Un
processus tué laisse au plus un reste dans `tmp/`, jamais lu, jamais effacé automatiquement. Le miroir ne reçoit que les
accessions d'une chaîne déjà contrôlée, après leurs objets. Un maillon distant vide ou coupé arrête le vérificateur avant
tout ajout (`MIRROR_INCOMPLETE`, avec le nom et la taille) et le surveillant le nomme (`LINK_INCOMPLETE`). Rien n'est réparé
ni effacé automatiquement : remettre le maillon est une décision humaine, suivie d'une restauration complète.
`MIRROR_DIVERGENT` reste réservé à un maillon entier mais différent.

## 4. États visibles

| État | Sens |
|---|---|
| `VERIFIED` | reçu présent, lot et objet du coffre relus à l'instant du contrôle |
| `NO_RECEIPT` | pas de reçu ; cause non établie, ou déclarée par un rôle et présentée comme telle |
| `LOST` | aucun octet conservé et événement `PURGED` / `PURGED_CAP` d'I1 |
| `CONFLICT` | deux contenus ; les deux gardés ; le jour est bloqué, même déjà reçu |
| `DEGRADED` | octets altérés, ou maillon du reçu perdu ou altéré |

Sauvegarde, couverture et restauration sont trois informations distinctes. Un trou n'est jamais comblé ; trou interne et
minutes hors couverture sont séparés. Une journée non reçue compte « inconnue », pas zéro.

## 5. Reprises et alertes

Producteur à 00:15, 00:30, 01:30 et 05:30 UTC, puis la nuit suivante ; trois copies au plus d'un lot altéré. Surveillant à
01:00 et 06:00. Un incident donne une alerte et un rétablissement, après relecture par le surveillant. Un jour attendu ne
quitte jamais la liste sans être vérifié. Le silence se juge à l'absence de compte rendu depuis 00:00 UTC, sans en
déduire la cause. Ces horaires sont des hypothèses du banc.

## 6. Points à trancher

- **Double `SEALED` identique.** I1 écrit `SEALED` avant de renommer le fichier. S'il s'arrête entre les deux, il scelle de
  nouveau au redémarrage : deux lignes identiques et légitimes (reproduit avec le vrai code). Le mandat exige une entrée
  unique : le jour est refusé, ses octets restent sous `waiting/`. Accepter les doublons strictement identiques est une
  décision à prendre.
- **Révision non attestée.** MEM-0 ne sait pas attester après coup une révision identique. En sortir demande une évolution
  de MEM-0.
- **Rejeu.** Le recalcul MEM-0 relit tout le coffre, avec une limite de 600 s : environ 150 jours pleins au rythme mesuré.

## 7. Limites

- Tout est simulé en local sur données SYNTHETIC. Trois nuits simulées ne valent pas trois dépôts autonomes.
- À prouver sur un vrai stockage distant : création exclusive et refus d'écrasement par les droits, listage complet après
  écriture, durabilité, horloges, accès concurrents, comportement en cas de coupure réseau.
- Producteur et vérificateur appliquent séparément les mêmes règles, avec le même code : un défaut commun reste possible.
- L'exclusion entre vérificateurs suppose un même disque local (`flock`, lien exclusif) ; rien n'est prouvé sur un partage réseau.
- MEM-0 exige un seul coffre écrivain ; deux coffres divergents sont détectés (`MIRROR_DIVERGENT`), pas fusionnés.
- Un registre I1 tronqué avant le premier dépôt n'est pas détectable. Les reçus portent une empreinte, pas une signature.
- Si le surveillant s'arrête, rien ici ne le signale : c'est l'objet de l'alerte d'absence du plan.
- I1 scelle J à la première minute enregistrée ensuite : si I1 s'arrête, J reste `NOT_SEALED_YET` jusqu'à son retour.
