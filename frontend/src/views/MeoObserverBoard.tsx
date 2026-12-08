import { useId } from "react";
import type { MeoLiveObservers, MeoLiveObserverValues } from "../lib/meoLive";
import type { MeoReport } from "../lib/meoPublication";

/** The six MEO observers (B02 §4.4 families). All have a producer since É4 V3 (A03 reads the order
 * book); an observer without a report says so ("Aucun rapport publié"), never an empty value. The third
 * field stays for an observer that would have no producer ("non raccordé" with its reason). */
export const MEO_OBSERVERS: ReadonlyArray<readonly [string, string, string | undefined]> = [
  ["A01", "Structure", undefined],
  ["A02", "Flux", undefined],
  ["A03", "Liquidité", undefined],
  ["A04", "Activité", undefined],
  ["A05", "Volatilité", undefined],
  ["A06", "Qualité", undefined],
];

const hhmm = new Intl.DateTimeFormat("fr-FR", { timeZone: "UTC", hour: "2-digit", minute: "2-digit" });

/** Observer code of a 0.2 publication ("A01 Prix et structure" → "A01"); undefined for 0.1 reports. */
export function observerCode(report: MeoReport): string | undefined {
  const { producer } = report.publication;
  return producer.kind === "OBSERVER" ? /^A0[1-6]\b/.exec(producer.id)?.[0] : undefined;
}

/** Slice of a report: its declared ``slice_id``; for a 0.1 publication, the slice written in its id
 * ("MEO-BTC-20261206T124741Z"); otherwise undefined (no separator is invented). */
export function sliceOf(report: MeoReport): string | undefined {
  const { slice_id, report_id } = report.publication;
  return slice_id ?? /^MEO-BTC-(\d{8}T\d{6}Z)$/.exec(report_id)?.[1];
}

/** "20261206T124741Z" → "12:47 UTC" (the slice start written in its id); other ids are shown as is. */
export function sliceLabel(slice: string): string {
  const m = /^\d{8}T(\d{2})(\d{2})\d{2}Z$/.exec(slice);
  return m ? `${m[1]}:${m[2]} UTC` : slice;
}

/** Labels of the direct values, in display order (field names come from the tap, schema 0.2). */
const LIVE_FIELDS: Record<string, ReadonlyArray<readonly [string, string]>> = {
  A01: [["open", "Ouv."], ["high", "Haut"], ["low", "Bas"], ["last", "Dernier"]],
  A02: [["buy_qty", "Achats"], ["sell_qty", "Ventes"], ["delta", "Delta"]],
  A03: [["bid", "Bid"], ["ask", "Ask"], ["mid", "Mid"], ["spread_bps", "Spread bps"], ["bid_depth", "Prof. bid 10"],
    ["ask_depth", "Prof. ask 10"], ["depth_imbalance", "Déséquilibre"], ["weighted_mid", "Mid pondéré"]],
  A04: [["trades_minute", "Trades/min"], ["trades_5m", "Trades 5 min"], ["minutes_5m", "Minutes"]],
  A05: [["returns_1m", "Rendements 1 min"], ["realized_variance", "Variance réalisée"]],
  A06: [["trades_state", "Trades"], ["trades_reason", "Cause trades"], ["book_state", "Carnet"],
    ["book_reason", "Cause carnet"], ["checksum_ok", "CRC OK"], ["checksum_mismatch", "CRC KO"],
    ["book_snapshots", "Snapshots"], ["refused_frames", "Trames refusées"]],
};

function liveText(v: unknown): string | null {
  if (v === null || v === undefined) return null;
  if (Array.isArray(v)) return v.length ? v.map(x => x ?? "—").join(" · ") : null;
  return String(v);
}

/** Direct values of one observer: every value shown exactly as received; a null value is never 0. */
export function LiveValues({ code, values }: { code: string; values: MeoLiveObserverValues | undefined }) {
  if (!values) return <span className="meo-board-missing">Pas de lecture directe</span>;
  const shown = (LIVE_FIELDS[code] ?? []).map(([k, label]) => [label, liveText(values[k])] as const)
    .filter(([label, text]) => text !== null || !label.startsWith("Cause"));
  return <span className="meo-live-values">
    {shown.map(([label, text]) => <span key={label} className="meo-live-value">
      <span className="meo-live-label">{label}</span> <span className="meo-live-number">{text ?? "—"}</span>
    </span>)}
    {values.reason && <span className="meo-board-missing"> · {values.reason}</span>}
  </span>;
}

/** Direct table: live values of A01–A06 (display only, raw, never an input of a report or of the expert),
 * with the last published report of each observer kept as the archive. Reports arrive newest first. */
export function MeoObserverBoard({ reports, onOpen, live }: { reports: MeoReport[]; onOpen: (reportId: string) => void;
  live?: MeoLiveObservers | null }) {
  const heading = useId();
  const latest = new Map<string, MeoReport>();
  for (const report of reports) {
    const code = observerCode(report);
    if (code && !latest.has(code)) latest.set(code, report);
  }
  return <section className="meo-board" aria-labelledby={heading}>
    <h2 id={heading}>Observateurs</h2>
    <p className="meo-live-badge">LIVE · brut, non certifié{live?.minute ? ` · minute ${live.minute.slice(11, 16)} UTC` : ""}</p>
    <table>
      <thead><tr><th scope="col">Observateur</th><th scope="col">Valeurs directes</th><th scope="col">Tranche</th><th scope="col" className="meo-board-published">Publié</th><th scope="col">Dernier rapport</th></tr></thead>
      <tbody>
        {MEO_OBSERVERS.map(([code, name, missing]) => {
          const report = latest.get(code);
          const published = report?.publication.published_at;
          return <tr key={code} data-state={report ? "PUBLISHED" : missing ? "NOT_CONNECTED" : "NONE"}>
            <th scope="row"><span className="meo-board-code">{code}</span> {name}</th>
            <td className="meo-board-live">{live === undefined ? "—" : <LiveValues code={code} values={live?.[code as keyof MeoLiveObservers] as MeoLiveObserverValues | undefined} />}</td>
            <td>{report ? sliceLabel(sliceOf(report) ?? report.publication.report_id) : "—"}</td>
            <td className="meo-board-published">{published ? `${hhmm.format(new Date(published))} UTC` : "—"}</td>
            <td>{report
              ? <button className="meo-button" type="button" onClick={() => onOpen(report.publication.report_id)}>Ouvrir</button>
              : <span className="meo-board-missing">{missing ? `Non raccordé · ${missing}` : "Aucun rapport publié"}</span>}
            </td>
          </tr>;
        })}
      </tbody>
    </table>
  </section>;
}
