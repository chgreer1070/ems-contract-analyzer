# Forecast-scenario clause allowlist (CT-06)

`forecast_scenario.py` binds Firm Period duration, downside flexibility, and E&O
inventory dollars only on the shapes below. Any other shape withholds
determination (`cannot_be_determined`) with a reason. This is a reading aid, not
a legal conclusion.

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
