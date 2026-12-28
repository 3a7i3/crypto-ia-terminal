import {useEffect, useState} from "react";
import {useBurnInStatus} from "../lib/burnInStatusClient";
import "./trials.css";

const states = {running:"En cours", waiting:"En attente", stale:"Suivi interrompu", review:"À examiner", failed:"Échec", passed:"Réussi", unknown:"Inconnu", continuous:"Suivi continu"};
type Phase = keyof typeof states;
type Row = {id:string; title:string; goal:string; phase:Phase; start:number|null; stop:number|null; proof:number|null; evidence:string[]; next:string};
type Snapshot = {schema:string; at:number; rows:Row[]};
const stamp = (v:number|null) => v ? new Date(v).toLocaleString("fr-FR",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"}) : "inconnue";
const span = (ms:number) => {
  const m=Math.floor(Math.max(0, ms)/60000), h=Math.floor(m/60);
  return (h>=24?Math.floor(h/24)+" j ":"")+h%24+" h "+String(m%60).padStart(2,"0");
};
const time = (v:unknown) => v===null || (Number.isSafeInteger(v) && Number(v)>0 && Number(v)<8640000000000000);
export function valid(x:Snapshot):boolean {
  return x?.schema==="cat.trials/1" && !!x.at && time(x.at) && Array.isArray(x.rows) && x.rows.length>0 &&
    x.rows.every(r=>r && [r.id,r.title,r.goal,r.next].every(s=>typeof s==="string" && s.length>0) &&
      Object.prototype.hasOwnProperty.call(states,r.phase) && [r.start,r.stop,r.proof].every(time) && (!r.proof || r.proof<=x.at) &&
      (!r.stop || !!r.start && r.start<r.stop) && Array.isArray(r.evidence) && r.evidence.every(s=>typeof s==="string")) &&
    new Set(x.rows.map(r=>r.id)).size===x.rows.length;
}
const filters=["Tous","En cours","À vérifier","Terminés"];
const matches=(i:number,p:Phase)=>i===0 || [[],["running","continuous"],["stale","unknown","review","failed","waiting"],["review","failed","passed"]][i].includes(p);
export function TrialList({rows,at}:{rows:Row[];at:number}){
  const [filter,setFilter]=useState(0);
  const selected=rows.filter(r=>matches(filter,r.phase));
  // 2026-12-28 (Mathieu) : un seul bloc. Le choix des essais tient dans une seule commande, à côté du compte.
  return <>
    <div className="trial-filters"><label>Afficher <select aria-label="Essais affichés" value={filter} onChange={e=>setFilter(Number(e.target.value))}>
      {filters.map((f,i)=><option key={f} value={i}>{f} ({rows.filter(r=>matches(i,r.phase)).length})</option>)}</select></label></div>
    <div className="trial-list">{!selected.length && <p>Aucun essai dans cette catégorie.</p>}
    {selected.map(r=>{
      const end=Math.min(r.phase==="stale" || r.phase==="failed" ? r.proof||0 : at, r.stop||at);
      const pct=r.start && r.stop && r.phase!=="unknown" && end>=r.start ? Math.floor(100*(end-r.start)/(r.stop-r.start)):null;
      return <details key={r.id} data-phase={r.phase}>
        <summary><div><small>{r.id}</small><strong>{states[r.phase]}</strong></div>
          <div><b>{r.title}</b>{pct!==null && <span className="trial-meter" aria-label={"Durée écoulée "+pct+" %"}>
          {Array.from({length:10},(_,i)=><i key={i} style={{height:4+i*1.6,opacity:(i+1)*10<=pct?1:0.18}}/>)} {pct} %</span>}</div>
          <div><small>{r.stop && r.start && pct!==null?span(end-r.start)+" / "+span(r.stop-r.start):r.stop?"Échéance "+stamp(r.stop):"Dernière preuve "+stamp(r.proof)}</small><small className="trial-expand"/></div>
        </summary>
        <section><b>Objectif</b><p>{r.goal}</p>
          {r.start && <p>Début {stamp(r.start)}{r.stop?" · Fin "+stamp(r.stop):""}</p>}
          {r.stop && r.phase==="running" && r.stop>at && <p>Temps restant · {span(r.stop-at)}</p>}
          {r.evidence.map((v,i)=><p key={i}>{v}</p>)}
          <p>Dernière preuve · {stamp(r.proof)}</p><b>Étape suivante</b><p>{r.next}</p>
        </section></details>
    })}</div></>;
}
export function Trials(){
  const burn=useBurnInStatus(60000);
  const [snap,setSnap]=useState<Snapshot|null>(null);
  const [error,setError]=useState(false);
  useEffect(()=>{
    let live=true, id:ReturnType<typeof setTimeout>;
    const controller=new AbortController();
    const poll=async()=>{
      const timeout=setTimeout(()=>{if(live)setError(true)},10000);
      try{
        const res=await fetch("/experiments/status.json",{cache:"no-store",signal:AbortSignal.any([controller.signal,AbortSignal.timeout(12000)])});
        if(!res.ok)throw Error();
        const x=await res.json();
        if(!valid(x)||Date.now()-x.at>120000||x.at>Date.now()+30000)throw Error();
        if(live){setSnap(x);setError(false)}
      }catch{if(live)setError(true)}
      finally{clearTimeout(timeout);if(live)id=setTimeout(poll,30000)}
    };
    void poll();
    return ()=>{live=false;clearTimeout(id);controller.abort()};
  },[]);
  const b=burn.status==="success"?burn.snapshot:null;
  const info:Row={id:"PAPER · Burn-in",title:"Comportement de la machine",
    goal:"Suivre les cycles enregistrés par le pilote PAPER et repérer les cycles non résolus.",
    phase:!b?"unknown":b.freshness_classification==="STALE"?"stale":"review",
    start:b?.scientific_t0.value_utc?Date.parse(b.scientific_t0.value_utc):null,stop:null,proof:b?Date.parse(b.source_updated_at_utc):null,
    evidence:b?[b.event_count+" événements · "+b.open_lifecycles.length+" cycles ouverts","Durée et verdict non publiés."]:["Aucun relevé validé disponible."],
    next:"Vérifier la clôture des cycles et le rapport de finalisation."};
  const rows:Row[]=(snap?.rows||[]).map(r=>error?{...r,phase:"stale"}:r);
  return <section data-testid="trial-register" className="trial-register">
    <header><h1>Suivi des essais</h1>
    <p role="status">{error?"Relevé indisponible ou périmé. Progression suspendue.":snap?"Relevé du "+stamp(snap.at)+" · Heure locale":"Lecture des essais…"}</p></header>
    <TrialList rows={[...rows,info]} at={snap?.at||Date.now()}/>
    <p className="trial-note">Les barres indiquent la durée écoulée. À 100 %, les résultats restent à examiner tant que le verdict manque.</p>
  </section>;
}
