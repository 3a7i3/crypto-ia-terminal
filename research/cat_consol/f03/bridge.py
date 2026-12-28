"""Native output binding for the offline harness. Paths relative to the experiment."""

from pathlib import Path
import json
import sys
import time
from journal import Observer, pack, sha, stamp
from witness import current_boot, require, inspect


def source(root, t):
    path = (root / t["path"]).resolve()
    require(path.is_relative_to(root.resolve()), "PATH")
    with path.open("rb") as f:
        f.seek(t["offset"])
        raw = f.read(t["length"])
    require(len(raw) == t["length"], "SHORT")
    return raw


class Bridge:
    def __init__(self, root, on):
        self.root = root
        self.on = on
        self.worker = Observer(root, capacity=4096, enabled=on)
        self.cat = {}
        self.n = 0

    def send(self, path, offset, raw, catalog, trace, pub):
        if not self.on:
            return
        self.n += 1
        self.cat[sha(pack(catalog))] = catalog
        t = dict(
            trace,
            file=str(path.relative_to(self.root)),
            path=str(path.relative_to(self.root)),
            offset=offset,
            length=len(raw),
        )
        self.worker.offer(raw, t, pub)

    def finish(self, expected):
        if not self.on:
            return
        require(self.worker.close(), "LOSS")
        require(expected == self.n, "COUNT")
        (self.root / "manifest.json").write_bytes(
            pack(
                dict(
                    boot=current_boot(),
                    segment="integration",
                    expected=expected,
                    catalogue=self.cat,
                    synthetic=True,
                )
            )
        )


def observe(root):
    """Independent reader tails the proof file until the producer seals it."""
    limit = time.monotonic() + 90
    seen = 0
    with (root / "receipts").open("xb") as out:
        (root / "ready").touch()
        while not (root / "proof.ndjson").exists():
            require(time.monotonic() < limit, "TIMEOUT")
            time.sleep(0.001)
        with (root / "proof.ndjson").open("rb") as f:
            while True:
                require(time.monotonic() < limit, "TIMEOUT")
                before = f.tell()
                line = f.readline()
                if not line.endswith(b"\n"):
                    f.seek(before)
                    if (root / "seal.json").exists() and f.tell() == (
                        root / "proof.ndjson"
                    ).stat().st_size:
                        break
                    time.sleep(0.001)
                    continue
                obj = json.loads(line)
                t = obj["trace"]
                require(t["boot"] == current_boot(), "BOOT")
                raw = source(root, t)
                require(sha(raw) == obj["digest"], "DIGEST")
                seen += 1
                out.write(pack([seen, sha(line), stamp()]))
                out.flush()
    require(seen == json.loads((root / "seal.json").read_bytes())["total"], "TAIL")


def verify(root):
    meta = json.loads((root / "manifest.json").read_bytes())
    seal = json.loads((root / "seal.json").read_bytes())
    require(
        seal
        == dict(total=meta["expected"], written=meta["expected"], lost=0, error=None),
        "SEAL",
    )
    output = []
    ids = set()
    prev = {}
    native = set()
    venues = {cat["venue"] for cat in meta["catalogue"].values()}
    for file in (root / "native").rglob("*"):
        if file.is_file():
            rel = str(file.relative_to(root))
            if file.suffix == ".jsonl":
                with file.open("rb") as stream:
                    while True:
                        off = stream.tell()
                        line = stream.readline()
                        if not line:
                            break
                        row = json.loads(line)
                        if isinstance(row, list) and row[0] == "b":
                            native.add((rel, off, len(line), row[2]))
            else:
                json.loads(file.read_bytes())
                for v in venues:
                    native.add((rel, 0, file.stat().st_size, v))
    with (root / "proof.ndjson").open("rb") as pf, (root / "receipts").open("rb") as rf:
        for i, (line, receipt) in enumerate(zip(pf, rf, strict=True), 1):
            obj = json.loads(line)
            t = obj["trace"]
            n, h, observed = json.loads(receipt)
            raw = source(root, t)
            require(
                i == n == obj["line"] and h == sha(line) and sha(raw) == obj["digest"],
                "BINDING",
            )
            row = inspect(raw, obj, meta, observed)
            kind, v, a = row["series"]
            key = (t["path"], t["offset"], len(raw), v)
            require(key in native, "ORPHAN")
            native.remove(key)
            require(
                a + "_USDT" in Path(t["path"]).parts
                or Path(t["path"]).stem == a + "_USDT",
                "ASSET",
            )
            series = tuple(row["series"])
            k = (series, row["cycle"] // 1000)
            require(k not in ids, "DUPLICATE")
            ids.add(k)
            old = prev.get(series)
            row["change"] = None
            if old and old["epoch"] == row["epoch"]:
                require(old["version"] <= row["version"], "VERSION")
                if (
                    old["reason"] == row["reason"] == "OK"
                    and old["cycle"] // 1000 + 1 == k[1]
                ):
                    row["change"] = int(row["quote"] != old["quote"])
            prev[series] = row
            output.append(row)
    require(not native and len(output) == meta["expected"] > 0, "MISSING")
    return output


if __name__ == "__main__":
    root = Path(sys.argv[2])
    if sys.argv[1] == "observe":
        observe(root)
    elif sys.argv[1] == "verify":
        print(json.dumps(verify(root), sort_keys=True))
