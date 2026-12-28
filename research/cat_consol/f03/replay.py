"""Deterministic simulation. Latencies are injected, never inferred from the VM."""

import csv
import tempfile
from pathlib import Path
from journal import Session, Observer, pack, sha
from record import _line
from witness import verify

BASE = 1798415160000
SIX = "OKX GATE KUCOIN BITGET MEXC HTX".split()
NINE = SIX + ["COINBASE", "KRAKEN", "HYPERLIQUID"]
CAT = dict(
    venue="OKX",
    asset="BTC",
    native="BTC-USDT-SWAP",
    market="perpetual",
    quote="USDT",
    size=0.01,
    per=1,
    selector="synthetic-v1",
    from_ms=BASE - 500000,
    until_ms=BASE + 9000000,
)


def point(ms):
    return [ms * 1000000, (ms - BASE + 1000000) * 1000000]


def session(cat=CAT):
    s = Session("test-boot", "s1", cat)
    s.replace(0)
    return s


def sample(s, cycle=BASE, kind="book", delay=80, request=50):
    source = cycle - delay
    v = s.catalog["venue"]
    s.applied(source, s.version, s.version + 1)
    trace = s.snapshot(
        kind=kind,
        segment="fixture-1",
        file="raw.ndjson",
        sync=True,
        cycle=cycle,
        receive=point(cycle - 3),
        decode=point(cycle - 2),
        apply=point(cycle - 1),
        capture=point(cycle + 1),
        field="ts",
        unit="ms",
        raw_time=source,
        batch=str(cycle),
        rank=0,
    )
    if kind == "book":
        raw = _line(["b", cycle, v, source, 99, 150, 101, 140, 0, 1, 0, [], []])
    else:
        trace.update(
            queued_ns=point(cycle - request - 5)[1],
            request_ns=point(cycle - request - 3)[1],
            pages=1,
            holes=0,
            recovery=False,
            last_event=source,
        )
        raw = pack(
            dict(
                schema="market-tape-live/1",
                symbol="BTC_USDT",
                written_ms=cycle,
                recent=[
                    [source, v, 100, 1, 1],
                    [cycle - 1, "GATE" if v != "GATE" else "OKX", 100, 1, 1],
                ],
            )
        )
    return raw, trace, point(cycle + 2)


def write_fixture(p, items, cats=None, enabled=True):
    cats = cats or [CAT]
    manifest = dict(
        boot="test-boot",
        segment="fixture-1",
        expected=len(items),
        catalogue={sha(pack(c)): c for c in cats},
    )
    (p / "manifest.json").write_bytes(pack(manifest))
    target = Observer(p, capacity=256, enabled=enabled)
    with (p / "raw.ndjson").open("xb") as out, (p / "receipt").open("xb") as receipts:
        for n, (raw, trace, pub) in enumerate(items, 1):
            out.write(raw)
            out.flush()
            target.offer(raw, trace, pub)
            # Synthetic clock for reproducible fault injection only.
            proof = pack(dict(line=n, digest=sha(raw), trace=trace, published=pub))
            receipts.write(
                pack([n, sha(proof), point(trace["cycle"] + 3), manifest["boot"]])
            )
    return target.close()


def experiment():
    rows = []
    for mode in ("cold", "steady", "slow", "restart"):
        for places in (SIX, NINE):
            # Independent per-venue request lanes, fixed publication cost.
            # Fixed cost and response trace are assumptions of this model.
            states = {
                v: session(dict(CAT, venue=v, native=v + "-test")) for v in places
            }
            items = []
            for i in range(12):
                cycle = BASE + i * 180000
                for v, s in states.items():
                    if mode == "restart" and i == 6:
                        s.session = "s2"
                        s.replace(0)
                    recovery = (mode == "cold" and i < 2) or (
                        mode == "restart" and 6 <= i < 8
                    )
                    lag = (
                        125000
                        if v == "OKX" and (recovery or mode == "slow" and 3 <= i < 6)
                        else 180
                    )
                    raw, t, pub = sample(s, cycle, "trade", lag)
                    t.update(recovery=recovery, pages=10 if recovery else 1)
                    if mode == "slow" and v == "OKX" and 3 <= i < 6:
                        t.update(
                            request_ns=point(cycle - 4203)[1],
                            queued_ns=point(cycle - 4205)[1],
                        )
                    items.append((raw, t, pub))
            with tempfile.TemporaryDirectory() as temp:
                p = Path(temp)
                assert write_fixture(p, items, [s.catalog for s in states.values()])
                out = verify(p, p / "receipt")
                okx = [x for x in out if x["series"][1] == "OKX"]
                rows.append(
                    [
                        mode,
                        len(places),
                        len(out),
                        max(x["event_ms"] for x in okx),
                        sum(x["reason"] == "RECOVERY" for x in okx),
                        sum(x["reason"] == "OLD_EVENT" for x in okx),
                        sum(
                            x["reason"] == "OLD_EVENT"
                            for x in out
                            if x["series"][1] != "OKX"
                        ),
                    ]
                )
    return rows


def synthetic56():
    data = [
        line.split()
        for line in Path("fixtures/synthetic56.txt").read_text().splitlines()
    ]
    assert len(data) == 56
    out = []
    for a, w, e, f, probe in data:
        w, e, f, probe = map(int, (w, e, f, probe))
        out.append([a, w, w - e, probe, w - e + probe, f, int(f > 0)])
    assert sum(r[-1] for r in out) == 1 and max(r[2] for r in out) == 25472
    return out


if __name__ == "__main__":
    for name, cols, rows in [
        (
            "scenarios",
            "mode places preuves max_age_okx_ms reprise_okx anciens_okx anciens_autres",
            experiment(),
        ),
        (
            "synthese",
            "actif cycle_ms age_au_cycle_ms attente_sonde_ms age_sonde_ms max_moins_cycle_ms conflit",
            synthetic56(),
        ),
    ]:
        with open(name + ".csv", "w") as f:
            w = csv.writer(f)
            w.writerow(cols.split())
            w.writerows(rows)
