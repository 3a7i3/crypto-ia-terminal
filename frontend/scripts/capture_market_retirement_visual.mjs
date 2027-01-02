// Production-build proof: old Market links land on the right view and only that view reads its sources.
// 2026-12-26 (décision Mathieu) : /meo, /venues et /flow ouvrent les carnets dans Exchanges ; l'ancien Accueil est la ligne Machine du Radar, réuni en un seul bloc. Les anciennes sources retirées ne sont jamais relues.
import { chromium } from "playwright";
import { mkdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../dist");
const out = path.resolve(root, "../artifacts/market-retirement");
const RADAR_API = "/api/operator/v1/market/scanner-radar";
// Lectures exactes de chaque écran : ni source en plus, ni source oubliée.
// 2027-01-01 (Marché V3) : Microstructure devient Market Pulse, le Footprint un style de Dérivés ; sans actif, Dérivés demande lequel.
// Ici tout répond 503 : Dérivés lit alors les prix du Radar (bougies) à la place de ses vues.
const CONTEXT_API = "/api/operator/v1/market/context";
// RADAR_API est lu partout par le bandeau des gros mouvements. EX-MKT-10 : transactions des six exchanges ; Traders ne lit rien tant que sa source n'est pas branchée.
const TAPE = "/api/operator/v1/market/tape/";
const CHAIN = "/api/operator/v1/chain-health", PILOTE = "/api/operator/v1/pilote/state", DEPTH = "/api/operator/v1/meo/perp-depth";
const CANDLES = "/api/operator/v1/market/candles";
const READS = { scanner: [CHAIN, CONTEXT_API, RADAR_API, PILOTE], machine: [CHAIN, CONTEXT_API, RADAR_API, DEPTH, PILOTE], books: [RADAR_API, TAPE + "assets", TAPE + "live", DEPTH], pulse: ["/api/operator/v1/market/pulse", RADAR_API], actif: [CANDLES, RADAR_API, TAPE + "assets", TAPE + "history", TAPE + "micro"], choix: [RADAR_API, TAPE + "assets"],
  footprint: [CANDLES, RADAR_API, TAPE + "assets", TAPE + "derivatives", TAPE + "live"], derives: [CANDLES, RADAR_API, TAPE + "assets", TAPE + "bookmap", TAPE + "derivatives", TAPE + "history", TAPE + "live", TAPE + "micro"], exchanges: [RADAR_API, TAPE + "assets", TAPE + "live", TAPE + "venues"], traders: [RADAR_API, TAPE + "live", TAPE + "traders"] };
// Fond de page et fond de carte de l'application (appearance.css) ; Marché n'a pas de couleurs à lui (décision du 2026-12-25).
const PAGE = { light: "rgb(237, 241, 245)", dark: "rgb(0, 0, 0)" }, CARD = { light: "rgb(255, 255, 255)", dark: "rgb(18, 18, 20)" };
const origin = "http://127.0.0.1:4173";
await mkdir(out, { recursive: true });
const browser = await chromium.launch({ headless: true });
let assertions = 0;
const assert = (ok, message) => { assertions++; if (!ok) throw Error(message); };
try {
  for (const width of [384, 1440]) for (const theme of ["light", "dark"]) {
    const context = await browser.newContext({ viewport: { width, height: 832 }, serviceWorkers: "block" });
    await context.addInitScript(value => localStorage.setItem("crypto-terminal.theme", value), theme);
    const requests = [], errors = [];
    await context.route("**/*", async route => {
      const request = route.request(), url = new URL(request.url());
      if (url.origin !== origin) return route.abort();
      if (url.pathname.startsWith("/api/")) {
        requests.push(url.pathname);
        return route.fulfill({ status: 503, contentType: "application/json", body: '{"error_code":"SOURCE_NOT_CONFIGURED"}' });
      }
      const target = request.isNavigationRequest() ? path.join(root, "index.html") : path.resolve(root, "." + url.pathname);
      assert(target.startsWith(root + path.sep), "static path outside dist");
      const mime = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml", ".woff2": "font/woff2" };
      return route.fulfill({ status: 200, contentType: mime[path.extname(target)] || "application/octet-stream", body: await readFile(target) });
    });
    const page = await context.newPage();
    page.on("pageerror", e => errors.push(String(e)));
    for (const [old, target, view, reads = view] of [...["flow", "venues", "meo"].map(old => [old, "/exchanges/BTC_USDT?vue=carnets", "exchanges", "books"]), ["machine", "?machine=1", "scanner", "machine"],
      ["radar", "", "scanner"], ["", "", "scanner"], ["lmi", "/pulse", "pulse"], ["microstructure", "/pulse", "pulse"], ["microstructure/BTC_USDT", "/pulse/BTC_USDT", "pulse", "actif"], ["historique", "", "scanner"],
      ["footprint", "/derives?style=footprint", "derives", "choix"], ["derives", "/derives", "derives", "choix"], ["footprint/BTC_USDT", "/derives/BTC_USDT?style=footprint", "derives", "footprint"], ["derives/BTC_USDT", "/derives/BTC_USDT", "derives"], ["exchanges", "/exchanges/BTC_USDT", "exchanges"], ["traders", "/traders", "traders"]]) {
      requests.length = 0;
      await page.goto(`${origin}/paper-live/market${old && "/" + old}`);
      await page.waitForURL(`${origin}/paper-live/market${target}`);
      await page.getByTestId("market-panel").waitFor();
      assert(await page.getByTestId("market-panel").getAttribute("data-market-view") === view, `${old}: wrong Market view`);
      {
        await page.waitForTimeout(150);
        assert(await page.locator(".app-topbar").count() === 1 && await page.getByRole("button", { name: "Paramètres de l’application" }).count() === 1, "Market lost the application header or its settings");
        const tabs = await page.locator(".mk-tabs a").evaluateAll(nodes => nodes.map(node => { const r = node.getBoundingClientRect(); return [Math.round(r.top), r.height]; }));
        assert(tabs.length === 5 && tabs.every(([top, height]) => top === tabs[0][0] && height >= 44), "the five Market tabs must stay on one 44 px line");
        assert(await page.getByText("DÉMO", { exact: true }).count() === 0, "demo badge in production");
        assert(await page.locator(".mk-card").count() === 0, "a card is shown without a source");
        assert([...new Set(requests)].sort().join(" ") === READS[reads].join(" "), `${reads}: Market screen read ${requests.join(" ")}`);
        assert(await page.evaluate(() => getComputedStyle(document.body).backgroundColor) === PAGE[theme], "Market does not follow the application theme");
        assert(await page.locator(".mk-panel, .mk-chart-block, .mk-scope, .mk-block, .mk-rb").first().evaluate(node => getComputedStyle(node).backgroundColor) === CARD[theme], "Market card is not an application card");
        await page.screenshot({ path: path.join(out, `${theme}-${width}-${reads}.png`) });
      }
      assert(!requests.some(u => /market-flow|venue-comparison|derivatives-stress|derivatives-positioning|spot-radar|scanner-universe|market-microstructure/.test(u)), "retired source requested");
      // Bandeau des gros mouvements : en bas de toutes les pages du Marché, sans valeur quand sa source manque.
      const bar = page.getByTestId("moves-bar"), box = await bar.boundingBox();
      assert(box && Math.abs(box.y + box.height - 832) < 1 && box.width >= width - 20 && !(await bar.innerText()).includes("%"), `${old}: moves bar misplaced or fabricated`);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), "horizontal overflow");
    }
    await page.goto(`${origin}/paper-live/wallet`);
    // 2026-12-09 : /paper-live/wallet est de nouveau un domaine (Wallet), plus une redirection.
    await page.getByRole("heading", { name: "Wallet", exact: true }).waitFor();
    assert(await page.getByTestId("moves-bar").count() === 0, "the moves bar left the Market domain");
    assert(await page.locator("html").getAttribute("data-theme") === theme, "Market changed the application theme");
    assert(await page.evaluate(() => getComputedStyle(document.body).backgroundColor) === PAGE[theme], "Market and Wallet do not share the same background");
    assert(errors.length === 0, `page errors: ${errors.join(" | ")}`);
    await page.screenshot({ path: path.join(out, `${theme}-${width}-wallet.png`), fullPage: true });
    await context.close();
  }
} finally { await browser.close(); }
console.log(`MARKET_RETIREMENT_VISUAL_PASS ${assertions} assertions`);
