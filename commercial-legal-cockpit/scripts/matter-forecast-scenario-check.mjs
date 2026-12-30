/**
 * CT-05 cockpit checks: forecast-scenario route guards, input validation, and no persistence.
 */
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import path from "node:path";
import ts from "typescript";
import {
  MatterReadingError,
  parseForecastScenarioInputs,
  projectReadingCitations,
} from "../lib/matterDocumentReading.mjs";

const route = readFileSync("app/api/matters/[id]/reading/forecast-scenario/route.ts", "utf8");
const panel = readFileSync("components/MatterDocumentReading.tsx", "utf8");
const helperSource = readFileSync("lib/matterDocumentReading.mjs", "utf8");
const client = readFileSync("lib/contracttwinCoreClient.ts", "utf8");

assert.match(route, /requireMatterAccess/);
assert.match(route, /relianceRecord: false/);
assert.match(route, /approval: false/);
assert.match(route, /runForecastScenario/);
assert.match(route, /parseForecastScenarioInputs/);
assert.match(route, /Request exceeds 16 KiB|MATTER_READING_LIMITS|readMatterReadingBody/);
assert.match(route, /The source documents changed during reading/);
assert.doesNotMatch(route, /insert into|update\s+documents|delete\s+from|analysis_runs|decision_requests|LEGAL_RELIANCE_ENABLED/i);
assert.doesNotMatch(route, /MatterReadingSnapshots|saveSnapshot|append_audit|repository\.save/i);
assert.match(client, /\/v1\/forecast-scenarios/);
assert.match(helperSource, /parseForecastScenarioInputs/);
assert.match(panel, /Check a forecast reduction/);
assert.match(panel, /Temporary scenario only/);
assert.match(panel, /result\.assumptionLabel/);
assert.match(panel, /result\.scenarioNote/);
assert.match(panel, /Cannot be determined/);
assert.match(panel, /\/api\/matters\/\$\{matterId\}\/reading\/forecast-scenario/);
assert.match(panel, /data-testid="matter-reading-forecast-scenario"/);
assert.match(panel, /forecastScenarioGenerationRef/);
assert.match(panel, /current === "forecast-scenario" \? null : current/);
assert.doesNotMatch(panel, /Math\.(?:round|floor|ceil)|toFixed\(/);
assert.doesNotMatch(panel, /forecastRevenueRemoved\s*[\+\-\*]/);
assert.doesNotMatch(panel, /combinedEoValue\s*[\+\-\*]/);
assert.match(panel, /Check a price increase[\s\S]*Check a forecast reduction[\s\S]*matter-reading-fact/);
// Forecast product entry must work without an extracted unit price (free text + optional SKU list).
assert.match(panel, /requireUnitPrice:\s*false/);
assert.match(panel, /data-testid="forecast-scenario-product"/);
assert.match(panel, /list="forecast-scenario-product-options"/);
assert.match(panel, /Enter a product \(for example NW-100\)/);
assert.match(panel, /data-testid="forecast-scenario-standard-cost"/);
assert.match(panel, /data-testid="forecast-scenario-purchase-days"/);
assert.match(panel, /data-testid="forecast-scenario-standard-status"/);
assert.match(panel, /data-testid="forecast-scenario-standard-value"/);
assert.match(panel, /data-testid="forecast-scenario-standard-withheld"/);
assert.match(route, /standard_materials_actual_cost_usd/);
assert.match(route, /purchase_to_demand_days/);
assert.match(route, /standardMaterialsStatus/);
assert.doesNotMatch(panel, /standardMaterialsValue\s*[\+\-\*]/);
assert.doesNotMatch(
  panel,
  /data-testid="forecast-scenario-product"[\s\S]*?disabled=\{products\.length === 0\}/,
);

assert.deepEqual(
  parseForecastScenarioInputs({
    product: "NW-100",
    forecastUnits: "10000",
    proposedReductionUnits: "1500",
    timing: "outside_firm_period",
  }),
  {
    product: "NW-100",
    forecastUnits: 10000,
    proposedReductionUnits: 1500,
    timing: "outside_firm_period",
    uniqueMaterialsActualCostUsd: null,
    finishedGoodsUnits: null,
    standardMaterialsActualCostUsd: null,
    purchaseToDemandDays: null,
  },
);
assert.deepEqual(
  parseForecastScenarioInputs({
    product: "NW-100",
    forecastUnits: 10000,
    proposedReductionUnits: 3000,
    timing: "outside_firm_period",
    uniqueMaterialsActualCostUsd: "4500.00",
    finishedGoodsUnits: 400,
  }),
  {
    product: "NW-100",
    forecastUnits: 10000,
    proposedReductionUnits: 3000,
    timing: "outside_firm_period",
    uniqueMaterialsActualCostUsd: "4500.00",
    finishedGoodsUnits: 400,
    standardMaterialsActualCostUsd: null,
    purchaseToDemandDays: null,
  },
);
assert.deepEqual(
  parseForecastScenarioInputs({
    product: "NW-100",
    forecastUnits: 10000,
    proposedReductionUnits: 3000,
    timing: "outside_firm_period",
    standardMaterialsActualCostUsd: "3000.00",
    purchaseToDemandDays: 45,
  }),
  {
    product: "NW-100",
    forecastUnits: 10000,
    proposedReductionUnits: 3000,
    timing: "outside_firm_period",
    uniqueMaterialsActualCostUsd: null,
    finishedGoodsUnits: null,
    standardMaterialsActualCostUsd: "3000.00",
    purchaseToDemandDays: 45,
  },
);
assert.deepEqual(
  parseForecastScenarioInputs({
    product: "NW-100",
    forecastUnits: 10000,
    proposedReductionUnits: 3000,
    timing: "outside_firm_period",
    standardMaterialsActualCostUsd: "0",
    purchaseToDemandDays: 0,
  }),
  {
    product: "NW-100",
    forecastUnits: 10000,
    proposedReductionUnits: 3000,
    timing: "outside_firm_period",
    uniqueMaterialsActualCostUsd: null,
    finishedGoodsUnits: null,
    standardMaterialsActualCostUsd: "0",
    purchaseToDemandDays: 0,
  },
);

for (const bad of [
  { product: "NW-100", forecastUnits: 0, proposedReductionUnits: 1, timing: "outside_firm_period" },
  { product: "NW-100", forecastUnits: "1.5", proposedReductionUnits: 1, timing: "outside_firm_period" },
  { product: "NW-100", forecastUnits: 10000, proposedReductionUnits: 0, timing: "outside_firm_period" },
  { product: "NW-100", forecastUnits: 10000, proposedReductionUnits: 10001, timing: "outside_firm_period" },
  { product: "NW-100", forecastUnits: 10000, proposedReductionUnits: 1000, timing: "sometime" },
  { product: "NW-100", forecastUnits: 10000, proposedReductionUnits: 1000, timing: "outside_firm_period", uniqueMaterialsActualCostUsd: "-1" },
  { product: "NW-100", forecastUnits: 10000, proposedReductionUnits: 1000, timing: "outside_firm_period", uniqueMaterialsActualCostUsd: "1.234" },
  { product: "NW-100", forecastUnits: 10000, proposedReductionUnits: 3000, timing: "outside_firm_period", finishedGoodsUnits: 3001 },
  { product: "NW-100", forecastUnits: 10000, proposedReductionUnits: 3000, timing: "outside_firm_period", standardMaterialsActualCostUsd: "-1" },
  { product: "NW-100", forecastUnits: 10000, proposedReductionUnits: 3000, timing: "outside_firm_period", standardMaterialsActualCostUsd: "1.234" },
  { product: "NW-100", forecastUnits: 10000, proposedReductionUnits: 3000, timing: "outside_firm_period", standardMaterialsActualCostUsd: "EUR 3000" },
  { product: "NW-100", forecastUnits: 10000, proposedReductionUnits: 3000, timing: "outside_firm_period", purchaseToDemandDays: -1 },
  { product: "NW-100", forecastUnits: 10000, proposedReductionUnits: 3000, timing: "outside_firm_period", purchaseToDemandDays: "45.5" },
  { product: "NW-100", forecastUnits: 10000, proposedReductionUnits: 3000, timing: "outside_firm_period", purchaseToDemandDays: "abc" },
  { product: "", forecastUnits: 10000, proposedReductionUnits: 1000, timing: "outside_firm_period" },
]) {
  assert.throws(
    () => parseForecastScenarioInputs(bad),
    (error) => error instanceof MatterReadingError && error.status === 400,
  );
}

const fixturesDir = path.resolve("..", "contracttwin", "tests", "fixtures");
const harborlineBaseText = readFileSync(path.join(fixturesDir, "harborline_msa.txt"), "utf8");
const harborlineAmendmentText = readFileSync(path.join(fixturesDir, "harborline_amendment_1.txt"), "utf8");
const msaId = "11111111-1111-4111-8111-111111111111";
const amendId = "22222222-2222-4222-8222-222222222222";
const otherMatterDoc = "33333333-3333-4333-8333-333333333333";
const sha256 = (text) => createHash("sha256").update(text).digest("hex");

const require = createRequire(import.meta.url);
function loadTs(relativePath, mocks, jsx) {
  const code = ts.transpileModule(readFileSync(relativePath, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx },
  }).outputText;
  const mod = { exports: {} };
  new Function("require", "module", "exports", code)((name) => (name in mocks ? mocks[name] : require(name)), mod, mod.exports);
  return mod.exports;
}

const helpers = await import("../lib/matterDocumentReading.mjs");
class ContractTwinRequestError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "ContractTwinRequestError";
    this.status = status;
  }
}

let queries = [];
let blobTexts = {};
let storedRows = [];
let lastServiceBody = null;
let mockScenario = null;

const { POST: postForecastScenario } = loadTs("app/api/matters/[id]/reading/forecast-scenario/route.ts", {
  "@/lib/access": {
    accessErrorResponse: (error) => {
      if (error && error.statusCode === 401) return Response.json({ ok: false, error: "Sign in required." }, { status: 401 });
      if (error && error.statusCode === 403) return Response.json({ ok: false, error: "Not allowed." }, { status: 403 });
      return null;
    },
    requireMatterAccess: async (_request, matterId) => {
      if (matterId === "unauthorized-matter") {
        const error = new Error("forbidden");
        error.statusCode = 403;
        throw error;
      }
      if (matterId === "signed-out-matter") {
        const error = new Error("unauthorized");
        error.statusCode = 401;
        throw error;
      }
    },
  },
  "@/lib/db": {
    databaseConfigured: () => true,
    query: async (sql, [_matter, ids]) => {
      queries.push(sql);
      return { rows: structuredClone(storedRows.filter((row) => ids.includes(row.id))) };
    },
  },
  "@/lib/matterDocumentReading.mjs": helpers,
  "@/lib/documentExtraction": {
    extractDocument: async (bytes) => ({
      method: "PLAIN_TEXT",
      canonicalText: Buffer.from(bytes).toString("utf8"),
      warnings: [],
    }),
  },
  "@/lib/matterDocxOperativeText": {
    extractMatterDocxOperativeText: async () => {
      throw new helpers.MatterReadingError("Word extract is covered elsewhere.", 400);
    },
  },
  "@/lib/safeErrors": { internalErrorResponse: (error) => { throw error; } },
  "@vercel/blob": { get: async (pathname) => ({ statusCode: 200, stream: new Response(blobTexts[pathname]).body }) },
  "@/lib/contracttwinCoreClient": {
    ContractTwinRequestError,
    runForecastScenario: async (_url, body) => {
      lastServiceBody = body;
      if (typeof mockScenario === "function") return mockScenario(body);
      return mockScenario;
    },
  },
});

process.env.CONTRACTTWIN_CORE_URL = "http://unused.test";
process.env.CONTRACTTWIN_API_KEY = "synthetic-test";

blobTexts = {
  [msaId]: harborlineBaseText,
  [amendId]: harborlineAmendmentText,
};
storedRows = [
  [msaId, "harborline_msa.txt", "MSA", harborlineBaseText],
  [amendId, "harborline_amendment_1.txt", "AMENDMENT", harborlineAmendmentText],
].map(([id, filename, document_type, text]) => ({
  id,
  filename,
  document_type,
  extraction_method: "PLAIN_TEXT",
  extraction_status: "EXTRACTED",
  integrity_status: "SERVER_VERIFIED",
  security_scan_status: "CLEAN",
  deletion_status: "ACTIVE",
  source_status: "EXECUTED",
  blob_pathname: id,
  mime_type: "text/plain",
  server_sha256: sha256(text),
}));

const call = async (matterId, payload) => {
  const res = await postForecastScenario(
    new Request(`http://local/api/matters/${matterId}/reading/forecast-scenario`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
    { params: Promise.resolve({ id: matterId }) },
  );
  return { status: res.status, body: await res.json() };
};

mockScenario = {
  determination: "supported",
  status: "Within stated flexibility",
  reason: null,
  product: "NW-100",
  forecast_units: "10000",
  proposed_reduction_units: "1500",
  timing: "outside_firm_period",
  firm_period_days: 90,
  flexibility_percent: "20",
  allowed_reduction_units: "2000",
  reduction_within_flexibility: "1500",
  reduction_beyond_flexibility: "0",
  remaining_forecast_units: "8500",
  contract_unit_price: "USD 12.40",
  forecast_revenue_removed: "USD 18,600.00",
  revenue_beyond_flexibility: "USD 0.00",
  unique_materials_value: null,
  finished_goods_value: null,
  combined_eo_value: null,
  eo_trigger_met: false,
  eo_trigger_note: "The cited E&O trigger is not met by this reduction.",
  standard_materials_note: "Standard materials: not calculated",
  standard_materials_status: null,
  standard_materials_window_days: null,
  standard_materials_value: null,
  standard_materials_withheld_reason: null,
  price_withheld_reason: null,
  eo_withheld_reason: null,
  flexibility_citation: {
    document_id: "doc-base",
    document_name: "harborline_msa.txt",
    section: "3.3",
    quote: "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%).",
  },
  firm_period_citation: {
    document_id: "doc-base",
    document_name: "harborline_msa.txt",
    section: "1.2",
    quote: '1.2 "Firm Period" means the first ninety (90) days of the then-current rolling forecast.',
  },
  ncnr_purchase_citation: null,
  price_citation: {
    document_id: "doc-base",
    document_name: "harborline_msa.txt",
    section: "2.1",
    quote: "2.1 Unit Prices. The unit price for product NW-100 is USD 12.40 per unit.",
  },
  eo_citation: null,
  standard_materials_citation: {
    document_id: "doc-base",
    document_name: "harborline_msa.txt",
    section: "4.2",
    quote: "4.2 Standard Materials.",
  },
  assumption_label: 'Assumption — "Your inputs, not from the contract"',
  scenario_note:
    "One reduction to the forecast outside the Firm Period. Forecast revenue removed and E&O inventory value are separate figures. Not a claim, a notice, or an approval.",
  notice_pointer: "E&O notice dates stay on the existing notice calendar. This scenario does not recalculate notice dates.",
  reliance_record: false,
  approval: false,
};

const supportedScenario = mockScenario;
queries = [];
const ok = await call("synthetic-matter", {
  baseDocumentId: msaId,
  amendmentDocumentIds: [],
  product: "NW-100",
  forecastUnits: "10000",
  proposedReductionUnits: "1500",
  timing: "outside_firm_period",
});
assert.equal(ok.status, 200);
assert.equal(ok.body.ok, true);
assert.equal(ok.body.relianceRecord, false);
assert.equal(ok.body.approval, false);
assert.equal(ok.body.scenario.status, "Within stated flexibility");
assert.equal(ok.body.scenario.allowedReductionUnits, "2000");
assert.equal(ok.body.scenario.assumptionLabel, 'Assumption — "Your inputs, not from the contract"');
assert.ok(queries.every((sql) => /^\s*select\b/i.test(sql) && !/\b(insert|update|delete)\b/i.test(sql)));
assert.equal(lastServiceBody.product, "NW-100");
assert.equal(lastServiceBody.forecast_units, 10000);
assert.equal(lastServiceBody.proposed_reduction_units, 1500);
assert.equal(lastServiceBody.timing, "outside_firm_period");

const withInventory = await call("synthetic-matter", {
  baseDocumentId: msaId,
  amendmentDocumentIds: [amendId],
  product: "NW-100",
  forecastUnits: "10000",
  proposedReductionUnits: "3000",
  timing: "outside_firm_period",
  uniqueMaterialsActualCostUsd: "4500.00",
  finishedGoodsUnits: "400",
});
assert.equal(withInventory.status, 200);
assert.equal(lastServiceBody.unique_materials_actual_cost_usd, "4500.00");
assert.equal(lastServiceBody.finished_goods_units, 400);
assert.equal(lastServiceBody.amendments.length, 1);

const withStandardMaterials = await call("synthetic-matter", {
  baseDocumentId: msaId,
  amendmentDocumentIds: [amendId],
  product: "NW-100",
  forecastUnits: "10000",
  proposedReductionUnits: "3000",
  timing: "outside_firm_period",
  uniqueMaterialsActualCostUsd: "4500.00",
  finishedGoodsUnits: "400",
  standardMaterialsActualCostUsd: "3000.00",
  purchaseToDemandDays: "45",
});
assert.equal(withStandardMaterials.status, 200);
assert.equal(lastServiceBody.standard_materials_actual_cost_usd, "3000.00");
assert.equal(lastServiceBody.purchase_to_demand_days, 45);

for (const payload of [
  { baseDocumentId: msaId, amendmentDocumentIds: [], product: "NW-100", forecastUnits: "0", proposedReductionUnits: "1", timing: "outside_firm_period" },
  { baseDocumentId: msaId, amendmentDocumentIds: [], product: "NW-100", forecastUnits: "10000", proposedReductionUnits: "10001", timing: "outside_firm_period" },
  { baseDocumentId: msaId, amendmentDocumentIds: [], product: "NW-100", forecastUnits: "10000", proposedReductionUnits: "1000", timing: "missing" },
  {
    baseDocumentId: msaId,
    amendmentDocumentIds: [],
    product: "NW-100",
    forecastUnits: "10000",
    proposedReductionUnits: "3000",
    timing: "outside_firm_period",
    finishedGoodsUnits: "3001",
  },
  {
    baseDocumentId: msaId,
    amendmentDocumentIds: [],
    product: "NW-100",
    forecastUnits: "10000",
    proposedReductionUnits: "3000",
    timing: "outside_firm_period",
    standardMaterialsActualCostUsd: "-1",
    purchaseToDemandDays: "45",
  },
  {
    baseDocumentId: msaId,
    amendmentDocumentIds: [],
    product: "NW-100",
    forecastUnits: "10000",
    proposedReductionUnits: "3000",
    timing: "outside_firm_period",
    standardMaterialsActualCostUsd: "3000.00",
    purchaseToDemandDays: "45.5",
  },
  { baseDocumentId: msaId, amendmentDocumentIds: [], product: "", forecastUnits: "10000", proposedReductionUnits: "1000", timing: "outside_firm_period" },
]) {
  const bad = await call("synthetic-matter", payload);
  assert.equal(bad.status, 400, JSON.stringify(payload));
  assert.equal(bad.body.ok, false);
  assert.equal("scenario" in bad.body, false);
}

mockScenario = async () => {
  throw new ContractTwinRequestError("Unknown product: NW-999.", 400);
};
const unknown = await call("synthetic-matter", {
  baseDocumentId: msaId,
  amendmentDocumentIds: [],
  product: "NW-999",
  forecastUnits: "10000",
  proposedReductionUnits: "1000",
  timing: "outside_firm_period",
});
assert.equal(unknown.status, 400);
assert.match(unknown.body.error, /Unknown product/);

const signedOut = await call("signed-out-matter", {
  baseDocumentId: msaId,
  amendmentDocumentIds: [],
  product: "NW-100",
  forecastUnits: "10000",
  proposedReductionUnits: "1000",
  timing: "outside_firm_period",
});
assert.equal(signedOut.status, 401);

const unauthorized = await call("unauthorized-matter", {
  baseDocumentId: msaId,
  amendmentDocumentIds: [],
  product: "NW-100",
  forecastUnits: "10000",
  proposedReductionUnits: "1000",
  timing: "outside_firm_period",
});
assert.equal(unauthorized.status, 403);

const crossMatter = await call("synthetic-matter", {
  baseDocumentId: otherMatterDoc,
  amendmentDocumentIds: [],
  product: "NW-100",
  forecastUnits: "10000",
  proposedReductionUnits: "1000",
  timing: "outside_firm_period",
});
assert.equal(crossMatter.status, 404);
assert.doesNotMatch(JSON.stringify(crossMatter.body), /USD 12\.40|Harborline|Firm Period/);

const projected = projectReadingCitations(
  [{ document_id: "doc-base", document_name: "harborline_msa.txt", section: "3.3", quote: "quote" }],
  [{ id: msaId, filename: "harborline_msa.txt", serviceName: "harborline_msa.txt" }],
);
assert.equal(projected[0].originalFilename, "harborline_msa.txt");
assert.equal(projected[0].sourceDocumentId, msaId);

// Reason codes: each withheld figure reaches the browser with its code, reason, and source citation.
const capQuote = "9.1 Limitation of Liability. Customer's aggregate liability shall not exceed USD 10,000.00.";
const heldEvidence = {
  document_id: "doc-base",
  document_name: `source-${msaId}`,
  document_sha256: "a".repeat(64),
  clause_id: "clause-9",
  section: "9.1",
  quote: capQuote,
  start: 100,
  end: 100 + capQuote.length,
  use: "withheld",
  shape_id: null,
  shape_version: null,
  roles: [],
};
const determination = (name, fields) => ({
  determination: name, outcome: "supported", value: "90", unit: "days", reason_code: null, reason: null, blocked_by: [], evidence: [], ...fields,
});
mockScenario = {
  ...supportedScenario,
  eo_trigger_met: null,
  registry_version: "forecast-clause-registry-1.2.0",
  clause_determinations: [
    determination("firm_period_duration", {}),
    determination("eo_inventory_valuation", {
      outcome: "withheld", value: null, unit: null, reason_code: "LIABILITY_LIMIT", reason: "A liability limit in Section 9.1 may apply.", evidence: [heldEvidence],
    }),
    determination("standard_materials_window", {
      outcome: "withheld", value: null, unit: null, reason_code: "UNSUPPORTED_SHAPE", reason: "This depends on a withheld term.", blocked_by: ["forecast_reduction_flexibility"],
    }),
    determination("unit_price", {
      outcome: "withheld", value: null, unit: null, reason_code: "AMBIGUOUS_SHAPE", reason: "More than one price applies.",
      evidence: [{ ...heldEvidence, section: "2.1", quote: "Two prices.", start: null, end: null, location_note: "Not in exactly one place." }],
    }),
  ],
};
const scenarioInputs = {
  baseDocumentId: msaId, amendmentDocumentIds: [], product: "NW-100", forecastUnits: "10000", proposedReductionUnits: "3000", timing: "outside_firm_period",
};
const held = await call("synthetic-matter", scenarioInputs);
assert.equal(held.status, 200);
assert.equal(held.body.relianceRecord, false);
assert.equal(held.body.approval, false);
assert.equal(held.body.scenario.registryVersion, "forecast-clause-registry-1.2.0");
assert.deepEqual(held.body.scenario.withheldDeterminations, [
  {
    determination: "eo_inventory_valuation",
    reasonCode: "LIABILITY_LIMIT",
    reason: "A liability limit in Section 9.1 may apply.",
    blockedBy: [],
    citations: [{ quote: capQuote, section: "9.1", originalFilename: "harborline_msa.txt", sourceDocumentId: msaId, start: 100, end: 100 + capQuote.length, locationNote: null }],
  },
  {
    determination: "standard_materials_window",
    reasonCode: "UNSUPPORTED_SHAPE",
    reason: "This depends on a withheld term.",
    blockedBy: ["forecast_reduction_flexibility"],
    citations: [],
  },
  {
    determination: "unit_price",
    reasonCode: "AMBIGUOUS_SHAPE",
    reason: "More than one price applies.",
    blockedBy: [],
    citations: [{ quote: "Two prices.", section: "2.1", originalFilename: "harborline_msa.txt", sourceDocumentId: msaId, start: null, end: null, locationNote: "Not in exactly one place." }],
  },
]);
// An unknown E&O trigger stays null on its way to the browser. It never turns into "not met".
assert.equal(held.body.scenario.eoTriggerMet, null);
// A reading service that predates the clause registry has no determinations to show.
mockScenario = supportedScenario;
assert.deepEqual((await call("synthetic-matter", scenarioInputs)).body.scenario.withheldDeterminations, []);

// The panel renders them: withheld list, code, reason, dependency, quote, and source.
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const { WithheldDeterminations } = loadTs("components/WithheldDeterminations.tsx", {}, ts.JsxEmit.ReactJSX);
const markup = renderToStaticMarkup(React.createElement(WithheldDeterminations, { items: held.body.scenario.withheldDeterminations }));
for (const shown of ["LIABILITY_LIMIT", "UNSUPPORTED_SHAPE", "E&amp;O inventory value", "Standard-materials window", "Depends on: Forecast flexibility", "harborline_msa.txt", "Section 9.1", "characters 100–", "Limitation of Liability", "Unit price", "AMBIGUOUS_SHAPE", "Not in exactly one place."]) {
  assert.ok(markup.includes(shown), `${shown} missing from ${markup}`);
}
assert.equal(renderToStaticMarkup(React.createElement(WithheldDeterminations, { items: [] })), "");
assert.match(panel, /<WithheldDeterminations items=\{result\.withheldDeterminations \?\? \[\]\} \/>/);

console.log("PASS matter-forecast-scenario-check");
