// Click-path walk. Part 1 is the real dev server in demo mode with no stubs.
// Part 2 stubs only the auth/database HTTP layer (no local Entra SSO or PostgreSQL),
// using synthetic records. Amounts are produced by the real lib/eoWaterfall.ts derivation.
import { chromium } from "playwright";
import { buildSync } from "esbuild";
const out = "/workspace/proto-bot/builds/eo-waterfall-matter-data";
const code = buildSync({ stdin: { contents: `export * from './lib/eoWaterfall'; export { calculateEconomics } from './lib/economics';`, resolveDir: process.cwd(), loader: "ts" }, bundle: true, write: false, format: "esm", platform: "node", alias: { "@": process.cwd() } }).outputFiles[0].text;
const { deriveEoWaterfall, calculateEconomics } = await import("data:text/javascript;base64," + Buffer.from(code).toString("base64"));

const A = "5f0c2a1e-7b3d-4c8e-9a10-0000000000a1", B = "5f0c2a1e-7b3d-4c8e-9a10-0000000000b2";
const inputs = { annualRevenue: 120000000, grossMarginPct: 8, paymentDays: 75, baselinePaymentDays: 45, carryingCostPct: 9, inventoryOnHand: 14000000, ncnrExposure: 6000000, forecastReductionPct: 60, warrantyRatePct: 0.5, terminationCoveragePct: 65, liabilityCap: 10000000, modeledClaim: 8000000 };
const econ = [{ id: "e1b7c9d0-0000-4000-8000-00000000e001", agreement_version_id: "a0000000-0000-4000-8000-0000000000v2".replace("v2","02"), version_number: 2, version_label: "Synthetic working set", version_status: "WORKING", is_authoritative: false, inputs, outputs: calculateEconomics(inputs), formula_version: "ems-contract-economics (synthetic run)", review_status: "VALIDATED", reviewed_by: "synthetic-reviewer", reviewed_at: "2026-11-20T15:00:00Z", review_note: null, created_at: "2026-11-19T15:00:00Z" }];
const terms = [
  { id: "t1", document_id: "d1", filename: "SYNTHETIC-MSA.pdf", clause_family: "excess_obsolete_inventory", section_label: "Sec. 14.2 Excess and obsolete inventory", term_type: "ALLOCATION", party: "Customer", counterparty: "Manufacturer", normalized_statement: "Synthetic statement.", trigger_event: null, operational_owner: null, confidence: 0.9, review_status: "VALIDATED", review_note: null, exact_text: "Synthetic text.", page_number: 18, chunk_index: 3 },
  { id: "t2", document_id: "d1", filename: "SYNTHETIC-MSA.pdf", clause_family: "termination", section_label: "Sec. 21.4 Effect of termination", term_type: "REMEDY", party: "Customer", counterparty: "Manufacturer", normalized_statement: "Synthetic statement.", trigger_event: null, operational_owner: null, confidence: 0.8, review_status: "UNREVIEWED", review_note: null, exact_text: "Synthetic text.", page_number: 27, chunk_index: 9 }
];
const matterRow = (id, num, cust) => ({ id, matter_number: num, customer: cust, agreement_title: "Synthetic Manufacturing Services Agreement", region: "Americas", annual_revenue: 120000000, stage: "Negotiation", risk_level: "High", next_action: "Synthetic", owner_user_id: "synthetic-user", restricted: false, status: "ACTIVE", member_access: "EDIT" });
const workspace = (id, num, cust, withData) => ({ ok: true, principal: { name: "Synthetic Lawyer", role: "LAWYER", capabilities: [], canAttest: false }, permissions: {}, requestedSnapshotId: null, matter: matterRow(id, num, cust), documents: [], terms: withData ? terms : [], dependencies: [], documentRelations: [], agreementVersions: [], findings: [], economicsRuns: withData ? econ : [], decisions: [], snapshots: [], jobs: [], audit: [], legalHolds: [], purgeRequests: [], analysisRuns: [], analysisAttestations: [], graphReviewScopes: [] });

let stub = false;
const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, recordVideo: { dir: out + "/video", size: { width: 1440, height: 900 } } });
await ctx.route("**/api/**", async route => {
  if (!stub) return route.continue();
  const u = new URL(route.request().url()); const p = u.pathname;
  const json = j => route.fulfill({ json: j });
  if (p === "/api/readiness") return json({ ok: true, principal: { name: "Synthetic Lawyer", role: "LAWYER", demo: false }, readiness: { configured: { authenticationRequired: true, microsoftConfigured: true, databaseConfigured: true, privateBlobConfigured: true, malwareScannerConfigured: true, aiConfigured: true, ocrConfigured: true, legalRelianceEnabled: false }, infrastructureReady: true, legalRelianceReady: false } });
  if (p === "/api/matters") return json({ ok: true, mode: "database", matters: [
    { id: A, matterNumber: "SYN-2001", customer: "Synthetic Customer A", agreement: "Synthetic MSA", region: "Americas", revenue: 120000000, stage: "Negotiation", risk: "High", nextAction: "Synthetic next action" },
    { id: B, matterNumber: "SYN-2002", customer: "Synthetic Customer B", agreement: "Synthetic SOW", region: "EMEA", revenue: 40000000, stage: "Intake", risk: "Medium", nextAction: "Synthetic next action" } ] });
  if (p === "/api/decisions") return json({ ok: true, mode: "database", decisions: [] });
  if (p.endsWith("/eo-waterfall")) { const has = p.includes(A); return json({ ok: true, waterfall: deriveEoWaterfall({ economicsRuns: has ? econ : [], terms: has ? terms : [], findings: [] }) }); }
  if (p.endsWith("/workspace")) return json(p.includes(A) ? workspace(A, "SYN-2001", "Synthetic Customer A", true) : workspace(B, "SYN-2002", "Synthetic Customer B", false));
  if (p.endsWith("/documents")) return json({ ok: true, mode: "database", documents: [] });
  if (p.endsWith("/findings")) return json({ ok: true, mode: "database", findings: [] });
  if (p.endsWith("/versions")) return json({ ok: true, versions: [] });
  if (p.startsWith("/api/audit")) return json({ ok: true, events: [] });
  if (p.endsWith("/governance")) return json({ ok: true, governance: { legal_hold: false, legal_hold_reason: null, retention_category: "STANDARD", retention_until: null, confidentiality_level: "CONFIDENTIAL", privilege_status: "NOT_PRIVILEGED" } });
  if (p.endsWith("/members")) return json({ ok: true, members: [], directory: [], canAdmin: false });
  return json({ ok: false, error: "Not available in this synthetic walk." });
});
const page = await ctx.newPage();
const pause = ms => page.waitForTimeout(ms);
const toPanel = async (block = "center") => { await page.evaluate(b => document.querySelector(".eo-panel")?.scrollIntoView({ block: b, behavior: "smooth" }), block); await pause(1300); };

// Part 1: demo mode fallback, real server.
await page.goto("http://localhost:3000/", { waitUntil: "networkidle" });
await page.locator("nav").getByRole("button", { name: "Economics" }).click();
await page.locator(".eo-panel").waitFor();
await toPanel();
await page.screenshot({ path: out + "/01-demo-fallback-illustrative.png" });

// Part 2: persistent-mode session with stubbed auth/database layer.
stub = true;
await page.goto("http://localhost:3000/", { waitUntil: "networkidle" });
await page.locator("nav").getByRole("button", { name: "Economics" }).click();
await page.locator(".eo-panel").waitFor();
await page.locator(".matter-picker select").selectOption(A);
await page.getByText("Basis: economics run").waitFor();
await toPanel();
await page.screenshot({ path: out + "/02-cockpit-economics-matter-data.png" });

await page.goto(`http://localhost:3000/matters/${A}`, { waitUntil: "networkidle" });
await page.getByRole("tab", { name: "Economics" }).click();
await page.locator(".eo-panel").waitFor();
await page.evaluate(() => document.querySelector('[role="tablist"]')?.scrollIntoView({ block: "start" }));
await pause(800);
await page.screenshot({ path: out + "/03-matter-economics-tab.png" });
await toPanel("start");
await page.screenshot({ path: out + "/04-matter-waterfall.png" });
await page.getByRole("button", { name: /^Total E&O:/ }).click();
await page.locator(".eo-detail").waitFor();
await toPanel("end");
await page.screenshot({ path: out + "/05-matter-bar-detail-clause.png" });
await page.getByRole("button", { name: /^Disputed:/ }).click();
await pause(900);
await page.screenshot({ path: out + "/06-matter-disputed-not-determinable.png" });
await page.getByRole("button", { name: "Close detail" }).click();
await pause(600);

await page.goto(`http://localhost:3000/matters/${B}`, { waitUntil: "networkidle" });
await page.getByRole("tab", { name: "Economics" }).click();
await page.locator(".eo-panel").waitFor();
await toPanel("start");
await page.screenshot({ path: out + "/07-matter-missing-data.png" });
await page.getByRole("button", { name: /^Flex risk:/ }).click();
await toPanel("end");
await page.screenshot({ path: out + "/08-missing-data-detail.png" });
await pause(800);
const v = page.video(); await ctx.close(); await browser.close();
console.log(await v.path());
