"""MEO-BTC-01: continuous Kraken BTC/USDT trades as sealed 15-minute slices.

Chain (all reused, nothing recomputed here):
    kraken_trade_pilot (bounded sealed capture) -> MEO-04 memory (engine = sole bridge to the
    replay and the reading) -> deterministic text report -> feed file read by the GET-only API.

B02 v0.2 refuses LIVE entries: each slice is closed and sealed before it is read, so every
publication is HISTORICAL (about 15 minutes behind). Gaps between slices stay visible.
No order, no key, no account, no exchange write, no LLM.
"""
