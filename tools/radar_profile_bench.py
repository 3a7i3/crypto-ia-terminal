"""RADAR-PROFILE-01 : banc hors production du Scanner Radar. Aucun exchange n'est appelé.

    python tools/radar_profile_bench.py prepare ENREGISTREMENT CACHE
    python tools/radar_profile_bench.py run CACHE TRAVAIL SORTIE.jsonl --case normal [--passes 3,5] [--code DOSSIER]

``ENREGISTREMENT`` : passes réelles gardées le 2026-12-29 pour SYS-02 (réponses publiques des six exchanges, état de départ).
Chaque passe rejouée part du même état, à l'heure figée de l'enregistrement, donc demande les mêmes adresses. Les réponses
repassent par ``http_get`` et ``json.loads``. Les attentes de cadence sont supprimées : le temps mur du banc n'est pas celui
de la production. ``--transport tls`` ajoute une vraie connexion HTTPS par appel, vers cette machine seulement.

L'enregistrement est au format pickle : n'ouvrir que celui dont l'empreinte SHA-256 est connue.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import multiprocessing
import os
import pickle
import random
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import types
import urllib.request
from decimal import Decimal
from pathlib import Path

CASES = ("normal", "venue_down", "http_429", "bad_json", "empty_data", "all_down", "size")
LISTINGS = ("contract/detail", "public/instruments", "market/contracts?", "usdt/contracts", "contracts/active", "swap_contract_info")


def text(value) -> bytes:
    """JSON dont les nombres décimaux gardent leur écriture exacte."""
    raw = json.dumps(value, separators=(",", ":"), default=lambda d: f"\x01{d}\x01" if isinstance(d, Decimal) else 1 / 0)
    return re.sub(r'"\\u0001([^"\\]+)\\u0001"', r"\1", raw).encode()


def prints(root: Path) -> dict:
    files = (p for p in sorted(root.rglob("*")) if p.is_file() and not p.name.startswith("."))
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def options(root: Path) -> list:
    state = root / "state"
    return ["--output", str(state / "radar.json"), "--candles", str(root / "live"), "--context", str(state / "contexte")]


class Replay:
    """Remplace l'ouverture d'URL : mêmes octets JSON, sans réseau."""

    def __init__(self, heard: dict, case: str, seed: int, tls):
        self.left = {url: list(answers) for url, answers in heard.items()}
        self.case, self.tls, self.lock = case, tls, threading.Lock()
        self.draw, self.unknown, self.calls = random.Random(seed), 0, 0
        chosen = random.Random(seed)
        self.hit = {url for url in sorted(heard) if chosen.random() < 0.05}

    def answer(self, url: str) -> bytes:
        with self.lock:
            self.calls += 1
            queue = self.left.get(url)
            if queue is None:
                self.unknown += 1
                raise OSError("hors enregistrement")
            found = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(found, tuple):
            raise _failure(found[2])
        if self.case == "all_down" or self.case == "venue_down" and "kucoin" in url:
            raise _failure(None)
        if self.case == "size" and any(part in url for part in LISTINGS):
            raise _failure(None)  # la liste manque : seuls les contrats gardés dans l'état réduit sont lus
        if self.case == "http_429" and url in self.hit:
            raise _failure(429)
        if self.case == "bad_json" and url in self.hit:
            return found[: len(found) // 2]
        if self.case == "empty_data" and url in self.hit:
            return b'{"success":true,"code":"0","status":"ok","data":[]}'
        return found

    def open(self, request, timeout=None):
        raw = self.answer(request.full_url)
        return io.BytesIO(raw) if self.tls is None else self.tls(raw, request, timeout)


def _failure(code: int | None) -> OSError:
    exc = OSError("panne simulée")
    exc.code = code
    return exc


# ── HTTPS vers cette machine ────────────────────────────────────────────────


def _serve(folder: str, pipe) -> None:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    held: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            size = int(self.headers["X-Size"])
            raw = held.setdefault(self.headers["X-Digest"], None) or (Path(folder) / self.headers["X-Digest"]).read_bytes()
            assert len(raw) == size
            self.send_response(200)
            self.send_header("Content-Length", str(size))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_):
            pass

    class Server(ThreadingHTTPServer):
        request_queue_size = 256
        daemon_threads = True

        def finish_request(self, request, address):  # la poignée de main se fait dans le fil de la demande
            super().finish_request(context.wrap_socket(request, server_side=True), address)

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(Path(folder) / "cert.pem", Path(folder) / "key.pem")
    server = Server(("127.0.0.1", 0), Handler)
    pipe.send(server.server_address[1])
    server.serve_forever()


@contextlib.contextmanager
def tls_server(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost",
         "-addext", "subjectAltName=DNS:localhost", "-keyout", folder / "key.pem", "-out", folder / "cert.pem"],
        check=True, capture_output=True,
    )  # fmt: skip
    here, there = multiprocessing.Pipe()
    process = multiprocessing.Process(target=_serve, args=(str(folder), there), daemon=True)
    process.start()
    port = here.recv()
    # Même construction que ``collect._OPENER`` : certificats du système chargés, une connexion neuve par appel.
    context = ssl.create_default_context()
    context.load_verify_locations(folder / "cert.pem")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context))

    def fetch(raw: bytes, request, timeout):
        digest = hashlib.sha256(raw).hexdigest()
        path = folder / digest
        if not path.exists():
            path.write_bytes(raw)
        headers = {**dict(request.header_items()), "X-Size": str(len(raw)), "X-Digest": digest}
        return opener.open(urllib.request.Request(f"https://localhost:{port}/", headers=headers), timeout=timeout)

    def warm(answers) -> None:
        """Empreintes et fichiers prêts avant la mesure."""
        for raw in answers:
            if isinstance(raw, bytes):
                (folder / hashlib.sha256(raw).hexdigest()).write_bytes(raw)

    fetch.warm = warm
    try:
        yield fetch
    finally:
        process.terminate()
        process.join()


# ── Passes ──────────────────────────────────────────────────────────────────


def load_code(folder: str):
    sys.path.insert(0, folder)
    from observability.scanner_radar import collect

    assert Path(collect.__file__).resolve().is_relative_to(Path(folder).resolve())
    frozen = types.SimpleNamespace(**{name: getattr(time, name) for name in dir(time) if not name.startswith("__")})
    for name, module in list(sys.modules.items()):
        ours = name.startswith("observability.scanner_radar") and not name.endswith(".profiling")
        if ours and getattr(module, "time", None) is time:
            module.time = frozen
    collect.CLOCK_TOLERANCE_MS = 600_000  # l'heure est figée au début de la passe
    return collect, frozen


def once(collect, frozen, root: Path, doc: dict, case: str, tls, journal: Path | None, seed: int = 1) -> dict:
    frozen.time_ns = lambda: doc["at"] * 1_000_000
    frozen.time = lambda: doc["at"] / 1000
    collect._OPENER = replay = Replay(doc["heard"], case, seed, tls)
    clients = {name: collect.Client(collect.VENUES[name], sleep=lambda _: None) for name in collect.VENUE_NAMES}
    for client in clients.values():
        client._deadline = float("inf")
    argv = options(root) + (["--profile", str(journal)] if journal else [])
    quiet, errors = io.StringIO(), io.StringIO()
    wall, cpu = time.perf_counter(), time.process_time()
    with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(errors):
        code = collect.main(argv, clients)
    cpu, wall = time.process_time() - cpu, time.perf_counter() - wall
    # Les fils ont pu répondre dans un autre ordre : seule la dernière ligne de sortie compte, pas son ordre d'écriture.
    return {"rc": code, "cpu_s": cpu, "wall_s": wall, "calls": replay.calls, "unknown": replay.unknown,
            "stdout": quiet.getvalue().strip(), "stderr": errors.getvalue().strip()}  # fmt: skip


def prepare(source: Path, cache: Path) -> None:
    """Réponses en octets JSON, et état d'avant chaque passe."""
    cache.mkdir(parents=True)
    root = cache / "avant000"
    shutil.copytree(source / "depart", root)
    collect, frozen = load_code(str(Path(__file__).resolve().parents[1]))
    files = sorted(source.glob("passe*.pkl"))
    for i, path in enumerate(files):
        doc = pickle.loads(path.read_bytes())
        heard = {url: [text(pickle.loads(a[1])) if a[0] == "ok" else a for a in found] for url, found in doc["heard"].items()}
        out = {"at": doc["at"], "rc": doc["rc"], "prints": doc["prints"], "live_cpu_s": doc["cpu"], "live_wall_s": doc["wall"]}
        (cache / f"passe{i:03}.pkl").write_bytes(pickle.dumps({**out, "heard": heard}))
        after = cache / f"avant{i + 1:03}"
        shutil.copytree(root, after)
        done = once(collect, frozen, after, {**out, "heard": heard}, "normal", None, None)
        print(i, done["rc"], done["calls"], "identique" if prints(after) == doc["prints"] else "DIFFÉRENT", flush=True)
        root = after


def reduce(collect, root: Path, count: int, quarter: bool) -> None:
    """Univers réduit à ``count`` actifs, tirés régulièrement du classement complet."""
    path = root / "state" / "radar.json"
    radar = json.loads(path.read_bytes())
    rows = [r for r in radar["rows"] if quarter or r["status"] == "RANKED"]
    rows = [rows[i * len(rows) // count] for i in range(min(count, len(rows)))]
    venues = [{k: v for k, v in item.items() if k != "ranked"} for item in radar["venues"]]
    doc = collect.compute.publication(rows, {}, radar["window"]["start_ms"], radar["generated_ms"], venues)
    collect.write(path, collect.validate(doc))
    store = root / "state" / collect.VOLUMES
    kept, names = json.loads(store.read_bytes()), {r["base"] for r in rows}
    kept["venues"] = {n: {c: e for c, e in v.items() if e["asset"] in names} for n, v in kept["venues"].items()}
    collect.write(store, kept, collect.volumes.MAX_BYTES)


def fill_history(root: Path, count: int) -> None:
    """Contexte plein, comme en production : le relevé du plus ancien quart d'heure est recopié vers le passé."""
    folder = root / "state" / "contexte" / "quarts"
    ends = sorted(int(path.stem) for path in folder.glob("*.json"))
    model = json.loads((folder / f"{ends[0]}.json").read_bytes())
    for i in range(1, count):
        end = ends[0] - i * 900_000
        (folder / f"{end}.json").write_text(json.dumps({**model, "window_end_ms": end}, separators=(",", ":")))


def amplify(dose: int) -> None:
    """Refait ``dose`` fois le travail de chaque repère, pour mesurer son coût au-dessus du bruit."""
    profiling = sys.modules["observability.scanner_radar.profiling"]
    original = profiling.span

    def span(name, venue=None):
        for _ in range(dose - 1):
            with original(name, venue) as item:
                item.add(1, 1)
        return original(name, venue)

    for name, module in list(sys.modules.items()):
        if name.startswith("observability.scanner_radar.") and getattr(module, "span", None) is original:
            module.span = span


def run(args) -> None:
    collect, frozen = load_code(args.code)
    if args.dose > 1:
        amplify(args.dose)
    work, output = Path(args.work), Path(args.output)
    work.mkdir(parents=True)
    profiled = hasattr(collect, "session")
    context = tls_server(work / "tls") if args.transport == "tls" else contextlib.nullcontext()
    with context as tls, output.open("a") as stream:
        for number in map(int, args.passes.split(",")):
            doc = pickle.loads((Path(args.cache) / f"passe{number:03}.pkl").read_bytes())
            if tls:
                tls.warm(raw for found in doc["heard"].values() for raw in found)
            for i in range(args.repeat):
                for mode in ("off", "on", "on", "off")[2 * (i % 2) :][:2] if args.mode == "both" else (args.mode,):
                    root = work / "etat"
                    shutil.rmtree(root, ignore_errors=True)
                    shutil.copytree(Path(args.cache) / f"avant{number:03}", root)
                    if args.case == "size":
                        reduce(collect, root, args.size, args.quarter)
                    if args.history:
                        fill_history(root, args.history)
                    journal = work / "mesure.jsonl"
                    journal.unlink(missing_ok=True)
                    done = once(collect, frozen, root, doc, args.case, tls, journal if mode == "on" and profiled else None)
                    found = prints(root)
                    done.update(
                        passe=number, case=args.case, size=args.size, mode=mode, transport=args.transport,
                        python=sys.version.split()[0], same=found == doc["prints"],
                        digest=hashlib.sha256(json.dumps(found, sort_keys=True).encode()).hexdigest(), files=len(found),
                        profile=json.loads(journal.read_text()) if journal.exists() else None,
                    )  # fmt: skip
                    stream.write(json.dumps(done) + "\n")
                    stream.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    first = commands.add_parser("prepare")
    first.add_argument("source", type=Path)
    first.add_argument("cache", type=Path)
    second = commands.add_parser("run")
    for name in ("cache", "work", "output"):
        second.add_argument(name)
    second.add_argument("--case", choices=CASES, default="normal")
    second.add_argument("--passes", default="3")
    second.add_argument("--repeat", type=int, default=1)
    second.add_argument("--mode", choices=("on", "off", "both"), default="both")
    second.add_argument("--transport", choices=("memory", "tls"), default="memory")
    second.add_argument("--dose", type=int, default=1, help="refait chaque repère N fois, pour l'étude du surcoût")
    second.add_argument("--size", type=int, default=0)
    second.add_argument("--history", type=int, default=0, help="nombre de relevés de contexte gardés avant la passe")
    second.add_argument("--quarter", action="store_true", help="avec --case size : réduit aussi les actifs hors classement")
    second.add_argument("--code", default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.source, args.cache)
    else:
        run(args)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    main()
