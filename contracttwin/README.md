# ContractTwin reading service

This is a small Python service that reads an electronics-manufacturing customer agreement and its amendments. It is the core the cockpit can call. It is also meant to be reusable later by DealDesk and ValueGuard.

It answers four questions:

- What does the contract say, and where did that sentence come from?
- Which version is in force after the amendments?
- Which notice dates can be put on a calendar?
- What can we say about price, non-cancellable orders (NCNR), and excess and obsolete inventory (E&O)?

Every fact names the document, the section, and a quote copied exactly from the file. If the quote is not in that file, the fact is thrown out. A dollar effect on margin, cash, working capital, or inventory is reported only when the contract states the amount. Otherwise the service says **cannot be determined**.

This is a reading aid. It is not a legal conclusion, not a finance close, and not an approval. A person still has to review it. The sample agreements are made up. They are not Flex contracts and they are not customer data.

The Next.js cockpit remains the place for matters, sign-in, and the governed record. This service does not write that record.

## What you can run

From this folder:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
export CONTRACTTWIN_API_KEY=choose-a-long-secret
export CONTRACTTWIN_DB_PATH=data/contracttwin.sqlite
uvicorn contracttwin.api:app --host 127.0.0.1 --port 8080
```

The service refuses agreement calls until `CONTRACTTWIN_API_KEY` is set. Send that key as `X-API-Key` or `Authorization: Bearer`. `/health` stays open so a probe can see that the process is up. Readings are stored in the SQLite file from `CONTRACTTWIN_DB_PATH` and are still there after a restart. Send `agreement_key` when you want later readings of the same deal to stack as versions. If you leave it out, the base document's contents name the agreement.

Uploads are limited to 2,000,000 bytes and to `.txt`, `.pdf`, and `.docx`. A file whose contents do not match that type is refused. At most 12 documents can be sent together.

Then open `http://127.0.0.1:8080/docs` for the interactive page, or call the service as shown below.

Docker, from the repository root:

```bash
docker build -t contracttwin-core contracttwin
docker run --rm -p 8080:8080 \
  -e CONTRACTTWIN_API_KEY=choose-a-long-secret \
  -e CONTRACTTWIN_DB_PATH=/data/readings.sqlite \
  -v contracttwin-data:/data \
  contracttwin-core
```

Tests do not call a model and do not need a network. The sample files are `tests/fixtures/harborline_msa.txt`, `tests/fixtures/harborline_amendment_1.txt`, and `tests/fixtures/cedarline_terms.txt`. Cedarline is a second made-up agreement used for liability, indemnity, warranty, termination, forecast, consignment, and late fees.

## Send an agreement

`POST /v1/agreements` takes JSON. The first document is the base agreement. Later documents are amendments. Each amendment is placed by the effective date written in that amendment. `effective_date` is a date typed in beside the file. It is compared with the written date and does not set the order. The date written in the contract is the one that shows up as a fact.

```bash
curl -s http://127.0.0.1:8080/v1/agreements \
  -H 'content-type: application/json' \
  -H 'X-API-Key: choose-a-long-secret' \
  -d @- <<'JSON'
{
  "base": {
    "name": "Harborline MSA",
    "role": "base",
    "filename": "harborline_msa.txt",
    "effective_date": "2024-01-15",
    "text": "<paste the base agreement>"
  },
  "amendments": [
    {
      "name": "Amendment No. 1",
      "role": "amendment",
      "filename": "harborline_amendment_1.txt",
      "effective_date": "2025-03-01",
      "text": "<paste the amendment>"
    }
  ]
}
JSON
```

`POST /v1/agreements/files` takes a form field named `manifest` (the same JSON, without the text) and one or more `files`. Use `.txt`, `.pdf`, or `.docx`. The manifest `filename` must match the uploaded file name.

`GET /v1/agreements/{analysis_id}` returns a stored reading. `GET /v1/agreement-versions?agreement_key=` lists the versions of one agreement. `GET /v1/audit` lists the append-only log of who called the service, what changed, and when. The log stores a short fingerprint of the service key, not the key itself. Rows cannot be updated or deleted. `GET /health` returns `{"status":"ok"}` without a key.

On the Harborline sample, a correct reading shows:

- Payment in force is 60 days. The old 45-day sentence is kept and marked as no longer in force.
- The non-cancellable firm period in force is 120 days. The old 90-day sentence is no longer in force.
- The excess-and-obsolete notice for the quarter ending June 30, 2025 is July 14, 2025. That date is an inference: the contract states the quarter end, ten business days, and that a business day is Monday through Friday with holidays not removed.
- Price-notice dates November 16, 2024 and November 16, 2025 are inferences from the stated effective date and the 60-day notice rule.
- Margin, cash, working-capital, and inventory dollar amounts cannot be determined. The sample states a unit price and who bears the liability. It does not state volume or cost.

## How a reading is labeled

- **Fact.** The contract says it. The quote is copied from the file.
- **Inference.** The service counted a date from facts the contract states. The quotes for those facts are still attached.
- **Assumption.** A convention the contract does not state. The Harborline sample does not need one. A February 29 effective date does, because the contract does not say what to do in a year that has no February 29. The service labels that assumption instead of hiding it.

Facts, inferences, and assumptions are separate items. They are not mixed into one unlabeled paragraph.

## Unit prices

A unit price is read from one line, and the citation quotes that whole line. The amount needs a written currency: `USD`, `US$`, or `$`. A bare number is never a price. `USD` and `US$` are recorded as `currency: "USD"`. A bare `$` is recorded as `currency: "$"` because the text does not say which dollar. `currency_as_written` keeps the exact symbol.

These phrasings are read:

| Example | What is recorded |
| --- | --- |
| `The unit price for product NW-100 is USD 12.40 per unit.` | The original sentence, read exactly as before: `sku`, `unit_price`, `currency`, `per_unit`. |
| `The Unit Price for each Product shall be USD 10.50.` | `unit_price` 10.50, `price_scope: "all_products"`, no `sku`. |
| `Customer shall buy assembly PCBA-200 at a price of $3.25 per unit.` | `sku` PCBA-200, `per_unit: true`, currency `$`. |
| `Customer shall pay US$4.25 each for the Products.` | `per_unit: true`, currency USD. |
| `"Unit Price" means $1.0125 per unit for Product NW-300.` | `sku` NW-300. Up to four decimal places are kept. |
| `The Products are priced at USD 2,450.00 each.` | `unit_price` 2450.00. |
| `... ten dollars and fifty cents ($10.50) per unit.` | Read only when the words agree with the digits. Otherwise the price is dropped with a warning. |

The words must say it is a price ("unit price", "price", "priced at", "pricing"), or the amount must be followed by "per unit", "each", "per piece", "per Product", or "/unit". A `sku` is recorded only when the text names one after "product", "Product", "SKU", "part number", "P/N", "assembly", or "item", and the name contains a digit. Otherwise `sku` is left out, and `price_scope` is `all_products` ("each Product", "the Products") or `unspecified`. `per_unit` is true only when the text states a per-unit basis, so "USD 40.00 per thousand" is a price but not a per-unit price.

These are not read as unit prices:

- Amounts next to cap, liability, "not to exceed", "up to", minimum, maximum, fee, NRE, tooling, setup, damages, penalty, exposure, deposit, credit, rebate, refund, interest, late, total, aggregate, value, budget, insurance, or indemnity.
- Amounts described as former, previous, no longer in force, or superseded.
- A line with more than one price that reads like tiered or volume pricing. It gets a warning.
- A price table: a line that sets out an amount in columns (`|`, a tab, or wide spacing). It gets one warning per section. Pricing exhibits and schedules are a later step.

A price in a section that a later amendment replaced is kept and marked not operative, like any other term.

## Amendment order

Each amendment is applied by the effective date written in that amendment. The line that counts names "Amendment Effective Date" and the date that label names. That is the date written immediately before the label, as in (the "Amendment Effective Date"), when "as of" or "entered into" introduces it. A date for the original agreement on the same line does not place the amendment. If more than one date on that line could be the label, the reading stops. The first such date places the amendment. A later repeat of that label, including one inside replacement text, does not move it. The order of the files does not set the order, and neither does a date typed in beside the file. If an amendment does not state an effective date, the reading stops and says which amendment and why. If two amendments state the same effective date, the reading stops and says the order is ambiguous. It does not guess by file order. If the typed date and the written date disagree, the reading says so and still uses the written date. A sentence that names a section (or a definition in a section) and says it "is deleted and replaced in its entirety with the following:", "is deleted in its entirety and replaced with the following:", "is deleted and replaced with the following:", "is replaced in its entirety with the following:", or "is amended and restated in its entirety to read as follows:" replaces that section with the block that follows. A later amendment wins over an earlier one on the same section. Sections the amendment does not mention stay as they were. Old text is kept and marked not operative. A survival sentence such as "Sections 3, 4, 5, and 7 survive" marks those operative sections.

An amendment can also change words inside a section. The reading applies that change only when one sentence names the section and both the old and the new words, for example `Section 1.1 is amended by substituting "thirty (30)" for "sixty (60)".`, `Section 2.1 is amended by deleting "ninety (90)" and substituting "one hundred twenty (120)" in its place.`, or the unquoted `Section 1.1 is amended by substituting thirty (30) days for sixty (60) days.` (unquoted words are split only when "for" appears once). The old words must appear exactly once in the section as it stands at that amendment's date, unless the sentence says "in each place it appears." The changed section is not written out in any document, so a fact read from a changed line cites the amendment's instruction first and then the line it changed, back to the original. A fact from an unchanged line of that section is cited where its words are written. Each applied change is also listed as a precedence fact. Pricing, NCNR, notice periods, and the calendar read the changed text. A change applied by an earlier amendment can be changed again by a later one, in effective-date order.

Cross-references are read from the resulting clause. Each reference keeps its primary verbatim `citation` and a `citations` list with the relevant instructions and source line. An unchanged target can still point to its original wording. A replacement target is checked against the current section register, even when the target cannot be resolved.

For annual price notices, each section version is tested on its own candidate due date. The written amendment date starts the new version and ends the prior version that day. Prior deadlines stay in the calendar with `operative=false` when their source rule has been superseded. A transition that gives two possible deadlines or none requires review. The anniversary can still be shown, but the notice is undated. This convention assumes prospective amendments. Review any express retroactivity or special transition language separately.

Engine 0.2.6 distinguishes competing deadlines from gaps and evaluates before and after rules together. Multiple substitutions in one amendment have a single effective instant. Review calculated dates beyond term end for survival or renewal. The optional typed_quarter_end_eligible field identifies recurring obligations independently of other stated dates.

A change is left unapplied, with a warning that says "was not applied" and why, when the section is not in the agreement as amended so far, the old words are missing or appear more than once, the old and new words cannot be told apart, or the instruction does not name both. A change to a schedule, exhibit, annex, appendix, or attachment is not applied yet and is warned the same way. A section deleted without replacement ("Section 2.1 is deleted in its entirety.") is not applied either, and neither is a change that spans a line break. In each case the earlier text stays in force.

## Quote check

A fact or an inference must cite at least 20 characters that appear exactly in the named document. Capitalization, spaces, and punctuation all count. The check uses the text extracted from the file. It does not guess. The cockpit's older check is looser: it ignores case and extra spaces. This service does not.

## Model extractor

The default extractor is the rule reader. Tests use only that.

A caller can pass another extractor. The HTTP service uses one only when `CONTRACTTWIN_EXTRACTOR=llm` and `CONTRACTTWIN_LLM_API_KEY` are set. Optional settings: `CONTRACTTWIN_LLM_BASE_URL` and `CONTRACTTWIN_LLM_MODEL`.

Turning that on sends the agreement text to the model provider. Do not point it at a real customer contract unless that provider is approved.

Model output is still quote-checked. A paraphrase is rejected. A quote that survives only in replaced text is marked not operative. If the model is down or returns junk, the rule reading is kept. The model is never the system of record.

## Documents

Word files keep tables, footnotes, text boxes, and tracked changes. The reading uses the words that remain after accepting insertions and dropping deletions, including footnote text and text inside a text box. A citation names the document, the section or a locator such as "Footnote 1" or "Text box in section 1.1", and a quote copied exactly from those words. Deleted and inserted words are listed on the document as redline history. Comments are kept as notes and are not treated as contract text. A quote of a deleted word, or of a comment, is rejected, because that word is not in the operative text.

PDF tables are read with pdfplumber. A page with no machine-readable text is flagged, including a page that looks scanned. The service does not guess the words on that page.

## Cockpit

The cockpit file `commercial-legal-cockpit/lib/contracttwinCoreClient.ts` can POST text to this service when it is given the service key. A matter screen can open the made-up Harborline sample at `/reading`.

A matter screen can also read its own stored documents. The "Read this matter's documents" panel posts to `/api/matters/[id]/reading`, which checks that the person can view the matter, loads the chosen base agreement and amendments, confirms each file still matches its verified hash, and sends the extracted text to this service. Only server-verified, clean, plain-text or PDF files are read. Word files stay evidence and are not sent. The panel shows the cited facts, the notice calendar, and the exposure lines. Neither the sample response nor a matter reading is saved as a decision or a legal-reliance record.

## Notice calendar

Each calendar entry has an ISO-8601 `date` (`YYYY-MM-DD`) or `null`, a plain `description`, a `basis` that says how the date was found or why there is none, the `citations` it rests on, and the `depends_on` fact IDs. A date is given only when the text states it, or when it can be counted from dates and day counts the text states. Otherwise the entry is undated and says why.

| Entry | Dated when | Otherwise |
| --- | --- | --- |
| Effective date, term end, amendment effective dates | The text states the date. | Not listed. |
| Price-adjustment notice (`notice_days_before_anniversary`) | The effective date and term end are both stated. One supported deadline per anniversary, counted in calendar days. | Undated if a date is missing or the change of rule leaves the deadline unclear. |
| Business-day notice (`notice_business_days`) | The text names the anchor date and defines business days as Monday to Friday with no holidays removed. | A recurring rule entry, plus an undated entry when the business-day meaning or holiday list is missing. |
| Termination notice (`termination_notice_days`) | The sentence counts the notice back from the end of the term (for example "ninety (90) days before the expiration of the then-current term") and the term end is stated. The date is the term end minus the stated days. | Undated: the notice runs back from a termination date the terminating party chooses. |
| End-of-life notice (`eol_notice_days`) | Same term-end rule as termination. | Undated: it runs back from an end-of-life or last-time-buy date the text does not state. |
| Other day-count notice (`notice_days`) | Same term-end rule as termination. | Undated: the text states no dated event to count it from. |

A termination or end-of-life sentence also yields a general `notice_days` fact. The calendar keeps one entry for that sentence, under the more specific type. Term-end triggers come from the amended wording beside the day count. Superseded text stays in the citations for audit. It cannot create a deadline. When a dated term-end notice mentions renewal, only the stated term end is dated, because a renewal term ends on a date the text does not state. A term written only as a length ("three (3) years from the Effective Date") is not turned into a term end, so a notice tied to it stays undated. Counted dates are inferences, and each one is quote-checked like any other derived statement.

## What this is not

- Not the full EMS term list, and not the cockpit's finance engine. The terms it reads are pricing, NCNR, excess and obsolete, liability and exclusions, indemnity, warranty, termination and survival, forecast, last-time-buy, end-of-life, consigned inventory, and late fees.
- The service key is one shared key. It is not a person signing in. There is no virus scan and no human-approval record.
- SQLite keeps readings for this service. It is not the cockpit's system of record.
- Word reading covers paragraphs, tables, footnotes, text boxes, and tracked insertions and deletions. A footnote or text-box fact cites the document, "Footnote N" or "Text box in section X", and the exact words. Comments are kept as notes and are not contract text. PDF reading covers machine-readable text and tables. A scanned page is flagged and not guessed.
- Not a holiday calendar beyond what the contract itself says.
- Not production evidence. Passing these tests does not make a deployment ready for legal reliance.
