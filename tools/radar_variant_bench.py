"""RADAR-OPT-01 : comparer des versions du Radar sur les mêmes entrées. Aucun exchange n'est appelé.

    python tools/radar_variant_bench.py scenarios CACHE DOSSIER --code R0      construit les cas de reprise et de panne
    python tools/radar_variant_bench.py run CACHE TRAVAIL SORTIE.jsonl --code DOSSIER --variant R1 --passes 8 --probe none

``--probe none`` : CPU, durée, mémoire, octets, publication. ``phases`` : CPU par phase. ``counts`` : bougies relues,
recalculées, mises en texte et contrôlées. Les sondes entourent les fonctions depuis l'extérieur : le code comparé n'est
jamais modifié, et ses fonctions portent le même nom dans toutes les versions. Les temps d'une passe sondée ne servent pas
au CPU total. Le cache vient de ``radar_profile_bench.py prepare``.
"""

import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import pickle
import shutil
import sys
import time
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent


def module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    found = sys.modules[name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(found)
    return found


bench = module("radar_profile_bench", HERE / "radar_profile_bench.py")


# ── Réponses reconstruites pour une heure ou un état non enregistrés ─────────


def _query(url: str) -> tuple:
    parts = urlsplit(url)
    return parts.netloc, parts.path, {k: v[0] for k, v in parse_qs(parts.query).items()}


def decode(url: str, raw: bytes) -> tuple | None:
    """``(exchange, contrat, pas, {ouverture en secondes: ligne brute})`` d'une réponse de bougies."""
    host, path, q = _query(url)
    doc = json.loads(raw, parse_float=Decimal)
    if "mexc" in host and "/kline/" in path:
        data = doc["data"]
        rows = {at: {k: v[i] for k, v in data.items()} for i, at in enumerate(data["time"])}
        return "MEXC", path.rsplit("/", 1)[1], q["interval"], rows
    if "okx" in host and "candles" in path:
        return "OKX", q["instId"], q["bar"], {int(r[0]) // 1000: r for r in doc["data"]}
    if "bitget" in host and "candles" in path:
        return "BITGET", q["symbol"], q["granularity"], {int(r[0]) // 1000: r for r in doc["data"]}
    if "gateio" in host and "candlesticks" in path:
        return "GATE", q["contract"], q["interval"], {r["t"]: r for r in doc}
    if "kucoin" in host and "kline" in path:
        return "KUCOIN", q["symbol"], q["granularity"], {r[0] // 1000: r for r in doc["data"] or []}
    if "hbdm" in host and "kline" in path:
        return "HTX", q["contract_code"], q["period"], {r["id"]: r for r in doc["data"]}
    return None


class Store:
    """Toutes les lignes entendues jusqu'à une passe ; la plus récente l'emporte."""

    def __init__(self, cache: Path, last: int):
        self.rows: dict = {}
        for number in range(last + 1):
            for url, answers in pickle.loads((cache / f"passe{number:03}.pkl").read_bytes())["heard"].items():
                for raw in answers:
                    found = decode(url, raw) if isinstance(raw, bytes) else None
                    if found:
                        self.rows.setdefault(found[:3], {}).update(found[3])

    def answer(self, url: str) -> bytes | None:
        host, path, q = _query(url)
        try:
            if "mexc" in host:
                rows = self.rows["MEXC", path.rsplit("/", 1)[1], q["interval"]]
                times = [t for t in sorted(rows) if int(q["start"]) <= t <= int(q["end"])]
                names = next(iter(rows.values()))
                return bench.text({"success": True, "code": 0, "data": {k: [rows[t][k] for t in times] for k in names}})
            if "okx" in host:
                rows = self.rows["OKX", q["instId"], q["bar"]]
                times = [t for t in sorted(rows, reverse=True) if t * 1000 < int(q["after"])][: int(q["limit"])]
                return bench.text({"code": "0", "data": [rows[t] for t in times], "msg": ""})
            if "bitget" in host:
                rows = self.rows["BITGET", q["symbol"], q["granularity"]]
                times = [t for t in sorted(rows) if int(q["startTime"]) < t * 1000 <= int(q["endTime"])]
                return bench.text({"code": "00000", "data": [rows[t] for t in times]})
            if "gateio" in host:
                rows = self.rows["GATE", q["contract"], q["interval"]]
                return bench.text([rows[t] for t in sorted(rows) if int(q["from"]) <= t <= int(q["to"])])
            if "kucoin" in host:
                rows = self.rows["KUCOIN", q["symbol"], q["granularity"]]
                times = [t for t in sorted(rows) if int(q["from"]) <= t * 1000 <= int(q["to"])]
                return bench.text({"code": "200000", "data": [rows[t] for t in times]})
            if "hbdm" in host:
                rows = self.rows["HTX", q["contract_code"], q["period"]]
                times = [t for t in sorted(rows) if int(q["from"]) <= t <= int(q["to"])]
                return bench.text({"status": "ok", "data": [rows[t] for t in times]})
        except KeyError:
            pass
        return None


class Learning(bench.Replay):
    """Rejeu qui complète les réponses manquantes et les garde pour les essais mesurés."""

    def __init__(self, heard: dict, store: Store):
        super().__init__(heard, "normal", 1, None)
        self.heard, self.store, self.made = heard, store, 0

    def answer(self, url: str) -> bytes:
        if url not in self.left:
            raw = self.store.answer(url)
            if raw is None:
                raise OSError("hors enregistrement")
            with self.lock:
                self.heard[url], self.left[url], self.made = [raw], [raw], self.made + 1
        return super().answer(url)


def check_store(cache: Path, last: int) -> tuple[int, int]:
    """Réponses de bougies reconstruites à l'identique, sur celles réellement reçues à cette passe."""
    store, same, total = Store(cache, last), 0, 0
    for url, answers in pickle.loads((cache / f"passe{last:03}.pkl").read_bytes())["heard"].items():
        found = decode(url, answers[-1]) if isinstance(answers[-1], bytes) else None
        if found:
            total += 1
            same += decode(url, store.answer(url))[3] == found[3]
    return same, total


# ── Cas construits ──────────────────────────────────────────────────────────


def _candles(root: Path) -> list:
    return sorted((root / "live").glob("*_USDT.json"))


def _state(cache: Path, number: int):
    return lambda root: shutil.copytree(cache / f"avant{number:03}", root)


def _partial(cache: Path, number: int):
    """Passe tuée au milieu des bougies : un fichier sur deux est déjà neuf, le classement ne l'est pas."""

    def build(root: Path) -> None:
        shutil.copytree(cache / f"avant{number:03}", root)
        for path in _candles(cache / f"avant{number + 1:03}")[::2]:
            shutil.copy2(path, root / "live" / path.name)

    return build


def _damaged(cache: Path, number: int, change):
    def build(root: Path) -> None:
        shutil.copytree(cache / f"avant{number:03}", root)
        for i, path in enumerate(_candles(root)):
            change(i, path)

    return build


def _corrupt(i: int, path: Path) -> None:
    if i % 20 == 0:
        path.write_bytes(path.read_bytes()[:50_000])  # coupé
    elif i % 20 == 1:
        path.write_bytes(b"")
    elif i % 20 == 2:
        path.write_text(path.read_text().replace('"market-candles/2"', '"market-candles/9"'))
    elif i % 20 == 3:
        path.unlink()


def _edit(position: int, wanted):
    """Change une minute close du fichier : l'exchange ne la rend donc plus à l'identique."""

    def change(i: int, path: Path) -> None:
        if not wanted(i):
            return
        doc = json.loads(path.read_bytes())
        row = doc["series"]["1m"][position]
        row[5] = str(Decimal(row[5]) + 1)
        path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n")

    return change


def _hole(i: int, path: Path) -> None:
    """Minutes manquantes, récentes ou anciennes."""
    if i % 10 > 1:
        return
    doc = json.loads(path.read_bytes())
    del doc["series"]["1m"][-30 if i % 10 else 700]
    path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n")


def scenarios(cache: Path, folder: Path, code: str) -> None:
    collect, frozen = bench.load_code(code)
    cases = {
        "reprise_11min": (16, _state(cache, 5)),
        "reprise_quart": (19, _state(cache, 15)),
        "coupee_milieu": (9, _partial(cache, 9)),
        "fichiers_abimes": (9, _damaged(cache, 9, _corrupt)),
        "correction_recente": (9, _damaged(cache, 9, _edit(-3, lambda i: i % 10 == 0))),
        "correction_ancienne": (9, _damaged(cache, 9, _edit(500, lambda i: i % 10 == 0))),
        "trous": (9, _damaged(cache, 9, _hole)),
    }
    folder.mkdir(parents=True)
    for name, (number, build) in cases.items():
        target = folder / name
        build(target / "avant000")
        doc = pickle.loads((cache / f"passe{number:03}.pkl").read_bytes())
        work = target / "travail"
        shutil.copytree(target / "avant000", work)
        frozen.time_ns, frozen.time = (lambda: doc["at"] * 1_000_000), (lambda: doc["at"] / 1000)
        collect._OPENER = replay = Learning(doc["heard"], Store(cache, number))
        clients = {n: collect.Client(collect.VENUES[n], sleep=lambda _: None) for n in collect.VENUE_NAMES}
        for client in clients.values():
            client._deadline = float("inf")
        with contextlib.redirect_stdout(io.StringIO()) as said:
            rc = collect.main(bench.options(work), clients)
        found = bench.prints(work)
        (target / "passe000.pkl").write_bytes(pickle.dumps({**doc, "heard": replay.heard, "prints": found, "rc": rc}))
        shutil.rmtree(work)
        summary = json.loads(said.getvalue())
        print(name, "rc", rc, "appels", replay.calls, "reconstruits", replay.made, "échecs", summary.get("candles_failed"), flush=True)


# ── Sondes ──────────────────────────────────────────────────────────────────


def _wrap(owner, name: str, around) -> None:
    original = getattr(owner, name)

    def probe(*args, **kwargs):
        return around(original, args, kwargs)

    setattr(owner, name, probe)


def probe_counts(collect) -> dict:
    from collections import Counter
    from threading import Lock

    held, lock, bars, bars_collect = Counter(), Lock(), collect.bars_collect.bars, collect.bars_collect

    def add(name: str, value: int) -> None:
        with lock:
            held[name] += value

    def after(name, measure):
        def around(original, args, kwargs):
            out = original(*args, **kwargs)
            add(name, measure(args, out))
            add(name + "_appels", 1)
            return out

        return around

    _wrap(bars, "held", after("reconverties", lambda a, out: len(out)))
    _wrap(bars, "aggregate", after("recalculees", lambda a, out: len(out)))
    _wrap(bars, "_rows", after("mises_en_texte", lambda a, out: len(out)))
    _wrap(bars, "_series", after("controlees", lambda a, out: len(a[0])))
    _wrap(bars_collect, "_minutes", after("minutes_lues", lambda a, out: len(out)))
    return held


def probe_phases(collect):
    """Phases mesurées avec le module de RADAR-PROFILE-01, posées de l'extérieur, identiques pour chaque version."""
    profiling = module("radar_probe", HERE.parent / "observability" / "scanner_radar" / "profiling.py")
    bars, bars_collect = collect.bars_collect.bars, collect.bars_collect

    def span(name, venue=None):
        def around(original, args, kwargs):
            with profiling.span(name, venue(args) if venue else None):
                return original(*args, **kwargs)

        return around

    def stage(name):
        def around(original, args, kwargs):
            with profiling.stage(name):
                return original(*args, **kwargs)

        return around

    first = [True]

    def candles(original, args, kwargs):
        name, first[0] = ("candles_followed" if first[0] else "candles_new"), False
        with profiling.stage(name):
            return original(*args, **kwargs)

    _wrap(bars_collect, "publish", candles)
    for owner, name, label in (
        (collect, "load", "load_previous"), (collect, "_read_all", "venues_read"), (collect, "_prices", "prices"),
        (collect.compute, "publication", "publication"), (collect.signals, "publish", "signals"),
        (collect.context_collect, "publish", "context"),
    ):  # fmt: skip
        _wrap(owner, name, stage(label))
    quick = getattr(collect, "bars_index", None)  # R2 et R3 : mêmes phases, quelques fonctions de plus
    if quick:
        for name, label in (("verify", "index.verify"), ("unseal", "index.verify"), ("first_minute", "index.verify"), ("build", "index.build"),
                            ("describe", "index.describe"), ("seal", "index.write")):  # fmt: skip
            _wrap(quick, name, span(label))
        _wrap(quick.Incremental, "finish", stage("index_finish"))
        _wrap(collect, "store", span("write.file"))
        _wrap(collect, "encode", span("candles.encode"))
    reading = [("read_at", "candles.other"), ("parse", "candles.load")] if quick else [("read_market", "candles.other"), ("load", "candles.load")]
    for owner, name, label in (
        *((bars_collect, *item) for item in reading), (bars, "held", "candles.rebuild"),
        (bars, "aggregate", "candles.aggregate"), (bars, "_rows", "candles.format"), (bars, "validate", "candles.validate"),
        (bars_collect, "_minutes", "http.minutes"), *([] if quick else [(collect, "write", "write.file")]),
    ):  # fmt: skip
        _wrap(owner, name, span(label))
    return profiling


def _memory() -> dict:
    lines = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
    return {name: int(lines[name].split()[0]) * 1024 for name in ("VmRSS", "VmHWM")}


def _io() -> dict:
    return {k: int(v) for k, v in (line.split(": ") for line in Path("/proc/self/io").read_text().splitlines())}


def once(args, collect, frozen, cache: Path, number: int, root: Path) -> dict:
    doc = pickle.loads((cache / f"passe{number:03}.pkl").read_bytes())
    if not getattr(args, "ready", False):  # ``radar_opt_campaign`` a déjà préparé l'état et ses index
        shutil.copytree(cache / f"avant{number:03}", root)
    if args.pick:
        reduce_by_activity(collect, root, args.pick, args.size)
    published: dict = {}

    def write(original, given, kwargs):
        out = original(*given, **kwargs)
        if given[0].name == "radar.json":
            published.update(wall=time.perf_counter(), cpu=time.process_time())
        return out

    counts = probe_counts(collect) if args.probe == "counts" else None
    profiling = probe_phases(collect) if args.probe == "phases" else None
    _wrap(collect, "write", write)
    journal = root / "mesure.jsonl"
    session = profiling.session(journal) if profiling else contextlib.nullcontext()
    Path("/proc/self/clear_refs").write_text("5")  # remet à zéro le pic de mémoire
    memory, before = _memory(), _io()
    wall, cpu = time.perf_counter(), time.process_time()
    with session:
        done = bench.once(collect, frozen, root, doc, "normal", None, None)
    after, peak = _io(), _memory()
    record = profiling and profiling.operations, json.loads(journal.read_text()) if journal.exists() else None
    journal.unlink(missing_ok=True)
    found = bench.prints(root)
    digest = hashlib.sha256(json.dumps(found, sort_keys=True).encode()).hexdigest()
    out = {
        **done, "variant": args.variant, "scenario": args.scenario, "passe": number, "probe": args.probe, "pick": args.pick,
        "same": found == doc["prints"], "digest": digest, "files": len(found),
        "publish_wall_s": published["wall"] - wall if published else None,
        "publish_cpu_s": published["cpu"] - cpu if published else None,
        "rss_before": memory["VmRSS"], "peak_added": peak["VmHWM"] - memory["VmRSS"], "rss_after": peak["VmRSS"],
        "bytes_read": after["rchar"] - before["rchar"], "bytes_written": after["wchar"] - before["wchar"],
        "counts": dict(counts) if counts is not None else None, "python": sys.version.split()[0],
    }  # fmt: skip
    if record[1]:
        out["phases"] = {s["phase_name"]: s["process_cpu_time_ns"] / 1e6 for s in record[1]["stages"] if s["call_count"]}
        inner: dict = {}
        for item in record[0](record[1]):
            inner[item["phase_name"]] = inner.get(item["phase_name"], 0) + item["thread_cpu_time_ns"] / 1e6
        out["inner"] = inner
    return out


def reduce_by_activity(collect, root: Path, pick: str, size: int) -> None:
    """Les ``size`` actifs classés les plus (``high``) ou les moins (``low``) échangés du quart d'heure."""
    path = root / "state" / "radar.json"
    radar = json.loads(path.read_bytes())
    rows = sorted((r for r in radar["rows"] if r["status"] == "RANKED"), key=lambda r: Decimal(r["volume_usdt"]))
    rows = rows[-size:] if pick == "high" else rows[:size]
    venues = [{k: v for k, v in item.items() if k != "ranked"} for item in radar["venues"]]
    doc = collect.compute.publication(rows, {}, radar["window"]["start_ms"], radar["generated_ms"], venues)
    collect.write(path, collect.validate(doc))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    first = commands.add_parser("scenarios")
    first.add_argument("cache", type=Path)
    first.add_argument("folder", type=Path)
    first.add_argument("--code", required=True)
    third = commands.add_parser("check")
    third.add_argument("cache", type=Path)
    third.add_argument("--passes", default="8,18")
    second = commands.add_parser("run")
    second.add_argument("cache", type=Path)
    second.add_argument("work", type=Path)
    second.add_argument("output", type=Path)
    second.add_argument("--code", required=True)
    second.add_argument("--variant", required=True)
    second.add_argument("--scenario", default="ordinaire")
    second.add_argument("--passes", default="0")
    second.add_argument("--probe", choices=("none", "phases", "counts"), default="none")
    second.add_argument("--pick", choices=("high", "low"))
    second.add_argument("--size", type=int, default=50)
    args = parser.parse_args()
    if args.command == "scenarios":
        return scenarios(args.cache, args.folder, args.code)
    if args.command == "check":
        for number in map(int, args.passes.split(",")):
            print(number, "réponses reconstruites à l'identique : %d sur %d" % check_store(args.cache, number))
        return None
    collect, frozen = bench.load_code(args.code)
    args.work.mkdir(parents=True)
    passes = [int(n) for n in args.passes.split(",")]
    assert len(passes) == 1, "un processus neuf par passe"
    done = once(args, collect, frozen, args.cache, passes[0], args.work / "etat")
    with args.output.open("a") as stream:
        stream.write(json.dumps(done) + "\n")
    shutil.rmtree(args.work)
    return None


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    main()
