"""One JSON request on stdin, one JSON result on stdout."""

import sys

from .panel import panel
from .sources import decode, encode


def main():
    try:
        print(encode(panel(decode(sys.stdin.read()))))
    except (ValueError, KeyError, TypeError, ArithmeticError, IndexError) as exc:
        raise SystemExit(f"MICRO-01A rejected: {exc}") from exc


if __name__ == "__main__":
    main()
