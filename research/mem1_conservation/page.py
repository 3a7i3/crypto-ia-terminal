"""One self-contained phone page from the monitor's state. It shows, it never recomputes a verdict."""
from __future__ import annotations

from html import escape

from research.mem1_conservation import day as d
from research.mem1_conservation.monitor import LOST, REPLAY_OK, VERIFIED, fr, label, meaning

CSS = """
:root{color-scheme:light dark;--bg:light-dark(#f4f5f3,#101512);--card:light-dark(#fff,#18201c);--ink:light-dark(#17201c,#e8eeea);--mut:light-dark(#5a6660,#9daaa3);
--line:light-dark(#d9ded9,#2c3731);--ok:light-dark(#1b6b45,#6fcf9b);--warn:light-dark(#8a5300,#e9b35c);--bad:light-dark(#a52a22,#ff8d83)}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.45 system-ui,sans-serif}
main{max-width:640px;margin:auto;padding:16px}h1{font-size:1.45rem;line-height:1.2;margin:.2em 0 .3em;text-wrap:balance}h2{font-size:1.05rem;margin:0 0 .5em}
section{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:12px 0}
p{margin:.35em 0}.mut{color:var(--mut);font-size:.875rem}.ok{color:var(--ok)}.warn{color:var(--warn)}.bad{color:var(--bad)}
dl{display:grid;grid-template-columns:auto 1fr;gap:6px 14px;margin:0}dt{color:var(--mut)}dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}
ul{list-style:none;margin:0;padding:0}li{border-top:1px solid var(--line);padding:10px 0}li:first-child{border:0;padding-top:0}
.row{display:flex;justify-content:space-between;gap:12px}.row b:last-child{text-align:right}
"""
DAY_STATUS = {VERIFIED: ("Sauvegardée", "ok"), LOST: ("Perdue", "bad"), "CONFLICT": ("Conflit", "bad"),
              "DEGRADED": ("Copie à réparer", "bad"), "NO_RECEIPT": ("Non sauvegardée", "warn")}


def num(n):
    return f"{n:,}".replace(",", "\u202f")


def when(ms):
    return d.iso(ms)[8:10] + "/" + d.iso(ms)[5:7] + " à " + d.iso(ms)[11:16] + " UTC" if ms else "jamais"


def _upper(text):
    return text[0].upper() + text[1:]


def _plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def headline(state):
    left = len(state["unresolved"])
    if state["all_clear"]:
        return "Toutes les journées attendues sont sauvegardées", "ok"
    if left:
        return _plural(left, "journée n'est pas sauvegardée", "journées ne sont pas sauvegardées"), "bad"
    if state["all_conserved"]:
        return "Journées sauvegardées, un rapport est à examiner", "warn"
    return "Journées sauvegardées, mais un contrôle a échoué", "warn"


def _coverage(x):
    c = x["coverage"]
    if not c:
        return "Minutes enregistrées : inconnues"
    parts = [f"{num(c['recorded'])} / {num(c['expected'])} minutes"]
    if c["inner_missing"]:
        hole = c["inner_holes"][0]
        parts.append(f"trou de {c['inner_missing']} min" + (f" dès {hole['from'][11:16]}" if len(c["inner_holes"]) == 1
                                                           else f" en {len(c['inner_holes'])} plages"))
    if c["before_first"]:
        parts.append(f"rien avant {d.iso(c['first_minute_ms'])[11:16]}")
    if c["after_last"]:
        parts.append(f"rien après {d.iso(c['last_minute_ms'])[11:16]}")
    return ", ".join(parts)


def _report(x):
    text = {"REPORT_VERIFIED": "rapport vérifié", "REPORT_ABSENT": "rapport non rattaché",
            "REPORT_VERSION_UNKNOWN": "rapport reçu, contenu non vérifié (version inconnue)"}.get(
                x["report_state"], "rapport reçu, non validé")
    return text + (", une autre version gardée à part" if x["report"] and x["report_copies"] > 1 else "")


def body(state):
    title, tone = headline(state)
    m, replay, late = state["minutes"], state["last_replay"], state["unresolved"]
    out = [f'<p class="mut">Conservation I1 · contrôle du {when(state["at_ms"])}</p><h1 class="{tone}">{title}</h1>']
    todo = [(label(k), *meaning(v["reason"])) for k, v in sorted(state["incidents"].items(), key=lambda kv: (kv[0].startswith("DAY/"), kv[0]))]
    if todo:
        out.append("<section><h2>À faire</h2><ul>" + "".join(
            f"<li><b>{escape(a)}</b><p>{escape(_upper(b))}.</p><p class=mut>{escape(c)}</p></li>"
            for a, b, c in todo) + "</ul></section>")
    else:
        out.append("<section><h2>À faire</h2><p>Rien.</p></section>")
    unknown = f" ({_plural(m['unknown_days'], 'journée inconnue', 'journées inconnues')})" if m["unknown_days"] else ""
    last = state["last_verified_day"]
    replay_txt = "jamais exécutée" if not replay else (
        f"identique jusqu'au {fr(replay['last_day'])}, " if replay["status"] in REPLAY_OK and replay["last_day"] else
        "échec, ") + when(replay["at_ms"])
    vault = state["vault"]
    out.append("<section><h2>En bref</h2><dl>"
               f"<dt>Dernier jour validé</dt><dd>{fr(last) if last else 'aucun'}</dd>"
               f"<dt>Plus ancien en retard</dt><dd>{fr(late[0]) if late else 'aucun'}</dd>"
               f"<dt>Intégrité du coffre</dt><dd>{'inconnue' if not vault else 'vérifiée' if vault['ok'] else 'altérée'}</dd>"
               f"<dt>Minutes enregistrées</dt><dd>{num(m['recorded'])} / {num(m['expected'])}{unknown}</dd>"
               f"<dt>Dernière restauration</dt><dd>{replay_txt}</dd>"
               f"<dt>Machine source vue</dt><dd>{when(state['last_seen']['producer'])}</dd>"
               f"<dt>Vérificateur vu</dt><dd>{when(state['last_seen']['verifier'])}</dd></dl></section>")
    out.append("<section><h2>Jour par jour</h2><ul>")
    for x in reversed(state["days"]):
        text, tone = DAY_STATUS[x["status"]]
        why = "" if x["status"] == VERIFIED else f"<p>{escape(_upper(meaning(x['reason'])[0]))}" + (
            f" <span class=mut>(déclaré par le {'producteur' if x['declared_by'] == 'producer' else 'vérificateur'})</span>"
            if x["declared_by"] else "") + ".</p>"
        proof = f"empreinte {x['receipt']['gz_sha256'][:12]}, " if x["receipt"] else ""
        out.append(f'<li><div class=row><b>{fr(x["day"])}</b><b class={tone}>{text}</b></div>{why}'
                   f'<p class=mut>{_coverage(x)}</p><p class=mut>{proof}{_report(x)}</p></li>')
    out.append("</ul></section><p class=mut>Une journée sauvegardée peut contenir des trous : la sauvegarde prouve les "
               "octets, pas la couverture. Si ce contrôle date de plus de 26 heures, la surveillance elle-même est arrêtée."
               "</p>")
    return "\n".join(out)


def html(state, *, note=""):
    return ("<!DOCTYPE html><html lang=fr><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Conservation I1</title><style>{CSS}</style><main>"
            + (f"<p class=mut>{escape(note)}</p>" if note else "") + body(state) + "</main></html>\n")


def demonstration(views, rows):
    """The three views behind a selector, the alerts really written by the monitor, and the T01–T18 table."""
    names = {"normal": "Normal", "panne": "Panne de 48 h", "reprise": "Après reprise"}
    tabs = "".join(f'<input type=radio name=v id=v-{k}{" checked" if k == "panne" else ""}><label for=v-{k}>{t}</label>'
                   for k, t in names.items())
    show = "".join(f"#v-{k}:checked~#p-{k}{{display:block}}" for k in names)
    alerts = next(r["evidence"].get("alerts", []) for r in rows if r["id"] == "T12")
    verdict = {"PASS": ("Réussi (synthétique)", "ok"), "FAIL": ("Échec", "bad"), "NOT_RUN": ("Non exécuté", "warn")}
    table = "".join(f'<li><div class=row><b>{r["id"]} · {escape(r["title"])}</b><b class={verdict[r["status"]][1]}>'
                    f'{verdict[r["status"]][0]}</b></div><p class=mut>Attendu : {escape(r["expected"])}</p>'
                    f'<p>{escape(r["obtained"])}</p></li>' for r in rows)
    css = CSS + ("input[type=radio]{position:absolute;opacity:0}label{display:inline-block;padding:9px 13px;margin:0 6px 10px 0;"
                 "border:1px solid var(--line);border-radius:10px;background:var(--card);cursor:pointer}"
                 "input:checked+label{border-color:var(--ink);font-weight:600}input:focus-visible+label{outline:3px solid var(--ok)}"
                 ".view{display:none}pre{white-space:pre-wrap;font:inherit;margin:0}" + show)
    return ("<!DOCTYPE html><html lang=fr><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>MEM-1 · démonstration</title><meta name='claude:search' content='Démonstration mobile de la conservation autonome des journées I1 : trois états simulés, alertes et tableau des essais T01 à T18.'><style>{css}</style><main><p class=mut>MEM-1 · banc du prototype, données "
            "synthétiques, horloge simulée. Rien n'est installé. T18 et la partie réelle de T03 attendent les pièces privées."
            f"</p>{tabs}" + "".join(f"<div class=view id=p-{k}>{body(views[k])}</div>" for k in names)
            + "<section><h2>Messages que tu aurais reçus</h2><ul>" + "".join(f"<li><pre>{escape(a)}</pre></li>" for a in alerts)
            + f"</ul></section><section><h2>Résultats T01 à T18</h2><ul>{table}</ul></section></main></html>\n")
