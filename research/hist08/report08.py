"""Private read-only campaign report. No user inputs, files or control endpoints."""

import ipaddress
import sqlite3
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer

from progress08 import status
from watch08 import DAY, ROOT, VENUES, M, now


def hour(t):
    return time.strftime("%d/%m · %H:%M:%S", time.gmtime(t / 1000))


def fmt(n):
    return f"{n:,}".replace(",", " ")


def duration(t):
    minutes = max(0, t // M)
    return f"{minutes // 60} h {minutes % 60:02}"


def render(s):
    a = s["counts"]
    t = s["asof"]
    stop = s["stop"]
    start = s["start"]
    phase = {
        "WAITING": "En attente",
        "RUNNING": "En cours",
        "STALE": "Suivi interrompu",
        "CONSOLIDATING": "Consolidation",
        "REVIEW": "À examiner",
    }[s["state"]]
    elapsed = max(0, min(t, s["heartbeat"], stop) - start)
    pct = elapsed * 100 // (2 * DAY)
    bars = "".join(
        f'<i style="height:{6 + i * 2}px;opacity:{1 if pct >= (i + 1) * 10 else 0.2}"></i>'
        for i in range(10)
    )
    rows = ""
    for v in VENUES:
        pairs = [p for p in s["pairs"] if p["venue"] == v]
        values = [sum(p[key] for p in pairs) for key in ["read", "rated", "changed"]]
        rows += (
            "<tr><th>"
            + v
            + "</th>"
            + "".join("<td>" + fmt(n) + "</td>" for n in values)
            + "</tr>"
        )
    return f"""<!doctype html><html lang=fr><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><meta http-equiv=refresh content=60>
<title>CAT · Suivi HIST-08</title><style>
:root{{--bg:#f3f7fc;--box:white;--text:#0f2a4a;--soft:#52657a;--blue:#2563eb;--line:#d9e4f0}}
@media(prefers-color-scheme:dark){{:root{{--bg:#070e18;--box:#111c2b;--text:#edf4ff;--soft:#aec2da;--blue:#89b4ff;--line:#26374a}}}}
body{{background:var(--bg);font:14px/1.5 system-ui;color:var(--text);max-width:540px;margin:15px auto;padding:0 12px;font-variant-numeric:tabular-nums}}
main{{background:var(--box);border:1px solid var(--line);border-radius:16px;padding:15px}}
h1{{font-size:21px;margin:6px 0}}h2{{font-size:15px;margin:17px 0 6px}}p,small{{font-size:12px;color:var(--soft)}}header,div{{display:flex;justify-content:space-between;align-items:center;gap:6px}}
header{{font-size:12px;font-weight:700;color:var(--blue)}}i{{display:inline-block;width:6px;margin-right:3px;border-radius:2px;background:var(--blue)}}strong{{font-size:24px}}table{{width:100%;border-collapse:collapse;font-size:12px}}td,th{{padding:6px 0;border-bottom:1px solid var(--line);text-align:right}}th:first-child{{text-align:left}}summary{{cursor:pointer;padding:12px 0}}div{{margin:5px 0}}a{{color:var(--blue)}}
</style><main><header>CAT / F02 · HIST-08 <span>{phase}</span></header>
<h1>Transactions · 48 heures</h1>
<p>Les mesures et les anomalies des 42 flux restent-elles identiques après archivage ?</p>
<div><span>{bars}</span><strong>{pct} %</strong></div>
<div><b>{duration(elapsed)} écoulées sur 48 h</b></div>
<small>Durée écoulée au dernier relevé. Fin prévue le {hour(stop)} UTC.</small>
<h2>Couverture des minutes échues</h2>
<div>Reçues <b>{fmt(a["read"])} / {fmt(s["due"])}</b></div>
<div>Absentes <b>{fmt(a["missing"])}</b></div><div>Tardives <b>{fmt(a["late"])}</b></div>
<div>Classées normales ou candidates <b>{fmt(a["rated"])}</b></div>
<div>Minutes candidates par flux <b>{fmt(a["candidates"])}</b></div>
<div>Anomalies simultanées <b>{fmt(s["shared"])}</b></div>
<h2>Contrôle des archives</h2>
<div>Identiques <b>{fmt(a["matched"])}</b></div><div>Valeurs révisées, signal stable <b>{fmt(a["revised"])}</b></div>
<div>Signal modifié <b>{fmt(a["changed"])}</b></div><div>Archive indisponible <b>{fmt(a["unverified"])}</b></div>
<div>À comparer <b>{fmt(a["pending"])}</b></div>
<details open><summary>6 plateformes · 7 actifs</summary>
<table><tr><th>Plateforme</th><th>Reçues</th><th>Classées</th><th>Signaux<br>modifiés</th></tr>{rows}</table></details>
<p>120 960 observations prévues. Une minute de grâce avant de compter les absences. Les archives sont contrôlées dix minutes après la fin de chaque heure.</p>
<b>Verdict en attente d’examen</b>
<p>Début le {hour(start)} UTC<br>Dernier passage le {hour(s["heartbeat"])} UTC<br>Page calculée le {hour(t)} UTC</p><a href="/hist08/">Actualiser</a> · <small>Automatique toutes les 60 s</small></main></html>"""


class Handler(BaseHTTPRequestHandler):
    timeout = 8

    def do_GET(self):
        if self.path != "/hist08/" or ipaddress.ip_address(
            self.client_address[0]
        ) not in ipaddress.ip_network("127.0.0.0/8"):
            return self.send_error(404)
        try:
            with closing(
                sqlite3.connect((ROOT / "hist08.db").as_uri() + "?mode=ro", uri=True)
            ) as db:
                raw = render(status(db, now())).encode()
        except (sqlite3.Error, TypeError, ValueError, KeyError):
            return self.send_error(503, "Observation unavailable")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
        )
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 18743), Handler).serve_forever()
