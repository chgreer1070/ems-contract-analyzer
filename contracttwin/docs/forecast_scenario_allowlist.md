# Forecast-scenario clause registry (CT-05 / CT-06 / CT-07, issue #55)

Registry version: `forecast-clause-registry-1.2.0` (`src/contracttwin/clause_registry.py`)

The forecast scenario reads four determinations: Firm Period duration, downside flexibility, E&O inventory
valuation, and the standard-materials purchase window. Each is read only from a registered clause shape.
This is a reading aid, not a legal conclusion. `reliance_record` and `approval` are always false.

**Default rule: a clause that touches a covered determination and is not a registered shape withholds it.**

## How a clause is read

- A shape is one grammar for a whole clause, anchored at both ends. Only whitespace and letter case are
  normalized. Offsets are into the document text with newlines normalized to LF.
- Every operative clause that names a covered term, cites the controlling section or its article, or says
  "notwithstanding" must match a registered shape. So must a lettered clause stored inside a controlling section.
- Amendment paragraphs that were not applied withhold when they touch a covered determination.
- The written number must equal the digits. Percentages must be above 0 and at most 100. Days must be above 0.
- Different values hold. Equivalent duplicates coalesce, and every clause is cited.
- Cited sections must be the clause the reference says they are.
- A liability limit (see below) must be shown not to reach inventory, or it withholds E&O and standard materials.
- A clause limited to another product is set aside only when it opens with a registered product scope, is one
  sentence, and never mentions the selected product or products in general.
- A Firm Period or flexibility hold withholds every dependent figure, including E&O and standard materials.
  A withheld value is null, never zero.

## Shapes that supply a value (11)

| Shape | Determination | Value | Reviewed fixture |
| --- | --- | --- | --- |
| `FRM-DEF-01` v1 | firm_period_duration | days (days) | harborline_msa 1.2; harborline_amendment_1 1.2 |
| `FRM-DEF-02` v1 | firm_period_duration | days (days) | test_ct05_product_scoped_firm_period_resolves_for_selected_sku |
| `FRM-OP-01` v1 | firm_period_duration | days (days) | harborline_msa 3.1; harborline_amendment_1 3.1 |
| `FRM-OP-02` v1 | firm_period_duration | days (days) | test_ct05_product_scoped_firm_period_resolves_for_selected_sku |
| `FLX-RED-01` v1 | forecast_reduction_flexibility | percent (percent) | harborline_msa 3.3 |
| `FLX-RED-02` v1 | forecast_reduction_flexibility | percent (percent) | test_ct06_supported_current_forecast_baseline_still_binds |
| `FLX-RED-03` v1 | forecast_reduction_flexibility | percent (percent) | test_ct05_per_product_flexibility_clauses_resolve_for_selected_sku |
| `FLX-RED-04` v1 | forecast_reduction_flexibility | percent (percent) | test_ct06_following_sentence_valuation_based_on_does_not_reject_grant |
| `EOV-LIAB-01` v1 | eo_inventory_valuation | flexibility_section (section) | harborline_msa 4.1 |
| `EOV-LIAB-02` v1 | eo_inventory_valuation | flexibility_section (section) | test_ct05_product_scoped_eo_does_not_apply_to_other_sku |
| `SMW-WIN-01` v1 | standard_materials_window | days (days) | harborline_msa 4.2; test_ct07_ac3_controlling_amendment_30_day_window |

The reduction percentage's denominator is a required role. In `FLX-RED-01`, `-03`, and `-04` it is the object of
the grant ("reduce **the forecast** ... by up to twenty percent (20%)"). In `FLX-RED-02` it is the stated
"of the [current / submitted / rolling / then-current / then-current rolling] forecast".

The object form is registered, not assumed. `FLX-RED-01`, `-03`, and `-04` all say "the forecast **outside the Firm
Period**", and no figure is given unless the Firm Period itself resolves to "the first N days of the then-current
rolling forecast" (or "each rolling forecast"). The forecast that has a Firm Period is therefore the rolling forecast,
which is the scenario forecast. The percentage applies to the units entered for it. That holds only while the
agreement has one forecast, so these withhold with `BASELINE_MISMATCH` and cite both clauses:

- any unregistered clause that defines "Forecast" as something other than the rolling forecast, for every shape; and
- any unregistered clause that names an annual, quarterly, monthly, prior, original, or similar forecast, unless the
  grant itself states the "current" or "rolling" forecast (`FLX-RED-02`).

## Liability limits

A cap, waiver, or release can change what Customer owes for inventory without naming inventory. An operative clause
that speaks to liability, or that limits damages, payments, claims, obligations, or responsibility, withholds both E&O
and standard materials with `LIABILITY_LIMIT` and cites the clause. A cap is not modeled: no capped amount is computed.
Units and forecast revenue stay, because a liability cap does not change them.

A limit need not use those words. In any clause that is not a registered shape, a sentence also withholds when it has a
ceiling or release word ("aggregate", "ceiling", "no greater than", "stops at", "excused", "recourse"), any amount of
money, any negated or exclusive term ("not", "no", "only", "solely", "without"), or a shift of inventory cost or risk.

The value is kept only when every such sentence is one of these closed forms:

- Manufacturer's own liability capped at a stated US dollar amount, or its own indirect or similar damages excluded;
- liability for tooling, freight, warranty claims, or breach of confidentiality that is waived, capped at a stated US
  dollar amount, or subject to prior written approval;
- a USD unit price, an amendment that sets or changes one, the annual price-adjustment cap in percent, a right to audit
  up to a number of facilities each year, the fixture's public-holiday sentence, no obligation to renew, no assignment
  without written consent, or "Except as amended above, the Agreement remains in full force";
- the quoted text in "For reference only, an earlier draft read ..."; or
- liability confined to the other inventory category, which then withholds only that category.

Replaced sections are not operative and are not checked. The same check applies to amendment text that was not applied,
and to an unapplied change to a section that states a limit (`AMENDMENT_NOT_APPLIED`). 

Two dispositions are deliberate and tested. A mutual waiver or exclusion of consequential damages holds, because E&O cost
may be argued to be consequential. A cap on "Supplier" holds, because this reading does not resolve that name to
Manufacturer. The same goes for a cap on any other named party.

## The Excess and Obsolete definition

Both inventory clauses depend on this defined term, so both need the reviewed definition (`CTX-EO-DEF-01`) to be
operative. They withhold with `UNRESOLVED_REFERENCE` when it is missing, reworded, or defined elsewhere, and when another
unregistered clause defines the term or speaks of Excess and Obsolete inventory in general.

## The E&O trigger

`eo_trigger_met` is true or false only when the E&O clause was read. It is null when that clause was withheld, whatever
the size of the reduction, and `eo_trigger_note` says it cannot be determined. Null is not "not met".

## Unit price holds

The unit price is still read by the CT-04 reader, not by a registered shape. When it is withheld, `clause_determinations`
has a `unit_price` entry with a reason code and the text behind it. A price that was read has no entry, so that nothing
suggests the registry checked it.

## Shapes reviewed as not changing a value (17)

| Shape | Primary determination | Value | Reviewed fixture |
| --- | --- | --- | --- |
| `FRM-DDL-01` v1 | firm_period_duration | — | test_ct06_ncnr_purchase_deadline_is_not_firm_period |
| `FLX-ANN-01` v1 | forecast_reduction_flexibility | — | test_ct05_eo_citing_different_flexibility_section_withholds_inventory_value |
| `CTX-NCNR-DEF-01` v1 | firm_period_duration | — | harborline_msa 1.3 |
| `CTX-NCNR-BUY-01` v1 | firm_period_duration | — | harborline_msa 3.2 |
| `CTX-TERMS-01` v1 | firm_period_duration | — | harborline_msa 6.1 |
| `CTX-HEAD-01` v1 | firm_period_duration | — | harborline_msa 3 |
| `CTX-HEAD-02` v1 | eo_inventory_valuation | — | harborline_msa 4 |
| `CTX-SURV-01` v1 | firm_period_duration | — | harborline_msa 7.1 |
| `CTX-EO-DEF-01` v1 | eo_inventory_valuation | — | harborline_msa 1.4 |
| `CTX-EO-NOTICE-01` v1 | eo_inventory_valuation | — | harborline_msa 5.3 |
| `CTX-EO-NOTICE-02` v1 | eo_inventory_valuation | — | harborline_amendment_1 5.3 |
| `CTX-SEP-01` v1 | standard_materials_window | — | test_unrelated_or_nonoperative_waiver_beside_replacement_keeps_value[tooling] |
| `CTX-SEP-02` v1 | standard_materials_window | — | test_unrelated_or_nonoperative_waiver_beside_replacement_keeps_value[unique-materials] |
| `CTX-SEP-03` v1 | standard_materials_window | — | test_unrelated_or_nonoperative_waiver_beside_replacement_keeps_value[carve-out] |
| `CTX-SEP-04` v1 | standard_materials_window | — | test_unrelated_or_nonoperative_waiver_beside_replacement_keeps_value[mention-only] |
| `CTX-SEP-05` v1 | standard_materials_window | — | test_unrelated_or_nonoperative_waiver_beside_replacement_keeps_value[quoted] |
| `CTX-SEP-06` v1 | standard_materials_window | — | test_unrelated_or_nonoperative_waiver_beside_replacement_keeps_value[rescinded] |

`FRM-DDL-01` is the NCNR purchase deadline after cancellation. It is a separate role and never a Firm Period.
`CTX-SEP-02` to `CTX-SEP-06` were reviewed against standard materials only.

## Reason codes

| Code | Meaning |
| --- | --- |
| `UNSUPPORTED_SHAPE` | No registered shape: other wording, extra text, a condition, or a missing clause |
| `AMBIGUOUS_SHAPE` | Clauses state different values, or one clause has more than one valid parse. All are cited |
| `UNRESOLVED_REFERENCE` | A cited section is missing or is not the clause it is said to be |
| `INVALID_ROLE` | The number, party, or valuation basis plays a different role, or words and digits disagree |
| `BASELINE_MISMATCH` | The percentage is not stated against the scenario forecast, or another forecast makes it uncertain |
| `LIABILITY_LIMIT` | A liability limit elsewhere may reduce what Customer owes for inventory |
| `AMENDMENT_NOT_APPLIED` | An amendment that may change the determination was not applied. Its text is cited |
| `AMBIGUOUS_CITATION` | The text behind a value cannot be tied to one place in its document. Every place found is cited |

`clause_determinations` on the result carries, for each determination, the outcome, value, code, reason,
`blocked_by`, and evidence: document id and SHA-256, clause id, section, verbatim quote, offsets, shape id and
version, and role spans. A clause changed word by word cites the amendment instruction and the lines it changed.
Each role lists `spans`: the exact characters in each source document that, joined in order, make the role's text.
A role's own `start` and `end` are set only when the whole role sits inside that evidence's quote. Offsets come from
where the operative text was taken, not from searching for the words. The result's citations carry `start` and `end`
too. Price and NCNR purchase citations are placed inside the operative section they came from, or by a search that finds
exactly one place. A repeated quote behind a hold is cited at every place it appears. A price or covered value that
cannot be placed is withheld with `AMBIGUOUS_CITATION`. Any other citation without offsets has a `location_note`.

## Changing the registry

Add a shape only with a reviewed fixture, a positive and boundary test, and a new `REGISTRY_VERSION`. Raise the
shape's own version when its grammar changes. Do not widen a grammar to make a test pass.

## Not covered

- Unit price still uses the CT-04 price reading (see above). The NCNR purchase citation is informational. Neither supplies a
  covered determination.
- Checks for unapplied amendments and for standard-materials changes stored inside a replaced section (PR #57)
  still use patterns. They can only withhold.
- Which clauses are checked is decided by term, section citation, "notwithstanding", liability wording, and competing
  forecast names. A clause that changes a covered term without any of these is not detected.
- The liability screen is still made of words. It holds on more wording than it needs to, including ordinary negated
  boilerplate that is not on the closed list. A limit written with none of its words, no negation, and no amount of
  money is not detected (for example "Manufacturer agrees to eat what is left").
- "Unique materials", "finished goods", and "standard materials" are not checked for a definition.
- A liability limit outside the numbered text that was supplied (another agreement, a guaranty) is not seen.
