# Forecast-scenario clause allowlist (CT-06 / CT-07)

`forecast_scenario.py` binds Firm Period duration, downside flexibility, E&O
inventory dollars, and standard-materials purchase-window value only on the
shapes below. Unsupported Firm Period / flexibility shapes withhold determination
(`cannot_be_determined`) with a reason. Unsupported standard-materials shapes
withhold only the standard-materials line; the rest of a supported CT-05 result
is unchanged. This is a reading aid, not a legal conclusion.

Default rule: **if a clause is not an explicitly supported shape, withhold.**

## 1. Firm Period duration

Supported shapes:

- Definition: `"Firm Period" means … first N days … forecast`
  Example: `"Firm Period" means the first ninety (90) days of the then-current rolling forecast.`
- Operative window: `first N days of [each] [rolling] forecast are non-cancellable / non-returnable / NCNR`
  Example: `The first ninety (90) days of each rolling forecast are non-cancellable and non-returnable (NCNR).`

Not Firm Period duration (excluded, then withhold if no supported shape remains):

- Post-cancellation NCNR purchase deadlines, e.g. `Customer shall purchase all NCNR materials within ninety (90) days of cancellation.`

Fail closed on conflict:

- An applicable Firm Period statement written in any other duration shape is kept as conflicting evidence. Determination is withheld even if a supported 90-day definition is also present.

Product-scoped Firm Period clauses apply only to the named product.

## 2. Downside flexibility and allowed baseline qualifiers

Supported grant (all required):

- Customer / buyer / purchaser side
- Affirmative permission to reduce (`may reduce`, `is permitted to reduce`, and the other grant verbs already in code)
- Downside wording and `outside the Firm Period`
- Percent bound to that grant (`by up to twenty percent (20%)`, `flexibility of 20%`, and the other bound-percent frames in code)
- Unconditional: no `only if`, `provided that`, `unless`, prior written notice/approval, or similar prerequisite

Allowed percent baselines:

- Unadorned: `by up to twenty percent (20%)`
- `of the forecast`
- `of the current forecast`
- `of the submitted forecast`
- `of the rolling forecast`
- `of the then-current forecast`
- `of the then-current rolling forecast`

The qualifier must be followed immediately by clause punctuation (`. , ; :`) or by `without ...`. Extra trailing modifiers withhold.

Withhold:

- Other denominators, e.g. `of the previous quarter's forecast`, `of the prior month's forecast`, `of the annual baseline`
- Trailing modifiers, e.g. `of the forecast issued in the previous quarter`
- `calculated against` / `based on` / `measured against` a non-current baseline
- An additional applicable grant whose baseline cannot be applied to this scenario, even if another grant is otherwise valid
- Supplier-side, negated, upside-only, unit-only, or unbound percents

Clauses scoped only to another product are ignored for the selected product.
Unsupported baseline or Firm Period wording on another product does not withhold a
supported result for the selected product; the same unsupported wording still
withholds when it applies to the selected product or is agreement-wide.

Baseline phrases (`of` / `calculated against` / `based on` / `measured against`)
are judged only inside the reduction-grant sentence. A following sentence such as
`Finished goods are valued based on the contract price.` is not treated as the
percentage's denominator.

## 3. E&O inventory clause

Supported shape (all required):

- Affirmative customer liability (`Customer shall be liable` / responsible / pay / reimburse / purchase)
- Unique materials or components at actual cost
- Finished goods at the contract price
- Trigger: forecast reduction outside stated flexibility
- Unconditional (same prerequisite guard as flexibility)
- If a flexibility section is cited, it must match the selected flexibility section
- Product scope, when named, must include the selected product

Withhold E&O dollars (unit split may still be returned) when liability is negated or supplier-side, valuation bases are swapped or missing, the trigger is within flexibility, the clause is conditional, or more than one operative E&O clause applies.

## 4. Standard-materials purchase window (CT-07)

Supported shape (Harborline Section 4.2 form):

- Affirmative customer liability for Excess and Obsolete standard materials
- Unconditional except the purchase window itself
- Window: purchased within `N` days of the forecast demand date
- Reading: `N` days or fewer between purchase and demand date, either direction; exactly `N` is inside
- Day units only

Example:

`Customer shall be liable for Excess and Obsolete standard materials only when those materials were purchased within sixty (60) days of the forecast demand date.`

A dated amendment that replaces Section 4.2 (for example with a thirty (30) day window) controls over the superseded base clause and is cited as the controlling amendment.

Withhold **only** the standard-materials result (unique materials, finished goods, combined E&O, and forecast revenue remain as in CT-05) when:

- The clause is conditional (extra notice/approval prerequisite beyond the purchase window)
- Liability is negated, excluded, or supplier-side, including a separate section that says the customer is not liable for standard materials or that standard materials are excluded from customer liability
- The clause is product-scoped to another product
- The reference date is not the forecast demand date (for example the purchase order date)
- The window is stated in weeks or months
- More than one operative standard-materials clause applies
- An amendment touching Section 4.2 / the standard-materials (or commodity-materials) purchase window or standard-materials E&O liability was not applied, including when the amendment never cites the section number and when the reading's warning does not name the section

Standard-materials value is never added to unique-materials, finished-goods, combined E&O, or forecast revenue removed. It does not depend on unit price, so an unapplied pricing amendment does not withhold it.
