// Save-then-waterfall walk. Part 1: real dev server in demo mode (no stubs).
// Part 2: persistent-mode session with only the auth/database HTTP layer stubbed by Playwright,
// using synthetic records. Calculations and the waterfall derivation are the real lib code.
import { chromium } from "playwright";
import { buildSync } from "esbuild";
const out = "/workspace/proto-bot/builds/eo-waterfall-matter-data/refresh";
const code = buildSync({ stdin: { contents: `export * from './lib/eoWaterfall'; export { calculateEconomics, validateDisputedEoAmount } from './lib/economics';`, resolveDir: process.cwd(), loader: "ts" }, bundle: true, write: false, format: "esm", platform: "node", alias: { "@": process.cwd() } }).outputFiles[0].text;
const { deriveEoWaterfall, calculateEconomics, validateDisputedEoAmount, EoRunNotFoundError } = await import("data:text/javascript;base64," + Buffer.from(code).toString("base64"));

const A = "5f0c2a1e-7b3d-4c8e-9a10-0000000000a1", V2 = "a0000000-0000-4000-8000-000000000002";
const baseInputs = { annualRevenue: 120000000, grossMarginPct: 8, paymentDays: 75, baselinePaymentDays: 45, carryingCostPct: 9, inventoryOnHand: 14000000, ncnrExposure: 6000000, forecastReductionPct: 60, warrantyRatePct: 0.5, terminationCoveragePct: 65, liabilityCap: 10000000, modeledClaim: 8000000 };
const runs = [{ id: "e1b7c9d0-0000-4000-8000-00000000e001", inputs: baseInputs, outputs: calculateEconomics(baseInputs), formula_version: "ems-contract-economics (synthetic run)", review_status: "VALIDATED", is_authoritative: false, version_number: 2, version_label: "Synthetic working set", version_status: "WORKING", created_at: "2026-11-19T15:00:00Z" }];
const terms = [{ clause_family: "excess_obsolete_inventory", section_label: "Sec. 14.2 Excess and obsolete inventory", filename: "SYNTHETIC-MSA.pdf", page_number: 18, review_status: "VALIDATED" }];
const keys = Object.keys(baseInputs);

let stub = false;
const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, recordVideo: { dir: out + "/video", size: { width: 1440, height: 900 } } });
await ctx.route("**/api/**", async route => {
  if (!stub) return route.continue();
  const req = route.request(); const p = new URL(req.url()).pathname; const json = (j, status = 200) => route.fulfill({ status, json: j });
  if (p === "/api/readiness") return json({ ok: true, principal: { name: "Synthetic Lawyer", role: "LAWYER", demo: false }, readiness: { configured: { authenticationRequired: true, microsoftConfigured: true, databaseConfigured: true, privateBlobConfigured: true, malwareScannerConfigured: true, aiConfigured: true, ocrConfigured: true, legalRelianceEnabled: false }, infrastructureReady: true, legalRelianceReady: false } });
  if (p === "/api/matters") return json({ ok: true, mode: "database", matters: [{ id: A, matterNumber: "SYN-2001", customer: "Synthetic Customer A", agreement: "Synthetic MSA", region: "Americas", revenue: 120000000, stage: "Negotiation", risk: "High", nextAction: "Synthetic next action" }] });
  if (p === "/api/decisions") return json({ ok: true, mode: "database", decisions: [] });
  if (p.endsWith("/versions")) return json({ ok: true, versions: [{ id: V2, version_number: 2, label: "Synthetic working set", status: "WORKING" }] });
  if (p === "/api/economics" && req.method() === "POST") {
    const body = req.postDataJSON(); const input = Object.fromEntries(keys.map(k => [k, body[k]]));
    const result = calculateEconomics(input);
    const d = validateDisputedEoAmount(body.disputedEoAmount, result.terminationExposure, 1e18);
    if (!d.ok) return json({ ok: false, error: d.error }, 400);
    let runId = null;
    if (body.persist === true) {
      runId = "c4d2a7f1-0000-4000-8000-0000000000" + String(runs.length + 1).padStart(2, "0");
      runs.unshift({ id: runId, inputs: d.value === null ? input : { ...input, disputedEoAmount: d.value }, outputs: result, formula_version: "ems-contract-economics (synthetic run)", review_status: "UNREVIEWED", is_authoritative: false, version_number: 2, version_label: "Synthetic working set", version_status: "WORKING", created_at: new Date().toISOString() });
    }
    return json({ ok: true, result, disputedEoAmount: d.value, runId, persisted: runId !== null, agreementVersionId: runId ? V2 : null, reviewStatus: runId ? "UNREVIEWED" : null, formulaVersion: "ems-contract-economics (synthetic run)" });
  }
  if (p.endsWith("/eo-waterfall")) {
    try { return json({ ok: true, waterfall: deriveEoWaterfall({ economicsRuns: runs, terms, findings: [] }, { runId: new URL(req.url()).searchParams.get("run") }) }); }
    catch (e) { if (e instanceof EoRunNotFoundError) return json({ ok: false, error: e.message }, 404); throw e; }
  }
  if (p.endsWith("/documents")) return json({ ok: true, mode: "database", documents: [] });
  if (p.endsWith("/findings")) return json({ ok: true, mode: "database", findings: [] });
  if (p.startsWith("/api/audit")) return json({ ok: true, events: [] });
  return json({ ok: false, error: "Not available in this synthetic walk." });
});
const page = await ctx.newPage();
const pause = ms => page.waitForTimeout(ms);
const center = async (sel, block = "center") => { await page.evaluate(([s, b]) => document.querySelector(s)?.scrollIntoView({ block: b, behavior: "smooth" }), [sel, block]); await pause(1100); };
const fill = async (label, v) => { await page.locator(".input-grid label").filter({ hasText: label }).locator("input").first().fill(String(v)); };
const fillScenario = async () => {
  for (const [l, v] of [["Annual revenue", 120000000], ["Gross margin", 8], ["Customer payment days", 75], ["Baseline payment days", 45], ["Carrying cost", 9], ["Inventory on hand", 16000000], ["NCNR commitments", 6000000], ["Forecast reduction", 60], ["Warranty reserve rate", 0.5], ["Termination recovery coverage", 60], ["Liability cap", 10000000], ["Modeled claim", 8000000]]) await fill(l, v);
  await page.getByPlaceholder("Leave blank if not determinable").fill("1800000");
};

// Part 1: demo mode, real server. Preview leaves the labeled illustrative fixture unchanged.
await page.goto("http://localhost:3000/", { waitUntil: "networkidle" });
await page.locator("nav").getByRole("button", { name: "Economics" }).click();
await page.getByRole("heading", { name: "Contract economics simulator" }).waitFor();
await fillScenario();
await page.getByRole("button", { name: "Recalculate preview" }).click();
await page.getByText("Preview recalculated. This scenario was not saved.").waitFor();
await center(".eo-panel", "start");
await page.screenshot({ path: out + "/01-demo-preview-fixture-unchanged.png" });

// Part 2: persistent-mode session (stubbed HTTP layer).
stub = true;
await page.goto("http://localhost:3000/", { waitUntil: "networkidle" });
await page.locator("nav").getByRole("button", { name: "Economics" }).click();
await page.locator(".matter-picker select").selectOption(A);
await page.getByText("Basis: economics run").waitFor();
await center(".eo-panel", "start");
await page.screenshot({ path: out + "/02-matter-waterfall-before-save.png" });

await fillScenario();
await page.getByRole("button", { name: "Recalculate preview" }).click();
await page.getByText("Preview only.").waitFor();
await center(".eo-panel", "start");
await page.screenshot({ path: out + "/03-preview-not-saved-state.png" });

await page.locator("label").filter({ hasText: "Agreement version" }).locator("select").selectOption(V2);
await page.getByText("I verified every input for this matter and agreement version.").click();
await page.getByRole("button", { name: "Save version-scoped scenario" }).click();
await page.getByText(/Scenario saved to v2/).waitFor();
await center(".action-row", "center");
await page.screenshot({ path: out + "/04-save-confirmed.png" });

await page.getByText("Showing the economics run just saved").waitFor();
await center(".eo-panel", "start");
await page.screenshot({ path: out + "/05-waterfall-updated-from-saved-run.png" });
await page.getByRole("button", { name: /^Disputed:/ }).click();
await page.locator(".eo-detail").waitFor();
await center(".eo-panel", "end");
await page.screenshot({ path: out + "/06-saved-run-disputed-detail.png" });
await pause(800);
const v = page.video(); await ctx.close(); await browser.close();
console.log(await v.path());
