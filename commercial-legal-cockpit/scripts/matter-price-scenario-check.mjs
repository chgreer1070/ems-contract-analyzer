/**
 * CT-04 cockpit checks: price-scenario route guards, input validation, and no persistence.
 */
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import path from "node:path";
import ts from "typescript";
import {
  MatterReadingError,
  parsePriceScenarioInputs,
  projectReadingCitations,
} from "../lib/matterDocumentReading.mjs";

const route = readFileSync("app/api/matters/[id]/reading/price-scenario/route.ts", "utf8");
const panel = readFileSync("components/MatterDocumentReading.tsx", "utf8");
const helperSource = readFileSync("lib/matterDocumentReading.mjs", "utf8");
const client = readFileSync("lib/contracttwinCoreClient.ts", "utf8");

assert.match(route, /requireMatterAccess/);
assert.match(route, /relianceRecord: false/);
assert.match(route, /approval: false/);
assert.match(route, /runPriceScenario/);
assert.match(route, /parsePriceScenarioInputs/);
assert.match(route, /Request exceeds 16 KiB|MATTER_READING_LIMITS|readMatterReadingBody/);
assert.match(route, /The source documents changed during reading/);
assert.doesNotMatch(route, /insert into|update\s+documents|delete\s+from|analysis_runs|decision_requests|LEGAL_RELIANCE_ENABLED/i);
assert.doesNotMatch(route, /MatterReadingSnapshots|saveSnapshot|append_audit|repository\.save/i);
assert.match(client, /\/v1\/price-scenarios/);
assert.match(helperSource, /parsePriceScenarioInputs/);
assert.match(panel, /Check a price increase/);
assert.match(panel, /Temporary scenario only/);
assert.match(panel, /result\.assumptionLabel/);
assert.match(panel, /result\.scenarioNote/);
assert.match(panel, /Cannot be determined/);
assert.match(panel, /\/api\/matters\/\$\{matterId\}\/reading\/price-scenario/);
assert.match(panel, /data-testid="matter-reading-price-scenario"/);
assert.match(panel, /priceScenarioGenerationRef/);
assert.match(panel, /current === "price-scenario" \? null : current/);
assert.doesNotMatch(panel, /Math\.(?:round|floor|ceil)|toFixed\(/);
assert.doesNotMatch(panel, /contractUnitPrice\s*[\+\-\*]/);
assert.doesNotMatch(panel, /proposedUnitPrice\s*[\+\-\*]/);

assert.deepEqual(parsePriceScenarioInputs({ product: "NW-100", proposedIncreasePercent: "2" }), {
  product: "NW-100",
  proposedIncreasePercent: "2",
  quantity: null,
});
assert.deepEqual(parsePriceScenarioInputs({ product: "NW-100", proposedIncreasePercent: 5, quantity: 10000 }), {
  product: "NW-100",
  proposedIncreasePercent: "5",
  quantity: 10000,
});
for (const bad of ["", -1, "abc", 101, true]) {
  assert.throws(
    () => parsePriceScenarioInputs({ product: "NW-100", proposedIncreasePercent: bad }),
    (error) => error instanceof MatterReadingError && error.status === 400,
  );
}
for (const bad of [0, -3, 1.5, "1.5", "-1"]) {
  assert.throws(
    () => parsePriceScenarioInputs({ product: "NW-100", proposedIncreasePercent: "2", quantity: bad }),
    (error) => error instanceof MatterReadingError && error.status === 400,
  );
}
assert.throws(
  () => parsePriceScenarioInputs({ product: "", proposedIncreasePercent: "2" }),
  (error) => error instanceof MatterReadingError && error.status === 400,
);

const fixturesDir = path.resolve("..", "contracttwin", "tests", "fixtures");
const harborlineBaseText = readFileSync(path.join(fixturesDir, "harborline_msa.txt"), "utf8");
const harborlineAmendmentText = readFileSync(path.join(fixturesDir, "harborline_amendment_1.txt"), "utf8");
const msaId = "11111111-1111-4111-8111-111111111111";
const amendId = "22222222-2222-4222-8222-222222222222";
const otherMatterDoc = "33333333-3333-4333-8333-333333333333";
const sha256 = (text) => createHash("sha256").update(text).digest("hex");

const require = createRequire(import.meta.url);
function loadTs(relativePath, mocks) {
  const code = ts.transpileModule(readFileSync(relativePath, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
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

const { POST: postPriceScenario } = loadTs("app/api/matters/[id]/reading/price-scenario/route.ts", {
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
    runPriceScenario: async (_url, body) => {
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
  const res = await postPriceScenario(
    new Request(`http://local/api/matters/${matterId}/reading/price-scenario`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
    { params: Promise.resolve({ id: matterId }) },
  );
  return { status: res.status, body: await res.json() };
};

mockScenario = {
  determination: "supported",
  status: "Within stated cap",
  reason: null,
  product: "NW-100",
  proposed_increase_percent: "2",
  quantity: null,
  contract_unit_price: "USD 12.40",
  proposed_unit_price: "USD 12.6480",
  maximum_unit_price: "USD 12.7720",
  difference: "USD -0.1240",
  cap_percent: "3",
  proposed_revenue_increase: null,
  revenue_increase_at_cap: null,
  amount_above_cap: null,
  price_citation: {
    document_id: "doc-base",
    document_name: "harborline_msa.txt",
    section: "2.1",
    quote: "2.1 Unit Prices. The unit price for product NW-100 is USD 12.40 per unit.",
  },
  cap_citation: {
    document_id: "doc-base",
    document_name: "harborline_msa.txt",
    section: "2.3",
    quote: "2.3 Adjustment Cap. Any annual price adjustment shall not exceed three percent (3%) of the prior unit price.",
  },
  assumption_label: 'Assumption — "Your inputs, not from the contract"',
  scenario_note: "One annual adjustment, treating the cited contract price as the prior unit price. Revenue only, not margin. Not a price change, a notice, or an approval.",
  notice_pointer: "Price-notice dates stay on the existing notice calendar. This scenario does not recalculate notice dates.",
  reliance_record: false,
  approval: false,
};

queries = [];
const ok = await call("synthetic-matter", {
  baseDocumentId: msaId,
  amendmentDocumentIds: [],
  product: "NW-100",
  proposedIncreasePercent: "2",
});
assert.equal(ok.status, 200);
assert.equal(ok.body.ok, true);
assert.equal(ok.body.relianceRecord, false);
assert.equal(ok.body.approval, false);
assert.equal(ok.body.scenario.status, "Within stated cap");
assert.equal(ok.body.scenario.proposedUnitPrice, "USD 12.6480");
assert.equal(ok.body.scenario.assumptionLabel, 'Assumption — "Your inputs, not from the contract"');
assert.ok(queries.every((sql) => /^\s*select\b/i.test(sql) && !/\b(insert|update|delete)\b/i.test(sql)));
assert.equal(lastServiceBody.product, "NW-100");
assert.equal(lastServiceBody.proposed_increase_percent, "2");
assert.equal(lastServiceBody.quantity, null);

const withQty = await call("synthetic-matter", {
  baseDocumentId: msaId,
  amendmentDocumentIds: [amendId],
  product: "NW-100",
  proposedIncreasePercent: "5",
  quantity: "10000",
});
assert.equal(withQty.status, 200);
assert.equal(lastServiceBody.quantity, 10000);
assert.equal(lastServiceBody.amendments.length, 1);

for (const payload of [
  { baseDocumentId: msaId, amendmentDocumentIds: [], product: "NW-100", proposedIncreasePercent: "" },
  { baseDocumentId: msaId, amendmentDocumentIds: [], product: "NW-100", proposedIncreasePercent: "-1" },
  { baseDocumentId: msaId, amendmentDocumentIds: [], product: "NW-100", proposedIncreasePercent: "101" },
  { baseDocumentId: msaId, amendmentDocumentIds: [], product: "NW-100", proposedIncreasePercent: "2", quantity: "0" },
  { baseDocumentId: msaId, amendmentDocumentIds: [], product: "NW-100", proposedIncreasePercent: "2", quantity: "1.5" },
  { baseDocumentId: msaId, amendmentDocumentIds: [], product: "", proposedIncreasePercent: "2" },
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
  proposedIncreasePercent: "2",
});
assert.equal(unknown.status, 400);
assert.match(unknown.body.error, /Unknown product/);

const signedOut = await call("signed-out-matter", {
  baseDocumentId: msaId,
  amendmentDocumentIds: [],
  product: "NW-100",
  proposedIncreasePercent: "2",
});
assert.equal(signedOut.status, 401);

const unauthorized = await call("unauthorized-matter", {
  baseDocumentId: msaId,
  amendmentDocumentIds: [],
  product: "NW-100",
  proposedIncreasePercent: "2",
});
assert.equal(unauthorized.status, 403);

const crossMatter = await call("synthetic-matter", {
  baseDocumentId: otherMatterDoc,
  amendmentDocumentIds: [],
  product: "NW-100",
  proposedIncreasePercent: "2",
});
assert.equal(crossMatter.status, 404);
assert.doesNotMatch(JSON.stringify(crossMatter.body), /USD 12\.40|Harborline|prior unit price/);

const projected = projectReadingCitations(
  [{ document_id: "doc-base", document_name: "harborline_msa.txt", section: "2.1", quote: "quote" }],
  [{ id: msaId, filename: "harborline_msa.txt", serviceName: "harborline_msa.txt" }],
);
assert.equal(projected[0].originalFilename, "harborline_msa.txt");
assert.equal(projected[0].sourceDocumentId, msaId);

console.log("PASS matter-price-scenario-check");
