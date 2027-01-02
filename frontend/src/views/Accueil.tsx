import {useRef,useState,type ReactNode} from "react";
import {validateChainHealth} from "../lib/chainHealth";
import {validateHostCapacities} from "../lib/hostCapacity";
import {asks,CAUSES,factText,outdated,SERVICES,subject,validFreshness,validVitals,type Ask,type Freshness,type Level,type Point,type Vitals} from "../lib/accueil";
import {serverNow,useHeld,type Held} from "../lib/heldRead";
import {absence} from "../lib/trialsClient";
import {validQuality} from "../market/Quality";
import {VENUE_LABEL} from "../market/tape/venues";
import {reason,type Book} from "./useDepth";
import {summaries,TrialBody,useTrials} from "./Trials";
import "./accueil.css";

// SYS-TRIALS-02 L3 (décisions de Mathieu, 2 janvier 2027) : quatre blocs dépliables. Cet écran lit, nomme et date ;
// il n'agit sur rien, ne rend aucun verdict et n'attribue aucune panne sans la preuve fournie par le serveur.
const API="/api/operator/v1/";
const MINUTE=60_000, FRESH_MS=30_000, F01_MS=10_000;
type Tone="ok"|"warn"|"bad"|"mut"|"info";
const when=(ms:number)=>new Date(ms).toLocaleString("fr-FR",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"});
const hour=(ms:number)=>new Date(ms).toLocaleTimeString("fr-FR",{hour:"2-digit",minute:"2-digit"});
const n=(x:number,digits=0)=>x.toLocaleString("fr-FR",{maximumFractionDigits:digits});
const s=(count:number,one:string,many=one+"s")=>`${count} ${count>1?many:one}`;
const ago=(at:number|null,now:number)=>at===null?"jamais lu":"il y a "+absence(now-at);

type Folds={open:Set<string>; toggle:(id:string,open:boolean)=>void};
/** Un bloc ou un pli. Son contenu n'est construit, et ses sources lues, que lorsqu'il est ouvert. */
function Fold({id,title,sum,tone="mut",folds,block,children}:{id:string;title:string;sum?:ReactNode;tone?:Tone;folds:Folds;block?:boolean;children:()=>ReactNode}){
  const open=folds.open.has(id);
  return <details id={"ac-"+id} className={block?"ac-block":"ac-fold"} open={open} onToggle={e=>{if(e.target===e.currentTarget)folds.toggle(id,e.currentTarget.open)}}>
    <summary>{block?<h2>{title}</h2>:<b>{title}</b>}<span data-tone={tone}>{sum}</span></summary>
    {open&&<div>{children()}</div>}</details>;
}
/** Une panne de lecture se dit, avec l'heure des dernières valeurs gardées. */
function Trouble({of,what}:{of:Held<unknown>;what:string}){
  if(of.loading)return <p>Lecture…</p>;
  if(!of.cause)return null;
  const why=of.cause==="network"?"réseau indisponible":of.cause==="invalid"?"réponse refusée":/NOT_CONFIGURED|MISSING/.test(of.code??"")||of.code===null&&of.doc===null?"non publié sur la machine":"le serveur répond par une erreur";
  return <p className="ac-trouble">{what} : {why}.{of.readAt?` Dernières valeurs lues à ${hour(of.readAt)}.`:""} Cela ne prouve aucun arrêt.</p>;
}

const MEASURES:[string,1|2|3,string][]=[["Processeur",1,"%"],["Attente",2,"%"],["Mémoire libre",3,"Go"]];
export function Chart({points,now}:{points:Point[];now:number}){
  const [which,pick]=useState(0), [hours,range]=useState(24);
  const [name,at,unit]=MEASURES[which], start=now-hours*3_600_000;
  const seen=points.filter(p=>p[0]>=start).map(p=>[p[0],p[at]===null?null:at===3?p[at]/1e9:p[at]] as [number,number|null]);
  const known=seen.filter((p):p is [number,number]=>p[1]!==null), values=known.map(p=>p[1]);
  const top=unit==="%"?100:Math.max(1,Math.ceil(Math.max(0,...values)));
  const x=(t:number)=>(t-start)/(now-start)*340, y=(v:number)=>112-v/top*104;
  // Un trou reste un trou : le trait s'interrompt quand un relevé manque.
  let path="", last:number|null=null;
  for(const [t,v] of seen){if(v===null){last=null;continue}path+=(last!==null&&t-last<=11*MINUTE?"L":"M")+x(t).toFixed(1)+" "+y(v).toFixed(1)+(last!==null&&t-last<=11*MINUTE?"":"h.01");last=t}
  const text=values.length?`De ${n(Math.min(...values),1)} à ${n(Math.max(...values),1)} ${unit}, sur ${s(values.length,"relevé")}.`:"Aucun relevé sur cette durée.";
  return <div className="ac-chart">
    <div className="ac-seg" role="group" aria-label="Mesure">{MEASURES.map((m,i)=><button type="button" key={m[0]} aria-pressed={i===which} onClick={()=>pick(i)}>{m[0]}</button>)}</div>
    <div className="ac-seg" role="group" aria-label="Durée">{[1,6,24].map(h=><button type="button" key={h} aria-pressed={h===hours} onClick={()=>range(h)}>{h} h</button>)}</div>
    <svg viewBox="0 0 340 116" preserveAspectRatio="none" role="img" aria-label={name+". "+text}><path className="ac-grid" d="M0 8H340M0 60H340M0 112H340"/><path className="ac-line" d={path}/></svg>
    <div className="ac-axis"><span>{hour(start)}</span><span>{hour((start+now)/2)}</span><span>{hour(now)}</span></div>
    <p>{text} Échelle de 0 à {top} {unit}. L'historique garde 24 heures au plus.</p></div>;
}

function Bar({name,value,children,tone="ok"}:{name:string;value:number|null;children:ReactNode;tone?:Tone}){
  return <><span>{name}</span><i data-tone={tone} style={{"--p":(value??0)+"%"} as React.CSSProperties}/><b data-tone={tone==="ok"?undefined:tone}>{children}</b></>;
}
const LINK:Record<string,[string,Tone]>={OK:["À l'heure","ok"],LATE:["En retard","warn"],DOWN:["En panne","bad"],UNKNOWN:["Inconnu","mut"]};
function serviceState(v:Vitals["services"][number],sure:boolean,observed:number):[string,Tone]{
  if(!sure)return ["Inconnu","mut"];
  if(v.running)return [v.continuous?"Actif":"Passage en cours",v.continuous?"ok":"info"];
  if(!v.continuous)return ["Entre deux passages","mut"];
  return v.down_since_ms!==null&&observed>v.down_since_ms?["Arrêté","bad"]:["Absent au dernier relevé","warn"];
}

const ASSETS=["BTC","ETH","SOL","XRP","DOGE","ADA","LINK"];
type Quality=Parameters<typeof validQuality>[0];
const quality=(x:unknown):x is Quality=>!!x&&typeof x==="object"&&validQuality(x as Quality,(x as Quality).asof);
const secs=(ms:number)=>n(ms/1000,1)+" s";
function F01(){
  const read=useHeld("/f01/quality.json",quality,F01_MS), d=read.doc, now=serverNow();
  const [asset,pick]=useState("BTC");
  const sure=!!d&&now-d.asof<=30_000&&now-d.asof>=-5000;
  const row=d?.live[asset];
  return <><Trouble of={read} what="Relevé F01"/>{d&&<>
    <p>{sure?"Repère : 60 s depuis la dernière transaction. Touche une crypto.":`Relevé du ${when(d.asof)}, trop ancien pour dire l'activité actuelle.`}</p>
    <table><thead><tr><th>Actif</th><th>Fichier</th><th>Transaction</th><th>Activité</th></tr></thead><tbody>{ASSETS.map(a=>{
      const x=d.live[a], old=!!x.e&&d.asof-x.e>MINUTE;
      return <tr key={a} data-on={a===asset||undefined}><th scope="row"><button type="button" aria-pressed={a===asset} onClick={()=>pick(a)}>{a}</button></th><td>{x.w?secs(d.asof-x.w):"—"}</td><td>{x.e?secs(d.asof-x.e):"—"}</td>
        <td data-tone={!sure||!x.e?"mut":old?"warn":"ok"}>{!sure||!x.e?"Inconnue":old?"Retardée":"Récente"}</td></tr>})}</tbody></table>
    {row&&<dl><dt>{asset} · transactions visibles</dt><dd>{row.n??"—"}</dd><dt>Répétitions possibles</dt><dd>{row.repeats??"—"}</dd></dl>}
    <p>OKX seulement. Une donnée récente peut quand même avoir des trous.</p></>}</>;
}
/** Essai terminé le 27 décembre : ses résultats viennent encore du fichier F01. */
function Micro(){
  const read=useHeld("/f01/quality.json",quality,5*MINUTE), hours=read.doc?.hours;
  const good=hours?.filter(h=>h.status==="verified")??[];
  const [chosen,pick]=useState<number|null>(null);
  const h=good.find(x=>x.t===chosen)??good[good.length-1];
  const utc=(t:number)=>new Date(t).toISOString().slice(11,16);
  return <><Trouble of={read} what="Résultats de MICRO-01B"/>{read.doc&&!hours&&<p>Résultats non publiés.</p>}{hours&&<>
    <p>{good.length} heures vérifiées sur 24, le 27 décembre 2026 (heures UTC). Verdict : en attente.</p>
    <div className="ac-hours" role="img" aria-label={"Heures absentes ou refusées : "+(hours.filter(x=>x.status!=="verified").map(x=>utc(x.t)).join(", ")||"aucune")}>{hours.map(x=><i key={x.t} data-off={x.status!=="verified"||undefined}/>)}</div>
    {h?.rows&&<><label>Clôture UTC <select value={h.t} onChange={e=>pick(Number(e.target.value))}>{good.map(x=><option key={x.t} value={x.t}>{utc(x.t)}</option>)}</select></label>
      <table><thead><tr><th>Crypto</th><th>Après 2 min</th><th>Après 4 min</th></tr></thead><tbody>{ASSETS.map(a=><tr key={a}><th scope="row">{a}</th>{(["2","4"] as const).map(k=>{const r=h.rows![a][k];
        return <td key={k} data-tone={r.ok?undefined:"warn"}>{r.ok?"Admis":"Rejeté"}{!r.ok&&<small>{r.issues.join(" · ")}</small>}</td>})}</tr>)}</tbody></table></>}
    <p>« Admis » veut dire que le relevé est utilisable. Ce n'est pas un verdict sur l'essai.</p></>}</>;
}

type Depth={schema:string;published_ms:number;served_ms:number;assets:Record<string,Record<string,Book>>};
const depth=(x:unknown):x is Depth=>{const d=x as Depth;return d?.schema==="perp-depth/3"&&Number.isSafeInteger(d.served_ms)&&Number.isSafeInteger(d.published_ms)&&!!d.assets&&typeof d.assets==="object"&&Object.values(d.assets).every(g=>!!g&&typeof g==="object")};
const LIVE:[string,string][]=[["okx","OKX"],["bitget","Bitget"],["gate","Gate"],["kucoinfutures","KuCoin"],["htx","HTX"],["mexc","MEXC"],["bitfinex","Bitfinex"],["binanceusdm","Binance"]];
function Books(){
  const read=useHeld(API+"meo/perp-depth?contract=3",depth,FRESH_MS), d=read.doc;
  const assets=["BTC","ETH","SOL","DOGE","SUI"];
  return <>{read.cause==="server"&&read.code==="DEPTH_UNAVAILABLE"?<p className="ac-trouble">Carnets en direct non publiés en ce moment.{read.readAt?` Dernières valeurs lues à ${hour(read.readAt)}.`:""} Notre programme redémarre exprès toutes les 6 heures, pendant environ 20 secondes.</p>:<Trouble of={read} what="Carnets en direct"/>}
    {d&&<><p>Âge au moment de la lecture, à {new Date(d.served_ms).toLocaleTimeString("fr-FR")}. Limite : 2 s. Relu toutes les 30 s.</p>
    <table className="ac-tight"><thead><tr><th>Exchange</th>{assets.map(a=><th key={a}>{a}</th>)}</tr></thead><tbody>{LIVE.map(([id,name])=>{
      const cells=assets.map(a=>{const b=d.assets[a]?.[id];return [reason(b,0),b] as const});
      const same=cells[0][0]&&cells[0][0]!=="Réception seule"&&cells.every(c=>c[0]===cells[0][0]);
      return <tr key={id}><th scope="row">{name}{cells.some(c=>c[0]==="Réception seule")&&<small>Réception seule</small>}</th>{same?<td colSpan={5} data-tone="warn">{cells[0][0]}</td>:
        cells.map(([why,b],i)=><td key={i} data-tone={!why?undefined:why==="Réception seule"?"mut":"warn"}>{(!why||why==="Réception seule")&&typeof b?.age_ms==="number"?secs(b.age_ms):why}</td>)}</tr>})}</tbody></table>
    <p>Réception seule : l'exchange ne donne pas l'heure de son carnet. Il n'est jamais compté comme récent.</p></>}</>;
}

const KINDS:["trades_ms"|"orders_ms"|"derivatives_ms",string,"trades"|"books"|"derivatives"][]=[["trades_ms","Transactions","trades"],["orders_ms","Carnets","books"],["derivatives_ms","Dérivés","derivatives"]];
/** État d'une lecture, jugé à l'heure d'écriture du collecteur. null : aucune collecte prévue pour cette source. */
function cell(f:Freshness,v:Freshness["venues"][number],k:typeof KINDS[number],sure:boolean,now:number):[string,Tone]|null{
  if(v.shared&&k[0]!=="derivatives_ms"||!v.contracts&&v[k[0]]===null)return null;
  const at=v[k[0]], ref=f.tape.written_ms;
  if(at===null||ref===null)return ["Jamais lu","warn"];
  if(!sure)return ["Inconnu","mut"];
  const late=f.tape.state!=="READ"||ref-at>(v.shared?f.late_ms.shared:f.late_ms[k[2]]);
  return [absence(now-at),late?"warn":"ok"];
}
function Families({f,sure,now}:{f:Freshness;sure:boolean;now:number}){
  const count=(k:typeof KINDS[number]):[string,Tone,string]=>{
    const all=f.venues.map(v=>cell(f,v,k,sure,now)).filter(c=>c!==null), good=all.filter(c=>c[1]==="ok").length;
    return !sure||!all.length?["Inconnu","mut","Pas de lecture valide"]:f.tape.state!=="READ"?["Interrompue","bad","Notre programme n'écrit plus"]:
      [good===all.length?"Récente":"Retardée",good===all.length?"ok":"warn",`${good} sources récentes sur ${all.length}`];
  };
  const radar=f.radar_written_ms, traders=f.traders?.read_ms??null;
  const age=(at:number|null,limit:number):[string,Tone]=>!sure||at===null?["Inconnu","mut"]:[ago(at,now),now-at>limit?"warn":"ok"];
  const basket=f.pulse?.sources, whole=basket?.filter(p=>p.fault===null).length;
  const pulse:[string,Tone]=!sure||!basket?["Inconnu","mut"]:whole===basket.length?["Récente","ok"]:basket.some(p=>p.fault!==null&&p.fault!=="LATE")?["Incomplète","warn"]:["Retardée","warn"];
  const rows:[string,[string,Tone],string][]=[["Radar",age(radar,20*MINUTE),"Dernière publication du classement"],
    ["Market Pulse",pulse,basket?`Cryptos récentes : ${whole} sur ${basket.length}`:"Lecture non publiée"],
    ...KINDS.map((k):[string,[string,Tone],string]=>{const [a,b,c]=count(k);return [k[1],[a,b],c]}),
    ["Traders",age(traders,10*MINUTE),f.traders?.accounts!=null?s(f.traders.accounts,"compte")+" Hyperliquid":"Hyperliquid"]];
  return <table><tbody>{rows.map(([name,[text,tone],note])=><tr key={name}><th scope="row">{name}<small>{note}</small></th><td data-tone={tone}>{text}</td></tr>)}</tbody></table>;
}
function Matrix({f,sure,now}:{f:Freshness;sure:boolean;now:number}){
  return <><p>Âge de la dernière lecture réussie. « Lecture » veut dire que l'exchange a répondu, pas qu'une transaction a eu lieu.</p>
    <table className="ac-tight"><thead><tr><th>Exchange</th>{KINDS.map(k=><th key={k[1]}>{k[1]}</th>)}</tr></thead><tbody>{f.venues.map(v=><tr key={v.venue}><th scope="row">{v.venue}<small>{v.contracts}{f.symbols!==null?` / ${f.symbols}`:""}</small>{v.shared&&<small>Coinalyze</small>}</th>
      {KINDS.map(k=>{const c=cell(f,v,k,sure,now);return <td key={k[1]} data-tone={c?c[1]:"mut"}>{c?c[0]:"—"}</td>})}</tr>)}</tbody></table>
    <p>Sous chaque nom : cryptos lisibles sur cryptos suivies. Le tiret veut dire qu'aucune collecte n'est prévue pour cette source.</p></>;
}
function Causes({f}:{f:Freshness}){
  return <>{!f.anomalies.length&&<p>Aucune anomalie enregistrée.</p>}
    {f.anomalies.map((a,i)=><div className="ac-anomaly" key={i}><div><b>{subject(a)}</b><strong data-tone={a.active?"warn":"ok"}>{a.active?"Active":"Rétablie"}</strong></div>
      <p data-tone={CAUSES[a.cause][1]}><b>{CAUSES[a.cause][0]}</b></p><p>{factText(a)}</p>
      <small>{a.checked_on?"Vérifié le "+a.checked_on.split("-").reverse().join("/"):a.at_ms?(a.active?"Depuis le ":"Survenue le ")+when(a.at_ms)+(a.active?"":", lectures reprises depuis"):"Heure de début inconnue"}</small></div>)}
    <p>Une connexion fermée ou un délai dépassé ne suffit jamais à accuser un exchange. Seule la dernière erreur de chaque source est gardée : le nombre et la durée des coupures précédentes ne sont pas connus.</p></>;
}
type Hour={symbol:string;symbols:string[];until_ms:number;rows:{venue:string;complete:boolean}[]};
const hourly=(x:unknown):x is Hour=>{const d=x as Hour;return typeof d?.symbol==="string"&&Number.isSafeInteger(d.until_ms)&&Array.isArray(d.symbols)&&d.symbols.every(a=>typeof a==="string")&&Array.isArray(d.rows)&&d.rows.every(r=>typeof r?.venue==="string"&&typeof r.complete==="boolean")};
/** Trous de la dernière heure, repris de l'écran Exchanges. Une crypto à la fois, lue seulement si le pli est ouvert. */
function Hours(){
  const [asked,pick]=useState("BTC_USDT");
  const read=useHeld(`${API}market/tape/venues?symbol=${asked}`,hourly,5*MINUTE), d=read.doc;
  const name=(v:string)=>VENUE_LABEL[v as keyof typeof VENUE_LABEL]??v, old=!!d&&outdated(read.readAt,serverNow(),5*MINUTE);
  const all=d?.symbols.includes(asked)?d.symbols:[asked,...d?.symbols??[]], holes=d?.rows.filter(r=>!r.complete)??[];
  return <><label>Crypto <select value={asked} onChange={e=>pick(e.target.value)}>{all.map(x=><option key={x} value={x}>{x.replace("_USDT","")}</option>)}</select></label>
    <Trouble of={read} what="Dernière heure"/>{d&&<>
    <p>Heure finissant à {hour(d.until_ms)}. {!d.rows.length?"Aucun exchange lu.":holes.length?`${holes.length} sur ${d.rows.length} avec un trou.`:"Aucun trou."}</p>
    <table><tbody>{d.rows.map(r=><tr key={r.venue}><th scope="row">{name(r.venue)}</th><td data-tone={old?"mut":r.complete?"ok":"warn"}>{old?"Inconnue":r.complete?"Complète":"Incomplète"}</td></tr>)}</tbody></table>
    <p>Incomplète : il manque au moins une partie des transactions de cette heure. La cause n'est pas connue ici. Relue toutes les 5 minutes.</p></>}</>;
}
const LEGEND:[string,Tone,string][]=[["Récente","ok","Dans le délai attendu"],["Retardée","warn","Délai dépassé"],["Interrompue","bad","Arrêt prouvé chez nous"],["Inconnue","mut","Pas assez de preuves pour juger"],["—","mut","Aucune collecte prévue pour cette source"]];

const LEVELS:Record<Level,[string,Tone]>={critical:["Critique","bad"],examine:["À examiner","warn"],decide:["À décider","info"]};
// Adresse interne d'un élément : bloc à ouvrir, puis pli.
const PLACES:Record<string,[string,string?]>={causes:["fresh","causes"],services:["health","services"],history:["health","history"],links:["health","links"],health:["health"]};

export function Accueil(){
  const trials=useTrials();
  const vitals=useHeld(API+"host-vitals",validVitals,MINUTE), hosts=useHeld(API+"hosts",validateHostCapacities,MINUTE);
  const chain=useHeld(API+"chain-health",validateChainHealth,MINUTE), fresh=useHeld(API+"data-freshness",validFreshness,FRESH_MS);
  const [open,setOpen]=useState(()=>new Set(["asks","trials"]));
  const [target,setTarget]=useState<{id:string}|null>(null);
  const root=useRef<HTMLElement>(null);
  const folds:Folds={open,toggle:(id,on)=>setOpen(was=>{if(was.has(id)===on)return was;const next=new Set(was);if(on)next.add(id);else next.delete(id);return next})};
  const now=serverNow();
  const sure=<T,>(r:Held<T>,every:number)=>!outdated(r.readAt,now,every);
  const v=vitals.doc, c=chain.doc, h=hosts.doc, f=fresh.doc;
  const vOk=sure(vitals,MINUTE)&&!!v&&now-v.observed_ms<=15*MINUTE, cOk=sure(chain,MINUTE), hOk=sure(hosts,MINUTE), fOk=sure(fresh,FRESH_MS);
  const rows=summaries(trials.rows);
  const list=asks(vOk?v:null,cOk?c:null,hOk?h:null,fOk?f:null,rows);
  // Une source non lue empêche d'affirmer que tout va bien.
  const unread=[!vOk&&"relevé de la machine",!hOk&&"disques",!cOk&&"chaîne",!fOk&&"fraîcheur",(!trials.known||trials.cause!==null)&&"essais"].filter((x):x is string=>!!x);
  const loading=vitals.loading||chain.loading||fresh.loading||hosts.loading;
  const tally=(["critical","examine","decide"] as Level[]).map(l=>[list.filter(a=>a.level===l).length,{critical:"critique",examine:"à examiner",decide:"à décider"}[l]] as const).filter(x=>x[0]).map(x=>x[0]===1||x[1]!=="critique"?x.join(" "):x[0]+" critiques").join(" · ");
  const go=(a:Ask)=>{
    if(a.go.startsWith("trial:")){setOpen(was=>new Set(was).add("trials"));setTarget({id:a.go.slice(6)});return}
    const [block,fold]=PLACES[a.go]??["health"];
    setOpen(was=>{const next=new Set(was).add(block);if(fold)next.add(fold);return next});
    setTimeout(()=>{const el=root.current?.querySelector<HTMLElement>("#ac-"+(fold??block));el?.scrollIntoView?.({block:"start"});el?.querySelector("summary")?.focus({preventScroll:true})},0);
  };
  const last=v?.points[v.points.length-1], disk=h?.hosts.flatMap(x=>x.snapshot?.filesystems??[]).sort((a,b)=>b.total_bytes-a.total_bytes)[0];
  const mem=h?.hosts.find(x=>x.snapshot)?.snapshot?.memory, free=vOk&&last?last[3]:mem?.available_bytes;
  const down=c?.links.filter(l=>l.status==="DOWN").length??0, slow=c?.links.filter(l=>l.status==="LATE").length??0, dark=c?.links.filter(l=>l.status==="UNKNOWN").length??0;
  const stopped=vOk?v!.services.filter(x=>serviceState(x,true,v!.observed_ms)[1]==="bad").length:0;
  const busy=vOk&&last?.[2]!=null&&last[2]>60;
  const health:[string,Tone]=!cOk&&!vOk?[loading?"Lecture…":"État inconnu","mut"]:stopped||cOk&&down?[[stopped&&s(stopped,"service arrêté","services arrêtés"),cOk&&down&&s(down,"maillon en panne","maillons en panne")].filter(Boolean).join(" · "),"bad"]:
    [[!cOk?"Chaîne inconnue":slow?s(slow,"maillon en retard","maillons en retard"):dark?s(dark,"maillon inconnu","maillons inconnus"):"Chaîne à l'heure",!vOk?"relevé de la machine absent":busy?"processeur saturé":""].filter(Boolean).join(" · "),!cOk||!vOk||slow||dark||busy?"warn":"ok"];
  const active=(f?.anomalies??[]).filter(a=>a.active&&a.scope!=="access"), local=active.filter(a=>a.cause==="LOCAL").length, theirs=active.filter(a=>a.cause==="EXCHANGE").length;
  const freshness:[string,Tone]=!fOk?[fresh.loading?"Lecture…":"Fraîcheur inconnue","mut"]:local?["Interruption · cause locale confirmée","bad"]:theirs?["Problème exchange confirmé","warn"]:active.length?[s(active.length,"anomalie")+" · cause inconnue","warn"]:["Sources récentes","ok"];
  const paper=rows[rows.length-1];
  return <section data-testid="trial-register" className="trial-register accueil" ref={root}>
    <header><h1>Accueil</h1><small>Heures locales</small></header>
    <Fold block id="asks" title="Interventions nécessaires" folds={folds} sum={list.length?tally:unread.length?loading?"Lecture…":"Vérification incomplète":"Rien à vérifier pour le moment"} tone={list.some(a=>a.level==="critical")?"bad":list.length?"warn":unread.length?"mut":"ok"}>{()=><>
      {list.map((a,i)=><button type="button" className="ac-ask" key={i} onClick={()=>go(a)}><span><b data-level={a.level}>{a.title}</b><em data-tone={LEVELS[a.level][1]}>{LEVELS[a.level][0]}</em></span><small>{a.text}</small></button>)}
      {unread.length>0&&!loading&&<p className="ac-trouble">Non vérifié en ce moment : {unread.join(", ")}.</p>}
      <p>Seul Mathieu signe un verdict. Aucun bouton n'agit sur la machine.</p></>}</Fold>
    <Fold block id="health" title="Santé de la machine" folds={folds} sum={health[0]} tone={health[1]}>{()=><div className="ac-two"><div>
      <Trouble of={vitals} what="Relevé de la machine"/>
      {v&&!vOk&&!vitals.cause&&<p className="ac-trouble">Dernier relevé de la machine le {when(v.observed_ms)}. L'état actuel n'est pas connu.</p>}
      <div className="ac-bars">
        <Bar name="Processeur" value={vOk?last?.[1]??null:null} tone={busy?"warn":"ok"}>{vOk&&last?.[1]!=null?n(last[1])+" %":"Inconnu"}</Bar>
        <Bar name="Attente" value={vOk?last?.[2]??null:null} tone={busy?"warn":"ok"}>{vOk&&last?.[2]!=null?n(last[2])+" % du temps":"Inconnue"}</Bar>
        <Bar name="Mémoire" value={mem&&free!==undefined?100*(1-free/mem.total_bytes):null}>{mem&&free!==undefined&&(hOk||vOk)?`${n(free/1e9,1)} Go libres sur ${n(mem.total_bytes/1e9,1)}`:"Inconnue"}</Bar>
        <Bar name="Disque" value={disk?100*disk.used_bytes/disk.total_bytes:null} tone={disk?.usage_alert?"warn":"ok"}>{disk&&hOk?`${n(disk.available_bytes/1e9)} Go libres sur ${n(disk.total_bytes/1e9)}`:"Inconnu"}</Bar></div>
      <dl><dt>Réseau</dt><dd>{vOk&&last?.[4]!=null&&last[5]!=null?`${n(last[4]/1e6,2)} Mo/s reçus · ${n(last[5]/1e6,2)} Mo/s envoyés`:"Inconnu"}</dd>
        <dt>Horloge</dt><dd data-tone={vOk&&v!.clock_synchronized===false?"warn":undefined}>{!vOk||v!.clock_synchronized===null?"Inconnue":v!.clock_synchronized?"Synchronisée":"Non synchronisée"}</dd>
        <dt>Allumée depuis</dt><dd>{(v?.boot_ms??c?.boot_ms)?when((v?.boot_ms??c?.boot_ms)!):"Inconnu"}</dd></dl>
      {vOk&&<p>Moyennes sur 5 minutes, relevé de {hour(v!.observed_ms)}.</p>}</div><div>
      <Fold id="services" title="Services" folds={folds} sum={v?stopped?s(stopped,"arrêté"):vOk?s(v.services.length,"suivi"):"Inconnus":"Non publié"} tone={stopped?"bad":"mut"}>{()=>v?<><table><tbody>{v.services.map(x=>{const [text,tone]=serviceState(x,vOk,v.observed_ms);return <tr key={x.unit}><th scope="row">{SERVICES[x.unit]??x.unit}<small>{x.running&&x.own_bytes!==null?`mémoire propre ${n(x.own_bytes/1e6)} Mo${x.limit_bytes?` sur ${n(x.limit_bytes/1e6)}`:""}`:""}{x.oom_kills?` · ${s(x.oom_kills,"manque")} de mémoire`:""}{x.down_since_ms?` absent depuis le ${when(x.down_since_ms)}`:""}</small></th><td data-tone={tone}>{text}</td></tr>})}</tbody></table>
        <p>Le processeur de chaque service n'est pas publié, pour ne pas révéler un essai en aveugle.</p></>:<p>Non publié sur la machine.</p>}</Fold>
      <Fold id="history" title="Évolution sur 1, 6 et 24 h" folds={folds}>{()=>v?<Chart points={v.points} now={v.observed_ms}/>:<p>Non publié sur la machine.</p>}</Fold>
      <Fold id="links" title="Maillons de la chaîne" folds={folds} sum={c&&cOk?`${c.links.filter(l=>l.status==="OK").length} sur ${c.links.length} à l'heure`:"Inconnus"} tone={!cOk?"mut":down?"bad":slow||dark?"warn":"ok"}>{()=><><Trouble of={chain} what="Santé de la chaîne"/>{c&&<table><tbody>{c.links.map(l=><tr key={l.key}><th scope="row">{l.label}<small>{l.detail}</small></th><td data-tone={cOk?LINK[l.status][1]:"mut"}>{cOk?LINK[l.status][0]:"Inconnu"}{l.observed_at&&<small>{ago(Date.parse(l.observed_at),now)}</small>}</td></tr>)}</tbody></table>}</>}</Fold></div></div>}</Fold>
    <Fold block id="fresh" title="Fraîcheur des données" folds={folds} sum={freshness[0]} tone={freshness[1]}>{()=><><Trouble of={fresh} what="Fraîcheur"/><div className="ac-two"><div>
      {f&&<><Fold id="families" title="Vue générale" folds={folds}>{()=><Families f={f} sure={fOk} now={now}/>}</Fold>
      <Fold id="causes" title="Anomalies et rétablissements" folds={folds} sum={fOk?`${f.anomalies.filter(a=>a.active).length} actives · ${f.anomalies.filter(a=>!a.active).length} rétablies`:"Inconnues"} tone={fOk&&active.length?"warn":"mut"}>{()=><Causes f={f}/>}</Fold>
      <Fold id="venues" title="État des exchanges" folds={folds} sum={s(f.venues.length,"plateforme")}>{()=><Matrix f={f} sure={fOk} now={now}/>}</Fold></>}
      <Fold id="hours" title="Dernière heure sans trou ?" folds={folds} sum="une crypto">{()=><Hours/>}</Fold></div><div>
      <Fold id="f01" title="Transactions OKX (F01)" folds={folds} sum="7 cryptos">{()=><F01/>}</Fold>
      <Fold id="books" title="Carnets en direct" folds={folds} sum="5 cryptos">{()=><Books/>}</Fold>
      <Fold id="legend" title="Que veulent dire les états ?" folds={folds}>{()=><dl className="ac-legend">{LEGEND.map(([a,t,b])=><div key={a}><dt data-tone={t}>{a}</dt><dd>{b}</dd></div>)}</dl>}</Fold></div></div></>}</Fold>
    <Fold block id="trials" title="Suivi des essais et Burn-in" folds={folds} sum={trials.known?s(rows.length,"essai"):"État inconnu"}>{()=><>
      <button type="button" className="ac-ask" onClick={()=>setTarget({id:paper.id})}><span><b>Burn-in {paper.id}</b><em data-tone="warn">Verdict en attente</em></span><small>{paper.state} · sans date de fin. Toucher pour ouvrir la fiche.</small></button>
      <TrialBody trials={trials} target={target}/>
      <Fold id="micro" title="Résultats de MICRO-01B" folds={folds} sum="27 décembre">{()=><Micro/>}</Fold></>}</Fold>
  </section>;
}
