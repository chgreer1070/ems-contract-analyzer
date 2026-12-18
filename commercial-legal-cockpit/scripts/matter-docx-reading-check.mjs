/**
 * Synthetic-only Word reading checks for matter documents.
 * Covers: clean accepted DOCX, comments+redlines off the agreement path, fail-closed.
 *
 * Invokes ContractTwin Python through PYTHONPATH=../contracttwin/src so the package
 * does not need to be installed globally (same cockpit-to-source pattern as the
 * matter reading regressions).
 */
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";
import { comment, fixture, p, replacement, revision, story, text } from "../validation/docx/fixtures.mjs";
import * as helpers from "../lib/matterDocumentReading.mjs";
import { createTypeScriptLoader } from "./ts-test-loader.mjs";

const require = createRequire(import.meta.url);
const DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const baseId = "00000000-0000-4000-8000-0000000000d1";
const realLoad = createTypeScriptLoader();
const contracttwinSrc = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../contracttwin/src");
const pythonEnv = {
  ...process.env,
  PYTHONPATH: [contracttwinSrc, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
};

function load(pathName, mocks) {
  const code = ts.transpileModule(readFileSync(pathName, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const module = { exports: {} };
  new Function("require", "module", "exports", code)(
    (name) => (name in mocks ? mocks[name] : require(name)),
    module,
    module.exports,
  );
  return module.exports;
}

const { extractDocx } = realLoad("lib/docxExtraction.ts");
const { extractDocument } = realLoad("lib/documentExtraction.ts");

const pythonBin = (() => {
  try {
    execFileSync("python", ["-V"], { stdio: "ignore", env: pythonEnv });
    return "python";
  } catch {
    return "python3";
  }
})();

function pythonExtract(filename, bytes) {
  const raw = execFileSync(
    pythonBin,
    [
      "-c",
      `import json,sys
from contracttwin.ingest import extract_upload, IngestError
try:
    extracted = extract_upload(sys.argv[1], sys.stdin.buffer.read())
except IngestError as exc:
    print("REFUSAL:" + str(exc))
else:
    print(json.dumps({
        "text": extracted.text,
        "revisions": [item.model_dump() for item in extracted.revisions],
        "annotations": [item.model_dump() for item in extracted.annotations],
        "warnings": extracted.warnings,
    }))`,
      filename,
    ],
    { input: Buffer.from(bytes), encoding: "utf8", maxBuffer: 8 * 1024 * 1024, env: pythonEnv },
  );
  if (raw.startsWith("REFUSAL:")) return { ok: false, error: raw.slice("REFUSAL:".length).trim() };
  return { ok: true, body: JSON.parse(raw) };
}

class ContractTwinRequestError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "ContractTwinRequestError";
    this.status = status;
  }
}

const store = new Map();
const blobs = new Map();
let serviceCalls = 0;

async function analyzeAgreementText(_url, body) {
  serviceCalls += 1;
  const raw = execFileSync(
    pythonBin,
    [
      "-c",
      `import json,sys
from contracttwin.models import AgreementInput
from contracttwin.pipeline import AnalysisRequest,analyze
x=AgreementInput.model_validate(json.load(sys.stdin))
try:
    r=analyze(AnalysisRequest(base_name=x.base.name,base_text=x.base.text,base_filename=x.base.filename,amendments=[(a.name,a.text,a.effective_date) for a in x.amendments],amendment_filenames=[a.filename for a in x.amendments]))
except ValueError as exc:
    print('REFUSAL:' + str(exc))
else:
    print(r.model_dump_json())`,
    ],
    { input: JSON.stringify(body), encoding: "utf8", env: pythonEnv, maxBuffer: 32 * 1024 * 1024 },
  );
  if (raw.startsWith("REFUSAL:")) throw new ContractTwinRequestError(raw.slice("REFUSAL:".length).trim(), 400);
  return JSON.parse(raw);
}

const { assertDocxRemoteMatchesLocalEvidence } = load("lib/matterDocxOperativeText.ts", {
  "@/lib/documentExtraction": { extractDocument: async () => {
    throw new Error("assertDocxRemoteMatchesLocalEvidence unit path must not extract.");
  } },
  "@/lib/contracttwinCoreClient": { ContractTwinCoreClient: {} },
  "@/lib/matterDocumentReading.mjs": helpers,
});

async function extractMatterDocxOperativeText({ filename, bytes, mimeType, extractionMethod }) {
  const packageCheck = await extractDocument(bytes, mimeType);
  if (
    packageCheck.method !== "DOCX_OOXML_EVIDENCE" ||
    packageCheck.method !== extractionMethod ||
    !packageCheck.docxEvidence ||
    packageCheck.docxEvidence.analysisEligible !== true
  ) {
    throw new helpers.MatterReadingError(
      `${filename} is unsupported, corrupted, or ambiguous and cannot be read as the agreement.`,
      409,
    );
  }
  const result = pythonExtract(filename, bytes);
  if (!result.ok) throw new ContractTwinRequestError(result.error, 400);
  assertDocxRemoteMatchesLocalEvidence(filename, packageCheck.docxEvidence, result.body.text);
  const warnings = [];
  if (result.body.revisions.length > 0 || result.body.annotations.length > 0) {
    warnings.push("Comments and tracked changes stay off the operative agreement path.");
  }
  warnings.push(...result.body.warnings);
  return { text: result.body.text, warnings };
}

const routeMocks = {
  "@/lib/access": { accessErrorResponse: () => null, requireMatterAccess: async () => {} },
  "@/lib/db": {
    databaseConfigured: () => true,
    query: async (_sql, [_matter, ids]) => ({
      rows: structuredClone([...store.values()].filter((document) => ids.includes(document.id))),
    }),
  },
  "@/lib/matterDocumentReading.mjs": helpers,
  "@/lib/matterReadingSnapshots": {
    MatterReadingSnapshots: {
      signReadingBinding: () => "a".repeat(64),
    },
  },
  "@/lib/documentExtraction": { extractDocument },
  "@/lib/matterDocxOperativeText": { extractMatterDocxOperativeText },
  "@/lib/safeErrors": {
    internalErrorResponse: (error) => {
      throw error;
    },
  },
  "@vercel/blob": {
    get: async (pathname) => ({
      statusCode: 200,
      stream: new Response(blobs.get(pathname)).body,
    }),
  },
  "@/lib/contracttwinCoreClient": {
    ContractTwinRequestError,
    analyzeAgreementText,
  },
};

const { POST } = load("app/api/matters/[id]/reading/route.ts", routeMocks);
const { POST: postDeadlines } = load("app/api/matters/[id]/reading/deadlines/route.ts", routeMocks);

process.env.CONTRACTTWIN_CORE_URL = "http://unused.test";
process.env.CONTRACTTWIN_API_KEY = "synthetic-test";

function putDocx(filename, bytes, extras = {}) {
  const buffer = Buffer.from(bytes);
  const hash = createHash("sha256").update(buffer).digest("hex");
  const row = {
    id: baseId,
    filename,
    document_type: "MSA",
    extraction_method: "DOCX_OOXML_EVIDENCE",
    extraction_status: "EXTRACTED",
    integrity_status: "SERVER_VERIFIED",
    security_scan_status: "CLEAN",
    deletion_status: "ACTIVE",
    source_status: "EXECUTED",
    blob_pathname: baseId,
    mime_type: DOCX_MIME,
    server_sha256: hash,
    ...extras,
  };
  store.clear();
  blobs.clear();
  store.set(baseId, row);
  blobs.set(baseId, buffer);
  return row;
}

async function readMatter() {
  const response = await POST(
    new Request("http://local/reading", {
      method: "POST",
      body: JSON.stringify({ baseDocumentId: baseId, amendmentDocumentIds: [] }),
    }),
    { params: Promise.resolve({ id: "synthetic-docx-matter" }) },
  );
  return { status: response.status, body: await response.json() };
}

async function readDeadlines() {
  const response = await postDeadlines(
    new Request("http://local/reading/deadlines", {
      method: "POST",
      body: JSON.stringify({ baseDocumentId: baseId, amendmentDocumentIds: [] }),
    }),
    { params: Promise.resolve({ id: "synthetic-docx-matter" }) },
  );
  return { status: response.status, body: await response.json() };
}

// (1) Accepted clean DOCX agreement
const cleanBytes = await fixture({
  body: p(text("1.1 Payment. Customer shall pay each undisputed invoice within thirty (30) days after the invoice date.")),
});
const cleanPackage = extractDocx(cleanBytes);
assert.equal(cleanPackage.evidence.analysisEligible, true);
const cleanPython = pythonExtract("clean-msa.docx", cleanBytes);
assert.equal(cleanPython.ok, true);
assert.match(cleanPython.body.text, /thirty \(30\) days/);
putDocx("clean-msa.docx", cleanBytes);
serviceCalls = 0;
let result = await readMatter();
assert.equal(result.status, 200, JSON.stringify(result.body));
assert.equal(result.body.relianceRecord, false);
assert.equal(result.body.approval, false);
assert.equal(serviceCalls, 1);
const paymentFact = result.body.facts.find(
  (fact) =>
    /Operative payment term is 30 days after the invoice date/i.test(fact.statement) &&
    fact.citations.some((citation) =>
      /1\.1 Payment\. Customer shall pay each undisputed invoice within thirty \(30\) days after the invoice date/.test(
        citation.quote,
      ),
    ),
);
assert.ok(paymentFact, JSON.stringify(result.body.facts));
assert.match(result.body.notes.join("\n"), /Comments and tracked changes stay off the operative agreement path/);
console.log("PASS clean accepted DOCX reads through the matter path");

serviceCalls = 0;
const deadlinesResult = await readDeadlines();
assert.equal(deadlinesResult.status, 200, JSON.stringify(deadlinesResult.body));
assert.equal(deadlinesResult.body.relianceRecord, false);
assert.equal(deadlinesResult.body.approval, false);
assert.equal(serviceCalls, 1);
assert.ok(Array.isArray(deadlinesResult.body.deadlines));
assert.match(deadlinesResult.body.notes.join("\n"), /Comments and tracked changes stay off the operative agreement path/);
console.log("PASS clean accepted DOCX reads through the notice-deadlines path");

// (2) Comments and tracked changes stay off the agreement path
const negotiatedBody =
  p(text("1. Pricing")) +
  replacement +
  p(
    text("1.2 Scope. The services cover assemblies.") +
      '<w:commentRangeStart w:id="0"/>' +
      text(" Extra accepted words.") +
      '<w:commentRangeEnd w:id="0"/>' +
      '<w:r><w:commentReference w:id="0"/></w:r>',
  );
const negotiatedBytes = await fixture({
  body: negotiatedBody,
  parts: {
    "word/comments.xml": {
      kind: "comments",
      xml: story("comments", comment("0", "COMMENT_LEAK_MARKER not contract text.")),
    },
  },
});
const negotiatedPackage = extractDocx(negotiatedBytes);
assert.equal(negotiatedPackage.evidence.analysisEligible, true, JSON.stringify(negotiatedPackage.evidence.issues));
const negotiatedPython = pythonExtract("negotiated-msa.docx", negotiatedBytes);
assert.equal(negotiatedPython.ok, true);
assert.match(negotiatedPython.body.text, /60 days/);
assert.doesNotMatch(negotiatedPython.body.text, /30 days/);
assert.doesNotMatch(negotiatedPython.body.text, /COMMENT_LEAK_MARKER/);
assert.ok(negotiatedPython.body.revisions.some((item) => item.kind === "deletion" && item.text.includes("30")));
assert.ok(negotiatedPython.body.annotations.some((item) => item.kind === "comment" && item.text.includes("COMMENT_LEAK_MARKER") && item.operative === false));
putDocx("negotiated-msa.docx", negotiatedBytes);
result = await readMatter();
assert.equal(result.status, 200, JSON.stringify(result.body));
const quoted = result.body.facts.flatMap((fact) => fact.citations.map((citation) => citation.quote)).join("\n");
assert.doesNotMatch(quoted, /COMMENT_LEAK_MARKER/);
assert.doesNotMatch(result.body.notes.concat(result.body.warnings).join("\n"), /COMMENT_LEAK_MARKER/);
assert.match(result.body.notes.concat(result.body.warnings).join("\n"), /Comments and tracked changes stay off the operative agreement path/);
console.log("PASS comments and redlines stay off the operative agreement path");

// Short reviewer comments that also appear in the body must not 409 as "leaks".
const shortCommentBytes = await fixture({
  body: p(
    text("1.1 Payment. Customer shall pay each undisputed invoice within thirty (30) days after the invoice date.") +
      '<w:commentRangeStart w:id="0"/>' +
      text(" Section a stays operative.") +
      '<w:commentRangeEnd w:id="0"/>' +
      '<w:r><w:commentReference w:id="0"/></w:r>' +
      '<w:commentRangeStart w:id="1"/>' +
      text(" Keep clause 1.") +
      '<w:commentRangeEnd w:id="1"/>' +
      '<w:r><w:commentReference w:id="1"/></w:r>',
  ),
  parts: {
    "word/comments.xml": {
      kind: "comments",
      xml: story("comments", comment("0", "a") + comment("1", "1")),
    },
  },
});
const shortCommentPackage = extractDocx(shortCommentBytes);
assert.equal(shortCommentPackage.evidence.analysisEligible, true, JSON.stringify(shortCommentPackage.evidence.issues));
assert.ok(shortCommentPackage.evidence.comments.some((item) => item.text === "a"));
assert.ok(shortCommentPackage.evidence.comments.some((item) => item.text === "1"));
putDocx("short-comment-msa.docx", shortCommentBytes);
result = await readMatter();
assert.equal(result.status, 200, JSON.stringify(result.body));
assert.equal(result.body.ok, true);
assert.match(result.body.notes.concat(result.body.warnings).join("\n"), /Comments and tracked changes stay off the operative agreement path/);
assert.ok(
  result.body.facts.some((fact) =>
    fact.citations.some((citation) =>
      /1\.1 Payment\. Customer shall pay each undisputed invoice within thirty \(30\) days after the invoice date/.test(
        citation.quote,
      ),
    ),
  ),
  JSON.stringify(result.body.facts),
);
console.log("PASS short comments that also appear in body text do not false-positive as leaks");

// (3) Fail-closed on unsupported / ambiguous DOCX
const ambiguousBytes = await fixture({
  body: p(revision("ins", "8", "Synthetic A", "One clause") + revision("ins", "8", "Synthetic B", "Another clause")),
});
const ambiguousPackage = extractDocx(ambiguousBytes);
assert.equal(ambiguousPackage.evidence.analysisEligible, false);
putDocx("ambiguous-msa.docx", ambiguousBytes);
result = await readMatter();
assert.equal(result.status, 409);
assert.equal(result.body.ok, false);
assert.match(result.body.error, /unsupported, corrupted, or ambiguous/i);
console.log("PASS fail-closed ambiguous DOCX");

const corruptPython = pythonExtract("corrupt.docx", Buffer.from("not-a-zip"));
assert.equal(corruptPython.ok, false);
putDocx("corrupt.docx", Buffer.from("PK\x03\x04not-a-real-docx"));
result = await readMatter();
assert.equal(result.status, 409);
assert.equal(result.body.ok, false);
console.log("PASS fail-closed corrupted DOCX");

// Null / non-object JSON from a 200 extract response must become a service error.
const { ContractTwinCoreClient: LiveCoreClient, ContractTwinRequestError: LiveRequestError } = load(
  "lib/contracttwinCoreClient.ts",
  {},
);
await assert.rejects(
  () =>
    LiveCoreClient.extractDocumentText(
      "http://unused.test",
      { filename: "null.docx", bytes: new Uint8Array([1, 2, 3]), mimeType: DOCX_MIME },
      {
        apiKey: "synthetic-test",
        fetchImpl: async () =>
          new Response("null", {
            status: 200,
            headers: { "content-type": "application/json" },
          }),
      },
    ),
  (error) =>
    error instanceof LiveRequestError &&
    error.status === 502 &&
    /invalid JSON response/i.test(error.message),
);
await assert.rejects(
  () =>
    LiveCoreClient.extractDocumentText(
      "http://unused.test",
      { filename: "array.docx", bytes: new Uint8Array([1, 2, 3]), mimeType: DOCX_MIME },
      {
        apiKey: "synthetic-test",
        fetchImpl: async () =>
          new Response("[]", {
            status: 200,
            headers: { "content-type": "application/json" },
          }),
      },
    ),
  (error) =>
    error instanceof LiveRequestError &&
    error.status === 502 &&
    /invalid JSON response/i.test(error.message),
);
console.log("PASS null/non-object extract JSON becomes a clear service error");

// Whole-text verification: leaked duplicate comment tokens fail; cross-paragraph quotes do not.
const crossParagraphEvidence = {
  stories: [
    {
      kind: "body",
      paragraphs: [{ proposedText: "Para one ends here." }, { proposedText: "Para two begins here." }],
    },
  ],
  comments: [{ text: "one ends here. Para two" }],
};
assert.doesNotThrow(() =>
  assertDocxRemoteMatchesLocalEvidence(
    "cross-paragraph.docx",
    crossParagraphEvidence,
    "Para one ends here.\nPara two begins here.",
  ),
);
console.log("PASS cross-paragraph comment quotes do not false-positive against normalized body text");

const duplicateLeakEvidence = {
  stories: [
    {
      kind: "body",
      paragraphs: [{ proposedText: "Payment terms are net thirty (30) days." }],
    },
  ],
  comments: [{ text: "Payment terms are net thirty (30) days." }],
};
assert.throws(
  () =>
    assertDocxRemoteMatchesLocalEvidence(
      "duplicate-leak.docx",
      duplicateLeakEvidence,
      "Payment terms are net thirty (30) days. Payment terms are net thirty (30) days.",
    ),
  (error) =>
    error instanceof helpers.MatterReadingError &&
    error.status === 409 &&
    /does not match the verified Word package body text/i.test(error.message),
);
console.log("PASS leaked duplicate comment tokens fail whole-text verification");

console.log("Matter DOCX reading checks passed.");
