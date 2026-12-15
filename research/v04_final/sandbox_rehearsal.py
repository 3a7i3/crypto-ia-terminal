"""F08 — install and rollback rehearsed in a sandbox (no systemd, no VPS, no network).

    python research/v04_final/sandbox_rehearsal.py --base d5049bd... --out DIR [--cycles 2]

Layout mimics the delivery mechanism of deploy/operator_meo/install.sh: releases/<sha12> trees,
a `current` symlink, one collector process writing books.json, one API process (uvicorn) reading it
through MEO_PERP_DEPTH_PATH. systemd is replaced by plain processes; `ccxt` is an offline fake package
put first on PYTHONPATH, so BOTH the old (main) and the new collector run their real code paths.
A prober reads GET /meo/perp-depth every 250 ms and records every answer with its time.
"""
import argparse
import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FAKE_CCXT_INIT = '''"""Offline fake of ccxt for the sandbox rehearsal. Exceptions only."""
class BaseError(Exception): pass
class ExchangeError(BaseError): pass
class NetworkError(BaseError): pass
class ExchangeNotAvailable(NetworkError): pass
class RequestTimeout(NetworkError): pass
class DDoSProtection(NetworkError): pass
__version__ = "fake-sandbox"
'''
FAKE_CCXT_PRO = '''"""Offline fake of ccxt.pro: venues from tests/perp_depth_v04/fakes.py, plan from FAKE_CCXT_PLAN."""
import json, os
from tests.perp_depth_v04.fakes import Feeds, Script
from observability.perp_depth import VENUES
_plan = json.loads(os.environ.get("FAKE_CCXT_PLAN", "{}"))
_feeds = Feeds({v: Script(**_plan.get(v, {})) for v in VENUES})
globals().update({v: getattr(_feeds, v) for v in VENUES})
'''
PLAN = {"binanceusdm": {"load_failures": 10**6}, "mexc": {"lag_ms": 600, "period": 0.2},
        "bitfinex": {"timestamp": False}}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Sandbox:
    def __init__(self, root, base):
        self.root = root
        self.t0 = time.monotonic()
        self.timeline = []
        self.probes = []
        self.protected = False
        self.data = root / "var/lib/cat-meo-depth"
        self.data.mkdir(parents=True)
        self.books = self.data / "books.json"
        self.releases = root / "opt/cat-meo-depth/releases"
        self.releases.mkdir(parents=True)
        fake = root / "fakeccxt/ccxt/pro"
        fake.mkdir(parents=True)
        (fake.parent / "__init__.py").write_text(FAKE_CCXT_INIT)
        (fake / "__init__.py").write_text(FAKE_CCXT_PRO)
        self.old = self.release(base, from_git=True)
        self.new = self.release("worktree", from_git=False)
        self.collector = self.api = None
        self.port = None
        self.stop_probe = threading.Event()

    def release(self, ref, *, from_git):
        tag = ref[:12]
        rel = self.releases / tag
        rel.mkdir()
        if from_git:
            archive = subprocess.run(["git", "-C", str(REPO), "archive", ref, "observability"],
                                     check=True, capture_output=True).stdout
            subprocess.run(["tar", "-x", "-C", str(rel)], input=archive, check=True)
        else:
            shutil.copytree(REPO / "observability", rel / "observability",
                            ignore=shutil.ignore_patterns("__pycache__"))
        # Test fakes (fake exchanges only) ride along so that the fake ccxt.pro can import them.
        shutil.copytree(REPO / "tests/perp_depth_v04", rel / "tests/perp_depth_v04",
                        ignore=shutil.ignore_patterns("__pycache__", "test_*.py"))
        (rel / "tests/__init__.py").write_text("")
        return rel

    def log(self, step, **info):
        entry = {"t_s": round(time.monotonic() - self.t0, 3), "step": step, **info}
        self.timeline.append(entry)
        print(json.dumps(entry, ensure_ascii=False), flush=True)

    def env(self, rel):
        return {"PATH": os.environ["PATH"], "PYTHONPATH": f"{self.root / 'fakeccxt'}:{rel}:{REPO}",  # other API packages from the repo
                "PYTHONDONTWRITEBYTECODE": "1", "FAKE_CCXT_PLAN": json.dumps(PLAN),
                "MEO_PERP_DEPTH_PATH": str(self.books), "TZ": "UTC"}

    def current(self, rel):
        link = self.root / "opt/cat-meo-depth/current"
        tmp = link.with_name("current.tmp")
        tmp.unlink(missing_ok=True)
        tmp.symlink_to(rel)
        os.replace(tmp, link)
        return link

    def start_collector(self, rel):
        link = self.current(rel)
        proc = subprocess.Popen([sys.executable, "-B", "-m", "observability.perp_depth", str(self.books)],
                                cwd=link.resolve(), env=self.env(link.resolve()),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return proc

    def stop(self, proc, name):
        start = time.monotonic()
        proc.send_signal(signal.SIGTERM)
        try:
            out, err = proc.communicate(timeout=90)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate()
        gone = proc.poll() is not None
        self.log(f"stop {name}", exit_s=round(time.monotonic() - start, 3), returncode=proc.returncode,
                 confirmed_exit=gone, stderr_tail=err.strip().splitlines()[-1:] if err else [])
        return gone

    def start_api(self, rel, *, masked=False):
        env = self.env(rel)
        if masked:
            # Linux ENOTDIR even while the old collector publishes a valid books.json.
            env["MEO_PERP_DEPTH_PATH"] = "/dev/null/books.json"
        self.port = free_port()
        proc = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "observability.operator_api.app:app",
                                 "--host", "127.0.0.1", "--port", str(self.port), "--log-level", "warning"],
                                cwd=rel, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for _ in range(200):
            try:
                self.get("/api/operator/v1/chain-health")
                break
            except OSError:
                time.sleep(0.05)
        return proc

    def get(self, route):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{route}", timeout=2) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read() or b"null")

    def probe_depth(self, query):
        protected = self.protected
        sample = dict(t_s=round(time.monotonic()-self.t0, 3), protected=protected,
                      query=query, code=None)
        try:
            code, body = self.get("/api/operator/v1/meo/perp-depth" + query)
            sample.update(code=code, cause=body.get("cause"),
                          schema=body.get("schema", "raw/1") if code == 200 else None)
        except OSError as exc:
            sample["error"] = type(exc).__name__
        self.probes.append(sample)
        return sample

    def probe_loop(self):
        while not self.stop_probe.is_set():
            for query in ("", "?contract=3"):
                self.probe_depth(query)
            time.sleep(0.25)

    def require_closed(self, phase):
        for query in ("", "?contract=3"):
            sample = self.probe_depth(query)
            self.log(phase, query=query, code=sample["code"])
            if sample["code"] != 503:
                raise RuntimeError(f"Depth not closed: {sample}")


    def wait_publication(self, after_inode=None, timeout=90):
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            try:
                st = self.books.stat()
                if st.st_ino != after_inode and json.loads(self.books.read_text())["published_ms"]:
                    return round(time.monotonic() - start, 3), st.st_ino
            except (FileNotFoundError, ValueError, KeyError):
                pass
            time.sleep(0.05)
        return None, None

    def links(self):
        code, body = self.get("/api/operator/v1/chain-health")
        return code, [x["key"] for x in body["links"]] if code == 200 else None

    def inode(self):
        try:
            return self.books.stat().st_ino
        except FileNotFoundError:
            return None


def rehearse(sb, cycles):
    sb.log("freeze", old=sb.old.name, new=sb.new.name,
           old_perp_depth_sha256=sha(sb.old / "observability/perp_depth.py"),
           new_perp_depth_sha256=sha(sb.new / "observability/perp_depth.py"),
           old_app_sha256=sha(sb.old / "observability/operator_api/app.py"),
           new_app_sha256=sha(sb.new / "observability/operator_api/app.py"))
    sb.collector = sb.start_collector(sb.old)
    waited, _ = sb.wait_publication()
    sb.api = sb.start_api(sb.old)
    sb.log("baseline old collector + old API", first_publication_s=waited, links=sb.links())
    probe = threading.Thread(target=sb.probe_loop, daemon=True)
    probe.start()
    time.sleep(2)
    for cycle in range(1, cycles + 1):
        # ── forward ──
        sb.log(f"cycle {cycle}: try new collector while old still writes")
        intruder = sb.start_collector(sb.new)
        out, err = intruder.communicate(timeout=30)
        sb.log("intruder refused", returncode=intruder.returncode, stderr_tail=err.strip().splitlines()[-1:])
        sb.current(sb.old)                                  # the refused attempt must not move `current`
        # INDEX §2 order: strict reader first (explicit 503: the legacy producer holds no lock), then the
        # producer swap, one writer at a time.
        sb.stop(sb.api, "old API")
        sb.api = sb.start_api(sb.new)
        code, body = sb.get("/api/operator/v1/meo/perp-depth?contract=3")
        assert code == 503 and body.get("cause") == "UNLOCKED", (code, body)
        sb.log("new API up on legacy producer", links=sb.links(), code=code, cause=body.get("cause"))
        sb.stop(sb.collector, "old collector")
        before = sb.inode()
        sb.protected = False
        sb.collector = sb.start_collector(sb.new)
        waited, _ = sb.wait_publication(before)
        code, body = sb.get("/api/operator/v1/meo/perp-depth?contract=3")
        assert code == 200 and body["schema"] == "perp-depth/3"
        assert sb.get("/api/operator/v1/meo/perp-depth")[0] == 503
        sb.log("new collector first publication", first_publication_s=waited,
               within_90s=waited is not None and waited <= 90, perp_depth=sb.get("/api/operator/v1/meo/perp-depth?contract=3")[0])
        time.sleep(3)
        # ── rollback ──
        sb.log(f"cycle {cycle}: rollback")
        sb.stop(sb.collector, "new collector")
        sb.protected = True
        sb.require_closed("writer stopped")
        writer = os.open(sb.data / ".books.json.writer", os.O_RDWR)
        import fcntl
        fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)  # raises if a writer remained
        fcntl.flock(writer, fcntl.LOCK_UN)
        os.close(writer)
        code, body = sb.get("/api/operator/v1/meo/perp-depth?contract=3")
        assert code == 503 and body.get("cause") == "UNLOCKED", (code, body)
        sb.log("no writer left; new reader refuses the last snapshot", code=code, cause=body.get("cause"))
        before = sb.inode()
        sb.collector = sb.start_collector(sb.old)
        waited, _ = sb.wait_publication(before)
        sb.log("old collector fresh publication", first_publication_s=waited)
        sb.require_closed("legacy writer with strict API")
        sb.stop(sb.api, "new API")
        sb.api = sb.start_api(sb.old, masked=True)
        sb.require_closed("old API restored masked")
        sb.log("other links", links=sb.links())
        time.sleep(2)
        sb.require_closed("final refusal")
    sb.stop_probe.set()
    probe.join()
    sb.stop(sb.collector, "old collector (end)")
    sb.stop(sb.api, "old API (end)")


def windows(probes):
    """Contiguous probe runs per (code, schema) with their duration."""
    out = []
    for p in probes:
        key = (p.get("code"), p.get("schema"), p.get("cause"), p.get("error"))
        if out and out[-1]["key"] == key:
            out[-1]["until_s"] = p["t_s"]
            out[-1]["n"] += 1
        else:
            out.append({"key": key, "from_s": p["t_s"], "until_s": p["t_s"], "n": 1})
    return [{"code": w["key"][0], "schema": w["key"][1], "cause": w["key"][2], "error": w["key"][3],
             "from_s": w["from_s"], "until_s": w["until_s"], "probes": w["n"]} for w in out]


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="d5049bd210c4deccfd39f0885bbb31de25bb2a59")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cycles", type=int, default=2)
    args = parser.parse_args(argv)
    if args.cycles < 1:
        parser.error("cycles must be positive")
    root = args.out / "sandbox"
    root.mkdir(parents=True, exist_ok=False)
    sb = Sandbox(root, args.base)
    try:
        rehearse(sb, args.cycles)
    finally:
        for proc in (sb.collector, sb.api):
            if proc and proc.poll() is None:
                proc.kill()
    result = {"timeline": sb.timeline, "windows": windows(sb.probes), "probes": len(sb.probes),
              "samples": sb.probes,
              "unlocked_checks_passed": sum(e.get("code") == 503 and e.get("cause") == "UNLOCKED"
                                            for e in sb.timeline),
              "protected_503": sum(p["protected"] and p["code"] == 503 for p in sb.probes),
              "unsafe_200": sum(p["protected"] and p["code"] == 200 for p in sb.probes),
              "protected_errors": sum(p["protected"] and p["code"] is None for p in sb.probes)}
    (args.out / "f08_rehearsal.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    if any(p["protected"] and p["code"] not in (503, None) for p in sb.probes):
        raise RuntimeError("Unexpected HTTP response during rollback")
    print(json.dumps(result["windows"], indent=1))


if __name__ == "__main__":
    main()
