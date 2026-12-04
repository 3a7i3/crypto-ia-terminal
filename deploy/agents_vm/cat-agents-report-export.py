#!/usr/bin/python3 -I
"""VM agents — export GET-only des rapports d'agents vers l'opérateur (AGENTS-MOVE-01 G4).

Un seul chemin : GET /reports.tar -> archive tar (non compressée) de
  reports/                         (Cartographer)
  follow/                          (mission et SHA de main suivis)
  agent-reports/observation/       (DPA, Market Observer)
lus sous /srv/cat-agents. Liens symboliques et fichiers spéciaux ignorés.
Tout autre méthode ou chemin -> 403/405. Aucune écriture disque.
L'adresse source est filtrée par systemd (IPAddressAllow=10.128.0.2).
"""
import http.server
import io
import os
import sys
import tarfile

ROOT = "/srv/cat-agents"
TREES = ("reports", "follow", "agent-reports/observation")
MAX_BYTES = 256 * 1024 * 1024

def build():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as t:
        for tree in TREES:
            base = os.path.join(ROOT, tree)
            for d, dirs, files in os.walk(base, followlinks=False):
                dirs[:] = sorted(x for x in dirs if not os.path.islink(os.path.join(d, x)))
                for f in sorted(files):
                    p = os.path.join(d, f)
                    if os.path.islink(p) or not os.path.isfile(p) or f.endswith(".partial"):
                        continue
                    ti = t.gettarinfo(p, arcname=os.path.relpath(p, ROOT))
                    ti.uid = ti.gid = 0
                    ti.uname = ti.gname = ""
                    ti.mode = 0o640
                    with open(p, "rb") as fh:
                        t.addfile(ti, fh)
                    if buf.tell() > MAX_BYTES:
                        raise OverflowError
    return buf.getvalue()

class H(http.server.BaseHTTPRequestHandler):
    server_version = "cat-agents-report-export"
    def _deny(self, code):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()
    def do_GET(self):
        if self.path != "/reports.tar":
            return self._deny(403)
        try:
            body = build()
        except (OSError, OverflowError):
            return self._deny(500)
        self.send_response(200)
        self.send_header("Content-Type", "application/x-tar")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def _no(self): self._deny(405)
    do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _no
    def log_message(self, fmt, *a):
        sys.stderr.write(f"{self.client_address[0]} {fmt % a}\n")

if __name__ == "__main__":
    http.server.HTTPServer((sys.argv[1], int(sys.argv[2])), H).serve_forever()
