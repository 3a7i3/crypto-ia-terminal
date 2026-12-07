"""Operator CLI of MEO-BTC-01 (public market data only; no key, no order, no exchange write).

    python3 -m observability.meo_btc slice --base DIR [--synthetic | --code-sha256 HEX --confirm-public-collection MEO01-TRADES]
    python3 -m observability.meo_btc loop  --base DIR  --code-sha256 HEX --confirm-public-collection MEO01-TRADES
    python3 -m observability.meo_btc feed  --base DIR [--synthetic]
    python3 -m observability.meo_btc purge --base DIR

Exit codes: 0 done, 4 refused (nothing captured).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

from observability.radar_composite import kraken_trade_pilot as ktp

from . import slice as sl


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="meo_btc")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("slice", "loop", "feed", "purge"):
        p = sub.add_parser(name)
        p.add_argument("--base", required=True)
        if name in ("slice", "loop", "feed"):
            p.add_argument("--synthetic", action="store_true")
        if name in ("slice", "loop"):
            p.add_argument("--code-sha256")
            p.add_argument("--confirm-public-collection")
        if name == "loop":
            p.add_argument("--max-slices", type=int, default=None)
    a = ap.parse_args(argv)
    try:
        if a.cmd in ("slice", "loop") and not a.synthetic:
            if a.confirm_public_collection != ktp.CONFIRM_TOKEN:
                raise sl.SliceRefused(f"public run requires --confirm-public-collection {ktp.CONFIRM_TOKEN}")
            if not a.code_sha256:
                raise sl.SliceRefused("public run requires --code-sha256")
        if a.cmd == "slice":
            b = sl.check_base(a.base)
            fd = sl.lock(b)
            try:
                out = sl.run_slice(b, synthetic=a.synthetic, code_sha256=a.code_sha256)
            finally:
                os.close(fd)
        elif a.cmd == "loop":
            return sl.loop(a.base, code_sha256=a.code_sha256, synthetic=a.synthetic, max_slices=a.max_slices)
        elif a.cmd == "feed":
            out = {"published": len(sl.write_feed(sl.check_base(a.base), synthetic=a.synthetic,
                                                  now_ns=time.time_ns())["originals"])}
        else:
            out = {"removed": sl.purge(sl.check_base(a.base), now_ns=time.time_ns())}
    except sl.SliceRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 4
    print(json.dumps(out, indent=2, sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
