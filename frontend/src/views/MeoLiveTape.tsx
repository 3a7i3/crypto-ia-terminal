import { useId } from "react";
import type { MeoLive, MeoLiveMinute, MeoLiveTape as Tape } from "../lib/meoLive";

const hms = new Intl.DateTimeFormat("fr-FR", { timeZone: "UTC", hour: "2-digit", minute: "2-digit", second: "2-digit" });
const at = (iso: string) => `${hms.format(new Date(iso))} UTC`;

const REASONS: Record<string, string> = {
  SLICE_SEALED: "tranche scellée, la suivante démarre",
  SILENT: "aucune trame de Kraken depuis plus de 10 s",
  WAITING_FOR_FIRST_FRAME: "en attente de la première trame",
  NO_CAPTURE: "aucune collecte en cours",
};
const UNAVAILABLE: Record<string, string> = {
  MEO_LIVE_STALE: "le ruban n’a pas été mis à jour depuis plus de 10 s",
  MEO_LIVE_NOT_CONFIGURED: "ruban live pas encore installé",
  MEO_LIVE_MISSING: "ruban live pas encore démarré",
};

/** Kraken time text "2026-12-06T20:01:02.123456Z" → "20:01:02.123" (text cut, no conversion). */
const tradeTime = (time: string) => /T(\d{2}:\d{2}:\d{2})(\.\d{1,3})?/.exec(time)?.slice(1).join("") ?? time;

/** Close of each minute as a line. Positions only: the values shown stay the exact text. */
function PriceLine({ minutes }: { minutes: MeoLiveMinute[] }) {
  if (minutes.length < 2) return <p className="meo-live-muted">Graphique dès la deuxième minute.</p>;
  const closes = minutes.map(m => Number(m.close));
  const lo = Math.min(...closes), hi = Math.max(...closes), span = hi - lo || 1;
  const w = 300, h = 64;
  const pts = closes.map((c, i) => `${(i / (closes.length - 1)) * w},${h - 4 - ((c - lo) / span) * (h - 8)}`).join(" ");
  const low = minutes.reduce((a, m) => Number(m.close) < Number(a.close) ? m : a);
  const high = minutes.reduce((a, m) => Number(m.close) > Number(a.close) ? m : a);
  const first = minutes[0], last = minutes[minutes.length - 1];
  return <figure className="meo-live-chart">
    <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img"
      aria-label={`Clôture par minute, ${first.minute.slice(11, 16)} à ${last.minute.slice(11, 16)} UTC : de ${first.close} à ${last.close}, clôture min ${low.close}, max ${high.close}`}>
      <polyline points={pts} fill="none" />
    </svg>
    <figcaption><span>{first.minute.slice(11, 16)}</span><span>clôtures : max {high.close} · min {low.close}</span><span>{last.minute.slice(11, 16)} UTC</span></figcaption>
  </figure>;
}

function Minute({ m }: { m: MeoLiveMinute }) {
  return <dl className="meo-live-minute">
    <div><dt>MINUTE</dt><dd>{m.minute.slice(11, 16)} UTC{m.partial ? " · partielle" : ""}</dd></div>
    <div><dt>TRADES</dt><dd>{m.trades}</dd></div>
    <div><dt>ACHATS</dt><dd className="meo-buy">{m.buy_qty} BTC</dd></div>
    <div><dt>VENTES</dt><dd className="meo-sell">{m.sell_qty} BTC</dd></div>
    <div><dt>DERNIER PRIX</dt><dd>{m.close}</dd></div>
  </dl>;
}

function Body({ tape }: { tape: Tape }) {
  const current = tape.minutes[tape.minutes.length - 1];
  return <>
    {current ? <Minute m={current} /> : <p className="meo-live-muted">Aucune minute reçue.</p>}
    <PriceLine minutes={tape.minutes} />
    {tape.trades.length ? <ol className="meo-live-lines" aria-label={`${tape.trades.length} derniers trades, du plus récent au plus ancien`}>
      {tape.trades.map(t => <li key={t.trade_id} data-side={t.side}>
        <time>{tradeTime(t.time)}</time>
        <span className="meo-live-side">{t.side === "buy" ? "ACHAT" : t.side === "sell" ? "VENTE" : "SENS ?"}</span>
        <span>{t.price}</span>
        <span>{t.qty}</span>
        {t.snapshot && <small>instantané</small>}
      </li>)}
    </ol> : <p className="meo-live-muted">Aucun trade reçu dans cette tranche.</p>}
  </>;
}

/** Raw live tape of the trades being captured. Display only: never an input of a report (B02 v0.2). */
export function MeoLiveTape({ live }: { live: MeoLive }) {
  const heading = useId();
  const tape = live.kind === "live" ? live.tape : undefined;
  const state = !tape ? (live.kind === "loading" ? "CHARGEMENT" : "INDISPONIBLE")
    : tape.state === "RECEIVING" ? "EN DIRECT" : "INTERROMPU";
  return <section className="meo-live" aria-labelledby={heading} data-state={tape?.state ?? live.kind}>
    <header>
      <h2 id={heading}>Ruban live</h2>
      <span className="meo-live-label">LIVE · brut, non analysé{tape?.evidence_kind === "SYNTHETIC" ? " · SYNTHÉTIQUE" : ""}</span>
      <span className="meo-live-state" role="status">
        <span aria-hidden="true" className="meo-live-dot" /> {state}
        {tape?.state === "RECEIVING" && tape.last_frame_at && ` · dernière trame ${at(tape.last_frame_at)}`}
        {tape?.state === "INTERRUPTED" && `${tape.state_since ? ` depuis ${at(tape.state_since)}` : ""} · ${REASONS[tape.state_reason ?? ""] ?? tape.state_reason}`}
        {live.kind === "unavailable" && ` · ${UNAVAILABLE[live.code] ?? live.code}`}
      </span>
    </header>
    {tape ? <Body tape={tape} /> : live.kind === "unavailable"
      ? <p className="meo-live-muted">Ruban indisponible ({live.code}). Ce n’est pas une absence de trades.</p> : null}
    <p className="meo-live-note">Affichage seulement : ces lignes n’alimentent aucun rapport. Les rapports restent faits sur les tranches scellées (HISTORICAL).</p>
  </section>;
}
