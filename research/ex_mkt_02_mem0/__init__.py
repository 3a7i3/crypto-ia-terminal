"""EX-MKT-02 MEM-0 — scientific vault and versioned historical recompute (offline, outside the VPS).

Prototype for the operator's own machine. Standard library only, plus read-only reuse of the I1 report
(``observability.meo_observatory.report``) and of the sealed Kraken replay (``kraken_book_replay``,
``market_flow.kraken_trades``). Importing this package writes nothing and opens nothing. Nothing here runs on
the VPS, opens a network connection, starts a service or touches I1, I2, I3, B-05 or PAPER.
See ``docs/contracts/MEM_0_VAULT.md``.
"""
