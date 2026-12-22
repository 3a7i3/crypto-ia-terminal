"""MEM-1: unattended conservation of the closed I1 days (prototype, local simulation, nothing installed).

Contract: docs/contracts/MEM_1_CONSERVATION.md. Three roles that share nothing but a store:
producer (reads I1, creates lots), verifier (re-reads, feeds the MEM-0 vault, alone issues receipts) and
monitor (elsewhere, reads the store only, raises and closes incidents). No network, no decision use.
"""
