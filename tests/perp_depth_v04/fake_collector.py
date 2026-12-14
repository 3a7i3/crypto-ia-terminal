"""Subprocess entry for F06/F08: the real collector main loop on offline fakes.

    python -m tests.perp_depth_v04.fake_collector OUTPUT '{"period": 1.0, "venues": {...}}'

Prints one JSON line of counters on exit (stdout). No network: every venue is a fake.
"""
import asyncio
import json
import sys
from pathlib import Path

from observability import perp_depth as pd
from tests.perp_depth_v04.fakes import Feeds, Script


def main(argv):
    path = Path(argv[0])
    cfg = json.loads(argv[1]) if len(argv) > 1 else {}
    for name in ("CLOSE_TIMEOUT", "CONNECT_DELAYS", "RETRY_DELAY", "WATCH_TIMEOUT"):
        if name in cfg:
            setattr(pd, name, tuple(cfg[name]) if isinstance(cfg[name], list) else cfg[name])
    plan = {v: Script(**cfg.get("venues", {}).get(v, {})) for v in pd.VENUES}
    code = 1
    try:
        code = asyncio.run(pd._main(path, cfg.get("seconds", 0), feeds=Feeds(plan),
                                    foreign_wait=cfg.get("foreign_wait", 0.05), period=cfg.get("period", 1.0)))
    finally:
        print(json.dumps({v: {k: getattr(s, k) for k in ("created", "loads", "watches", "closes_started",
                                                          "closes_done", "open_sessions")}
                          for v, s in plan.items()}), flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
