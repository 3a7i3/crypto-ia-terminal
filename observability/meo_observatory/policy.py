"""Versioned venue policy of the observatory (explicit, hashed, published with every record).

ACTIVE           : counted in the coverage denominators.
EXCLUDED_POLICY  : voluntary exclusion (doctrine 2026-12-16: Binance and Bitfinex inactive in the target
                   policy). Still observed and reported on its own line, never counted as covered nor as
                   unavailable. Exclusion is not unavailability.
The collector's VENUES tuple is read, never changed (R17).
"""
import hashlib
import json

from observability.perp_depth import ASSETS, VENUES

ACTIVE = "ACTIVE"
EXCLUDED = "EXCLUDED_POLICY"

POLICY = {
    "id": "meo-venue-policy/1",
    "source": "doctrine Mathieu 2026-12-16 (EX-MKT-00 erratum R3): Binance and Bitfinex inactive",
    "assets": list(ASSETS),
    "venues": {v: (EXCLUDED if v in ("binanceusdm", "bitfinex") else ACTIVE) for v in VENUES},
}


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def policy_ref(policy=POLICY):
    return {"id": policy["id"], "sha256": hashlib.sha256(canonical(policy).encode()).hexdigest()}


def active_venues(policy=POLICY):
    return [v for v, s in policy["venues"].items() if s == ACTIVE]
