import { AssetMarket } from "./AssetMarket";
import { useEffect, useMemo, useRef, useState } from "react";
import { DISCONNECTED, producerLabel, readMeoCollection, reportFilename, type MeoCollection, type MeoPublication, type MeoReport } from "../lib/meoPublication";
import { fetchMeoFeed } from "../lib/meoFeedClient";
import { fetchMeoLive, MEO_LIVE_REFRESH_MS, type MeoLive } from "../lib/meoLive";
import { MeoSpotOverview } from "./MeoSpotOverview";
import "./meo-terminal.css";
import { MeoActivityRibbon } from "./MeoActivityRibbon";
import { MeoObserverBoard, sliceLabel, sliceOf } from "./MeoObserverBoard";
import type { SyntheticActivity } from "../lib/meoActivity";
import { ExpertReviewBlock, MEO_EXPERT_TARGET, useExpertReviews, type ExpertState } from "../agents/expertReviews";
import { INVOCATION_FLAG_ON } from "../agents/invocationEvidence";

const clock = new Intl.DateTimeFormat("fr-FR", { timeZone: "UTC", timeStyle: "medium" });
const date = new Intl.DateTimeFormat("fr-FR", { timeZone: "UTC", dateStyle: "medium", timeStyle: "medium" });
const inUtc = (value: string) => `${date.format(new Date(value))} UTC`;
const natureLabel = (p: MeoPublication) => p.nature === "REAL" ? "RÉEL · HISTORICAL" : "FICTIVE";
export const MEO_FEED_REFRESH_MS = 60_000;
/** Un flux généré il y a plus de 20 min est signalé en retard (tranches de 15 min + marge). */
const feedLate = (generatedAt: string) => Date.now() - Date.parse(generatedAt) > 20 * 60_000;

function connectionLabel(c: MeoCollection): string {
  switch (c.kind) {
    case "demo": return "DEMO";
    case "connected": return `CONNECTÉ · ${c.evidenceKind}`;
    case "unavailable": return "INDISPONIBLE";
    case "loading": return "CHARGEMENT";
    default: return "NOT_CONNECTED";
  }
}

function TerminalClock({ instrumentId, activity, publication, reportId, ribbon }: {
  instrumentId: string; activity?: SyntheticActivity; publication?: string; reportId?: string; ribbon: boolean;
}) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const interval = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(interval);
  }, []);
  const simulation = activity?.instrumentId === instrumentId ? activity : undefined;
  const time = simulation ? new Date(simulation.end) : now;
  return <>
    <div className="meo-instrument">
      <span><time dateTime={time.toISOString()}>{clock.format(time)} UTC</time><small>{simulation ? "Temps simulé" : "Horloge du terminal"}</small></span>
    </div>
    {ribbon && <MeoActivityRibbon key={reportId} now={time.getTime()} activity={simulation} publication={publication} reportId={reportId} />}
  </>;
}

function ReportDetail({ report, back, showRibbon }: { report: MeoReport; back: () => void; showRibbon?: () => void }) {
  const { publication, original } = report;
  const [feedback, setFeedback] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);

  async function copy() {
    try {
      await navigator.clipboard.writeText(publication.content.body);
      setFeedback("Rapport copié.");
    } catch {
      setFeedback("Copie indisponible. Tu peux sélectionner le texte du rapport.");
    }
  }

  function download() {
    const url = URL.createObjectURL(new Blob([original], { type: "application/json;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = reportFilename(report);
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <article className="meo-card meo-detail" aria-labelledby="meo-report-title">
    <button className="meo-back" type="button" onClick={back}>Retour au journal</button>
    {showRibbon && <button className="meo-button" type="button" onClick={showRibbon}>Voir sur le ruban</button>}
    <h2 id="meo-report-title" ref={heading} tabIndex={-1}>Rapport {publication.report_id}</h2>
    <span className="meo-fiction" data-nature={publication.nature}>{natureLabel(publication)}</span>
    <dl className="meo-report-data">
      <div><dt>Producteur</dt><dd>{producerLabel(publication)}</dd></div>
      <div><dt>Instrument</dt><dd>{publication.market.venue} · {publication.market.market_type} · {publication.market.instrument_id}</dd></div>
      <div><dt>Publié le</dt><dd>{publication.published_at ? inUtc(publication.published_at) : "Heure non renseignée"}</dd></div>
      <div><dt>Période analysée</dt><dd>{publication.analysis_period
        ? `${inUtc(publication.analysis_period.start_at)} — ${inUtc(publication.analysis_period.end_at)}`
        : "Non renseignée"}</dd></div>
    </dl>
    <p className="meo-body">{publication.content.body}</p>
    {publication.references?.length ? <><h3>Références</h3><ul>{publication.references.map((value, i) =>
      <li key={i}>{value}</li>)}</ul></> : null}
    {publication.limitations?.length ? <><h3>Limites</h3><ul>{publication.limitations.map((value, i) =>
      <li key={i}>{value}</li>)}</ul></> : null}
    <div className="meo-actions">
      <button className="meo-button" type="button" onClick={() => void copy()}>Copier le rapport</button>
      <button className="meo-button" type="button" onClick={download}>Exporter l’original</button>
    </div>
    <div role="status">{feedback}</div>
  </article>;
}

export function MeoTerminalView({ collection = DISCONNECTED, activity, live, expert, spotOverview, embedded }: {
  /** Dans Marché, sous les carnets : ni titre, ni second pli, ni carnets répétés. */
  embedded?: boolean; collection?: MeoCollection; activity?: SyntheticActivity; live?: MeoLive; expert?: ExpertState; spotOverview?: boolean;
}) {
  const { reports, errors } = useMemo(() => readMeoCollection(collection), [collection]);
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState<string>();
  const header = useRef<HTMLElement>(null);
  const previousSelection = useRef<HTMLButtonElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const search = query.trim().toLocaleLowerCase("fr");
  const filtered = reports.filter(({ publication }) => [
    publication.report_id, producerLabel(publication), publication.content.body,
  ].some(value => value.toLocaleLowerCase("fr").includes(search)));
  const selected = filtered.find(({ publication }) => publication.report_id === selectedId);
  const demo = collection.kind === "demo";
  // 2026-12-09 : le journal texte est replié par défaut (les graphiques et les observateurs suffisent d'un coup d'œil).
  const [journalOpen, setJournalOpen] = useState(demo);
  const connected = collection.kind === "connected";

  const Fold = embedded ? "div" : "details";
  return <section className="meo-terminal" {...(embedded ? { "aria-label": "Univers spot et rapports BTC" } : { "aria-labelledby": "meo-title" })}>
    {!embedded && <header className="meo-header" ref={header}>
      <div className="meo-title-line">
        <h1 id="meo-title"><span aria-hidden="true" className="meo-prompt">›_</span> MEO</h1>
      </div>
      <TerminalClock instrumentId="BTC/USDT" activity={demo ? activity : undefined} ribbon={demo}
        publication={selected?.publication.published_at} reportId={selectedId} />
    </header>}
    {demo && <p className="meo-demo">Démonstration · publications fictives</p>}
    {spotOverview && !embedded && <AssetMarket />}
    <Fold {...(embedded ? {} : { open: !spotOverview || undefined })} className="market-archive">
    {!embedded && <summary>Univers spot · Kraken et MEXC & rapports BTC</summary>}
    {spotOverview && <MeoSpotOverview onOpenDetailed={() => document.getElementById("meo-detailed-btc")?.scrollIntoView({ behavior: "smooth", block: "start" })} />}
    {spotOverview && <h2 id="meo-detailed-btc" className="meo-mx-divider" tabIndex={-1}>Observation détaillée · Kraken spot BTC/USDT</h2>}
    {connected && <p className="meo-freshness" data-late={feedLate(collection.generatedAt) ? "true" : undefined}>
      <span aria-hidden="true" className="meo-freshness-dot" />
      {feedLate(collection.generatedAt) ? "Rapports en retard" : "Rapports à jour"} · flux de {clock.format(new Date(collection.generatedAt))} UTC · {reports.length} rapport{reports.length > 1 ? "s" : ""}
    </p>}
    {/* 2026-12-09 (simplification) : le détail technique de la collecte reste consultable, replié. */}
    <details className="meo-backstage">
      <summary>Détails de la collecte</summary>
      <dl className="meo-status">
        <div><dt>ÉTAT</dt><dd className="meo-connection">{connectionLabel(collection)}</dd></div>
        <div><dt>SOURCE</dt><dd>{demo ? "EXPERT AGENT" : "OBSERVATEURS MEO · A01 A02 A03 A04 A05 A06"}</dd></div>
        {demo && <div><dt>PUBLICATIONS FICTIVES</dt><dd>{reports.length}</dd></div>}
        {collection.kind === "connected" && <>
          <div><dt>COLLECTE</dt><dd>Kraken · trades · tranches scellées de 15 min</dd></div>
          <div><dt>RETARD DES RAPPORTS</dt><dd>~15 min (HISTORICAL, jamais LIVE)</dd></div>
          <div><dt>FLUX GÉNÉRÉ</dt><dd>{inUtc(collection.generatedAt)}</dd></div>
        </>}
        <div><dt>PUBLICATIONS</dt><dd>{reports.length}</dd></div>
        <div><dt>VERSION</dt><dd>MEO V0.3</dd></div>
      </dl>
    </details>
    {/* 2026-12-08 (Mathieu) : le ruban des transactions live n’est plus affiché ; la collecte live continue et
        alimente les valeurs directes A01–A06 ci-dessous. Composant MeoLiveTape conservé (ARCHIVE). */}
    {connected && <MeoObserverBoard reports={reports} live={live?.kind === "live" ? live.tape.observers ?? null : live ? null : undefined} onOpen={id => { setQuery(""); setSelectedId(id); }} />}
    {connected && expert && <section className="meo-expert" aria-label="Avis de l’expert sur les tranches MEO">
      <ExpertReviewBlock state={expert} title="Avis de l’expert · tranches MEO" rulesLabel="M1–M5" unit="tranche" />
      <p className="meo-expert-note">L’expert relit la chaîne (complétude, régularité, qualité, inconnues). Il ne dit rien du prix et ne décide rien.</p>
    </section>}
    {collection.kind === "unavailable" && <p role="alert">Flux MEO indisponible ({collection.code}). Ce n’est pas une absence de publication.</p>}
    {errors > 0 && <p role="alert">{errors} publication(s) refusée(s) ou indisponible(s).</p>}
    {!reports.length && !errors ? <div className="meo-empty-screen">
      <div className="meo-document-icon" aria-hidden="true"><span /><span /></div>
      <h2>{collection.kind === "unavailable" ? "Publications indisponibles" : "Aucune publication"}</h2>
      <p>{collection.kind === "connected" ? "La collecte n’a encore rien publié." : (demo ? "En attente des premiers rapports Expert Agent." : "En attente des premiers rapports des observateurs MEO.")}</p>
    </div> : <details className="meo-journal-fold" open={journalOpen || Boolean(selected)}
      onToggle={event => { const open = event.currentTarget.open; if (!selected) setJournalOpen(open); }}>
      <summary>Journal des rapports <small>{reports.length} rapport{reports.length > 1 ? "s" : ""} · texte intégral, recherche, export</small></summary>
      <div className="meo-layout" data-selected={Boolean(selected)}>
      <section className="meo-card meo-journal" aria-labelledby="meo-journal-title">
        <h2 id="meo-journal-title">Journal des publications</h2>
        <label htmlFor="meo-search">Rechercher dans les rapports</label>
        <input ref={searchInput} id="meo-search" type="search" value={query}
          onChange={event => { setQuery(event.target.value); setSelectedId(undefined); }} />
        {search && <p className="meo-secondary" role="status">{filtered.length} résultat(s)</p>}
        {!!reports.length && !filtered.length && <p className="meo-empty">Aucun rapport ne correspond à la recherche.</p>}
        {!!filtered.length && <ol className="meo-reports">
          {filtered.flatMap((report, i) => {
            const { publication } = report;
            const slice = sliceOf(report);
            return [
            ...(slice && slice !== (filtered[i - 1] && sliceOf(filtered[i - 1]))
              ? [<li key={`slice-${slice}`} role="presentation" className="meo-slice-separator">
                <span>Tranche {sliceLabel(slice)}</span>
                <small>{filtered.filter(r => sliceOf(r) === slice).length} rapport(s)</small>
              </li>] : []),
            <li key={publication.report_id}>
            <button className="meo-button" type="button" ref={selectedId === publication.report_id ? previousSelection : undefined}
              aria-pressed={selectedId === publication.report_id} onClick={() => setSelectedId(publication.report_id)}>
              <small>{publication.published_at ? inUtc(publication.published_at) : "Heure non renseignée"}</small>
              <span className="meo-entry-source">{producerLabel(publication)}</span>
              <strong>{publication.report_id}</strong>
              <span className="meo-fiction" data-nature={publication.nature}>{natureLabel(publication)}</span>
              <span className="meo-entry-body">{publication.content.body}</span>
            </button>
          </li>];
          })}
        </ol>}
      </section>
      {selected && <ReportDetail key={selected.publication.report_id} report={selected} showRibbon={demo && activity ? () =>
        header.current?.querySelector<HTMLElement>(".meo-ribbon h2")?.focus() : undefined} back={() => {
        const button = previousSelection.current;
        setSelectedId(undefined);
        window.requestAnimationFrame(() => (button ?? searchInput.current)?.focus());
      }} />}
    </div></details>}
    </Fold>
  </section>;
}

/** Route of the Terminal: reads the GET-only report feed every minute and the raw live tape every
 * 2 s (paused while the page is hidden); a failure of either stays visible. */
export function MeoTerminalRoute({ load = fetchMeoFeed, refreshMs = MEO_FEED_REFRESH_MS,
  loadLive = fetchMeoLive, liveRefreshMs = MEO_LIVE_REFRESH_MS, embedded }: {
  embedded?: boolean;
  load?: (signal?: AbortSignal) => Promise<MeoCollection>; refreshMs?: number;
  loadLive?: (signal?: AbortSignal) => Promise<MeoLive>; liveRefreshMs?: number;
}) {
  const [collection, setCollection] = useState<MeoCollection>({ kind: "loading" });
  const [live, setLive] = useState<MeoLive>({ kind: "loading" });
  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    const tick = async () => {
      const next = await load(controller.signal);
      if (controller.signal.aborted) return;
      setCollection(next);
      timer = window.setTimeout(() => void tick(), refreshMs);
    };
    void tick();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [load, refreshMs]);
  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    const tick = async () => {
      if (!document.hidden) {
        const next = await loadLive(controller.signal);
        if (controller.signal.aborted) return;
        setLive(next);
      }
      timer = window.setTimeout(() => void tick(), liveRefreshMs);
    };
    void tick();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [loadLive, liveRefreshMs]);
  const expert = useExpertReviews(INVOCATION_FLAG_ON, MEO_EXPERT_TARGET);
  return <MeoTerminalView spotOverview embedded={embedded} collection={collection} live={live} expert={INVOCATION_FLAG_ON ? expert : undefined} />;
}
