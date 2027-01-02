import {useEffect, useRef, useState} from "react";
import {fetchPilote, type PiloteRead, type PiloteState} from "../lib/piloteClient";
import {absence, clockOffset, readTrials, type Cause, type TrialsRead} from "../lib/trialsClient";
import "./trials.css";

const states = {running:"En cours", waiting:"En attente", stale:"Sans preuve récente", review:"À examiner", failed:"Échec", passed:"Réussi", unknown:"Inconnu", continuous:"Suivi continu"};
type Phase = keyof typeof states;
type Row = {id:string; title:string; goal:string; phase:Phase; start:number|null; stop:number|null; proof:number|null; evidence:string[]; next:string;
  service?:"active"|"inactive"};
export type Snapshot = {schema:string; at:number; rows:Row[]};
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
// SYS-TRIALS-02 L1 : seul un humain rend un verdict. Le relevé cat.trials/1 n'en transporte aucun :
// « passed » et « failed » y sont des contrôles automatiques, donc à examiner.
function honest(r:Row):Row{
  return r.phase==="passed"||r.phase==="failed" ? {...r,phase:"review",
    evidence:[...r.evidence,"Contrôle automatique : « "+states[r.phase]+" ». Aucun verdict humain enregistré."]} : r;
}
// « Interrompu » exige une preuve d'arrêt du service. Sans elle, on dit seulement que la preuve manque.
const label=(r:Row)=>r.phase==="stale"&&r.service==="inactive"?"Interrompu":states[r.phase];
const filters=["Tous","En cours","À vérifier","Terminés"];
const matches=(i:number,p:Phase)=>i===0 || [[],["running","continuous"],["stale","unknown","review","failed","waiting"],["review","failed","passed"]][i].includes(p);
/** `target` : fiche demandée depuis un autre bloc de l'Accueil. Le filtre s'efface pour qu'elle soit visible. */
export function TrialList({rows:published,at,target}:{rows:Row[];at:number;target?:{id:string}|null}){
  const rows=published.map(honest);
  const [filter,setFilter]=useState(0);
  const selected=rows.filter(r=>matches(filter,r.phase));
  const list=useRef<HTMLDivElement>(null), due=useRef<string|null>(null);
  useEffect(()=>{if(target){due.current=target.id;setFilter(0)}},[target]);
  useEffect(()=>{
    const card=due.current!==null&&Array.from(list.current?.querySelectorAll("details")??[]).find(x=>x.dataset.id===due.current);
    if(!card)return;
    due.current=null;card.open=true;card.scrollIntoView?.({block:"start"});card.querySelector("summary")?.focus({preventScroll:true});
  });
  // 2026-12-28 (Mathieu) : un seul bloc. Le choix des essais tient dans une seule commande, à côté du compte.
  return <>
    <div className="trial-filters"><label>Afficher <select aria-label="Essais affichés" value={filter} onChange={e=>setFilter(Number(e.target.value))}>
      {filters.map((f,i)=><option key={f} value={i}>{f} ({rows.filter(r=>matches(i,r.phase)).length})</option>)}</select></label></div>
    <div className="trial-list" ref={list}>{!selected.length && <p>Aucun essai dans cette catégorie.</p>}
    {selected.map(r=>{
      const end=Math.min(r.phase==="stale" ? r.proof||0 : at, r.stop||at);
      const pct=r.start && r.stop && r.phase!=="unknown" && end>=r.start ? Math.floor(100*(end-r.start)/(r.stop-r.start)):null;
      return <details key={r.id} data-id={r.id} data-phase={r.phase}>
        <summary><div><small>{r.id}</small><strong>{label(r)}</strong></div>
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
const MESSAGES:Record<Cause,string>={
  network:"Réseau indisponible : la machine n'a pas répondu.",
  server:"Le serveur a répondu par une erreur.",
  absent:"Fichier du suivi absent sur la machine.",
  invalid:"Fichier du suivi illisible ou incorrect : contenu refusé.",
  ahead:"Relevé daté dans le futur : contenu refusé.",
  stale:"Relevé périmé : le suivi ne publie plus à l'heure.",
  undated:"Heure du serveur inconnue : âge du relevé non vérifié.",
};
// Dernier relevé prouvé, gardé quand on change de page. En mémoire seulement : rien n'est rejoué après un rechargement.
type Held={snap:Snapshot|null; pilote:{state:PiloteState;readAt:number|null}|null};
const held:Held={snap:null,pilote:null};
export function forgetTrials(){held.snap=null;held.pilote=null}

const PILOTE_LATE_MS=75*60000; // même limite que chain_health_reader (passage horaire)
// La preuve vieillit même quand la lecture échoue : l'âge se compte jusqu'à maintenant, heure du serveur.
export function paperRow(last:Held["pilote"],read:PiloteRead,now:number|null):Row{
  const base={id:"PAPER",title:"Comportement de la machine",start:null,stop:null,
    goal:"Suivre les passages horaires du pilote PAPER et ses positions simulées.",
    next:"Fixer la durée et le critère de fin de cette campagne."};
  const trouble=read.kind!=="unavailable"?[]:[
    read.code==="NETWORK"||read.code==="TIMEOUT"?"Pilote non joint : réseau indisponible.":
    read.code==="PILOTE_STATE_UNAVAILABLE"?"Relevé du pilote absent ou illisible sur la machine.":
    "Relevé du pilote refusé ("+read.code+")."];
  if(!last)return {...base,phase:"unknown",proof:null,evidence:trouble.length?trouble:["Lecture du pilote…"]};
  const {state,readAt}=last, proof=time(state.written_ms)&&state.written_ms?state.written_ms:null;
  const age=proof&&now!==null?now-proof:null;
  const phase:Phase=age===null||age<-30000?"unknown":age>PILOTE_LATE_MS?"stale":"running";
  return {...base,id:"PAPER · "+state.paper_epoch_id,phase,proof,evidence:[...trouble,
    ...(trouble.length&&readAt?["Dernier état connu, lu le "+stamp(readAt)+"."]:[]),
    state.positions.length+" positions ouvertes · "+(state.pending_orders?state.pending_orders.length+" ordres en attente":"ordres en attente non publiés"),
    ...(phase!=="stale"?[]:[trouble.length?"Activité actuelle non vérifiée : dernière preuve vieille de "+span(age!)+". Un arrêt n'est pas prouvé.":
      "Aucun passage enregistré depuis "+span(age!)+". Un arrêt du pilote n'est pas prouvé pour autant."]),
    ...(phase==="unknown"?["Âge du dernier passage non vérifiable."]:[]),
    "Début et verdict non publiés."]};
}

/** Lecture des essais et du pilote, partagée par tous les blocs de l'Accueil. */
export function useTrials(){
  const [read,setRead]=useState<TrialsRead|null>(null);
  const [pilote,setPilote]=useState<PiloteRead>({kind:"loading"});
  const offset=useRef<number|null>(null);
  useEffect(()=>{
    let run=0, id:ReturnType<typeof setTimeout>, controller=new AbortController(), paperDue=0;
    const poll=async()=>{
      const mine=++run;
      clearTimeout(id);controller.abort();controller=new AbortController();
      const signal=controller.signal;
      const next=await readTrials(valid,signal);
      if(mine!==run)return;
      if(next.server!==null)offset.current=clockOffset(next.server);
      // Un relevé périmé reste une preuve datée, mais ne remplace jamais un relevé plus récent.
      if(next.snap&&(next.cause!=="stale"||!held.snap||next.snap.at>=held.snap.at))held.snap=next.snap;
      setRead(next);
      let failed=next.cause!==null;
      if(Date.now()>=paperDue||Date.now()<paperDue-60000){
        const p=await fetchPilote(signal);
        if(mine!==run)return;
        if(p.kind==="connected")held.pilote={state:p.state,readAt:offset.current===null?null:Date.now()+offset.current};
        else failed=true;
        paperDue=p.kind==="connected"?Date.now()+55000:0;
        setPilote(p);
      }
      id=setTimeout(poll,failed?10000:30000);
    };
    // Retour du réseau ou de l'application au premier plan : relecture immédiate.
    const wake=()=>{if(document.visibilityState!=="hidden"){paperDue=0;setRead(r=>r&&{...r});void poll()}};
    const events:[EventTarget,string][]=[[window,"online"],[document,"visibilitychange"]];
    events.forEach(([t,e])=>t.addEventListener(e,wake));
    void poll();
    return ()=>{run=-1;clearTimeout(id);controller.abort();events.forEach(([t,e])=>t.removeEventListener(e,wake))};
  },[]);
  const snap=held.snap, cause=read?.cause??null, now=offset.current===null?null:Date.now()+offset.current;
  const skew=offset.current!==null&&Math.abs(offset.current)>30000;
  const message=cause?MESSAGES[cause]+(snap?" Derniers états connus, relevé du "+stamp(snap.at)+(now!==null&&cause!=="undated"?" (il y a "+absence(now-snap.at)+")":"")+
      ". Cette panne ne prouve aucun arrêt d'essai.":" Aucun état connu à afficher."):
    snap?"Relevé du "+stamp(snap.at)+" · Heure locale":"Lecture des essais…";
  const rows=[...(snap?.rows||[]),paperRow(held.pilote,pilote,now)];
  return {rows,at:snap?.at??now??Date.now(),message,cause,skew:skew?Math.abs(offset.current!):null,known:!!snap};
}
export type TrialsState=ReturnType<typeof useTrials>;
/** Ce que les autres blocs ont besoin de savoir d'un essai, avec les mots de la fiche. */
export const summaries=(rows:Row[])=>rows.map(honest).map(r=>({id:r.id,title:r.title,state:label(r),next:r.next,evidence:r.evidence}));

export function TrialBody({trials:t,target}:{trials:TrialsState;target?:{id:string}|null}){
  return <>
    <p role="status" data-cause={t.cause??undefined}>{t.message}</p>
    {t.skew!==null&&<p className="trial-clock">Horloge du téléphone décalée de {absence(t.skew)}. L'âge des relevés suit l'heure du serveur.</p>}
    <TrialList rows={t.rows} at={t.at} target={target}/>
    <p className="trial-note">Les barres indiquent la durée écoulée. À 100 %, les résultats restent à examiner tant que le verdict manque.</p>
  </>;
}
/** Le suivi seul, sans les autres blocs. */
export function Trials(){
  return <section className="trial-register"><header><h1>Suivi des essais</h1></header><TrialBody trials={useTrials()}/></section>;
}
