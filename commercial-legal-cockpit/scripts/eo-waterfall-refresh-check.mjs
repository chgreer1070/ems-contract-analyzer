// Component check for the E&O waterfall refresh behavior (synthetic data, mocked HTTP; no database).
// Covers: initial load, preview-only state without refetch, refresh from the just-saved run
// (including disputedEoAmount), failed reload after a save, and demo mode staying on the fixture.
import assert from 'node:assert/strict';
import { buildSync } from 'esbuild';
import { chromium } from '@playwright/test';

const lib = buildSync({ stdin: { contents: `export * from './lib/eoWaterfall'; export { calculateEconomics } from './lib/economics';`, resolveDir: process.cwd(), loader: 'ts' }, bundle: true, write: false, format: 'esm', platform: 'node', alias: { '@': process.cwd() } }).outputFiles[0].text;
const { deriveEoWaterfall, calculateEconomics } = await import('data:text/javascript;base64,' + Buffer.from(lib).toString('base64'));
const bundle = buildSync({ stdin: { contents: `import React from 'react'; import {createRoot} from 'react-dom/client'; import Panel from './components/EoWaterfallPanel'; const root=createRoot(document.getElementById('root')); window.setProps=p=>root.render(<Panel {...p}/>); window.setProps({demo:false,matterId:'m1'});`, resolveDir: process.cwd(), loader: 'tsx' }, bundle: true, write: false, jsx: 'automatic', define: { 'process.env.NODE_ENV': '"development"' }, alias: { '@': process.cwd() } }).outputFiles[0].text;

const inputs = { annualRevenue: 0, grossMarginPct: 0, paymentDays: 0, baselinePaymentDays: 0, carryingCostPct: 0, inventoryOnHand: 14000000, ncnrExposure: 6000000, forecastReductionPct: 60, warrantyRatePct: 0, terminationCoveragePct: 65, liabilityCap: 0, modeledClaim: 0 };
const A = '00000000-0000-4000-8000-0000000000aa', B = '00000000-0000-4000-8000-0000000000bb';
const runA = { id: A, agreement_version_id: 'v1', inputs, outputs: calculateEconomics(inputs), review_status: 'VALIDATED', created_at: '2026-01-01T00:00:00Z' };
const inputsB = { ...inputs, inventoryOnHand: 10000000, disputedEoAmount: 1000000 };
const runB = { id: B, agreement_version_id: 'v2', inputs: inputsB, outputs: calculateEconomics(inputsB), review_status: 'UNREVIEWED', created_at: '2026-02-01T00:00:00Z' };
const doc = (documentId, sourceStatus = 'EXECUTED') => ({ documentId, sourceStatus, deletionStatus: 'ACTIVE' });
const agreementVersions = [{ id: 'v1', documents: [doc('signed-v1')] },{ id: 'v2', documents: [doc('signed-v2'),doc('draft-v1','DRAFT')] }];
const terms = ['draft-v1','signed-v1','signed-v2'].map(document_id => ({document_id,filename: document_id + '.pdf',section_label:'Sec. 4.3',clause_family:'excess_obsolete_inventory',review_status:'VALIDATED'}));
let runs = [runA]; let fail = false; const requests = [];

const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
try {
  const page = await browser.newPage();
  await page.route('http://eo.test/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/matters/m1/eo-waterfall') {
      requests.push(url.search);
      if (fail) return route.fulfill({ status: 500, json: { ok: false, error: 'Synthetic failure.' } });
      const runId = url.searchParams.get('run');
      return route.fulfill({ json: { ok: true, waterfall: deriveEoWaterfall({ economicsRuns: runs, terms, agreementVersions }, { runId }) } });
    }
    return route.fulfill({ contentType: 'text/html', body: '<html><body><div id="root"></div></body></html>' });
  });
  await page.goto('http://eo.test/');
  await page.addScriptTag({ content: bundle });
  const flex = () => page.getByRole('button', { name: /^Flex risk:/ }).getAttribute('aria-label');
  const disputed = () => page.getByRole('button', { name: /^Disputed:/ }).getAttribute('aria-label');
  const status = () => page.locator('.eo-sync').allInnerTexts().then(t => t.join(' '));

  await page.getByText('Basis: economics run 00000000').waitFor();
  assert.match(await flex(), /\$4\.2M/); assert.match(await disputed(), /Not determinable from sources/);
  assert.equal(requests.length, 1); assert.equal(requests[0], '');
  console.log('PASS initial load uses the default run');

  await page.evaluate(() => window.setProps({ demo: false, matterId: 'm1', refreshKey: 0, savedRunId: null, previewOnly: true }));
  await page.getByText('Preview only.').waitFor();
  assert.equal(requests.length, 1, 'preview must not refetch the matter waterfall');
  assert.match(await flex(), /\$4\.2M/, 'preview must not change the matter waterfall');
  console.log('PASS preview shows a not-saved state and does not change the waterfall');

  runs = [runB, runA];
  await page.evaluate(id => window.setProps({ demo: false, matterId: 'm1', refreshKey: 1, savedRunId: id, previewOnly: false }), B);
  await page.getByText('Showing the economics run just saved').waitFor();
  assert.equal(requests.length, 2); assert.equal(requests[1], `?run=${B}`);
  // Run B: total 9.6M, customer liable 6.24M, unrecovered 3.36M, disputed 1.0M, Flex risk 2.36M.
  assert.match(await disputed(), /−\$1\.0M/); assert.match(await flex(), /\$2\.4M/);
  assert.match(await status(), /not yet the matter's governing economics/);
  assert.match(await status(), /UNREVIEWED/);
  assert.equal(await page.getByText('Preview only.').count(), 0);
  await page.getByRole('button', { name: /^Disputed:/ }).click();
  await page.getByText(/signed-v2\.pdf/).waitFor();
  assert.equal(await page.getByText(/draft-v1\.pdf/).count(), 0);
  await page.getByRole('button', { name: 'Close detail' }).click();
  console.log('PASS save refreshes from the just-saved run, including disputedEoAmount, without a page reload');

  fail = true;
  await page.evaluate(id => window.setProps({ demo: false, matterId: 'm1', refreshKey: 2, savedRunId: id, previewOnly: false }), B);
  await page.getByText('The economics run was saved, but the waterfall could not be reloaded.').waitFor();
  console.log('PASS failed reload after a save is reported, not hidden');

  const before = requests.length;
  await page.evaluate(() => window.setProps({ demo: true, matterId: null, refreshKey: 3, savedRunId: null, previewOnly: true }));
  await page.getByText('ILLUSTRATIVE DATA.').waitFor();
  assert.equal(requests.length, before, 'demo mode must not fetch matter data');
  assert.equal(await page.getByText('Preview only.').count(), 0, 'demo mode stays on the labeled fixture');
  console.log('PASS demo mode stays on the illustrative fixture');

  const workspaceData = deriveEoWaterfall({ economicsRuns: [runB], terms: terms.filter(t => t.document_id !== 'signed-v2'), agreementVersions });
  await page.evaluate(data => window.setProps({ demo: false, waterfall: data }), workspaceData);
  await page.getByText(/Contract clause evidence is unresolved/).waitFor();
  await page.getByRole('button', { name: /^Disputed:/ }).click();
  await page.getByText('No source clause located for the selected agreement version.').waitFor();
  assert.equal(await page.getByText(/draft-v1\.pdf/).count(), 0);
  console.log('PASS prederived workspace view shows unresolved source and no draft locator');
} finally { await browser.close(); }
