// Bundle the application modules in memory. No network or persistent writes.
import {createRequire} from 'node:module';
import {readFileSync} from 'node:fs';
import path from 'node:path';

const base = path.resolve(process.env.CT_ROOT, 'commercial-legal-cockpit');
const {buildSync, version} = createRequire(path.join(base, 'package.json'))('esbuild');
const code = buildSync({
  stdin: {
    contents: "export * from './lib/eoWaterfall'; export * from './lib/economics'; export * from './lib/inventoryReconciliation';",
    resolveDir: base, loader: 'ts'
  },
  bundle: true, write: false, format: 'esm', platform: 'node', alias: {'@': base}
}).outputFiles[0].text;
const {calculateEconomics, validateDisputedEoAmount, deriveEoWaterfall, reconcileInventory, ECONOMICS_FORMULA_VERSION}
  = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'));

const rows = JSON.parse(readFileSync(0,'utf8')).map(c => {
  const ledger = c.ledger ?? [
    c.stock ? `A,stock,${c.stock},open` : '',
    c.ncnr ? `B,ncnr,${c.ncnr},open` : ''
  ].join('\n');
  const net = reconcileInventory(c.stock, c.ncnr, ledger);
  if (!net.ok) throw new Error(net.error);
  const inputs = {
    annualRevenue: 1000000, grossMarginPct: 10, carryingCostPct: 0, paymentDays: 30,
    baselinePaymentDays: 30, warrantyRatePct: 0, liabilityCap: 0, modeledClaim: 0,
    inventoryOnHand: net.inventoryOnHand, ncnrExposure: net.ncnrExposure,
    forecastReductionPct: c.cut, terminationCoveragePct: c.cover
  };
  if (net.evidence && !c.persisted) inputs.inventoryReconciliation = net.evidence;
  const outputs = c.persisted ?? calculateEconomics(inputs);
  const decision = validateDisputedEoAmount(c.dispute, outputs.terminationExposure, 1e15, inputs);
  if (!decision.ok) return {accepted:false};
  if (decision.value !== null) inputs.disputedEoAmount = decision.value;
  const run = {id:'synthetic', inputs, outputs, review_status:'VALIDATED'};
  const w = deriveEoWaterfall({economicsRuns: c.missing ? [] : [JSON.parse(JSON.stringify(run))]});
  return {accepted:true, steps:Object.fromEntries(w.steps.map(x => [x.id,x.amount])), warnings:w.warnings};
});
console.log(JSON.stringify({esbuild:version, formula:ECONOMICS_FORMULA_VERSION, rows}));
