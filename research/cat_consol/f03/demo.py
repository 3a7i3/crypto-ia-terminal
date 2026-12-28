"""Real local clocks and isolated witness, synthetic messages, Linux only."""

from pathlib import Path
import time
import sys
import subprocess
from journal import stamp, pack, sha, Session, Observer
from adapters import origin, Batches, poll_trace
from record import _line
from witness import current_boot
from replay import CAT


def produce(p):
    boot = current_boot()
    start = time.time_ns() // 1000000
    cat = dict(CAT, from_ms=start - 10000, until_ms=start + 60000)
    cfg = dict(
        segment="demo",
        boot=boot,
        expected=2,
        synthetic=True,
        catalogue={sha(pack(cat)): cat},
    )
    (p / "manifest.json").write_bytes(pack(cfg))
    writer = Observer(p, enabled=True)
    with (p / "raw.ndjson").open("xb") as f:
        for kind in ("book", "trade"):
            s = Session(boot, kind + "-demo", cat)
            s.replace(0)
            q = stamp()
            request = stamp()
            source = start - 80 if kind == "book" else start - 125000
            doc, batch = next(Batches().received([{"ts": str(source)}], stamp()))
            fields, ts = origin("OKX", doc)
            s.applied(ts, 0, 1)
            applied = stamp()
            cycle = stamp()[0] // 1000000
            captured = stamp()
            if kind == "book":
                raw = _line(["b", cycle, "OKX", ts, 99, 15, 101, 20, 0, 1, 0, [], []])
            else:
                fields = poll_trace(
                    q,
                    request,
                    batch["receive"],
                    batch["decode"],
                    applied,
                    1,
                    0,
                    False,
                    ts,
                )
                raw = pack(
                    dict(
                        schema="market-tape-live/1",
                        symbol="BTC_USDT",
                        written_ms=cycle,
                        recent=[[ts, "OKX", 100, 1, 1], [cycle - 1, "GATE", 100, 1, 1]],
                    )
                )
            trace = s.snapshot(
                **(
                    batch
                    | fields
                    | dict(
                        kind=kind,
                        cycle=cycle,
                        file="raw.ndjson",
                        segment="demo",
                        sync=True,
                        apply=applied,
                        capture=captured,
                    )
                )
            )
            f.write(raw)
            f.flush()
            assert writer.offer(raw, trace)
    assert writer.close()


if __name__ == "__main__":
    root = Path(sys.argv[1])
    root.mkdir()
    produce(root)
    for mode in ("observe", "verify"):
        subprocess.run(
            [sys.executable, "-IB", "witness.py", mode, root, root / "observed"],
            check=True,
        )
