export class MatterReadingError extends Error {
  constructor(message, status = 400) {
    super(message);
    this.name = "MatterReadingError";
    this.status = status;
  }
}

export const MATTER_READING_LIMITS = { documents: 12, characters: 1_500_000, bodyBytes: 16_384 };

const UUID_PATTERN = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const BASE_TYPES = new Set(["MSA", "SOW", "EXHIBIT", "QUALITY", "PRICING", "PURCHASE_ORDER", "OTHER"]);

function fail(message, status = 409) {
  throw new MatterReadingError(message, status);
}

export async function readMatterReadingBody(request) {
  const reader = request.body?.getReader();
  if (!reader) fail("JSON body required.", 400);
  const chunks = [];
  let size = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > MATTER_READING_LIMITS.bodyBytes) {
      await reader.cancel();
      fail("Request exceeds 16 KiB.", 413);
    }
    chunks.push(value);
  }
  try {
    return JSON.parse(Buffer.concat(chunks).toString("utf8"));
  } catch {
    fail("Valid JSON required.", 400);
  }
}

export function parseMatterReadingDocumentIds(body) {
  if (!body || typeof body !== "object" || Array.isArray(body)) fail("JSON object required.", 400);
  if (typeof body.baseDocumentId !== "string" || !UUID_PATTERN.test(body.baseDocumentId)) fail("Choose the base agreement.", 400);
  const amendments = body.amendmentDocumentIds ?? [];
  if (!Array.isArray(amendments) || amendments.some((id) => typeof id !== "string" || !UUID_PATTERN.test(id))) {
    fail("Amendments must be a list of documents in this matter.", 400);
  }
  return { baseDocumentId: body.baseDocumentId, amendmentDocumentIds: amendments };
}

const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const QUARTER_END_MONTH_DAYS = new Set(["03-31", "06-30", "09-30", "12-31"]);

/** True when value is a real Gregorian calendar day in YYYY-MM-DD form (no Date object). */
function isRealIsoCalendarDate(value) {
  const match = ISO_DATE_RE.exec(value);
  if (!match) return false;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (month < 1 || month > 12 || day < 1) return false;
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const lengths = [0, 31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  return day <= lengths[month];
}

/**
 * Optional typed quarter-end for undated quarterly E&O notice counting.
 * Accepts only YYYY-03-31, YYYY-06-30, YYYY-09-30, or YYYY-12-31.
 * Returns null when omitted. Never counts days here — the reading service does that.
 */
export function parseTypedQuarterEnd(body) {
  if (!body || typeof body !== "object" || Array.isArray(body)) fail("JSON object required.", 400);
  if (!Object.prototype.hasOwnProperty.call(body, "typedQuarterEnd")) return null;
  const value = body.typedQuarterEnd;
  if (value === null || value === undefined || value === "") return null;
  if (typeof value !== "string") {
    fail("Use a calendar quarter-end as YYYY-MM-DD (March 31, June 30, September 30, or December 31).", 400);
  }
  if (!ISO_DATE_RE.test(value)) {
    fail("Use a calendar quarter-end as YYYY-MM-DD (March 31, June 30, September 30, or December 31).", 400);
  }
  if (!isRealIsoCalendarDate(value)) {
    fail("That is not a real calendar date. Use YYYY-MM-DD.", 400);
  }
  const monthDay = value.slice(5);
  if (!QUARTER_END_MONTH_DAYS.has(monthDay)) {
    fail("That date is not a calendar quarter-end. Use March 31, June 30, September 30, or December 31.", 400);
  }
  return value;
}

/**
 * Product, proposed annual increase, and optional quantity for a temporary price scenario.
 * The cockpit does no money arithmetic — it only validates the shape of the inputs.
 */
export function parsePriceScenarioInputs(body) {
  if (!body || typeof body !== "object" || Array.isArray(body)) fail("JSON object required.", 400);
  const product = body.product;
  if (typeof product !== "string" || !product.trim()) fail("Choose a product.", 400);
  if (!Object.prototype.hasOwnProperty.call(body, "proposedIncreasePercent")) {
    fail("Enter a proposed annual price increase percent.", 400);
  }
  const rawIncrease = body.proposedIncreasePercent;
  if (rawIncrease === null || rawIncrease === undefined || rawIncrease === "") {
    fail("Enter a proposed annual price increase percent.", 400);
  }
  if (typeof rawIncrease === "boolean" || (typeof rawIncrease !== "number" && typeof rawIncrease !== "string")) {
    fail("The proposed increase must be a number from 0 through 100.", 400);
  }
  const increaseText = String(rawIncrease).trim();
  if (!/^\d+(?:\.\d+)?$/.test(increaseText)) {
    fail("The proposed increase must be a number from 0 through 100.", 400);
  }
  const increase = Number(increaseText);
  if (!Number.isFinite(increase) || increase < 0 || increase > 100) {
    fail("The proposed increase must be a number from 0 through 100.", 400);
  }

  let quantity = null;
  if (Object.prototype.hasOwnProperty.call(body, "quantity") && body.quantity !== null && body.quantity !== undefined && body.quantity !== "") {
    if (typeof body.quantity === "boolean") fail("Quantity must be a positive whole number when provided.", 400);
    if (typeof body.quantity === "number") {
      if (!Number.isInteger(body.quantity) || body.quantity <= 0) {
        fail("Quantity must be a positive whole number when provided.", 400);
      }
      quantity = body.quantity;
    } else if (typeof body.quantity === "string") {
      const text = body.quantity.trim();
      if (!/^\d+$/.test(text) || Number(text) <= 0) {
        fail("Quantity must be a positive whole number when provided.", 400);
      }
      quantity = Number(text);
    } else {
      fail("Quantity must be a positive whole number when provided.", 400);
    }
  }

  return {
    product: product.trim(),
    proposedIncreasePercent: increaseText,
    quantity,
  };
}

/**
 * Product, forecast, reduction, timing, and optional inventory inputs for a temporary forecast scenario.
 * The cockpit does no money or unit arithmetic — it only validates the shape of the inputs.
 */
export function parseForecastScenarioInputs(body) {
  if (!body || typeof body !== "object" || Array.isArray(body)) fail("JSON object required.", 400);
  const product = body.product;
  if (typeof product !== "string" || !product.trim()) fail("Choose a product.", 400);

  const forecastUnits = parsePositiveWholeUnits(body.forecastUnits, "Enter a forecast in whole units.");
  const proposedReductionUnits = parsePositiveWholeUnits(
    body.proposedReductionUnits,
    "Enter a proposed reduction in whole units.",
  );
  if (proposedReductionUnits > forecastUnits) {
    fail("The proposed reduction cannot be greater than the forecast.", 400);
  }

  const timing = body.timing;
  if (timing !== "outside_firm_period" && timing !== "inside_firm_period") {
    fail("Choose whether the reduction is outside or inside the Firm Period.", 400);
  }

  let uniqueMaterialsActualCostUsd = null;
  if (
    Object.prototype.hasOwnProperty.call(body, "uniqueMaterialsActualCostUsd") &&
    body.uniqueMaterialsActualCostUsd !== null &&
    body.uniqueMaterialsActualCostUsd !== undefined &&
    body.uniqueMaterialsActualCostUsd !== ""
  ) {
    uniqueMaterialsActualCostUsd = parseUsdCost(
      body.uniqueMaterialsActualCostUsd,
      "Unique materials actual cost must be a non-negative USD amount with at most two decimals.",
    );
  }

  let finishedGoodsUnits = null;
  if (
    Object.prototype.hasOwnProperty.call(body, "finishedGoodsUnits") &&
    body.finishedGoodsUnits !== null &&
    body.finishedGoodsUnits !== undefined &&
    body.finishedGoodsUnits !== ""
  ) {
    finishedGoodsUnits = parseNonNegativeWholeUnits(
      body.finishedGoodsUnits,
      "Finished goods units must be a whole number from 0 through the proposed reduction.",
    );
    if (finishedGoodsUnits > proposedReductionUnits) {
      fail("Finished goods units cannot be greater than the proposed reduction.", 400);
    }
  }

  let standardMaterialsActualCostUsd = null;
  if (
    Object.prototype.hasOwnProperty.call(body, "standardMaterialsActualCostUsd") &&
    body.standardMaterialsActualCostUsd !== null &&
    body.standardMaterialsActualCostUsd !== undefined &&
    body.standardMaterialsActualCostUsd !== ""
  ) {
    standardMaterialsActualCostUsd = parseUsdCost(
      body.standardMaterialsActualCostUsd,
      "Standard materials actual cost must be a non-negative USD amount with at most two decimals.",
    );
  }

  let purchaseToDemandDays = null;
  if (
    Object.prototype.hasOwnProperty.call(body, "purchaseToDemandDays") &&
    body.purchaseToDemandDays !== null &&
    body.purchaseToDemandDays !== undefined &&
    body.purchaseToDemandDays !== ""
  ) {
    purchaseToDemandDays = parseNonNegativeWholeUnits(
      body.purchaseToDemandDays,
      "Days between purchase and the forecast demand date must be a non-negative whole number.",
    );
  }

  return {
    product: product.trim(),
    forecastUnits,
    proposedReductionUnits,
    timing,
    uniqueMaterialsActualCostUsd,
    finishedGoodsUnits,
    standardMaterialsActualCostUsd,
    purchaseToDemandDays,
  };
}

function parsePositiveWholeUnits(raw, message) {
  if (raw === null || raw === undefined || raw === "") fail(message, 400);
  if (typeof raw === "boolean") fail(message, 400);
  if (typeof raw === "number") {
    if (!Number.isInteger(raw) || raw <= 0) fail(message, 400);
    return raw;
  }
  if (typeof raw === "string") {
    const text = raw.trim();
    if (!/^\d+$/.test(text) || Number(text) <= 0) fail(message, 400);
    return Number(text);
  }
  fail(message, 400);
}

function parseNonNegativeWholeUnits(raw, message) {
  if (raw === null || raw === undefined || raw === "") fail(message, 400);
  if (typeof raw === "boolean") fail(message, 400);
  if (typeof raw === "number") {
    if (!Number.isInteger(raw) || raw < 0) fail(message, 400);
    return raw;
  }
  if (typeof raw === "string") {
    const text = raw.trim();
    if (!/^\d+$/.test(text)) fail(message, 400);
    return Number(text);
  }
  fail(message, 400);
}

function parseUsdCost(raw, message) {
  if (typeof raw === "boolean") fail(message, 400);
  if (typeof raw === "number") {
    if (!Number.isFinite(raw) || raw < 0) fail(message, 400);
    const text = String(raw);
    if (!/^\d+(?:\.\d{1,2})?$/.test(text)) fail(message, 400);
    return text;
  }
  if (typeof raw === "string") {
    const text = raw.trim();
    if (!/^\d+(?:\.\d{1,2})?$/.test(text)) fail(message, 400);
    return text;
  }
  fail(message, 400);
}

export function assertReadable(document) {
  if (document.deletionStatus !== "ACTIVE") fail(`${document.filename} is not an active source file.`);
  if (document.securityScanStatus !== "CLEAN") fail(`${document.filename} has not passed the security scan.`);
  if (document.integrityStatus !== "SERVER_VERIFIED") fail(`${document.filename} has not been verified against the stored source.`);
  if (document.extractionStatus !== "EXTRACTED") fail(`${document.filename} does not have extracted text yet.`);
  switch (document.extractionMethod) {
    case "PLAIN_TEXT":
    case "PDF_TEXT":
      return;
    case "DOCX_OOXML_EVIDENCE":
      // Operative text comes from ContractTwin's docx_reader (accepted wording only).
      // Evidence projections and comment/redline bodies must never be used as the agreement.
      return;
    case "EXTERNAL_LAYOUT_REQUIRED":
      fail(`${document.filename} needs a layout review before it can be read.`);
      return;
    default:
      fail(`${document.filename} cannot be read from its extracted text yet.`);
  }
}

function noteForSourceStatus(document, notes) {
  switch (document.sourceStatus) {
    case "CURRENT":
    case "EXECUTED":
      return;
    case "DRAFT":
      notes.push(`${document.filename} is still a draft.`);
      return;
    case "SUPERSEDED":
      notes.push(`${document.filename} is marked superseded.`);
      return;
    case "REFERENCE":
      notes.push(`${document.filename} is reference material, not the signed agreement.`);
      return;
    default:
      fail(`${document.filename} has an unknown source status.`);
  }
}

export function textFromChunks(document, chunks) {
  assertReadable(document);
  if (!Array.isArray(chunks) || chunks.length === 0 || chunks.some((chunk) => typeof chunk !== "string")) {
    fail(`${document.filename} has no extracted text.`);
  }
  if (chunks.length !== 1) fail("A canonical source text is required; retrieval chunks may overlap.");
  const text = chunks[0];
  if (!text.trim()) fail(`${document.filename} has no extracted text.`);
  if (text.includes("CONTRACTTWIN_DOCX_EVIDENCE_V1")) {
    fail(`Word evidence was found inside ${document.filename}. The reading stopped.`);
  }
  return text;
}

export function buildMatterReadingRequest({ documents, chunksByDocumentId, baseDocumentId, amendmentDocumentIds }) {
  if (!Array.isArray(documents)) fail("Documents are required.", 400);
  if (typeof baseDocumentId !== "string" || baseDocumentId.length === 0) fail("Choose the base agreement.", 400);
  if (!Array.isArray(amendmentDocumentIds)) fail("Amendments must be a list.", 400);
  const ids = [baseDocumentId, ...amendmentDocumentIds];
  if (new Set(ids).size !== ids.length) fail("A document was selected more than once.", 400);
  if (ids.length > MATTER_READING_LIMITS.documents) fail("A reading can include at most 12 documents.", 400);
  const byId = new Map(documents.map((document) => [document.id, document]));
  const selected = ids.map((id) => {
    const document = byId.get(id);
    if (!document) fail("A selected document is not in this matter.", 404);
    return document;
  });
  const base = selected[0];
  const amendments = selected.slice(1);
  if (!BASE_TYPES.has(base.documentType)) fail("The base document must be the agreement, not an amendment.", 400);
  for (const amendment of amendments) {
    if (amendment.documentType !== "AMENDMENT") fail(`${amendment.filename} is not an amendment.`, 400);
  }
  const notes = [];
  const toPayload = (document, role) => {
    const text = textFromChunks(document, chunksByDocumentId.get(document.id) ?? []);
    if (document.extractionMethod === "PDF_TEXT") {
      notes.push(`${document.filename} uses the extracted text layer. This reading does not prove layout, tables, or signatures.`);
    }
    if (document.extractionMethod === "DOCX_OOXML_EVIDENCE") {
      notes.push(`${document.filename}: Comments and tracked changes stay off the operative agreement path.`);
    }
    noteForSourceStatus(document, notes);
    return { name: `source-${document.id}`, filename: document.filename, role, text };
  };
  const basePayload = toPayload(base, "base");
  const amendmentPayloads = amendments.map((document) => toPayload(document, "amendment"));
  const size = [basePayload, ...amendmentPayloads].reduce((sum, item) => sum + item.text.length, 0);
  if (size > MATTER_READING_LIMITS.characters) fail("The extracted text is too large to read in one request.", 413);
  return {
    base: basePayload,
    amendments: amendmentPayloads,
    notes,
    documents: selected.map((document) => ({
      id: document.id,
      filename: document.filename,
      serviceName: `source-${document.id}`,
      documentType: document.documentType,
      sourceStatus: document.sourceStatus,
      extractionMethod: document.extractionMethod,
    })),
  };
}

// Preserve every citation and its service identity, adding the stored source identity.
export function projectReadingCitations(citations, documents) {
  const byName = new Map(documents.map(document => [document.serviceName, document]));
  return citations.map(citation => ({
    ...citation,
    sourceDocumentId: byName.get(citation.document_name)?.id ?? null,
    originalFilename: byName.get(citation.document_name)?.filename ?? citation.document_name,
  }));
}

export function projectReadingFacts(analysis, documents) {
  return analysis.facts.map(fact => ({ ...fact, citations: projectReadingCitations(fact.citations, documents) }));
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

// Dated entries come first in date order, then undated ones in the service's order.
// A date that is not a plain ISO-8601 calendar date is shown as undated, never reformatted or guessed.
export function projectReadingCalendar(analysis, documents) {
  const entries = (analysis.calendar ?? []).map(entry => {
    const date = typeof entry.date === "string" && ISO_DATE.test(entry.date) ? entry.date : null;
    return {
      id: entry.id,
      kind: entry.kind,
      domain: entry.domain,
      description: entry.description,
      date,
      operative: entry.operative,
      basis: entry.basis ?? "",
      depends_on: entry.depends_on ?? [],
      citations: projectReadingCitations(entry.citations ?? [], documents),
    };
  });
  const dated = entries.filter(entry => entry.date !== null).sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
  return [...dated, ...entries.filter(entry => entry.date === null)];
}

const NON_DEADLINE_WARNING_RE = /^Section [^:]+: (?:Possible walk-away\.|The (?:warranty dollar reserve|forecast volume|dollar value of consigned inventory|dollar late fee) cannot be determined)\b/;

export function projectReadingDeadlineWarnings(warnings) {
  return (warnings ?? []).filter(warning => !NON_DEADLINE_WARNING_RE.test(warning));
}

export function projectReadingDeadlines(analysis, documents) {
  const calendarEntries = (analysis.calendar ?? []).filter(entry => entry.operative);
  const dependedIds = new Set(calendarEntries.flatMap(entry => entry.depends_on ?? []));
  const assumptionsById = new Map(
    (analysis.facts ?? [])
      .filter(fact => fact.operative && fact.kind === "assumption" && (dependedIds.has(fact.id) || fact.domain === "notice"))
      .map(fact => [
        fact.id,
        {
          id: fact.id,
          kind: "assumption",
          domain: fact.domain,
          description: fact.statement,
          date: null,
          operative: fact.operative,
          basis: "Assumed convention because the cited text does not state how to count this date.",
          depends_on: Array.isArray(fact.depends_on) ? [...fact.depends_on] : [],
          citations: projectReadingCitations(fact.citations, documents),
        },
      ]),
  );
  const emittedAssumptions = new Set();
  const deadlines = [];
  for (const entry of calendarEntries) {
    const dependsOn = Array.isArray(entry.depends_on) ? [...entry.depends_on] : [];
    for (const id of dependsOn) {
      const assumption = assumptionsById.get(id);
      if (assumption && !emittedAssumptions.has(id)) {
        emittedAssumptions.add(id);
        deadlines.push(assumption);
      }
    }
    deadlines.push({
      id: entry.id,
      kind: entry.kind,
      domain: entry.domain,
      description: entry.description,
      date: entry.date,
      operative: entry.operative,
      basis: entry.basis,
      ...(typeof entry.typed_quarter_end_eligible === "boolean"
        ? { typed_quarter_end_eligible: entry.typed_quarter_end_eligible }
        : {}),
      depends_on: dependsOn,
      citations: projectReadingCitations(entry.citations, documents),
    });
  }
  for (const [id, assumption] of assumptionsById) {
    if (!emittedAssumptions.has(id)) deadlines.push(assumption);
  }
  return deadlines;
}

export function readingFactLabel(fact, uncertain) {
  const kind = { fact: "Contractual fact", inference: "Calculated inference", assumption: "Assumption" }[fact.kind] ?? "Unclassified statement";
  const status = `${fact.operative ? "current" : "superseded"} in this ${uncertain ? "conditional " : ""}reading${uncertain ? "; operative status requires review" : ""}`;
  return `${kind} — ${status}: `;
}
