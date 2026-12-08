#!/usr/bin/python3 -I
"""Relais GET-only de l'opérateur vers la VM agents (AGENTS-MOVE-01 G3, étendu en É5 V4).

Écoute sur l'IP interne de l'opérateur et ne transmet QUE des GET sur 4 chemins exacts
vers 127.0.0.1. Tout le reste (autre méthode, autre chemin, corps, query) -> 403/405.
Aucune écriture disque. Le filtrage d'adresse source est fait par systemd (IPAddressAllow).
"""
import http.client
import http.server
import sys

ROUTES = {  # port d'écoute -> (port amont, chemins autorisés)
    # É5 V4 : + flux des publications MEO scellées (HISTORICAL), lu par cat-meo-pull pour l'Expert Agent.
    18090: (8090, {"/api/operator/v1/market", "/api/operator/v1/meo/publications",
                  "/api/operator/v1/chain-health"}),  # STAB-1 : Market Observer sur la chaîne MEO → Pilote
    28906: (18906, {"/api/operator/v1/spot-radar/health", "/api/operator/v1/spot-radar/scanner"}),
}
MAX_BODY = 8 * 1024 * 1024

def handler_for(up_port, paths):
    class H(http.server.BaseHTTPRequestHandler):
        server_version = "cat-market-relay"
        def _deny(self, code):
            self.send_response(code)
            self.send_header("Content-Length", "0")
            self.end_headers()
        def do_GET(self):
            if self.path not in paths or self.headers.get("Content-Length"):
                return self._deny(403)
            try:
                c = http.client.HTTPConnection("127.0.0.1", up_port, timeout=10)
                c.request("GET", self.path, headers={"Accept": "application/json"})
                r = c.getresponse()
                body = r.read(MAX_BODY + 1)
            except OSError:
                return self._deny(502)
            if len(body) > MAX_BODY:
                return self._deny(502)
            self.send_response(r.status)
            self.send_header("Content-Type", r.getheader("Content-Type", "application/json"))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def _no(self):
            self._deny(405)
        do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _no
        def log_message(self, fmt, *a):
            sys.stderr.write("%s %s\n" % (self.client_address[0], fmt % a))
    return H

if __name__ == "__main__":
    host, port = sys.argv[1], int(sys.argv[2])
    up, paths = ROUTES[port]
    http.server.ThreadingHTTPServer((host, port), handler_for(up, paths)).serve_forever()
