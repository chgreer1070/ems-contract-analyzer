"""Reliance blockers, round 2 (issue #55).

(a) liability-cap wording, (b) unknown E&O trigger, (c) E&O definition, (d) price holds,
(e) repeated citation text. The browser half, (f), is checked in
commercial-legal-cockpit/scripts/matter-reading-component-check.mjs. Synthetic text only.
"""

from __future__ import annotations

import pytest

from contracttwin.forecast_scenario import run_forecast_scenario

from .test_clause_registry import (
    BASE, EO, EO_DET, EO_NUMBERS, FLEX, SM, SM_DET, SM_NUMBERS, edit, entry, request, run,
)
from .test_reliance_blockers import (  # noqa: F401  (scenario is a fixture)
    CAP, PRICE, SUPPLIER_CAP, amend, assert_inventory_held, assert_values_kept, replace_section, scenario, with_clause,
)

DEFINED = (
    '1.4 "Excess and Obsolete" or "E&O" means inventory that exceeds Customer\'s then-current forecast or that '
    "Customer no longer requires because of a design or program change."
)
PRICE_DET = "unit_price"


# --- (a) Caps that never say liability, payment, claim, or obligation -----------------


@pytest.mark.parametrize("clause", [
    "9.1 Overall Cap. The aggregate under this Agreement shall not exceed USD 10,000.00.",
    "9.1 Financial Terms. Customer's total commitment is capped at USD 10,000.00.",
    "9.1 Financial Terms. Customer's financial commitment stops at USD 10,000.00.",
    "9.1 Financial Terms. USD 10,000.00 is the most Customer will ever be charged.",
    "9.1 Financial Terms. Customer's aggregate spend shall be no greater than USD 10,000.00.",
    "9.1 Ceiling. The ceiling is twelve months of fees.",
    "9.1 Financial Terms. In no event will Manufacturer invoice Customer for more than USD 10,000.00.",
    "9.1 Financial Terms. Customer's account shall top out at $10,000.",
    "9.1 Financial Terms. Customer's total cost is limited to the fees for the prior year.",
    "9.1 Recourse. Manufacturer has no recourse against Customer.",
    "9.1 Recourse. Customer is not accountable for surplus.",
    "9.1 Recourse. Customer owes nothing after termination.",
    "9.1 Recourse. Customer is excused from further performance.",
    "9.1 Surplus. Manufacturer shall keep surplus inventory at its own expense.",
    "9.1 Surplus. Customer may return unused inventory for full credit.",
    "9.1 Surplus. All risk of surplus inventory rests with Manufacturer.",
    "9.1 Financial Terms. EUR 10,000 is the full extent of Customer's commitment.",
    "9.1 Terms. Customer's outlay is fixed at ten thousand.",
    "9.1 Terms. Termination is Manufacturer's only remedy.",
    "9.1 Terms. Manufacturer assumes all unsold units.",
    "9.1 Terms. Customer has no duty to take excess units.",
    "9.1 Terms. Manufacturer shall look solely to its insurer.",
    "9.1 Terms. Customer may walk away without penalty.",
    "9.1 Terms. Manufacturer will not seek reimbursement from Customer.",
    "9.1 Terms. Customer is not required to buy leftover parts.",
    "9.1 Terms. Customer's role is restricted to open purchase orders.",
    "9.1 Terms. Losses lie where they fall.",
    # A harmless sentence does not shelter what follows it.
    "9.1 Audit. Manufacturer may audit up to two (2) facilities in each calendar year. The same applies to Customer's spend.",
], ids=["aggregate", "commitment", "stops-at", "the-most", "spend", "ceiling", "invoice", "dollar-sign", "cost-formula",
        "recourse", "accountable", "owes-nothing", "excused", "own-expense", "return-credit", "risk", "euro",
        "fixed", "only-remedy", "assumes", "no-duty", "solely", "walk-away", "no-reimbursement", "not-required", "restricted",
        "losses", "after-harmless"])
def test_cap_without_liability_words_withholds(clause) -> None:
    text = with_clause(clause)
    assert_inventory_held(run(text), "LIABILITY_LIMIT", clause, [text])


@pytest.mark.parametrize("clause", [
    SUPPLIER_CAP,
    "9.1 Adjustment Cap. Any annual price adjustment shall not exceed two percent (2%) of the prior unit price.",
    "9.1 Audit. Manufacturer may audit up to two (2) facilities in each calendar year.",
    "9.1 Insurance. Each party shall maintain commercial general liability insurance.",
    '9.1 History. For reference only, an earlier draft read "The aggregate shall not exceed USD 10,000.00."',
    "9.1 Reports. Manufacturer shall send a monthly report.",
    "9.1 Renewal. Neither party is obligated to renew this Agreement.",
    "9.1 Assignment. Neither party may assign this Agreement without the other party's prior written consent.",
    "9.1 Law. This Agreement is governed by the laws of the State of Texas.",
    "9.1 Other Product. The unit price for product NW-200 is USD 8.10 per unit.",
], ids=["manufacturer", "price-cap", "audit", "insurance", "quoted", "no-limit", "renewal", "assignment", "law",
        "other-price"])
def test_closed_harmless_limits_keep_values(clause) -> None:
    assert_values_kept(run(with_clause(clause)))


def test_superseded_cap_without_liability_words_keeps_values() -> None:
    capped = with_clause("9.1 Overall Cap. The aggregate under this Agreement shall not exceed USD 10,000.00.")
    assert_values_kept(run(capped, amend(replace_section("9.1", "9.1 Reports. Manufacturer shall send a monthly report."))))


@pytest.mark.parametrize("clause", [
    "9.1 Mutual Waiver. Neither party shall be liable to the other for consequential damages.",
    "9.1 Mutual Waiver. Each party waives consequential damages against the other.",
    "9.1 Limitation of Liability. Supplier's aggregate liability shall not exceed USD 10,000.00.",
], ids=["mutual-neither", "mutual-each", "supplier-cap"])
def test_mutual_waivers_and_supplier_caps_hold_on_purpose(clause) -> None:
    """Reviewed disposition: E&O cost may be argued to be consequential, and "Supplier" is not a defined party."""

    text = with_clause(clause)
    assert_inventory_held(run(text), "LIABILITY_LIMIT", clause, [text])


@pytest.mark.parametrize("clause,eo_held", [
    ("9.1 Terms. Only standard materials approved in writing are eligible.", False),
    ("9.1 Terms. Only standard materials and unique materials approved in writing are eligible.", True),
    ("9.1 Terms. Only standard materials and all other inventory approved in writing are eligible.", True),
    ("9.1 Terms. Customer shall take only standard materials.", True),
], ids=["confined", "both", "reaches-further", "customer-duty"])
def test_limit_without_liability_words_is_confined_only_when_it_opens_with_one_category(clause, eo_held) -> None:
    result = run(with_clause(clause))
    assert result.standard_materials_value is None
    assert (result.combined_eo_value is None) is eo_held


def test_unapplied_cap_without_liability_words_withholds() -> None:
    instruction = "A. The aggregate under the Agreement shall not exceed USD 10,000.00."
    amendment = amend(instruction)
    assert_inventory_held(run(BASE, amendment), "AMENDMENT_NOT_APPLIED", instruction, [BASE, amendment])


# --- (b) A withheld E&O clause leaves its trigger unknown, not unmet ------------------


@pytest.mark.parametrize("reduction", [1_500, 3_000], ids=["within", "beyond"])
def test_api_withheld_eo_clause_has_an_unknown_trigger(scenario, reduction) -> None:  # noqa: F811
    result, found = scenario(with_clause(CAP), proposed_reduction_units=reduction)
    assert found[EO_DET]["outcome"] == "withheld"
    assert result["eo_trigger_met"] is None
    assert "cannot be determined" in result["eo_trigger_note"]
    assert result["eo_withheld_reason"] == found[EO_DET]["reason"]


@pytest.mark.parametrize("reduction,met", [(1_500, False), (2_000, False), (2_001, True), (3_000, True)])
def test_api_supported_eo_clause_has_a_known_trigger(scenario, reduction, met) -> None:  # noqa: F811
    result, _found = scenario(BASE, proposed_reduction_units=reduction)
    assert result["eo_trigger_met"] is met


# --- (c) "Excess and Obsolete" must have the reviewed definition ----------------------


def assert_definition_hold(result, quote: str | None) -> None:
    assert result.allowed_reduction_units == "2000"
    for field in (*EO_NUMBERS, *SM_NUMBERS):
        assert getattr(result, field) is None, field
    assert result.eo_trigger_met is None
    for name in (EO_DET, SM_DET):
        item = entry(result, name)
        assert item.outcome == "withheld" and item.reason_code == "UNRESOLVED_REFERENCE", (name, item)
        assert "definition" in item.reason
        assert item.evidence
        assert quote is None or any(quote in e.quote for e in item.evidence)


def test_missing_eo_definition_withholds_both_inventory_lines() -> None:
    assert_definition_hold(run(edit((DEFINED + "\n\n", ""))), None)


@pytest.mark.parametrize("new", [
    '1.4 "Excess and Obsolete" or "E&O" means inventory unused for twelve (12) months.',
    '1.4 "Excess and Obsolete" or "E&O" has the meaning given in Schedule D.',
    DEFINED[:-1] + ", excluding standard materials.",
    DEFINED + "\n\n1.5 \"E&O\" means inventory that Manufacturer has scrapped.",
    DEFINED + "\n\n1.5 Inventory is Excess and Obsolete only after one year.",
], ids=["other", "elsewhere", "exclusion", "competing", "restricted"])
def test_unsupported_eo_definition_withholds_both_inventory_lines(new) -> None:
    assert_definition_hold(run(edit((DEFINED, new))), new.split("\n\n")[-1])


def test_replaced_eo_definition_is_read_as_amended() -> None:
    assert_values_kept(run(BASE, amend(replace_section("1.4", DEFINED))))
    changed = '1.4 "Excess and Obsolete" or "E&O" means inventory unused for twelve (12) months.'
    assert_definition_hold(run(BASE, amend(replace_section("1.4", changed))), changed)


def test_supported_eo_definition_is_cited() -> None:
    result = run()
    for name in (EO_DET, SM_DET):
        assert DEFINED in [e.quote for e in entry(result, name).evidence if e.use == "context"]


# --- (d) Price holds carry a code and a citation --------------------------------------

UNPRICED = "2.1 Unit Prices. Prices for product NW-100 are listed in a quotation."


@pytest.mark.parametrize("clause,code", [
    (UNPRICED, "UNSUPPORTED_SHAPE"),
    (PRICE.replace("USD 12.40", "EUR 12.40"), "UNSUPPORTED_SHAPE"),
    (PRICE.replace("per unit", "per thousand"), "UNSUPPORTED_SHAPE"),
    (PRICE + "\n\n2.5 Unit Prices. The unit price for product NW-100 is USD 13.00 per unit.", "AMBIGUOUS_SHAPE"),
], ids=["no-price", "currency", "per-thousand", "two-prices"])
def test_price_hold_has_a_code_and_a_citation(clause, code) -> None:
    text = edit((PRICE, clause))
    result = run(text)
    assert result.contract_unit_price is None and result.finished_goods_value is None and result.combined_eo_value is None
    item = entry(result, PRICE_DET)
    assert item.outcome == "withheld" and item.value is None
    assert item.reason_code == code and item.reason == result.price_withheld_reason
    assert item.evidence
    for evidence in item.evidence:
        assert text[evidence.start : evidence.end] == evidence.quote
    if code == "AMBIGUOUS_SHAPE":
        assert len(item.evidence) == 2


def test_unapplied_price_amendment_hold_cites_the_instruction() -> None:
    instruction = 'A. Section 2.1 is amended by substituting "USD 11.00" for "words that are not there" in the unit price.'
    amendment = amend(instruction)
    result = run(BASE, amendment)
    item = entry(result, PRICE_DET)
    assert item.reason_code == "AMENDMENT_NOT_APPLIED"
    assert [amendment[e.start : e.end] for e in item.evidence] == [instruction]
    assert result.finished_goods_value is None


def test_supported_price_is_not_reported_as_a_registry_determination() -> None:
    assert PRICE_DET not in {item.determination for item in run().clause_determinations}


# --- (e) Repeated text: exact offsets, or the hold says why not -----------------------


def test_repeated_price_and_ncnr_text_is_cited_where_it_operates() -> None:
    ncnr = next(line for line in BASE.split("\n") if line.startswith("3.2 "))
    # Each section is replaced twice with the same words. The later copy is the one that operates.
    amendment = amend(*(replace_section(number, body) for number, body in (("2.1", PRICE), ("3.2", ncnr)) * 2))
    result = run(BASE, amendment)
    for citation in (result.price_citation, result.ncnr_purchase_citation):
        assert citation is not None and citation.document_id == "doc-amendment-1"
        assert citation.start == amendment.rindex(citation.quote)
        assert citation.location_note is None


def test_repeated_price_text_in_the_base_gets_the_section_it_came_from() -> None:
    text = BASE.replace("1. Definitions", f"Summary of terms:\n\n{PRICE[4:]}\n\n1. Definitions")
    result = run(text)
    assert result.price_citation is not None
    assert result.price_citation.start is not None
    assert result.price_citation.start >= text.index("2.1 Unit Prices")


def test_price_that_cannot_be_located_is_held_with_every_occurrence() -> None:
    from contracttwin.forecast_scenario import evaluate_forecast_scenario
    from contracttwin.pipeline import analyze_with_clauses

    analysis, clauses = analyze_with_clauses(request())
    for fact in analysis.facts:
        if "unit_price" in fact.attributes:
            fact.citations[0].section = None
            fact.section = None
            quote = fact.citations[0].quote
    text = BASE + "\n" + quote + "\n"
    result = evaluate_forecast_scenario(
        analysis, clauses=clauses, document_texts=[text], product="NW-100", forecast_units=10_000,
        proposed_reduction_units=3_000, timing="outside_firm_period", finished_goods_units=400,
    )
    item = entry(result, PRICE_DET)
    assert item.reason_code == "AMBIGUOUS_CITATION"
    assert result.contract_unit_price is None and result.finished_goods_value is None
    assert [e.start for e in item.evidence] == [text.index(quote), text.rindex(quote)]


def test_repeated_unapplied_instruction_cites_each_place() -> None:
    line = "Customer liability for standard materials is waived."
    amendment = amend(f"A. {line}", f"A. {line}")
    evidence = entry(run(BASE, amendment), SM_DET).evidence
    assert evidence
    for item in evidence:
        assert item.start is not None or item.location_note
        assert item.start is None or amendment[item.start : item.end] == item.quote


def test_every_citation_has_an_offset_or_says_why_not() -> None:
    repeated = f"4.2 Standard Materials.\n\n{SM[4:]}"
    texts = [
        (BASE, []),
        (BASE, [amend(replace_section("4.2", SM), "B. Customer liability for standard materials is waived."),]),
        (BASE, [amend(replace_section("4.2", SM) + "\n\nThis liability is waived.\n\nThis liability is waived.")]),
        (edit((SM, repeated)), []),
        (edit((FLEX, FLEX + "\n\nLapse.\n\nLapse."), (EO, EO + "\n\nLapse.")), []),
    ]
    for text, amendments in texts:
        result = run(text, *amendments)
        found = [e for item in result.clause_determinations for e in item.evidence]
        found += [value for name, value in result if name.endswith("_citation") and value is not None]
        sources = [text, *amendments]
        for item in found:
            if item.start is None:
                assert item.location_note, item
            else:
                assert item.location_note is None
                assert any(source[item.start : item.end] == item.quote for source in sources)


def test_reliance_and_approval_stay_false() -> None:
    result = run_forecast_scenario(
        request(with_clause(CAP)), product="NW-100", forecast_units=10_000, proposed_reduction_units=3_000,
        timing="outside_firm_period",
    )
    assert result.reliance_record is False and result.approval is False
