import {render,screen,cleanup,fireEvent,act,waitFor} from "@testing-library/react";
import {it, expect, vi, afterEach, beforeEach, describe} from "vitest";
import * as view from "../views/Trials";
const {Trials,TrialList,valid}=view;
const now=Date.now(), M=60000, H=60*M;
const item={id:"HIST-08",title:"Transactions",phase:"review" as const,start:now-60000,stop:now,proof:now,goal:"Concordance",evidence:["Deux lacunes"],next:"Lire le rapport"};
const live={...item,id:"HIST-07",title:"Observateur OKX",phase:"continuous" as const,stop:null};
const pilote=(written:number)=>({schema:"pilote-state/1",paper_epoch_id:"MDL-PAPER-05",nature:"PAPER",execution_authority:false,
  capital:{initial:10000},equity_curve:[],positions:[],closed_trades:[],pending_orders:[],strategies:{},risk:{},written_ms:written});

// Une machine simulée : son horloge, son fichier d'essais et son pilote. Rien ne vient du téléphone.
type World={offline:boolean; serverSkew:number; date:boolean; trials:()=>Response; pilote:()=>Response};
let w:World;
const headers=(type:string)=>({"content-type":type,...(w.date?{date:new Date(Date.now()+w.serverSkew).toUTCString()}:{})});
const json=(x:unknown,status=200)=>new Response(JSON.stringify(x),{status,headers:headers("application/json")});
const publish=(age=0,rows:unknown[]=[item,live])=>()=>json({schema:"cat.trials/1",at:Date.now()+w.serverSkew-age,rows:rows.map(r=>({...r as object,proof:now+w.serverSkew-20*M,start:now+w.serverSkew-H,stop:(r as {stop:unknown}).stop&&now+w.serverSkew}))});
beforeEach(()=>{
  (view as {forgetTrials?:()=>void}).forgetTrials?.();
  w={offline:false,serverSkew:0,date:true,trials:publish(),pilote:()=>json(pilote(Date.now()+w.serverSkew-20*60000))};
  vi.stubGlobal("fetch",vi.fn(async(url:string)=>{
    if(w.offline)throw new TypeError("Failed to fetch");
    return url.startsWith("/experiments/")?w.trials():url.endsWith("/pilote/state")?w.pilote():json({error_code:"BURN_IN_STATUS_MISSING"},503);
  }));
});
afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.restoreAllMocks()});
const state=(id:string)=>screen.getByText(id).parentElement!.querySelector("strong")!.textContent;
const banner=()=>screen.getByRole("status").textContent!;
const back=()=>act(async()=>{window.dispatchEvent(new Event("online"))});
const loaded=async()=>{render(<Trials/>);await screen.findByText("HIST-07")};
/** État après une lecture ratée qui suit une lecture réussie. */
const thenFail=async(change:()=>void)=>{
  vi.useFakeTimers({shouldAdvanceTime:true});
  try{await loaded();change();await act(async()=>{await vi.advanceTimersByTimeAsync(31000)})}finally{vi.useRealTimers()}
};

it("separates elapsed time from verdict",()=>{
  render(<TrialList rows={[item]} at={now}/>);
  expect(screen.getByText("100 %")).toBeInTheDocument();
  expect(screen.getByText("À examiner")).toBeInTheDocument();
  expect(screen.queryByText("Réussi")).toBeNull();
  // Un seul choix des essais : une liste déroulante, plus quatre boutons.
  expect(screen.queryByRole("button",{name:"En cours"})).toBeNull();
  fireEvent.change(screen.getByRole("combobox",{name:"Essais affichés"}),{target:{value:"1"}});
  expect(screen.queryByText("Transactions")).toBeNull();
  expect(screen.getByRole("option",{name:"À vérifier (1)"})).toBeInTheDocument();
});
it("freezes stopped tests at the last proof",()=>{
  render(<TrialList rows={[{...item,phase:"stale",proof:now-30000}]} at={now}/>);
  expect(screen.getByText("50 %")).toBeInTheDocument();
});
it("rejects duplicated trials",()=>expect(valid({schema:"cat.trials/1",at:now,rows:[item,item]})).toBe(false));

describe("une lecture ratée ne dit rien des essais",()=>{
  const kept=()=>{expect(state("HIST-08")).toBe("À examiner");expect(state("HIST-07")).toBe("Suivi continu");expect(banner()).toMatch(/Derniers états connus, relevé du \d/)};
  it("hors ligne",async()=>{await thenFail(()=>{w.offline=true});kept();expect(banner()).toMatch(/^Réseau indisponible/)});
  it("erreur du serveur",async()=>{await thenFail(()=>{w.trials=()=>json({},502)});kept();expect(banner()).toMatch(/répondu par une erreur/)});
  it("fichier absent : la page HTML de l'application est rendue en 200",async()=>{
    await thenFail(()=>{w.trials=()=>new Response("<!doctype html>",{headers:headers("text/html; charset=utf-8")})});kept();expect(banner()).toMatch(/absent sur la machine/)});
  it.each([["JSON coupé",()=>new Response('{"schema":',{headers:headers("application/json")})],
    ["contrat non respecté",()=>json({schema:"cat.trials/1",at:Date.now(),rows:[item,item]})],
    ["contenu vide",()=>json(null)]])("fichier invalide : %s",async(_,bad)=>{await thenFail(()=>{w.trials=bad});kept();expect(banner()).toMatch(/illisible ou incorrect/)});
  it("relevé périmé",async()=>{await thenFail(()=>{w.trials=publish(150000)});kept();expect(banner()).toMatch(/^Relevé périmé/)});
  it("relevé daté dans le futur",async()=>{await thenFail(()=>{w.trials=publish(-60000,[{...item,title:"Futur"}])});kept();expect(banner()).toMatch(/futur/);expect(screen.queryByText("Futur")).toBeNull()});
  it("un relevé périmé plus ancien ne remplace pas le dernier état",async()=>{
    await thenFail(()=>{w.trials=publish(10*60000,[{...live,phase:"waiting"}])});kept()});
});
it("relit dès le retour du réseau",async()=>{
  await thenFail(()=>{w.offline=true});
  w.offline=false;await back();
  await waitFor(()=>expect(banner()).toMatch(/Heure locale/),{timeout:1000});
  expect(state("HIST-07")).toBe("Suivi continu");
});
it("garde les derniers états en changeant de page",async()=>{
  await loaded();cleanup();w.offline=true;render(<Trials/>);
  await waitFor(()=>expect(banner()).toMatch(/Réseau indisponible/));
  expect(state("HIST-07")).toBe("Suivi continu");
});
it("n'invente aucun état quand la première lecture échoue",async()=>{
  w.offline=true;render(<Trials/>);
  await waitFor(()=>expect(banner()).toMatch(/Aucun état connu/));
  expect(screen.queryByText("HIST-07")).toBeNull();
  expect(state("PAPER")).toBe("Inconnu");
});
it("montre un relevé périmé dès l'ouverture, avec son heure",async()=>{
  w.trials=publish(150000);await loaded();
  expect(banner()).toMatch(/périmé.*\(il y a 2 min\)/);
  expect(state("HIST-07")).toBe("Suivi continu");
});
describe("heure du serveur",()=>{
  it.each([["en retard de 45 s",45000],["en avance de 130 s",-130000],["en avance de deux heures",-2*H]])("téléphone %s : relevé accepté",async(_,skew)=>{
    w.serverSkew=skew;await loaded();
    expect(banner()).toMatch(/Heure locale/);expect(state("PAPER · MDL-PAPER-05")).toBe("En cours");
    expect(screen.getByText(/Horloge du téléphone décalée/)).toBeInTheDocument();
  });
  it("un téléphone en retard ne rajeunit pas un relevé périmé",async()=>{
    w.serverSkew=150000;w.trials=publish(150000);await loaded();expect(banner()).toMatch(/périmé/);
  });
  it("sans heure du serveur, l'âge est dit non vérifié",async()=>{
    w.date=false;await loaded();expect(banner()).toMatch(/Heure du serveur inconnue/);expect(state("PAPER · MDL-PAPER-05")).toBe("Inconnu");
  });
});
describe("verdict humain",()=>{
  const due=Date.UTC(2027,0,4);
  it("J+8 avant l'échéance : en attente",()=>{
    render(<TrialList rows={[{...item,id:"J+8",phase:"waiting",start:null,stop:null,proof:null}]} at={due-1}/>);expect(state("J+8")).toBe("En attente")});
  it.each(["passed","failed"] as const)("J+8 après l'échéance, contrôle automatique %s : à examiner",phase=>{
    render(<TrialList rows={[{...item,id:"J+8",phase,start:null,stop:null,proof:due}]} at={due+1}/>);
    expect(state("J+8")).toBe("À examiner");expect(screen.getByText(/Aucun verdict humain enregistré/)).toBeInTheDocument();
    expect(screen.getByRole("option",{name:"À vérifier (1)"})).toBeInTheDocument();
  });
});
it("« Interrompu » demande la preuve que le service est arrêté",()=>{
  const r={...item,phase:"stale" as const,proof:now-30000};
  render(<TrialList rows={[{...r,id:"A"},{...r,id:"B",service:"inactive"},{...r,id:"C",service:"active"}]} at={now}/>);
  expect([state("A"),state("B"),state("C")]).toEqual(["Sans preuve récente","Interrompu","Sans preuve récente"]);
});
describe("PAPER",()=>{
  it("présent : en cours, lu dans pilote/state",async()=>{await loaded();
    expect(state("PAPER · MDL-PAPER-05")).toBe("En cours");expect(screen.getByText(/0 positions ouvertes · 0 ordres/)).toBeInTheDocument()});
  it("absent : inconnu, cause dite",async()=>{w.pilote=()=>json({error_code:"PILOTE_STATE_UNAVAILABLE"},503);await loaded();
    expect(await screen.findByText(/absent ou illisible sur la machine/)).toBeInTheDocument();expect(state("PAPER")).toBe("Inconnu")});
  it("arrêté : sans preuve récente, sans affirmer l'arrêt",async()=>{w.pilote=()=>json(pilote(Date.now()-3*H-M));await loaded();
    expect(await screen.findByText(/Aucun passage enregistré depuis 3 h 0[01]/)).toBeInTheDocument();expect(state("PAPER · MDL-PAPER-05")).toBe("Sans preuve récente")});
  it("garde son dernier état hors ligne",async()=>{await thenFail(()=>{w.offline=true});
    await back();await waitFor(()=>expect(screen.getByText(/Pilote non joint/)).toBeInTheDocument());
    expect(state("PAPER · MDL-PAPER-05")).toBe("En cours");expect(screen.getByText(/Dernier état connu, lu le/)).toBeInTheDocument()});
  it.each([["réseau coupé",()=>{w.offline=true}],["état du pilote illisible, essais lisibles",()=>{w.pilote=()=>json({error_code:"PILOTE_STATE_UNAVAILABLE"},503)}]])(
    "actif puis illisible durablement (%s) : au-delà de 75 minutes, plus jamais « En cours »",async(_,cut)=>{
    vi.useFakeTimers({shouldAdvanceTime:true});
    try{
      await loaded();const id="PAPER · MDL-PAPER-05", at=screen.getByText(id).closest("details")!.textContent!.match(/Dernière preuve · (.*?)Étape/)![1];
      expect(state(id)).toBe("En cours");cut();
      // Dernier passage il y a 20 min à la lecture : la limite tombe 55 min plus tard.
      await act(async()=>{await vi.advanceTimersByTimeAsync(53*M)});expect(state(id)).toBe("En cours");
      await act(async()=>{await vi.advanceTimersByTimeAsync(4*M)});expect(state(id)).toBe("Sans preuve récente");
      await act(async()=>{await vi.advanceTimersByTimeAsync(6*H)});expect(state(id)).toBe("Sans preuve récente");
      const card=screen.getByText(id).closest("details")!.textContent!;
      expect(card).toContain("Dernière preuve · "+at);expect(card).toMatch(/Dernier état connu, lu le \d/);
      expect(card).toMatch(/Activité actuelle non vérifiée/);expect(card).not.toMatch(/Aucun passage enregistré/);
      w.offline=false;w.pilote=()=>json(pilote(Date.now()-M));await back();
      expect(state(id)).toBe("En cours");
    }finally{vi.useRealTimers()}
  },20000);
  it("au réveil du téléphone, n'affiche pas « En cours » pendant la relecture",async()=>{
    await loaded();const id="PAPER · MDL-PAPER-05", later=Date.now()+2*H;
    vi.stubGlobal("fetch",vi.fn(()=>new Promise(()=>{})));vi.spyOn(Date,"now").mockReturnValue(later);
    await back();expect(state(id)).toBe("Sans preuve récente");
  });
});
