"""MDL · Market Decision Lab — domaine de décision, banc de recherche hors ligne (STRAT-01 S1).

MEO observe le marché ; MDL rejoue des stratégies sur des entrées figées et journalise ce qu'elles
auraient décidé. Nature RESEARCH : aucun ordre, aucune écriture exchange, aucune lecture PAPER/PPL/FIN,
aucune influence sur l'epoch active (garde #286). Une décision journalisée n'est ni un signal ni une
autorisation (CLAUDE.md §1 « l'intelligence n'est pas l'autorité »).
"""

JOURNAL_SCHEMA = "decision-journal/1"
RUN_SCHEMA = "decision-run/1"
CANDLES_SCHEMA = "decision-lab-candles/1"
