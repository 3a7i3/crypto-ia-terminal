import {useEffect,useRef,useState} from "react";

// SYS-TRIALS-02 L3 : une lecture GET qui garde son dernier résultat valide, avec son heure.
// Une lecture ratée ne dit rien de la machine : le dernier état reste, daté, et la panne est nommée à part.
// Les âges suivent l'heure du serveur (en-tête HTTP Date). Aucune lecture quand la page est cachée.
export type ReadCause="network"|"server"|"invalid";
type Kept={doc:unknown; readAt:number};
const kept=new Map<string,Kept>();
let offset=0;
export function forgetReads(){kept.clear();offset=0}
export const serverNow=()=>Date.now()+offset;

export type Held<T>={doc:T|null; readAt:number|null; cause:ReadCause|null; code:string|null; loading:boolean; now:number};

const TIMEOUT_MS=10_000;
export function useHeld<T>(url:string,valid:(x:unknown)=>x is T,everyMs:number,enabled=true):Held<T>{
  const [trouble,setTrouble]=useState<{cause:ReadCause;code:string|null}|null>(null);
  const [,tick]=useState(0);
  const check=useRef(valid);
  check.current=valid;
  useEffect(()=>{
    if(!enabled)return;
    let run=0, timer:ReturnType<typeof setTimeout>, controller=new AbortController();
    const read=async()=>{
      const mine=++run;
      clearTimeout(timer);controller.abort();
      if(document.visibilityState==="hidden")return;
      controller=new AbortController();
      let next:{cause:ReadCause;code:string|null}|null=null;
      try{
        const res=await fetch(url,{cache:"no-store",signal:AbortSignal.any([controller.signal,AbortSignal.timeout(TIMEOUT_MS)])});
        const text=await res.text();
        if(mine!==run)return;
        const date=Date.parse(res.headers?.get("date")??"");
        if(Number.isFinite(date))offset=date-Date.now();
        let body:unknown;
        try{body=JSON.parse(text)}catch{body=undefined}
        const code=(body as {error_code?:unknown}|undefined)?.error_code;
        if(!res.ok)next={cause:"server",code:typeof code==="string"?code:null};
        // Le serveur web rend la page de l'application (HTML, 200) quand un fichier manque.
        else if(body===undefined&&(res.headers?.get("content-type")??"").includes("text/html"))next={cause:"server",code:"MISSING"};
        else if(!check.current(body))next={cause:"invalid",code:null};
        else kept.set(url,{doc:body,readAt:serverNow()});
      }catch{next={cause:"network",code:null}}
      if(mine!==run)return;
      setTrouble(next);tick(n=>n+1);
      timer=setTimeout(read,everyMs);
    };
    const wake=()=>{void read()};
    window.addEventListener("online",wake);document.addEventListener("visibilitychange",wake);
    void read();
    return ()=>{run=-1;clearTimeout(timer);controller.abort();
      window.removeEventListener("online",wake);document.removeEventListener("visibilitychange",wake)};
  },[url,everyMs,enabled]);
  const last=kept.get(url);
  return {doc:(last?.doc as T|undefined)??null,readAt:last?.readAt??null,cause:trouble?.cause??null,code:trouble?.code??null,
    loading:!last&&!trouble,now:serverNow()};
}
