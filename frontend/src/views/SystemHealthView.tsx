// SYS-04 (2026-12-15) — page Système : état, incident en tête, quatre ancres (Modules, Données,
// Ressources, Incidents). Composition validée D1 (maquette SYS-03 v3). Présentation seule, en GET.
// Accueil affiche la même synthèse (HomeSystemLine) : un seul calcul, deux vues.
import "./system-health.css";
import React from "react";
import { Link } from "react-router-dom";
import { useHostCapacities, type HostRow } from "../lib/hostCapacity";
import {
  SYSTEM_HOST_INTERVAL, elapsedRead, useMonotonicNow, BLIND, DIMTXT, EXPECTED, EXPIRED_WHY, FAULT, GLOBAL, GOOD, LABEL, STATES, V1_LIMIT, fmtAge, plural, summaryLine, useSystemHealth,
  type CompState, type Component, type Family, type HealthResult, type SystemHealth,
} from "../lib/systemHealth";

const FAMS: [Family, string, string][] = [
  ["meo", "Collecte MEO", "marché observé"],
  ["pap", "Décision et PAPER", "Pilote, archive, fabrique"],
  ["api", "API et interface", "lecture, mesures"],
  ["tim", "Tâches et autres services", "scanner, OR Live"],
];

export function Badge({ s, text }: { s: CompState; text?: string }) {
  const st = STATES[s];
  return <span className="sh-badge" data-s={s} data-tone={st.tone}>
    <span className="sh-ico" aria-hidden="true"><i>{st.icon}</i></span>{text ?? st.label}</span>;
}

/** Âge courant d'une mesure horodatée : âge serveur à réception + temps écoulé depuis. */
const currentAge = (c: Component, elapsed: number) => c.t ? c.t.age0 + (c.since ?? elapsed) : null;

function subOf(c: Component, elapsed: number): string {
  if (c.why === EXPIRED_WHY) return "Observation expirée (validité propre dépassée) · relecture attendue";
  if (c.why === "absent de la réponse") return "Aucune mesure dans la réponse actuelle";
  const a = currentAge(c, elapsed);
  return a === null ? c.why : `${c.why ? c.why + " · " : ""}il y a ${fmtAge(a)}`;
}

function Facts({ c, lost }: { c: Component; lost: boolean }) {
  return <dl className="sh-facts">
    {lost && <><dt>Au dernier relevé</dt><dd>{STATES[c.s].label}, plus garanti</dd></>}
    {c.facts.map(([k, v]) => <React.Fragment key={k}><dt>{k}</dt><dd>{v}</dd></React.Fragment>)}
    <dt>Criticité</dt><dd>{c.crit}</dd>
  </dl>;
}

function Proof({ c }: { c: Component }) {
  return <details className="sh-proof"><summary>Voir la preuve ›</summary>
    <dl className="sh-facts">
      {c.facts.map(([k, v]) => <React.Fragment key={k}><dt>{k}</dt><dd>{v}</dd></React.Fragment>)}
      <dt>Limite de vérification</dt><dd>{V1_LIMIT}</dd>
    </dl></details>;
}

function famBadge(rows: Component[], lost: boolean) {
  if (lost) return <Badge s="EXPIRED" />;
  const r = rows.filter(c => c.crit !== "indéterminée");
  const a = r.filter(c => !GOOD.has(c.s) && !BLIND.has(c.s)).length, u = r.filter(c => BLIND.has(c.s)).length;
  const parts: string[] = [];
  if (a) parts.push(plural(a, "anomalie", "anomalies"));
  if (u) parts.push(`${u} non couvert${u > 1 ? "s" : ""}`);
  if (!r.length) return <Badge s="UNRATED" />;
  return parts.length ? <Badge s={a ? "DEGRADED" : "UNCOVERED"} text={parts.join(" · ")} /> : <Badge s="OK" text={`${r.length} vérifiés`} />;
}

function Alert({ r, elapsed }: { r: HealthResult; elapsed: number }) {
  const h = r.head, c = r.counts;
  const rest = () => {
    const a = c.anomalies - (r.headKind === "anomaly" ? 1 : 0), u = c.uncovered - (r.headKind === "uncovered" ? 1 : 0);
    const p: string[] = [];
    if (a) p.push(r.headKind === "anomaly" ? plural(a, "autre anomalie", "autres anomalies") : plural(a, "anomalie", "anomalies"));
    if (u) p.push(r.headKind === "uncovered" ? plural(u, "autre contrôle impossible", "autres contrôles impossibles") : plural(u, "contrôle impossible", "contrôles impossibles"));
    return p.length ? <p className="sh-also" data-role="also">+ {p.join(" et ")} dans Modules</p> : null;
  };
  if (!h) return <p className="sh-nominal"><b aria-hidden="true">✓</b>Aucune anomalie, aucun contrôle impossible.</p>;
  if (r.headKind === "uncovered") return <div className="sh-incident" data-s="UNKNOWN" data-testid="sys-head">
    <h2><span aria-hidden="true">?</span>Contrôle impossible : {h.name}</h2>
    <p>{h.why === EXPIRED_WHY ? "Observation expirée, relecture attendue." : h.why || "Aucune mesure disponible."} Ce n'est pas une panne constatée.</p>
    <Proof c={h} />{rest()}</div>;
  return <div className="sh-incident" data-s={FAULT.has(h.s) && h.crit === "critique" ? "DOWN" : "DEGRADED"} data-testid="sys-head">
    <h2><span aria-hidden="true">{STATES[h.s].icon}</span>{h.name} : {STATES[h.s].label.toLowerCase()}</h2>
    <p>{subOf(h, elapsed)}.</p>
    <p>{h.crit === "critique" ? "Composant critique." : "Impact à confirmer."}{h.depends && r.comps.some(x => x.id === h.depends && !GOOD.has(x.s)) ? " Conséquence possible du tick." : ""}</p>
    <Proof c={h} />{rest()}</div>;
}

function Header({ h, retry }: { h: SystemHealth; retry?: () => void }) {
  const r = h.result, c = r.counts, g = GLOBAL[r.state];
  const since = <p className="sh-stamp" data-testid="sys-since">Dernière réponse valide {Number.isFinite(h.sinceValid) ? <>il y a <time>{fmtAge(h.sinceValid)}</time></> : ": aucune"}</p>;
  return <section className="sh-card" aria-labelledby="sh-title" data-testid="sys-header" data-synth={r.state}
    data-counts={JSON.stringify({ a: c.anomalies, u: c.uncovered, r: c.unrated, v: c.verified })}>
    <div className="sh-head"><h2 id="sh-title" className="sh-title">État de la machine</h2>
      <span className="sh-chip" data-s={g.chip} role="status" data-testid="sys-chip"><span aria-hidden="true">{g.icon}</span>{g.label}</span></div>
    {since}
    {r.lost ? <div className="sh-lost" role="alert" data-testid="sys-lost">
      <h2>⚠ Supervision perdue</h2>
      <p>{h.chain.status === "success" ? "Les assurances sont suspendues : nouvelle mesure demandée." : "L'état actuel de la machine est inconnu."}</p>
      {retry && <button className="sh-btn" type="button" onClick={retry}>Réessayer maintenant</button>}
      <details className="sh-proof"><summary>Détails</summary><dl className="sh-facts">
        <dt>Seuil</dt><dd>130 s sans lecture valide (temps monotone du téléphone)</dd>
        <dt>Dernière erreur</dt><dd>{h.chain.status === "error" ? h.chain.code : "aucune"}</dd>
        <dt>Ce que cela ne prouve pas</dt><dd>Un arrêt de la machine</dd>
        <dt>Limite</dt><dd>Une application fermée ne peut pas alerter</dd></dl></details>
    </div> : <>
      <p className="sh-dims"><span>Fonctionnement : <b data-d={r.operational}>{DIMTXT[r.operational]}</b></span>
        <span>Intégrité scientifique : <b data-d={r.scientific}>{DIMTXT[r.scientific]}</b></span></p>
      <p className="sh-coverage" data-role="counters"><span><b>{c.verified}</b> vérifiés</span>
        <span><b>{c.anomalies}</b> {c.anomalies > 1 ? "anomalies" : "anomalie"}</span>
        <span><b>{c.uncovered}</b> {c.uncovered > 1 ? "contrôles impossibles" : "contrôle impossible"}</span>
        <span><b>{c.unrated}</b> non évalué</span></p>
      <Alert r={r} elapsed={h.sinceValid} />
    </>}
    <nav className="sh-jump" aria-label="Sections de la page">
      <a href="#sys-mod" data-role="anchor-mod">Modules<small>{r.lost ? "non garantis" : c.anomalies || c.uncovered
        ? [c.anomalies ? LABEL.anomalies(c) : "", c.uncovered ? `${c.uncovered} non couv.` : ""].filter(Boolean).join(" · ") : "4 familles"}</small></a>
      <a href="#sys-dat">Données<small>5 sources</small></a>
      <a href="#sys-res">Ressources<small>VM</small></a>
      <a href="#sys-inc" data-role="anchor-inc">Incidents<small>{r.lost ? "supervision" : c.anomalies ? LABEL.anomalies(c) : "aucune anomalie"}</small></a>
    </nav>
  </section>;
}

function Modules({ r, elapsed }: { r: HealthResult; elapsed: number }) {
  const lost = r.lost;
  return <section className="sh-card" id="sys-mod" aria-labelledby="sh-mod" data-testid="sys-modules">
    <h2 className="sh-sec" id="sh-mod">Modules</h2>
    {FAMS.map(([f, lab, sub]) => {
      const rows = r.comps.filter(x => x.fam === f);
      return <details className="sh-fam" key={f} data-testid={`fam-${f}`}><summary><span className="sh-fam-name">{lab}<small>{sub}</small></span>{famBadge(rows, lost)}</summary>
        <ul className="sh-rows">{rows.map(x => <li key={x.id} data-testid={`comp-${x.id}`} data-s={x.s}><details className="sh-row"><summary>
          <span className="sh-row-name">{x.name}</span><Badge s={lost ? "EXPIRED" : x.s} />
          <span className={"sh-row-sub" + (lost ? " sh-dim" : "")}>{subOf(x, elapsed)}</span>
          {x.depends && !GOOD.has(x.s) && <span className="sh-row-sub">Conséquence possible de : {EXPECTED.find(e => e.id === x.depends)?.name}</span>}
        </summary><Facts c={x} lost={lost} /></details></li>)}</ul></details>;
    })}
    <p className="sh-stamp">Hors périmètre actuel : VM agents, VM laboratoire, MOC (suspendu), ancien Advisor (archive).</p>
  </section>;
}

function Data({ r, elapsed }: { r: HealthResult; elapsed: number }) {
  const by = (id: string) => r.comps.find(x => x.id === id)!;
  const row = (src: string, c: Component, meta: string) => <li key={src}><span className="sh-src">{src}</span>
    <Badge s={r.lost ? "EXPIRED" : c.s} /><span className={"sh-meta" + (r.lost ? " sh-dim" : "")}>{meta}</span></li>;
  const age = (c: Component) => { const a = currentAge(c, elapsed); return a === null ? "âge non publié" : `reçu il y a ${fmtAge(a)}`; };
  return <section className="sh-card" id="sys-dat" aria-labelledby="sh-dat" data-testid="sys-data-sources">
    <h2 className="sh-sec" id="sh-dat">Données <small>réception ≠ heure de marché</small></h2>
    <ul className="sh-data">
      {row("Pilote · dernier cycle", by("pilote.tick"), "Statut du tick · qualité des bougies non vérifiée")}
      {row("Kraken · ruban BTC", by("meo.live"), `${age(by("meo.live"))} · heure exchange non exposée par la v1 · vers Marché`)}
      {row("MEXC · vue spot", by("meo.overview"), `${age(by("meo.overview"))} · vers Accueil, Marché`)}
      {row("Carnets perpétuels · 8 plateformes", by("meo.depth"), `${by("meo.depth").why} · détail dans Accueil › Couverture du marché`)}
      {row("Indicateurs (BTC · 1 h)", by("meo.ind"), by("meo.ind").why)}
    </ul>
    <Link className="sh-link" to="/paper-live/market">Détail des prix dans Marché ›</Link>
  </section>;
}

const gio = (b: number) => `${(b / 2 ** 30).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} Gio`;
function Meter({ label, used, total, mark, note }: { label: string; used: number; total: number; mark: number; note: string }) {
  const p = total ? Math.min(100, Math.round(100 * used / total)) : 0;
  return <div className="sh-meter-row"><div className="sh-meter-head"><span>{label}</span><b>{gio(used)} / {gio(total)} · {p} %</b></div>
    <div className="sh-track" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={p}>
      <span style={{ inlineSize: `${p}%` }} /><i style={{ insetInlineStart: `${mark}%` }} /></div>
    <small>{note}</small></div>;
}

const ROLE: Record<string, string> = { operator: "VM opérateur", agents: "VM agents", laboratory: "VM laboratoire" };
function HostBlock({ row, ratio, lost }: { row: HostRow; ratio: number; lost: boolean }) {
  const snap = row.snapshot;
  if (!snap) return <div className="sh-unknown" data-testid={`res-${row.host}`}><b>{row.host} : {row.status === "MISSING" ? "aucune mesure" : row.status === "FUTURE_TIMESTAMP" ? "mesure datée dans le futur" : "mesure invalide"}.</b> Ce n'est pas une machine vide.</div>;
  return <div className={"sh-host" + (lost ? " sh-dim" : "")} data-testid={`res-${row.host}`}>
    <h3 className="sh-sub">{ROLE[snap.role] ?? snap.role} · {row.host} <small>{snap.cpu_count} vCPU · relevé il y a {fmtAge(row.age_s ?? NaN)}{row.status === "STALE" ? " · mesure ancienne" : ""}</small></h3>
    <Meter label="Mémoire utilisée" used={snap.memory.total_bytes - snap.memory.available_bytes} total={snap.memory.total_bytes} mark={85}
      note="Relevé instantané · repère visuel 85 %" />
    {snap.filesystems.map(f => <Meter key={f.mount} label={`Disque ${f.mount}`} used={f.used_bytes} total={f.total_bytes} mark={ratio}
      note={`Alerte de la source ≥ ${ratio} %${f.usage_alert ? " · ALERTE publiée" : ""}`} />)}
  </div>;
}

function Resources({ lost }: { lost: boolean }) {
  const hosts = useHostCapacities(SYSTEM_HOST_INTERVAL);
  const elapsed = elapsedRead(hosts, useMonotonicNow());
  const ratio = hosts.status === "success" ? Math.round(hosts.snapshot.disk_alert_ratio * 100) : 80;
  const rows = hosts.status === "success" ? [...hosts.snapshot.hosts].sort((a, b) => (a.snapshot?.role === "operator" ? -1 : 0) - (b.snapshot?.role === "operator" ? -1 : 0)) : [];
  return <section className="sh-card" id="sys-res" aria-labelledby="sh-res" data-testid="sys-resources">
    <h2 className="sh-sec" id="sh-res">Ressources <small>{rows.length ? `${rows.length} VM` : "VM"}</small></h2>
    {hosts.status === "loading" ? <p className="sh-stamp">Lecture des mesures…</p>
      : hosts.status === "error" ? <p className="sh-unknown"><b>Mesures indisponibles ({hosts.code}).</b> Ce n'est pas une machine vide.</p>
      : <div className="sh-res">
        {rows.map(r => {
          const age = r.age_s === null ? null : r.age_s + elapsed;
          if (age !== null && age > hosts.snapshot.stale_after_s && r.status === "FRESH")
            return <p key={r.host} className="sh-unknown">{r.host} · observation expirée · relecture attendue</p>;
          return <HostBlock key={r.host} row={{ ...r, age_s: age }} ratio={ratio} lost={lost} />;
        })}
        <div className="sh-unknown"><b>Processeur : inconnu.</b> Charge, bridage et OOM non publiés (SYS-08). Aucune prévision sans historique. Hors synthèse.</div>
      </div>}
  </section>;
}

function Incidents({ r, since }: { r: HealthResult; since: number }) {
  const lost = r.lost, c = r.counts;
  const anom = r.comps.filter(x => x.crit !== "indéterminée" && !GOOD.has(x.s) && !BLIND.has(x.s));
  const blind = r.comps.filter(x => x.crit !== "indéterminée" && BLIND.has(x.s));
  return <section className="sh-card" id="sys-inc" aria-labelledby="sh-inc" data-testid="sys-incidents">
    <h2 className="sh-sec" id="sh-inc">Incidents</h2>
    {lost && <p data-role="inc-lost"><b>⚠ Supervision perdue</b> depuis {fmtAge(since)}.</p>}
    <h3 className="sh-sub">Anomalies observées <span data-role="inc-a">({lost ? "non garanties" : c.anomalies})</span></h3>
    <ul className="sh-inc">{!lost && anom.length ? anom.map(x => <li key={x.id}><p><b>{STATES[x.s].label}</b> · {x.name}
      {x.depends && anom.some(y => y.id === x.depends) ? <span className="sh-k"> (conséquence possible du tick)</span> : null}</p></li>)
      : <li><p className="sh-k">{lost ? "État au dernier relevé non garanti." : "Aucune."}</p></li>}</ul>
    <h3 className="sh-sub">Contrôles impossibles <span data-role="inc-u">({lost ? "non garantis" : c.uncovered})</span></h3>
    <ul className="sh-inc">{!lost && blind.length ? blind.map(x => <li key={x.id}><p>{x.name} · <span className="sh-k">{x.why || "aucune mesure"}</span></p></li>)
      : <li><p className="sh-k">{lost ? "—" : "Aucun."}</p></li>}</ul>
    <p className="sh-k">Non évalués : OR Live (hors synthèse). Historique non conservé aujourd'hui (SYS-07 : 30 jours, 50 Mio).</p>
  </section>;
}

/** Page Système : la synthèse commune, puis le détail. `retry` relance l'application (aucune action machine). */
export function SystemHealthView() {
  const h = useSystemHealth();
  if (!h.ready) return <section className="sh-card" data-testid="sys-header" data-synth="LOADING"><div className="sh-head"><h2 className="sh-title">État de la machine</h2>
    <span className="sh-chip" data-s="UNKNOWN" role="status">Lecture…</span></div><p className="sh-stamp">Vérification de l’état en cours.</p></section>;
  const r = h.result, elapsed = h.sinceValid;
  return <div className="sh" data-testid="sys-health">
    <Header h={h} retry={() => window.location.reload()} />
    <Modules r={r} elapsed={elapsed} />
    <Data r={r} elapsed={elapsed} />
    <Resources lost={r.lost} />
    <Incidents r={r} since={h.sinceValid} />
  </div>;
}

/** Ligne d'Accueil : même synthèse, mêmes compteurs que Système. Isolée pour ne pas redessiner toute la page chaque seconde. */
export function HomeSystemLine() {
  const h = useSystemHealth();
  const r = h.result, g = GLOBAL[r.state];
  const loading = !h.ready;
  return <div className="sh-home" data-testid="home-system" data-synth={loading ? "LOADING" : r.state}
    data-counts={JSON.stringify({ a: r.counts.anomalies, u: r.counts.uncovered, r: r.counts.unrated, v: r.counts.verified })}>
    <Link to="/paper-live/system">
      <span className="sh-chip" data-s={loading ? "UNKNOWN" : g.chip} role="status">
        <span aria-hidden="true">{loading ? "…" : g.icon}</span>{loading ? "Lecture…" : g.label}</span>
      <span className="sh-home-text">Système · {loading ? "lecture de l'état de la machine" : summaryLine(r)}</span>
      <span aria-hidden="true">›</span>
    </Link>
    <p className="sh-stamp">Dernière réponse valide {Number.isFinite(h.sinceValid) ? `il y a ${fmtAge(h.sinceValid)}` : ": aucune"}</p>
  </div>;
}
