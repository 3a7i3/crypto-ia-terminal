#!/usr/bin/env python3
"""Bilan de la PR 768 : compare deux périodes du Radar à partir du journal du système. Lecture seule, aucun témoin à lancer.

journalctl -u cat-market-radar --since @T0 --until @T3 -o short-unix --no-pager | python3 bilan_768.py T0 T1 T2 T3
T0 T1 : période « avant ». T2 T3 : période « après ». Heures en secondes UTC. Critères : CRITERES_PR768.md.
"""
import json
import re
import sys

GAIN, P95, PROCHE, QUARTS, ECHECS = 15.0, 5.0, 5.0, 90, 1.0
LINE = re.compile(r"^(\d+\.\d+) \S+ ([^\[:]+)\[\d+\]: (.*)$")
CPU = re.compile(r"Consumed (?:(\d+)h )?(?:(\d+)min )?([\d.]+)(ms|s) CPU time")
# Pannes déjà vues avec l'ancien code, du 30 décembre au 1er janvier : réponse coupée par un exchange, prix de MEXC non lus.
CONNUES = re.compile(r"invalid literal for int\(\) with base 16: b''|CONTEXT_PASS_FAILED prix non lus")
BAD = re.compile(r"_FAILED|_INVALID|_SKIPPED|Failed with result|Main process exited|Traceback|Error")


def quantile(values, q):
    values = sorted(values)
    at = (len(values) - 1) * q
    low = int(at)
    return values[low] + (values[min(low + 1, len(values) - 1)] - values[low]) * (at - low)


def read(lines):
    """Une entrée par passe ; une passe sans résumé ou sans fin reste visible, avec ses messages."""
    passes, one = [], None
    for line in lines:
        found = LINE.match(line.rstrip("\n"))
        if not found:
            continue
        at, who, text = float(found[1]), found[2], found[3]
        if who == "systemd" and text.startswith("Starting "):
            one = {"start": at, "end": None, "cpu": None, "doc": None, "bad": [], "said": ""}
            passes.append(one)
        elif one is None:
            continue
        elif who == "systemd" and text.startswith("Finished "):
            one["end"] = at
        elif who == "systemd" and (cpu := CPU.search(text)):
            one["cpu"] = (int(cpu[1] or 0) * 3600 + int(cpu[2] or 0) * 60 + float(cpu[3])) / (1000 if cpu[4] == "ms" else 1)
        elif text.startswith('{"window_end_ms"'):
            one["doc"] = json.loads(text)
        elif who != "systemd":
            one["said"] += text + "\n"
        if BAD.search(text) and not text.startswith("{"):
            one["bad"].append(text[:160])
    return passes


def period(passes, start, end):
    kept = [p for p in passes if start <= p["start"] < end]
    good, quarter, seen = [], [], None
    for p in passes:  # la première passe d'un nouveau quart d'heure relit les volumes : elle se juge à part
        if p["doc"]:
            p["quart"] = seen is not None and p["doc"]["window_end_ms"] != seen
            seen = p["doc"]["window_end_ms"]
    for p in kept:
        if p["doc"] and p["end"] and p["cpu"] is not None:
            (quarter if p["quart"] else good).append(p)
    docs = [p["doc"] for p in good + quarter]
    windows = {d["window_end_ms"] // 1000 for d in docs}
    wanted = {t for t in range(-(-int(start) // 900) * 900, int(end) - 900, 900)}
    ends = sorted(p["end"] for p in good + quarter)
    asked = sum(d["candles_written"] + len(d["candles_failed"]) for d in docs)
    return {
        "passes": len(kept), "ordinaires": good, "quarts": quarter,
        "incomplètes": [p for p in kept if p not in good and p not in quarter],
        "messages": [(p["start"], m) for p in kept for m in p["bad"]],
        "quarts absents": sorted(wanted - windows),
        "contrats non lus": sum(n - r for d in docs for r, n in d["venues"].values()),
        "contrats demandés": sum(n for d in docs for _, n in d["venues"].values()),
        "bougies en échec": sum(len(d["candles_failed"]) for d in docs), "bougies demandées": asked,
        "silence max": max((b - a for a, b in zip(ends, ends[1:])), default=0),
        "univers": {k: quantile([f(d) for d in docs], 0.5) for k, f in {
            "contrats": lambda d: d["contracts"], "cryptos classées": lambda d: d["ranked"],
            "bougies écrites": lambda d: d["candles_written"],
            **{name: (lambda d, name=name: d["venues"].get(name, [0, 0])[1]) for name in docs[0]["venues"]},
        }.items()} if docs else {},
    }


def cause(one):
    """Ancienne panne connue, panne dans un des deux fichiers changés par la 768, ou cause inconnue."""
    return "connue" if CONNUES.search(one["said"]) else "768" if re.search(r"bars(_collect)?\.py|CANDLES", one["said"]) else "inconnue"


def change(before, after):
    return (after - before) / before * 100 if before else float("inf") if after else 0.0


def main(argv, lines):
    t0, t1, t2, t3 = map(float, argv)
    passes = read(lines)
    a, b = period(passes, t0, t1), period(passes, t2, t3)
    verdicts = []

    def say(name, ok, text):
        verdicts.append(ok)
        print(f"{'TENU' if ok else 'NON CONCLUANT' if ok is None else 'NON TENU':14}{name} : {text}")

    for name, p in ("avant", a), ("après", b):
        print(f"{name} : {p['passes']} passes, {len(p['ordinaires'])} ordinaires, {len(p['quarts'])} de quart d'heure, "
              f"{len(p['incomplètes'])} incomplètes, plus long silence {p['silence max']:.0f} s")
    if min(len(p[k]) for p in (a, b) for k in ("ordinaires", "quarts")) == 0:
        print("NON CONCLUANT  une période est vide")
        return 2
    enough = all(len(p["quarts"]) >= QUARTS * (e - s) / 86400 for p, s, e in ((a, t0, t1), (b, t2, t3)))
    say("données suffisantes", True if enough else None, f"{len(a['quarts'])} puis {len(b['quarts'])} quarts d'heure mesurés")
    far = {k: (v, b["univers"].get(k, 0)) for k, v in a["univers"].items() if abs(change(v, b["univers"].get(k, 0))) > PROCHE}
    say("univers comparable", None if far else True, ", ".join(f"{k} {v[0]:.0f} puis {v[1]:.0f}" for k, v in far.items())
        or ", ".join(f"{k} {v:.0f} puis {b['univers'][k]:.0f}" for k, v in list(a["univers"].items())[:3]))
    for kind in "ordinaires", "quarts":
        for what, f in ("calcul", lambda p: p["cpu"]), ("durée", lambda p: p["end"] - p["start"]):
            x, y = [f(p) for p in a[kind]], [f(p) for p in b[kind]]
            mid, top = change(quantile(x, .5), quantile(y, .5)), change(quantile(x, .95), quantile(y, .95))
            text = (f"médiane {quantile(x, .5):.1f} puis {quantile(y, .5):.1f} s ({mid:+.1f} %), "
                    f"P95 {quantile(x, .95):.1f} puis {quantile(y, .95):.1f} s ({top:+.1f} %)")
            if kind == "ordinaires" and what == "calcul":
                say("gain de calcul, passes ordinaires", mid <= -GAIN, text)
            else:
                print(f"{'':14}{what}, {kind} : {text}")
            # La durée varie déjà de 9 à 10 % d'un jour à l'autre à code égal : seule, elle ne peut pas condamner la 768.
            say(f"P95 de {what}, {kind}", top <= P95 or (None if what == "durée" else False), f"{top:+.1f} % pour {P95:.0f} % permis")
    hours = (t1 - t0) / 3600, (t3 - t2) / 3600
    total = [sum(p["cpu"] for p in q["ordinaires"] + q["quarts"]) / h for q, h in zip((a, b), hours)]
    print(f"{'':14}calcul total par heure : {total[0]:.0f} puis {total[1]:.0f} s ({change(*total):+.1f} %), "
          f"passes par heure : {a['passes'] / hours[0]:.1f} puis {b['passes'] / hours[1]:.1f}")
    causes = [cause(p) for p in b["incomplètes"]]
    rate = len(causes) / b["passes"] * 100
    say("passes en échec", False if "768" in causes else None if "inconnue" in causes or rate > ECHECS else True,
        f"{len(a['incomplètes'])} puis {len(causes)}, soit {rate:.2f} % ; causes après : "
        + (", ".join(f"{causes.count(c)} {c}" for c in sorted(set(causes))) or "aucune"))
    say("quarts d'heure publiés", not b["quarts absents"], f"absents {len(a['quarts absents'])} puis {len(b['quarts absents'])} {b['quarts absents'][:8]}")
    for name in ("contrats non lus", "contrats demandés"), ("bougies en échec", "bougies demandées"):
        rate = [p[name[0]] / p[name[1]] * 100 for p in (a, b)]
        say(name[0], rate[1] <= rate[0] + 0.1, f"{rate[0]:.3f} puis {rate[1]:.3f} %, 0,1 point de plus permis")
    print(f"{'':14}messages d'erreur : {len(a['messages'])} puis {len(b['messages'])}")
    for at, text in b["messages"][:20]:
        print(f"{'':16}{at:.0f} {text}")
    result = "NON TENU" if False in verdicts else "NON CONCLUANT" if None in verdicts else "TENU"
    print(f"\nBILAN-768 {result}. Proposition seulement : le verdict appartient à Mathieu.")
    print("À ajouter à la main : équivalence, redémarrages, cause de chaque perte (CRITERES_PR768.md).")
    return 0 if result == "TENU" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], sys.stdin))
