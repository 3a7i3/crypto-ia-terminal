# B-01 · Fraîcheur des carnets perpétuels

14 décembre 2026 · Base d5049bd210c4 · Candidat isolé en revue. Aucune admission R6.

## Décision et contrat

Le producteur et les fichiers bruts restent inchangés. GET /api/operator/v1/meo/perp-depth conserve les champs natifs, ajoute assessed_ms au document et freshness et remaining_ms aux lignes. Une enveloppe illisible, surdimensionnée ou publiée dans le futur donne 503. Le statut natif reste distinct du verdict à la lecture.

- FRESH exige un carnet valide et des dates source ≤ réception ≤ publication ≤ lecture. Seuil inclusif de 2 000 ms sur source et réception.
- RECEIPT_ONLY identifie une réception récente sans date source. Le marché expose cette limite et exclut la ligne des prix, médianes et comptages frais.
- STALE, FUTURE, INVALID et UNAVAILABLE sont exclus. Les erreurs natives restent consultables dans la réponse.
- Les vues déduisent du délai le temps monotone depuis le début de la requête, trajet complet inclus. Cette marge conservatrice peut exclure une ligne plus tôt. L'historique garde les observations qualifiées à leur arrivée. Les flux de transactions conservent leur règle distincte.

## Preuves locales

- 227 tests Python réussis avec V04_HEALTH_DIR pointant vers les fichiers health.py et candidate.py de CAT-V04-R51B.zip, contrôlés par SHA256SUMS. Commande depuis la racine
  `python -m pytest -q tests/test_depth_freshness.py tests/test_meo*deploy.py tests/test_operator_api*.py tests/test_operator_market_api.py`
- Le test différentiel appelle health._row sur 160 entrées synthétiques avec book_ref valide. Les verdicts temporels concordent sur cette grille. Sans V04_HEALTH_DIR ce test est ignoré. SHA-256 health.py 9376c32d0869bef39080ad29a269ad932f015a31b6ddc119c8f44f2e38953687.
- Depuis frontend, tsc --noEmit et vite build réussis. vitest run --maxWorkers=3 donne 1 102 succès et 147 tests ignorés.
- Chromium tactile 384 × 824 avec réponses simulées. Une source fraîche, une périmée, une en réception seule. Médiane 12 345 puis tiret et 0/8 avant la deuxième réponse. Largeur du document 384 px. Aucun essai physique Samsung.
- Aucune certification de référence book_ref ou de verrou du producteur. R4 renvoie unverified pour un carnet sans référence même temporellement frais. Aucun journal historique ajouté.

## Avant admission

Mesurer la charge du polling Accueil, désormais une seconde après réponse contre cinq auparavant. Vérifier le rendu sur téléphone et la compatibilité des consommateurs. Les anciennes API sans assessed_ms ne sont pas admises par le nouveau client. En cas de retour arrière, restaurer interface puis API de la version antérieure. Aucune migration de données. Mandats C, R5.2 et R6 en attente.
