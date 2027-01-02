// SYS-TRIALS-02 L3 : contrats lus par l'Accueil et règles d'affichage. Aucune cause n'est décidée ici :
// le serveur la prouve (data_freshness_reader.py) et l'écran la nomme.
import type {ChainHealth} from "./chainHealth";
import type {HostCapacities} from "./hostCapacity";

export type Cause="EXCHANGE"|"LOCAL"|"UNKNOWN"|"OFF";
export type Anomaly={subject:string|null; scope:string; cause:Cause; active:boolean; fact:string; code:number|null;
  at_ms:number|null; assets:string[]; checked_on:string|null};
export type Venue={venue:string; shared:boolean; contracts:number; trades_ms:number|null; orders_ms:number|null; derivatives_ms:number|null};
type FileState={state:"READ"|"STOPPED"|"MISSING"|"UNREADABLE"|"NOT_CONFIGURED"; written_ms:number|null};
export type Freshness={schema:string; served_ms:number; tape:FileState; books:FileState; depth:string; radar_written_ms:number|null;
  late_ms:{trades:number;books:number;derivatives:number;shared:number}; symbols:number|null; venues:Venue[];
  traders:{read_ms:number|null;accounts:number|null}|null;
  /** Absent : API plus ancienne. Nul : dossier des bougies non configuré. */
  pulse?:{late_ms:number;sources:{asset:string;venue:string;read_ms:number|null;fault:string|null}[]}|null; anomalies:Anomaly[]};
export type Point=[number,number|null,number|null,number,number|null,number|null];
export type Service={unit:string; continuous:boolean; running:boolean; down_since_ms:number|null;
  own_bytes:number|null; total_bytes:number|null; limit_bytes:number|null; oom_kills:number|null};
export type Vitals={schema:string; host:string; observed_ms:number; boot_ms:number; clock_synchronized:boolean|null;
  points:Point[]; services:Service[]; served_ms:number; stale:boolean};

const obj=(x:unknown):x is Record<string,unknown>=>typeof x==="object"&&x!==null&&!Array.isArray(x);
const int=(x:unknown)=>Number.isSafeInteger(x)&&Number(x)>=0;
const some=(x:unknown)=>x===null||int(x);
const pct=(x:unknown)=>x===null||typeof x==="number"&&x>=0&&x<=100;
const file=(x:unknown)=>obj(x)&&["READ","STOPPED","MISSING","UNREADABLE","NOT_CONFIGURED"].includes(x.state as string)&&some(x.written_ms);

export function validFreshness(x:unknown):x is Freshness{
  return obj(x)&&x.schema==="cat.operator.data-freshness/1"&&int(x.served_ms)&&file(x.tape)&&file(x.books)&&typeof x.depth==="string"&&
    some(x.radar_written_ms)&&some(x.symbols)&&obj(x.late_ms)&&["trades","books","derivatives","shared"].every(k=>int((x.late_ms as Record<string,unknown>)[k]))&&
    Array.isArray(x.venues)&&x.venues.every(v=>obj(v)&&typeof v.venue==="string"&&typeof v.shared==="boolean"&&int(v.contracts)&&some(v.trades_ms)&&some(v.orders_ms)&&some(v.derivatives_ms))&&
    (x.traders===null||obj(x.traders)&&some(x.traders.read_ms)&&some(x.traders.accounts))&&
    (x.pulse===undefined||x.pulse===null||obj(x.pulse)&&int(x.pulse.late_ms)&&Array.isArray(x.pulse.sources)&&x.pulse.sources.length>0&&x.pulse.sources.every(p=>obj(p)&&typeof p.asset==="string"&&typeof p.venue==="string"&&some(p.read_ms)&&(p.fault===null||typeof p.fault==="string")))&&
    Array.isArray(x.anomalies)&&x.anomalies.every(a=>obj(a)&&(a.subject===null||typeof a.subject==="string")&&typeof a.scope==="string"&&
      ["EXCHANGE","LOCAL","UNKNOWN","OFF"].includes(a.cause as string)&&typeof a.active==="boolean"&&typeof a.fact==="string"&&some(a.code)&&some(a.at_ms)&&
      Array.isArray(a.assets)&&a.assets.every(s=>typeof s==="string")&&(a.checked_on===null||typeof a.checked_on==="string"));
}
export function validVitals(x:unknown):x is Vitals{
  return obj(x)&&x.schema==="cat.host-vitals/1"&&typeof x.host==="string"&&int(x.observed_ms)&&int(x.boot_ms)&&int(x.served_ms)&&typeof x.stale==="boolean"&&
    (x.clock_synchronized===null||typeof x.clock_synchronized==="boolean")&&
    Array.isArray(x.points)&&x.points.length>0&&x.points.length<=289&&x.points.every(p=>Array.isArray(p)&&p.length===6&&int(p[0])&&pct(p[1])&&pct(p[2])&&int(p[3])&&some(p[4])&&some(p[5]))&&
    Array.isArray(x.services)&&x.services.every(s=>obj(s)&&typeof s.unit==="string"&&typeof s.continuous==="boolean"&&typeof s.running==="boolean"&&
      some(s.down_since_ms)&&some(s.own_bytes)&&some(s.total_bytes)&&some(s.limit_bytes)&&some(s.oom_kills));
}

export const CAUSES:Record<Cause,[string,string]>={EXCHANGE:["Problème exchange confirmé","bad"],LOCAL:["Problème local confirmé","bad"],
  UNKNOWN:["Cause inconnue","mut"],OFF:["Collecte volontairement inactive","info"]};
export const SERVICES:Record<string,string>={"cat-market-tape":"Transactions et dérivés","cat-market-books":"Carnets enregistrés",
  "cat-meo-perp-depth":"Carnets en direct","cat-meo-btc":"MEO, tranches BTC","cat-meo-live":"MEO, ruban BTC","cat-meo-observatory":"Observatoire MEO",
  "cat-f01":"Qualité des transactions (F01)","cat-trials":"Suivi des essais","crypto-operator-api":"API","crypto-operator-web":"Interface",
  "cat-market-radar":"Radar","cat-mdl-paper-tick":"Pilote PAPER","cat-mdl-factory":"Laboratoire, calcul de nuit"};
const WHOLE:Record<string,string>={tape:"Transactions et dérivés",books:"Carnets enregistrés",depth:"Carnets en direct",pulse:"Market Pulse"};
const SCOPES:Record<string,string>={tape:"transactions, carnets ou dérivés",books:"carnets enregistrés",depth:"carnets en direct",
  shared:"dérivés par Coinalyze",traders:"traders",access:"lecture directe"};
export const subject=(a:Anomaly)=>a.scope==="service"?SERVICES[a.subject??""]??a.subject??"Service":a.subject===null?WHOLE[a.scope]??a.scope:`${a.subject} · ${SCOPES[a.scope]??a.scope}`;

const FACTS:Record<string,string>={
  STOPPED:"Notre programme n'écrit plus son état.",MISSING:"Le fichier d'état de notre programme est absent.",
  SERVICE_DOWN:"Le système constate que ce service est arrêté.",DISK_FULL:"Disque presque plein : écriture suspendue.",DISK_ERROR:"Erreur du disque pendant le rangement des carnets.",
  STATE_UNREADABLE:"Le fichier d'état est illisible. Un arrêt n'est pas prouvé.",
  DEPTH_UNREADABLE:"Aucune lecture valide des carnets en direct. Notre programme redémarre exprès toutes les 6 heures, pendant environ 20 secondes.",
  MAINTENANCE:"L'exchange annonce une maintenance.",REFUSED:"Réponse refusée, sans motif enregistré.",BOOK:"Carnet incohérent reçu, puis rejeté.",
  SOURCE_CHANGED:"Le Radar lit cette crypto sur un autre exchange que celui du panier. Ses bougies sont incomplètes.",
  SILENT:"Aucune lecture récente, sans erreur enregistrée.",CLOSED:"Connexion fermée. Rien ne dit de quel côté.",TIMEOUT:"Délai de réponse dépassé.",
  UNREADABLE:"Réponse reçue mais illisible pour notre programme.",NETWORK:"Connexion impossible.",OTHER:"Erreur sans motif reconnu."};
export function factText(a:Anomaly):string{
  let text=FACTS[a.fact]??FACTS.OTHER;
  if(a.fact==="HTTP"){
    const c=a.code??0;
    text=a.scope==="access"?`Il refuse le pays de notre serveur (réponse ${c}). Ce n'est pas une panne.`:
      a.cause!=="EXCHANGE"?`Réponse ${c} reçue. La cause n'est pas prouvée.`:
      c>=500?`L'exchange répond qu'il est en panne (réponse ${c}).`:`L'exchange refuse l'accès (réponse ${c}).`;
  }
  return text+(a.assets.length?` Cryptos touchées : ${a.assets.join(", ")}.`:"");
}

/** Une lecture qui échoue depuis plus de trois périodes ne permet plus d'affirmer un état actuel. */
export const outdated=(readAt:number|null,now:number,everyMs:number)=>readAt===null||now-readAt>3*everyMs+15_000;

export type Level="critical"|"examine"|"decide";
export type Ask={level:Level; title:string; text:string; go:string};
const MB=(x:number)=>Math.round(x/1e6).toLocaleString("fr-FR");
export const OWN_LIMIT=0.9, WAIT_PCT=60, WAIT_POINTS=12;

export function asks(vitals:Vitals|null,chain:ChainHealth|null,hosts:HostCapacities|null,fresh:Freshness|null,
  trials:{id:string;title:string;state:string;next:string}[]):Ask[]{
  const out:Ask[]=[];
  for(const a of fresh?.anomalies??[])if(a.active&&a.scope!=="access"){
    // Service arrêté et fichier d'état muet : deux preuves du même arrêt, une seule ligne.
    if(a.cause==="LOCAL"&&!out.some(x=>x.title===subject(a)))out.push({level:"critical",title:subject(a),text:"Problème local confirmé. "+factText(a),go:"causes"});
    if(a.cause==="EXCHANGE")out.push({level:"examine",title:subject(a),text:"Problème exchange confirmé. "+factText(a),go:"causes"});
  }
  if(vitals&&!vitals.stale){
    for(const s of vitals.services){
      const name=SERVICES[s.unit]??s.unit;
      if(s.own_bytes!==null&&s.limit_bytes&&s.own_bytes>=OWN_LIMIT*s.limit_bytes)out.push({level:"critical",title:name+" : mémoire presque pleine",text:`Mémoire propre : ${MB(s.own_bytes)} Mo sur ${MB(s.limit_bytes)}.`,go:"services"});
      if(s.oom_kills)out.push({level:"critical",title:name+" : manque de mémoire",text:`${s.oom_kills} arrêt${s.oom_kills>1?"s":""} par manque de mémoire depuis le démarrage du service.`,go:"services"});
    }
    const last=vitals.points.slice(-WAIT_POINTS);
    if(last.length===WAIT_POINTS&&last.every(p=>p[2]!==null&&p[2]>WAIT_PCT))out.push({level:"examine",title:"Processeur saturé",text:`Des tâches attendent plus de ${WAIT_PCT} % du temps depuis une heure.`,go:"history"});
    if(vitals.clock_synchronized===false)out.push({level:"examine",title:"Horloge de la machine non synchronisée",text:"Les âges affichés peuvent être faux.",go:"health"});
  }
  for(const l of chain?.links??[])if(l.status==="DOWN")out.push({level:"critical",title:l.label,text:l.detail,go:"links"});
  for(const h of hosts?.hosts??[])for(const f of h.snapshot?.filesystems??[])if(f.usage_alert)out.push({level:"examine",title:"Disque bientôt plein",text:`${f.mount} est occupé à 80 % ou plus.`,go:"health"});
  for(const t of trials)if(["À examiner","Interrompu"].includes(t.state))out.push({level:t.state==="Interrompu"?"decide":"examine",title:t.title,text:t.next,go:"trial:"+t.id});
  const rank={critical:0,examine:1,decide:2};
  return out.sort((a,b)=>rank[a.level]-rank[b.level]);
}
