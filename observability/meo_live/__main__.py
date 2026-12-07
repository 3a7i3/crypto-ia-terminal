"""``python -m observability.meo_live tap --base /srv/cat-meo``: run the display-only live tap."""

from __future__ import annotations

import argparse
import sys

from . import tap


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="meo_live")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("tap", help="follow the slice being captured and write live/trades.json")
    p.add_argument("--base", required=True)
    p.add_argument("--interval", type=float, default=1.0)
    p.add_argument("--once", action="store_true", help="read once, write the file, exit")
    args = parser.parse_args(argv)
    if args.once:
        t = tap.Tap(args.base)
        t.step()
        t.write()
        return 0
    return tap.run(args.base, interval_s=args.interval)


if __name__ == "__main__":
    sys.exit(main())
