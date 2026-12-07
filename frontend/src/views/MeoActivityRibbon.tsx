import { useId, useState } from "react";
import { ACTIVITY_TRACKS, activityWindow, type ActivityState, type SyntheticActivity } from "../lib/meoActivity";
import "./meo-activity.css";

const states: Record<ActivityState, string> = {
  RUNNING: "Travail", IDLE: "Attente", SUSPENDED: "Suspendu", ERROR: "Erreur",
  UNKNOWN: "Inconnu", NOT_CONNECTED: "Non raccordé",
};

const utc = (value: number) => new Date(value).toISOString().slice(11, 19);

export function MeoActivityRibbon({ now, activity, publication, reportId }: {
  now: number; activity?: SyntheticActivity; publication?: string; reportId?: string;
}) {
  const heading = useId();
  const [dismissedReport, setDismissedReport] = useState<string>();
  const selected = !!reportId && reportId !== dismissedReport;
  const time = selected && publication ? Date.parse(publication) : NaN;
  const window = activityWindow(now, time, activity);
  const pos = (value: number) => 100 * (value - window.start) / (window.end - window.start);
  const dateTime = (value: number) => new Date(value).toISOString();

  return <section className="meo-ribbon" aria-labelledby={heading}>
    <div className="meo-ribbon-heading">
      <h2 id={heading} tabIndex={-1}>Historique d’activité</h2>
      <span>{activity ? "DEMO" : "Non raccordé"}</span>
    </div>
    <div className="meo-ribbon-chart">
      <div className="meo-ribbon-rows">
        {ACTIVITY_TRACKS.map(([role, label]) => <div className="meo-ribbon-row" key={role} data-role={role}>
          <span>{label}</span>
          <div className="meo-track" data-state={activity ? "UNKNOWN" : "NOT_CONNECTED"}
            aria-label={activity ? undefined : `${label} · Non raccordé`}>
            {activity?.segments.filter(segment => segment.role === role &&
              segment.end > window.start && segment.start < window.end).map(segment => {
              const left = pos(Math.max(segment.start, window.start));
              const right = pos(Math.min(segment.end, window.end));
              const label = `${states[segment.state]} · ${utc(segment.start)}–${utc(segment.end)} UTC`;
              return <span key={`${segment.start}-${segment.state}`} className="meo-segment"
                data-state={segment.state} role="img" aria-label={label} title={label}
                style={{ left: `${left}%`, width: `${right - left}%` }}>
                {segment.state === "SUSPENDED" && right - left >= 55 ? "Suspendu" : null}
              </span>;
            })}
          </div>
        </div>)}
        {window.marker !== undefined && <div className="meo-ribbon-overlay" aria-hidden="true">
          <span style={{ left: `${pos(window.marker)}%` }} />
        </div>}
      </div>
      <div className="meo-axis" aria-label="Axe temporel UTC">
        {[0, 1, 2, 3].map(i => {
          const stamp = window.start + i * (window.end - window.start) / 3;
          return <time key={i} dateTime={dateTime(stamp)}>{utc(stamp).slice(0, 5)}</time>;
        })}
      </div>
    </div>
    {activity && <ul className="meo-ribbon-legend">
      {(["RUNNING", "IDLE", "SUSPENDED", "UNKNOWN", "ERROR"] as const).map(state =>
        <li key={state}><i data-state={state} />{states[state]}</li>)}
      <li><i data-state="EXPERT" />Expert</li>
      <li><i data-state="PUBLICATION" />Publication</li>
    </ul>}
    {selected && <div className="meo-ribbon-selection" role="status">
      {window.marker !== undefined ? <span>{window.historical ? "Historique · " : ""}Publication à <time dateTime={dateTime(window.marker)}>{utc(window.marker)} UTC</time></span>
        : <span>{publication ? "Publication hors de la couverture du ruban." : "Heure de publication non renseignée."}</span>}
      {window.historical && <button className="meo-button" type="button" onClick={() => setDismissedReport(reportId)}>Revenir au présent</button>}
    </div>}
  </section>;
}
