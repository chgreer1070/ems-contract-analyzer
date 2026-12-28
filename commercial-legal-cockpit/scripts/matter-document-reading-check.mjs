import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import ts from "typescript";
import * as helpers from "../lib/matterDocumentReading.mjs";
import { MatterReadingError, buildMatterReadingRequest, parseTypedQuarterEnd, projectReadingCalendar } from "../lib/matterDocumentReading.mjs";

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

const word = request(
  [ready({ extractionMethod: "DOCX_OOXML_EVIDENCE", filename: "accepted.docx" })],
  [[ready().id, ["1.1 Payment. Customer shall pay within thirty (30) days."]]],
  ready().id,
);
assert.equal(word.base.text, "1.1 Payment. Customer shall pay within thirty (30) days.");
assert.match(word.notes.join("\n"), /Comments and tracked changes stay off the operative agreement path/);

assert.throws(
  () => request(
    [ready({ extractionMethod: "DOCX_OOXML_EVIDENCE", filename: "redline.docx" })],
    [[ready().id, ["CONTRACTTWIN_DOCX_EVIDENCE_V1\n{}"]]],
    ready().id,
  ),
  (error) => error instanceof MatterReadingError && /Word evidence was found/.test(error.message) && error.status === 409,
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

const calendar = projectReadingCalendar(
  {
    calendar: [
      { id: "u1", kind: "fact", domain: "termination", description: "Termination notice period is 30 days.", date: null, operative: true, basis: "No date to count from.", depends_on: ["f1"], citations: [{ document_name: "svc-base", document_id: "x", section: "4.1", quote: "thirty (30) days" }] },
      { id: "d2", kind: "inference", domain: "notice", description: "Later", date: "2026-11-15", operative: true, basis: "Counted.", depends_on: [], citations: [] },
      { id: "d1", kind: "fact", domain: "general", description: "Earlier", date: "2024-01-15", operative: true, basis: "Stated.", depends_on: [], citations: [] },
      { id: "bad", kind: "fact", domain: "general", description: "Not ISO", date: "January 15, 2024", operative: true, basis: "", citations: [] },
    ],
  },
  [{ id: ready().id, filename: "sample-msa.txt", serviceName: "svc-base" }],
);
assert.deepEqual(calendar.map(entry => entry.id), ["d1", "d2", "u1", "bad"]);
assert.deepEqual(calendar.map(entry => entry.date), ["2024-01-15", "2026-11-15", null, null]);
assert.equal(calendar[2].citations[0].sourceDocumentId, ready().id);
assert.equal(calendar[2].citations[0].originalFilename, "sample-msa.txt");
assert.deepEqual(calendar[3].depends_on, []);
assert.deepEqual(projectReadingCalendar({}, []), []);

const route = readFileSync("app/api/matters/[id]/reading/route.ts", "utf8");
const deadlinesRoute = readFileSync("app/api/matters/[id]/reading/deadlines/route.ts", "utf8");
const priceScenarioRoute = readFileSync("app/api/matters/[id]/reading/price-scenario/route.ts", "utf8");
const forecastScenarioRoute = readFileSync("app/api/matters/[id]/reading/forecast-scenario/route.ts", "utf8");
const helperSource = readFileSync("lib/matterDocumentReading.mjs", "utf8");
const page = readFileSync("app/matters/[id]/page.tsx", "utf8");
const panel = readFileSync("components/MatterDocumentReading.tsx", "utf8");
for (const source of [route, deadlinesRoute, priceScenarioRoute, forecastScenarioRoute]) {
  assert.match(source, /requireMatterAccess/);
  assert.match(source, /relianceRecord: false/);
  assert.match(source, /approval: false/);
  assert.match(source, /internalErrorResponse/);
  assert.match(source, /The reading service is not configured/);
  assert.doesNotMatch(source, /insert into|update\s+documents|delete\s+from|analysis_runs|decision_requests|LEGAL_RELIANCE_ENABLED/i);
  assert.doesNotMatch(source, /amendmentOrderConfirmed/);
}
for (const source of [route, deadlinesRoute, priceScenarioRoute, forecastScenarioRoute]) {
  assert.match(source, /extractMatterDocxOperativeText/);
  assert.match(source, /DOCX_OOXML_EVIDENCE/);
}
assert.match(priceScenarioRoute, /runPriceScenario/);
assert.match(priceScenarioRoute, /parsePriceScenarioInputs/);
assert.match(forecastScenarioRoute, /runForecastScenario/);
assert.match(forecastScenarioRoute, /parseForecastScenarioInputs/);
assert.match(panel, /Check a price increase/);
assert.match(panel, /data-testid="matter-reading-price-scenario"/);
assert.match(panel, /Check a forecast reduction/);
assert.match(panel, /data-testid="matter-reading-forecast-scenario"/);
assert.doesNotMatch(deadlinesRoute, /\bamount\b|\bimpacts\b|\bexposure\b/);
for (const source of [deadlinesRoute, helperSource, panel]) {
  assert.doesNotMatch(source, /\bnew Date\b|\bDate\.parse\b|\bDate\.UTC\b|\bsetDate\b|\b86_?400_?000\b/);
  assert.doesNotMatch(source, /\bquarter_end_input\b/);
}
assert.match(deadlinesRoute, /parseTypedQuarterEnd/);
assert.match(deadlinesRoute, /typed_quarter_end/);
assert.match(helperSource, /parseTypedQuarterEnd/);
assert.match(helperSource, /typedQuarterEnd/);
assert.match(panel, /typed-quarter-end-input/);
assert.match(panel, /Count from this quarter-end/);
assert.match(panel, /typedQuarterEnd/);
assert.equal(parseTypedQuarterEnd({ baseDocumentId: ready().id, typedQuarterEnd: "2025-06-30" }), "2025-06-30");
assert.equal(parseTypedQuarterEnd({ baseDocumentId: ready().id }), null);
assert.throws(
  () => parseTypedQuarterEnd({ typedQuarterEnd: "06/30/2025" }),
  (error) => error instanceof MatterReadingError && error.status === 400 && /YYYY-MM-DD/.test(error.message),
);
assert.throws(
  () => parseTypedQuarterEnd({ typedQuarterEnd: "2025-02-30" }),
  (error) => error instanceof MatterReadingError && error.status === 400 && /not a real calendar date/.test(error.message),
);
assert.throws(
  () => parseTypedQuarterEnd({ typedQuarterEnd: "2025-06-15" }),
  (error) => error instanceof MatterReadingError && error.status === 400 && /not a calendar quarter-end/.test(error.message),
);
assert.match(page, /MatterDocumentReading/);
assert.doesNotMatch(page, /contracttwinCoreClient/);
assert.match(panel, /not an approval/);
assert.match(panel, /does not save this as a decision/);
assert.match(panel, /DOCX_OOXML_EVIDENCE/);
assert.match(panel, /comments and redlines stay off the agreement path/i);
assert.match(panel, /effective date written in each amendment/);
assert.match(panel, /order is ambiguous/);
assert.match(panel, /changes\s+word for word/);
assert.match(panel, /cites both the amendment and the original/);
assert.match(route, /const calendar = projectReadingCalendar\(analysis, reading\.documents\)/);
assert.match(route, /\n\s*calendar,\n\s*deadlines,/);
assert.match(panel, /Notice calendar/);
assert.match(panel, /"Undated"/);
assert.match(panel, /<time dateTime=\{entry\.date\}>/);
assert.match(panel, /aria-labelledby=\{`matter-reading-calendar-/);
assert.doesNotMatch(route, /amendmentOrderConfirmed/);
assert.match(panel, /<h3[^>]*>Notice deadlines<\/h3>/);
assert.match(panel, /not a reminder, sends no notice, and is not a decision/);
assert.match(panel, /Date cannot be determined/);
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
const cedarlineText = readFileSync(path.join(fixturesDir, "cedarline_terms.txt"), "utf8");
const missingBusinessDayText =
  "1. Notices\n\n1.1 E&O Notice. Customer shall give written notice of claimed Excess and Obsolete inventory no later than ten (10) business days after June 30, 2025.\n";
const feb29LeapText = [
  "LEAP AGREEMENT",
  "",
  'This Leap Agreement is entered into as of February 29, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.',
  "",
  "The initial term begins on the Effective Date and continues until March 1, 2025.",
  "",
  "1. Pricing",
  "",
  "1.1 Price Notice. Manufacturer shall give written notice at least sixty (60) days before each anniversary of the Effective Date before an annual price adjustment may take effect.",
  "",
].join("\n");

const msaId = "00000000-0000-4000-8000-0000000000b1";
const amendId = "00000000-0000-4000-8000-0000000000b2";
const noBizId = "00000000-0000-4000-8000-0000000000b3";
const leapId = "00000000-0000-4000-8000-0000000000b4";
const cedarId = "00000000-0000-4000-8000-0000000000b5";
const sha256 = (text) => createHash("sha256").update(text).digest("hex");

let storedRows = [];
let blobTexts = {};
let mockAnalysis = null;
let lastServiceBody = null;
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
  "@/lib/matterDocxOperativeText": {
    extractMatterDocxOperativeText: async () => {
      throw new helpers.MatterReadingError("Word extract is covered by matter-docx-reading-check.", 400);
    },
  },
  "@/lib/safeErrors": { internalErrorResponse: (error) => { throw error; } },
  "@vercel/blob": { get: async (pathname) => ({ statusCode: 200, stream: new Response(blobTexts[pathname]).body }) },
  "@/lib/contracttwinCoreClient": {
    ContractTwinRequestError,
    analyzeAgreementText: async (_url, body) => {
      lastServiceBody = body;
      return mockAnalysis(body);
    },
  },
});

const prevUrl = process.env.CONTRACTTWIN_CORE_URL;
const prevKey = process.env.CONTRACTTWIN_API_KEY;
process.env.CONTRACTTWIN_CORE_URL = "http://unused.test";
process.env.CONTRACTTWIN_API_KEY = "synthetic-test";

try {
  blobTexts = {
    [msaId]: harborlineBaseText,
    [amendId]: harborlineAmendmentText,
    [noBizId]: missingBusinessDayText,
    [leapId]: feb29LeapText,
    [cedarId]: cedarlineText,
  };
  storedRows = [
    [msaId, "harborline_msa.txt", "MSA", harborlineBaseText],
    [amendId, "harborline_amendment_1.txt", "AMENDMENT", harborlineAmendmentText],
    [noBizId, "missing-business-day.txt", "MSA", missingBusinessDayText],
    [leapId, "leap-msa.txt", "MSA", feb29LeapText],
    [cedarId, "cedarline_terms.txt", "MSA", cedarlineText],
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
  const callDeadlines = async (baseDocumentId, amendmentDocumentIds = [], typedQuarterEnd = undefined) => {
    const payload = { baseDocumentId, amendmentDocumentIds };
    if (typedQuarterEnd !== undefined) payload.typedQuarterEnd = typedQuarterEnd;
    const res = await postDeadlines(
      new Request("http://local/api/matters/synthetic-matter/reading/deadlines", {
        method: "POST",
        body: JSON.stringify(payload),
      }),
      { params: Promise.resolve({ id: "synthetic-matter" }) },
    );
    return { status: res.status, body: await res.json() };
  };

  const msaEffective = 'This Contract Manufacturing Services Agreement (the "Agreement") is entered into as of January 15, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. ("Customer") and Harborline Manufacturing, LLC ("Manufacturer").';
  const msaTerm = "The initial term begins on the Effective Date and continues until January 14, 2027.";
  const msaBusinessDay = '1.1 "Business Day" means any day other than a Saturday or Sunday. The parties agree that public holidays are not excluded.';
  const msaPriceNotice = "2.4 Price Notice. Manufacturer shall give written notice at least sixty (60) days before each anniversary of the Effective Date before an annual price adjustment may take effect.";
  const msaTermination = "5.2 Termination Notice. Either party may terminate this Agreement for convenience by written notice at least thirty (30) days before the termination date.";
  const msaEoNotice = "5.3 E&O Notice. Customer shall give written notice of claimed Excess and Obsolete inventory no later than fifteen (15) business days after the end of the calendar quarter in which the inventory became Excess and Obsolete.";
  const amendEffective = 'This Amendment No. 1 is entered into as of March 1, 2025 (the "Amendment Effective Date"), by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.';
  const amendEoNotice = "5.3 E&O Notice. Customer shall give written notice of claimed Excess and Obsolete inventory no later than ten (10) business days after the end of the calendar quarter in which the inventory became Excess and Obsolete. For the calendar quarter ending June 30, 2025, that notice is due ten (10) business days after June 30, 2025.";

  // Case (1): Harborline base + Amendment No. 1 (AC1, AC2, AC4, AC6, AC7)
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
      warnings: ["Section 1.2: The forecast volume cannot be determined because the text states no quantities."],
    };
  };

  const { status: s1, body: harborlineBody } = await callDeadlines(msaId, [amendId]);
  assert.equal(s1, 200);
  assert.equal(harborlineBody.ok, true);
  assert.equal(harborlineBody.relianceRecord, false);
  assert.equal(harborlineBody.approval, false);
  assert.equal(harborlineBody.operativeStatusUncertain, false);
  assert.deepEqual(harborlineBody.warnings, []);
  assert.equal("impacts" in harborlineBody, false);
  assert.equal("amount" in harborlineBody, false);
  assert.ok(queries.length >= 2 && queries.every((sql) => /^\s*select\b/i.test(sql) && !/\b(insert|update|delete)\b/i.test(sql)));

  // AC1: 2025-07-14, Calculated inference (kind inference), amended Section 5.3 quote + filename + section, Section 1.1 business-day sentence
  const eoDated = harborlineBody.deadlines.find((entry) => entry.date === "2025-07-14");
  assert.ok(eoDated);
  assert.equal(eoDated.kind, "inference");
  assert.equal(eoDated.citations[0].quote, amendEoNotice);
  assert.equal(eoDated.citations[0].originalFilename, "harborline_amendment_1.txt");
  assert.equal(eoDated.citations[0].section, "5.3");
  assert.equal(eoDated.citations[1].quote, msaBusinessDay);
  assert.equal(eoDated.citations[1].originalFilename, "harborline_msa.txt");
  assert.equal(eoDated.citations[1].section, "1.1");

  // AC2: exactly two price-notice dates 2024-11-16 and 2025-11-16, each with at least two distinct quotes
  const priceNotices = harborlineBody.deadlines.filter((entry) => entry.domain === "notice");
  assert.deepEqual(priceNotices.map((entry) => entry.date), ["2024-11-16", "2025-11-16"]);
  for (const notice of priceNotices) {
    assert.ok(new Set(notice.citations.map((c) => c.quote)).size >= 2);
  }

  // AC4: 2025-07-21 appears nowhere in deadlines with the amendment selected, and 2025-07-14 does
  assert.doesNotMatch(JSON.stringify(harborlineBody.deadlines), /2025-07-21/);
  assert.match(JSON.stringify(harborlineBody.deadlines), /2025-07-14/);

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

  // Case (2) AC3(a): Harborline base only -> E&O rule only (date null with reason), no E&O date
  mockAnalysis = (sentBody) => {
    const baseName = sentBody.base.name;
    const priceCites = [
      cite("doc-base", baseName, "2.4", msaPriceNotice),
      cite("doc-base", baseName, "Preamble", msaEffective),
      cite("doc-base", baseName, "Preamble", msaTerm),
    ];
    return {
      analysis_id: "harborline-base-only-test",
      engine_version: "contracttwin-core-0.2.1",
      extractor: "rules",
      fallback_used: false,
      review_required: true,
      disclaimer: "This is a source-grounded reading aid.",
      clause_register: [],
      obligation_register: [],
      facts: [{ id: "fact-eo", kind: "fact", domain: "notice", statement: "Operative notice period is 15 business days.", operative: true, citations: [cite("doc-base", baseName, "5.3", msaEoNotice)] }],
      calendar: [
        cal("calendar-d0ebaa5f9c37", "fact", "general", "2024-01-15", "The agreement effective date is 2024-01-15.", "The date is stated in the cited text.", [cite("doc-base", baseName, "Preamble", msaEffective)]),
        cal("calendar-23ff19aa3e55", "fact", "general", "2027-01-14", "The stated term runs until 2027-01-14.", "The date is stated in the cited text.", [cite("doc-base", baseName, "Preamble", msaTerm)]),
        cal("calendar-afdae458c4c1", "inference", "pricing", "2025-01-15", "The anniversary of the effective date in 2025 is 2025-01-15.", "Counted one year at a time from the stated effective date, through the stated term end.", priceCites),
        cal("calendar-12a54f2f0c6e", "inference", "notice", "2024-11-16", "Price-adjustment notice for the 2025-01-15 anniversary is due 2024-11-16, which is 60 days before that anniversary.", "The cited clause requires notice 60 days before each anniversary. These are calendar days, not business days.", priceCites),
        cal("calendar-b7aac401c954", "inference", "pricing", "2026-01-15", "The anniversary of the effective date in 2026 is 2026-01-15.", "Counted one year at a time from the stated effective date, through the stated term end.", priceCites),
        cal("calendar-4f071c559c0b", "inference", "notice", "2025-11-16", "Price-adjustment notice for the 2026-01-15 anniversary is due 2025-11-16, which is 60 days before that anniversary.", "The cited clause requires notice 60 days before each anniversary. These are calendar days, not business days.", priceCites),
        cal("calendar-base-eo", "fact", "excess_and_obsolete", null, "Excess-and-obsolete notice is due 15 business days after the end of the calendar quarter. A date for any quarter the text does not name cannot be determined.", "The clause states the rule. It does not list every quarter-end.", [cite("doc-base", baseName, "5.3", msaEoNotice)]),
      ],
      exposure: { domains: [] },
      rejected: [],
      warnings: [],
    };
  };
  const { status: s2, body: baseOnlyBody } = await callDeadlines(msaId);
  assert.equal(s2, 200);
  const baseOnlyEo = baseOnlyBody.deadlines.filter((entry) => entry.domain === "excess_and_obsolete");
  assert.equal(baseOnlyEo.length, 1);
  assert.equal(baseOnlyEo[0].date, null);
  assert.match(baseOnlyEo[0].description, /15 business days.*cannot be determined/);

  // Case (3) AC3(b): Made-up inline text with no business-day meaning -> E&O undated with reason
  const noBizQuote = "1.1 E&O Notice. Customer shall give written notice of claimed Excess and Obsolete inventory no later than ten (10) business days after June 30, 2025.";
  mockAnalysis = (sentBody) => ({
    analysis_id: "missing-business-day-test",
    engine_version: "contracttwin-core-0.2.1",
    extractor: "rules",
    fallback_used: false,
    review_required: true,
    disclaimer: "This is a source-grounded reading aid.",
    clause_register: [],
    obligation_register: [],
    facts: [{ id: "fact-nobiz", kind: "fact", domain: "notice", statement: "Operative notice period is 10 business days.", operative: true, citations: [cite("doc-base", sentBody.base.name, "1.1", noBizQuote)] }],
    calendar: [
      cal("calendar-nobiz-rule", "fact", "excess_and_obsolete", null, "Excess-and-obsolete notice is due 10 business days after the end of the calendar quarter. A date for any quarter the text does not name cannot be determined.", "The clause states the rule. It does not list every quarter-end.", [cite("doc-base", sentBody.base.name, "1.1", noBizQuote)]),
      cal("calendar-nobiz-undated", "fact", "notice", null, "The text names 2025-06-30 and 10 business days, but the business-day meaning is missing, so the notice date cannot be determined.", "The cited text does not supply every date needed to count this deadline.", [cite("doc-base", sentBody.base.name, "1.1", noBizQuote)]),
    ],
    exposure: { domains: [] },
    rejected: [],
    warnings: [],
  });
  const { status: s3, body: noBizBody } = await callDeadlines(noBizId);
  assert.equal(s3, 200);
  assert.ok(noBizBody.deadlines.every((entry) => entry.date === null));
  assert.ok(noBizBody.deadlines.some((entry) => /business-day meaning is missing.*cannot be determined/.test(entry.description)));

  // Case (4) AC5: Made-up inline text with February 29 effective date -> Assumption item + dependent dates 2024-12-30 and 2025-02-28 naming it
  const leapEffectiveQuote = 'This Leap Agreement is entered into as of February 29, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.';
  const leapTermQuote = "The initial term begins on the Effective Date and continues until March 1, 2025.";
  const leapPriceQuote = "1.1 Price Notice. Manufacturer shall give written notice at least sixty (60) days before each anniversary of the Effective Date before an annual price adjustment may take effect.";
  mockAnalysis = (sentBody) => {
    const baseName = sentBody.base.name;
    const cites = [
      cite("doc-base", baseName, "1.1", leapPriceQuote),
      cite("doc-base", baseName, "Preamble", leapEffectiveQuote),
      cite("doc-base", baseName, "Preamble", leapTermQuote),
    ];
    return {
      analysis_id: "leap-deadlines-test",
      engine_version: "contracttwin-core-0.2.1",
      extractor: "rules",
      fallback_used: false,
      review_required: true,
      disclaimer: "This is a source-grounded reading aid.",
      clause_register: [],
      obligation_register: [],
      facts: [
        {
          id: "assumption-9103138d7627",
          kind: "assumption",
          domain: "notice",
          statement: "The effective date is February 29. 2025 has no February 29, so the anniversary was placed on February 28. The agreement does not state this convention.",
          operative: true,
          citations: [cite("doc-base", baseName, "Preamble", leapEffectiveQuote)],
        },
      ],
      calendar: [
        cal("calendar-fcad4f805928", "fact", "general", "2024-02-29", "The agreement effective date is 2024-02-29.", "The date is stated in the cited text.", [cite("doc-base", baseName, "Preamble", leapEffectiveQuote)], ["fact-eff"]),
        cal("calendar-8ce067f276eb", "fact", "general", "2025-03-01", "The stated term runs until 2025-03-01.", "The date is stated in the cited text.", [cite("doc-base", baseName, "Preamble", leapTermQuote)], ["fact-term"]),
        cal("calendar-83b47e151c59", "inference", "pricing", "2025-02-28", "The anniversary of the effective date in 2025 is 2025-02-28.", "Counted one year at a time from the stated effective date, through the stated term end.", cites, ["fact-eff", "fact-term", "assumption-9103138d7627"]),
        cal("calendar-4b839751e699", "inference", "notice", "2024-12-30", "Price-adjustment notice for the 2025-02-28 anniversary is due 2024-12-30, which is 60 days before that anniversary.", "The cited clause requires notice 60 days before each anniversary. These are calendar days, not business days.", cites, ["fact-eff", "fact-term", "fact-notice", "assumption-9103138d7627"]),
      ],
      exposure: { domains: [] },
      rejected: [],
      warnings: [],
    };
  };
  const { status: s4, body: leapBody } = await callDeadlines(leapId);
  assert.equal(s4, 200);
  const assumptionItem = leapBody.deadlines.find((entry) => entry.kind === "assumption");
  assert.ok(assumptionItem);
  assert.equal(assumptionItem.citations[0].quote, leapEffectiveQuote);
  assert.equal(assumptionItem.citations[0].originalFilename, "leap-msa.txt");
  assert.equal(assumptionItem.citations[0].section, "Preamble");
  for (const dependentDate of ["2024-12-30", "2025-02-28"]) {
    const row = leapBody.deadlines.find((entry) => entry.date === dependentDate);
    assert.ok(row, `Expected dependent date ${dependentDate}`);
    assert.ok(row.depends_on.includes(assumptionItem.id), `${dependentDate} must name assumption ${assumptionItem.id}`);
  }

  // Cedarline + missing operative domain warning retention
  const cedarEffQuote = 'This Cedarline Manufacturing Agreement is entered into as of February 1, 2025 (the "Effective Date"), by and between Cedarline Devices, Inc. ("Customer") and Brightpath Assembly, LLC ("Manufacturer").';
  mockAnalysis = (sentBody) => ({
    analysis_id: "cedarline-deadlines-test",
    engine_version: "contracttwin-core-0.2.1",
    extractor: "rules",
    fallback_used: false,
    review_required: true,
    disclaimer: "This is a source-grounded reading aid.",
    clause_register: [],
    obligation_register: [],
    facts: [{ id: "fact-cedar", kind: "fact", domain: "general", statement: "The agreement effective date is 2025-02-01.", operative: true, citations: [cite("doc-base", sentBody.base.name, "Preamble", cedarEffQuote)] }],
    calendar: [cal("calendar-a0bf44482586", "fact", "general", "2025-02-01", "The agreement effective date is 2025-02-01.", "The date is stated in the cited text.", [cite("doc-base", sentBody.base.name, "Preamble", cedarEffQuote)])],
    exposure: { domains: [] },
    rejected: [],
    warnings: ["No operative excess-and-obsolete term was found."],
  });
  const { status: s5, body: cedarBody } = await callDeadlines(cedarId);
  assert.equal(s5, 200);
  assert.deepEqual(cedarBody.deadlines.map((d) => d.date), ["2025-02-01"]);
  assert.deepEqual(cedarBody.warnings, ["No operative excess-and-obsolete term was found."]);
  assert.equal(cedarBody.operativeStatusUncertain, true);
  assert.doesNotMatch(JSON.stringify(cedarBody.deadlines), /250000|termination|end-of-life/i);

  // CT-03-AC1 / AC6: Harborline base only + typed quarter-end 2025-06-30 -> assumption 2025-07-21
  mockAnalysis = (sentBody) => {
    assert.equal(sentBody.typed_quarter_end, "2025-06-30");
    const baseName = sentBody.base.name;
    return {
      analysis_id: "ct03-typed-quarter-end",
      engine_version: "contracttwin-core-0.2.1",
      extractor: "rules",
      fallback_used: false,
      review_required: true,
      disclaimer: "This is a source-grounded reading aid.",
      clause_register: [],
      obligation_register: [],
      facts: [{ id: "fact-eo", kind: "fact", domain: "notice", statement: "Operative notice period is 15 business days.", operative: true, citations: [cite("doc-base", baseName, "5.3", msaEoNotice)] }],
      calendar: [
        cal("calendar-base-eo", "fact", "excess_and_obsolete", null, "Excess-and-obsolete notice is due 15 business days after the end of the calendar quarter. A date for any quarter the text does not name cannot be determined.", "The clause states the rule. It does not list every quarter-end.", [cite("doc-base", baseName, "5.3", msaEoNotice)]),
        cal(
          "calendar-typed-eo",
          "assumption",
          "excess_and_obsolete",
          "2025-07-21",
          "Excess-and-obsolete notice for the quarter ending 2025-06-30 is due 2025-07-21, which is 15 business days after that date. Your date, not from the contract. Counted from the typed quarter-end 2025-06-30.",
          "Your date, not from the contract. Business days are the days the cited definition leaves in: Monday through Friday, with no holiday removed.",
          [cite("doc-base", baseName, "5.3", msaEoNotice), cite("doc-base", baseName, "1.1", msaBusinessDay)],
        ),
      ],
      exposure: { domains: [] },
      rejected: [],
      warnings: [],
    };
  };
  queries.length = 0;
  lastServiceBody = null;
  const { status: ct03s1, body: ct03TypedBody } = await callDeadlines(msaId, [], "2025-06-30");
  assert.equal(ct03s1, 200);
  assert.equal(ct03TypedBody.ok, true);
  assert.equal(ct03TypedBody.relianceRecord, false);
  assert.equal(ct03TypedBody.approval, false);
  assert.equal("impacts" in ct03TypedBody, false);
  assert.equal("amount" in ct03TypedBody, false);
  assert.ok(queries.length >= 2 && queries.every((sql) => /^\s*select\b/i.test(sql) && !/\b(insert|update|delete)\b/i.test(sql)));
  assert.equal(lastServiceBody.typed_quarter_end, "2025-06-30");
  const ct03Assumed = ct03TypedBody.deadlines.find((entry) => entry.date === "2025-07-21");
  assert.ok(ct03Assumed);
  assert.equal(ct03Assumed.kind, "assumption");
  assert.match(ct03Assumed.description, /Your date, not from the contract/);
  assert.match(ct03Assumed.description, /2025-06-30/);
  assert.match(ct03Assumed.basis, /Your date, not from the contract/);
  assert.equal(ct03Assumed.citations[0].quote, msaEoNotice);
  assert.equal(ct03Assumed.citations[0].section, "5.3");
  assert.equal(ct03Assumed.citations[1].quote, msaBusinessDay);
  assert.equal(ct03Assumed.citations[1].section, "1.1");
  for (const entry of ct03TypedBody.deadlines) {
    assert.equal("amount" in entry, false);
  }

  // CT-03-AC3: named quarter-end wins; typed date ignored with warning
  mockAnalysis = (sentBody) => {
    assert.equal(sentBody.typed_quarter_end, "2025-09-30");
    const baseName = sentBody.base.name;
    const amendName = sentBody.amendments[0].name;
    return {
      analysis_id: "ct03-named-beats-typed",
      engine_version: "contracttwin-core-0.2.1",
      extractor: "rules",
      fallback_used: false,
      review_required: true,
      disclaimer: "This is a source-grounded reading aid.",
      clause_register: [],
      obligation_register: [],
      facts: [],
      calendar: [
        cal("calendar-8a150e8bcb72", "fact", "excess_and_obsolete", null, "Excess-and-obsolete notice is due 10 business days after the end of the calendar quarter. A date for any quarter the text does not name cannot be determined.", "The clause states the rule. It does not list every quarter-end.", [cite("doc-amendment-1", amendName, "5.3", amendEoNotice)]),
        cal("calendar-4f4b5c2ff00f", "inference", "excess_and_obsolete", "2025-07-14", "Excess-and-obsolete notice for the quarter ending 2025-06-30 is due 2025-07-14, which is 10 business days after that date.", "Business days are the days the cited definition leaves in: Monday through Friday, with no holiday removed.", [cite("doc-amendment-1", amendName, "5.3", amendEoNotice), cite("doc-base", baseName, "1.1", msaBusinessDay)]),
      ],
      exposure: { domains: [] },
      rejected: [],
      warnings: ["The typed quarter-end 2025-09-30 was not used because the contract text already names the quarter-end 2025-06-30."],
    };
  };
  const { status: ct03s3, body: ct03NamedBody } = await callDeadlines(msaId, [amendId], "2025-09-30");
  assert.equal(ct03s3, 200);
  assert.equal(ct03NamedBody.deadlines.find((entry) => entry.date === "2025-07-14")?.kind, "inference");
  assert.equal(ct03NamedBody.deadlines.some((entry) => entry.date && entry.description.includes("2025-09-30")), false);
  assert.ok(ct03NamedBody.warnings.some((warning) => /typed quarter-end 2025-09-30 was not used/.test(warning)));

  // CT-03-AC4: bad typed quarter-end inputs refused with 400 and no counted date
  mockAnalysis = () => {
    throw new Error("The reading service must not be called for invalid typed quarter-end input.");
  };
  for (const bad of ["06/30/2025", "2025-02-30", "2025-06-15"]) {
    const { status, body } = await callDeadlines(msaId, [], bad);
    assert.equal(status, 400, bad);
    assert.equal(body.ok, false);
    assert.ok(typeof body.error === "string" && body.error.length > 0, bad);
    assert.equal("deadlines" in body, false, bad);
  }

  // CT-03-AC5: guards keep date null even with typed quarter-end
  mockAnalysis = (sentBody) => {
    assert.equal(sentBody.typed_quarter_end, "2025-06-30");
    return {
      analysis_id: "ct03-guard-missing-biz",
      engine_version: "contracttwin-core-0.2.1",
      extractor: "rules",
      fallback_used: false,
      review_required: true,
      disclaimer: "This is a source-grounded reading aid.",
      clause_register: [],
      obligation_register: [],
      facts: [],
      calendar: [
        cal("calendar-nobiz-rule", "fact", "excess_and_obsolete", null, "Excess-and-obsolete notice is due 10 business days after the end of the calendar quarter. A date for any quarter the text does not name cannot be determined.", "The clause states the rule. It does not list every quarter-end.", [cite("doc-base", sentBody.base.name, "1.1", noBizQuote)]),
        cal("calendar-nobiz-undated", "fact", "notice", null, "The text names 2025-06-30 and 10 business days, but the business-day meaning is missing, so the notice date cannot be determined.", "The cited text does not supply every date needed to count this deadline.", [cite("doc-base", sentBody.base.name, "1.1", noBizQuote)]),
      ],
      exposure: { domains: [] },
      rejected: [],
      warnings: ["The typed quarter-end 2025-06-30 was not used because the contract text already names the quarter-end 2025-06-30."],
    };
  };
  const { status: ct03s5, body: ct03GuardBody } = await callDeadlines(noBizId, [], "2025-06-30");
  assert.equal(ct03s5, 200);
  assert.ok(ct03GuardBody.deadlines.every((entry) => entry.date === null));
  assert.ok(ct03GuardBody.deadlines.some((entry) => /business-day meaning is missing.*cannot be determined/.test(entry.description)));

  storedRows[0].security_scan_status = "QUARANTINED";
  assert.equal((await callDeadlines(msaId, [amendId])).status, 409);
} finally {
  if (prevUrl === undefined) delete process.env.CONTRACTTWIN_CORE_URL;
  else process.env.CONTRACTTWIN_CORE_URL = prevUrl;
  if (prevKey === undefined) delete process.env.CONTRACTTWIN_API_KEY;
  else process.env.CONTRACTTWIN_API_KEY = prevKey;
}

console.log("Matter document reading checks passed.");
