import { chromium } from "playwright";
import { mkdir, readFile } from "node:fs/promises";
import path from "node:path";
const base = process.env.APP_UNIFY_U4_VISUAL_BASE_URL || "http://127.0.0.1:3000";
const out = process.env.APP_UNIFY_U4_VISUAL_OUT_DIR || "artifacts/app-unify-u4";
const fixture = JSON.parse(await readFile(".cross-stack-fixtures/N_research_publication.json", "utf8"));
const assert = (ok, message) => { if (!ok) throw new Error(message); };
assert(fixture.http_status === 200 && fixture._proof.builder_invoked, "Missing real builder/API fixture");
await mkdir(out, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || undefined });
const errors = [], requests = [];
try {
  for (const width of [1440, 390]) for (const scenario of ["published", "historical", "empty", "missing", "invalid", "network"]) {
    const page = await browser.newPage({ viewport: { width, height: width === 390 ? 844 : 1000 } });
    page.on("pageerror", e => errors.push(String(e)));
    page.on("request", r => { if (new URL(r.url()).pathname.startsWith("/api/")) requests.push(`${r.method()} ${new URL(r.url()).pathname}`); });
    await page.route("**/api/**", route => {
      if (new URL(route.request().url()).pathname !== "/api/operator/v1/research-lab") return route.fulfill({ status: 503, contentType: "application/json", body: '{"error_code":"SOURCE_NOT_DEPLOYED"}' });
      if (scenario === "network") return route.abort();
      const body = structuredClone(fixture.body);
      if (scenario === "historical") body.generated_at_utc = "2020-01-01T00:00:00Z";
      if (scenario === "empty") { body.research_state = "EMPTY"; body.population.n = body.provenance.primary_context.n = 0; for (const k of ["performance", "risk_stability", "costs", "attribution"]) body[k] = []; }
      if (scenario === "invalid") body.provenance.primary_context.n = 999;
      return route.fulfill({ status: scenario === "missing" ? 503 : 200, contentType: "application/json", body: JSON.stringify(scenario === "missing" ? { error_code: "RESEARCH_LAB_SNAPSHOT_MISSING" } : body) });
    });
    assert((await page.goto(`${base}/research`, { waitUntil: "networkidle" }))?.ok(), "Navigation failed");
    const view = page.getByTestId("research-lab-view");
    await view.waitFor();
    if (["missing", "invalid", "network"].includes(scenario)) {
      await page.getByText("Source, dernière preuve et diagnostic",{exact:true}).click();
      assert((await view.innerText()).includes(scenario === "missing" ? "indisponible" : "La lecture a échoué : transport ou contrat à vérifier."), "Failure hidden");
      assert(await page.getByTestId("research-metric-card").count() === 0, "Error retained metrics");
    } else {
      await page.getByText(/^Limites connues ·/).click();
      const text = await view.innerText();
      for (const required of ["NON AUTORITAIRE", "LOW_SAMPLE", "Candidate catalog NOT_AVAILABLE"]) assert(text.includes(required), `Missing ${required}`);
      if (scenario === "empty") assert(text.includes("Vide observé") && await page.getByTestId("research-metric-card").count() === 0, "Empty population fabricated metrics");
      else assert(text.toLowerCase().includes("closed_population_fees_usd") && text.toLowerCase().includes("mark_to_market_max_drawdown") && text.includes("NOT_AVAILABLE"), "Costs/limitations lost");
      await page.getByText("Provenance complète de la recherche").click();
      const sources = await page.getByTestId("research-source-artifacts").innerText();
      assert(sources.includes(fixture._proof.manifest_sha256) && sources.includes(fixture._proof.diagnostic_sha256), "Source digest lost");
      if (scenario === "historical") assert((await view.innerText()).includes("2020-01-01T00:00:00Z"), "Historical evidence rejuvenated");
    }
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1), `${scenario}/${width}: overflow`);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: path.join(out, `research-${scenario}-${width}.png`), fullPage: true });
    if (["published", "missing"].includes(scenario)) {
      // 2026-12-09 (simplification, plan validé par l'opérateur) : /direction ouvre Marché (l'Accueil est supprimé depuis le 2026-12-26) et
      // Laboratoire n'est plus dans le menu principal. Préservé : Research reste un module indépendant, joignable
      // par son lien direct, avec son propre état publié/indisponible, et l'Accueil ne le lit jamais.
      const before = requests.length;
      await page.goto(`${base}/direction`, { waitUntil: "networkidle" });
      await page.waitForURL(/\/paper-live\/market$/);
      await page.getByTestId("market-frame").waitFor();
      assert(!requests.slice(before).some((r) => r.endsWith("/research-lab")), "Home read Research");
      assert(await page.getByRole("navigation", { name: "Modules de la machine" }).getByRole("link", { name: /Laboratoire/ }).count() === 0, "Laboratoire still in the primary navigation");
      await page.goto(`${base}/research`, { waitUntil: "networkidle" });
      await page.waitForURL(/\/research$/);
      const lab = page.getByTestId("research-lab-view"); await lab.waitFor();
      // The view mounts before its GET settles: wait for the published or
      // unavailable state to render instead of reading the first paint.
      const settled = async (locator) => locator.first().waitFor({ timeout: 10000 }).then(() => true, () => false);
      if (scenario === "missing") { await page.getByText("Source, dernière preuve et diagnostic",{exact:true}).click(); assert(await settled(lab.getByText(/indisponible/)), "Home hides independent Research"); }
      else assert(await settled(lab.getByText(/NON AUTORITAIRE/)) && await settled(page.getByTestId("research-metric-card")), "Home hides independent Research");
      await lab.screenshot({ path: path.join(out, `direction-research-${scenario}-${width}.png`), style: ".operator-header, .direction-header { visibility: hidden !important; }" });
      await page.goto(`${base}/direction`, { waitUntil: "networkidle" });
      await page.waitForURL(/\/paper-live\/market$/);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1), "Direction overflow");
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({ path: path.join(out, `direction-full-${scenario}-${width}.png`), fullPage: true });
    }
    await page.close();
  }
  assert(errors.length === 0, `Browser errors: ${errors.join(", ")}`);
  assert(requests.every(r => r.startsWith("GET /api/operator/v1/")), "Unexpected mutation/transport");
  console.log("APP_UNIFY_U4_RESEARCH_DESKTOP_MOBILE_PROVENANCE_FAILURES_DIRECTION_GET_ONLY=PASS");
} finally { await browser.close(); }
