# DATA-03 — Catalogue des données visible dans Stockage

Mission : roadmap données v1, DATA-03 (« réutiliser Stockage et ses lecteurs ;
ajouter provenance, qualité, reprise et fraîcheurs séparées »). Source : catalogue
DATA-01 R2 (25 ensembles D01–D25), revu le 3 décembre 2026.

## Artefact

`docs/catalogue/CAT_DATA_CATALOGUE.json`, schéma fermé `DataCatalogue` 1.0.0, autorité
`DATA_GOVERNANCE_REVIEW`, mode `READ_ONLY`, au plus 64 Kio et 64 ensembles.
Il est produit par `scripts/data_catalogue/build_catalogue.py` à partir du CSV R2,
dont l'empreinte sha256 est consignée dans `source`. Le CSV reste hors du dépôt.

Assainissement : ni chemin de VPS, ni propriétaire, ni droits, ni contenu de
secret. Un test refuse `/home/`, `/srv/`, `/etc/` et les marqueurs de clé.

Chaque ensemble sépare quatre dimensions, sans les fusionner en un score :

| Dimension | Champs |
|---|---|
| Disponibilité | `catalogue_status` (RECENSEE, INACCESSIBLE, NON_RECENSEE), `status_detail` |
| Fraîcheur | `temporal_nature`, `last_production` (texte daté), `observed_at` (relevé) |
| Qualité | `quality.controls`, `quality.result`, `evidence` (V, R, H, U) |
| Reprise | `recovery.*`, `off_vps_copy` (NONE_OBSERVED, OUTSIDE_VPS, UNKNOWN), `profile_p` |

`retention.approved` vaut `null` tant que l'opérateur n'a pas arbitré, et
`decision_status` vaut `PENDING_OPERATOR_ARBITRATION`. Une inconnue reste `null`
et s'affiche « Inconnu », jamais 0 ni vide.

## Lecture

`GET /api/operator/v1/data-catalogue` lit le fichier désigné par
`DATA_CATALOGUE_PATH` (par défaut le fichier versionné, relatif au répertoire de
la release). Lecture bornée, sans lien symbolique, clés dupliquées refusées.
Réponse `Cache-Control: no-store`, avec `catalogue_age_s` calculé à la lecture.
Erreurs 503 : `DATA_CATALOGUE_MISSING`, `_INVALID_ARTIFACT`, `_INVALID_SCHEMA`,
`_FUTURE_TIMESTAMP`. Aucune autre méthode ; aucune écriture.

La fraîcheur du catalogue est une **date de revue**, pas une mesure : la route ne
produit aucun FRESH/STALE. Les volumes mesurés restent dans `/storage` et
`/storage-inventory`, inchangés.

## Vue

Carte « Catalogue des données » sous les deux cartes Stockage existantes.
Résumé (ensembles sans copie hors VPS observée, inaccessibles, décisions P
attendues), un volet par ensemble, provenance repliable. Une panne de lecture
retire toutes les valeurs. Rafraîchissement toutes les 5 minutes.

## Limites et hors périmètre

- « Aucune copie observée » ne prouve pas l'absence de copie ailleurs.
- Le catalogue ne mesure rien en direct et n'ouvre aucun fichier de données.
- Aucune purge, durée de conservation, export ou droit n'est décidé ici (DATA-02, DATA-04).
- Déploiement : nouvelle release et GO séparé. La production (P7) n'est pas `main`.

Rollback : revert de la PR.
