import { useId } from "react";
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

/** Mini table: last published report of each observer. Reports arrive newest first. */
export function MeoObserverBoard({ reports, onOpen }: { reports: MeoReport[]; onOpen: (reportId: string) => void }) {
  const heading = useId();
  const latest = new Map<string, MeoReport>();
  for (const report of reports) {
    const code = observerCode(report);
    if (code && !latest.has(code)) latest.set(code, report);
  }
  return <section className="meo-board" aria-labelledby={heading}>
    <h2 id={heading}>Observateurs</h2>
    <table>
      <thead><tr><th scope="col">Observateur</th><th scope="col">Tranche</th><th scope="col" className="meo-board-published">Publié</th><th scope="col">Dernier rapport</th></tr></thead>
      <tbody>
        {MEO_OBSERVERS.map(([code, name, missing]) => {
          const report = latest.get(code);
          const published = report?.publication.published_at;
          return <tr key={code} data-state={report ? "PUBLISHED" : missing ? "NOT_CONNECTED" : "NONE"}>
            <th scope="row"><span className="meo-board-code">{code}</span> {name}</th>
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
