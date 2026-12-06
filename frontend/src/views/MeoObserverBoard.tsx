import { useId } from "react";
import type { MeoReport } from "../lib/meoPublication";

/** The six MEO observers (B02 §4.4 families). A03 and A05 have no producer yet: they stay visible as
 * "non raccordé" with the reason, never as an empty value. */
export const MEO_OBSERVERS = [
  ["A01", "Structure", undefined],
  ["A02", "Flux", undefined],
  ["A03", "Liquidité", "carnet d’ordres pas encore capturé"],
  ["A04", "Activité", undefined],
  ["A05", "Volatilité", "méthode à décider"],
  ["A06", "Qualité", undefined],
] as const;

const hhmm = new Intl.DateTimeFormat("fr-FR", { timeZone: "UTC", hour: "2-digit", minute: "2-digit" });

/** Observer code of a 0.2 publication ("A01 Prix et structure" → "A01"); undefined for 0.1 reports. */
export function observerCode(report: MeoReport): string | undefined {
  const { producer } = report.publication;
  return producer.kind === "OBSERVER" ? /^A0[1-6]\b/.exec(producer.id)?.[0] : undefined;
}

/** Slice of a report: its declared ``slice_id``, or the report itself for a 0.1 publication. */
export const sliceOf = (report: MeoReport) => report.publication.slice_id ?? report.publication.report_id;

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
      <thead><tr><th scope="col">Observateur</th><th scope="col">Tranche</th><th scope="col">Publié</th><th scope="col">Dernier rapport</th></tr></thead>
      <tbody>
        {MEO_OBSERVERS.map(([code, name, missing]) => {
          const report = latest.get(code);
          const published = report?.publication.published_at;
          return <tr key={code} data-state={report ? "PUBLISHED" : missing ? "NOT_CONNECTED" : "NONE"}>
            <th scope="row"><span className="meo-board-code">{code}</span> {name}</th>
            <td>{report ? sliceLabel(sliceOf(report)) : "—"}</td>
            <td>{published ? `${hhmm.format(new Date(published))} UTC` : "—"}</td>
            <td>{report
              ? <button type="button" onClick={() => onOpen(report.publication.report_id)}>Ouvrir</button>
              : <span className="meo-board-missing">{missing ? `Non raccordé · ${missing}` : "Aucun rapport publié"}</span>}
            </td>
          </tr>;
        })}
      </tbody>
    </table>
  </section>;
}
