"""Issue #55: closed registry of supported clause shapes, withheld by default.

Synthetic Harborline text only. Every hold must be null (never zero), carry a stable
reason code, and cite the clause behind it whenever there is one.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from contracttwin.forecast_scenario import run_forecast_scenario
from contracttwin.pipeline import AnalysisRequest, analyze, analyze_with_clauses

from .conftest import FIXTURES, read_fixture

BASE = read_fixture("harborline_msa.txt")
AMENDMENT_1 = read_fixture("harborline_amendment_1.txt")
DEFINITION = '1.2 "Firm Period" means the first ninety (90) days of the then-current rolling forecast.'
FIRM = (
    "3.1 Firm Period. The first ninety (90) days of each rolling forecast are non-cancellable and "
    "non-returnable (NCNR)."
)
FLEX = (
    "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
    "without creating NCNR liability."
)
EO = (
    "4.1 E&O Liability. Customer shall be liable for Excess and Obsolete unique materials at Manufacturer's "
    "actual cost and for finished goods at the contract price when the Excess and Obsolete inventory results "
    "from a forecast reduction outside the flexibility in Section 3.3."
)
SM = (
    "4.2 Standard Materials. Customer shall be liable for Excess and Obsolete standard materials only when "
    "those materials were purchased within sixty (60) days of the forecast demand date."
)
DEADLINE = (
    "3.1 NCNR Purchase Deadline. Customer shall purchase all NCNR materials within forty-five (45) days of "
    "cancellation."
)
HEADER = (
    'This Amendment No. 3 is entered into as of May 1, 2025 (the "Amendment Effective Date"), '
    "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
)
END = "E. Except as amended above, the Agreement remains in full force."

FIRM_DET = "firm_period_duration"
FLEX_DET = "forecast_reduction_flexibility"
EO_DET = "eo_inventory_valuation"
SM_DET = "standard_materials_window"
ALL_DETS = [FIRM_DET, FLEX_DET, EO_DET, SM_DET]

SCENARIO_NUMBERS = (
    "status", "firm_period_days", "flexibility_percent", "allowed_reduction_units",
    "reduction_within_flexibility", "reduction_beyond_flexibility", "remaining_forecast_units",
    "contract_unit_price", "forecast_revenue_removed", "revenue_beyond_flexibility",
)
EO_NUMBERS = ("unique_materials_value", "finished_goods_value", "combined_eo_value")
SM_NUMBERS = ("standard_materials_status", "standard_materials_window_days", "standard_materials_value")


def edit(*pairs: tuple[str, str], text: str = BASE) -> str:
    for old, new in pairs:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def request(text: str = BASE, *amendments: str) -> AnalysisRequest:
    return AnalysisRequest(
        base_name="Harborline MSA",
        base_text=text,
        amendments=[(f"Amendment {index}", body, None) for index, body in enumerate(amendments, start=1)],
    )


def run(text: str = BASE, *amendments: str, **overrides):
    inputs = dict(
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
        standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=45,
    )
    inputs.update(overrides)
    result = run_forecast_scenario(request(text, *amendments), **inputs)
    assert result.reliance_record is False
    assert result.approval is False
    return result


def entry(result, name: str):
    return next(item for item in result.clause_determinations if item.determination == name)


def entry_outcome(result: dict, name: str) -> str:
    return next(item["outcome"] for item in result["clause_determinations"] if item["determination"] == name)


def assert_cited(result, name: str, code: str, quote: str | None, sources: list[str]):
    """The hold is labelled, versioned, and cites verbatim text at the stated offsets."""

    from contracttwin.clause_registry import REGISTRY_VERSION

    item = entry(result, name)
    assert item.outcome == "withheld"
    assert item.value is None
    assert item.reason_code == code, item.reason
    assert item.reason
    assert result.registry_version == REGISTRY_VERSION
    for evidence in item.evidence:
        assert evidence.document_sha256
        assert any(evidence.quote in source for source in sources)
        if evidence.start is not None:
            assert any(source[evidence.start : evidence.end] == evidence.quote for source in sources)
    if quote is not None:
        assert any(quote in evidence.quote for evidence in item.evidence), item.evidence
        assert all(evidence.start is not None for evidence in item.evidence)


def assert_scenario_held(result, name: str, code: str, quote: str | None, sources: list[str]):
    assert result.determination == "cannot_be_determined"
    for field in (*SCENARIO_NUMBERS, *EO_NUMBERS, *SM_NUMBERS):
        assert getattr(result, field) is None, field
    assert result.reason
    assert_cited(result, name, code, quote, sources)
    # The hold reaches everything that depends on it.
    for dependent in (EO_DET, SM_DET):
        item = entry(result, dependent)
        assert item.outcome == "withheld" and item.value is None
        assert name in item.blocked_by
        assert item.reason_code


# --- Reviewed positives are unchanged -------------------------------------------------


def test_reviewed_positive_outputs_match_the_pre_registry_snapshot() -> None:
    """Outputs captured on main at 2e6dfd0, before the registry replaced the guards."""

    cases = json.loads((FIXTURES / "issue55_reviewed_positives.json").read_text(encoding="utf-8"))
    assert len(cases) >= 20
    for case in cases:
        result = run_forecast_scenario(
            AnalysisRequest(
                base_name=case["base_name"],
                base_text=edit(*case["edits"]) + case["append"],
                amendments=[tuple(item) for item in case["amendments"]],
            ),
            **case["inputs"],
        ).model_dump()
        # Citations gained offsets after the snapshot. Their words must not change.
        for value in result.values():
            if isinstance(value, dict) and "quote" in value:
                assert value.pop("start") is not None and value.pop("end") is not None, value
                assert value.pop("location_note") is None, value
        expected = dict(case["output"])
        # Four reviewed differences, each narrower than before. Nothing else may change.
        if expected["standard_materials_withheld_reason"]:
            # 1. A line that was already withheld may be worded differently and now cites its clause.
            assert result["standard_materials_withheld_reason"] and result["standard_materials_citation"]
            for field in ("standard_materials_withheld_reason", "standard_materials_citation"):
                expected[field] = result[field]
        elif case["test"].startswith("test_unrelated_or_nonoperative_waiver_beside_replacement"):
            # 2. The window citation no longer includes the separate lettered clause stored after it.
            quote = expected["standard_materials_citation"]["quote"]
            clause, separate = quote.split("\n\nB. ")
            assert separate
            expected["standard_materials_citation"] = {**expected["standard_materials_citation"], "quote": clause}
            if "[unique-materials]" in case["test"]:
                # 3. A waiver of unique-materials liability used to leave Section 4.1 valued.
                assert expected["eo_trigger_met"] is True and result["eo_withheld_reason"]
                expected.update(eo_citation=None, eo_withheld_reason=result["eo_withheld_reason"])
        if result["determination"] == "supported" and entry_outcome(result, EO_DET) == "withheld":
            # 4. A withheld E&O clause used to report its trigger as not met. It is unknown.
            assert result["eo_trigger_met"] is None and result["eo_trigger_note"]
            assert expected["combined_eo_value"] is None or "[unique-materials]" in case["test"]
            expected.update(eo_trigger_met=None, eo_trigger_note=result["eo_trigger_note"])
        assert {key: result[key] for key in expected} == expected, case["test"]


# --- Each registered shape: positive, value, spans ------------------------------------

DEF_NW100 = '1.2 "Firm Period" means, for product NW-100, the first ninety (90) days of the then-current rolling forecast.'
FIRM_NW100 = "3.1 Firm Period. For product NW-100, the first ninety (90) days of each rolling forecast are non-cancellable and non-returnable (NCNR)."
SHAPE_CASES = [
    ("FRM-DEF-01", FIRM_DET, "90", []),
    ("FRM-OP-01", FIRM_DET, "90", []),
    ("FRM-DEF-02", FIRM_DET, "90", [(DEFINITION, DEF_NW100)]),
    ("FRM-OP-02", FIRM_DET, "90", [(FIRM, FIRM_NW100)]),
    ("FLX-RED-01", FLEX_DET, "20", []),
    ("FLX-RED-02", FLEX_DET, "20", [("(20%) without", "(20%) of the then-current rolling forecast without")]),
    ("FLX-RED-03", FLEX_DET, "20", [("reduce the forecast outside", "reduce the forecast for product NW-100 outside")]),
    ("FLX-RED-04", FLEX_DET, "20", [(FLEX, FLEX + " Finished goods are valued based on the contract price.")]),
    ("EOV-LIAB-01", EO_DET, "3.3", []),
    ("EOV-LIAB-02", EO_DET, "3.3", [("4.1 E&O Liability. Customer", "4.1 E&O Liability. For product NW-100, Customer")]),
    ("SMW-WIN-01", SM_DET, "60", []),
]


@pytest.mark.parametrize("shape_id,name,value,edits", SHAPE_CASES, ids=[case[0] for case in SHAPE_CASES])
def test_registered_shape_binds_with_role_spans(shape_id, name, value, edits) -> None:
    text = edit(*edits)
    result = run(text)
    assert result.determination == "supported"
    item = entry(result, name)
    assert item.outcome == "supported" and item.value == value and item.reason_code is None
    evidence = next(e for e in item.evidence if e.shape_id == shape_id)
    assert evidence.shape_version == 1
    assert text[evidence.start : evidence.end] == evidence.quote
    assert evidence.roles
    for role in evidence.roles:
        assert text[role.start : role.end] == role.text


def test_every_registered_shape_is_documented_and_unique() -> None:
    from contracttwin.clause_registry import REGISTRY, REGISTRY_VERSION

    ids = [shape.shape_id for shape in REGISTRY]
    assert len(ids) == len(set(ids))
    document = (FIXTURES.parents[1] / "docs" / "forecast_scenario_allowlist.md").read_text(encoding="utf-8")
    assert REGISTRY_VERSION in document
    for shape in REGISTRY:
        assert f"`{shape.shape_id}` v{shape.version}" in document
        assert shape.fixture
    # Every value-bearing shape has a positive case above.
    assert {s.shape_id for s in REGISTRY if s.role == "controlling"} == {case[0] for case in SHAPE_CASES}


def test_every_context_shape_is_exercised_by_a_reviewed_fixture() -> None:
    from contracttwin.clause_registry import REGISTRY, clauses_from, read_piece

    waivers = [
        "Customer liability for tooling is waived.",
        "Customer liability for Excess and Obsolete unique materials is waived.",
        "Customer liability for tooling is waived. This waiver does not apply to standard materials.",
        "Customer liability for tooling is waived; standard materials are listed in Schedule C.",
        'For reference only, an earlier draft read "Customer liability for standard materials is waived."',
        "The waiver of Customer liability for standard materials in Amendment No. 2 is rescinded.",
    ]
    replace = "A. Section 4.2 of the Agreement is deleted and replaced in its entirety with the following:\n\n" + SM
    annual = (
        "3.4 Annual Flexibility. Customer may reduce the annual forecast by up to forty percent (40%) without "
        "creating NCNR liability."
    )
    requests = [request(BASE), request(BASE, AMENDMENT_1), request(edit((FIRM, DEADLINE), (FLEX, f"{FLEX}\n\n{annual}")))]
    requests += [request(BASE, f"{HEADER}{replace}\n\nB. {waiver}\n\n{END}") for waiver in waivers]
    seen = set()
    for item in requests:
        texts = [item.base_text, *[body for _name, body, _date in item.amendments]]
        for piece in clauses_from(*analyze_with_clauses(item), texts):
            seen.update(match.shape.shape_id for match in read_piece(piece).matches)
    assert {s.shape_id for s in REGISTRY if s.role != "controlling"} <= seen


@pytest.mark.parametrize("text", [
    BASE.replace("Customer may reduce the forecast", "CUSTOMER MAY   reduce\nthe forecast"),
    BASE.replace("3.3 Flexibility. ", "3.3 Flexibility.\n"),
], ids=["case-and-spacing", "heading-line"])
def test_only_whitespace_and_case_are_normalized_and_offsets_are_original(text) -> None:
    result = run(text)
    assert result.allowed_reduction_units == "2000"
    evidence = entry(result, FLEX_DET).evidence[0]
    assert text[evidence.start : evidence.end] == evidence.quote
    percent = next(role for role in evidence.roles if role.role == "percent")
    assert text[percent.start : percent.end] == "20"


@pytest.mark.parametrize("reduction,status", [(2_000, "Within stated flexibility"), (2_001, "Exceeds stated flexibility")])
def test_flexibility_boundary(reduction, status) -> None:
    assert run(proposed_reduction_units=reduction).status == status


@pytest.mark.parametrize("days,value", [(60, "USD 3,000.00"), (61, None)])
def test_standard_materials_boundary(days, value) -> None:
    assert run(purchase_to_demand_days=days).standard_materials_value == value


# --- P2 (a): an NCNR purchase deadline is never the Firm Period -----------------------


def test_ncnr_deadline_alone_is_an_invalid_role_for_the_firm_period() -> None:
    text = edit((DEFINITION + "\n\n", ""), (FIRM, DEADLINE))
    assert_scenario_held(run(text), FIRM_DET, "INVALID_ROLE", DEADLINE, [text])


def test_firm_period_and_ncnr_deadline_keep_distinct_values() -> None:
    text = edit((FIRM, FIRM + "\n\n" + DEADLINE.replace("3.1", "3.4")))
    result = run(text)
    assert result.determination == "supported"
    assert result.firm_period_days == 90
    context = next(e for e in entry(result, FIRM_DET).evidence if e.shape_id == "FRM-DDL-01")
    assert context.use == "context"
    assert next(role for role in context.roles if role.role == "purchase_deadline_days").text == "45"


@pytest.mark.parametrize("clause", [
    # The old guards read each of these as a 90-day Firm Period.
    "3.1 NCNR Purchase. Within the first ninety (90) days after cancellation of each rolling forecast, Customer "
    "shall purchase all NCNR materials.",
    "3.1 NCNR Purchase. For the first ninety (90) days after any forecast is cancelled, Customer shall pay for NCNR "
    "materials.",
], ids=["deadline-after-cancellation", "payment-after-cancellation"])
def test_purchase_deadline_worded_like_a_window_withholds(clause) -> None:
    text = edit((DEFINITION + "\n\n", ""), (FIRM, clause))
    assert_scenario_held(run(text), FIRM_DET, "UNSUPPORTED_SHAPE", clause, [text])


# --- P2 (b): the reduction percentage needs the scenario forecast as its denominator --


@pytest.mark.parametrize("clause", [
    FLEX.replace("(20%) without", "(20%) of the previous quarter's forecast without"),
    FLEX.replace("(20%) without", "(20%) of the annual baseline without"),
    FLEX.replace("(20%) without", "(20%) calculated against the prior forecast without"),
    # The denominator is the object of "reduce". The old guards accepted all of these.
    FLEX.replace("reduce the forecast", "reduce the previous quarter's forecast"),
    FLEX.replace("reduce the forecast", "reduce its open orders"),
    FLEX.replace("reduce the forecast", "reduce quantities"),
], ids=["prior-quarter", "annual", "calculated-against", "prior-quarter-object", "orders", "unknown"])
def test_other_or_unknown_denominator_is_a_baseline_mismatch(clause) -> None:
    text = edit((FLEX, clause))
    assert_scenario_held(run(text), FLEX_DET, "BASELINE_MISMATCH", clause, [text])


# --- Default withhold: qualifiers, negation, residue, units, anchors ------------------

UNSUPPORTED = [
    ("flex-residue", FLEX_DET, FLEX, FLEX + " Manufacturer may revoke this right at any time."),
    ("flex-later-paragraph", FLEX_DET, FLEX, FLEX + "\n\nThis right lapses on December 31, 2025."),
    ("flex-list-item", FLEX_DET, FLEX, FLEX + "\n(a) This right applies once in each calendar year."),
    ("flex-lettered-item", FLEX_DET, FLEX, FLEX + "\n\nB. Such right expired on June 1, 2025."),
    ("flex-qualifier", FLEX_DET, FLEX, FLEX.replace("(20%) without", "(20%) in any calendar year without")),
    ("flex-party-qualifier", FLEX_DET, FLEX, FLEX.replace("Customer may", "Customer and Manufacturer together may")),
    ("flex-exception", FLEX_DET, FLEX, FLEX.replace("liability.", "liability, other than for long-lead materials.")),
    ("flex-digits-only", FLEX_DET, FLEX, FLEX.replace("twenty percent (20%)", "20%")),
    ("firm-negated", FIRM_DET, FIRM, FIRM.replace("are non-cancellable", "are not non-cancellable")),
    ("firm-residue", FIRM_DET, FIRM, FIRM + " Customer may elect a shorter period."),
    ("firm-weeks", FIRM_DET, FIRM, FIRM.replace("days", "weeks")),
    ("firm-business-days", FIRM_DET, FIRM, FIRM.replace("days", "business days")),
    ("firm-no-anchor", FIRM_DET, FIRM, FIRM.replace(" of each rolling forecast", "")),
    ("firm-other-anchor", FIRM_DET, FIRM, FIRM.replace("of each rolling forecast", "after each forecast is issued")),
    ("firm-definition-exception", FIRM_DET, DEFINITION, DEFINITION[:-1] + ", excluding holidays."),
]


@pytest.mark.parametrize("name,old,new", [case[1:] for case in UNSUPPORTED], ids=[case[0] for case in UNSUPPORTED])
def test_unregistered_wording_withholds_the_scenario(name, old, new) -> None:
    text = edit((old, new))
    result = run(text)
    assert_scenario_held(result, name, "UNSUPPORTED_SHAPE", None, [text])
    assert entry(result, name).evidence


@pytest.mark.parametrize("old,new,name", [
    ("Customer may reduce", "Customer may not reduce", FLEX_DET),
    ("Customer may reduce", "Manufacturer may reduce", FLEX_DET),
    ("up to twenty percent (20%)", "up to one thousand (1000) units", FLEX_DET),
    ("twenty percent (20%)", "thirty percent (20%)", FLEX_DET),
    ("twenty percent (20%)", "zero percent (0%)", FLEX_DET),
], ids=["negated", "supplier", "units-not-percent", "words-disagree", "zero"])
def test_wrong_role_withholds_the_scenario(old, new, name) -> None:
    text = edit((old, new))
    assert_scenario_held(run(text), name, "INVALID_ROLE", new, [text])


EO_CASES = [
    ("cap", EO[:-1] + ", up to USD 5,000.00.", "UNSUPPORTED_SHAPE"),
    ("residue", EO + " Customer may offset amounts already paid.", "UNSUPPORTED_SHAPE"),
    ("later-paragraph", EO + "\n\nThis liability ends after one year.", "UNSUPPORTED_SHAPE"),
    ("conditional", EO[:-1] + ", subject to Manufacturer's prior written approval.", "UNSUPPORTED_SHAPE"),
    ("negated", EO.replace("shall be", "shall not be"), "INVALID_ROLE"),
    ("supplier", EO.replace("Customer shall", "Manufacturer shall"), "INVALID_ROLE"),
    ("within", EO.replace("outside the flexibility", "within the flexibility"), "UNSUPPORTED_SHAPE"),
    ("missing-section", EO.replace("Section 3.3", "Section 9.9"), "UNRESOLVED_REFERENCE"),
]


@pytest.mark.parametrize("clause,code", [case[1:] for case in EO_CASES], ids=[case[0] for case in EO_CASES])
def test_unregistered_eo_wording_withholds_only_inventory_value(clause, code) -> None:
    text = edit((EO, clause))
    result = run(text)
    assert result.determination == "supported"
    assert result.allowed_reduction_units == "2000"
    assert result.forecast_revenue_removed == "USD 37,200.00"
    for field in EO_NUMBERS:
        assert getattr(result, field) is None, field
    assert result.eo_withheld_reason == entry(result, EO_DET).reason
    assert_cited(result, EO_DET, code, clause[:60], [text])
    assert result.standard_materials_value == "USD 3,000.00"


@pytest.mark.parametrize("clause,code", [
    (SM.replace("days", "weeks"), "UNSUPPORTED_SHAPE"),
    (SM.replace("(60) days", "(60)"), "UNSUPPORTED_SHAPE"),
    (SM.replace("forecast demand date", "purchase order date"), "UNSUPPORTED_SHAPE"),
    (SM.replace("shall be", "shall not be"), "INVALID_ROLE"),
    (SM.replace("sixty (60)", "at least sixty (60)"), "INVALID_ROLE"),
    (SM + " Freight is excluded.", "UNSUPPORTED_SHAPE"),
], ids=["weeks", "no-unit", "other-anchor", "negated", "extra-number-words", "residue"])
def test_unregistered_standard_materials_wording_withholds_only_that_line(clause, code) -> None:
    text = edit((SM, clause))
    result = run(text)
    assert result.combined_eo_value == "USD 9,460.00"
    for field in SM_NUMBERS:
        assert getattr(result, field) is None, field
    assert result.standard_materials_withheld_reason == entry(result, SM_DET).reason
    assert result.standard_materials_citation is not None
    assert_cited(result, SM_DET, code, clause[:60], [text])


# --- Ambiguity: conflicts hold and cite both; equivalent duplicates coalesce ----------

AMBIGUOUS = [
    (FIRM_DET, FIRM, FIRM.replace("ninety (90)", "sixty (60)"), [DEFINITION, "sixty (60)"]),
    (FLEX_DET, FLEX, FLEX + "\n\n" + FLEX.replace("3.3 Flex", "3.4 Alternate Flex").replace("twenty percent (20%)", "thirty percent (30%)"),
     ["twenty percent (20%)", "thirty percent (30%)"]),
]


@pytest.mark.parametrize("name,old,new,quotes", AMBIGUOUS, ids=["firm", "flexibility"])
def test_conflicting_clauses_cite_the_competing_evidence(name, old, new, quotes) -> None:
    text = edit((old, new))
    result = run(text)
    for quote in quotes:
        assert_scenario_held(result, name, "AMBIGUOUS_SHAPE", quote, [text])


def test_equivalent_duplicates_coalesce_with_every_citation() -> None:
    text = edit((FLEX, FLEX + "\n\n" + FLEX.replace("3.3 Flex", "3.4 Alternate Flex")))
    result = run(text)
    assert result.allowed_reduction_units == "2000"
    assert [e.section for e in entry(result, FLEX_DET).evidence if e.use == "controlling"] == ["3.3", "3.4"]
    assert result.combined_eo_value == "USD 9,460.00"

    text = edit((SM, SM + "\n\n" + SM.replace("4.2 Standard", "4.3 Alternate Standard")))
    result = run(text)
    assert result.standard_materials_value == "USD 3,000.00"
    assert [e.section for e in entry(result, SM_DET).evidence if e.use == "controlling"] == ["4.2", "4.3"]


def test_two_valid_parses_of_one_clause_withhold(monkeypatch) -> None:
    from contracttwin import clause_registry as registry

    original = next(shape for shape in registry.REGISTRY if shape.shape_id == "FLX-RED-01")
    rival = registry.make_shape(
        "TEST-RIVAL", FLEX_DET, "controlling", original.grammar.replace("(?P<percent>", "(?P<floor_percent>"),
        fixture="synthetic competing grammar",
    )
    monkeypatch.setattr(registry, "REGISTRY", (*registry.REGISTRY, rival))
    assert_scenario_held(run(), FLEX_DET, "AMBIGUOUS_SHAPE", FLEX, [BASE])


# --- References and clauses elsewhere that reach a covered determination --------------


def test_unresolved_firm_period_definition_reference_withholds() -> None:
    text = edit((DEFINITION + "\n\n", ""))
    assert_scenario_held(run(text), FIRM_DET, "UNRESOLVED_REFERENCE", "meaning given in Section 1.2", [text])


@pytest.mark.parametrize("clause,name", [
    ("8.1 Suspension. Section 3.3 does not apply during 2025.", FLEX_DET),
    ("8.1 Suspension. Sections 2 and 3 do not apply to prototypes.", FLEX_DET),
    ("8.1 Suspension. The Firm Period does not apply to prototypes.", FIRM_DET),
    ("8.1 Order of Terms. Notwithstanding anything else, Customer shall take all ordered units.", FLEX_DET),
], ids=["cites-section", "cites-parent", "names-term", "notwithstanding"])
def test_unregistered_clause_elsewhere_withholds(clause, name) -> None:
    text = BASE.rstrip("\n") + "\n\n" + clause + "\n"
    assert_scenario_held(run(text), name, "UNSUPPORTED_SHAPE", clause, [text])


@pytest.mark.parametrize("instruction,name", [
    ("A. The Firm Period is extended to one hundred twenty (120) days.", FIRM_DET),
    ("A. Customer may no longer reduce the forecast.", FLEX_DET),
    ("A. Section 3.3 is suspended until further notice.", FLEX_DET),
], ids=["firm-period", "flexibility", "section-only"])
def test_amendment_wording_that_was_never_applied_withholds(instruction, name) -> None:
    amendment = f"{HEADER}{instruction}\n\n{END}"
    assert_scenario_held(run(BASE, amendment), name, "AMENDMENT_NOT_APPLIED", instruction, [BASE, amendment])


def test_unique_materials_waiver_beside_a_replacement_withholds_inventory_value() -> None:
    waiver = "B. Customer liability for Excess and Obsolete unique materials is waived."
    amendment = (
        f"{HEADER}A. Section 4.2 of the Agreement is deleted and replaced in its entirety with the following:"
        f"\n\n{SM}\n\n{waiver}\n\n{END}"
    )
    result = run(BASE, amendment)
    assert result.standard_materials_value == "USD 3,000.00"
    for field in EO_NUMBERS:
        assert getattr(result, field) is None, field
    assert_cited(result, EO_DET, "UNSUPPORTED_SHAPE", waiver, [BASE, amendment])


# --- Product scope --------------------------------------------------------------------


@pytest.mark.parametrize("tail", [
    "This limit also applies to product NW-100.",
    "The same limit applies to all products.",
], ids=["selected-product", "all-products"])
def test_other_product_clause_that_reaches_the_selected_product_withholds(tail) -> None:
    other = (
        "3.4 Alternate Flexibility. Customer may reduce the forecast for product NW-200 outside the Firm Period "
        "by up to ten percent (10%) without creating NCNR liability. " + tail
    )
    text = edit((FLEX, FLEX + "\n\n" + other))
    assert_scenario_held(run(text), FLEX_DET, "UNSUPPORTED_SHAPE", tail, [text])


# --- Conformed text, stored readings, and the full set of determinations --------------


def test_word_substituted_clause_cites_the_instruction_and_the_base_line() -> None:
    amendment = f'{HEADER}A. Section 3.3 is amended by substituting "ten percent (10%)" for "twenty percent (20%)".\n\n{END}'
    result = run(BASE, amendment)
    assert result.flexibility_percent == "10"
    quotes = [e.quote for e in entry(result, FLEX_DET).evidence if e.use == "controlling"]
    assert any("substituting" in quote and quote in amendment for quote in quotes)
    assert FLEX in quotes


def test_reading_without_section_text_withholds() -> None:
    from contracttwin.forecast_scenario import evaluate_forecast_scenario
    from contracttwin.models import AgreementAnalysis

    stored = AgreementAnalysis.model_validate_json(analyze(request()).model_dump_json())
    result = evaluate_forecast_scenario(
        stored, product="NW-100", forecast_units=10_000, proposed_reduction_units=1_000,
        timing="outside_firm_period", document_texts=[BASE],
    )
    assert result.determination == "cannot_be_determined"
    assert result.allowed_reduction_units is None


def test_supported_result_reports_all_four_determinations() -> None:
    result = run(BASE, AMENDMENT_1)
    assert [item.determination for item in result.clause_determinations] == ALL_DETS
    assert {item.outcome for item in result.clause_determinations} == {"supported"}
    assert entry(result, FIRM_DET).value == "120"
    assert Decimal(entry(result, FLEX_DET).value) == 20


def test_inside_firm_period_does_not_evaluate_dependents() -> None:
    result = run(timing="inside_firm_period")
    assert entry(result, FIRM_DET).outcome == "supported"
    assert {entry(result, name).outcome for name in (EO_DET, SM_DET)} == {"not_evaluated"}
    assert result.combined_eo_value is None and result.standard_materials_value is None


@pytest.mark.parametrize("clause,name", [
    (DEFINITION, FIRM_DET), (FIRM, FIRM_DET), (FLEX, FLEX_DET), (EO, EO_DET), (SM, SM_DET),
], ids=["definition", "firm", "flexibility", "eo", "standard-materials"])
def test_any_single_word_change_withholds(clause, name) -> None:
    """Drop each word, and add "not" after each word: none of the results may be read."""

    words = clause.split(" ")
    for index in range(1, len(words)):
        for changed in (words[:index] + words[index + 1 :], words[: index + 1] + ["not"] + words[index + 1 :]):
            text = edit((clause, " ".join(changed)))
            result = run(text)
            item = entry(result, name)
            assert item.outcome == "withheld" and item.value is None, " ".join(changed)
            assert item.reason_code


def test_windows_newlines_do_not_break_matching_or_offsets() -> None:
    result = run(BASE.replace("\n", "\r\n"))
    evidence = entry(result, FLEX_DET).evidence[0]
    assert BASE[evidence.start : evidence.end] == evidence.quote == FLEX


def test_amendment_without_its_text_withholds() -> None:
    from contracttwin.forecast_scenario import evaluate_forecast_scenario

    analysis, clauses = analyze_with_clauses(request(BASE, AMENDMENT_1))
    result = evaluate_forecast_scenario(
        analysis, clauses=clauses, product="NW-100", forecast_units=10_000, proposed_reduction_units=1_000,
        timing="outside_firm_period", document_texts=[BASE],
    )
    assert result.determination == "cannot_be_determined"
    assert entry(result, FLEX_DET).reason_code == "UNRESOLVED_REFERENCE"
