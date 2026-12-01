// Disputed E&O walk. Part 1 is the real dev server in demo mode with no stubs.
// Part 2 stubs only the auth/database HTTP layer (no local Entra SSO or PostgreSQL),
// using synthetic records. Amounts are produced by the real lib/eoWaterfall.ts derivation.
import { chromium } from "playwright";
import { buildSync } from "esbuild";
const out = "/workspace/proto-bot/builds/eo-waterfall-matter-data/disputed";
const code = buildSync({ stdin: { contents: `export * from './lib/eoWaterfall'; export { calculateEconomics } from './lib/economics';`, resolveDir: process.cwd(), loader: "ts" }, bundle: true, write: false, format: "esm", platform: "node", alias: { "@": process.cwd() } }).outputFiles[0].text;
const { deriveEoWaterfall, calculateEconomics } = await import("data:text/javascript;base64," + Buffer.from(code).toString("base64"));

const A = "5f0c2a1e-7b3d-4c8e-9a10-0000000000a1", B = "5f0c2a1e-7b3d-4c8e-9a10-0000000000b2";
const inputs = { annualRevenue: 120000000, grossMarginPct: 8, paymentDays: 75, baselinePaymentDays: 45, carryingCostPct: 9, inventoryOnHand: 14000000, ncnrExposure: 6000000, forecastReductionPct: 60, warrantyRatePct: 0.5, terminationCoveragePct: 65, liabilityCap: 10000000, modeledClaim: 8000000 };
const econBase = [{ id: "e1b7c9d0-0000-4000-8000-00000000e001", agreement_version_id: "a0000000-0000-4000-8000-0000000000v2".replace("v2","02"), version_number: 2, version_label: "Synthetic working set", version_status: "WORKING", is_authoritative: false, inputs, outputs: calculateEconomics(inputs), formula_version: "ems-contract-economics (synthetic run)", review_status: "VALIDATED", reviewed_by: "synthetic-reviewer", reviewed_at: "2026-11-20T15:00:00Z", review_note: null, created_at: "2026-11-19T15:00:00Z" }];
const terms = [
  { id: "t1", document_id: "d1", filename: "SYNTHETIC-MSA.pdf", clause_family: "excess_obsolete_inventory", section_label: "Sec. 14.2 Excess and obsolete inventory", term_type: "ALLOCATION", party: "Customer", counterparty: "Manufacturer", normalized_statement: "Synthetic statement.", trigger_event: null, operational_owner: null, confidence: 0.9, review_status: "VALIDATED", review_note: null, exact_text: "Synthetic text.", page_number: 18, chunk_index: 3 },
  { id: "t2", document_id: "d1", filename: "SYNTHETIC-MSA.pdf", clause_family: "termination", section_label: "Sec. 21.4 Effect of termination", term_type: "REMEDY", party: "Customer", counterparty: "Manufacturer", normalized_statement: "Synthetic statement.", trigger_event: null, operational_owner: null, confidence: 0.8, review_status: "UNREVIEWED", review_note: null, exact_text: "Synthetic text.", page_number: 27, chunk_index: 9 }
];
const matterRow = (id, num, cust) => ({ id, matter_number: num, customer: cust, agreement_title: "Synthetic Manufacturing Services Agreement", region: "Americas", annual_revenue: 120000000, stage: "Negotiation", risk_level: "High", next_action: "Synthetic", owner_user_id: "synthetic-user", restricted: false, status: "ACTIVE", member_access: "EDIT" });
const workspace = (id, num, cust, withData) => ({ ok: true, principal: { name: "Synthetic Lawyer", role: "LAWYER", capabilities: [], canAttest: false }, permissions: {}, requestedSnapshotId: null, matter: matterRow(id, num, cust), documents: [], terms, dependencies: [], documentRelations: [], agreementVersions: [], findings: [], economicsRuns: withData ? econ : econBlank, decisions: [], snapshots: [], jobs: [], audit: [], legalHolds: [], purgeRequests: [], analysisRuns: [], analysisAttestations: [], graphReviewScopes: [] });

const econ = [{ ...econBase[0], inputs: { ...inputs, disputedEoAmount: 1500000 } }];
const econBlank = [{ ...econBase[0], id: "e1b7c9d0-0000-4000-8000-00000000e002" }];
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
  if (p.endsWith("/eo-waterfall")) { const has = p.includes(A); return json({ ok: true, waterfall: deriveEoWaterfall({ economicsRuns: has ? econ : econBlank, terms, findings: [] }) }); }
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

// Part 1: real dev server, demo mode, no stubs. The disputed input is validated by the real POST /api/economics.
await page.goto("http://localhost:3000/", { waitUntil: "networkidle" });
await page.locator("nav").getByRole("button", { name: "Economics" }).click();
await page.getByRole("heading", { name: "Contract economics simulator" }).waitFor();
const fill = async (label, v) => { await page.locator(".input-grid label").filter({ hasText: label }).locator("input").fill(String(v)); };
await fill("Inventory on hand", 14000000); await fill("NCNR commitments", 6000000);
await fill("Forecast reduction", 60); await fill("Termination recovery coverage", 65);
const disputedField = page.getByPlaceholder("Leave blank if not determinable");
await disputedField.fill("1500000");
await page.getByRole("button", { name: "Recalculate preview" }).click();
await page.getByText("Disputed E&O (recorded)").waitFor();
await disputedField.scrollIntoViewIfNeeded();
await page.evaluate(() => document.querySelector(".optional-input")?.scrollIntoView({ block: "center" }));
await pause(900);
await page.screenshot({ path: out + "/01-run-input-disputed-entered.png" });
await disputedField.fill("5000000");
await page.getByRole("button", { name: "Recalculate preview" }).click();
await page.getByText("cannot exceed the unrecovered").waitFor();
await page.evaluate(() => document.querySelector(".optional-input")?.scrollIntoView({ block: "center" }));
await pause(900);
await page.screenshot({ path: out + "/02-run-input-over-limit-rejected.png" });
await disputedField.fill("");
await page.getByRole("button", { name: "Recalculate preview" }).click();
await page.getByText("Not determinable from sources").first().waitFor();
await page.evaluate(() => document.querySelector(".optional-input")?.scrollIntoView({ block: "center" }));
await pause(900);
await page.screenshot({ path: out + "/03-run-input-blank-not-determinable.png" });

// Part 2: persistent-mode pages with the auth/database HTTP layer stubbed (synthetic records).
stub = true;
await page.goto(`http://localhost:3000/matters/${A}`, { waitUntil: "networkidle" });
await page.getByRole("tab", { name: "Economics" }).click();
await page.locator(".eo-panel").waitFor();
await page.getByText("Complete input assumptions and contract facts").click();
await page.evaluate(() => [...document.querySelectorAll("summary")].find(x => x.textContent.includes("Complete input assumptions"))?.scrollIntoView({ block: "start" }));
await pause(900);
await page.screenshot({ path: out + "/04-stored-run-inputs-with-disputed.png" });
await toPanel("start");
await page.screenshot({ path: out + "/05-waterfall-disputed-bar.png" });
await page.getByRole("button", { name: /^Disputed:/ }).click();
await page.locator(".eo-detail").waitFor();
await toPanel("end");
await page.screenshot({ path: out + "/06-disputed-bar-detail.png" });
await page.getByRole("button", { name: "Close detail" }).click();
await pause(500);
await page.goto(`http://localhost:3000/matters/${B}`, { waitUntil: "networkidle" });
await page.getByRole("tab", { name: "Economics" }).click();
await page.locator(".eo-panel").waitFor();
await page.getByRole("button", { name: /^Disputed:/ }).click();
await toPanel("end");
await page.screenshot({ path: out + "/07-blank-disputed-not-determinable.png" });
await pause(800);
const v = page.video(); await ctx.close(); await browser.close();
console.log(await v.path());
