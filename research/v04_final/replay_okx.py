"""F03 — offline replay of the public OKX capture (kit V04-FINAL, preuves/OKX.jsonl), twice, at a
controlled clock, through the R5 reference then the integrated candidate, then the reverse order.

    python -I research/v04_final/replay_okx.py --kit DIR [--out DIR]

The capture and the reference stay in the kit: neither is copied into Git (mandate §0). Every network
entry point is refused before anything runs. Output: a stable JSON (sorted keys) and its SHA-256, plus
counts with denominators. Volatile fields, excluded from the canonical digest, are listed in the output.
"""
import argparse
import asyncio
import hashlib
import importlib.util
import json
import socket
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BASE_MS = 1_797_260_000_000          # fixed wall origin of the controlled clock
VOLATILE = ["pipeline[].book_ref.session (uuid4 drawn per run)"]


def refuse_network():
    def refused(*_a, **_k):
        raise OSError("network refused by replay_okx")
    socket.socket.connect = refused
    socket.socket.connect_ex = refused
    socket.create_connection = refused
    socket.getaddrinfo = refused


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Clock:
    """Controlled clock: capture monotonic time mapped onto BASE_MS."""

    def __init__(self, t0):
        self.t0, self.t = t0, t0

    def ms(self):
        return BASE_MS + round((self.t - self.t0) * 1000)

    def time_ns(self):
        return self.ms() * 1_000_000


def run_measure(module, data, clock, *, injected):
    out, rejected = [], {}
    for t, size, book in data:
        clock.t = t
        try:
            row = module.measure(book, size, clock=clock.ms) if injected else module.measure(book, size)
            out.append(row)
        except module.InvalidBook as exc:
            rejected[str(exc)] = rejected.get(str(exc), 0) + 1
            out.append({"rejected": str(exc)})
    return out, rejected


def run_pipeline(pd, data, clock):
    """Candidate collector path (_venue, Board, BookIdentity) on the capture, one row per arrival."""
    seen = []

    class Feed:
        idx = 0

        def __init__(self):
            self.book = {}

        async def load_markets(self):
            return {}

        def market(self, symbol):
            return {"active": True, "linear": True, "swap": True, "contractSize": data[0][1]}

        async def watch_order_book(self, symbol):
            if Feed.idx >= len(data):
                await asyncio.Event().wait()
            t, size, book = data[Feed.idx]
            assert size == data[0][1]
            Feed.idx += 1
            clock.t = t
            self.book.clear()
            self.book.update(book)
            return self.book

        async def close(self):
            return None

    async def main():
        board = pd.Board(("BTC",), ("okx",), clock.ms)
        original = pd.Board.ok

        def ok(self, asset, venue, values, ref):
            original(self, asset, venue, values, ref)
            row = dict(self.rows[asset][venue])
            items = json.loads(row["book_ref"])
            items[3] = "<session>"
            row["book_ref"] = items
            seen.append(row)
        pd.Board.ok = ok
        try:
            task = asyncio.create_task(pd._venue(type("F", (), {"okx": Feed}), "okx", ("BTC",), board, clock.ms))
            while Feed.idx < len(data) or len(seen) + board.stats["okx"]["rejected"] < len(data):
                await asyncio.sleep(0)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        finally:
            pd.Board.ok = original
        return board.stats["okx"]

    stats = asyncio.run(main())
    return seen, stats


def replay(kit):
    data = [json.loads(line) for line in (kit / "preuves" / "OKX.jsonl").read_text().splitlines() if line.strip()]
    reference = load(kit / "preuves" / "reference-R5.py", "reference_r5")
    sys.path.insert(0, str(REPO))
    from observability import perp_depth as candidate
    clock = Clock(data[0][0])
    reference.time = clock                     # reference measure() reads time.time_ns()
    passes = []
    for order in (("reference", "candidate"), ("candidate", "reference")):
        results = {}
        for name in order:
            module = reference if name == "reference" else candidate
            results[name] = run_measure(module, data, clock, injected=name == "candidate")
        passes.append(results)
    pipeline, stats = run_pipeline(candidate, data, clock)
    pipeline_again, _ = run_pipeline(candidate, data, clock)
    ref, cand = passes[0]["reference"][0], passes[0]["candidate"][0]
    diffs = [i for i, (a, b) in enumerate(zip(ref, cand, strict=True)) if a != b]
    canonical = {
        "entries": len(data),
        "contract_size": data[0][1],
        "levels_per_side": sorted({len(b["bids"]) for _, _, b in data} | {len(b["asks"]) for _, _, b in data}),
        "measure": {"reference": ref, "candidate": cand},
        "pipeline": pipeline,
    }
    blob = json.dumps(canonical, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    summary = {
        "entries": len(data),
        "reference": {"accepted": sum("rejected" not in r for r in ref), "rejected": passes[0]["reference"][1]},
        "candidate": {"accepted": sum("rejected" not in r for r in cand), "rejected": passes[0]["candidate"][1]},
        "equal_rows": len(data) - len(diffs), "different_rows": diffs,
        "second_pass_identical": passes[1]["reference"][0] == ref and passes[1]["candidate"][0] == cand,
        "pipeline": {"rows": len(pipeline), "stats": stats,
                     "identical_across_runs": pipeline == pipeline_again,
                     "generations": sorted({r["book_ref"][4] for r in pipeline}),
                     "partial_bands": sum(r["buy"] is None or r["sell"] is None for r in pipeline)},
        "volatile_fields_excluded": VOLATILE,
        "clock": {"origin_ms": BASE_MS, "basis": "capture monotonic seconds"},
        "canonical_sha256": hashlib.sha256(blob).hexdigest(),
        "inputs_sha256": {p: hashlib.sha256((kit / p).read_bytes()).hexdigest()
                          for p in ("preuves/OKX.jsonl", "preuves/reference-R5.py")},
    }
    return summary, blob


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--kit", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    refuse_network()
    summary, blob = replay(args.kit)
    text = json.dumps(summary, sort_keys=True, indent=1)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "f03_summary.json").write_text(text + "\n")
        (args.out / "f03_canonical.json").write_bytes(blob)
    print(text)
    ok = (summary["equal_rows"] == summary["entries"] and summary["second_pass_identical"]
          and summary["pipeline"]["identical_across_runs"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
