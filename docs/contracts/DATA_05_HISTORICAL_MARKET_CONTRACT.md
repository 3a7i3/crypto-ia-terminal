# DATA-05 — Requalification historique du catalogue marché #535

Mission : roadmap données v1, DATA-05 (« corriger uniquement la cause établie par
DATA-01 ; aucune fabrication de fraîcheur »).

## Cause établie (DATA-01, V)

`/api/operator/v1/market` sert `cryptoradar_market_snapshot.json` (sha256
`aed28d3835188b4722ac0abb697ad62d2ba75519f043f5553518953398117501`, mode 0444) :
le catalogue figé de #535, construit sur des DecisionPackets jusqu'au
2026-10-29T05:32:36Z et publié le 2026-10-31. Aucun producteur courant ne le met
à jour ; l'API le classe STALE à juste titre. Le défaut n'est pas la fraîcheur
mais l'absence de qualification : l'interface le présente comme un marché courant
périmé, alors qu'il est historique par intention.

## Correction

- `docs/catalogue/HISTORICAL_PUBLICATIONS.json` : déclaration revue, une seule
  publication (#535, ensemble D04 du catalogue DATA-03), `HISTORICAL_FROZEN`.
- `GET /api/operator/v1/market-publication` : calcule le sha256 des octets
  réellement servis par `/market` (lecture bornée, sans lien symbolique) et ne
  répond `HISTORICAL_FROZEN` que sur égalité exacte. Sinon `UNDECLARED`.
  Erreurs 503 : `MARKET_PUBLICATION_REGISTRY_INVALID`,
  `MARKET_PUBLICATION_ARTIFACT_UNAVAILABLE`.
- Vue Direction, section Marché : bandeau « Publication historique gelée (#535) »
  si la déclaration correspond aussi au `generated_at_utc` affiché. Rien sinon.

## Invariants

- `/market` est inchangé : mêmes clés, même classement STALE. Un client à schéma
  fermé (dont le bundle web de production) n'est pas cassé par cette route.
- L'artefact n'est ni modifié, ni republié, ni régénéré.
- Un octet différent rend la publication `UNDECLARED`.
- Aucun producteur, observateur ou agent n'est modifié (MOC hors périmètre).

## Réception (après GO de déploiement)

Avant/après en production : `/market` identique (sha et STALE), nouvelle route
`HISTORICAL_FROZEN` avec le sha attendu, bandeau visible. Le bundle web servi en
production (D19, CAT-FOOTPRINT-FINANCE-V6-RC1) n'est pas `main` : le bandeau
n'apparaît qu'avec une release web construite depuis cette source, à décider.

Rollback : revert de la PR ; retirer la route ne touche pas `/market`.
