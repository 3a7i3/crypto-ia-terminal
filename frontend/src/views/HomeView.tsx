import {reason,useDepth} from "./useDepth";
// 2026-12-09 — Accueil « la machine en un coup d'œil » (simplification de l'interface, lot 2).
// Présentation seule, en GET : santé de la chaîne (chain-health), état PAPER du Pilote (pilote/state)
// et phrase d'état du marché MEO (spot-overview). Aucune valeur financière recalculée : capital, ROI
// et drawdown viennent du Pilote ; un statut inconnu reste « inconnu », jamais « à l'heure ».
import "./session.css";
import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useChainHealth } from "../lib/chainHealth";
import { HomeSystemLine } from "./SystemHealthView";
import { usePilote, type PiloteState } from "../lib/piloteClient";

const dateUTC = (ms:number) => new Date(ms).toISOString().slice(0,10).split("-").reverse().join("/");
const DAY = 86_400_000;

const num = (v: number, d = 2) => v.toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d });
const hhmm = (ms: number) => new Date(ms).toISOString().slice(11, 16);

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
  const [box, width] = useWidth(600);
  const [detail, inspect] = useState("");
  const follow = useRef(true);
  const [cursor, seek] = useState<number | null>(null);
  const [all, overview] = useState(boot !== null);
  const first = boot ?? s.equity_curve.reduce((t, p) => Math.min(t, p[0]), live - DAY);
  const last = Math.max(first, live - DAY);
  const t0 = all ? first : Math.min(last, Math.max(first, cursor ?? last));
  const now = all ? live : Math.min(live, t0 + DAY);
  const span = Math.max(1, now - t0);
  const stamp = (t: number) => dateUTC(t)+" "+hhmm(t);
  const move = (t: number) => { overview(false); seek(t >= last ? null : Math.max(first,t)); };
  const lane = 44, top = 8, left = width < 480 ? 103 : 135;
  const w = Math.max(width, left + 64 + Math.min(32000, Math.ceil(span / DAY * 158)));
  useEffect(() => {
    const el=box.current;
    if (el && follow.current) el.scrollLeft=el.scrollWidth;
  },[all, w, width, box]);
  const direct=()=>{
    follow.current=true;
    seek(null);
    if(box.current) box.current.scrollLeft=box.current.scrollWidth;
  };
  const x = (ms: number) => left + ((ms - t0) / span) * (w - left - 52);
  const inside = (ms: number) => ms >= t0 && ms <= now;
  const ticks = [...new Set(s.equity_curve.map(p => p[0]).filter(t => typeof t === "number" && inside(t)))];
  const orders = (s.recent_orders ?? []).filter(o => (o.intent === "OPEN" || o.intent === "PLACE") && inside(o.ts_ms));
  const cancelled = (s.cancelled_orders ?? []).filter(o => inside(o.cancelled_ms));
  const closed = s.closed_trades.filter(t => inside(t.closed_ms));
  const lanes = ["Capital", "Entrées", "Annulations", "Clôtures"];
  const yOf = (i: number) => top + lane * i + lane / 2;
  const h = top * 2 + lane * lanes.length + 16;
  const midnight = Math.ceil(t0/DAY)*DAY;
  const days = Array.from({length:Math.max(0,Math.floor((now-midnight)/DAY)+1)},(_,i)=>midnight+i*DAY);
  const stride=Math.max(1, Math.ceil(days.length*96/(w-left-52)));
  const hours = days.length ? days : [t0,now];
  return <figure className="home-card home-timeline" data-testid="home-timeline">
    <figcaption><h2>Activité de la machine</h2>
      <span>{ticks.length} valorisations · {orders.length} ordre(s) · {cancelled.length} annulation(s) · {closed.length} clôture(s)</span></figcaption>
    <div className="session-nav">
      <button onClick={() => move(all?last-DAY:t0-DAY)} disabled={all?last<=first:t0<=first} aria-label="Jour précédent">‹</button>
      <button aria-pressed={all} onClick={() => {overview(true);direct()}}>Session</button>
      <button aria-pressed={!all} onClick={() => move(last)}>24 h</button>
      <button onClick={direct}>Direct</button>
      <button onClick={() => move(t0+DAY)} disabled={all || t0>=last} aria-label="Jour suivant">›</button>
    </div>
    <p className="home-muted">{stamp(t0)} → {stamp(now)} UTC</p>
    {!all && last>first && <input className="session-range" aria-label="Début de la fenêtre de 24 h" type="range" min={first} max={last} step="any" value={t0} aria-valuetext={stamp(t0)} onChange={e => move(Number(e.target.value))}/>}
    <div ref={box} className="home-timeline-box" onScroll={e=>{
      const el=e.currentTarget;
      follow.current=el.scrollWidth-el.clientWidth-el.scrollLeft<4;
    }}>
      <div className="track-labels" style={{width:left-8}}>{lanes.map(name=><div key={name}>{name}</div>)}</div>
      <svg onClick={e=>{const title=(e.target as Element).querySelector(":scope > title"); if(title) inspect(title.textContent??"")}} viewBox={`0 0 ${w} ${h}`} width={w} height={h} role="img"
      aria-label={`Activité UTC : ${ticks.length} ticks, ${orders.length} ordres, ${cancelled.length} annulations, ${closed.length} clôtures`}>
      {lanes.map((name, i) => <g key={name}>
        <line className="home-lane" x1={left} x2={w - 52} y1={yOf(i)} y2={yOf(i)} />

      </g>)}
      {hours.map((t, i) => <g key={t}>
        <line className="home-hour" x1={x(t)} x2={x(t)} y1={top} y2={top + lane * lanes.length} />
        {i%stride===0 && <text className="home-axis" x={x(t)} y={h - 2} textAnchor="middle">{days.length ? dateUTC(t) : hhmm(t)}</text>}
      </g>)}
      {ticks.map(t => <circle key={`t${t}`} className="home-mark-tick" cx={x(t)} cy={yOf(0)} r="4">
        <title>Capital · {stamp(t)} UTC · valorisation publiée</title></circle>)}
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
    {detail && <button className="event-detail" onClick={()=>inspect("")}>{detail} ×</button>}
    <p className="home-legend">● valorisation · rouge sur Capital = échec · ▲ achat ▼ vente · ✕ ordre annulé · ● position fermée (vert gain, rouge perte) · heures UTC</p>
    <p className="home-muted">{boot ? "Démarrage VPS · "+stamp(boot)+" UTC" : "Démarrage inconnu · données disponibles"} · {s.paper_epoch_id}</p>
    <small>Historique PAPER publié · les périodes sans données restent inconnues.</small>
    {((s.recent_orders?.length ?? 0)>=50 || s.equity_curve.length>=720 || s.closed_trades.length>=500) && <p>Historique limité par les données publiées.</p>}
    <div className="event-list"><EventTable date={true} rows={[
      ...orders.map(o => ({ t: o.ts_ms, kind: o.side === "BUY" ? "Achat" : "Vente", detail: `${o.symbol ?? s.symbol} à ${num(o.price)}` })),
      ...cancelled.map(o => ({ t: o.cancelled_ms, kind: "Ordre annulé", detail: `${o.symbol ?? ""} · ${o.reason}` })),
      ...closed.map(c => ({ t: c.closed_ms, kind: "Position fermée", detail: `${c.symbol ?? ""} · ${c.pnl > 0 ? "+" : ""}${num(c.pnl)} USDT · ${c.exit_reason}`, tone: c.pnl > 0 ? "up" : c.pnl < 0 ? "down" : undefined })),
      ...(failureAt !== null && inside(failureAt) ? [{ t: failureAt, kind: "Tick en échec", detail: "valorisation non publiée", tone: "down" }] : []),
    ]} ticks={ticks.length} /></div>
  </figure>;
}

type Ev = { t: number; kind: string; detail: string; tone?: string };
function EventTable({ rows, ticks, date }: { date: boolean; rows: Ev[]; ticks: number }) {
  const list = [...rows].sort((a, b) => b.t - a.t);
  return <table className="home-table" data-testid="home-events">
    <caption>Événements affichés · {ticks} valorisations · ordre décroissant</caption>
    <thead><tr><th scope="col">Date UTC</th><th scope="col">Événement</th><th scope="col">Détail</th></tr></thead>
    <tbody>{list.length ? list.map((r, i) => <tr key={`${r.t}-${i}`} data-tone={r.tone}>
      <td>{date && dateUTC(r.t)+" "}{hhmm(r.t)}</td><td>{r.kind}</td><td>{r.detail}</td></tr>)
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

const assets = ["BTC","ETH","SOL","DOGE","SUI"];
const venues = ["okx","bitget","gate","kucoinfutures","htx","bitfinex","mexc","binanceusdm"];
function MarketCard() {
  const {frame,elapsed,failed}=useDepth();
  const sample=frame&&!failed?{time:frame.published_ms,limited:assets.map(asset=>venues.filter(id=>reason(frame.assets[asset]?.[id],elapsed)==="Réception seule").length),counts:assets.map(asset=>{
    const rows=frame.assets[asset];
    return rows?venues.filter(id=>!reason(rows[id],elapsed)).length:null;
  })}:undefined;
  return <section className="home-card" data-testid="home-market">
    <h2>Couverture du marché</h2>
    {sample ? <>
      <small>Source et réception ≤ 2 s · publication à {new Date(sample.time).toISOString().slice(11,19)} UTC</small>
      {assets.map((asset,i)=><div key={asset} className="coverage-row"><b>{asset}</b>
        {sample.counts[i]===null ? "Non publié" : <><meter aria-label={asset} max={venues.length} value={sample.counts[i]!}/>{sample.counts[i]}/{venues.length}{sample.limited[i]>0 && <small> + {sample.limited[i]} en réception seule</small>}</>}
      </div>)}
    </> : <p className="home-muted">Aucun relevé récent disponible.</p>}
    <Link className="home-more" to="/paper-live/market">Voir le marché →</Link>
  </section>;
}

export const HomeView: React.FC = () => {
  const chain = useChainHealth();
  const pilote = usePilote();
  const now = Date.now();
  const s = pilote.kind === "connected" ? pilote.state : null;
  const failure = chain.status === "success" ? chain.snapshot.stability.last_failure : null;
  const start = chain.status === "success" ? chain.snapshot.boot_ms : null;
  const boot = typeof start==="number" && start>0 && start<=now ? start : null;
  // SYS-04 : l'état d'ensemble vient de la synthèse commune à Système (mêmes compteurs, même état).
  return <section className="home" data-testid="home-view" aria-label="La machine en un coup d'œil">
    <HomeSystemLine />
    <div className="health-summary">
      {boot && <span>Depuis {Math.floor((now-boot)/DAY)} j {Math.floor((now-boot)/3600000)%24} h</span>}
      {s?.guards?.daily_loss.blocked ? <span data-testid="home-guard">Garde-fou PAPER : entrées bloquées (perte du jour)</span>
        : s?.guards && Object.keys(s.guards.stale_data.stale_symbols).length ? <span data-testid="home-guard">Garde-fou PAPER : {Object.keys(s.guards.stale_data.stale_symbols).length} actif(s) aux données périmées</span> : null}
      {s?.as_of_ms ? <span>Décision PAPER · {dateUTC(s.as_of_ms)} {hhmm(s.as_of_ms)} UTC</span> : null}
    </div>
    {s ? <Timeline key={s.paper_epoch_id+"-"+boot} boot={boot} s={s} now={now} failureAt={failure ? Date.parse(failure.at) : null} />
      : <p className="home-muted">{pilote.kind === "unavailable" ? `État du Pilote indisponible (${pilote.code}) : la frise ne peut pas être tracée.` : "Lecture du Pilote…"}</p>}
    <div className="home-grid">
      {s && <CapitalCard s={s} />}
      <MarketCard />
    </div>
  </section>;
};
