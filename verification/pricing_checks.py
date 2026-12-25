"""Conditional pricing. Formal model and independent synthetic pipeline tests.

The modeled policy applies to one SKU, USD cents and a single order threshold.
A trusted reviewer supplies scope, operativity and comparator. Unknown quantity
means hold. No annual accumulation, rebates, currency conversion or billing.
The current reader has no order input. Its release gate must preserve
the conditional clause, flag it for review and withhold a flat price.
Only the symbolic model evaluates individual orders.
"""

from __future__ import annotations

import z3
from contracttwin.pipeline import AnalysisRequest, analyze
from proof_log import row, solve


def _model():
    qty, threshold, cents = z3.Ints("qty threshold cents")
    known, current, matched, strict = z3.Bools("qty_known operative sku_matches strict")
    domain = z3.And(qty >= 0, threshold > 0, cents > 0)
    # -1 is a hold sentinel, never a monetary output. Normalize > N to >= N+1.
    minimum = threshold + z3.If(strict, 1, 0)
    ready = z3.And(known, current, matched)
    rate = z3.If(z3.And(ready, qty >= minimum), cents, -1)
    eligible = z3.If(strict, qty > threshold, qty >= threshold)
    wrong = z3.If(z3.And(ready, qty >= threshold), cents, -1)

    def check(name, premise, violation, detail, *, control=False):
        s = z3.Solver()
        s.set(timeout=5000)
        s.add(domain, premise)
        feasible = str(solve(s, "P-" + name + "-premise"))
        s.add(violation)
        result = solve(s, "P-" + name)
        if result == z3.sat:
            m = s.model()
            detail += " Witness " + ", ".join(
                f"{v}={m.eval(v, model_completion=True)}"
                for v in (qty, threshold, cents, known, current, matched, strict)
            )
        return row(
            "P-" + name,
            "control" if control else "proof",
            ["sat", "sat" if control else "unsat"],
            [feasible, str(result)],
            "Premise then violation. " + detail,
        )

    # Separate, proposed repricing rule for an effective date with mandatory
    # prior notice and signed approval. Dates are integer calendar-day ordinals.
    today, start, sent, lead, approval = z3.Ints("today effective received lead signed")
    notice_known, approved, dated = z3.Bools("receipt_known approval_known effective_known")
    calendar = z3.And(today >= 0, start >= 0, sent >= 0, lead > 0, approval >= 0)
    release = z3.And(
        rate != -1,
        dated,
        today >= start,
        notice_known,
        sent <= start - lead,
        approved,
        approval <= today,
    )
    blockers = z3.Or(
        z3.Not(dated),
        today < start,
        z3.Not(notice_known),
        start - sent < lead,
        z3.Not(approved),
        approval > today,
        z3.Not(eligible),
        z3.Not(ready),
    )
    return [
        check(
            "timing",
            z3.And(calendar, release),
            blockers,
            "Proposed rule. Do not release before effectiveness, with late or unknown receipt, or without approval by the evaluation day.",
        ),
        check(
            "exact-day",
            z3.And(
                calendar,
                today == start,
                sent + lead == start,
                approval == start,
                dated,
                notice_known,
                approved,
                ready,
                eligible,
            ),
            z3.Not(release),
            "If effective today, approval today and notice exactly on time, release an otherwise eligible adjustment.",
        ),
        check(
            "early",
            rate != -1,
            z3.Not(eligible),
            "Model must withhold below an inclusive threshold and at or below a strict threshold.",
        ),
        check(
            "context",
            rate != -1,
            z3.Or(z3.Not(known), z3.Not(current), z3.Not(matched)),
            "Model must hold unknown quantities, superseded terms and mismatched SKUs.",
        ),
        check(
            "eligible",
            z3.And(ready, eligible),
            rate != cents,
            "Model must return the exact stated rate for an eligible order with verified context.",
        ),
        check(
            "mutant",
            z3.And(threshold == 1000, cents == 325, strict, wrong != -1),
            z3.Not(eligible),
            "Negative control. Changing > to >= should admit the excluded boundary.",
            control=True,
        ),
    ]


def _read(name, wording, expected_rate=None, *, amend=False, mixed=False, prefix="1.1 Prices. "):
    base_wording = "The unit price for product NW-100 is USD 4.00 per unit." if amend else wording
    base = "1. Pricing\n\n" + prefix + base_wording + "\n"
    changes = []
    doc = "doc-base"
    if amend:
        replacement = (
            'AMENDMENT\n\nThis Amendment is entered into as of March 1, 2025 (the "Amendment Effective Date").\n\n'
            "A. Section 1.1 of the Agreement is deleted and replaced in its entirety with the following:\n\n"
            + prefix
            + wording
            + "\n"
        )
        changes.append(("Synthetic replacement", replacement, None))
        doc = "doc-amendment-1"
    output = analyze(AnalysisRequest("Synthetic base", base, changes))
    prices = [f for f in output.facts if "unit_price" in f.attributes]
    active = [f for f in prices if f.operative]
    clauses = [c for c in output.clause_register if c.section == "1.1" and c.operative]
    citation = [(c.document_id, c.citation.document_id, c.citation.quote) for c in clauses]
    actual = {
        "operative_USD_unit_prices": [f.attributes["unit_price"] for f in active],
        "current_clause_verbatim": citation == [(doc, doc, prefix + wording)],
        "superseded_prices": [f.attributes["unit_price"] for f in prices if not f.operative],
    }
    expected = {
        "operative_USD_unit_prices": [] if expected_rate is None else [expected_rate],
        "current_clause_verbatim": True,
        "superseded_prices": ["4.00"] if amend else [],
    }
    expected["conditional_price_review"] = expected_rate is None or mixed
    actual["conditional_price_review"] = any(
        "Section 1.1 " in warning and "conditional" in warning.lower() and "review" in warning.lower()
        for warning in output.warnings
    )
    if expected_rate:
        rate_quote = prefix + (wording.splitlines()[0] if mixed else wording)
        expected["price_and_source_match"] = True
        actual["price_and_source_match"] = len(active) == 1 and all(
            f.attributes.get("currency") == "USD"
            and f.attributes.get("per_unit") is True
            and f.attributes.get("sku") == "NW-100"
            and any(
                c.document_id == doc and c.section == "1.1" and c.quote == rate_quote
                for c in f.citations
            )
            for f in active
        )
    evidence = [
        {"statement": f.statement, "attributes": f.attributes, "quotes": [c.quote for c in f.citations]}
        for f in active
    ]
    return row(
        "P-" + name,
        "live",
        expected,
        actual,
        f"{doc} §1.1 {wording!r}. Operative facts {evidence!r}. Warnings {output.warnings!r}",
    )


def run():
    p = "The unit price for product NW-100 is USD 3.25 per unit"
    plus = p + " for orders of 1,000+ units."
    link = "This price applies only for orders of 1,000+ units."
    return _model() + [
        _read("flat", p + ".", "3.25"),
        _read("future-change", p + ". Future price adjustments require thirty (30) days of prior written notice.", "3.25"),
        _read("separate-interest", p + ". Late-payment interest accrues at a rate of 1% after thirty (30) days.", "3.25"),
        _read("linked-interest", p + ". This rate applies only after interest is paid."),
        _read("numbered-product", "Product NW-100 is priced at USD 3.25 per unit.", "3.25", prefix="1.1 "),
        _read("numbered-threshold", "1000 units: Product NW-100 is priced at USD 3.25 per unit.", prefix="1.1 "),
        _read("independent", p + " regardless of order volume.", "3.25"),
        _read("inclusive", plus),
        _read("strict", p + " only for orders exceeding 1,000 units."),
        _read("future", p + " effective only on or after January 1, 2028."),
        _read(
            "approval",
            p
            + " only after Customer gives written approval and receives thirty (30) days of prior notice.",
        ),
        _read("linked", p + ". " + link),
        _read("wrapped", p + ".\n" + link),
        _read("separate-moq", p + ".\nMOQ: 1,000 units."),
        _read(
            "forward-prefix",
            p + ".\nFor orders of 1,000 units or more,\nProduct NW-200 is priced at USD 4.00 per unit.",
            "3.25",
            mixed=True,
        ),
        _read(
            "shared-approval",
            p + ".\nProduct NW-200 is priced at USD 4.00 per unit.\nThese prices require\nprior written approval.",
        ),
        _read("replacement", plus, amend=True),
        _read("flat-replacement", p + ".", "3.25", amend=True),
        _read("alternate", "The Products are priced at USD 3.25 each for orders of 1,000+ units."),
    ]
