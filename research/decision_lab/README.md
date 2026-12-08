# MDL · Market Decision Lab (STRAT-01 S1)

Domaine de décision de la machine, au stade **recherche hors ligne**. MEO observe et scelle l'état du
marché ; MDL rejoue des stratégies sur des entrées figées et journalise ce qu'elles *auraient* décidé.

- Entrées : bougies gelées `decision-lab-candles/1` (fichier JSON, empreinte au manifeste) et, si fournis,
  états MEO scellés `meo-market-state/1` (dossier `states/` de cat-meo-overview, chaque fichier revérifié
  contre son sha256 ; un état absent, faux ou trop vieux donne `meo_status = UNKNOWN`).
- Cas : un par bougie 1h close, fenêtres de l'ancien Advisor (1h 96, 4h 60, 1d 50), aucune bougie non close.
- Stratégies : `S-ADV-1` (LiveSignalEngine tel quel, seuil 70, portes en aval non reproduites) et
  `S-CTRL-0` (témoin, n'entre jamais). Nouvelles familles = S3.
- Sortie : `journal.jsonl` (`decision-run/1` puis une ligne `decision-journal/1` par cas × stratégie,
  chaînées par sha256). `verify` rejoue et exige le même journal octet pour octet.
- Interdits : ordres, exchange, PAPER/PPL/FIN, epoch active, calibration. `execution_authority: false`
  partout. Une décision journalisée n'est pas un signal.

## MDL-1 collecte et MDL-2 rapport

- `collect/mdl_collect.py` (bibliothèque standard seule, lancé par l'opérateur sans sudo sur cat-operators) :
  `candles` fige les bougies publiques Kraken closes (1h/4h/1d, 720 chacune) ; `archive-states` copie
  en write-once les états MEO scellés dont l'empreinte correspond (le producteur les purge à 7 jours).
- `report.py` : `decision-report/1`, comportement par stratégie (taux d'entrée, sens, ABSTAIN, motifs,
  régimes, changements d'action, accord entre stratégies, contexte MEO) et, à titre descriptif,
  la variation du prix à +1 h/+4 h/+24 h après chaque entrée comparée au taux de base de tous les cas.
  Hors frais, sans classement ni calibration. Au-delà des données : UNKNOWN.
