// V04-FINAL F07 : aucune cotation périmée affichée comme courante, sans faire confiance à l'horloge du téléphone.
import {act,cleanup,fireEvent,render,screen} from "@testing-library/react";
import {afterEach,beforeEach,expect,it,vi} from "vitest";
import {AssetMarket} from "../views/AssetMarket";
import {currentAge,reasonLabel} from "../lib/depthAge";
vi.mock("../views/MeoIndicators",()=>({MeoIndicators:()=>null}));

const SERVER=1_797_000_000_000;
let perf=0, wall=SERVER;
beforeEach(()=>{
 perf=1000; wall=SERVER;
 vi.useFakeTimers({toFake:["setTimeout","clearTimeout","setInterval","clearInterval"]});
 vi.spyOn(performance,"now").mockImplementation(()=>perf);
 vi.spyOn(Date,"now").mockImplementation(()=>wall);
});
afterEach(()=>{cleanup();vi.useRealTimers();vi.restoreAllMocks();vi.unstubAllGlobals();});

const ok=(extra:object={})=>({status:"ok",bid:99995,ask:100005,spread_bp:1,buy:5,sell:5,received_ms:SERVER-300,
 exchange_ms:SERVER-300,time_basis:"exchange",age_ms:300,since_ms:SERVER-60_000,book_ref:"x",...extra});
const frame=(published=SERVER)=>({schema:"perp-depth/2",published_ms:published,served_ms:published,age_ms:0,max_age_ms:2000,assets:{BTC:{
 okx:ok(),bitget:ok({age_ms:1900}),mexc:{status:"stale",since_ms:SERVER-5000},
 binanceusdm:{status:"ExchangeNotAvailable",phase:"connect",attempt:3,exhausted:true,since_ms:SERVER-3_600_000},
 bitfinex:ok({exchange_ms:null,time_basis:"receipt"})}}});
const json=(body:unknown,status=200)=>Promise.resolve({ok:status===200,status,json:async()=>body});
const advance=async(ms:number)=>{perf+=ms;wall+=ms;await act(async()=>{await vi.advanceTimersByTimeAsync(ms);});};
const line=(name:string)=>screen.getByText(name).closest(".am-line,details")!;
async function mount(fetcher:()=>Promise<unknown>){
 vi.stubGlobal("fetch",vi.fn(fetcher));
 render(<AssetMarket/>);
 await act(async()=>{await vi.advanceTimersByTimeAsync(0);});
}

it("affiche le motif court et depuis quand, sans prix sur les lignes non OK",async()=>{
 await mount(()=>json(frame()));
 expect(screen.getByText("3 / 8 sources fraîches · seuil 2 s")).toBeTruthy();
 expect(line("Binance").textContent).toContain("Plateforme indisponible (3/3 essais) · depuis 13:40:00 UTC");
 expect(line("MEXC").textContent).toContain("Périmé · depuis 14:39:55 UTC");
 expect(line("MEXC").textContent).not.toMatch(/\d{2},\d/);
 expect(line("Gate").textContent).toContain("Non publié");
 fireEvent.click(screen.getByText("OKX"));
 expect(screen.getByText("OKX").closest("details")!.textContent).toContain("utilisable · depuis 14:39:00 UTC");
});

it("garde un carnet frais avec une horloge de téléphone décalée d'une heure dans les deux sens",async()=>{
 for(const skew of [3_600_000,-3_600_000]){
  wall=SERVER+skew;
  await mount(()=>json(frame()));
  expect(screen.getByText("3 / 8 sources fraîches · seuil 2 s")).toBeTruthy();
  cleanup();
 }
});

it("ancien contrat sans age_ms : comportement historique conservé (déploiement de la vue en premier)",async()=>{
 const legacy={published_ms:SERVER,assets:{BTC:{okx:{status:"ok",bid:1,ask:2,buy:1,sell:1,received_ms:SERVER-500}}}};
 await mount(()=>json(legacy));
 expect(screen.getByText("1 / 8 sources fraîches · seuil 2 s")).toBeTruthy();
 await advance(1600);
 expect(screen.getByText("0 / 8 sources fraîches · seuil 2 s")).toBeTruthy();
});

it("requête suspendue : les cotations expirent à 2 s d'âge serveur + temps écoulé, prix masqués",async()=>{
 let first=true;
 await mount(()=>{if(first){first=false;return json(frame());}return new Promise(()=>{});});
 const price=/100[\s\u202f]?000/;
 expect(line("OKX").textContent).toMatch(price);
 await advance(600);                    // bitget : 1900 + 600 > 2000
 expect(line("Bitget").textContent).toContain("Périmé");
 expect(line("Bitget").textContent).not.toMatch(price);
 await advance(1200);                   // okx : 300 + 1800 > 2000
 expect(line("OKX").textContent).toContain("Périmé");
 expect(screen.queryAllByText(price)).toHaveLength(0);
 expect(screen.getByText("0 / 8 sources fraîches · seuil 2 s")).toBeTruthy();
});

it("arrière-plan : performance.now suspendu mais horloge murale avancée → expiration ; retour = relecture immédiate",async()=>{
 const fetcher=vi.fn(()=>json(frame(wall)));
 await mount(fetcher);
 const calls=fetcher.mock.calls.length;
 wall+=30_000;                          // veille : le moniteur monotone n'avance pas
 await act(async()=>{await vi.advanceTimersByTimeAsync(500);});
 expect(screen.getByText("0 / 8 sources fraîches · seuil 2 s")).toBeTruthy();
 Object.defineProperty(document,"visibilityState",{value:"visible",configurable:true});
 await act(async()=>{document.dispatchEvent(new Event("visibilitychange"));await vi.advanceTimersByTimeAsync(0);});
 expect(fetcher.mock.calls.length).toBeGreaterThan(calls);
});

it("perte de réseau puis retour : lecture interrompue sans prix, puis reprise",async()=>{
 let down=false;
 await mount(()=>down?Promise.reject(new TypeError("offline")):json(frame(wall)));
 down=true;
 await advance(1000);
 expect(screen.getByText("Lecture interrompue · seuil 2 s")).toBeTruthy();
 expect(screen.getAllByText("Interrompu")).toHaveLength(8);
 down=false;
 await advance(1000);
 expect(screen.getByText("3 / 8 sources fraîches · seuil 2 s")).toBeTruthy();
});

it("503 DEPTH_UNAVAILABLE : aucune cotation conservée comme courante",async()=>{
 let unavailable=false;
 await mount(()=>unavailable?json({error_code:"DEPTH_UNAVAILABLE",cause:"UNLOCKED"},503):json(frame(wall)));
 unavailable=true;
 await advance(1000);
 expect(screen.getAllByText("Interrompu")).toHaveLength(8);
});

it("âge et motifs : règles unitaires",()=>{
 const served={perf:1000,wall:SERVER};
 perf=1500; wall=SERVER+100;
 expect(currentAge({age_ms:300},served)).toBe(800);
 perf=1000; wall=SERVER+900;
 expect(currentAge({age_ms:300},served)).toBe(1200);
 expect(currentAge({received_ms:SERVER},undefined,SERVER+50)).toBe(50);
 expect(currentAge({},served)).toBeNull();
 expect(reasonLabel({status:"<script>"})).toBe("Indisponible");
 expect(reasonLabel(undefined)).toBe("Non publié");
});
