# Q08.2 · Qualification des mesures de flux (Kraken BTC/USDT spot)

Recherche hors ligne, sans signal. Aucune modification de MEO, du moteur PAPER, du Wallet ni des
expériences Q01–Q08. Le code de production est réutilisé tel quel : sceau et CRC32 (`kraken_book_replay`,
`bbo_book`), ledger et couverture des trades (`kraken_trades.replay_journal`), décodeur REST.

- `protocole-v0.1.md` : audit initial de Q08 et protocole validé par l'opérateur le 2026-12-12 à 07:00Z
  (sha256 `efce27e9f8bd78e0ddd34ce05e0a5f639f9c0facee47929d9effab469a7a6c48`).
- `qualify.py` : une tranche → rapport C1–C6 par **groupe natif** (même horodatage WS en µs). L'ordre
  interne d'un groupe n'est jamais déduit. Une tranche dégradée est classée, jamais rejetée par `assert`.
- `faults.py` : Phase D. Défauts injectés dans des copies marquées SYNTHETIC. Issues possibles :
  DETECTED, NEUTRAL, MEASURED ou SILENT_CHANGE. Un SILENT_CHANGE est un échec publié, pas masqué.
- `run.py` : lanceur (`slice`, `suite`, `archive`). Lecture seule ; écrit uniquement sur stdout ou dans un
  dossier neuf.

Limites connues, testées : une mise à jour perdue dont l'effet est écrasé par la suivante est invisible
au CRC, car Kraken v2 n'a pas de numéro de séquence. Une coupure en fin de capture n'est révélée que par
le silence de 2 s.

Tests : `python3 -m pytest tests/quant_lab_q08_2 -q` (flux 100 % synthétiques).
