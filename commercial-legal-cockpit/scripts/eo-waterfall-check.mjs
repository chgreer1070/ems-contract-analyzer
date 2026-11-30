// Synthetic-data check for the E&O waterfall derivation (lib/eoWaterfall.ts).
// Every record below is invented. No real customer or contract data.
import assert from 'node:assert/strict';
import { buildSync } from 'esbuild';

const code = buildSync({ stdin: { contents: `export * from './lib/eoWaterfall'; export { calculateEconomics } from './lib/economics';`, resolveDir: process.cwd(), loader: 'ts' }, bundle: true, write: false, format: 'esm', platform: 'node', alias: { '@': process.cwd() } }).outputFiles[0].text;
const { deriveEoWaterfall, selectEconomicsRun, NOT_DETERMINABLE, calculateEconomics } = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'));

const inputs = { annualRevenue: 100000000, grossMarginPct: 8, paymentDays: 60, baselinePaymentDays: 45, carryingCostPct: 10, inventoryOnHand: 10000000, ncnrExposure: 2000000, forecastReductionPct: 50, warrantyRatePct: 0.5, terminationCoveragePct: 60, liabilityCap: 5000000, modeledClaim: 4000000 };
const outputs = calculateEconomics(inputs);
const run = (over = {}) => ({ id: '00000000-0000-4000-8000-000000000001', inputs, outputs, formula_version: 'synthetic-formula', review_status: 'VALIDATED', is_authoritative: false, version_number: 2, version_label: 'Synthetic set', version_status: 'WORKING', created_at: '2026-01-02T00:00:00Z', ...over });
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
w = deriveEoWaterfall({ economicsRuns: [run({ outputs: JSON.stringify({ strandedInventoryExposure: 1000000 }) })] });
near(byId(w, 'customer-liable').amount, 600000);
near(byId(w, 'flex-risk').amount, 400000);
console.log('PASS partial outputs handled without estimation');

// 6. Clause references: validated term beats unreviewed term; rejected excluded; findings are a fallback.
const terms = [
  { clause_family: 'excess_obsolete_inventory', section_label: 'Sec. 4.2', filename: 'synthetic-msa.pdf', page_number: 7, review_status: 'UNREVIEWED' },
  { clause_family: 'excess_obsolete_inventory', section_label: 'Sec. 4.3', filename: 'synthetic-msa.pdf', page_number: 8, review_status: 'VALIDATED' },
  { clause_family: 'termination', section_label: 'Sec. 9.9', filename: 'synthetic-msa.pdf', page_number: 12, review_status: 'REJECTED' }
];
const findings = [{ clause_family: 'termination', source_locator: 'synthetic-msa.pdf, p. 11', issue: 'Synthetic termination finding', review_status: 'UNREVIEWED' }];
w = deriveEoWaterfall({ economicsRuns: [run()], terms, findings });
assert.equal(byId(w, 'total').clauseRef.label, 'Sec. 4.3 · synthetic-msa.pdf · p. 8');
assert.equal(byId(w, 'total').clauseRef.reviewStatus, 'VALIDATED');
assert.equal(byId(w, 'flex-risk').clauseRef.source, 'finding');
assert.equal(byId(w, 'flex-risk').clauseRef.label, 'synthetic-msa.pdf, p. 11');
w = deriveEoWaterfall({ economicsRuns: [run()], terms: [], findings: [] });
assert.equal(byId(w, 'total').clauseRef, null);
console.log('PASS clause reference selection');
