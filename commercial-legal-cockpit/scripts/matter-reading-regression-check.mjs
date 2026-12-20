import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';
import * as helpers from '../lib/matterDocumentReading.mjs';
const require = createRequire(import.meta.url);
const contracttwinSrc = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../contracttwin/src');
const pythonEnv = {
  ...process.env,
  PYTHONPATH: [contracttwinSrc, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
};
const pythonBin = (() => {
  try {
    execFileSync('python', ['-V'], { stdio: 'ignore', env: pythonEnv });
    return 'python';
  } catch {
    return 'python3';
  }
})();
function load(path, mocks) {
  const code = ts.transpileModule(readFileSync(path, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function('require', 'module', 'exports', code)(name => name in mocks ? mocks[name] : require(name), module, module.exports);
  return module.exports;
}
const { chunkText } = load('lib/chunking.ts', {});
let pdfPages = [];
const { extractDocument } = load('lib/documentExtraction.ts', {
  '@/lib/chunking': { chunkText },
  '@/lib/docxExtraction': { extractDocx: () => { throw Error('Word must not be read'); } },
  unpdf: { getDocumentProxy: async () => ({}), extractText: async () => ({ text: pdfPages, totalPages: pdfPages.length }) },
});
const baseId = '00000000-0000-4000-8000-000000000001';
const aId = '00000000-0000-4000-8000-000000000002';
const bId = '00000000-0000-4000-8000-000000000003';
const base = 'Manufacturing Agreement\n\n1.1 Payment. Customer shall pay each undisputed invoice within ten (10) days after the invoice date (Net 10).\n\n1.2 Unit Prices. The unit price for product NW-100 is USD 12.40 per unit.\n';
const amend = (days, stated) => `AMENDMENT\n\nThis Amendment is entered into as of ${stated} (the "Amendment Effective Date").\n\nA. Section 1.1 of the Agreement is deleted and replaced in its entirety with the following:\n\n1.1 Payment. Customer shall pay each undisputed invoice within ${days} days after the invoice date.\n`;
const hash = text => createHash('sha256').update(text).digest('hex');
let texts, documents, sent, serviceCalls = 0, tamper = false, changeDuringAnalysis = false;
function fixture(extra = {}) {
  texts = { [baseId]: base, [aId]: amend('twenty (20)', 'March 1, 2025'), [bId]: amend('thirty (30)', 'June 1, 2025') };
  documents = Object.entries(texts).map(([id, text]) => ({ id, filename: 'x'.repeat(251) + '.txt', document_type: id === baseId ? 'MSA' : 'AMENDMENT', extraction_method: 'PLAIN_TEXT', extraction_status: 'EXTRACTED', integrity_status: 'SERVER_VERIFIED', security_scan_status: 'CLEAN', deletion_status: 'ACTIVE', source_status: 'EXECUTED', blob_pathname: id, mime_type: 'text/plain', server_sha256: hash(text), ...extra }));
}
class ContractTwinRequestError extends Error {
  constructor(message, status) {
    super(message);
    this.name = 'ContractTwinRequestError';
    this.status = status;
  }
}
const { POST } = load('app/api/matters/[id]/reading/route.ts', {
  '@/lib/access': { accessErrorResponse: () => null, requireMatterAccess: async () => {} },
  '@/lib/db': { databaseConfigured: () => true, query: async (_sql, [_matter, ids]) => ({ rows: structuredClone(documents.filter(d => ids.includes(d.id))) }) },
  '@/lib/matterDocumentReading.mjs': helpers,
  '@/lib/matterReadingSnapshots': {
    MatterReadingSnapshots: {
      signReadingBinding: () => 'a'.repeat(64),
    },
  },
  '@/lib/documentExtraction': { extractDocument },
  '@/lib/matterDocxOperativeText': {
    extractMatterDocxOperativeText: async () => {
      throw new ContractTwinRequestError('Word extract is covered by matter-docx-reading-check.', 400);
    },
  },
  '@/lib/safeErrors': { internalErrorResponse: error => { throw error; } },
  '@vercel/blob': { get: async path => ({ statusCode: 200, stream: new Response(texts[path] + (tamper ? 'tampered' : '')).body }) },
  '@/lib/contracttwinCoreClient': {
    ContractTwinRequestError,
    analyzeAgreementText: async (_url, body) => {
    sent = body; serviceCalls++;
    if (changeDuringAnalysis) documents[0].security_scan_status = "QUARANTINED";
    const raw = execFileSync(pythonBin, ['-c', `import json,sys
from contracttwin.models import AgreementInput
from contracttwin.pipeline import AnalysisRequest,analyze
x=AgreementInput.model_validate(json.load(sys.stdin))
try:
    r=analyze(AnalysisRequest(base_name=x.base.name,base_text=x.base.text,base_filename=x.base.filename,amendments=[(a.name,a.text,a.effective_date) for a in x.amendments],amendment_filenames=[a.filename for a in x.amendments]))
except ValueError as exc:
    print('REFUSAL:' + str(exc))
else:
    print(r.model_dump_json())`], { input: JSON.stringify(body), encoding: 'utf8', env: pythonEnv });
    if (raw.startsWith('REFUSAL:')) throw new ContractTwinRequestError(raw.slice('REFUSAL:'.length).trim(), 400);
    return JSON.parse(raw);
  } },
});
process.env.CONTRACTTWIN_CORE_URL = 'http://unused.test';
process.env.CONTRACTTWIN_API_KEY = 'synthetic-test';
async function read(ids = []) {
  const response = await POST(new Request('http://local/reading', { method: 'POST', body: JSON.stringify({ baseDocumentId: baseId, amendmentDocumentIds: ids }) }), { params: Promise.resolve({ id: 'synthetic-matter' }) });
  return { status: response.status, body: await response.json() };
}
function operativeDays(body) {
  return body.facts.filter(fact => fact.operative && fact.attributes.net_days !== undefined).map(fact => fact.attributes.net_days);
}
fixture();
let result = await read([aId, bId]);
assert.equal(result.status, 200);
assert.equal(result.body.relianceRecord, false);
assert.equal(result.body.approval, false);
assert.equal(result.body.readingBindingToken, 'a'.repeat(64));
assert.deepEqual(operativeDays(result.body), [30]);
assert.ok(result.body.facts.some(f => !f.operative && f.attributes.net_days === 20));
assert.equal(result.body.operativeStatusUncertain, true);
const selectedFirst = sent.amendments.map(item => item.name);
let reversed = await read([bId, aId]);
assert.equal(reversed.status, 200);
assert.deepEqual(operativeDays(reversed.body), [30]);
assert.deepEqual(sent.amendments.map(item => item.name), [...selectedFirst].reverse());
assert.equal(reversed.body.relianceRecord, false);
assert.equal(reversed.body.approval, false);
console.log('SAMPLE_API_JSON ' + JSON.stringify({ ok: reversed.body.ok, relianceRecord: reversed.body.relianceRecord, approval: reversed.body.approval, operativeStatusUncertain: reversed.body.operativeStatusUncertain, operativeNetDays: operativeDays(reversed.body) }));
assert.equal(sent.base.filename.length, 255);
for (const document of [sent.base, ...sent.amendments]) assert.ok(document.name.length <= 200);
assert.notEqual(sent.amendments[0].name, sent.amendments[1].name);
for (const fact of result.body.facts) for (const citation of fact.citations) {
  assert.ok(citation.sourceDocumentId);
  assert.equal(citation.originalFilename.length, 255);
  assert.ok(texts[citation.sourceDocumentId].includes(citation.quote));
}
fixture();
texts[aId] = 'AMENDMENT\n\nA. Section 1.1 of the Agreement is deleted and replaced in its entirety with the following:\n\n1.1 Payment. Customer shall pay each undisputed invoice within twenty (20) days after the invoice date.\n';
documents[1].server_sha256 = hash(texts[aId]);
result = await read([aId]);
assert.equal(result.status, 400);
assert.equal(result.body.ok, false);
assert.match(result.body.error, /no stated effective date/);
console.log('UNDATED_REFUSAL ' + JSON.stringify({ ok: result.body.ok, error: result.body.error }));
fixture();
texts[aId] = amend('twenty (20)', 'March 1, 2025');
texts[bId] = amend('thirty (30)', 'March 1, 2025');
documents[1].server_sha256 = hash(texts[aId]);
documents[2].server_sha256 = hash(texts[bId]);
result = await read([bId, aId]);
assert.equal(result.status, 400);
assert.match(result.body.error, /ambiguous/);
assert.match(result.body.error, /2025-03-01/);
console.log('TIED_DATE_REFUSAL ' + JSON.stringify({ ok: result.body.ok, error: result.body.error }));
const completeBase = [
  '1. Pricing',
  '',
  '1.1 Payment. Customer shall pay each undisputed invoice within sixty (60) days after the invoice date.',
  '',
  '1.2 Firm Period. The first thirty (30) days are non-cancellable and non-returnable (NCNR).',
  '',
  '1.3 Inventory. Customer shall pay an Excess and Obsolete exposure of USD 10000.00 for the named program.',
].join('\n');
fixture();
texts[baseId] = completeBase;
texts[aId] = amend('twenty (20)', 'March 1, 2025');
documents[0].server_sha256 = hash(texts[baseId]);
documents[1].server_sha256 = hash(texts[aId]);
result = await read([aId]);
assert.equal(result.status, 200);
assert.deepEqual(operativeDays(result.body), [20]);
assert.equal(result.body.warnings.some(warning => warning.includes('was not applied')), false);
assert.equal(result.body.operativeStatusUncertain, false);
fixture();
texts[baseId] = completeBase;
texts[aId] = 'This Amendment is entered into as of June 1, 2025 (the "Amendment Effective Date").\nSection 1.1 is amended by substituting thirty (30) days for sixty (60) days.\n';
documents[0].server_sha256 = hash(texts[baseId]);
documents[1].server_sha256 = hash(texts[aId]);
result = await read([aId]);
assert.equal(result.status, 200);
assert.deepEqual(operativeDays(result.body), [30]);
assert.equal(result.body.warnings.some(warning => warning.includes('was not applied')), false);
const substitutedPayment = result.body.facts.find(fact => fact.operative && fact.attributes.net_days === 30);
assert.deepEqual(substitutedPayment.citations.map(citation => citation.sourceDocumentId), [aId, baseId], 'A substituted term cites the amendment instruction and the original line');
assert.equal(substitutedPayment.citations[0].quote, 'Section 1.1 is amended by substituting thirty (30) days for sixty (60) days.');
assert.ok(substitutedPayment.citations[1].quote.includes('sixty (60) days'));
for (const citation of substitutedPayment.citations) assert.ok(texts[citation.sourceDocumentId].includes(citation.quote));
assert.ok(result.body.facts.some(fact => !fact.operative && fact.attributes.net_days === 60));
assert.ok(result.body.facts.some(fact => fact.domain === 'precedence' && fact.attributes.substitution_section === '1.1'));
console.log('SUBSTITUTED_AMENDMENT ' + JSON.stringify({ operativeNetDays: operativeDays(result.body), citations: substitutedPayment.citations.map(citation => citation.sourceDocumentId) }));
fixture();
texts[baseId] = completeBase;
texts[aId] = 'This Amendment is entered into as of June 1, 2025 (the "Amendment Effective Date").\nSection 1.1 is amended by substituting "thirty (30)" for "ninety (90)".\n';
documents[0].server_sha256 = hash(texts[baseId]);
documents[1].server_sha256 = hash(texts[aId]);
result = await read([aId]);
assert.equal(result.status, 200);
assert.deepEqual(operativeDays(result.body), [60]);
assert.ok(result.body.warnings.some(warning => warning.includes('was not applied') && warning.includes('"ninety (90)" does not appear')));
assert.equal(result.body.operativeStatusUncertain, true);
const unchangedPayment = result.body.facts.find(fact => fact.operative && fact.attributes.net_days === 60);
assert.match(helpers.readingFactLabel(unchangedPayment, result.body.operativeStatusUncertain), /operative status requires review/);
console.log('UNRESOLVED_SUBSTITUTION ' + JSON.stringify({ operativeStatusUncertain: result.body.operativeStatusUncertain, operativeNetDays: operativeDays(result.body), warnings: result.body.warnings }));
fixture(); texts[aId] = 'This Amendment is entered into as of March 1, 2025 (the "Amendment Effective Date").\nSection 1.1 is deleted and replaced with language to be agreed.';
documents[1].server_sha256 = hash(texts[aId]);
result = await read([aId]);
assert.ok(result.body.warnings.some(w => w.includes('could not be read')));
assert.equal(result.body.operativeStatusUncertain, true);
fixture();
texts[baseId] = base + '\n2. Manufacturing. ' + 'Manufacturer shall build assemblies to Customer specifications. '.repeat(140) + '\n\n3. Inventory. Customer shall buy obsolete inventory.';
documents[0].server_sha256 = hash(texts[baseId]);
assert.ok(chunkText(texts[baseId]).length > 1);
result = await read();
assert.equal(result.status, 200);
assert.equal(sent.base.text, texts[baseId]);
assert.equal(sent.base.text.split('3. Inventory.').length, 2);
pdfPages = [texts[baseId], '4. Delivery. Delivery is EXW.\n4.1 Repetition. Delivery is EXW.'];
const extracted = await extractDocument(new ArrayBuffer(0), 'application/pdf');
assert.equal(extracted.canonicalText, pdfPages.join('\n\n'));
assert.ok(extracted.chunks.length > 2);
fixture(); tamper = true;
assert.equal((await read()).status, 409);
tamper = false;
fixture({ security_scan_status: 'QUARANTINED' });
assert.equal((await read()).status, 409);
const projected = helpers.projectReadingFacts({ facts: ['fact', 'inference', 'assumption'].map((kind, i) => ({ id: String(i), kind, operative: true, statement: kind, citations: i === 2 ? [] : [{ document_name: 'source-a', quote: base }, { document_name: 'source-b', quote: amend('30') }] })) }, [{ id: 'a', serviceName: 'source-a', filename: 'base.txt' }, { id: 'b', serviceName: 'source-b', filename: 'amendment.txt' }]);
assert.deepEqual(projected.map(f => f.kind), ['fact', 'inference', 'assumption']);
assert.equal(projected[0].citations.length, 2);
assert.equal(projected[2].citations.length, 0);
assert.match(helpers.readingFactLabel(projected[1], false), /^Calculated inference/);
assert.match(helpers.readingFactLabel(projected[2], true), /^Assumption — current in this conditional reading; operative status requires review/);
console.log('Matter reading regressions passed: stated-date order, undated refusal, tied-date refusal, warnings, canonical text, filenames, provenance, kinds, integrity guards. DB/blob/access/PDF extraction mocked.');
fixture();
texts[baseId] = `LEAP MANUFACTURING AGREEMENT

This Agreement is entered into as of February 29, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.

The initial term begins on the Effective Date and continues until March 1, 2025.

1. Pricing

1.1 Price Notice. Manufacturer shall give written notice at least sixty (60) days before each anniversary of the Effective Date before an annual price adjustment may take effect.
`;
documents[0].server_sha256 = hash(texts[baseId]);
result = await read();
assert.equal(result.status, 200);
assert.ok(result.body.facts.some(f => f.kind === 'assumption' && f.statement.includes('February 28')));
assert.ok(result.body.facts.some(f => f.kind === 'inference'));
assert.ok(result.body.facts.some(f => f.kind === 'fact'));
assert.ok(result.body.facts.filter(f => f.kind !== 'fact').every(f => f.citations.length));
// Reject legacy multi-chunk reconstruction, even when repeated prose looks identical.
assert.throws(() => helpers.textFromChunks({ filename: 'legacy', deletionStatus: 'ACTIVE', securityScanStatus: 'CLEAN', integrityStatus: 'SERVER_VERIFIED', extractionStatus: 'EXTRACTED', extractionMethod: 'PLAIN_TEXT' }, ['same sentence', 'same sentence']), /canonical/);
console.log('Actual leap-day manufacturing agreement preserves facts, inferences, assumptions and their citations.');
// Conditional chronology must still distinguish current and superseded versions.
assert.match(helpers.readingFactLabel({ kind: 'fact', operative: false }, true), /superseded in this conditional reading/);
assert.match(helpers.readingFactLabel({ kind: 'fact', operative: true }, true), /current in this conditional reading/);
fixture();
texts[baseId] = '1. Inventory\n\n1.1 Liability. Customer shall pay an Excess and Obsolete exposure of USD 10000.00 for the named program.\n';
documents[0].server_sha256 = hash(texts[baseId]);
result = await read();
const citedImpacts = result.body.impacts.filter(impact => impact.citations.length);
assert.ok(citedImpacts.length, 'Explicit E&O amount should produce a cited impact');
for (const impact of citedImpacts) for (const citation of impact.citations) {
 assert.ok(citation.sourceDocumentId, 'Impact citation must map to stored document');
 assert.equal(citation.originalFilename.length,255);
}
// Minimal synthetic two-page PDF: real unpdf decoding, long pages, repeated prose kept.
function syntheticPdf() {
 const objects = ['<< /Type /Catalog /Pages 2 0 R >>','<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>',
 '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 6 0 R >>',
 '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 7 0 R >>',
 '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'];
 for (let page=0;page<2;page++) {
  const lines=Array.from({length:65},(_,i)=>`Section ${page+1}.${i+1}. Manufacturer shall build assemblies to approved specifications.`);
  const stream='BT /F1 7 Tf 30 760 Td 10 TL '+lines.map(line=>`(${line}) Tj T*`).join('\n')+' ET';
  objects.push(`<< /Length ${Buffer.byteLength(stream)} >>\nstream\n${stream}\nendstream`);
 }
 let pdf='%PDF-1.4\n'; const offsets=[0];
 for (const [i,object] of objects.entries()) { offsets.push(Buffer.byteLength(pdf));pdf+=`${i+1} 0 obj\n${object}\nendobj\n`; }
 const xref=Buffer.byteLength(pdf);
 pdf+=`xref\n0 ${objects.length+1}\n0000000000 65535 f \n`+offsets.slice(1).map(n=>`${String(n).padStart(10,'0')} 00000 n \n`).join('')+`trailer\n<< /Size ${objects.length+1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF`;
 return Uint8Array.from(Buffer.from(pdf)).buffer;
}
const realExtraction=load('lib/documentExtraction.ts', { '@/lib/chunking':{chunkText}, '@/lib/docxExtraction':{extractDocx:()=>{throw Error('Unexpected Word path');}}, unpdf:await import('unpdf') });
const pdfResult=await realExtraction.extractDocument(syntheticPdf(),'application/pdf');
assert.equal(pdfResult.pageCount,2);
assert.ok(pdfResult.chunks.length>2);
assert.equal(pdfResult.canonicalText.split('Manufacturer shall build assemblies to approved specifications.').length-1,130);
for (let page=1;page<=2;page++) for(let section=1;section<=65;section++) assert.equal(pdfResult.canonicalText.split(`Section ${page}.${section}. `).length-1,1);
console.log('PASS actual PDF decoder: two long pages, 130 unique numbered clauses, genuine repeated language preserved once per source occurrence.');

fixture(); changeDuringAnalysis=true;
assert.equal((await read()).status,409,'A source quarantined while analysis runs must not publish a reading');
changeDuringAnalysis=false;

// The matter reading passes the reader's notice calendar through with mapped citations.
fixture();
texts[baseId] = `TERM AGREEMENT

This Agreement is entered into as of January 15, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.

The initial term begins on the Effective Date and continues until January 14, 2027.

4. Termination

4.1 Non-Renewal. Either party may terminate this Agreement by written notice at least ninety (90) days before the expiration of the then-current term.

4.2 Convenience. Either party may terminate this Agreement for convenience by written notice at least thirty (30) days before the termination date.
`;
documents[0].server_sha256 = hash(texts[baseId]);
result = await read();
assert.equal(result.status, 200);
assert.ok(Array.isArray(result.body.calendar), 'The matter reading must include the notice calendar');
const calendarDates = result.body.calendar.map(entry => entry.date);
assert.deepEqual(calendarDates.filter(Boolean), ['2024-01-15', '2026-10-16', '2027-01-14'], 'Dated entries are the stated dates and the counted term-end notice, in date order');
for (const date of calendarDates.filter(Boolean)) assert.match(date, /^\d{4}-\d{2}-\d{2}$/);
assert.equal(calendarDates.indexOf(null) > calendarDates.lastIndexOf('2027-01-14'), true, 'Undated entries follow dated ones');
const termEndNotice = result.body.calendar.find(entry => entry.date === '2026-10-16');
assert.equal(termEndNotice.kind, 'inference');
assert.equal(termEndNotice.domain, 'termination');
assert.ok(termEndNotice.basis.includes('90 calendar days'));
assert.ok(termEndNotice.citations.some(citation => citation.quote.includes('4.1 Non-Renewal')));
const convenience = result.body.calendar.find(entry => entry.citations.some(citation => citation.quote.includes('4.2 Convenience')));
assert.equal(convenience.date, null);
assert.match(convenience.description, /no calendar date can be determined/);
for (const entry of result.body.calendar) for (const citation of entry.citations) {
  assert.equal(citation.sourceDocumentId, baseId);
  assert.equal(citation.originalFilename.length, 255);
  assert.ok(texts[baseId].includes(citation.quote), 'Calendar citations quote the stored source text');
}
console.log('CALENDAR ' + JSON.stringify(result.body.calendar.map(entry => ({ date: entry.date, domain: entry.domain, kind: entry.kind }))));

const { POST: postDeadlines } = load('app/api/matters/[id]/reading/deadlines/route.ts', {
  '@/lib/access': { accessErrorResponse: () => null, requireMatterAccess: async () => {} },
  '@/lib/db': { databaseConfigured: () => true, query: async (_sql, [_matter, ids]) => ({ rows: structuredClone(documents.filter(d => ids.includes(d.id))) }) },
  '@/lib/matterDocumentReading.mjs': helpers,
  '@/lib/documentExtraction': { extractDocument },
  '@/lib/matterDocxOperativeText': {
    extractMatterDocxOperativeText: async () => {
      throw new ContractTwinRequestError('Word extract is covered by matter-docx-reading-check.', 400);
    },
  },
  '@/lib/safeErrors': { internalErrorResponse: error => { throw error; } },
  '@vercel/blob': { get: async path => ({ statusCode: 200, stream: new Response(texts[path] + (tamper ? 'tampered' : '')).body }) },
  '@/lib/contracttwinCoreClient': { ContractTwinRequestError, analyzeAgreementText: async (_url, body) => {
    const raw = execFileSync(pythonBin, ['-c', `import json,sys
from contracttwin.models import AgreementInput
from contracttwin.pipeline import AnalysisRequest,analyze
x=AgreementInput.model_validate(json.load(sys.stdin))
try:
    r=analyze(AnalysisRequest(base_name=x.base.name,base_text=x.base.text,base_filename=x.base.filename,amendments=[(a.name,a.text,a.effective_date) for a in x.amendments],amendment_filenames=[a.filename for a in x.amendments]))
except ValueError as exc:
    print('REFUSAL:' + str(exc))
else:
    print(r.model_dump_json())`], { input: JSON.stringify(body), encoding: 'utf8', env: pythonEnv });
    if (raw.startsWith('REFUSAL:')) throw new ContractTwinRequestError(raw.slice('REFUSAL:'.length).trim(), 400);
    return JSON.parse(raw);
  } },
});
fixture();
texts[baseId] = readFileSync('../contracttwin/tests/fixtures/harborline_msa.txt', 'utf8');
texts[aId] = readFileSync('../contracttwin/tests/fixtures/harborline_amendment_1.txt', 'utf8');
documents[0].filename = 'harborline_msa.txt';
documents[0].server_sha256 = hash(texts[baseId]);
documents[1].filename = 'harborline_amendment_1.txt';
documents[1].server_sha256 = hash(texts[aId]);
const deadlinesRes = await postDeadlines(new Request('http://local/reading/deadlines', { method: 'POST', body: JSON.stringify({ baseDocumentId: baseId, amendmentDocumentIds: [aId] }) }), { params: Promise.resolve({ id: 'synthetic-matter' }) });
assert.equal(deadlinesRes.status, 200);
const deadlinesBody = await deadlinesRes.json();
assert.equal(deadlinesBody.ok, true);
assert.equal(deadlinesBody.relianceRecord, false);
assert.equal(deadlinesBody.approval, false);
assert.equal(deadlinesBody.operativeStatusUncertain, false);
assert.deepEqual(deadlinesBody.warnings, []);
assert.equal('impacts' in deadlinesBody, false);
assert.deepEqual(deadlinesBody.deadlines.map(d => [d.date, d.kind, d.domain]), [
  ['2024-01-15', 'fact', 'general'],
  ['2027-01-14', 'fact', 'general'],
  ['2025-03-01', 'fact', 'general'],
  ['2025-01-15', 'inference', 'pricing'],
  ['2024-11-16', 'inference', 'notice'],
  ['2026-01-15', 'inference', 'pricing'],
  ['2025-11-16', 'inference', 'notice'],
  [null, 'fact', 'excess_and_obsolete'],
  ['2025-07-14', 'inference', 'excess_and_obsolete'],
  [null, 'fact', 'termination'],
]);
assert.doesNotMatch(JSON.stringify(deadlinesBody.deadlines), /2025-07-21/);
const priceNotices = deadlinesBody.deadlines.filter(d => d.domain === 'notice');
assert.deepEqual(priceNotices.map(d => d.date), ['2024-11-16', '2025-11-16']);
assert.ok(priceNotices.every(d => new Set(d.citations.map(c => c.quote)).size >= 2));
assert.ok(deadlinesBody.deadlines.every(d => !('amount' in d) && !('currency' in d)));
const convenienceTermination = deadlinesBody.deadlines.find(d => d.domain === 'termination');
assert.ok(convenienceTermination);
assert.equal(convenienceTermination.date, null);
assert.match(convenienceTermination.description, /30 days/);

// AC3(a) live Python: Harborline base only -> E&O rule only, no E&O date
const baseOnlyRes = await postDeadlines(new Request('http://local/reading/deadlines', { method: 'POST', body: JSON.stringify({ baseDocumentId: baseId, amendmentDocumentIds: [] }) }), { params: Promise.resolve({ id: 'synthetic-matter' }) });
const baseOnlyBody = await baseOnlyRes.json();
const baseOnlyEo = baseOnlyBody.deadlines.filter(d => d.domain === 'excess_and_obsolete');
assert.equal(baseOnlyEo.length, 1);
assert.equal(baseOnlyEo[0].date, null);
assert.match(baseOnlyEo[0].description, /15 business days.*cannot be determined/);

// AC3(b) live Python: missing business-day meaning -> undated with reason
texts[baseId] = '1. Notices\n\n1.1 E&O Notice. Customer shall give written notice of claimed Excess and Obsolete inventory no later than ten (10) business days after June 30, 2025.\n';
documents[0].filename = 'missing-business-day.txt';
documents[0].server_sha256 = hash(texts[baseId]);
const noBizRes = await postDeadlines(new Request('http://local/reading/deadlines', { method: 'POST', body: JSON.stringify({ baseDocumentId: baseId, amendmentDocumentIds: [] }) }), { params: Promise.resolve({ id: 'synthetic-matter' }) });
const noBizBody = await noBizRes.json();
assert.ok(noBizBody.deadlines.every(d => d.date === null));
assert.ok(noBizBody.deadlines.some(d => /business-day meaning is missing.*cannot be determined/.test(d.description)));

// AC5 live Python: February 29 effective date -> Assumption item + 2024-12-30 and 2025-02-28 naming it
texts[baseId] = 'LEAP AGREEMENT\n\nThis Leap Agreement is entered into as of February 29, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\nThe initial term begins on the Effective Date and continues until March 1, 2025.\n\n1. Pricing\n\n1.1 Price Notice. Manufacturer shall give written notice at least sixty (60) days before each anniversary of the Effective Date before an annual price adjustment may take effect.\n';
documents[0].filename = 'leap-msa.txt';
documents[0].server_sha256 = hash(texts[baseId]);
const leapRes = await postDeadlines(new Request('http://local/reading/deadlines', { method: 'POST', body: JSON.stringify({ baseDocumentId: baseId, amendmentDocumentIds: [] }) }), { params: Promise.resolve({ id: 'synthetic-matter' }) });
const leapBody = await leapRes.json();
const leapAssumption = leapBody.deadlines.find(d => d.kind === 'assumption');
assert.ok(leapAssumption);
assert.match(leapAssumption.citations[0].quote, /February 29, 2024 \(the "Effective Date"\)/);
for (const iso of ['2024-12-30', '2025-02-28']) {
  const row = leapBody.deadlines.find(d => d.date === iso);
  assert.ok(row && row.depends_on.includes(leapAssumption.id));
}

// Cedarline live Python: effective date plus undated termination/EOL periods; no dollar amounts
texts[baseId] = readFileSync('../contracttwin/tests/fixtures/cedarline_terms.txt', 'utf8');
documents[0].filename = 'cedarline_terms.txt';
documents[0].server_sha256 = hash(texts[baseId]);
const cedarRes = await postDeadlines(new Request('http://local/reading/deadlines', { method: 'POST', body: JSON.stringify({ baseDocumentId: baseId, amendmentDocumentIds: [] }) }), { params: Promise.resolve({ id: 'synthetic-matter' }) });
const cedarBody = await cedarRes.json();
assert.deepEqual(cedarBody.deadlines.map(d => [d.date, d.domain]), [
  ['2025-02-01', 'general'],
  [null, 'termination'],
  [null, 'forecast'],
]);
assert.doesNotMatch(JSON.stringify(cedarBody.deadlines), /250000/);

console.log('HARBORLINE_DEADLINES_JSON ' + JSON.stringify(deadlinesBody));

