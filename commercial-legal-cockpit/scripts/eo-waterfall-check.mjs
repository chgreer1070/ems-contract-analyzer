// Synthetic-data check for the E&O waterfall derivation (lib/eoWaterfall.ts).
// Every record below is invented. No real customer or contract data.
import assert from 'node:assert/strict';
import { buildSync } from 'esbuild';

const code = buildSync({ stdin: { contents: `export * from './lib/eoWaterfall'; export { calculateEconomics, validateDisputedEoAmount } from './lib/economics';`, resolveDir: process.cwd(), loader: 'ts' }, bundle: true, write: false, format: 'esm', platform: 'node', alias: { '@': process.cwd() } }).outputFiles[0].text;
const { deriveEoWaterfall, EoRunNotFoundError, selectEconomicsRun, NOT_DETERMINABLE, calculateEconomics, validateDisputedEoAmount } = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'));

const inputs = { annualRevenue: 100000000, grossMarginPct: 8, paymentDays: 60, baselinePaymentDays: 45, carryingCostPct: 10, inventoryOnHand: 10000000, ncnrExposure: 2000000, forecastReductionPct: 50, warrantyRatePct: 0.5, terminationCoveragePct: 60, liabilityCap: 5000000, modeledClaim: 4000000 };
const outputs = calculateEconomics(inputs);
const run = (over = {}) => ({ id: '00000000-0000-4000-8000-000000000001', agreement_version_id: 'baseline-version', inputs, outputs, formula_version: 'synthetic-formula', review_status: 'VALIDATED', is_authoritative: false, version_number: 2, version_label: 'Synthetic set', version_status: 'WORKING', created_at: '2026-01-02T00:00:00Z', ...over });
const byId = (w, id) => w.steps.find(s => s.id === id);
const near = (a, b) => assert.ok(Math.abs(a - b) < 0.01, `${a} != ${b}`);

// 1. Amounts come from the persisted run and reconcile.
let w = deriveEoWaterfall({ economicsRuns: [run()], terms: [], findings: [] });
near(byId(w, 'total').amount, 6000000);
near(byId(w, 'customer-liable').amount, 3600000);
near(byId(w, 'flex-risk').amount, outputs.terminationExposure);
near(byId(w, 'total').amount - byId(w, 'customer-liable').amount, byId(w, 'flex-risk').amount);
assert.equal(byId(w, 'disputed').amount, null, 'disputed must never be estimated');
assert.equal(byId(w, 'disputed').clauseRef, null);
assert.equal(w.source, 'matter');
assert.equal(w.basis.reviewStatus, 'VALIDATED');
assert.equal(w.basis.agreementVersion, 'v2 · Synthetic set · WORKING');
assert.ok(w.warnings.some(x => /disputed/i.test(x)));
console.log('PASS amounts derive from persisted economics run');

// 2. No economics run: every figure is not determinable.
w = deriveEoWaterfall({ economicsRuns: [], terms: [], findings: [] });
assert.ok(w.steps.every(s => s.amount === null));
assert.equal(w.basis, null);
assert.ok(w.warnings.some(x => /No persisted economics run/.test(x)));
assert.equal(NOT_DETERMINABLE, 'Not determinable from sources');
console.log('PASS missing economics yields not-determinable figures');

// 3. Run selection: authoritative beats newer validated; rejected and superseded are skipped.
const picked = selectEconomicsRun([
  run({ id: 'rejected', review_status: 'REJECTED', created_at: '2026-03-01T00:00:00Z' }),
  run({ id: 'newer-validated', created_at: '2026-02-01T00:00:00Z' }),
  run({ id: 'authoritative', is_authoritative: true, created_at: '2026-01-01T00:00:00Z' })
]);
assert.equal(picked.id, 'authoritative');
assert.equal(selectEconomicsRun([run({ id: 'u1', review_status: 'UNREVIEWED', created_at: '2026-01-01T00:00:00Z' }), run({ id: 'u2', review_status: 'UNREVIEWED', created_at: '2026-02-01T00:00:00Z' })]).id, 'u2');
assert.equal(selectEconomicsRun([run({ review_status: 'REJECTED' })]), null);
console.log('PASS economics run selection order');

// 4. Unvalidated run is flagged.
w = deriveEoWaterfall({ economicsRuns: [run({ review_status: 'UNREVIEWED' })] });
assert.ok(w.warnings.some(x => /not been validated/.test(x)));
console.log('PASS unvalidated run warning');

// 5. Missing or non-finite outputs are not invented; coverage input is used only when total exists.
w = deriveEoWaterfall({ economicsRuns: [run({ outputs: { strandedInventoryExposure: 'n/a' } })] });
assert.ok(w.steps.every(s => s.amount === null));
w = deriveEoWaterfall({ economicsRuns: [run({ inputs: { terminationCoveragePct: 60 }, outputs: JSON.stringify({ strandedInventoryExposure: 1000000 }) })] });
near(byId(w, 'customer-liable').amount, 600000);
near(byId(w, 'flex-risk').amount, 400000);
console.log('PASS partial outputs handled without estimation');

// No ledger was saved on legacy runs. Validate whichever formulas can be checked.
const legacyInputs = { inventoryOnHand: 100000, ncnrExposure: 0, forecastReductionPct: 100, terminationCoveragePct: 0, disputedEoAmount: 0 };
for (const [source, amounts] of [
  [legacyInputs, { strandedInventoryExposure: 0, terminationExposure: 0 }],
  [legacyInputs, { strandedInventoryExposure: 100000, terminationExposure: 0 }],
  [legacyInputs, { strandedInventoryExposure: 50000 }],
  [{ terminationCoveragePct: 0 }, { strandedInventoryExposure: 100000, terminationExposure: 0 }],
  [{ ...legacyInputs, inventoryOnHand: 0 }, { strandedInventoryExposure: 1, terminationExposure: 1 }],
  [{ terminationCoveragePct: 101 }, { strandedInventoryExposure: 100000 }],
  [{ ...legacyInputs, forecastReductionPct: 'invalid' }, { strandedInventoryExposure: 100000 }]
]) {
  w = deriveEoWaterfall({ economicsRuns: [run({ inputs: source, outputs: amounts })] });
  assert.ok(w.steps.every(s => s.amount === null));
  assert.ok(w.warnings.some(x => /inconsistent/i.test(x)));
}
w = deriveEoWaterfall({ economicsRuns: [run({ inputs: legacyInputs, outputs: { strandedInventoryExposure: 100000 } })] });
assert.deepEqual(w.steps.map(s => s.amount), [100000, 0, 0, 100000]);
assert.ok(w.warnings.some(x => /no inventory ledger/i.test(x)));
w = deriveEoWaterfall({ economicsRuns: [run({
  inputs: { ...legacyInputs, terminationCoveragePct: 99.9, disputedEoAmount: 100 },
  outputs: { strandedInventoryExposure: 100000, terminationExposure: 100 }
})] });
assert.deepEqual(w.steps.map(s => s.amount), [100000, 99900, 100, 0]);
console.log('PASS contradictory ledgerless runs withheld, consistent partial runs retained');

// 6. Clause references: validated term beats unreviewed term; rejected excluded; findings are a fallback.
const terms = [
  { document_id: 'baseline-doc', clause_family: 'excess_obsolete_inventory', section_label: 'Sec. 4.2', filename: 'synthetic-msa.pdf', page_number: 7, review_status: 'UNREVIEWED' },
  { document_id: 'baseline-doc', clause_family: 'excess_obsolete_inventory', section_label: 'Sec. 4.3', filename: 'synthetic-msa.pdf', page_number: 8, review_status: 'VALIDATED' },
  { document_id: 'baseline-doc', clause_family: 'termination', section_label: 'Sec. 9.9', filename: 'synthetic-msa.pdf', page_number: 12, review_status: 'REJECTED' }
];
const baselineVersions = [{ id: 'baseline-version', documents: [{ documentId: 'baseline-doc', sourceStatus: 'EXECUTED', deletionStatus: 'ACTIVE' }] }];
const findings = [{ document_id: 'baseline-doc', clause_family: 'termination', source_locator: 'synthetic-msa.pdf, p. 11', issue: 'Synthetic termination finding', review_status: 'UNREVIEWED' }];
w = deriveEoWaterfall({ economicsRuns: [run()], terms, findings, agreementVersions: baselineVersions });
assert.equal(byId(w, 'total').clauseRef.label, 'Sec. 4.3 · synthetic-msa.pdf · p. 8');
assert.equal(byId(w, 'total').clauseRef.reviewStatus, 'VALIDATED');
assert.equal(byId(w, 'flex-risk').clauseRef.source, 'finding');
assert.equal(byId(w, 'flex-risk').clauseRef.label, 'synthetic-msa.pdf, p. 11');
w = deriveEoWaterfall({ economicsRuns: [run()], terms: [], findings: [] });
assert.equal(byId(w, 'total').clauseRef, null);
console.log('PASS clause reference selection');

// 7. Disputed present: subtracted from Flex risk and the waterfall adds up.
// Synthetic: total 6.0M, customer liable 3.6M, unrecovered 2.4M, disputed 0.9M, Flex risk 1.5M.
w = deriveEoWaterfall({ economicsRuns: [run({ inputs: { ...inputs, disputedEoAmount: 900000 } })], terms, findings, agreementVersions: baselineVersions });
near(byId(w, 'disputed').amount, 900000);
near(byId(w, 'flex-risk').amount, outputs.terminationExposure - 900000);
near(byId(w, 'customer-liable').amount + byId(w, 'disputed').amount + byId(w, 'flex-risk').amount, byId(w, 'total').amount);
assert.equal(byId(w, 'disputed').clauseRef.label, 'Sec. 4.3 · synthetic-msa.pdf · p. 8');
assert.ok(!w.warnings.some(x => /disputed/i.test(x)), 'no disputed warning when recorded');
// Disputed equal to the full unrecovered amount leaves zero Flex risk.
w = deriveEoWaterfall({ economicsRuns: [run({ inputs: { ...inputs, disputedEoAmount: outputs.terminationExposure } })] });
near(byId(w, 'flex-risk').amount, 0);
// Zero is a recorded value, not absence.
w = deriveEoWaterfall({ economicsRuns: [run({ inputs: { ...inputs, disputedEoAmount: 0 } })] });
assert.equal(byId(w, 'disputed').amount, 0);
console.log('PASS recorded disputed amount reconciles: total = customer liable + disputed + Flex risk');

// 8. Disputed absent or blank: not determinable, never filled in.
for (const value of [undefined, null, '', '   ']) {
  const runInputs = { ...inputs }; if (value !== undefined) runInputs.disputedEoAmount = value;
  w = deriveEoWaterfall({ economicsRuns: [run({ inputs: runInputs })] });
  assert.equal(byId(w, 'disputed').amount, null, `disputed must stay null for ${JSON.stringify(value)}`);
  assert.equal(byId(w, 'disputed').clauseRef, null);
  near(byId(w, 'flex-risk').amount, outputs.terminationExposure);
}
console.log('PASS absent or blank disputed amount stays not determinable');

// 9. Invalid stored values are ignored with a warning, never coerced.
for (const value of [-1, 'abc', 'NaN', {}, outputs.terminationExposure + 1]) {
  w = deriveEoWaterfall({ economicsRuns: [run({ inputs: { ...inputs, disputedEoAmount: value } })] });
  assert.equal(byId(w, 'disputed').amount, null, `invalid ${JSON.stringify(value)} must not be used`);
  assert.ok(w.warnings.some(x => /was not used/.test(x)));
  near(byId(w, 'flex-risk').amount, outputs.terminationExposure);
}
console.log('PASS invalid stored disputed values are rejected');

// 10. API input validation used by POST /api/economics.
const MAX = 1e18, unrec = 2400000;
assert.deepEqual(validateDisputedEoAmount(undefined, unrec, MAX), { ok: true, value: null });
assert.deepEqual(validateDisputedEoAmount(null, unrec, MAX), { ok: true, value: null });
assert.deepEqual(validateDisputedEoAmount('  ', unrec, MAX), { ok: true, value: null });
assert.deepEqual(validateDisputedEoAmount(0, unrec, MAX), { ok: true, value: 0 });
assert.deepEqual(validateDisputedEoAmount(900000, unrec, MAX), { ok: true, value: 900000 });
assert.deepEqual(validateDisputedEoAmount(unrec, unrec, MAX), { ok: true, value: unrec });
assert.equal(validateDisputedEoAmount(1000, 0, MAX, inputs).ok, false, 'an inconsistent basis must not authorize a larger dispute');
for (const bad of ['900000', 'abc', Number.NaN, Infinity, -5, unrec + 1, 2e18, true, {}]) {
  assert.equal(validateDisputedEoAmount(bad, unrec, MAX).ok, false, `must reject ${String(bad)}`);
}
console.log('PASS disputed input validation (blank accepted as absent; text, negative, non-finite and over-limit rejected)');

// 11. Requested run (used right after a save): derive from that run, report the default separately.
const validatedA = run({ id: 'run-a', created_at: '2026-01-01T00:00:00Z' });
const savedB = run({ id: 'run-b', review_status: 'UNREVIEWED', created_at: '2026-02-01T00:00:00Z', inputs: { ...inputs, disputedEoAmount: 400000 } });
w = deriveEoWaterfall({ economicsRuns: [savedB, validatedA] });
assert.equal(w.basis.economicsRunId, 'run-a'); assert.equal(w.defaultRunId, 'run-a');
w = deriveEoWaterfall({ economicsRuns: [savedB, validatedA] }, { runId: 'run-b' });
assert.equal(w.basis.economicsRunId, 'run-b'); assert.equal(w.defaultRunId, 'run-a');
near(byId(w, 'disputed').amount, 400000);
near(byId(w, 'customer-liable').amount + byId(w, 'disputed').amount + byId(w, 'flex-risk').amount, byId(w, 'total').amount);
assert.ok(w.warnings.some(x => /not been validated/.test(x)));
assert.throws(() => deriveEoWaterfall({ economicsRuns: [validatedA] }, { runId: 'missing' }), EoRunNotFoundError);
assert.throws(() => deriveEoWaterfall({ economicsRuns: [run({ id: 'rej', review_status: 'REJECTED' })] }, { runId: 'rej' }), EoRunNotFoundError);
console.log('PASS requested run derivation, default run reported, missing or rejected run refused');

const signed = { ...terms[1], filename: 'signed-v2.pdf', document_id: 'signed-v2' };
const old = { ...terms[1], filename: 'draft-v1.pdf', document_id: 'draft-v1' };
const scopedRun = run({ agreement_version_id: 'version-2', is_authoritative: true, version_status: 'EXECUTED',
  inputs: { disputedEoAmount: 1500000 }, outputs: { strandedInventoryExposure: 12000000, terminationExposure: 4200000 } });
const doc = (documentId, sourceStatus = 'EXECUTED', deletionStatus = 'ACTIVE') => ({ documentId, sourceStatus, deletionStatus });
const versions = [{ id: 'version-2', documents: [doc('signed-v2'), doc('draft-v1', 'DRAFT')] }];
for (const candidates of [[old,signed],[signed,old]]) {
  w = deriveEoWaterfall({ economicsRuns: [scopedRun], terms: candidates, agreementVersions: versions });
  assert.deepEqual(w.steps.map(s => s.amount), [12000000,7800000,1500000,2700000]);
  assert.ok(w.steps.every(s => s.clauseRef?.label.includes('signed-v2.pdf')), 'selected-version executed source must win regardless of order');
}
w = deriveEoWaterfall({ economicsRuns: [scopedRun], terms: [old], agreementVersions: versions });
assert.ok(w.steps.every(s => s.clauseRef === null), 'draft-only evidence must not support an executed scenario');
assert.ok(w.warnings.some(x => /unresolved/i.test(x)));
console.log('PASS regression: selected-version source or explicit unresolved');


const deriveScoped = (over) => deriveEoWaterfall({ economicsRuns: [scopedRun], terms: [signed], agreementVersions: versions, ...over });
for (const absentScope of [
  { agreementVersions: [] },
  { agreementVersions: [{ id: 'version-1', documents: [doc('signed-v2')] }] },
  { agreementVersions: [{ id: 'version-2', documents: [doc('signed-v2', 'EXECUTED', 'PENDING_PURGE')] }] },
  { economicsRuns: [{ ...scopedRun, agreement_version_id: null }] },
  { terms: [{ ...signed, document_id: null }] },
  { terms: [{ ...signed, review_status: 'SUPERSEDED' }] },
  { economicsRuns: [] }
]) assert.ok(deriveScoped(absentScope).steps.every(s => s.clauseRef === null));

const amendment = { ...signed, document_id: 'am-2', filename: 'signed-amendment.pdf', section_label: 'Sec. 9.2' };
const packageWithAmendment = [{ id: 'version-2', documents: [doc('signed-v2'), doc('am-2')] }];
w = deriveScoped({ terms: [amendment], agreementVersions: packageWithAmendment });
assert.ok(w.steps.every(s => s.clauseRef?.label.includes('signed-amendment.pdf')), 'linked executed amendment is eligible');
for (const terms of [[signed, amendment], [amendment, signed]]) {
  w = deriveScoped({ terms, agreementVersions: packageWithAmendment });
  assert.ok(w.steps.every(s => s.clauseRef === null), 'package membership alone cannot resolve competing clauses');
}

const linkedFinding = { ...findings[0], document_id: 'signed-v2', source_locator: 'signed-v2.pdf, Sec. 9.2' };
const unrelatedFinding = { ...linkedFinding, document_id: 'other', source_locator: 'draft-v1.pdf, Sec. 4.3', review_status: 'VALIDATED' };
w = deriveScoped({ terms: [], findings: [unrelatedFinding, linkedFinding] });
assert.equal(byId(w, 'flex-risk').clauseRef.label, linkedFinding.source_locator);
w = deriveScoped({ terms: [], findings: [unrelatedFinding, { ...linkedFinding, source_locator: null }] });
assert.equal(byId(w, 'flex-risk').clauseRef, null, 'a finding description is not a citation');

const anotherVersion = { id: 'version-3', documents: [doc('signed-v3')] };
const v3Run = run({ id: 'v3-run', agreement_version_id: 'version-3', review_status: 'UNREVIEWED' });
const v3Term = { ...signed, document_id: 'signed-v3', filename: 'signed-v3.pdf' };
w = deriveEoWaterfall({ economicsRuns: [v3Run,scopedRun], terms: [signed,v3Term], agreementVersions: [...versions,anotherVersion] }, { runId: 'v3-run' });
assert.equal(w.defaultRunId, scopedRun.id);
assert.equal(byId(w, 'total').clauseRef.label.includes('signed-v3.pdf'), true);
assert.match(deriveScoped({}).steps.find(s => s.id === 'disputed').explanation, /not evidence of the recorded amount/);
console.log('PASS missing lineage, excluded documents, explicit run, linked amendment, ambiguity and findings fallback');
