import {act,cleanup,fireEvent,render,screen,waitFor,within} from "@testing-library/react";
import {afterEach,beforeEach,describe,expect,it,vi} from "vitest";
import {asks,factText,validFreshness,validVitals,type Anomaly,type Freshness,type Vitals} from "../lib/accueil";
import {forgetReads} from "../lib/heldRead";
import {Accueil,Chart} from "../views/Accueil";
import {forgetTrials} from "../views/Trials";

const M=60_000;
const anomaly=(x:Partial<Anomaly>={}):Anomaly=>({subject:"Gate",scope:"tape",cause:"UNKNOWN",active:true,fact:"CLOSED",code:null,at_ms:Date.now()-5*M,assets:[],checked_on:null,...x});
const access=anomaly({subject:"Binance",scope:"access",cause:"EXCHANGE",fact:"HTTP",code:451,at_ms:null,checked_on:"2026-12-27"});
const freshness=(anomalies:Anomaly[]=[access],over:Partial<Freshness>={}):Freshness=>{const t=Date.now();return {schema:"cat.operator.data-freshness/1",served_ms:t,
  tape:{state:"READ",written_ms:t-5000},books:{state:"READ",written_ms:t-1000},depth:"READ",radar_written_ms:t-M,symbols:29,
  late_ms:{trades:60_000,books:120_000,derivatives:300_000,shared:600_000},traders:{read_ms:t-10_000,accounts:400},anomalies,
  venues:[{venue:"OKX",shared:false,contracts:24,trades_ms:t-12_000,orders_ms:t-12_000,derivatives_ms:t-20_000},{venue:"Gate",shared:false,contracts:29,trades_ms:t-90_000,orders_ms:t-12_000,derivatives_ms:t-20_000},
    {venue:"Binance",shared:true,contracts:26,trades_ms:null,orders_ms:null,derivatives_ms:t-40_000}],...over}};
const service=(unit:string,x={})=>({unit,continuous:true,running:true,down_since_ms:null,own_bytes:100e6,total_bytes:500e6,limit_bytes:537e6,oom_kills:0,...x});
const vitals=(over:Partial<Vitals>={},wait=20):Vitals=>{const t=Date.now();return {schema:"cat.host-vitals/1",host:"m",observed_ms:t-M,boot_ms:t-9e8,clock_synchronized:true,served_ms:t,stale:false,
  points:Array.from({length:24},(_,i)=>[t-M-(23-i)*5*M,i===5?null:50,wait,4e9,1.8e6,1.2e5]),services:[service("cat-market-tape"),service("cat-mdl-paper-tick",{continuous:false,running:false,own_bytes:null})],...over}};
const chain=(status="OK")=>({schema:"cat.operator.chain-health/1",observed_at:new Date().toISOString(),boot_ms:1,links:[{key:"pilote_tick",label:"Pilote · tick horaire",status,detail:"dernier passage réussi",observed_at:new Date().toISOString(),age_s:60}],
  stability:{drawdown_pct:null,max_drawdown_pct:null,ticks_24h:null,ticks_7d:null,consecutive_failures:null,last_failure:null}});
const hosts=()=>({schema:"cat.operator.host-capacities/1",stale_after_s:900,disk_alert_ratio:0.8,hosts:[{host:"m",status:"FRESH",age_s:1,snapshot:{schema:"cat.host-capacity/1",host:"m",role:"operator",observed_at:"2027-01-02T03:00:00Z",cpu_count:2,
  memory:{total_bytes:8e9,available_bytes:5e9},disks:[],filesystems:[{mount:"/",fstype:"ext4",total_bytes:2e11,used_bytes:2e10,available_bytes:1.7e11,usage_alert:false}]}}]});
const pilote=()=>({schema:"pilote-state/1",paper_epoch_id:"MDL-PAPER-05",nature:"PAPER",execution_authority:false,capital:{initial:1},equity_curve:[],positions:[],closed_trades:[],pending_orders:[],strategies:{},risk:{},written_ms:Date.now()-20*M});
const trials=(phase="continuous")=>({schema:"cat.trials/1",at:Date.now()-1000,rows:[{id:"HIST-08",title:"Six plateformes",goal:"g",phase,start:null,stop:null,proof:null,evidence:[],next:"Lire le rapport"}]});

let world:Record<string,()=>unknown>, offline:boolean, calls:string[];
const body=(x:unknown,status=200)=>new Response(JSON.stringify(x),{status,headers:{"content-type":"application/json",date:new Date().toUTCString()}});
beforeEach(()=>{
  forgetReads();forgetTrials();offline=false;calls=[];
  world={"data-freshness":()=>freshness(),"host-vitals":()=>vitals(),"chain-health":()=>chain(),"v1/hosts":hosts,"pilote/state":pilote,"experiments/status":()=>trials()};
  vi.stubGlobal("fetch",vi.fn(async(url:string)=>{
    calls.push(url);if(offline)throw new TypeError("offline");
    const key=Object.keys(world).find(k=>url.includes(k));
    return key?body(world[key]()):body({error_code:"DEPTH_UNAVAILABLE"},503);
  }));
});
afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.useRealTimers()});
const head=(id:string)=>document.querySelector(`#ac-${id}>summary>span`)!.textContent!;
const open=(id:string)=>{const d=document.querySelector<HTMLDetailsElement>("#ac-"+id)!;act(()=>{d.open=true;fireEvent(d,new Event("toggle"))});return d};
const ready=async()=>{render(<Accueil/>);await waitFor(()=>expect(head("fresh")).not.toBe("Lecture…"));await screen.findByText("HIST-08")};

describe("quatre blocs",()=>{
  it("dans l'ordre validé, sans rien inventer",async()=>{
    await ready();
    expect(screen.getAllByRole("heading",{level:2}).map(h=>h.textContent)).toEqual(["Interventions nécessaires","Santé de la machine","Fraîcheur des données","Suivi des essais et Burn-in"]);
    expect(head("asks")).toBe("Rien à vérifier pour le moment");expect(head("health")).toBe("Chaîne à l'heure");expect(head("fresh")).toBe("Sources récentes");
    expect(screen.getByText("Verdict en attente")).toBeInTheDocument();expect(screen.queryByText("Réussi")).toBeNull();
  });
  it("ne lit F01 et les carnets que si leur pli est ouvert",async()=>{
    await ready();open("fresh");
    expect(calls.some(u=>/f01|perp-depth/.test(u))).toBe(false);
    open("books");await waitFor(()=>expect(calls.some(u=>u.includes("perp-depth"))).toBe(true));
    expect(await screen.findByText(/redémarre exprès/)).toBeInTheDocument();
  });
  it("aucune route n'est appelée autrement qu'en lecture",async()=>{
    await ready();expect(vi.mocked(fetch).mock.calls.every(([,o])=>!o||!o.method||o.method==="GET")).toBe(true);
  });
});

describe("une panne de lecture ne devient jamais un état normal",()=>{
  it("jamais lu : inconnu, et la vérification est dite incomplète",async()=>{
    offline=true;render(<Accueil/>);
    await waitFor(()=>expect(head("fresh")).toBe("Fraîcheur inconnue"));
    expect(head("health")).toBe("État inconnu");expect(head("asks")).toBe("Vérification incomplète");
    expect(screen.queryByText("Rien à vérifier pour le moment")).toBeNull();
  });
  it("relevé de la machine pas encore installé : le reste continue",async()=>{
    world["host-vitals"]=()=>({});await ready();
    expect(head("health")).toMatch(/Chaîne à l'heure · relevé de la machine absent/);expect(screen.getByText(/Non vérifié en ce moment : relevé de la machine/)).toBeInTheDocument();
  });
  it("garde les dernières valeurs, puis cesse de les dire actuelles",async()=>{
    vi.useFakeTimers({shouldAdvanceTime:true});await ready();open("fresh");open("venues");
    offline=true;await act(async()=>{await vi.advanceTimersByTimeAsync(31_000)});
    expect(screen.getByText(/Fraîcheur : réseau indisponible. Dernières valeurs lues à/)).toBeInTheDocument();
    await act(async()=>{await vi.advanceTimersByTimeAsync(4*M)});
    expect(head("fresh")).toBe("Fraîcheur inconnue");
    const row=within(document.querySelector("#ac-venues table")!).getByText("OKX").closest("tr")!;
    expect(row.textContent).toMatch(/InconnuInconnuInconnu/);
  });
});

describe("causes",()=>{
  it("un arrêt local est critique et mène à sa preuve",async()=>{
    world["data-freshness"]=()=>freshness([anomaly({subject:null,cause:"LOCAL",fact:"STOPPED"}),anomaly({subject:"cat-market-tape",scope:"service",cause:"LOCAL",fact:"SERVICE_DOWN"})],{tape:{state:"STOPPED",written_ms:Date.now()-9*M}});
    await ready();
    expect(head("asks")).toBe("1 critique");expect(head("fresh")).toMatch(/cause locale confirmée/);
    fireEvent.click(screen.getByRole("button",{name:/Transactions et dérivés/}));
    await waitFor(()=>expect(document.querySelector<HTMLDetailsElement>("#ac-causes")?.open).toBe(true));
    expect(screen.getAllByText("Problème local confirmé").length).toBe(2);
  });
  it("une cause inconnue reste dans Fraîcheur, sans alerte ni accusation",async()=>{
    world["data-freshness"]=()=>freshness([anomaly(),anomaly({active:false,fact:"REFUSED"}),access]);await ready();
    expect(head("asks")).toBe("Rien à vérifier pour le moment");expect(head("fresh")).toBe("1 anomalie · cause inconnue");
    open("fresh");const box=open("causes");
    expect(box.textContent).toContain("Rien ne dit de quel côté");expect(box.textContent).toContain("lectures reprises");
    expect(box.textContent).toContain("Vérifié le 27/12/2026");expect(box.textContent).toContain("Ce n'est pas une panne");
  });
  it("les textes HTTP suivent la cause prouvée par le serveur",()=>{
    expect(factText(anomaly({fact:"HTTP",code:503,cause:"EXCHANGE"}))).toMatch(/répond qu'il est en panne/);
    expect(factText(anomaly({fact:"HTTP",code:503}))).toMatch(/n'est pas prouvée/);
    expect(factText(anomaly({fact:"NOUVEAU"}))).toBe("Erreur sans motif reconnu.");
  });
  it("montre le retard de la bonne source et le tiret d'une source non collectée",async()=>{
    await ready();open("fresh");open("venues");
    const t=within(document.querySelector("#ac-venues table")!);
    const tones=(name:string)=>[...t.getByText(name).closest("tr")!.querySelectorAll("td")].map(x=>x.dataset.tone);
    expect(tones("Gate")).toEqual(["warn","ok","ok"]);expect(t.getByText("Binance").closest("tr")!.textContent).toMatch(/——/);
  });
});

describe("Market Pulse dans la fraîcheur",()=>{
  const row=()=>screen.getByRole("rowheader",{name:/^Market Pulse/}).closest("tr")!;
  const basket=(faults:(string|null)[])=>({late_ms:240_000,sources:faults.map((fault,i)=>({asset:"A"+i,venue:"OKX",read_ms:Date.now(),fault}))});
  it.each([
    [[null,null,null],"Récente","Cryptos récentes : 3 sur 3"],[["LATE",null,null],"Retardée","Cryptos récentes : 2 sur 3"],
    [["SOURCE_CHANGED","LATE",null],"Incomplète","Cryptos récentes : 1 sur 3"],
  ] as [(string|null)[],string,string][])("%j : %s",async(faults,state,note)=>{
    world["data-freshness"]=()=>freshness([],{pulse:basket(faults)});await ready();open("fresh");open("families");
    expect(row()).toHaveTextContent(state);expect(row()).toHaveTextContent(note);expect(calls.some(u=>u.includes("market/pulse"))).toBe(false);
  });
  it.each([[undefined],[null]])("une API sans ce champ (%s) reste lisible et ne dit rien de faux",async pulse=>{
    world["data-freshness"]=()=>freshness([],{pulse});await ready();open("fresh");open("families");
    expect(row()).toHaveTextContent("Inconnu");expect(row()).toHaveTextContent("Lecture non publiée");expect(head("fresh")).toBe("Sources récentes");
  });
  it("refuse un champ mal formé",()=>expect(validFreshness({...freshness(),pulse:{late_ms:1,sources:[]}})).toBe(false));
});

describe("dernière heure, reprise d'Exchanges",()=>{
  const doc=(symbol:string,holes:string[])=>({symbol,symbols:["BTC_USDT","ETH_USDT"],until_ms:Date.now(),rows:["OKX","GATE"].map(venue=>({venue,complete:!holes.includes(venue)}))});
  it("n'est lue que si le pli est ouvert, puis suit la crypto choisie",async()=>{
    world["tape/venues"]=()=>doc(calls[calls.length-1].includes("ETH")?"ETH_USDT":"BTC_USDT",calls[calls.length-1].includes("ETH")?["OKX"]:[]);
    await ready();open("fresh");expect(calls.some(u=>u.includes("tape/venues"))).toBe(false);
    const box=open("hours");await waitFor(()=>expect(box).toHaveTextContent("Aucun trou."));
    fireEvent.change(box.querySelector("select")!,{target:{value:"ETH_USDT"}});
    await waitFor(()=>expect(box).toHaveTextContent("1 sur 2 avec un trou."));expect(box).toHaveTextContent("OKXIncomplète");expect(box).toHaveTextContent("GateComplète");
  });
  it("une lecture impossible ne dit pas que l'heure est complète",async()=>{
    await ready();open("fresh");const box=open("hours");await waitFor(()=>expect(box).toHaveTextContent("Cela ne prouve aucun arrêt."));expect(box).not.toHaveTextContent("Complète");
  });
});

describe("interventions",()=>{
  const kinds=(v:Vitals|null,t:Parameters<typeof asks>[4]=[])=>asks(v,null,null,null,t).map(a=>a.level+":"+a.title);
  it("mémoire propre, pas le cache",()=>{
    expect(kinds(vitals({services:[service("cat-trials",{total_bytes:537e6})]}))).toEqual([]);
    expect(kinds(vitals({services:[service("cat-trials",{own_bytes:484e6})]}))).toEqual(["critical:Suivi des essais : mémoire presque pleine"]);
  });
  it("processeur : une heure entière, sans trou",()=>{
    expect(kinds(vitals({},91))).toEqual(["examine:Processeur saturé"]);
    const v=vitals({},91);v.points[v.points.length-3][2]=null;expect(kinds(v)).toEqual([]);
  });
  it("relevé périmé : aucune alerte tirée de vieilles valeurs",()=>expect(kinds(vitals({stale:true},91))).toEqual([]));
  it("essai à examiner : ouvre sa fiche",async()=>{
    world["experiments/status"]=()=>trials("review");await ready();
    expect(head("asks")).toBe("1 à examiner");
    fireEvent.change(screen.getByRole("combobox",{name:"Essais affichés"}),{target:{value:"1"}});
    expect(document.querySelector('[data-id="HIST-08"]')).toBeNull();
    fireEvent.click(screen.getByRole("button",{name:/Six plateformes/}));
    await waitFor(()=>expect(document.querySelector<HTMLDetailsElement>('[data-id="HIST-08"]')?.open).toBe(true));
  });
});

it("le graphique coupe le trait quand un relevé manque",()=>{
  const v=vitals();const {container}=render(<Chart points={v.points} now={v.observed_ms}/>);
  expect(container.querySelector(".ac-line")!.getAttribute("d")!.match(/M/g)).toHaveLength(2);
  fireEvent.click(screen.getByRole("button",{name:"1 h"}));expect(screen.getByText(/sur 13 relevés/)).toBeInTheDocument();
});
it("refuse un contrat abîmé",()=>{
  expect(validFreshness(freshness())).toBe(true);expect(validVitals(vitals())).toBe(true);
  expect(validFreshness({...freshness(),anomalies:[{...access,cause:"FAUTE"}]})).toBe(false);
  expect(validVitals({...vitals(),points:[[1,101,0,1,0,0]]})).toBe(false);expect(validVitals(null)).toBe(false);
});
