"""Separate read-only process. Inputs: frozen manifest, raw segment, receipts and seal."""

import hashlib
import json
import sys
import time
from pathlib import Path

LIMITS = dict(
    BITGET=(200, 300, 700),
    GATE=(200, 250, 750),
    HTX=(400, 500, 850),
    KUCOIN=(650, 900, 900),
    OKX=(350, 350, 450),
)
FIELDS = {
    "OKX": {"ts": 1},
    "BITGET": {"ts": 1},
    "GATE": {"t": 1},
    "HTX": {"tick.ts": 1},
    "MEXC": {"cts": 1, "ts": 1, "timestamp": 1},
    "KUCOIN": {"timestamp": 1, "snapshot.ts": 1000000},
}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def evidence(x):
    return digest(
        (
            json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
        ).encode()
    )


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def live(doc, venue, now):
    """Report age even when another venue causes the legacy validator to reject the file."""
    w = doc["written_ms"]
    last = max((x[0] for x in doc["recent"] if x[1] == venue), default=None)
    return dict(
        file_ms=now - w,
        event_ms=None if last is None else now - last,
        at_cycle_ms=None if last is None else w - last,
        legacy_time_invalid=w > now or any(x[0] > w for x in doc["recent"]),
    )


def inspect(raw, proof, manifest, observed):
    t = proof["trace"]
    cat = manifest["catalogue"][t["catalog"]]
    require(
        evidence(cat) == t["catalog"]
        and cat["native"]
        and cat["selector"]
        and cat["market"] == "perpetual"
        and cat["quote"]
        in (
            ("USDT", "USD")
            if manifest["segment"] == "integration" and t["kind"] == "trade"
            else ("USDT",)
        )
        and cat["size"] > 0
        and cat["per"] > 0,
        "IDENTITY",
    )
    v, asset = cat["venue"], cat["asset"]
    require(
        t["segment"] == manifest["segment"]
        and t["file"]
        == (t["path"] if manifest["segment"] == "integration" else "raw.ndjson"),
        "LOCATION",
    )
    require(
        t["boot"] == manifest["boot"] and t["session"] and t["sync"] is True, "CLOCK"
    )
    cycle = t["cycle"]
    require(cat["from_ms"] <= cycle < cat["until_ms"], "EXPIRED")
    require(t["connected"] and t["epoch"] > 0 and t["version"] is not None, "GAP")
    require(not t["rollback"], "REGRESSION")
    require(
        t["batch"] and t["rank"] >= 0 and t["messages"] >= t["changes"] >= 0, "BATCH"
    )
    clocks = [t[k] for k in ("receive", "decode", "apply", "capture")] + [
        proof["published"],
        observed,
    ]
    for point in clocks:
        require(
            len(point) == 2 and all(type(i) is int and i > 0 for i in point), "CLOCK"
        )
    for a, b in zip(clocks, clocks[1:]):
        require(a[0] <= b[0] and a[1] <= b[1], "CLOCK")
    if manifest["segment"] == "integration":
        require(manifest.get("synthetic") is True, "SIMULATION_ONLY")
        require(
            all(
                t["apply"][j] <= t["local_cycle"][j] <= t["capture"][j] for j in (0, 1)
            ),
            "CYCLE_RACE",
        )
    else:
        require(
            t["apply"][0] // 1000000 <= cycle <= t["capture"][0] // 1000000,
            "CYCLE_RACE",
        )
    d = json.loads(raw)
    if t["kind"] == "book":
        require(len(d) == 13 and d[:3] == ["b", cycle, v] and 0 < d[4] < d[6], "BOOK")
        factor = FIELDS[v][t["field"]]
        require(t["unit"] == ("ns" if factor > 1 else "ms"), "UNIT")
        source = t["raw_time"] // factor
        require(d[3] == source == t["high"] and source > 0, "SOURCE")
        age = cycle - source
        reason = (
            "DIAGNOSTIC"
            if v == "MEXC"
            else "SOURCE_AHEAD"
            if age < 0
            else "STALE"
            if age > LIMITS[v][("BTC", "ETH", "SOL").index(asset)]
            else "OK"
        )
        info = dict(age_ms=age, quote=[d[4], d[6]], field=t["field"])
    else:
        require(
            t["kind"] == "trade"
            and d["schema"] == "market-tape-live/1"
            and d["symbol"] == asset + "_USDT"
            and d["written_ms"] == cycle,
            "TAPE",
        )
        require(
            t["pages"] >= 0
            and t["holes"] >= 0
            and t["queued_ns"] <= t["request_ns"] <= t["receive"][1]
            and t["queued_ns"] > 0,
            "POLL",
        )
        info = live(
            d,
            v,
            cycle if manifest["segment"] == "integration" else observed[0] // 1000000,
        )
        require(
            t["last_event"]
            == max((x[0] for x in d["recent"] if x[1] == v), default=None),
            "EVENT",
        )
        info.update(
            queue_ns=t["request_ns"] - t["queued_ns"],
            http_ns=t["receive"][1] - t["request_ns"],
            pages=t["pages"],
            holes=t["holes"],
            recovery=t["recovery"],
        )
        if manifest["segment"] == "integration":
            info.update(
                fetched=t["fetched"],
                visible=t["last_event"],
                joined=t["joined"],
                not_published=t["fetched"] is not None
                and (t["last_event"] is None or t["last_event"] < t["fetched"]),
            )
            info["polled"] = t["polled"]
            info["since_application_ms"] = (t["local_cycle"][1] - t["apply"][1]) / 1e6
            if not t["polled"]:
                info["queue_ns"] = None
            if t["transport"] == "stream" or not t["polled"]:
                info["http_ns"] = None
        reason = (
            "RECOVERY"
            if t["recovery"]
            else "HOLE"
            if t["holes"]
            else "TIME_CONFLICT"
            if info["legacy_time_invalid"]
            else "NO_EVENT"
            if info["event_ms"] is None
            else "OLD_EVENT"
            if info["event_ms"] > 60000
            else "RECENT_EVENT"
        )
    return dict(
        info,
        reason=reason,
        cycle=cycle,
        series=[t["kind"], v, asset],
        epoch=[t["boot"], t["session"], t["epoch"], t["catalog"]],
        version=t["version"],
        available=observed,
        decode_ns=t["decode"][1] - t["receive"][1],
        apply_ns=t["apply"][1] - t["decode"][1],
        publish_ns=clocks[4][1] - t["capture"][1],
        visibility_ns=observed[1] - clocks[4][1],
    )


def current_boot():
    return digest(Path("/proc/sys/kernel/random/boot_id").read_bytes())


def observe(folder, receipt):
    """First successful witness read of each joined pair during this invocation."""
    p = Path(folder)
    manifest = json.loads((p / "manifest.json").read_bytes())
    require(manifest["boot"] == current_boot(), "BOOT")
    with (
        open(receipt, "x") as out,
        (p / "raw.ndjson").open("rb") as raw,
        (p / "proof.ndjson").open("rb") as proofs,
    ):
        for i, (line, proof) in enumerate(zip(raw, proofs), 1):
            require(json.loads(proof)["digest"] == digest(line), "DIGEST")
            print(
                json.dumps(
                    [
                        i,
                        digest(proof),
                        [time.time_ns(), time.monotonic_ns()],
                        manifest["boot"],
                    ]
                ),
                file=out,
                flush=True,
            )


def verify(folder, receipt):
    p = Path(folder)
    with (p / "manifest.json").open() as f:
        manifest = json.load(f)
    seal = json.loads((p / "seal.json").read_bytes())
    require(
        not seal["error"]
        and not seal["lost"]
        and seal["total"] == seal["written"] == manifest["expected"] > 0,
        "LOSS",
    )
    prev = {}
    seen = set()
    result = []
    retired = set()
    with (
        (p / "raw.ndjson").open("rb") as raw,
        (p / "proof.ndjson").open("rb") as proofs,
        open(receipt, "rb") as times,
    ):
        for i, (r, b, o) in enumerate(zip(raw, proofs, times, strict=True), 1):
            require(all(x.endswith(b"\n") for x in (r, b, o)), "TRUNCATED")
            item = json.loads(b)
            n, h, clock, boot = json.loads(o)
            require(boot == manifest["boot"], "BOOT")
            require(
                n == i == item["line"]
                and digest(b) == h
                and digest(r) == item["digest"],
                "BINDING",
            )
            row = inspect(r, item, manifest, clock)
            key = tuple(row["series"])
            sec = row["cycle"] // 1000
            require((key, sec) not in seen, "DUPLICATE")
            seen.add((key, sec))
            old = prev.get(key)
            row.update(line=i, change=None)
            if old:
                require(sec > old["cycle"] // 1000, "ORDER")
                if old["epoch"] != row["epoch"]:
                    retired.add((key, tuple(old["epoch"])))
                    require((key, tuple(row["epoch"])) not in retired, "RESURRECTION")
                if old["epoch"] == row["epoch"]:
                    require(row["version"] >= old["version"], "VERSION")
                    if (
                        sec == old["cycle"] // 1000 + 1
                        and row["reason"] == old["reason"] == "OK"
                    ):
                        row["change"] = int(old["quote"] != row["quote"])
            prev[key] = row
            result.append(row)
    require(len(result) == seal["total"], "TAIL")
    return result


if __name__ == "__main__":
    _, mode, folder, receipt = sys.argv
    if mode == "observe":
        observe(folder, receipt)
    elif mode == "verify":
        print(json.dumps(verify(folder, receipt), sort_keys=True))
    else:
        raise SystemExit("observe or verify")
