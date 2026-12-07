"""MEO-LIVE-01: raw live display of the Kraken BTC/USDT trades being captured (display only).

The tap reads the slice the MEO-BTC-01 collector is writing (``captures/<day>/<slice>/``), opens no
connection of its own and writes one replaced file, ``live/trades.json``. B02 v0.2 refuses any LIVE
input for the expert: nothing here feeds a report, a score or a decision, and no MEO module that
reports may import this package (architecture test).
"""
