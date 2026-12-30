"""Independent CT-07 tests: actual forecast-scenario calculation, fictional fixtures."""
import pytest
from contracttwin.forecast_scenario import run_forecast_scenario
from contracttwin.pipeline import AnalysisRequest, analyze
from .conftest import read_fixture

BASE = read_fixture("harborline_msa.txt")
HEADER = (
    'This Amendment No. 3 is entered into as of May 1, 2025 (the "Amendment Effective Date"), '
    "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
)
REPLACE = (
    "A. Section 4.2 of the Agreement is deleted and replaced in its entirety with the following:\n\n"
    "4.2 Standard Materials. Customer shall be liable for Excess and Obsolete standard materials "
    "only when those materials were purchased within thirty (30) days of the forecast demand date.\n\n"
)
END = "E. Except as amended above, the Agreement remains in full force."
UNRELATED = "B. Section 2.1 of the Agreement is amended as follows: the unit price is USD 13.00.\n\n"

@pytest.mark.parametrize("extra,amendment,days,expected,hold", [
    ("", None, 45, True, False),
    ("", None, 61, False, False),
    ("\n\n4.3 Approval. Liability for standard materials is subject to prior written approval.", None, 45, False, True),
    ("\n\n4.3 Approval. Standard materials require Customer's prior written approval.", None, 45, False, True),
    ("", HEADER + "A. Customer liability for standard materials is waived.\n\n" + END, 45, False, True),
    ("", HEADER + REPLACE + END, 20, True, False),
    ("", HEADER + REPLACE + UNRELATED + END, 20, True, False),
    ("", HEADER + REPLACE + UNRELATED + "C. Liability for standard materials is waived.\n\n" + END, 20, False, True),
    ("", HEADER + REPLACE + "B. Section 4.2 is amended as follows: liability is waived.\n\n" + END, 20, False, True),
], ids=["base", "outside", "approval", "approval-standalone", "waiver", "replacement",
        "mixed-unrelated", "mixed-waiver", "mixed-same-section"])
def test_standard_materials_dependency_scope(extra, amendment, days, expected, hold):
    request = AnalysisRequest(
        base_name="Harborline MSA", base_text=BASE + extra, base_filename="harborline_msa.txt",
        amendments=[("Amendment No. 3", amendment, None)] if amendment else [],
        amendment_filenames=["synthetic_amendment.txt"] if amendment else [],
    )
    result = run_forecast_scenario(
        request, product="NW-100", forecast_units=10000, proposed_reduction_units=3000,
        timing="outside_firm_period", standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=days, unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.reliance_record is False
    assert result.approval is False
    assert result.combined_eo_value == "USD 9,460.00"
    assert result.standard_materials_value == ("USD 3,000.00" if expected else None)
    if hold:
        assert result.standard_materials_withheld_reason
        assert result.standard_materials_window_days is None
    if expected:
        citation = result.standard_materials_citation
        assert citation is not None
        assert citation.quote in (amendment or BASE + extra)
        assert result.standard_materials_window_days == (30 if amendment else 60)
    if amendment and UNRELATED in amendment:
        assert any("was not applied" in warning for warning in analyze(request).warnings)


@pytest.mark.parametrize("extra,instruction,window", [
    ("\n\n4.3 Eligibility. Only standard materials approved in writing by Customer qualify under Section 4.2.", "", "sixty"),
    ("", 'Section 2.1 is amended by substituting "USD 13.00" for "USD 12.40". Customer liability for standard materials is waived.', "sixty"),
    ("", 'Customer liability for standard materials is waived. Section 2.1 is amended by substituting "USD 13.00" for "USD 12.40".', "sixty"),
    ("", 'Section 2.1 is amended by substituting USD 13.00 for USD 12.40. Customer liability for standard materials is waived.', "sixty"),
    ("", "", "thirty"),
], ids=["written-approval", "suffix", "prefix", "plain-suffix", "conflicting-window"])
def test_unresolved_eligibility(extra, instruction, window):
    amendments = [("Amendment No. 3", HEADER + instruction + "\n\n" + END, None)] if instruction else []
    request = AnalysisRequest(base_name="Base", base_text=BASE.replace("within sixty (60) days of the forecast", f"within {window} (60) days of the forecast") + extra, amendments=amendments)
    result = run_forecast_scenario(
        request, product="NW-100", forecast_units=10000, proposed_reduction_units=3000,
        timing="outside_firm_period", standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=45,
    )
    assert result.standard_materials_value is None
    assert result.standard_materials_window_days is None
    assert result.standard_materials_withheld_reason
    assert result.approval is False and result.reliance_record is False


def test_price_notice_transition_has_one_undated_hold():
    amendment = HEADER.replace("May 1, 2025", "December 1, 2025") + """A. Section 2.4 of the Agreement is deleted and replaced in its entirety with the following:

2.4 Price Notice. Customer shall give written notice at least thirty (30) days after each anniversary of the Effective Date before an annual price adjustment may take effect."""
    result = analyze(AnalysisRequest(base_name="Base", base_text=BASE,
                                    amendments=[("Change", amendment, None)]))
    notices = [e for e in result.calendar if "2026-01-15" in e.description and "notice" in e.description.lower()]
    assert len(notices) == 1 and notices[0].date is None
    assert notices[0].operative and "More than one deadline" in notices[0].basis
    assert result.warnings.count(notices[0].description) == 1
    assert {c.document_name for c in notices[0].citations if "anniversary" in c.quote} == {"Base", "Change"}
    assert not any(e.date in ("2025-11-16", "2026-02-14") for e in result.calendar)


def test_conflicting_ncnr_commitment_blocks_reduction():
    request = AnalysisRequest(base_name="Base", base_text=BASE + (
        "\n\n3.4 NCNR Commitment. The NCNR commitment is one hundred twenty (120) days from receipt of each rolling "
        "forecast."
    ), amendments=[])
    result = run_forecast_scenario(request, product="NW-100", forecast_units=10000,
                                   proposed_reduction_units=1500, timing="outside_firm_period")
    assert result.determination == "cannot_be_determined"
    assert result.firm_period_days is None and result.allowed_reduction_units is None


def test_inline_replacement_cannot_leave_old_window_active():
    inline = REPLACE.replace(":\n\n", ": ")
    request = AnalysisRequest(base_name="Base", base_text=BASE, amendments=[
        ("Change", HEADER + inline + END, None)])
    result = run_forecast_scenario(
        request, product="NW-100", forecast_units=10000, proposed_reduction_units=3000,
        timing="outside_firm_period", standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=45,
    )
    assert result.standard_materials_value is None
    assert result.standard_materials_withheld_reason or result.standard_materials_window_days == 30


def _review_finding_result(extra="", amendment=None, days=45):
    request = AnalysisRequest(
        base_name="Harborline MSA", base_text=BASE + extra,
        amendments=[("Amendment No. 3", amendment, None)] if amendment else [],
    )
    result = run_forecast_scenario(
        request, product="NW-100", forecast_units=10000, proposed_reduction_units=3000,
        timing="outside_firm_period", standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=days,
    )
    return result, analyze(request).warnings


def _assert_withheld(result):
    assert result.standard_materials_value is None
    assert result.standard_materials_window_days is None
    assert result.standard_materials_withheld_reason


# PR #57 review finding 1 (P1): a separate conditional liability section.
@pytest.mark.parametrize("clause", [
    "Liability for standard materials is subject to prior written approval.",
    "Standard materials liability is subject to Customer's prior written approval.",
    "Liability for standard materials is conditioned on Customer's written authorization.",
], ids=["reported", "materials-first", "other-prerequisite"])
def test_finding_1_separate_conditional_liability_clause_withholds(clause):
    result, _ = _review_finding_result(extra=f"\n\n4.3 Approval. {clause}")
    _assert_withheld(result)
    reason = result.standard_materials_withheld_reason
    assert "Section 4.3" in reason and "approval" in reason.lower()
    assert result.standard_materials_citation.section == "4.3"
    assert clause in result.standard_materials_citation.quote


def test_finding_1_unrelated_approval_clause_keeps_value():
    result, _ = _review_finding_result(
        extra="\n\n4.3 Approval. Liability for tooling is subject to prior written approval.")
    assert result.standard_materials_value == "USD 3,000.00"
    assert result.standard_materials_withheld_reason is None


# PR #57 review finding 2 (P1): an unsectioned amendment that puts liability first.
@pytest.mark.parametrize("instruction", [
    "Customer liability for standard materials is waived.",
    "Standard materials liability is waived.",
], ids=["reported", "materials-first"])
def test_finding_2_unsectioned_liability_waiver_warns_and_withholds(instruction):
    result, warnings = _review_finding_result(amendment=HEADER + instruction + "\n\n" + END)
    assert any("Amendment No. 3 was not applied" in warning for warning in warnings)
    _assert_withheld(result)


def test_finding_2_unrelated_liability_waiver_keeps_value():
    result, _ = _review_finding_result(
        amendment=HEADER + "Customer liability for tooling is waived.\n\n" + END)
    assert result.standard_materials_value == "USD 3,000.00"
    assert result.standard_materials_withheld_reason is None


# PR #57 review finding 3 (P2): an applied Section 4.2 beside an unapplied pricing change.
def test_finding_3_unrelated_unapplied_instruction_keeps_applied_window():
    amendment = HEADER + REPLACE + UNRELATED + END
    result, warnings = _review_finding_result(amendment=amendment, days=20)
    assert any("Amendment No. 3 was not applied in full" in warning for warning in warnings)
    assert result.standard_materials_value == "USD 3,000.00"
    assert result.standard_materials_window_days == 30
    assert result.standard_materials_withheld_reason is None
    assert result.standard_materials_citation.document_name == "Amendment No. 3"
    assert result.standard_materials_citation.quote in amendment


@pytest.mark.parametrize("instructions", [
    REPLACE + UNRELATED + "C. Customer liability for standard materials is waived.\n\n",
    UNRELATED + "Customer liability for standard materials is waived.\n\n" + REPLACE,
], ids=["after-unrelated", "before-replacement"])
def test_finding_3_unapplied_waiver_beside_applied_window_withholds(instructions):
    result, _ = _review_finding_result(amendment=HEADER + instructions + END, days=20)
    _assert_withheld(result)


# A change to standard-materials liability that sits inside the text recorded for a replaced section.
WAIVER = "Customer liability for standard materials is waived."
OTHER_REPLACE = (
    "A. Section 2.2 of the Agreement is deleted and replaced in its entirety with the following:\n\n"
    "2.2 Price Review. The parties shall review prices each January.\n\n"
)


def _assert_cited_hold(result, warnings, clause, source):
    _assert_withheld(result)
    assert any("Amendment No. 3" in warning and "was not applied" in warning for warning in warnings)
    citation = result.standard_materials_citation
    assert citation.document_name == "Amendment No. 3"
    assert clause in citation.quote and citation.quote in source


def test_waiver_directly_after_applied_window_withholds():
    amendment = HEADER + REPLACE + f"B. {WAIVER}\n\n" + END
    result, warnings = _review_finding_result(amendment=amendment, days=20)
    _assert_cited_hold(result, warnings, WAIVER, amendment)
    # The waiver is its own clause, so it is not cited as Section 4.2.
    assert result.standard_materials_citation.section is None


@pytest.mark.parametrize("instructions,clause", [
    (REPLACE + WAIVER + "\n\n", WAIVER),
    (REPLACE + f"Storage fees are unchanged.\n\n{WAIVER}\n\n", WAIVER),
    (REPLACE + "B. Standard Materials. Customer liability is waived.\n\n", "Customer liability is waived."),
    (REPLACE + "B. Such liability is waived.\n\n", "Such liability is waived."),
    (REPLACE + "B. Customer's liability under Section 4.2 is waived.\n\n", "under Section 4.2 is waived."),
    (REPLACE + "B. Customer liability for tooling is waived.\n\nC. " + WAIVER + "\n\n", WAIVER),
    (REPLACE.replace("A. ", "1. ", 1) + f"2. {WAIVER}\n\n", WAIVER),
    (REPLACE.replace("\n\n", "\n") + f"B. {WAIVER}\n", WAIVER),
    (REPLACE + "B. Standard materials require Customer's prior written approval.\n\n", "prior written approval."),
    (REPLACE + "B. Customer liability for standard materials is waived, but this waiver does not apply to NW-200.\n\n",
     "is waived, but this waiver"),
    (REPLACE + "B. The waiver in Amendment No. 2 is rescinded and Customer liability for standard materials is waived.\n\n",
     "is rescinded and Customer"),
    (REPLACE + UNRELATED + f"C. {WAIVER}\n\n", WAIVER),
    (OTHER_REPLACE + f"B. {WAIVER}\n\n" + REPLACE.replace("A. ", "C. ", 1), WAIVER),
], ids=["embedded", "embedded-later-paragraph", "lettered-heading", "refers-back", "names-section",
        "after-unrelated-waiver", "numbered", "single-line-breaks", "approval", "limited-waiver", "waiver-replacing-waiver", "after-unrelated-change",
        "before-replacement"])
def test_standard_materials_change_beside_replacement_is_a_cited_hold(instructions, clause):
    amendment = HEADER + instructions + END
    result, warnings = _review_finding_result(amendment=amendment, days=20)
    _assert_cited_hold(result, warnings, clause, amendment)


def test_waiver_after_another_replaced_section_withholds():
    amendment = HEADER + OTHER_REPLACE + f"B. {WAIVER}\n\n" + END
    result, warnings = _review_finding_result(amendment=amendment)
    _assert_cited_hold(result, warnings, WAIVER, amendment)


@pytest.mark.parametrize("clause", [
    "B. Customer liability for tooling is waived.",
    "B. Customer liability for Excess and Obsolete unique materials is waived.",
    "B. Customer liability for tooling is waived. This waiver does not apply to standard materials.",
    "B. Customer liability for tooling is waived; standard materials are listed in Schedule C.",
    'B. For reference only, an earlier draft read "Customer liability for standard materials is waived."',
    "B. The waiver of Customer liability for standard materials in Amendment No. 2 is rescinded.",
], ids=["tooling", "unique-materials", "carve-out", "mention-only", "quoted", "rescinded"])
def test_unrelated_or_nonoperative_waiver_beside_replacement_keeps_value(clause):
    result, warnings = _review_finding_result(amendment=HEADER + REPLACE + clause + "\n\n" + END, days=20)
    assert result.standard_materials_value == "USD 3,000.00"
    assert result.standard_materials_window_days == 30
    assert result.standard_materials_withheld_reason is None
    assert not any("was not applied" in warning for warning in warnings)


def _with_later_amendment(first, second):
    later = HEADER.replace("No. 3", "No. 4").replace("May 1, 2025", "June 1, 2025") + second + END
    return run_forecast_scenario(
        AnalysisRequest(base_name="Harborline MSA", base_text=BASE, amendments=[
            ("Amendment No. 3", HEADER + first + END, None), ("Amendment No. 4", later, None)]),
        product="NW-100", forecast_units=10000, proposed_reduction_units=3000,
        timing="outside_firm_period", standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=20,
    )


@pytest.mark.parametrize("waiver", [f"B. {WAIVER}\n\n", WAIVER + "\n\n"], ids=["lettered", "embedded"])
def test_waiver_superseded_by_later_full_replacement_keeps_value(waiver):
    result = _with_later_amendment(REPLACE + waiver, REPLACE)
    assert result.standard_materials_value == "USD 3,000.00"
    assert result.standard_materials_withheld_reason is None
    assert result.standard_materials_citation.document_name == "Amendment No. 4"


@pytest.mark.parametrize("first,second", [
    (REPLACE + f"B. {WAIVER}\n\n", 'A. Section 4.2 is amended by substituting "forty (40)" for "thirty (30)".\n\n'),
    (OTHER_REPLACE + f"B. {WAIVER}\n\n", OTHER_REPLACE),
], ids=["word-change", "other-section-replaced"])
def test_later_amendment_that_does_not_replace_the_window_keeps_the_hold(first, second):
    result = _with_later_amendment(first, second)
    _assert_withheld(result)
    assert result.standard_materials_citation.document_name == "Amendment No. 3"
    assert WAIVER in result.standard_materials_citation.quote


def test_waiver_in_a_later_paragraph_of_the_base_section_withholds():
    window = "of the forecast demand date."
    assert BASE.count(window) == 1
    base = BASE.replace(window, f"{window}\n\nStorage fees are unchanged.\n\n{WAIVER}")
    result = run_forecast_scenario(
        AnalysisRequest(base_name="Base", base_text=base, amendments=[]),
        product="NW-100", forecast_units=10000, proposed_reduction_units=3000,
        timing="outside_firm_period", standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=45,
    )
    _assert_withheld(result)
    assert result.standard_materials_citation.quote == WAIVER
    assert result.standard_materials_citation.section == "4.2"
