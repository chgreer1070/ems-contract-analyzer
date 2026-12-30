"""Reliance blockers found in review of the closed clause registry (issue #55).

(a) liability limits, (b) reduction denominator, (c) source spans, (d) amendment reason
codes, (f) hold propagation. The cockpit half, (e), is checked in
commercial-legal-cockpit/scripts/matter-forecast-scenario-check.mjs. Synthetic text only.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from contracttwin.api import app

from .conftest import API_HEADERS
from .test_clause_registry import (
    BASE, DEFINITION, END, EO, EO_DET, EO_NUMBERS, FIRM, FIRM_DET, FLEX, FLEX_DET, HEADER, SCENARIO_NUMBERS, SM, SM_DET,
    SM_NUMBERS, edit, entry, run,
)


def with_clause(*clauses: str, text: str = BASE) -> str:
    return text.rstrip("\n") + "".join(f"\n\n{clause}" for clause in clauses) + "\n"


def amend(*parts: str) -> str:
    return HEADER + "\n\n".join((*parts, END))


def replace_section(number: str, body: str) -> str:
    return f"A. Section {number} of the Agreement is deleted and replaced in its entirety with the following:\n\n{body}"


def assert_inventory_held(result, code: str, quote: str, sources: list[str]) -> None:
    """The scenario units and revenue stand; every inventory dollar is null and the cap is cited."""

    assert result.determination == "supported"
    assert result.allowed_reduction_units == "2000"
    assert result.forecast_revenue_removed == "USD 37,200.00"
    for field in (*EO_NUMBERS, *SM_NUMBERS):
        assert getattr(result, field) is None, field
    assert result.eo_withheld_reason and result.standard_materials_withheld_reason
    for name in (EO_DET, SM_DET):
        item = entry(result, name)
        assert item.outcome == "withheld" and item.value is None
        assert item.reason_code == code, (name, item.reason_code, item.reason)
        cited = [e for e in item.evidence if quote in e.quote]
        assert cited, item.evidence
        for evidence in cited:
            assert any(text[evidence.start : evidence.end] == evidence.quote for text in sources)


def assert_values_kept(result) -> None:
    assert result.combined_eo_value == "USD 9,460.00", result.eo_withheld_reason
    assert result.standard_materials_value == "USD 3,000.00", result.standard_materials_withheld_reason


# --- (a) Liability limits -------------------------------------------------------------

CAP = "9.1 Limitation of Liability. Customer's aggregate liability under this Agreement shall not exceed USD 10,000.00."
SUPPLIER_CAP = (
    "9.1 Limitation of Liability. Manufacturer's aggregate liability under this Agreement shall not exceed USD 10,000.00."
)


@pytest.mark.parametrize("clause", [
    CAP,
    "9.1 Limitation of Liability. Neither party's total liability shall exceed USD 10,000.00.",
    "9.1 Limitation of Liability. In no event shall either party be liable for more than USD 10,000.00.",
    "9.1 Limits. The liability of each party is limited to the amounts paid in the preceding year.",
    "9.1 Liability Cap. USD 10,000.00 in the aggregate for each party.",
    "9.1 Remedies. Customer's total obligation under this Agreement is capped at USD 10,000.00.",
    "9.1 Remedies. The maximum amount payable by Customer under this Agreement is USD 10,000.00.",
    "9.1 Remedies. Customer shall not be required to pay more than USD 10,000.00 in any year.",
    "9.1 Remedies. Manufacturer releases Customer from all liability above USD 10,000.00.",
    "9.1 Remedies. Manufacturer shall not recover damages in excess of USD 10,000.00.",
    "9.1 Remedies. Customer has no liability after termination.",
    "9.1 Remedies. Neither party shall be liable for indirect or consequential damages.",
    "9.1 Remedies. Customer's liability ends sixty (60) days after delivery.",
    "9.1 Remedies. Manufacturer waives all claims against Customer.",
    "9.1 Remedies. Customer shall have no further obligation to Manufacturer after termination.",
    "9.1 Remedies. The amounts due from Customer shall not exceed USD 10,000.00.",
    "9.1 Remedies. Customer shall pay no more than USD 10,000.00 in any year.",
    "4.3 Inventory. Manufacturer shall bear all inventory costs above USD 10,000.00.",
    # An unrelated limit does not shelter what follows it.
    SUPPLIER_CAP + " Customer's liability is subject to the same cap.",
    SUPPLIER_CAP + " The same limit applies to Customer.",
    "9.1 Tooling. Customer liability for tooling and inventory shall not exceed USD 10,000.00.",
    "9.1 Limitation of Liability. The aggregate liability of Customer\nshall not\nexceed USD 10,000.00.",
], ids=["customer", "neither-party", "either-party", "each-party", "heading-only-words", "obligation", "payable",
        "required-to-pay", "release", "recovery", "no-liability", "consequential", "ends", "claims-waived", "no-obligation", "amounts-due", "pay-no-more", "supplier-bears",
        "supplier-then-customer",
        "supplier-then-same-limit", "tooling-and-inventory", "wrapped"])
def test_liability_limit_withholds_every_inventory_dollar_with_its_citation(clause) -> None:
    text = with_clause(clause)
    assert_inventory_held(run(text), "LIABILITY_LIMIT", clause, [text])


@pytest.mark.parametrize("clause", [
    SUPPLIER_CAP,
    "9.1 Limitation of Liability. In no event shall Manufacturer's liability exceed USD 10,000.00.",
    "9.1 Limitation of Liability. Manufacturer shall not be liable for any indirect or consequential damages.",
    "9.1 Tooling. Customer's liability for tooling shall not exceed USD 10,000.00.",
    "9.1 Tooling. Customer liability for tooling is waived.",
    "9.1 Freight. Customer's aggregate liability for freight is limited to USD 500.00.",
    "9. Limitation of Liability\n\n" + SUPPLIER_CAP,
    '9.1 History. For reference only, an earlier draft read "Customer\'s aggregate liability shall not exceed USD 10,000.00."',
    "9.1 Audit. Manufacturer may audit up to two (2) facilities in each calendar year.",
    "9.1 Renewal. Neither party is obligated to renew this Agreement.",
    "9.1 Tooling. Liability for tooling is subject to prior written approval.",
    "9.1 Insurance. Each party shall maintain commercial general liability insurance.",
], ids=["supplier", "supplier-no-event", "supplier-consequential", "tooling-cap", "tooling-waiver", "freight", "heading",
        "quoted", "no-liability-term", "renewal", "tooling-approval", "liability-without-limit"])
def test_unrelated_or_nonoperative_limit_keeps_values(clause) -> None:
    assert_values_kept(run(with_clause(clause)))


def test_quoted_lead_in_does_not_shelter_an_operative_limit() -> None:
    clause = '9.1 History. For reference only, an earlier draft read "no cap." Customer\'s liability shall not exceed USD 10,000.00.'
    text = with_clause(clause)
    assert_inventory_held(run(text), "LIABILITY_LIMIT", clause, [text])


def test_superseded_limit_does_not_withhold_and_its_replacement_can() -> None:
    capped, uncapped = with_clause(CAP), with_clause(SUPPLIER_CAP)
    assert_values_kept(run(capped, amend(replace_section("9.1", SUPPLIER_CAP))))
    amendment = amend(replace_section("9.1", CAP))
    assert_inventory_held(run(uncapped, amendment), "LIABILITY_LIMIT", CAP, [uncapped, amendment])


def test_limit_created_by_a_word_change_withholds() -> None:
    text = with_clause(SUPPLIER_CAP)
    amendment = amend('A. Section 9.1 is amended by substituting "Each party\'s" for "Manufacturer\'s".')
    assert_inventory_held(run(text, amendment), "LIABILITY_LIMIT", "Each party's", [text, amendment])


@pytest.mark.parametrize("instruction", [
    "A. Customer's aggregate liability under the Agreement shall not exceed USD 10,000.00.",
    'A. Section 9.1 is amended by adding "Customer\'s liability shall not exceed USD 10,000.00."',
    'A. Section 9.1 is amended by adding "and Customer\'s" after "Manufacturer\'s".',
], ids=["free-text", "added-sentence", "changes-the-cap-section"])
def test_unapplied_amendment_limit_withholds(instruction) -> None:
    text, amendment = with_clause(SUPPLIER_CAP), amend(instruction)
    assert_inventory_held(run(text, amendment), "AMENDMENT_NOT_APPLIED", instruction, [text, amendment])


def test_limit_inside_one_inventory_clause_withholds_only_that_line() -> None:
    result = run(edit((SM, SM[:-1] + ", up to USD 5,000.00 in the aggregate.")))
    assert result.combined_eo_value == "USD 9,460.00" and result.standard_materials_value is None
    result = run(edit((EO, EO[:-1] + ", up to USD 5,000.00.")))
    assert result.combined_eo_value is None and result.standard_materials_value == "USD 3,000.00"


@pytest.mark.parametrize("tail,held", [
    ("B. Such liability is waived.", False),
    ("B. Customer liability is waived.", True),
    ("B. Customer's total liability shall not exceed USD 10,000.00.", True),
], ids=["such", "unscoped", "total"])
def test_limit_stored_beside_the_materials_section_reaches_other_inventory_unless_confined(tail, held) -> None:
    result = run(BASE, amend(replace_section("4.2", SM), tail))
    assert result.standard_materials_value is None
    assert (result.combined_eo_value is None) is held


def test_general_limit_inside_the_materials_clause_reaches_other_inventory() -> None:
    result = run(edit((SM, SM + " Customer's total liability shall not exceed USD 10,000.00.")))
    assert result.combined_eo_value is None and result.standard_materials_value is None
    result = run(edit((EO, EO + " Customer's total liability shall not exceed USD 10,000.00.")))
    assert result.combined_eo_value is None and result.standard_materials_value is None


def test_general_limit_that_names_one_category_still_reaches_the_other() -> None:
    clause = (
        "9.1 Limitation of Liability. Customer's aggregate liability, including liability for standard materials, "
        "shall not exceed USD 10,000.00."
    )
    result = run(with_clause(clause))
    assert result.combined_eo_value is None and result.standard_materials_value is None
    assert entry(result, EO_DET).reason_code == "LIABILITY_LIMIT"


def test_satisfied_conditions_keep_their_value_beside_an_unrelated_limit() -> None:
    text = with_clause(SUPPLIER_CAP)
    assert_values_kept(run(text, purchase_to_demand_days=60))
    assert run(text, purchase_to_demand_days=61).standard_materials_value is None


# --- (b) The reduction percentage's denominator ---------------------------------------

EXPLICIT = FLEX.replace("(20%) without", "(20%) of the then-current rolling forecast without")


@pytest.mark.parametrize("clause", [
    '8.1 "Forecast" means Customer\'s annual forecast for the calendar year.',
    '8.1 "Forecast" means the forecast in effect for the previous quarter.',
    "8.1 Planning. For purposes of this Agreement, the forecast means the forecast delivered at signing.",
], ids=["annual", "previous-quarter", "at-signing"])
@pytest.mark.parametrize("grant", [FLEX, EXPLICIT], ids=["object", "stated"])
def test_forecast_defined_as_something_else_is_a_baseline_mismatch(clause, grant) -> None:
    text = with_clause(clause, text=edit((FLEX, grant)))
    result = run(text)
    assert_scenario_null(result)
    item = entry(result, FLEX_DET)
    assert item.reason_code == "BASELINE_MISMATCH"
    assert {grant, clause} <= {e.quote for e in item.evidence}


@pytest.mark.parametrize("clause", [
    "8.1 Planning. Customer shall provide a quarterly forecast to Manufacturer.",
    "8.1 Planning. Customer shall also deliver its prior-year forecast.",
    "8.1 Planning. Customer shall deliver an annual capacity forecast each January.",
], ids=["quarterly", "prior-year", "annual"])
def test_object_only_denominator_needs_one_forecast_but_a_stated_one_does_not(clause) -> None:
    text = with_clause(clause)
    result = run(text)
    assert_scenario_null(result)
    item = entry(result, FLEX_DET)
    assert item.reason_code == "BASELINE_MISMATCH"
    assert {FLEX, clause} <= {e.quote for e in item.evidence}

    assert run(with_clause(clause, text=edit((FLEX, EXPLICIT)))).allowed_reduction_units == "2000"


@pytest.mark.parametrize("clause", [
    '8.1 "Forecast" means the then-current rolling forecast.',
    "8.1 Planning. Customer shall deliver a monthly rolling forecast.",
    "8.1 Planning. Customer shall review the forecast with Manufacturer.",
], ids=["same-definition", "rolling", "plain"])
def test_the_same_rolling_forecast_keeps_the_object_denominator(clause) -> None:
    assert run(with_clause(clause)).allowed_reduction_units == "2000"


@pytest.mark.parametrize("clause", [
    FLEX.replace("the forecast outside", "the forecast for the previous quarter outside"),
    FLEX.replace("(20%) without", "(20%) of the quarterly forecast without"),
    FLEX.replace("(20%) without", "(20%) of the prior year's forecast without"),
], ids=["object-period", "stated-quarterly", "stated-prior-year"])
def test_mixed_period_denominator_is_a_baseline_mismatch(clause) -> None:
    result = run(edit((FLEX, clause)))
    assert_scenario_null(result)
    assert entry(result, FLEX_DET).reason_code == "BASELINE_MISMATCH"


def test_supported_denominator_is_reported_with_its_span() -> None:
    for text, words in ((BASE, "the forecast"), (edit((FLEX, EXPLICIT)), "the then-current rolling forecast")):
        evidence = entry(run(text), FLEX_DET).evidence[0]
        role = next(role for role in evidence.roles if role.role == "baseline")
        assert role.text == words == text[role.start : role.end]


# --- (c) Source spans -----------------------------------------------------------------


def documents(*texts: str) -> dict[str, str]:
    return {"doc-base": texts[0], **{f"doc-amendment-{i}": text for i, text in enumerate(texts[1:], start=1)}}


def assert_spans(result, sources: dict[str, str]) -> None:
    for item in result.clause_determinations:
        for evidence in item.evidence:
            assert evidence.start is not None, evidence
            assert sources[evidence.document_id][evidence.start : evidence.end] == evidence.quote
            for role in evidence.roles:
                assert role.spans, role
                assert "".join(span.text for span in role.spans) == role.text
                for span in role.spans:
                    assert sources[span.document_id][span.start : span.end] == span.text
                if role.start is not None:
                    assert sources[evidence.document_id][role.start : role.end] == role.text


@pytest.mark.parametrize("instruction", [
    'A. Section 3.3 is amended by substituting "ten percent (10%)" for "twenty percent (20%)".',
    'A. Section 3.3 is amended by deleting "twenty percent (20%)" and inserting "ten percent (10%)" in its place.',
    "A. Section 3.3 is amended by substituting ten percent (10%) for twenty percent (20%).",
], ids=["substitute", "delete-insert", "plain"])
def test_word_changed_clause_cites_exact_words_in_each_document(instruction) -> None:
    amendment = amend(instruction)
    result = run(BASE, amendment)
    assert result.flexibility_percent == "10"
    sources = documents(BASE, amendment)
    assert_spans(result, sources)
    roles = {role.role: role for role in entry(result, FLEX_DET).evidence[0].roles}
    (percent,), (baseline,) = roles["percent"].spans, roles["baseline"].spans
    assert (percent.document_id, percent.text, percent.start) == (
        "doc-amendment-1", "10", amendment.index("10%"))
    assert (baseline.document_id, baseline.text, baseline.start) == (
        "doc-base", "the forecast", BASE.index(FLEX) + FLEX.index("the forecast"))


def test_role_that_straddles_a_word_change_lists_every_piece() -> None:
    text = edit((FLEX, FLEX.replace("twenty percent (20%)", "twenty percent (20%) of the submitted forecast")))
    amendment = amend('A. Section 3.3 is amended by substituting "current" for "submitted".')
    result = run(text, amendment)
    assert result.allowed_reduction_units == "2000"
    assert_spans(result, documents(text, amendment))
    role = next(r for r in entry(result, FLEX_DET).evidence[0].roles if r.role == "baseline")
    assert [(s.document_id, s.text) for s in role.spans] == [
        ("doc-base", "the "), ("doc-amendment-1", "current"), ("doc-base", " forecast")]
    assert role.start is None and role.end is None


def test_second_word_change_keeps_every_offset() -> None:
    first = amend('A. Section 3.3 is amended by substituting "ten percent (10%)" for "twenty percent (20%)".')
    second = first.replace("No. 3", "No. 4").replace("May 1, 2025", "June 1, 2025").replace(
        '"ten percent (10%)" for "twenty percent (20%)"', '"thirty" for "ten"')
    third = second.replace("No. 4", "No. 5").replace("June 1", "July 1").replace('"thirty" for "ten"', '"30%" for "10%"')
    result = run(BASE, first, second, third)
    assert result.flexibility_percent == "30"
    assert_spans(result, documents(BASE, first, second, third))


def test_repeated_text_is_cited_where_the_operative_clause_sits() -> None:
    """The same words earlier in the document are not the source."""

    amendment = amend(replace_section("4.2", SM), replace_section("4.2", SM).replace("A. ", "B. ", 1))
    result = run(BASE, amendment)
    evidence = next(e for e in entry(result, SM_DET).evidence if e.use == "controlling")
    assert evidence.start == amendment.rindex(SM)


def test_result_citations_carry_offsets() -> None:
    amendment = amend('A. Section 3.3 is amended by substituting "ten percent (10%)" for "twenty percent (20%)".')
    sources = documents(BASE, amendment)
    result = run(BASE, amendment)
    cited = [value for name, value in result if name.endswith("_citation") and value is not None]
    assert len(cited) == 6
    for citation in cited:
        assert citation.start is not None, citation
        assert sources[citation.document_id][citation.start : citation.end] == citation.quote


# --- (d) Amendments that were not applied have their own reason code ------------------


@pytest.mark.parametrize("instruction,name", [
    ("A. The Firm Period is extended to one hundred twenty (120) days.", FIRM_DET),
    ('A. Section 3.1 is amended by substituting "x" for "words that are not there".', FIRM_DET),
    ('A. Section 3.3 is amended by substituting "x" for "words that are not there".', FLEX_DET),
    ("A. Customer may no longer reduce the forecast.", FLEX_DET),
    ('A. Section 4.1 is amended by substituting "x" for "words that are not there".', EO_DET),
    ('A. Section 4.2 is amended by substituting "x" for "words that are not there".', SM_DET),
    ("A. Customer liability for standard materials is waived.", SM_DET),
    (replace_section("4.2", SM) + "\n\nB. Customer liability for standard materials is waived.", SM_DET),
])
def test_unapplied_amendment_has_a_distinct_code(instruction, name) -> None:
    amendment = amend(instruction)
    item = entry(run(BASE, amendment), name)
    assert item.outcome == "withheld"
    assert item.reason_code == "AMENDMENT_NOT_APPLIED"
    assert item.evidence
    assert all(amendment[e.start : e.end] == e.quote for e in item.evidence if e.document_id == "doc-amendment-1")


def test_unsupported_base_wording_keeps_the_shape_code() -> None:
    result = run(edit((FLEX, FLEX + " This right may lapse.")), amend("A. Section 2.2 is unchanged."))
    assert entry(result, FLEX_DET).reason_code == "UNSUPPORTED_SHAPE"


# --- (f) A hold reaches everything that depends on it, through the API ----------------


def assert_scenario_null(result) -> None:
    assert result.determination == "cannot_be_determined"
    for field in (*SCENARIO_NUMBERS, *EO_NUMBERS, *SM_NUMBERS):
        assert getattr(result, field) is None, field


@pytest.fixture
def scenario():
    client = TestClient(app, headers=API_HEADERS)

    def post(text: str, *amendments: str, **overrides):
        body = {
            "base": {"name": "Harborline MSA", "role": "base", "text": text},
            "amendments": [
                {"name": f"Amendment {i}", "role": "amendment", "text": item} for i, item in enumerate(amendments, start=1)
            ],
            "product": "NW-100", "forecast_units": 10_000, "proposed_reduction_units": 3_000,
            "timing": "outside_firm_period", "unique_materials_actual_cost_usd": "4500.00", "finished_goods_units": 400,
            "standard_materials_actual_cost_usd": "3000.00", "purchase_to_demand_days": 45, **overrides,
        }
        response = client.post("/v1/forecast-scenarios", json=body)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["reliance_record"] is False and result["approval"] is False
        return result, {item["determination"]: item for item in result["clause_determinations"]}

    return post


PRICE = "2.1 Unit Prices. The unit price for product NW-100 is USD 12.40 per unit."


@pytest.mark.parametrize("old,new,root", [
    (FIRM, FIRM + " Customer may elect a shorter period.", FIRM_DET),
    (DEFINITION, DEFINITION.replace("ninety (90)", "sixty (60)"), FIRM_DET),
    (FLEX, FLEX + " This right may lapse.", FLEX_DET),
    (FLEX, FLEX.replace("reduce the forecast", "reduce its open orders"), FLEX_DET),
], ids=["firm-shape", "firm-conflict", "flex-shape", "flex-baseline"])
def test_api_firm_or_flexibility_hold_nulls_every_figure(scenario, old, new, root) -> None:
    result, found = scenario(edit((old, new)))
    assert result["determination"] == "cannot_be_determined"
    for field in (*SCENARIO_NUMBERS, *EO_NUMBERS, *SM_NUMBERS):
        assert result[field] is None, field
    assert found[root]["outcome"] == "withheld" and found[root]["evidence"]
    for name in (EO_DET, SM_DET):
        assert found[name]["outcome"] == "withheld" and found[name]["value"] is None
        assert root in found[name]["blocked_by"]
        assert found[name]["reason_code"] == found[root]["reason_code"]


def test_api_liability_limit_nulls_inventory_dollars_and_keeps_units(scenario) -> None:
    result, found = scenario(with_clause(CAP))
    for field in (*EO_NUMBERS, *SM_NUMBERS):
        assert result[field] is None, field
    assert result["forecast_revenue_removed"] == "USD 37,200.00"
    for name in (EO_DET, SM_DET):
        assert found[name]["reason_code"] == "LIABILITY_LIMIT"
        assert [e["quote"] for e in found[name]["evidence"]] == [CAP]


def test_api_price_hold_nulls_finished_goods_and_the_combined_total(scenario) -> None:
    result, _found = scenario(edit((PRICE, "2.1 Unit Prices. Prices for product NW-100 are listed in a quotation.")))
    for field in ("contract_unit_price", "forecast_revenue_removed", "revenue_beyond_flexibility",
                  "finished_goods_value", "combined_eo_value"):
        assert result[field] is None, field
    assert result["price_withheld_reason"] and result["eo_withheld_reason"]
    assert result["unique_materials_value"] == "USD 4,500.00"


def test_api_unapplied_amendment_hold_reaches_dependents(scenario) -> None:
    result, found = scenario(BASE, amend("A. Customer may no longer reduce the forecast."))
    assert result["allowed_reduction_units"] is None
    assert found[EO_DET]["blocked_by"] == [FLEX_DET]
    assert {found[name]["reason_code"] for name in (FLEX_DET, EO_DET, SM_DET)} == {"AMENDMENT_NOT_APPLIED"}


def test_api_control_keeps_every_value(scenario) -> None:
    result, found = scenario(with_clause(SUPPLIER_CAP))
    assert result["combined_eo_value"] == "USD 9,460.00" and result["standard_materials_value"] == "USD 3,000.00"
    assert {item["outcome"] for item in found.values()} == {"supported"}
