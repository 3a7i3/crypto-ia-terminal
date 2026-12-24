// Current home replaces the historical Direction dashboard. Domain-value and
// legacy burn-in contracts remain covered by unit/cross-stack tests.
// M1-C5 (EO-026, D2): /direction, / and /paper-live open the Market home
// (Radar Spot, decision D-C5); ModuleHome is no longer routed. This proof
// follows the actual navigation: the six module owners are reached through the
// primary module navigation, absence stays explicit (the Radar source states
// its own SOURCE_NOT_DEPLOYED) and the home never duplicates domain data. The
// ModuleHome availability invariants are kept by src/test/ModuleHome.invariants.test.tsx.
import { chromium } from "playwright";
import { mkdir, writeFile } from "node:fs/promises";
const base=process.env.WEB_DIR_D3_VISUAL_BASE_URL || "http://127.0.0.1:3000";
const out=process.env.WEB_DIR_D3_VISUAL_OUT_DIR || "artifacts/web-dir-d3";
await mkdir(out,{recursive:true});
const assert=(ok,message)=>{if(!ok)throw new Error(message);};
const browser=await chromium.launch({headless:true});
const checks=[];
try {
 for(const width of [1440,820,390,320]) {
  const context=await browser.newContext({viewport:{width,height:1000},serviceWorkers:"block"});
  const page=await context.newPage(),requests=[],errors=[];
  page.on("request",r=>{if(new URL(r.url()).pathname.startsWith("/api/"))requests.push(r.method()+" "+new URL(r.url()).pathname);});
  page.on("pageerror",e=>errors.push(String(e)));
  await page.route("**/api/**",r=>r.fulfill({status:503,contentType:"application/json",body:'{"error_code":"SOURCE_NOT_DEPLOYED"}'}));
  await page.goto(base+"/direction",{waitUntil:"networkidle"});
  // 2026-12-09 (simplification): /direction opens the Accueil, « la machine en un coup d'œil ».
  await page.waitForURL(/\/paper-live\/overview$/);
  const home=page.getByTestId("home-view");await home.waitFor();
  assert(await page.getByTestId("module-home").count()===0,"Unrouted ModuleHome mounted");
  // Accueil plus four module owners in the single primary navigation (Laboratoire out of the menu, /research kept).
  if(width<=760)await page.getByRole("button",{name:"Ouvrir les modules"}).click();
  const nav=page.getByRole("navigation",{name:"Modules de la machine"});
  assert(await nav.isVisible(),"Modules inaccessible");
  const links=await nav.getByRole("link").evaluateAll(a=>a.map(e=>[e.textContent.trim(),new URL(e.href).pathname]));
  assert(links.length===6,"Six navigation links expected: "+JSON.stringify(links));
  assert(!links.some(([text])=>text.includes("Laboratoire")),"Laboratoire still in the menu: "+JSON.stringify(links));
  for(const [label,href] of [["Accueil","/paper-live/overview"],["Marché","/paper-live/market"],["Pilote","/paper-live/pilote"],["Positions","/paper-live/portfolio"],["Système","/paper-live/system"]])
   assert(links.some(([text,path])=>text.includes(label)&&path===href),"Module owner missing: "+label+" "+JSON.stringify(links));
  if(width<=760)await page.keyboard.press("Escape");
  // Absence stays explicit: the Pilote states its own deployment code and every stage stays unknown.
  await home.getByText(/SOURCE_NOT_DEPLOYED/).waitFor();
  // SYS-04 (2026-12-15): the headline is the shared System synthesis; with no valid API reading it is
  // « Supervision perdue » and the line says the current state is unknown, never a running machine.
  const sys=home.getByTestId("home-system");
  await page.waitForFunction(()=>document.querySelector('[data-testid="home-system"]')?.dataset.synth==="LOST");
  assert((await sys.innerText()).includes("état actuel inconnu"),"Absence fabricated a running machine");
  assert(!["NORMAL","DEGRADED"].includes(await sys.getAttribute("data-synth")),"Absence fabricated a running machine");
  assert(await home.locator('[data-status="OK"]').count()===0,"Absence fabricated a state on time");
  // Vite development runs React StrictMode mount effects twice. Production
  // runs once; the home reads only the chain health, the Pilote state and the MEO market state.
  // /direction may mount the spot ticker before redirecting to Home. The coverage card and the System synthesis (SYS-04) both read perp-depth.
  const bootCounts=[...new Set(requests)].map(key=>[key,requests.filter(r=>r===key).length]);
  assert(requests.includes("GET /api/operator/v1/meo/perp-depth") && bootCounts.every(([k,n])=>n>=1&&n<=(k.endsWith("/meo/spot-overview")||k.endsWith("/meo/perp-depth")?4:2)),"Home bounded boot fetches changed: "+JSON.stringify(requests));
  // SYS-04: the shared System synthesis also reads the BTC 1 h indicators head (2 min) and the scanner universe (5 min).
  assert(requests.every(r=>["GET /api/operator/v1/chain-health","GET /api/operator/v1/pilote/state","GET /api/operator/v1/meo/spot-overview","GET /api/operator/v1/meo/perp-depth","GET /api/operator/v1/meo/indicators","GET /api/operator/v1/hosts","GET /api/operator/v1/scanner-universe"].includes(r)),"Home reads another owner's source: "+JSON.stringify(requests));
  assert(!/Capital disponible|Burn-in|\bPF\b|Win Rate/.test(await home.innerText()),"Home duplicated domain data");
  for(const [label,theme]of [["Sombre","dark"],["Clair","light"]]){
   await page.getByRole("button",{name:"Paramètres de l’application"}).click();await page.getByRole("radio",{name:label,exact:true}).check();
   assert(await page.locator("html").getAttribute("data-theme")===theme,"Theme control failed");
   await page.keyboard.press("Escape");await page.reload({waitUntil:"networkidle"});
   assert(await page.locator("html").getAttribute("data-theme")===theme,"Theme persistence failed");
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),"Horizontal overflow");
   await page.screenshot({path:out+"/home-"+theme+"-"+width+".png",fullPage:true});
  }
  assert(!errors.length,errors.join("\n"));checks.push({width,home:"/paper-live/overview",module_links:6,home_sources:[...new Set(requests)],theme_persistence:"PASS",page_errors:0});
  await context.close();
 }
 await writeFile(out+"/checks.json",JSON.stringify({scope:"SOURCE_ONLY_SYNTHETIC_NOT_RUNTIME",checks},null,2));
 console.log("MARKET_HOME_MODULE_NAV_LIGHT_DARK_PERSISTENCE_NO_DUPLICATE_TRUTH=PASS");
}finally{await browser.close();}
