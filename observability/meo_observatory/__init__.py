"""MEO observatory I1: time reliability of each exchange, read from the depth collector's publication.

EX-MKT-01 I1 (GO Mathieu 2026-12-20 05:04Z). Contract: docs/contracts/MEO_OBSERVATORY_01.md.
Standard library only. No network, no exchange, no order, no decision use. It reads one publication file
(never written), keeps bounded per-minute aggregates and writes a daily report.
"""
