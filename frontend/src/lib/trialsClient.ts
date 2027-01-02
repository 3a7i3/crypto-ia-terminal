// SYS-TRIALS-02 L1 : lecture du relevé des essais (GET, lecture seule).
// Une lecture ratée porte sa cause et ne dit jamais rien de l'état d'un essai.
// L'âge se mesure avec l'heure du serveur (en-tête HTTP Date), jamais avec celle du téléphone.
import type {Snapshot} from "../views/Trials";

export const TRIALS_ENDPOINT="/experiments/status.json";
export const TRIALS_MAX_AGE_MS=120_000;
const AHEAD_MS=30_000, TIMEOUT_MS=10_000;

export type Cause="network"|"server"|"absent"|"invalid"|"ahead"|"stale"|"undated";
/** cause null : relevé frais. snap n'est présent que si son contenu respecte le contrat. */
export type TrialsRead={cause:Cause|null; snap:Snapshot|null; server:number|null};

export const clockOffset=(server:number)=>server-Date.now();
export function absence(ms:number):string{
  const s=Math.max(0,Math.round(ms/1000));
  return s<60?s+" s":s<3600?Math.floor(s/60)+" min":s<86400?Math.floor(s/3600)+" h "+String(Math.floor(s%3600/60)).padStart(2,"0"):Math.floor(s/86400)+" j";
}

export async function readTrials(valid:(x:Snapshot)=>boolean, signal:AbortSignal):Promise<TrialsRead>{
  let res:Response, text:string;
  try{
    res=await fetch(TRIALS_ENDPOINT,{cache:"no-store",signal:AbortSignal.any([signal,AbortSignal.timeout(TIMEOUT_MS)])});
    text=await res.text();
  }catch{return {cause:"network",snap:null,server:null}}
  const date=Date.parse(res.headers.get("date")??""), server=Number.isFinite(date)?date:null;
  const fail=(cause:Cause):TrialsRead=>({cause,snap:null,server});
  // Le serveur web rend la page de l'application (HTML, 200) quand le fichier manque.
  if(res.status===404||res.ok&&(res.headers.get("content-type")??"").includes("text/html"))return fail("absent");
  if(!res.ok)return fail("server");
  let snap:Snapshot;
  try{snap=JSON.parse(text) as Snapshot;if(!valid(snap))return fail("invalid")}catch{return fail("invalid")}
  if(server===null)return {cause:"undated",snap,server};
  if(snap.at>server+AHEAD_MS)return fail("ahead");
  return {cause:server-snap.at>TRIALS_MAX_AGE_MS?"stale":null,snap,server};
}
