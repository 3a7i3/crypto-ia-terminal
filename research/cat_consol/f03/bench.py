"""Process-local costs on a repeated fixture. No transport or exchange model."""

import csv
import gc
import statistics
import time
import tracemalloc
from replay import (
    CAT,
    NINE,
    Observer,
    Path,
    SIX,
    pack,
    session,
    sha,
    synthetic56,
    tempfile,
)
from legacy import latest_rows
from journal import stamp


def run(venues, enabled):
    with tempfile.TemporaryDirectory() as temp:
        p = Path(temp)
        cats = [dict(CAT, venue=v, native=v + "-fixture") for v in venues]
        sess = [session(c) for c in cats]
        src = synthetic56()
        # Same OKX observations in both arms, other venues are synthetic controls.
        count = len(src) * 2 * len(venues)
        gc.collect()
        before = time.process_time_ns()
        wall = time.perf_counter_ns()
        observer = Observer(p, capacity=count, enabled=enabled)
        lat = []
        with (p / "raw.ndjson").open("wb") as f:
            for i in range(len(src) * 2):
                a, w, d, *_ = src[i % len(src)]
                start = time.perf_counter_ns()
                recent = latest_rows(
                    sorted(
                        [[w - (d if v == "OKX" else 150), v, 100, 1, 1] for v in venues]
                    )
                )
                raw = pack(
                    dict(
                        schema="market-tape-live/1",
                        symbol=a + "_USDT",
                        recent=recent,
                        written_ms=w,
                    )
                )
                for s in sess:
                    f.write(raw)
                    f.flush()
                    if enabled:
                        v = s.catalog["venue"]
                        top = max(r[0] for r in recent if r[1] == v)
                        s.applied(top, s.version, s.version + 1)
                        now = stamp()
                        tr = s.snapshot(
                            cycle=w,
                            segment="bench",
                            file="raw.ndjson",
                            kind="trade",
                            batch=str(i),
                            rank=0,
                            receive=now,
                            decode=now,
                            apply=now,
                            capture=now,
                            sync=False,
                            last_event=top,
                            request_ns=now[1],
                            queued_ns=now[1],
                            pages=1,
                            holes=0,
                            recovery=False,
                        )
                        observer.offer(raw, tr)
                lat.append((time.perf_counter_ns() - start) / 1e6)
                if i % 4 == 3:
                    time.sleep(0.0001)
        assert observer.close()
        cpu = (time.process_time_ns() - before) / 1e6
        elapsed = (time.perf_counter_ns() - wall) / 1e6
        peak = tracemalloc.get_traced_memory()[1] / 1024
        size = (p / "proof.ndjson").stat().st_size if enabled else 0
        return [
            len(venues),
            int(enabled),
            count,
            round(cpu, 3),
            round(elapsed, 3),
            round(peak, 2),
            round(statistics.median(lat), 4),
            round(sorted(lat)[int(0.95 * len(lat))], 4),
            round(size / count, 2),
            sha((p / "raw.ndjson").read_bytes()),
        ]


if __name__ == "__main__":
    with open("bench.csv", "w") as f:
        out = csv.writer(f)
        out.writerow(
            "places on n cpu_ms elapsed_ms peak_python_KiB p50_ms p95_ms bytes_per_proof raw_sha256".split()
        )
        for venues in (SIX, NINE):
            values = []
            for i in range(4):
                for mode in (i % 2 == 0, i % 2 != 0):
                    tracemalloc.start()
                    row = run(venues, mode)
                    tracemalloc.stop()
                    values.append(row)
                    out.writerow(row)
            assert len(set(r[-1] for r in values)) == 1
            for on in (0, 1):
                print(
                    len(venues),
                    on,
                    [
                        round(statistics.median(r[i] for r in values if r[1] == on), 3)
                        for i in range(2, 9)
                    ],
                )
