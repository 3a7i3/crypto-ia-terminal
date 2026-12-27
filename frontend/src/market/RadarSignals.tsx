import React from "react";
import { multiple, nativeDecimal, plural, shortAmount, signedAmount, utcTime } from "./format";
import { VENUE_LABEL } from "./radarContract";
import type { AssetSignal, Episode, Phase, Signals } from "./signals";

const QUARTER_MS = 900_000;
const PHASE: Record<Phase, string> = { NEW: "Vient d’apparaître", RISING: "Accélère", STEADY: "Se maintient", FADING: "S’essouffle" };
const since = (episode: Episode, end: number) => !episode.since_known ? "depuis plus de 24 h" : `depuis ${utcTime(episode.since_ms)}${end - episode.since_ms > 12 * 3_600_000 ? ` (${Math.floor((end - episode.since_ms) / 3_600_000)} h)` : ""}`;

function where({ spread, venues }: AssetSignal): string {
  const active = venues.filter(item => item.state === "ACTIVE"), judged = venues.filter(item => item.state !== "TOO_SMALL");
  if (spread === "UNKNOWN") return "propagation indéterminée";
  if (spread === "NONE") return "aucun exchange à lui seul";
  return spread === "ONE" ? `${VENUE_LABEL[active[0].venue]} seul` : `${active.length} exchanges sur ${judged.length}`;
}

/** Deuxième ligne d'une crypto : où elle en est, depuis quand, et sur combien d'exchanges. */
export const SignalLine: React.FC<{ signal: AssetSignal; end: number }> = ({ signal, end }) => <span className="mk-rb-signal">
  {signal.episode ? <><b data-phase={signal.episode.phase}>{PHASE[signal.episode.phase]}</b> {signal.episode.phase !== "NEW" && <>{since(signal.episode, end)} </>}· {where(signal)}</> : "Sous le seuil de ×2"}
</span>;

export const Excess: React.FC<{ usdt: string }> = ({ usdt }) => <span title={`${usdt} USDT`}>{signedAmount(Number(usdt))}</span>;

/** Multiple de chaque quart d'heure des dernières 24 h ; un trou reste un trou. */
const History: React.FC<{ signal: AssetSignal; end: number; unusual: number }> = ({ signal, end, unusual }) => {
  const known = signal.history.filter((value): value is number => value !== null);
  if (!known.length) return null;
  const count = signal.history.length, top = Math.max(...known, unusual * 1.5), H = 56, y = (value: number) => H - value / top * H;
  const peak = Math.max(...known), at = end - (count - 1 - signal.history.indexOf(peak)) * QUARTER_MS;
  return <figure className="mk-rb-history">
    <figcaption>Activité sur 24 h <small>plus haut {multiple(peak)} à {utcTime(at)}</small></figcaption>
    <svg viewBox={`0 0 ${count * 3} ${H}`} preserveAspectRatio="none" role="img" aria-label={`Multiple de volume sur 24 h, plus haut ${multiple(peak)} à ${utcTime(at)} UTC`}>
      {signal.history.map((value, i) => value !== null && <rect key={i} x={i * 3 + 0.4} width={2.2} y={y(value)} height={H - y(value)} data-unusual={value >= unusual || undefined} />)}
      <line x1={0} x2={count * 3} y1={y(unusual)} y2={y(unusual)} />
    </svg>
    <p><span>{utcTime(end - count * QUARTER_MS)} hier</span><span>trait : ×{unusual}</span><span>{utcTime(end)} UTC</span></p>
  </figure>;
};

export const SignalDetail: React.FC<{ signal: AssetSignal; signals: Signals }> = ({ signal, signals }) => <>
  <p className="mk-rb-small">Volume en plus <b>{nativeDecimal(signal.excess_usdt)}{"\u00a0"}USDT</b></p>
  <History signal={signal} end={signals.window_end_ms} unusual={signals.unusual} />
  {signal.episodes_24h > 1 && <p className="mk-rb-small">{plural(signal.episodes_24h, "poussée", "poussées")} au-dessus de ×{signals.unusual} en 24 h.</p>}
  <p className="mk-rb-label">Par exchange</p>
  <ul className="mk-rb-venues">{signal.venues.map(item => <li key={item.venue} data-state={item.state}>
    <span>{VENUE_LABEL[item.venue]}</span><b>{item.multiple === null ? "—" : multiple(item.multiple)}</b>
    <small>{item.state === "TOO_SMALL" ? "volume habituel trop petit" : item.state === "ACTIVE" ? `depuis ${signals.window_end_ms - item.since_ms! >= signal.history.length * QUARTER_MS ? "plus de 24 h" : utcTime(item.since_ms!)}` : "habituel"}</small></li>)}</ul>
</>;

/** État du marché : trois faits publiés, en tête du bloc. */
export const MarketState: React.FC<{ signals: Signals }> = ({ signals: { market } }) => <dl className="mk-rb-market">
  <div><dt>Inhabituelles</dt><dd>{market.unusual}<small> sur {market.ranked}</small></dd><dd><small>{plural(market.new, "nouvelle", "nouvelles")}</small></dd></div>
  <div><dt>Prix 15 min</dt><dd><span data-dir="up">{market.up} ↑</span> <span data-dir="down">{market.down} ↓</span></dd><dd><small>{plural(market.flat, "stable", "stables")}{market.unknown > 0 && `, ${plural(market.unknown, "inconnu", "inconnus")}`}</small></dd></div>
  <div><dt>Volume total</dt><dd>{market.multiple === null ? "—" : multiple(market.multiple)}</dd><dd><small>{shortAmount(Number(market.volume_usdt))} USDT</small></dd></div>
</dl>;
