import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import ts from "typescript";
import * as helpers from "../lib/matterDocumentReading.mjs";
import { MatterReadingError, buildMatterReadingRequest } from "../lib/matterDocumentReading.mjs";

const ready = (overrides = {}) => ({
  id: "00000000-0000-4000-8000-0000000000a1",
  filename: "sample-msa.txt",
  documentType: "MSA",
  extractionMethod: "PLAIN_TEXT",
  extractionStatus: "EXTRACTED",
  integrityStatus: "SERVER_VERIFIED",
  securityScanStatus: "CLEAN",
  deletionStatus: "ACTIVE",
  sourceStatus: "CURRENT",
  ...overrides,
});

const amendment = ready({
  id: "00000000-0000-4000-8000-0000000000a2",
  filename: "amendment-1.txt",
  documentType: "AMENDMENT",
  sourceStatus: "DRAFT",
});

function request(documents, chunks, baseDocumentId, amendmentDocumentIds = []) {
  return buildMatterReadingRequest({
    documents,
    chunksByDocumentId: new Map(chunks),
    baseDocumentId,
    amendmentDocumentIds,
  });
}

const reading = request(
  [ready(), amendment],
  [
    [ready().id, ["Payment is thirty (30) days."]],
    [amendment.id, ["Payment is forty-five (45) days."]],
  ],
  ready().id,
  [amendment.id],
);
assert.equal(reading.base.role, "base");
assert.equal(reading.base.text, "Payment is thirty (30) days.");
assert.equal(reading.amendments[0].text, "Payment is forty-five (45) days.");
assert.deepEqual(reading.notes, ["amendment-1.txt is still a draft."]);
assert.doesNotMatch(reading.notes.join("\n"), /confirmed earliest-to-latest|amendmentOrderConfirmed/);

const pdf = request(
  [ready({ extractionMethod: "PDF_TEXT", filename: "scan.pdf" })],
  [[ready().id, ["Page one.\n\nPage two."]]],
  ready().id,
);
assert.equal(pdf.base.text, "Page one.\n\nPage two.");
assert.match(pdf.notes[0], /does not prove layout, tables, or signatures/);

assert.throws(
  () => request(
    [ready({ extractionMethod: "DOCX_OOXML_EVIDENCE", filename: "redline.docx" })],
    [[ready().id, ["ignored"]]],
    ready().id,
  ),
  (error) => error instanceof MatterReadingError && /stay evidence/.test(error.message) && error.status === 409,
);

assert.throws(
  () => request([ready({ securityScanStatus: "QUARANTINED" })], [[ready().id, ["text"]]], ready().id),
  (error) => error instanceof MatterReadingError && /security scan/.test(error.message),
);

assert.throws(
  () => request([ready()], [[ready().id, ["CONTRACTTWIN_DOCX_EVIDENCE_V1\n{}"]]], ready().id),
  (error) => error instanceof MatterReadingError && /Word evidence was found/.test(error.message),
);

assert.throws(
  () => request([amendment], [[amendment.id, ["text"]]], amendment.id),
  (error) => error instanceof MatterReadingError && /base document must be the agreement/.test(error.message),
);

assert.throws(
  () => request([ready(), ready({ id: amendment.id, filename: "notes.txt", documentType: "OTHER" })], [[ready().id, ["a"]], [amendment.id, ["b"]]], ready().id, [amendment.id]),
  (error) => error instanceof MatterReadingError && /not an amendment/.test(error.message),
);

assert.throws(
  () => request([ready({ sourceStatus: "MYSTERY" })], [[ready().id, ["text"]]], ready().id),
  (error) => error instanceof MatterReadingError && /unknown source status/.test(error.message),
);

assert.throws(
  () => request([ready()], [[ready().id, ["text"]]], ready().id, [ready().id]),
  (error) => error instanceof MatterReadingError && /more than once/.test(error.message),
);

assert.throws(
  () => request([ready()], [[ready().id, ["text"]]], "missing"),
  (error) => error instanceof MatterReadingError && error.status === 404,
);

const route = readFileSync("app/api/matters/[id]/reading/route.ts", "utf8");
const deadlinesRoute = readFileSync("app/api/matters/[id]/reading/deadlines/route.ts", "utf8");
const helperSource = readFileSync("lib/matterDocumentReading.mjs", "utf8");
const page = readFileSync("app/matters/[id]/page.tsx", "utf8");
const panel = readFileSync("components/MatterDocumentReading.tsx", "utf8");
for (const source of [route, deadlinesRoute]) {
  assert.match(source, /requireMatterAccess/);
  assert.match(source, /relianceRecord: false/);
  assert.match(source, /approval: false/);
  assert.match(source, /internalErrorResponse/);
  assert.match(source, /The reading service is not configured/);
  assert.doesNotMatch(source, /insert into|update\s+documents|delete\s+from|analysis_runs|decision_requests|LEGAL_RELIANCE_ENABLED/i);
  assert.doesNotMatch(source, /amendmentOrderConfirmed/);
}
assert.doesNotMatch(deadlinesRoute, /\bamount\b|\bimpacts\b|\bexposure\b/);
for (const source of [deadlinesRoute, helperSource, panel]) {
  assert.doesNotMatch(source, /\bnew Date\b|\bDate\.parse\b|\bDate\.UTC\b|\bsetDate\b|\b86_?400_?000\b/);
}
assert.match(page, /MatterDocumentReading/);
assert.doesNotMatch(page, /contracttwinCoreClient/);
assert.match(panel, /not an approval/);
assert.match(panel, /does not save this as a decision/);
assert.match(panel, /Kept as evidence, not read as the agreement/);
assert.match(panel, /effective date written in each amendment/);
assert.match(panel, /order is ambiguous/);
assert.match(panel, /\/api\/matters\/\$\{matterId\}\/reading\/deadlines/);
assert.match(panel, /data-testid="read-deadlines"/);
assert.match(panel, /data-testid="matter-reading-deadline"/);
assert.doesNotMatch(panel, /amendmentOrderConfirmed|Move earlier|explicitly confirmed|I have reviewed and confirm/);
assert.doesNotMatch(panel, /contracttwinCoreClient|LEGAL_RELIANCE_ENABLED|\/api\/decisions/);

const require = createRequire(import.meta.url);
function loadTs(relativePath, mocks) {
  const code = ts.transpileModule(readFileSync(relativePath, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const mod = { exports: {} };
  new Function("require", "module", "exports", code)((name) => (name in mocks ? mocks[name] : require(name)), mod, mod.exports);
  return mod.exports;
}

const { chunkText } = loadTs("lib/chunking.ts", {});
const { extractDocument } = loadTs("lib/documentExtraction.ts", {
  "@/lib/chunking": { chunkText },
  "@/lib/docxExtraction": { extractDocx: () => { throw new Error("Word must not be read"); } },
  unpdf: { getDocumentProxy: async () => ({}), extractText: async () => ({ text: [], totalPages: 0 }) },
});

const fixturesDir = path.resolve("..", "contracttwin", "tests", "fixtures");
const harborlineBaseText = readFileSync(path.join(fixturesDir, "harborline_msa.txt"), "utf8");
const harborlineAmendmentText = readFileSync(path.join(fixturesDir, "harborline_amendment_1.txt"), "utf8");
const msaId = "00000000-0000-4000-8000-0000000000b1";
const amendId = "00000000-0000-4000-8000-0000000000b2";
const sha256 = (text) => createHash("sha256").update(text).digest("hex");

let storedRows = [];
let blobTexts = {};
let mockAnalysis = null;
const queries = [];

class ContractTwinRequestError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "ContractTwinRequestError";
    this.status = status;
  }
}

const { POST: postDeadlines } = loadTs("app/api/matters/[id]/reading/deadlines/route.ts", {
  "@/lib/access": { accessErrorResponse: () => null, requireMatterAccess: async () => {} },
  "@/lib/db": {
    databaseConfigured: () => true,
    query: async (sql, [_matter, ids]) => {
      queries.push(sql);
      return { rows: structuredClone(storedRows.filter((row) => ids.includes(row.id))) };
    },
  },
  "@/lib/matterDocumentReading.mjs": helpers,
  "@/lib/documentExtraction": { extractDocument },
  "@/lib/safeErrors": { internalErrorResponse: (error) => { throw error; } },
  "@vercel/blob": { get: async (pathname) => ({ statusCode: 200, stream: new Response(blobTexts[pathname]).body }) },
  "@/lib/contracttwinCoreClient": { ContractTwinRequestError, analyzeAgreementText: async (_url, body) => mockAnalysis(body) },
});

const prevUrl = process.env.CONTRACTTWIN_CORE_URL;
const prevKey = process.env.CONTRACTTWIN_API_KEY;
process.env.CONTRACTTWIN_CORE_URL = "http://unused.test";
process.env.CONTRACTTWIN_API_KEY = "synthetic-test";

try {
  blobTexts = { [msaId]: harborlineBaseText, [amendId]: harborlineAmendmentText };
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

  const cite = (document_id, document_name, section, quote) => ({ document_id, document_name, section, quote });
  const cal = (id, kind, domain, date, description, basis, citations, depends_on = ["f1"]) => ({
    id, kind, domain, description, date, operative: true, citations, basis, depends_on,
  });
  const msaEffective = 'This Contract Manufacturing Services Agreement (the "Agreement") is entered into as of January 15, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. ("Customer") and Harborline Manufacturing, LLC ("Manufacturer").';
  const msaTerm = "The initial term begins on the Effective Date and continues until January 14, 2027.";
  const msaBusinessDay = '1.1 "Business Day" means any day other than a Saturday or Sunday. The parties agree that public holidays are not excluded.';
  const msaPriceNotice = "2.4 Price Notice. Manufacturer shall give written notice at least sixty (60) days before each anniversary of the Effective Date before an annual price adjustment may take effect.";
  const msaTermination = "5.2 Termination Notice. Either party may terminate this Agreement for convenience by written notice at least thirty (30) days before the termination date.";
  const amendEffective = 'This Amendment No. 1 is entered into as of March 1, 2025 (the "Amendment Effective Date"), by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.';
  const amendEoNotice = "5.3 E&O Notice. Customer shall give written notice of claimed Excess and Obsolete inventory no later than ten (10) business days after the end of the calendar quarter in which the inventory became Excess and Obsolete. For the calendar quarter ending June 30, 2025, that notice is due ten (10) business days after June 30, 2025.";

  mockAnalysis = (sentBody) => {
    const baseName = sentBody.base.name;
    const amendName = sentBody.amendments[0].name;
    const priceCites = [
      cite("doc-base", baseName, "2.4", msaPriceNotice),
      cite("doc-base", baseName, "Preamble", msaEffective),
      cite("doc-base", baseName, "Preamble", msaTerm),
    ];
    return {
      analysis_id: "harborline-deadlines-test",
      engine_version: "contracttwin-core-0.2.1",
      extractor: "rules",
      fallback_used: false,
      review_required: true,
      disclaimer: "This is a source-grounded reading aid, not a legal conclusion, not a financial determination, and not an authorized decision.",
      clause_register: [],
      obligation_register: [],
      facts: [{ id: "fact-term", kind: "fact", domain: "termination", statement: "The text states a convenience termination on 30 days' notice.", operative: true, citations: [cite("doc-base", baseName, "5.2", msaTermination)] }],
      calendar: [
        cal("calendar-d0ebaa5f9c37", "fact", "general", "2024-01-15", "The agreement effective date is 2024-01-15.", "The date is stated in the cited text.", [cite("doc-base", baseName, "Preamble", msaEffective)]),
        cal("calendar-23ff19aa3e55", "fact", "general", "2027-01-14", "The stated term runs until 2027-01-14.", "The date is stated in the cited text.", [cite("doc-base", baseName, "Preamble", msaTerm)]),
        cal("calendar-5459988deead", "fact", "general", "2025-03-01", "The amendment effective date is 2025-03-01.", "The date is stated in the cited text.", [cite("doc-amendment-1", amendName, "Preamble", amendEffective)]),
        cal("calendar-afdae458c4c1", "inference", "pricing", "2025-01-15", "The anniversary of the effective date in 2025 is 2025-01-15.", "Counted one year at a time from the stated effective date, through the stated term end.", priceCites),
        cal("calendar-12a54f2f0c6e", "inference", "notice", "2024-11-16", "Price-adjustment notice for the 2025-01-15 anniversary is due 2024-11-16, which is 60 days before that anniversary.", "The cited clause requires notice 60 days before each anniversary. These are calendar days, not business days.", priceCites),
        cal("calendar-b7aac401c954", "inference", "pricing", "2026-01-15", "The anniversary of the effective date in 2026 is 2026-01-15.", "Counted one year at a time from the stated effective date, through the stated term end.", priceCites),
        cal("calendar-4f071c559c0b", "inference", "notice", "2025-11-16", "Price-adjustment notice for the 2026-01-15 anniversary is due 2025-11-16, which is 60 days before that anniversary.", "The cited clause requires notice 60 days before each anniversary. These are calendar days, not business days.", priceCites),
        cal("calendar-8a150e8bcb72", "fact", "excess_and_obsolete", null, "Excess-and-obsolete notice is due 10 business days after the end of the calendar quarter. A date for any quarter the text does not name cannot be determined.", "The clause states the rule. It does not list every quarter-end.", [cite("doc-amendment-1", amendName, "5.3", amendEoNotice)]),
        cal("calendar-4f4b5c2ff00f", "inference", "excess_and_obsolete", "2025-07-14", "Excess-and-obsolete notice for the quarter ending 2025-06-30 is due 2025-07-14, which is 10 business days after that date.", "Business days are the days the cited definition leaves in: Monday through Friday, with no holiday removed.", [cite("doc-amendment-1", amendName, "5.3", amendEoNotice), cite("doc-base", baseName, "1.1", msaBusinessDay)]),
      ],
      exposure: { domains: [{ domain: "pricing", impacts: [{ area: "margin", determination: "cannot_be_determined", kind: null, summary: "Margin impact cannot be determined.", amount: null, currency: null, source_fact_ids: [], citations: [] }] }] },
      rejected: [],
      warnings: [
        "Section 1.2: The forecast volume cannot be determined because the text states no quantities.",
        "Section 3.1: The forecast volume cannot be determined because the text states no quantities.",
      ],
    };
  };

  const harborlineResponse = await postDeadlines(
    new Request("http://local/api/matters/synthetic-matter/reading/deadlines", {
      method: "POST",
      body: JSON.stringify({ baseDocumentId: msaId, amendmentDocumentIds: [amendId] }),
    }),
    { params: Promise.resolve({ id: "synthetic-matter" }) },
  );
  assert.equal(harborlineResponse.status, 200);
  const harborlineBody = await harborlineResponse.json();
  assert.equal(harborlineBody.ok, true);
  assert.equal(harborlineBody.relianceRecord, false);
  assert.equal(harborlineBody.approval, false);
  assert.equal(harborlineBody.operativeStatusUncertain, false);
  assert.deepEqual(harborlineBody.warnings, []);
  assert.equal("impacts" in harborlineBody, false);
  assert.equal("amount" in harborlineBody, false);
  assert.deepEqual(harborlineBody.assumptions, []);
  assert.ok(queries.length >= 2 && queries.every((sql) => /^\s*select\b/i.test(sql) && !/\b(insert|update|delete)\b/i.test(sql)));

  assert.deepEqual(
    harborlineBody.deadlines.map(({ date, kind, domain, description }) => ({ date, kind, domain, description })),
    [
      {
        date: "2024-11-16",
        kind: "inference",
        domain: "notice",
        description: "Price-adjustment notice for the 2025-01-15 anniversary is due 2024-11-16, which is 60 days before that anniversary.",
      },
      {
        date: "2025-11-16",
        kind: "inference",
        domain: "notice",
        description: "Price-adjustment notice for the 2026-01-15 anniversary is due 2025-11-16, which is 60 days before that anniversary.",
      },
      {
        date: null,
        kind: "fact",
        domain: "excess_and_obsolete",
        description: "Excess-and-obsolete notice is due 10 business days after the end of the calendar quarter. A date for any quarter the text does not name cannot be determined.",
      },
      {
        date: "2025-07-14",
        kind: "inference",
        domain: "excess_and_obsolete",
        description: "Excess-and-obsolete notice for the quarter ending 2025-06-30 is due 2025-07-14, which is 10 business days after that date.",
      },
    ],
  );

  for (const entry of harborlineBody.deadlines) {
    assert.equal("amount" in entry, false);
    assert.equal("currency" in entry, false);
    assert.doesNotMatch(entry.description, /termination|end-of-life|15 business days/i);
    assert.ok(entry.citations.length > 0);
    for (const citation of entry.citations) {
      assert.ok(citation.sourceDocumentId === msaId || citation.sourceDocumentId === amendId);
      assert.ok(blobTexts[citation.sourceDocumentId].includes(citation.quote));
    }
  }
  assert.equal(harborlineBody.deadlines[2].citations[0].originalFilename, "harborline_amendment_1.txt");
  assert.equal(harborlineBody.deadlines[3].citations[0].originalFilename, "harborline_amendment_1.txt");
  assert.equal(harborlineBody.deadlines[3].citations[1].originalFilename, "harborline_msa.txt");

  mockAnalysis = (sentBody) => ({
    analysis_id: "missing-eo-deadlines-test",
    engine_version: "contracttwin-core-0.2.1",
    extractor: "rules",
    fallback_used: false,
    review_required: true,
    disclaimer: "This is a source-grounded reading aid.",
    clause_register: [],
    obligation_register: [],
    facts: [{ id: "fact-term", kind: "fact", domain: "termination", statement: "The text states a convenience termination on 30 days' notice.", operative: true, citations: [cite("doc-base", sentBody.base.name, "5.2", msaTermination)] }],
    calendar: [
      cal("calendar-d0ebaa5f9c37", "fact", "general", "2024-01-15", "The agreement effective date is 2024-01-15.", "The date is stated in the cited text.", [cite("doc-base", sentBody.base.name, "Preamble", msaEffective)]),
    ],
    exposure: { domains: [] },
    rejected: [],
    warnings: ["No operative excess-and-obsolete term was found."],
  });
  const missingEoResponse = await postDeadlines(
    new Request("http://local/api/matters/synthetic-matter/reading/deadlines", {
      method: "POST",
      body: JSON.stringify({ baseDocumentId: msaId, amendmentDocumentIds: [] }),
    }),
    { params: Promise.resolve({ id: "synthetic-matter" }) },
  );
  assert.equal(missingEoResponse.status, 200);
  const missingEoBody = await missingEoResponse.json();
  assert.deepEqual(missingEoBody.deadlines, []);
  assert.deepEqual(missingEoBody.warnings, ["No operative excess-and-obsolete term was found."]);
  assert.equal(missingEoBody.operativeStatusUncertain, true);

  storedRows[0].security_scan_status = "QUARANTINED";
  const quarantinedResponse = await postDeadlines(
    new Request("http://local/api/matters/synthetic-matter/reading/deadlines", {
      method: "POST",
      body: JSON.stringify({ baseDocumentId: msaId, amendmentDocumentIds: [amendId] }),
    }),
    { params: Promise.resolve({ id: "synthetic-matter" }) },
  );
  assert.equal(quarantinedResponse.status, 409);
} finally {
  if (prevUrl === undefined) delete process.env.CONTRACTTWIN_CORE_URL;
  else process.env.CONTRACTTWIN_CORE_URL = prevUrl;
  if (prevKey === undefined) delete process.env.CONTRACTTWIN_API_KEY;
  else process.env.CONTRACTTWIN_API_KEY = prevKey;
}

console.log("Matter document reading checks passed.");
