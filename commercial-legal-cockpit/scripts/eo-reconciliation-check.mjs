// Call the production HTTP handler with synthetic records. Replace infrastructure only.
import assert from 'node:assert/strict';
import { build } from 'esbuild';

const stub = `
  export const queries = [];
  export const databaseConfigured = () => true;
  export const withTransaction = async fn => fn({query: async (sql, args) => {
    queries.push({sql, args});
    if (/select status from agreement_versions/i.test(sql)) return {rows:[{status:'WORKING'}]};
    if (/insert into economics_runs/i.test(sql)) return {rows:[{id:'fixture', review_status:'UNREVIEWED'}]};
    if (/insert into audit_events/i.test(sql)) return {rows:[]};
    throw new Error('Unexpected database call');
  }});
  export const getPrincipal = async () => ({demo:false, userId:'tester', name:'Tester'});
  export const requireMatterAccess = getPrincipal;
  export const enforceRateLimit = () => {};
  export const accessErrorResponse = () => null;
  export const rateLimitResponse = () => null;
  export const internalErrorResponse = error => { throw error; };
`;
const entry = `
  export { POST } from './app/api/economics/route';
  export { deriveEoWaterfall } from './lib/eoWaterfall';
  export { queries } from '@/lib/db';
`;
const bundle = await build({
  stdin:{contents:entry, resolveDir:process.cwd(), loader:'ts'},
  bundle:true, write:false, format:'esm', platform:'node',
  plugins:[{name:'isolated-infrastructure', setup(ctx) {
    ctx.onResolve({filter:/^@\/lib\/(access|db|rateLimit|safeErrors)$/}, () => ({path:'mock', namespace:'stub'}));
    ctx.onLoad({filter:/.*/, namespace:'stub'}, () => ({contents:stub}));
  }}]
});
const { POST, deriveEoWaterfall, queries } = await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'));

const base = {
  annualRevenue:1000000, grossMarginPct:10, paymentDays:30, baselinePaymentDays:30, carryingCostPct:0,
  inventoryOnHand:100000, ncnrExposure:40000, forecastReductionPct:50, terminationCoveragePct:60,
  warrantyRatePct:0, liabilityCap:0, modeledClaim:0,
  matterId:'test', agreementVersionId:'00000000-0000-4000-8000-000000000001', persist:true
};
const overlap = 'A,stock,40000,open\nB,stock,60000,open\na,ncnr,40000,open';
async function post(changes, status=200) {
  queries.length = 0;
  const response = await POST(new Request('https://example.invalid/api/economics', {
    method:'POST', body:JSON.stringify({...base, ...changes}), headers:{'Content-Type':'application/json'}
  }));
  const data = await response.json();
  assert.equal(response.status, status, JSON.stringify({changes, data}));
  assert.equal(data.ok, status === 200);
  if (status !== 200 || changes.persist === false) assert.equal(queries.length, 0, 'No transaction expected');
  return data;
}

const saved = await post({inventoryLedger:overlap, disputedEoAmount:5000});
assert.equal(saved.persisted, true);
assert.equal(saved.reviewStatus, 'UNREVIEWED');
assert.equal(saved.result.strandedInventoryExposure, 50000);
assert.equal(saved.result.terminationExposure, 20000);
assert.deepEqual(saved.inventorySummary, {overlap:40000, recovered:0, net:100000});
assert.equal(queries.length, 3);
assert.match(queries[1].sql, /insert into economics_runs/i);
assert.match(queries[2].sql, /insert into audit_events/i);
const [matter, version, stored, output] = queries[1].args;
assert.deepEqual([matter, version], [base.matterId, base.agreementVersionId]);
const inputs = JSON.parse(stored);
assert.equal(inputs.inventoryOnHand, 100000);
assert.equal(inputs.ncnrExposure, 0);
assert.equal(inputs.inventoryReconciliation.grossStock, 100000);
assert.equal(inputs.inventoryReconciliation.grossNcnr, 40000);
assert.ok(inputs.inventoryReconciliation.ledger && inputs.inventoryReconciliation.version);
assert.deepEqual(JSON.parse(output), saved.result);
const w = deriveEoWaterfall({economicsRuns:[{id:saved.runId, inputs, outputs:JSON.parse(output)}]});
assert.deepEqual(w.steps.map(s => s.amount), [50000,30000,5000,15000]);
for (const changed of [
  {inputs:{...inputs, inventoryReconciliation:{...inputs.inventoryReconciliation, overlap:0}}},
  {outputs:{...saved.result, terminationExposure:19000}}
]) {
  const run = {id:saved.runId, inputs, outputs:saved.result, ...changed};
  const invalid = deriveEoWaterfall({economicsRuns:[run]});
  assert.ok(invalid.steps.every(s => s.amount === null));
  assert.ok(invalid.warnings.some(x => /inconsistent/i.test(x)));
}
console.log('PASS overlap reconciles before calculation, dispute, storage and waterfall');

const disjoint = await post({persist:false, inventoryLedger:overlap.replace('a,ncnr', 'C,ncnr')});
assert.equal(disjoint.result.strandedInventoryExposure, 70000);
const recovered = await post({persist:false, inventoryLedger:'A,ncnr,40000,recovered\nA,stock,40000,recovered\nB,stock,60000,open'});
assert.deepEqual(recovered.inventorySummary, {overlap:40000, recovered:40000, net:60000});
assert.equal(recovered.result.strandedInventoryExposure, 30000);
const partial = await post({
  persist:false, forecastReductionPct:100, terminationCoveragePct:0, disputedEoAmount:0.49,
  inventoryOnHand:0.3, ncnrExposure:0.29,
  inventoryLedger:'A,ncnr,0.10,open\nB,ncnr,0.19,open\na,stock,0.10,open\nC,stock,0.20,open'
});
assert.deepEqual(partial.inventorySummary, {overlap:0.1, recovered:0, net:0.49});
assert.equal(partial.result.terminationExposure, 0.49);
const large = await post({persist:false, inventoryOnHand:1e9, ncnrExposure:0,
  inventoryLedger:'X,stock,1000000000,open', forecastReductionPct:100,
  terminationCoveragePct:7, disputedEoAmount:930000000});
assert.equal(large.disputedEoAmount,930000000);
const zero = await post({persist:false, inventoryOnHand:0, ncnrExposure:0});
assert.equal(zero.result.terminationExposure, 0);
console.log('PASS disjoint, prior recovery, partial overlap in cents and zero previews without persistence');

// 10000 * (1 - 99.9 / 100) is just below 10 in binary64. The contract amount is exactly $10.
const full = {inventoryOnHand:10000, ncnrExposure:0, inventoryLedger:'X,stock,10000,open',
  forecastReductionPct:100, terminationCoveragePct:99.9, disputedEoAmount:10};
const covered = await post(full);
assert.equal(covered.disputedEoAmount,10);
const highCoverage = deriveEoWaterfall({economicsRuns:[{id:covered.runId, inputs:JSON.parse(queries[1].args[2]), outputs:covered.result}]});
assert.equal(highCoverage.steps.find(s => s.id === 'disputed').amount,10);
assert.equal(highCoverage.steps.find(s => s.id === 'flex-risk').amount,0);
await post({...full, disputedEoAmount:10.01},400);
await post({...full, terminationCoveragePct:99.90000000000002},400);
await post({...full, forecastReductionPct:99.99999999999999},400);
await post({...full, terminationCoveragePct:0, forecastReductionPct:1e-7, disputedEoAmount:0.01},400);
console.log('PASS exact full dispute at high coverage, real fractional-cent overages rejected');

for (const changes of [
  {}, {persist:false}, {inventoryOnHand:0}, {ncnrExposure:0},
  {inventoryReconciliation:inputs.inventoryReconciliation}, {inventoryLedger:' '}, {inventoryLedger:overlap, inventoryOnHand:99999},
  {inventoryLedger:overlap, ncnrExposure:40001},
  {inventoryLedger:overlap.replace('a,ncnr,40000', 'a,ncnr,39999'), ncnrExposure:39999},
  {inventoryLedger:overlap.replace('a,ncnr,40000,open', 'a,ncnr,40000,recovered')},
  {inventoryLedger:overlap+'\nB,stock,60000,open', inventoryOnHand:160000},
  {inventoryLedger:overlap.replace('60000','60000.001')},
  {inventoryLedger:overlap.replace('open','unknown')},
  {inventoryLedger:overlap, disputedEoAmount:20000.01},
  {inventoryLedger:overlap, disputedEoAmount:0.004},
  {inventoryLedger:overlap, disputedEoAmount:0.004, terminationCoveragePct:100}
]) await post(changes, 400);
console.log('PASS invalid or missing reconciliation and over-limit or sub-cent disputes rejected before writes');
