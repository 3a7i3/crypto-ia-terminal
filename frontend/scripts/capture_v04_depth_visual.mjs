// V04-FINAL F07 — preuves visuelles du panneau Marché (AssetMarket) à 360 et 412 px.
// Prérequis (hors ligne) : API V04 sur 127.0.0.1:8090 lisant une publication du collecteur réel alimenté par
// des plateformes simulées, et `vite` sur 127.0.0.1:3000 (proxy /api). Aucune plateforme réelle n'est jointe.
//   V04_VISUAL_OUT_DIR=… V04_STOP_COLLECTOR_CMD="kill …" node scripts/capture_v04_depth_visual.mjs
import { chromium } from "playwright";
import { mkdir, writeFile } from "node:fs/promises";
import { execSync } from "node:child_process";
import path from "node:path";

const base = process.env.V04_VISUAL_BASE_URL || "http://127.0.0.1:3000";
const out = process.env.V04_VISUAL_OUT_DIR || "artifacts/v04-depth";
const stopCollector = process.env.V04_STOP_COLLECTOR_CMD;
await mkdir(out, { recursive: true });
const report = [];
const check = (cond, msg) => { report.push({ ok: !!cond, msg }); if (!cond) throw new Error(msg); };
const PRICE = /\d{1,3}(?:[\s ]\d{3})+(?:,\d+)?/;     // a formatted price such as « 100 000 »

async function rows(page) {
  return page.$$eval(".am-list > .am-line, .am-list > details > summary", els => els.slice(1).map(e => e.textContent));
}
async function noOverflow(page, label) {
  const g = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
  check(g[0] <= g[1] + 1, `${label}: pas de débordement horizontal (${g[0]} ≤ ${g[1]})`);
}
async function shot(page, name) {
  const file = path.join(out, name);
  await page.evaluate(() => (document.activeElement instanceof HTMLElement) && document.activeElement.blur());
  await page.locator("section.am").screenshot({ path: file });
  return file;
}

const browser = await chromium.launch();
try {
  for (const width of [360, 412]) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: "fr-FR" });
    const page = await ctx.newPage();
    await page.goto(`${base}/paper-live/market`, { waitUntil: "domcontentloaded" });
    await page.getByText(/sources fraîches/).waitFor({ timeout: 20000 });
    await page.waitForTimeout(1500);
    const live = await rows(page);
    check(live.length === 8, `${width}px : huit lignes de plateformes`);
    check(live.some(r => r.startsWith("Binance") && r.includes("Plateforme indisponible (3/3 essais)") && r.includes("depuis")), `${width}px : Binance indisponible avec motif court et « depuis »`);
    check(live.filter(r => !PRICE.test(r)).every(r => !/\d+,\d s$/.test(r)), `${width}px : aucune ligne non OK n'affiche d'âge ni de prix`);
    await noOverflow(page, `${width}px direct`);
    await shot(page, `v04-market-${width}-direct.png`);
    await page.getByText("OKX").first().click();
    await page.waitForTimeout(300);
    check((await page.locator("section.am details[open]").first().innerText()).includes("utilisable · depuis"), `${width}px : carnet OKX utilisable « depuis »`);
    await shot(page, `v04-market-${width}-detail.png`);
    await page.getByText("OKX").first().click();

    // Requête suspendue : la réponse n'arrive jamais. Les cotations doivent expirer et disparaître.
    let held = 0;
    await page.route("**/api/operator/v1/meo/perp-depth", () => { held += 1; });
    await page.waitForTimeout(3500);
    const suspended = await rows(page);
    check(held > 0 && suspended.every(r => !PRICE.test(r)), `${width}px : requête suspendue → aucun prix affiché (${held} requête(s) bloquée(s))`);
    check(suspended.filter(r => r.includes("Périmé")).length >= 5, `${width}px : lignes fraîches devenues « Périmé »`);
    await shot(page, `v04-market-${width}-suspendue.png`);
    await page.unroute("**/api/operator/v1/meo/perp-depth");
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.getByText(/[1-9] \/ 8 sources fraîches/).waitFor({ timeout: 20000 });

    // Perte de réseau puis retour.
    await ctx.setOffline(true);
    await page.getByText("Lecture interrompue · seuil 2 s").waitFor({ timeout: 10000 });
    check((await rows(page)).every(r => r.includes("Interrompu")), `${width}px : hors ligne → 8 lignes « Interrompu »`);
    await shot(page, `v04-market-${width}-hors-ligne.png`);
    await ctx.setOffline(false);
    await page.getByText(/[1-9] \/ 8 sources fraîches/).waitFor({ timeout: 15000 });
    await shot(page, `v04-market-${width}-retour.png`);

    // Onglet en arrière-plan puis retour : relecture immédiate au retour au premier plan.
    const before = await page.evaluate(() => performance.getEntriesByType("resource").filter(e => e.name.includes("perp-depth")).length);
    await page.evaluate(() => {
      Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
      document.dispatchEvent(new Event("visibilitychange"));
      Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await page.waitForTimeout(400);
    const after = await page.evaluate(() => performance.getEntriesByType("resource").filter(e => e.name.includes("perp-depth")).length);
    check(after > before, `${width}px : retour au premier plan → relecture (${before} → ${after})`);
    await ctx.close();

    // Horloge du téléphone décalée d'une heure (en avance puis en retard) : les sources restent lisibles.
    for (const skew of [3600e3, -3600e3]) {
      const c = await browser.newContext({ viewport: { width, height: 900 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: "fr-FR" });
      await c.addInitScript(s => { const n = Date.now.bind(Date); Date.now = () => n() + s; }, skew);
      const p = await c.newPage();
      await p.goto(`${base}/paper-live/market`, { waitUntil: "domcontentloaded" });
      await p.getByText(/[1-9] \/ 8 sources fraîches/).waitFor({ timeout: 20000 });
      check(true, `${width}px : horloge téléphone ${skew > 0 ? "+" : "−"}1 h → sources fraîches toujours affichées`);
      if (skew > 0) await shot(p, `v04-market-${width}-horloge-plus-1h.png`);
      await c.close();
    }
  }

  // Collecteur arrêté : l'API répond 503 DEPTH_UNAVAILABLE (UNLOCKED), aucune cotation n'est conservée.
  if (stopCollector) {
    const ctx = await browser.newContext({ viewport: { width: 412, height: 900 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: "fr-FR" });
    const page = await ctx.newPage();
    await page.goto(`${base}/paper-live/market`, { waitUntil: "domcontentloaded" });
    await page.getByText(/[1-9] \/ 8 sources fraîches/).waitFor({ timeout: 20000 });
    execSync(stopCollector);
    await page.getByText("Lecture interrompue · seuil 2 s").waitFor({ timeout: 10000 });
    const r = await page.request.get(`${base}/api/operator/v1/meo/perp-depth`);
    check(r.status() === 503 && (await r.json()).cause === "UNLOCKED", "collecteur arrêté → 503 DEPTH_UNAVAILABLE / UNLOCKED");
    check((await rows(page)).every(x => !PRICE.test(x)), "collecteur arrêté → aucun prix affiché");
    await shot(page, "v04-market-412-collecteur-arrete.png");
    const health = await page.request.get(`${base}/api/operator/v1/chain-health`);
    check((await health.json()).links.length === 7, "chain-health : sept liens inchangés");
    await ctx.close();
  }
} finally {
  await browser.close();
  await writeFile(path.join(out, "v04-visual-checks.json"), JSON.stringify(report, null, 1) + "\n");
}
console.log(JSON.stringify(report, null, 1));
