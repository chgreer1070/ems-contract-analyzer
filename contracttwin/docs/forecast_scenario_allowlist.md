# Forecast-scenario clause registry (CT-05 / CT-06 / CT-07, issue #55)

Registry version: `forecast-clause-registry-1.0.0` (`src/contracttwin/clause_registry.py`)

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
| `UNSUPPORTED_SHAPE` | No registered shape: other wording, extra text, a condition, a missing clause, or an unapplied amendment |
| `AMBIGUOUS_SHAPE` | Clauses state different values, or one clause has more than one valid parse. All are cited |
| `UNRESOLVED_REFERENCE` | A cited section is missing or is not the clause it is said to be |
| `INVALID_ROLE` | The number, party, or valuation basis plays a different role, or words and digits disagree |
| `BASELINE_MISMATCH` | The percentage is not stated against the scenario forecast |

`clause_determinations` on the result carries, for each determination, the outcome, value, code, reason,
`blocked_by`, and evidence: document id and SHA-256, clause id, section, verbatim quote, offsets, shape id and
version, and role spans. A clause changed word by word cites the amendment instruction and the lines it changed;
its role spans have no offsets because the combined text is in no single document.

## Changing the registry

Add a shape only with a reviewed fixture, a positive and boundary test, and a new `REGISTRY_VERSION`. Raise the
shape's own version when its grammar changes. Do not widen a grammar to make a test pass.

## Not covered

- Unit price still uses the CT-04 price reading. The NCNR purchase citation is informational. Neither supplies a
  covered determination.
- Checks for unapplied amendments and for standard-materials changes stored inside a replaced section (PR #57)
  still use patterns. They can only withhold.
- Which clauses are checked is decided by term, section citation, and "notwithstanding". A clause that changes a
  covered term without any of these (for example a general liability cap) is not detected.
