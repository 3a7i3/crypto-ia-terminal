// 2026-12-09 — Accueil « la machine en un coup d'œil » (simplification de l'interface, lot 2).
// Présentation seule, en GET : santé de la chaîne (chain-health), état PAPER du Pilote (pilote/state)
// et phrase d'état du marché MEO (spot-overview). Aucune valeur financière recalculée : capital, ROI
// et drawdown viennent du Pilote ; un statut inconnu reste « inconnu », jamais « à l'heure ».
import "./session.css";
import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useChainHealth, type ChainLink, type LinkStatus } from "../lib/chainHealth";
import { usePilote, type PiloteState } from "../lib/piloteClient";

const DAY = 86_400_000;

const RANK: Record<LinkStatus, number> = { OK: 0, UNKNOWN: 1, LATE: 2, DOWN: 3 };
const num = (v: number, d = 2) => v.toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d });
const hhmm = (ms: number) => new Date(ms).toISOString().slice(11, 16);
const worst = (links: ChainLink[]): LinkStatus =>
  links.length ? links.reduce<LinkStatus>((w, l) => (RANK[l.status] > RANK[w] ? l.status : w), "OK") : "UNKNOWN";

type Stage = { key: string; title: string; verb: string; status: LinkStatus; fact: string; to: string };

function stages(links: ChainLink[] | null, s: PiloteState | null, now: number): Stage[] {
  const by = (k: string) => links?.find(l => l.key === k);
  const meo = links?.filter(l => l.key.startsWith("meo_")) ?? [];
  const tick = by("pilote_tick"), state = by("pilote_state");
  const guards = s?.guards;
  const blocked = guards ? guards.daily_loss.blocked : null;
  const staleCount = guards ? Object.keys(guards.stale_data.stale_symbols).length : 0;
  const refused = s ? Object.values(s.refused_entries ?? {}).reduce((a, b) => a + b, 0) : null;
  const orders24 = s ? (s.recent_orders ?? []).filter(o => (o.intent === "OPEN" || o.intent === "PLACE") && o.ts_ms >= now - DAY).length : null;
  const pending = s?.pending_orders?.length ?? 0;
  return [
    { key: "observe", title: "Observer", verb: "MEO lit le marché", to: "/paper-live/market",
      status: links ? worst(meo) : "UNKNOWN",
      fact: links ? `${meo.filter(l => l.status === "OK").length} / ${meo.length} flux à l'heure` : "Chaîne illisible" },
    { key: "decide", title: "Décider", verb: "le Pilote choisit", to: "/paper-live/pilote",
      status: tick?.status ?? "UNKNOWN",
      fact: s?.as_of_ms ? `Dernière décision ${hhmm(s.as_of_ms)} UTC` : "Aucune décision lue" },
    { key: "guard", title: "Filtrer", verb: "les garde-fous", to: "/paper-live/pilote",
      status: !s || blocked === null ? "UNKNOWN" : blocked ? "DOWN" : staleCount ? "LATE" : "OK",
      fact: !s ? "Garde-fous illisibles" : blocked ? "Entrées bloquées : perte du jour"
        : staleCount ? `${staleCount} actif(s) aux données périmées` : `Ouverts${refused ? ` · ${refused} refus cumulés` : ""}` },
    { key: "act", title: "Agir", verb: "ordres PAPER", to: "/paper-live/portfolio",
      status: state?.status ?? "UNKNOWN",
      fact: orders24 === null ? "Ordres illisibles" : `${orders24} ordre(s) sur 24 h${pending ? ` · ${pending} en attente` : ""}` },
    { key: "manage", title: "Gérer", verb: "positions et risque", to: "/paper-live/portfolio",
      status: s ? "OK" : "UNKNOWN",
      fact: s ? `${s.positions.length} / ${s.risk.max_open} positions · drawdown ${s.capital.drawdown_pct === null ? "inconnu" : num(s.capital.drawdown_pct) + " %"}` : "Positions illisibles" },
  ];
}

/** Schéma du déroulement : une étape par maillon, couleur = état, flèche = sens du processus. */

/** Largeur réelle du conteneur : le SVG est tracé en pixels, pour que le texte garde sa taille sur tout écran. */
function useWidth(fallback: number): [React.RefObject<HTMLDivElement>, number] {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([e]) => { const next = Math.round(e.contentRect.width); if (next > 0) setW(next); });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

/** Frise des Activité UTC : valorisations horaires, ordres, annulations et clôtures. */
function Timeline({ s, now: live, boot, failureAt }: { boot: number | null; s: PiloteState; now: number; failureAt: number | null }) {
  const [box, w] = useWidth(600);
  const [cursor, seek] = useState<number | null>(null);
  const [all, overview] = useState(false);
  const first = boot ?? s.equity_curve.reduce((t, p) => Math.min(t, p[0]), live - DAY);
  const last = Math.max(first, live - DAY);
  const t0 = all ? first : Math.min(last, Math.max(first, cursor ?? last));
  const now = all ? live : Math.min(live, t0 + DAY);
  const span = Math.max(1, now - t0);
  const stamp = (t: number) => new Date(t).toISOString().slice(5,16).replace("T"," ");
  const move = (t: number) => { overview(false); seek(t >= last ? null : Math.max(first,t)); };
  const lane = 40, top = 6, left = w < 480 ? 104 : 130;
  const x = (ms: number) => left + ((ms - t0) / span) * (w - left - 10);
  const inside = (ms: number) => ms >= t0 && ms <= now;
  const ticks = [...new Set(s.equity_curve.map(p => p[0]).filter(t => typeof t === "number" && inside(t)))];
  const orders = (s.recent_orders ?? []).filter(o => (o.intent === "OPEN" || o.intent === "PLACE") && inside(o.ts_ms));
  const cancelled = (s.cancelled_orders ?? []).filter(o => inside(o.cancelled_ms));
  const closed = s.closed_trades.filter(t => inside(t.closed_ms));
  const lanes = ["Tick horaire", "Entrées PAPER", "Ordres annulés", "Positions fermées"];
  const yOf = (i: number) => top + lane * i + lane / 2;
  const h = top * 2 + lane * lanes.length + 16;
  const hours = Array.from({ length: 5 }, (_, i) => t0 + i * span / 4);
  const anchor = (i: number) => (i === 0 ? "start" : i === hours.length - 1 ? "end" : "middle");
  return <figure className="home-card home-timeline" data-testid="home-timeline">
    <figcaption><h2>{all ? "Session" : cursor === null ? "Les dernières 24 h" : "Activité passée"}</h2>
      <span>{ticks.length} tick(s) · {orders.length} ordre(s) · {cancelled.length} annulation(s) · {closed.length} clôture(s)</span></figcaption>
    <div className="session-nav">
      <button onClick={() => move(t0-DAY)} disabled={t0<=first} aria-label="Jour précédent">‹</button>
      <button aria-pressed={all} onClick={() => overview(true)}>Session</button>
      <button aria-pressed={!all && cursor===null} onClick={() => move(last)}>Direct</button>
      <button onClick={() => move(t0+DAY)} disabled={all || t0>=last} aria-label="Jour suivant">›</button>
    </div>
    <p className="home-muted">{stamp(t0)} → {stamp(now)} UTC</p>
    {last>first && <input className="session-range" aria-label="Début de la fenêtre de 24 h" type="range" min={first} max={last} step="any" value={t0} aria-valuetext={stamp(t0)} onChange={e => move(Number(e.target.value))}/>}
    <div ref={box} className="home-timeline-box"><svg viewBox={`0 0 ${w} ${h}`} width={w} height={h} role="img"
      aria-label={`Activité UTC : ${ticks.length} ticks, ${orders.length} ordres, ${cancelled.length} annulations, ${closed.length} clôtures`}>
      {lanes.map((name, i) => <g key={name}>
        <line className="home-lane" x1={left} x2={w - 8} y1={yOf(i)} y2={yOf(i)} />
        <text className="home-lane-label" x="0" y={yOf(i) + 4}>{name}</text>
      </g>)}
      {hours.map((t, i) => <g key={t}>
        <line className="home-hour" x1={x(t)} x2={x(t)} y1={top} y2={top + lane * lanes.length} />
        <text className="home-axis" x={x(t)} y={h - 2} textAnchor={anchor(i)}>{span>DAY ? stamp(t).slice(0,5) : hhmm(t)}</text>
      </g>)}
      {ticks.map(t => <circle key={`t${t}`} className="home-mark-tick" cx={x(t)} cy={yOf(0)} r="4">
        <title>Tick {stamp(t)} UTC · valorisation publiée</title></circle>)}
      {failureAt !== null && inside(failureAt) && <circle className="home-mark-fail" cx={x(failureAt)} cy={yOf(0)} r="5">
        <title>Échec du tick à {stamp(failureAt)} UTC</title></circle>}
      {orders.map(o => {
        const cx = x(o.ts_ms), cy = yOf(1);
        return <path key={o.order_id+"-"+o.intent+"-"+o.ts_ms} className="home-mark-order" data-side={o.side}
          d={o.side === "BUY" ? `M${cx} ${cy - 6} l-6 11 h12 Z` : `M${cx} ${cy + 6} l-6 -11 h12 Z`}>
          <title>{o.side === "BUY" ? "Achat" : "Vente"} {o.symbol ?? s.symbol} à {num(o.price)} · {stamp(o.ts_ms)} UTC</title></path>;
      })}
      {cancelled.map(o => <path key={o.order_id+"-"+o.cancelled_ms} className="home-mark-cancel"
        d={`M${x(o.cancelled_ms) - 4} ${yOf(2) - 4} l8 8 m0 -8 l-8 8`}>
        <title>Ordre annulé {o.symbol ?? ""} · {o.reason} · {stamp(o.cancelled_ms)} UTC</title></path>)}
      {closed.map(t => <circle key={t.trade_id} className="home-mark-close" data-tone={t.pnl > 0 ? "up" : t.pnl < 0 ? "down" : "flat"}
        cx={x(t.closed_ms)} cy={yOf(3)} r="5">
        <title>Clôture {t.symbol ?? ""} · {t.pnl > 0 ? "+" : ""}{num(t.pnl)} USDT · {t.exit_reason} · {stamp(t.closed_ms)} UTC</title></circle>)}
    </svg></div>
    <p className="home-legend">● tick réussi (rouge = échec) · ▲ achat ▼ vente · ✕ ordre annulé · ● position fermée (vert gain, rouge perte) · heures UTC</p>
    <p className="home-muted">{boot ? "Démarrage VPS · "+stamp(boot)+" UTC" : "Démarrage inconnu · données disponibles"} · {s.paper_epoch_id}</p>
    {((s.recent_orders?.length ?? 0)>=50 || s.equity_curve.length>=720 || s.closed_trades.length>=500) && <p>Historique limité par les données publiées.</p>}
    <EventTable date={all} rows={[
      ...orders.map(o => ({ t: o.ts_ms, kind: o.side === "BUY" ? "Achat" : "Vente", detail: `${o.symbol ?? s.symbol} à ${num(o.price)}` })),
      ...cancelled.map(o => ({ t: o.cancelled_ms, kind: "Ordre annulé", detail: `${o.symbol ?? ""} · ${o.reason}` })),
      ...closed.map(c => ({ t: c.closed_ms, kind: "Position fermée", detail: `${c.symbol ?? ""} · ${c.pnl > 0 ? "+" : ""}${num(c.pnl)} USDT · ${c.exit_reason}`, tone: c.pnl > 0 ? "up" : c.pnl < 0 ? "down" : undefined })),
      ...(failureAt !== null && inside(failureAt) ? [{ t: failureAt, kind: "Tick en échec", detail: "valorisation non publiée", tone: "down" }] : []),
    ]} ticks={ticks.length} />
  </figure>;
}

type Ev = { t: number; kind: string; detail: string; tone?: string };
function EventTable({ rows, ticks, date }: { date: boolean; rows: Ev[]; ticks: number }) {
  const list = [...rows].sort((a, b) => b.t - a.t);
  return <table className="home-table" data-testid="home-events">
    <caption>Événements affichés · {ticks} tick(s) horaire(s) réussi(s), le plus récent d'abord</caption>
    <thead><tr><th scope="col">Heure UTC</th><th scope="col">Événement</th><th scope="col">Détail</th></tr></thead>
    <tbody>{list.length ? list.map((r, i) => <tr key={`${r.t}-${i}`} data-tone={r.tone}>
      <td>{date && new Date(r.t).toISOString().slice(5,10)+" "}{hhmm(r.t)}</td><td>{r.kind}</td><td>{r.detail}</td></tr>)
      : <tr><td colSpan={3}>Aucun ordre ni clôture publié sur cette période.</td></tr>}</tbody>
  </table>;
}


function Spark({ values, label }: { values: number[]; label: string }) {
  if (values.length < 2) return <p className="home-muted">Pas assez de points publiés.</p>;
  const lo = Math.min(...values), hi = Math.max(...values), w = 300, h = 70;
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * w},${hi === lo ? h / 2 : 4 + (1 - (v - lo) / (hi - lo)) * (h - 8)}`).join(" ");
  return <>
    <svg className="home-spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label={label}>
      <polygon className="home-spark-area" points={`0,${h} ${pts} ${w},${h}`} />
      <polyline points={pts} fill="none" /></svg>
    <p className="home-range">min {num(lo)} · max {num(hi)}</p>
  </>;
}

function CapitalCard({ s }: { s: PiloteState }) {
  const last = new Map<number, number>();
  for (const [t, v] of s.equity_curve) if (Number.isFinite(t) && Number.isFinite(v)) last.set(t, v);
  const values = [...last].sort(([a], [b]) => a - b).map(([, v]) => v);
  const roi = s.capital.roi_pct;
  return <section className="home-card" data-testid="home-capital">
    <h2>Capital PAPER</h2>
    <p className="home-hero">{s.capital.equity === null ? "Inconnu" : `${num(s.capital.equity)} USDT`}
      <small data-tone={roi === null || roi === 0 ? "flat" : roi > 0 ? "up" : "down"}>{roi === null ? "ROI inconnu" : `${roi > 0 ? "+" : ""}${num(roi)} %`}</small></p>
    <Spark values={values} label={`Capital PAPER, ${values.length} valorisations`} />
    <Link className="home-more" to="/paper-live/pilote">Voir le Pilote →</Link>
  </section>;
}

function MarketCard({ s }: { s: PiloteState | null }) {
  const candles = s?.candles_1h ?? [];
  const sym = s?.candles_symbol ?? s?.symbol ?? "BTC/USDT";
  return <section className="home-card" data-testid="home-market">
    <h2>Marché <small>{sym} · 48 h</small></h2>
    <p className="home-hero">{candles.length ? num(candles[candles.length - 1].close) : "Inconnu"}<small>dernier cours 1 h</small></p>
    <Spark values={candles.map(c => c.close)} label={`Clôtures horaires ${sym}, ${candles.length} heures`} />
    <Link className="home-more" to="/paper-live/market">Voir le marché →</Link>
  </section>;
}


export const HomeView: React.FC = () => {
  const chain = useChainHealth();
  const pilote = usePilote();
  const now = Date.now();
  const links = chain.status === "success" ? chain.snapshot.links : null;
  const s = pilote.kind === "connected" ? pilote.state : null;
  const items = stages(links, s, now);
  const overall = items.reduce<LinkStatus>((w, st) => (RANK[st.status] > RANK[w] ? st.status : w), "OK");
  const failure = chain.status === "success" ? chain.snapshot.stability.last_failure : null;
  const start = chain.status === "success" ? chain.snapshot.boot_ms : null;
  const boot = typeof start==="number" && start>0 && start<=now ? start : null;
  const headline = chain.status === "loading" && pilote.kind === "loading" ? "Lecture de l'état de la machine…"
    : overall === "OK" ? "La machine tourne normalement."
    : overall === "DOWN" ? "Une étape est arrêtée ou bloquée."
    : overall === "LATE" ? "Une étape est en retard."
    : "Une partie de l'état est inconnue.";
  return <section className="home" data-testid="home-view" aria-label="La machine en un coup d'œil">
    <p className="home-headline" data-status={overall} role="status">
      <span aria-hidden="true" className="home-dot" />{headline}
    </p>
    {s ? <Timeline key={s.paper_epoch_id+"-"+boot} boot={boot} s={s} now={now} failureAt={failure ? Date.parse(failure.at) : null} />
      : <p className="home-muted">{pilote.kind === "unavailable" ? `État du Pilote indisponible (${pilote.code}) : la frise ne peut pas être tracée.` : "Lecture du Pilote…"}</p>}
    <div className="home-grid">
      {s && <CapitalCard s={s} />}
      <MarketCard s={s} />
    </div>
  </section>;
};
