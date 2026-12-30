import assert from 'node:assert/strict';
import { buildSync } from 'esbuild';
import { chromium } from '@playwright/test';
const bundle = buildSync({ stdin: { contents: `import React from 'react'; import {createRoot} from 'react-dom/client'; import Reading from './components/MatterDocumentReading'; const root=createRoot(document.getElementById('root')); window.setMatter=id=>root.render(<Reading matterId={id}/>); window.setMatter('A');`, resolveDir: process.cwd(), loader: 'tsx' }, bundle: true, write: false, jsx: 'automatic', define: { 'process.env.NODE_ENV': '"development"' }, alias: { '@': process.cwd() } }).outputFiles[0].text;
const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined, args: ['--no-sandbox', '--disable-dev-shm-usage', '--no-zygote', '--single-process'] });
try {
 const page = await browser.newPage();
 let finishReading;
 const pending = new Promise(resolve => { finishReading = resolve; });
 const reading = { disclaimer: 'Reading A only', notes: [], warnings: [], operativeStatusUncertain: false, facts: [{id:'a',kind:'fact',operative:true,statement:'The unit price for product NW-100 is USD 12.40 per unit.',attributes:{sku:'NW-100',unit_price:'12.40',currency:'USD',per_unit:true},citations:[{quote:'2.1 Unit Prices. The unit price for product NW-100 is USD 12.40 per unit.',originalFilename:'A.txt',sourceDocumentId:'doc-A',section:'2.1'}]}], impacts:[], calendar:[], deadlines:[] };
 let finishPriceScenario;
 const pendingPrice = new Promise(resolve => { finishPriceScenario = resolve; });
 let finishForecastScenario;
 const pendingForecast = new Promise(resolve => { finishForecastScenario = resolve; });
 await page.route('http://reading.test/**', async route => {
  const url = route.request().url();
  if (url.endsWith('/documents')) return route.fulfill({ json: { documents: [{ id: url.includes('/A/') ? 'doc-A' : 'doc-B', filename: url.includes('/A/') ? 'A.txt' : 'B.txt', document_type: 'MSA', extraction_method: 'PLAIN_TEXT', extraction_status: 'EXTRACTED', integrity_status: 'SERVER_VERIFIED', security_scan_status: 'CLEAN', deletion_status: 'ACTIVE', source_status: 'EXECUTED' }] } });
  if (url.endsWith('/reading/snapshots')) return route.fulfill({ json: { ok:true, relianceRecord:false, approval:false, disclaimer:'Saved reading snapshot — not an approval.', snapshots:[] } });
  if (url.endsWith('/reading/price-scenario')) {
    await pendingPrice;
    return route.fulfill({
      json: {
        ok: true,
        relianceRecord: false,
        approval: false,
        notes: [],
        scenario: {
          determination: 'supported',
          status: 'Within stated cap',
          reason: null,
          product: 'NW-100',
          proposedIncreasePercent: '2',
          quantity: null,
          contractUnitPrice: 'USD 12.40',
          proposedUnitPrice: 'USD 12.6480',
          maximumUnitPrice: 'USD 12.7720',
          difference: 'USD -0.1240',
          capPercent: '3',
          proposedRevenueIncrease: null,
          revenueIncreaseAtCap: null,
          amountAboveCap: null,
          priceCitation: { quote: '2.1 Unit Prices. The unit price for product NW-100 is USD 12.40 per unit.', originalFilename: 'A.txt', section: '2.1', sourceDocumentId: 'doc-A' },
          capCitation: { quote: '2.3 Adjustment Cap. Any annual price adjustment shall not exceed three percent (3%) of the prior unit price.', originalFilename: 'A.txt', section: '2.3', sourceDocumentId: 'doc-A' },
          assumptionLabel: 'Assumption — "Your inputs, not from the contract"',
          scenarioNote: 'One annual adjustment, treating the cited contract price as the prior unit price. Revenue only, not margin. Not a price change, a notice, or an approval.',
          noticePointer: 'Price-notice dates stay on the existing notice calendar. This scenario does not recalculate notice dates.',
        },
      },
    });
  }
  if (url.endsWith('/reading/forecast-scenario')) {
    await pendingForecast;
    return route.fulfill({
      json: {
        ok: true,
        relianceRecord: false,
        approval: false,
        notes: [],
        scenario: {
          determination: 'supported',
          status: 'Within stated flexibility',
          reason: null,
          product: 'NW-100',
          forecastUnits: '10000',
          proposedReductionUnits: '1500',
          timing: 'outside_firm_period',
          firmPeriodDays: 90,
          flexibilityPercent: '20',
          allowedReductionUnits: '2000',
          reductionWithinFlexibility: '1500',
          reductionBeyondFlexibility: '0',
          remainingForecastUnits: '8500',
          contractUnitPrice: 'USD 12.40',
          forecastRevenueRemoved: 'USD 18,600.00',
          revenueBeyondFlexibility: 'USD 0.00',
          uniqueMaterialsValue: null,
          finishedGoodsValue: null,
          combinedEoValue: null,
          eoTriggerMet: false,
          eoTriggerNote: 'The cited E&O trigger is not met by this reduction.',
          standardMaterialsNote: 'Standard materials: not calculated',
          priceWithheldReason: null,
          eoWithheldReason: null,
          flexibilityCitation: { quote: '3.3 Flexibility.', originalFilename: 'B.txt', section: '3.3', sourceDocumentId: 'doc-B' },
          firmPeriodCitation: { quote: '1.2 Firm Period.', originalFilename: 'B.txt', section: '1.2', sourceDocumentId: 'doc-B' },
          ncnrPurchaseCitation: null,
          priceCitation: { quote: '2.1 Unit Prices.', originalFilename: 'B.txt', section: '2.1', sourceDocumentId: 'doc-B' },
          eoCitation: null,
          standardMaterialsCitation: { quote: '4.2 Standard Materials.', originalFilename: 'B.txt', section: '4.2', sourceDocumentId: 'doc-B' },
          assumptionLabel: 'Assumption — "Your inputs, not from the contract"',
          scenarioNote: 'One reduction to the forecast outside the Firm Period. Forecast revenue removed and E&O inventory value are separate figures. Not a claim, a notice, or an approval.',
          noticePointer: 'E&O notice dates stay on the existing notice calendar. This scenario does not recalculate notice dates.',
        },
      },
    });
  }
  if (url.endsWith('/reading')) { await pending; return route.fulfill({json:{...reading, analysisId:'analysis-A', engineVersion:'test', documentShas:[{documentId:url.includes('/A/')?'doc-A':'doc-B', serverSha256:'a'.repeat(64)}], readingBindingToken:'e'.repeat(64), exposure:{domains:[]}}}); }
  return route.fulfill({contentType:'text/html',body:'<html><body><div id="root"></div></body></html>'});
 });
 await page.goto('http://reading.test/');
 await page.addScriptTag({content:bundle});
 await page.getByTestId('reading-base').selectOption('doc-A');
 await page.getByTestId('read-documents').click();
 await page.evaluate(()=>window.setMatter('B'));
 await page.getByRole('option', {name: 'B.txt (MSA, EXECUTED)'}).waitFor({state:'attached'});
 finishReading();
 // Wait for the pending A response to be delivered and React to finish rendering it.
 await page.waitForResponse(response=>response.url().endsWith('/A/reading'));
 await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
 assert.equal(await page.getByTestId('matter-reading-fact').count(),0,'Late reading from A must not render under B');
 assert.equal(await page.getByTestId('reading-base').inputValue(),'','Selection must reset on matter change');
 assert.equal(await page.getByTestId('read-documents').isDisabled(),true);
 console.log('PASS matter switch discards prior state and delayed responses');
 reading.impacts = [{ domain:'excess_and_obsolete',area:'inventory',summary:'Stated exposure',amount:'10000',determination:'supported',kind:'fact',source_fact_ids:['fact-eo'],citations:[{quote:'Customer shall pay USD 10000.',originalFilename:'B.txt',sourceDocumentId:'doc-B',section:'1.1'}] }];
 await page.getByTestId('reading-base').selectOption('doc-B');
 await page.getByTestId('read-documents').click();
 await page.getByTestId('matter-reading-impact').waitFor();
 const impactText=await page.getByTestId('matter-reading-impact').innerText();
 assert.match(impactText,/Contractual fact/);
 assert.match(impactText,/Customer shall pay USD 10000/);
 assert.match(impactText,/B.txt/);
 assert.match(impactText,/doc-B/);
 assert.match(impactText,/fact-eo/);
 console.log('PASS financial impact displays kind, full citation and source fact IDs');
 reading.calendar = [
  { id:'cal-dated',kind:'inference',domain:'termination',description:'Termination notice for the term ending 2027-01-14 is due 2026-10-16, which is 90 days before that date.',date:'2026-10-16',operative:true,basis:'Counted 90 calendar days back from the stated term end.',depends_on:['fact-term'],citations:[{quote:'Either party may terminate on ninety (90) days notice before the expiration of the term.',originalFilename:'B.txt',sourceDocumentId:'doc-B',section:'4.1'}] },
  { id:'cal-undated',kind:'fact',domain:'forecast',description:'End-of-life notice period is 180 days. It is counted back from an end-of-life or last-time-buy date the text does not state, so no calendar date can be determined.',date:null,operative:true,basis:'The cited clause states the notice period but no date to count it from.',depends_on:['fact-eol'],citations:[{quote:'Manufacturer shall give one hundred eighty (180) days notice of end-of-life.',originalFilename:'B.txt',sourceDocumentId:'doc-B',section:'5.2'}] },
 ];
 await page.getByTestId('read-documents').click();
 await page.getByTestId('matter-reading-calendar-entry').first().waitFor();
 const calendarSection = page.getByRole('region', { name: 'Notice calendar' });
 assert.equal(await calendarSection.count(), 1, 'The calendar is a labelled region');
 const calendarEntries = page.getByTestId('matter-reading-calendar-entry');
 assert.equal(await calendarEntries.count(), 2);
 const datedText = await calendarEntries.nth(0).innerText();
 assert.match(datedText, /^2026-10-16/);
 assert.match(datedText, /Termination notice/);
 assert.match(datedText, /Calculated inference/);
 assert.match(datedText, /ninety \(90\) days/);
 assert.match(datedText, /B\.txt · Section 4\.1 · Source doc-B/);
 assert.equal(await calendarEntries.nth(0).locator('time').getAttribute('datetime'), '2026-10-16');
 const undatedText = await calendarEntries.nth(1).innerText();
 assert.match(undatedText, /^Undated/);
 assert.match(undatedText, /End-of-life notice/);
 assert.match(undatedText, /Why it is undated/);
 assert.match(undatedText, /no calendar date can be determined/);
 assert.equal(await calendarEntries.nth(1).locator('time').count(), 0, 'An undated entry shows no date');
 console.log('PASS notice calendar shows ISO dates, undated reasons and citations');
 const recurring = {id:'q1', domain:'excess_and_obsolete', kind:'fact', operative:true, date:null,
   description:'Quarterly notice', basis:'The clause does not list every quarter-end.', citations:[], depends_on:[]};
 let eligible = true;
 await page.route('**/reading/deadlines', route => route.fulfill({json:{ok:true,notes:[],warnings:[],
   disclaimer:'Synthetic',deadlines:[{...recurring,typed_quarter_end_eligible:eligible},
   {...recurring,id:'q2',date:'2026-06-26',kind:'inference'}]}}));
 await page.getByTestId('read-deadlines').click();
 await page.getByTestId('typed-quarter-end-input').waitFor({timeout:4000});
 eligible = false;
 await page.getByTestId('read-deadlines').click();
 await page.getByTestId('typed-quarter-end-input').waitFor({state:'detached',timeout:4000});
 console.log('PASS per-rule quarter input with a separate dated obligation');

 // CT-04: price scenario clears when inputs change; a late response cannot restore it.
 reading.facts = [{id:'price',kind:'fact',operative:true,statement:'The unit price for product NW-100 is USD 12.40 per unit.',attributes:{sku:'NW-100',unit_price:'12.40',currency:'USD',per_unit:true},citations:[{quote:'2.1 Unit Prices. The unit price for product NW-100 is USD 12.40 per unit.',originalFilename:'B.txt',sourceDocumentId:'doc-B',section:'2.1'}]}];
 await page.getByTestId('read-documents').click();
 await page.getByTestId('matter-reading-price-scenario').waitFor();
 await page.getByTestId('price-scenario-product').selectOption('NW-100');
 await page.getByTestId('price-scenario-increase').fill('2');
 await page.getByTestId('price-scenario-submit').click();
 await page.getByTestId('price-scenario-increase').fill('3');
 finishPriceScenario();
 await page.waitForResponse(response => response.url().endsWith('/reading/price-scenario'));
 await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
 assert.equal(await page.getByTestId('price-scenario-result').count(), 0, 'Changing an input must clear a pending price scenario result');
 assert.equal(await page.getByTestId('price-scenario-submit').isDisabled(), false, 'Invalidating a pending price scenario must release the Checking state');
 assert.match(await page.getByTestId('price-scenario-submit').innerText(), /Check this increase/);
 assert.equal(await page.getByTestId('reading-base').isDisabled(), false, 'Document selectors must not stay locked after an invalidated price scenario');
 console.log('PASS price scenario clears on input change and ignores late responses');

 // CT-05: forecast scenario clears when inputs change; a late response cannot restore it.
 await page.getByTestId('matter-reading-forecast-scenario').waitFor();
 await page.getByTestId('forecast-scenario-product').fill('NW-100');
 await page.getByTestId('forecast-scenario-forecast').fill('10000');
 await page.getByTestId('forecast-scenario-reduction').fill('1500');
 await page.getByTestId('forecast-scenario-timing').selectOption('outside_firm_period');
 await page.getByTestId('forecast-scenario-submit').click();
 await page.getByTestId('forecast-scenario-reduction').fill('2000');
 finishForecastScenario();
 await page.waitForResponse(response => response.url().endsWith('/reading/forecast-scenario'));
 await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
 assert.equal(await page.getByTestId('forecast-scenario-result').count(), 0, 'Changing an input must clear a pending forecast scenario result');
 assert.equal(await page.getByTestId('forecast-scenario-submit').isDisabled(), false, 'Invalidating a pending forecast scenario must release the Checking state');
 assert.match(await page.getByTestId('forecast-scenario-submit').innerText(), /Check this reduction/);
 assert.equal(await page.getByTestId('reading-base').isDisabled(), false, 'Document selectors must not stay locked after an invalidated forecast scenario');
 console.log('PASS forecast scenario clears on input change and ignores late responses');

 // Withheld terms: the real panel shows each reason code, reason, quote and source, and an unknown trigger is not "Not met".
 const scenario = {
  determination:'supported',status:'Exceeds stated flexibility',reason:null,product:'NW-100',forecastUnits:'10000',proposedReductionUnits:'3000',timing:'outside_firm_period',
  firmPeriodDays:90,flexibilityPercent:'20',allowedReductionUnits:'2000',reductionWithinFlexibility:'2000',reductionBeyondFlexibility:'1000',remainingForecastUnits:'7000',
  eoTriggerMet:null,eoTriggerNote:'Whether the E&O trigger is met cannot be determined because the E&O clause was withheld.',eoWithheldReason:'A liability limit may apply.',priceWithheldReason:'More than one price applies.',
  withheldDeterminations:[
   {determination:'eo_inventory_valuation',reasonCode:'LIABILITY_LIMIT',reason:'A liability limit may apply.',blockedBy:[],citations:[{quote:'9.1 Overall Cap. The aggregate shall not exceed USD 10,000.00.',originalFilename:'B.txt',section:'9.1',sourceDocumentId:'doc-B',start:100,end:162,locationNote:null}]},
   {determination:'unit_price',reasonCode:'AMBIGUOUS_SHAPE',reason:'More than one price applies.',blockedBy:[],citations:[{quote:'2.1 Unit Prices.',originalFilename:'B.txt',section:'2.1',sourceDocumentId:'doc-B',start:null,end:null,locationNote:'Not in exactly one place.'}]},
  ],
  assumptionLabel:'Assumption',scenarioNote:'Synthetic',noticePointer:'Synthetic',
 };
 await page.unroute('**/reading/forecast-scenario').catch(()=>{});
 await page.route('**/reading/forecast-scenario', route => route.fulfill({json:{ok:true,relianceRecord:false,approval:false,notes:[],scenario}}));
 await page.getByTestId('forecast-scenario-submit').click();
 const withheld = page.getByTestId('forecast-scenario-withheld-terms');
 await withheld.waitFor();
 assert.equal(await withheld.isVisible(), true);
 assert.deepEqual(await page.getByTestId('forecast-scenario-reason-code').allInnerTexts(), ['LIABILITY_LIMIT','AMBIGUOUS_SHAPE']);
 const withheldText = await withheld.innerText();
 for (const shown of ['E&O inventory value','A liability limit may apply.','9.1 Overall Cap.','B.txt · Section 9.1 · characters 100–162','Unit price','Not in exactly one place.']) assert.ok(withheldText.includes(shown), `${shown} missing from ${withheldText}`);
 assert.equal(await page.getByTestId('forecast-scenario-eo-trigger').innerText(), 'Cannot be determined');
 assert.equal(await page.getByTestId('forecast-scenario-combined-eo').count(), 0);
 if (process.env.WITHHELD_SCREENSHOT) await page.getByTestId('forecast-scenario-result').screenshot({ path: process.env.WITHHELD_SCREENSHOT });
 for (const [met, shown] of [[true,'Met'],[false,'Not met']]) {
  scenario.eoTriggerMet = met;
  await page.getByTestId('forecast-scenario-submit').click();
  await page.getByTestId('forecast-scenario-eo-trigger').getByText(shown, {exact:true}).waitFor();
 }
 console.log('PASS withheld terms show code, reason and source, and an unknown trigger is not shown as not met');
} finally { await browser.close(); }
