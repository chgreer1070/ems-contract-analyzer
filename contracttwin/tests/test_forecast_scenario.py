"""CT-05 forecast-reduction scenario: arithmetic, guards, dollars, and no persistence."""

from __future__ import annotations

from pathlib import Path

import pytest

from fastapi.testclient import TestClient

from contracttwin.api import app, get_repository
from contracttwin.forecast_scenario import ASSUMPTION_HEADING, SCENARIO_NOTE, run_forecast_scenario
from contracttwin.pipeline import AnalysisRequest, analyze

from .conftest import API_HEADERS, read_fixture

client = TestClient(app, headers=API_HEADERS)

HARBORLINE_BASE = read_fixture("harborline_msa.txt")
HARBORLINE_AMENDMENT = read_fixture("harborline_amendment_1.txt")
CEDARLINE = read_fixture("cedarline_terms.txt")
SAMPLE_EMS = Path(__file__).resolve().parents[2].joinpath("sample_ems_contract.txt").read_text(encoding="utf-8")

FLEX_10_AMENDMENT = (
    'This Amendment No. 2 is entered into as of April 1, 2025 (the "Amendment Effective Date"), '
    "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
    "A. Section 3.3 of the Agreement is deleted and replaced in its entirety with the following:\n\n"
    "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to ten percent (10%) "
    "without creating NCNR liability.\n\n"
    "E. Except as amended above, the Agreement remains in full force.\n"
)


def _base_only(text: str | None = None) -> AnalysisRequest:
    return AnalysisRequest(
        base_name="Harborline MSA",
        base_text=text or HARBORLINE_BASE,
        base_filename="harborline_msa.txt",
        amendments=[],
    )


def _with_amendment(amendment_text: str, name: str = "Amendment No. 1") -> AnalysisRequest:
    return AnalysisRequest(
        base_name="Harborline MSA",
        base_text=HARBORLINE_BASE,
        base_filename="harborline_msa.txt",
        amendments=[(name, amendment_text, None)],
        amendment_filenames=["synthetic_amendment.txt"],
    )


def test_ct05_ac1_harborline_base_within_flexibility() -> None:
    fifteen = run_forecast_scenario(
        _base_only(),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert fifteen.determination == "supported"
    assert fifteen.status == "Within stated flexibility"
    assert fifteen.firm_period_days == 90
    assert fifteen.flexibility_percent == "20"
    assert fifteen.allowed_reduction_units == "2000"
    assert fifteen.reduction_within_flexibility == "1500"
    assert fifteen.reduction_beyond_flexibility == "0"
    assert fifteen.remaining_forecast_units == "8500"
    assert fifteen.assumption_label == ASSUMPTION_HEADING
    assert fifteen.scenario_note == SCENARIO_NOTE
    assert fifteen.reliance_record is False
    assert fifteen.approval is False
    assert fifteen.flexibility_citation is not None
    assert fifteen.flexibility_citation.section == "3.3"
    assert "twenty percent (20%)" in fifteen.flexibility_citation.quote

    two_thousand = run_forecast_scenario(
        _base_only(),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=2_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert two_thousand.status == "Within stated flexibility"
    assert two_thousand.allowed_reduction_units == "2000"
    assert two_thousand.reduction_beyond_flexibility == "0"
    assert two_thousand.forecast_revenue_removed == "USD 24,800.00"
    assert two_thousand.eo_trigger_met is False
    assert two_thousand.combined_eo_value is None
    assert two_thousand.unique_materials_value is None
    assert two_thousand.finished_goods_value is None
    assert two_thousand.eo_trigger_note is not None
    assert "not met" in two_thousand.eo_trigger_note.lower()
    assert "owes nothing" not in (two_thousand.eo_trigger_note or "").lower()
    assert "owes nothing" not in (two_thousand.reason or "").lower()


def test_ct05_ac2_harborline_amendment_exceeds_with_eo() -> None:
    result = run_forecast_scenario(
        _with_amendment(HARBORLINE_AMENDMENT),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "supported"
    assert result.status == "Exceeds stated flexibility"
    assert result.firm_period_days == 120
    assert result.firm_period_citation is not None
    assert result.firm_period_citation.document_name == "Amendment No. 1"
    assert result.allowed_reduction_units == "2000"
    assert result.reduction_within_flexibility == "2000"
    assert result.reduction_beyond_flexibility == "1000"
    assert result.remaining_forecast_units == "7000"
    assert result.forecast_revenue_removed == "USD 37,200.00"
    assert result.revenue_beyond_flexibility == "USD 12,400.00"
    assert result.unique_materials_value == "USD 4,500.00"
    assert result.finished_goods_value == "USD 4,960.00"
    assert result.combined_eo_value == "USD 9,460.00"
    assert result.eo_trigger_met is True
    assert result.eo_citation is not None
    assert result.eo_citation.section == "4.1"
    assert result.standard_materials_note == "Standard materials: not calculated"
    assert result.standard_materials_citation is not None
    assert result.standard_materials_citation.section == "4.2"


def test_ct05_ac3_ten_percent_and_partial_withholding() -> None:
    ten = run_forecast_scenario(
        _with_amendment(FLEX_10_AMENDMENT, "Amendment No. 2"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
    )
    assert ten.status == "Exceeds stated flexibility"
    assert ten.allowed_reduction_units == "1000"
    assert ten.reduction_beyond_flexibility == "2000"
    assert ten.combined_eo_value is None
    assert ten.unique_materials_value is None
    assert ten.finished_goods_value is None

    only_fg = run_forecast_scenario(
        _with_amendment(FLEX_10_AMENDMENT, "Amendment No. 2"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        finished_goods_units=400,
    )
    assert only_fg.finished_goods_value == "USD 4,960.00"
    assert only_fg.combined_eo_value is None
    assert only_fg.unique_materials_value is None

    bare = HARBORLINE_BASE.replace("USD 12.40 per unit", "$12.40 per unit")
    bare_price = run_forecast_scenario(
        _base_only(bare),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert bare_price.determination == "supported"
    assert bare_price.status == "Exceeds stated flexibility"
    assert bare_price.allowed_reduction_units == "2000"
    assert bare_price.forecast_revenue_removed is None
    assert bare_price.finished_goods_value is None
    assert bare_price.price_withheld_reason is not None
    assert "USD" in bare_price.price_withheld_reason

    no_eo = HARBORLINE_BASE.replace(
        "4.1 E&O Liability. Customer shall be liable for Excess and Obsolete unique materials at "
        "Manufacturer's actual cost and for finished goods at the contract price when the Excess and "
        "Obsolete inventory results from a forecast reduction outside the flexibility in Section 3.3.\n\n",
        "",
    )
    removed = run_forecast_scenario(
        _base_only(no_eo),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert removed.status == "Exceeds stated flexibility"
    assert removed.forecast_revenue_removed == "USD 37,200.00"
    assert removed.combined_eo_value is None
    assert removed.eo_withheld_reason is not None
    assert "E&O" in removed.eo_withheld_reason


def test_ct05_ac4_cannot_be_determined_variants() -> None:
    cedar = run_forecast_scenario(
        AnalysisRequest(base_name="Cedarline Terms", base_text=CEDARLINE, amendments=[]),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_000,
        timing="outside_firm_period",
    )
    assert cedar.determination == "cannot_be_determined"
    assert "flexibility" in (cedar.reason or "").lower()

    dual = HARBORLINE_BASE.replace(
        "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "without creating NCNR liability.\n\n",
        "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "without creating NCNR liability.\n\n"
        "3.4 Alternate Flexibility. Customer may reduce the forecast outside the Firm Period by up to thirty percent "
        "(30%) without creating NCNR liability.\n\n",
    )
    dual_flex = run_forecast_scenario(
        _base_only(dual),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_000,
        timing="outside_firm_period",
    )
    assert dual_flex.determination == "cannot_be_determined"
    assert "More than one" in (dual_flex.reason or "")

    conditional = HARBORLINE_BASE.replace(
        "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "without creating NCNR liability.",
        "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "without creating NCNR liability unless Manufacturer agrees otherwise.",
    )
    cond = run_forecast_scenario(
        _base_only(conditional),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_000,
        timing="outside_firm_period",
    )
    assert cond.determination == "cannot_be_determined"
    assert "conditional" in (cond.reason or "").lower()

    wrapped = HARBORLINE_BASE.replace(
        "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "without creating NCNR liability.",
        "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "without creating NCNR liability\nunless Manufacturer agrees otherwise.",
    )
    wrap = run_forecast_scenario(
        _base_only(wrapped),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_000,
        timing="outside_firm_period",
    )
    assert wrap.determination == "cannot_be_determined"
    assert "conditional" in (wrap.reason or "").lower()

    unapplied_schedule = (
        'This Amendment No. 9 is entered into as of June 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. The forecast schedule attached as Exhibit F is replaced in its entirety.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    stale_schedule = run_forecast_scenario(
        _with_amendment(unapplied_schedule, "Amendment No. 9"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_000,
        timing="outside_firm_period",
    )
    assert stale_schedule.determination == "cannot_be_determined"
    assert "was not applied" in (stale_schedule.reason or "")

    unapplied_33 = (
        'This Amendment No. 8 is entered into as of June 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. Section 3.3 of the Agreement is amended by increasing the flexibility percentage.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    stale_flex = run_forecast_scenario(
        _with_amendment(unapplied_33, "Amendment No. 8"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_000,
        timing="outside_firm_period",
    )
    assert stale_flex.determination == "cannot_be_determined"
    assert "was not applied" in (stale_flex.reason or "")

    conflict = HARBORLINE_BASE.replace(
        "3.1 Firm Period. The first ninety (90) days of each rolling forecast are non-cancellable and "
        "non-returnable (NCNR).",
        "3.1 Firm Period. The first one hundred twenty (120) days of each rolling forecast are "
        "non-cancellable and non-returnable (NCNR).",
    )
    disagree = run_forecast_scenario(
        _base_only(conflict),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_000,
        timing="outside_firm_period",
    )
    assert disagree.determination == "cannot_be_determined"
    assert "disagree" in (disagree.reason or "").lower()

    inside = run_forecast_scenario(
        _with_amendment(HARBORLINE_AMENDMENT),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="inside_firm_period",
    )
    assert inside.determination == "cannot_be_determined"
    assert inside.firm_period_days == 120
    assert inside.allowed_reduction_units is None
    assert inside.forecast_revenue_removed is None
    assert "120-day" in (inside.reason or "")
    assert inside.ncnr_purchase_citation is not None

    sample = run_forecast_scenario(
        AnalysisRequest(base_name="Sample EMS", base_text=SAMPLE_EMS, amendments=[]),
        product="PCBA-1",
        forecast_units=10_000,
        proposed_reduction_units=1_000,
        timing="outside_firm_period",
    )
    assert sample.determination == "cannot_be_determined"
    assert "flexibility" in (sample.reason or "").lower()


def test_ct05_ac6_endpoint_does_not_persist_or_audit() -> None:
    before_versions = get_repository().versions("ct05-no-store")
    before_audit = get_repository().list_audit()
    response = client.post(
        "/v1/forecast-scenarios",
        json={
            "agreement_key": "ct05-no-store",
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 1500,
            "timing": "outside_firm_period",
            "base": {
                "name": "Harborline MSA",
                "role": "base",
                "text": HARBORLINE_BASE,
                "filename": "harborline_msa.txt",
            },
            "amendments": [],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["determination"] == "supported"
    assert body["status"] == "Within stated flexibility"
    assert body["allowed_reduction_units"] == "2000"
    assert body["reliance_record"] is False
    assert body["approval"] is False
    assert body["assumption_label"] == ASSUMPTION_HEADING
    assert get_repository().versions("ct05-no-store") == before_versions
    assert get_repository().list_audit() == before_audit


def test_ct05_api_rejects_invalid_inputs_and_unknown_product() -> None:
    base_doc = {"name": "Harborline MSA", "role": "base", "text": HARBORLINE_BASE}

    for payload in (
        {"product": "NW-100", "forecast_units": 0, "proposed_reduction_units": 1, "timing": "outside_firm_period", "base": base_doc},
        {"product": "NW-100", "forecast_units": 1.5, "proposed_reduction_units": 1, "timing": "outside_firm_period", "base": base_doc},
        {"product": "NW-100", "forecast_units": 10000, "proposed_reduction_units": 0, "timing": "outside_firm_period", "base": base_doc},
        {"product": "NW-100", "forecast_units": 10000, "proposed_reduction_units": 10001, "timing": "outside_firm_period", "base": base_doc},
        {"product": "NW-100", "forecast_units": 10000, "proposed_reduction_units": 1000, "timing": "sometime", "base": base_doc},
        {
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 1000,
            "timing": "outside_firm_period",
            "unique_materials_actual_cost_usd": -1,
            "base": base_doc,
        },
        {
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 1000,
            "timing": "outside_firm_period",
            "unique_materials_actual_cost_usd": "1.234",
            "base": base_doc,
        },
        {
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 3000,
            "timing": "outside_firm_period",
            "finished_goods_units": 3001,
            "base": base_doc,
        },
    ):
        response = client.post("/v1/forecast-scenarios", json=payload)
        assert response.status_code == 400, payload

    unknown = client.post(
        "/v1/forecast-scenarios",
        json={
            "product": "NW-999",
            "forecast_units": 10000,
            "proposed_reduction_units": 1000,
            "timing": "outside_firm_period",
            "base": base_doc,
        },
    )
    assert unknown.status_code == 400
    assert "Unknown product" in unknown.json()["detail"]


def test_ct05_ac7_price_scenario_still_works() -> None:
    from contracttwin.price_scenario import run_price_scenario

    price = run_price_scenario(
        _with_amendment(HARBORLINE_AMENDMENT),
        product="NW-100",
        proposed_increase_percent="5",
        quantity=10_000,
    )
    assert price.proposed_unit_price == "USD 13.0200"
    assert price.status == "Exceeds stated cap"
    assert price.amount_above_cap == "USD 2,480.00"


UNAPPLIED_PRICE_AMENDMENT = (
    'This Amendment No. 5 is entered into as of June 1, 2025 (the "Amendment Effective Date"), '
    "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
    "A. Section 2.1 of the Agreement is amended by increasing the unit price for product NW-100 "
    "to USD 20.00 per unit.\n\n"
    "E. Except as amended above, the Agreement remains in full force.\n"
)


def test_ct05_unapplied_pricing_amendment_withholds_price_dollars() -> None:
    result = run_forecast_scenario(
        _with_amendment(UNAPPLIED_PRICE_AMENDMENT, "Amendment No. 5"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "supported"
    assert result.status == "Exceeds stated flexibility"
    assert result.allowed_reduction_units == "2000"
    assert result.reduction_beyond_flexibility == "1000"
    assert result.contract_unit_price is None
    assert result.forecast_revenue_removed is None
    assert result.revenue_beyond_flexibility is None
    assert result.finished_goods_value is None
    assert result.combined_eo_value is None
    assert result.price_withheld_reason is not None
    assert "was not applied" in result.price_withheld_reason
    assert "forecast revenue removed cannot be determined" in result.price_withheld_reason
    # Unique-material actual cost does not depend on the stale unit price.
    assert result.unique_materials_value == "USD 4,500.00"


def test_ct05_eo_within_flexibility_clause_does_not_value_inventory() -> None:
    within = HARBORLINE_BASE.replace(
        "forecast reduction outside the flexibility",
        "forecast reduction within the flexibility",
    )
    result = run_forecast_scenario(
        _base_only(within),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "supported"
    assert result.status == "Exceeds stated flexibility"
    assert result.forecast_revenue_removed == "USD 37,200.00"
    assert result.eo_trigger_met is None
    assert result.combined_eo_value is None
    assert result.unique_materials_value is None
    assert result.finished_goods_value is None
    assert result.eo_withheld_reason is not None
    assert "outside stated flexibility" in result.eo_withheld_reason


def test_ct05_eo_prior_written_approval_is_conditional() -> None:
    conditional = HARBORLINE_BASE.replace(
        "when the Excess and Obsolete inventory results from a forecast reduction outside the flexibility in Section 3.3.",
        "when the Excess and Obsolete inventory results from a forecast reduction outside the flexibility "
        "in Section 3.3, subject to Manufacturer's prior written approval.",
    )
    result = run_forecast_scenario(
        _base_only(conditional),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "supported"
    assert result.status == "Exceeds stated flexibility"
    assert result.forecast_revenue_removed == "USD 37,200.00"
    assert result.eo_trigger_met is None
    assert result.combined_eo_value is None
    assert result.unique_materials_value is None
    assert result.finished_goods_value is None
    assert result.eo_withheld_reason is not None
    assert "conditional" in result.eo_withheld_reason.lower()


def test_ct05_product_scoped_flexibility_does_not_apply_to_other_sku() -> None:
    scoped = HARBORLINE_BASE.replace(
        "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%)",
        "Customer may reduce the forecast for product NW-200 outside the Firm Period by up to twenty percent (20%)",
    )
    withheld = run_forecast_scenario(
        _base_only(scoped),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert withheld.determination == "cannot_be_determined"
    assert withheld.allowed_reduction_units is None
    assert "does not apply to product NW-100" in (withheld.reason or "")

    agreement_wide = run_forecast_scenario(
        _base_only(),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert agreement_wide.determination == "supported"
    assert agreement_wide.status == "Within stated flexibility"
    assert agreement_wide.allowed_reduction_units == "2000"


def test_ct05_negated_flexibility_does_not_grant_allowance() -> None:
    prohibited = HARBORLINE_BASE.replace("Customer may reduce", "Customer may not reduce")
    result = run_forecast_scenario(
        _base_only(prohibited),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.allowed_reduction_units is None
    assert result.forecast_revenue_removed is None
    assert "affirmatively grant" in (result.reason or "")


def test_ct05_unapplied_eo_amendment_withholds_inventory_value() -> None:
    unapplied_eo = (
        'This Amendment No. 6 is entered into as of June 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. Section 4.1 of the Agreement is amended by removing liability for unique materials "
        "and finished goods.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    result = run_forecast_scenario(
        _with_amendment(unapplied_eo, "Amendment No. 6"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "supported"
    assert result.status == "Exceeds stated flexibility"
    assert result.allowed_reduction_units == "2000"
    assert result.forecast_revenue_removed == "USD 37,200.00"
    assert result.eo_trigger_met is None
    assert result.combined_eo_value is None
    assert result.unique_materials_value is None
    assert result.finished_goods_value is None
    assert result.eo_withheld_reason is not None
    assert "was not applied" in result.eo_withheld_reason
    assert "E&O inventory value cannot be determined" in result.eo_withheld_reason


def test_ct05_per_product_flexibility_clauses_resolve_for_selected_sku() -> None:
    dual = HARBORLINE_BASE.replace(
        "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "without creating NCNR liability.",
        "3.3 Flexibility. Customer may reduce the forecast for product NW-100 outside the Firm Period by up to "
        "twenty percent (20%) without creating NCNR liability.\n\n"
        "3.4 Alternate Flexibility. Customer may reduce the forecast for product NW-200 outside the Firm Period "
        "by up to ten percent (10%) without creating NCNR liability.",
    )
    result = run_forecast_scenario(
        _base_only(dual),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert result.determination == "supported"
    assert result.status == "Within stated flexibility"
    assert result.flexibility_percent == "20"
    assert result.allowed_reduction_units == "2000"
    assert result.flexibility_citation is not None
    assert result.flexibility_citation.section == "3.3"


def test_ct05_negated_eo_liability_withholds_inventory_value() -> None:
    negated = HARBORLINE_BASE.replace("Customer shall be liable", "Customer shall not be liable")
    result = run_forecast_scenario(
        _base_only(negated),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "supported"
    assert result.status == "Exceeds stated flexibility"
    assert result.forecast_revenue_removed == "USD 37,200.00"
    assert result.eo_trigger_met is None
    assert result.combined_eo_value is None
    assert result.unique_materials_value is None
    assert result.finished_goods_value is None
    assert result.eo_withheld_reason is not None
    assert "affirmatively assign customer liability" in result.eo_withheld_reason


def test_ct05_product_scoped_eo_does_not_apply_to_other_sku() -> None:
    scoped = HARBORLINE_BASE.replace(
        "4.1 E&O Liability. Customer",
        "4.1 E&O Liability. For product NW-200, Customer",
    )
    result = run_forecast_scenario(
        _base_only(scoped),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "supported"
    assert result.status == "Exceeds stated flexibility"
    assert result.allowed_reduction_units == "2000"
    assert result.forecast_revenue_removed == "USD 37,200.00"
    assert result.eo_trigger_met is None
    assert result.combined_eo_value is None
    assert result.unique_materials_value is None
    assert result.finished_goods_value is None
    assert result.eo_withheld_reason is not None
    assert "does not apply to product NW-100" in result.eo_withheld_reason


def test_ct05_approval_dependent_flexibility_cannot_be_determined() -> None:
    conditional = HARBORLINE_BASE.replace(
        "without creating NCNR liability.",
        "without creating NCNR liability, subject to prior written approval.",
    )
    result = run_forecast_scenario(
        _base_only(conditional),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.allowed_reduction_units is None
    assert result.forecast_revenue_removed is None
    assert result.combined_eo_value is None
    assert result.eo_trigger_met is None
    assert "conditional" in (result.reason or "").lower()


def test_ct05_eo_clause_body_under_standalone_heading_still_values() -> None:
    multiline = HARBORLINE_BASE.replace(
        "4.1 E&O Liability. Customer",
        "4.1 E&O Liability.\nCustomer",
    )
    result = run_forecast_scenario(
        _base_only(multiline),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "supported"
    assert result.status == "Exceeds stated flexibility"
    assert result.eo_trigger_met is True
    assert result.unique_materials_value == "USD 4,500.00"
    assert result.finished_goods_value == "USD 4,960.00"
    assert result.combined_eo_value == "USD 9,460.00"
    assert result.eo_withheld_reason is None


def test_ct05_zero_inventory_counts_as_supplied_for_combined() -> None:
    result = run_forecast_scenario(
        _with_amendment(HARBORLINE_AMENDMENT),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="0",
        finished_goods_units=0,
    )
    assert result.unique_materials_value == "USD 0.00"
    assert result.finished_goods_value == "USD 0.00"
    assert result.combined_eo_value == "USD 0.00"


def test_ct05_next_line_approval_restriction_on_flexibility_cannot_be_determined() -> None:
    restricted = HARBORLINE_BASE.replace(
        "without creating NCNR liability.\n",
        "without creating NCNR liability.\nThis right is subject to prior written approval.\n",
    )
    result = run_forecast_scenario(
        _base_only(restricted),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.allowed_reduction_units is None
    assert result.forecast_revenue_removed is None
    assert result.combined_eo_value is None
    assert result.eo_trigger_met is None
    assert "conditional" in (result.reason or "").lower()


def test_ct05_swapped_eo_valuation_bases_withhold_inventory_value() -> None:
    swapped = HARBORLINE_BASE.replace(
        "unique materials at Manufacturer's actual cost and for finished goods at the contract price",
        "unique materials at the contract price and finished goods at Manufacturer's actual cost",
    )
    result = run_forecast_scenario(
        _base_only(swapped),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "supported"
    assert result.status == "Exceeds stated flexibility"
    assert result.forecast_revenue_removed == "USD 37,200.00"
    assert result.eo_trigger_met is None
    assert result.combined_eo_value is None
    assert result.unique_materials_value is None
    assert result.finished_goods_value is None
    assert result.eo_withheld_reason is not None
    assert "bind unique materials to actual cost" in result.eo_withheld_reason


def test_ct05_replacement_eo_heading_reads_amendment_body_not_base() -> None:
    amendment = (
        'This Amendment No. 8 is entered into as of April 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. Section 4.1 of the Agreement is deleted and replaced in its entirety with the following:\n\n"
        "4.1 E&O Liability.\n"
        "Customer shall not be liable for Excess and Obsolete unique materials at Manufacturer's actual cost "
        "and for finished goods at the contract price when the Excess and Obsolete inventory results from a "
        "forecast reduction outside the flexibility in Section 3.3.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    result = run_forecast_scenario(
        _with_amendment(amendment, "Amendment No. 8"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "supported"
    assert result.status == "Exceeds stated flexibility"
    assert result.forecast_revenue_removed == "USD 37,200.00"
    assert result.eo_trigger_met is None
    assert result.combined_eo_value is None
    assert result.unique_materials_value is None
    assert result.finished_goods_value is None
    assert result.eo_withheld_reason is not None
    assert "affirmatively assign customer liability" in result.eo_withheld_reason


def test_ct05_replacement_flexibility_next_line_restriction_cannot_be_determined() -> None:
    amendment = (
        'This Amendment No. 9 is entered into as of April 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. Section 3.3 of the Agreement is deleted and replaced in its entirety with the following:\n\n"
        "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "without creating NCNR liability.\n"
        "This right is subject to prior written approval.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    result = run_forecast_scenario(
        _with_amendment(amendment, "Amendment No. 9"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.allowed_reduction_units is None
    assert result.forecast_revenue_removed is None
    assert result.combined_eo_value is None
    assert "conditional" in (result.reason or "").lower()


def test_ct05_word_substituted_flexibility_uses_conformed_percent() -> None:
    amendment = (
        'This Amendment No. 10 is entered into as of April 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        'A. Section 3.3 is amended by substituting "ten percent (10%)" for "twenty percent (20%)".\n\n'
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    result = run_forecast_scenario(
        _with_amendment(amendment, "Amendment No. 10"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=800,
        timing="outside_firm_period",
    )
    assert result.determination == "supported"
    assert result.status == "Within stated flexibility"
    assert result.flexibility_percent == "10"
    assert result.allowed_reduction_units == "1000"
    assert result.reduction_within_flexibility == "800"
    assert result.reduction_beyond_flexibility == "0"
    assert result.flexibility_citation is not None
    # Keep verbatim amendment instruction as the primary citation.
    assert result.flexibility_citation.document_name == "Amendment No. 10"
    assert "substituting" in result.flexibility_citation.quote
    assert result.flexibility_citation.quote in amendment


def test_ct05_word_amended_eo_citation_is_verbatim_in_named_source() -> None:
    amendment = (
        'This Amendment No. 7 is entered into as of April 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        'A. Section 4.1 is amended by substituting "Customer is liable" for "Customer shall be liable".\n\n'
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    result = run_forecast_scenario(
        _with_amendment(amendment, "Amendment No. 7"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "supported"
    assert result.status == "Exceeds stated flexibility"
    assert result.eo_trigger_met is True
    assert result.combined_eo_value == "USD 9,460.00"
    assert result.eo_citation is not None
    quote = result.eo_citation.quote
    assert quote
    assert quote in amendment or quote in HARBORLINE_BASE
    # Reconstructed conformed §4.1 is not a verbatim quote from either source.
    assert "Customer is liable for Excess and Obsolete unique materials" not in quote
    if quote in amendment:
        assert result.eo_citation.document_name == "Amendment No. 7"
        assert "substituting" in quote
    else:
        assert result.eo_citation.document_name == "Harborline MSA"
        assert quote in HARBORLINE_BASE


def test_ct05_word_sub_preserves_next_line_approval_restriction() -> None:
    """Word-sub on §3.3 must still see the base section's next-line approval condition."""

    restricted_base = HARBORLINE_BASE.replace(
        "without creating NCNR liability.\n",
        "without creating NCNR liability.\nThis right is subject to prior written approval.\n",
    )
    amendment = (
        'This Amendment No. 11 is entered into as of April 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        'A. Section 3.3 is amended by substituting "ten percent (10%)" for "twenty percent (20%)".\n\n'
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    request = AnalysisRequest(
        base_name="Harborline MSA",
        base_text=restricted_base,
        base_filename="harborline_msa.txt",
        amendments=[("Amendment No. 11", amendment, None)],
        amendment_filenames=["synthetic_amendment.txt"],
    )
    result = run_forecast_scenario(
        request,
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.allowed_reduction_units is None
    assert result.forecast_revenue_removed is None
    assert result.combined_eo_value is None
    assert result.eo_trigger_met is None
    assert "conditional" in (result.reason or "").lower()


def test_ct05_other_product_conditional_flex_does_not_block_selected_sku() -> None:
    dual = HARBORLINE_BASE.replace(
        "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "without creating NCNR liability.",
        "3.3 Flexibility. Customer may reduce the forecast for product NW-100 outside the Firm Period by up to "
        "twenty percent (20%) without creating NCNR liability.\n\n"
        "3.4 Alternate Flexibility. Customer may reduce the forecast for product NW-200 outside the Firm Period "
        "by up to ten percent (10%) without creating NCNR liability, subject to prior written approval.",
    )
    supported = run_forecast_scenario(
        _base_only(dual),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert supported.determination == "supported"
    assert supported.status == "Within stated flexibility"
    assert supported.flexibility_percent == "20"
    assert supported.allowed_reduction_units == "2000"
    assert supported.flexibility_citation is not None
    assert supported.flexibility_citation.section == "3.3"

    withheld = run_forecast_scenario(
        _base_only(dual),
        product="NW-200",
        forecast_units=10_000,
        proposed_reduction_units=500,
        timing="outside_firm_period",
    )
    assert withheld.determination == "cannot_be_determined"
    assert withheld.status is None
    assert withheld.allowed_reduction_units is None
    assert "conditional" in (withheld.reason or "").lower()


def test_ct05_manufacturer_liable_eo_withholds_inventory_value() -> None:
    manufacturer_liable = HARBORLINE_BASE.replace(
        "4.1 E&O Liability. Customer shall be liable",
        "4.1 E&O Liability. Manufacturer shall be liable",
    )
    result = run_forecast_scenario(
        _base_only(manufacturer_liable),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "supported"
    assert result.status == "Exceeds stated flexibility"
    assert result.forecast_revenue_removed == "USD 37,200.00"
    assert result.eo_trigger_met is None
    assert result.combined_eo_value is None
    assert result.unique_materials_value is None
    assert result.finished_goods_value is None
    assert result.eo_withheld_reason is not None
    assert "affirmatively assign customer liability" in result.eo_withheld_reason


def test_ct05_manufacturer_may_reduce_cannot_be_determined() -> None:
    manufacturer_flex = HARBORLINE_BASE.replace(
        "3.3 Flexibility. Customer may reduce",
        "3.3 Flexibility. Manufacturer may reduce",
    )
    result = run_forecast_scenario(
        _base_only(manufacturer_flex),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.allowed_reduction_units is None
    assert result.forecast_revenue_removed is None
    assert result.combined_eo_value is None
    assert result.eo_trigger_met is None
    assert "affirmatively grant the customer" in (result.reason or "")


def test_ct05_unapplied_firm_period_section_1_2_cannot_be_determined() -> None:
    amendment = (
        'This Amendment No. 12 is entered into as of April 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. Section 1.2 of the Agreement is amended by increasing the period to one hundred twenty (120) days.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    result = run_forecast_scenario(
        _with_amendment(amendment, "Amendment No. 12"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.allowed_reduction_units is None
    assert result.firm_period_days is None
    assert result.combined_eo_value is None
    assert "was not applied" in (result.reason or "")
    assert "Firm Period" in (result.reason or "")


def test_ct05_unapplied_firm_period_section_3_1_cannot_be_determined() -> None:
    amendment = (
        'This Amendment No. 13 is entered into as of April 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. Section 3.1 of the Agreement is amended by increasing the period to one hundred twenty (120) days.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    result = run_forecast_scenario(
        _with_amendment(amendment, "Amendment No. 13"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.allowed_reduction_units is None
    assert result.firm_period_days is None
    assert result.combined_eo_value is None
    assert "was not applied" in (result.reason or "")
    assert "Firm Period" in (result.reason or "")


def test_ct05_eo_citing_different_flexibility_section_withholds_inventory_value() -> None:
    # §3.4 permits 40% but is not outside-Firm-Period flex, so §3.3 (20%) remains selected.
    # §4.1 cites §3.4 — exceeding §3.3 does not prove the cited §3.4 trigger is met.
    mismatched = HARBORLINE_BASE.replace(
        "without creating NCNR liability.\n",
        "without creating NCNR liability.\n\n"
        "3.4 Annual Flexibility. Customer may reduce the annual forecast by up to forty percent (40%) "
        "without creating NCNR liability.\n",
    ).replace(
        "flexibility in Section 3.3.",
        "flexibility in Section 3.4.",
    )
    result = run_forecast_scenario(
        _base_only(mismatched),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "supported"
    assert result.status == "Exceeds stated flexibility"
    assert result.flexibility_percent == "20"
    assert result.allowed_reduction_units == "2000"
    assert result.reduction_beyond_flexibility == "1000"
    assert result.forecast_revenue_removed == "USD 37,200.00"
    assert result.eo_trigger_met is None
    assert result.combined_eo_value is None
    assert result.unique_materials_value is None
    assert result.finished_goods_value is None
    assert result.eo_withheld_reason is not None
    assert "Section 3.4" in result.eo_withheld_reason
    assert "Section 3.3" in result.eo_withheld_reason


def test_ct05_product_scoped_firm_period_resolves_for_selected_sku() -> None:
    dual_firm = HARBORLINE_BASE.replace(
        "3.1 Firm Period. The first ninety (90) days of each rolling forecast are non-cancellable and "
        "non-returnable (NCNR).",
        "3.1 Firm Period. For product NW-100, the first ninety (90) days of each rolling forecast are "
        "non-cancellable and non-returnable (NCNR).\n\n"
        "3.4 Firm Period NW-200. For product NW-200, the first one hundred twenty (120) days of each "
        "rolling forecast are non-cancellable and non-returnable (NCNR).",
    ).replace(
        '"Firm Period" means the first ninety (90) days of the then-current rolling forecast.',
        '"Firm Period" means, for product NW-100, the first ninety (90) days of the then-current '
        "rolling forecast.",
    )
    result = run_forecast_scenario(
        _base_only(dual_firm),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert result.determination == "supported"
    assert result.status == "Within stated flexibility"
    assert result.firm_period_days == 90
    assert result.allowed_reduction_units == "2000"
    assert result.reason is None


def test_ct05_unrelated_percent_on_unit_flexibility_line_cannot_be_determined() -> None:
    # Unit reduction grant plus an unrelated manufacturer safety-stock percent must not
    # be treated as a 20% customer forecast-reduction allowance.
    unbound = HARBORLINE_BASE.replace(
        "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty "
        "percent (20%) without creating NCNR liability.",
        "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to one "
        "thousand (1000) units without creating NCNR liability. Manufacturer shall retain twenty "
        "percent (20%) of the forecast as safety stock.",
    )
    result = run_forecast_scenario(
        _base_only(unbound),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.allowed_reduction_units is None
    assert result.flexibility_percent is None
    assert result.forecast_revenue_removed is None
    assert result.combined_eo_value is None
    assert result.eo_trigger_met is None
    assert "not bound to the customer's forecast-reduction grant" in (result.reason or "")


def test_ct05_only_if_prior_written_notice_flexibility_cannot_be_determined() -> None:
    conditional = HARBORLINE_BASE.replace(
        "without creating NCNR liability.",
        "without creating NCNR liability only if Customer has given prior written notice.",
    )
    result = run_forecast_scenario(
        _base_only(conditional),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.allowed_reduction_units is None
    assert result.forecast_revenue_removed is None
    assert result.combined_eo_value is None
    assert result.eo_trigger_met is None
    assert "conditional" in (result.reason or "").lower()


def test_ct05_provided_that_prior_written_notice_flexibility_cannot_be_determined() -> None:
    conditional = HARBORLINE_BASE.replace(
        "without creating NCNR liability.",
        "without creating NCNR liability, provided that Customer gives 30 days' prior written notice.",
    )
    result = run_forecast_scenario(
        _base_only(conditional),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.allowed_reduction_units is None
    assert result.combined_eo_value is None
    assert "conditional" in (result.reason or "").lower()


def test_ct05_unless_manufacturer_objects_flexibility_cannot_be_determined() -> None:
    conditional = HARBORLINE_BASE.replace(
        "without creating NCNR liability.",
        "without creating NCNR liability unless Manufacturer objects.",
    )
    result = run_forecast_scenario(
        _base_only(conditional),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.allowed_reduction_units is None
    assert result.combined_eo_value is None
    assert "conditional" in (result.reason or "").lower()


def test_ct05_word_substituted_firm_period_keeps_product_scope() -> None:
    # Both SKUs start at 90 days; an applied §3.4 word substitution changes only NW-200
    # to 120. The amendment instruction names no product, so scope must come from the
    # conformed operative clause — otherwise NW-100 falsely disagrees with 120 days.
    dual_firm = HARBORLINE_BASE.replace(
        "3.1 Firm Period. The first ninety (90) days of each rolling forecast are non-cancellable and "
        "non-returnable (NCNR).",
        "3.1 Firm Period. For product NW-100, the first ninety (90) days of each rolling forecast are "
        "non-cancellable and non-returnable (NCNR).\n\n"
        "3.4 Firm Period NW-200. For product NW-200, the first ninety (90) days of each rolling "
        "forecast are non-cancellable and non-returnable (NCNR).",
    ).replace(
        '"Firm Period" means the first ninety (90) days of the then-current rolling forecast.',
        '"Firm Period" means, for product NW-100, the first ninety (90) days of the then-current '
        "rolling forecast.",
    )
    amendment = (
        'This Amendment No. 20 is entered into as of April 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        'A. Section 3.4 of the Agreement is amended by substituting "one hundred twenty (120)" '
        'for "ninety (90)".\n\n'
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    result = run_forecast_scenario(
        AnalysisRequest(
            base_name="Harborline MSA",
            base_text=dual_firm,
            base_filename="harborline_msa.txt",
            amendments=[("Amendment No. 20", amendment, None)],
            amendment_filenames=["synthetic_amendment.txt"],
        ),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert result.determination == "supported"
    assert result.status == "Within stated flexibility"
    assert result.firm_period_days == 90
    assert result.allowed_reduction_units == "2000"
    assert result.reason is None


def test_ct06_ncnr_purchase_deadline_is_not_firm_period() -> None:
    # PR #52 P2 5078942849: a post-cancellation NCNR purchase deadline must never
    # bind as Firm Period duration when no Firm Period clause remains.
    no_firm = (
        HARBORLINE_BASE.replace(
            '1.2 "Firm Period" means the first ninety (90) days of the then-current rolling forecast.\n\n',
            "",
        ).replace(
            "3.1 Firm Period. The first ninety (90) days of each rolling forecast are "
            "non-cancellable and non-returnable (NCNR).",
            "3.1 NCNR Purchase Deadline. Customer shall purchase all NCNR materials within "
            "ninety (90) days of cancellation.",
        )
    )
    result = run_forecast_scenario(
        _base_only(no_firm),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.firm_period_days is None
    assert result.allowed_reduction_units is None
    assert result.forecast_revenue_removed is None
    assert result.combined_eo_value is None
    assert result.eo_trigger_met is None
    assert "supported clause shape" in (result.reason or "")


def test_ct06_reduction_percent_of_previous_quarter_forecast_cannot_be_determined() -> None:
    # PR #52 P2 5078942856: a percentage of a different baseline must not be applied
    # to the scenario's current forecast.
    other_baseline = HARBORLINE_BASE.replace(
        "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "without creating NCNR liability.",
        "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "of the previous quarter's forecast without creating NCNR liability.",
    )
    result = run_forecast_scenario(
        _base_only(other_baseline),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.allowed_reduction_units is None
    assert result.flexibility_percent is None
    assert result.forecast_revenue_removed is None
    assert result.combined_eo_value is None
    assert "baseline" in (result.reason or "").lower()


def test_ct06_unsupported_reduction_baselines_cannot_be_determined() -> None:
    cases = (
        "of the prior quarter's forecast",
        "of the prior month's forecast",
        "of the annual baseline",
        "of last year's forecast",
    )
    for baseline in cases:
        other = HARBORLINE_BASE.replace(
            "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
            "without creating NCNR liability.",
            "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
            f"{baseline} without creating NCNR liability.",
        )
        result = run_forecast_scenario(
            _base_only(other),
            product="NW-100",
            forecast_units=10_000,
            proposed_reduction_units=1_500,
            timing="outside_firm_period",
        )
        assert result.determination == "cannot_be_determined", baseline
        assert result.allowed_reduction_units is None, baseline
        assert "baseline" in (result.reason or "").lower(), baseline


def test_ct06_supported_current_forecast_baseline_still_binds() -> None:
    cases = (
        "of the current forecast",
        "of the submitted forecast",
        "of the rolling forecast",
        "of the then-current forecast",
        "of the then-current rolling forecast",
        "of the forecast",
    )
    for baseline in cases:
        supported = HARBORLINE_BASE.replace(
            "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
            "without creating NCNR liability.",
            "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
            f"{baseline} without creating NCNR liability.",
        )
        result = run_forecast_scenario(
            _base_only(supported),
            product="NW-100",
            forecast_units=10_000,
            proposed_reduction_units=1_500,
            timing="outside_firm_period",
        )
        assert result.determination == "supported", baseline
        assert result.status == "Within stated flexibility", baseline
        assert result.flexibility_percent == "20", baseline
        assert result.allowed_reduction_units == "2000", baseline
        assert result.reason is None, baseline


def test_ct06_purchase_window_with_firm_period_keyword_still_rejects_alone() -> None:
    # Unsupported shape: day count near "Firm Period" that is still a purchase window,
    # not "first N days of the rolling forecast are NCNR".
    unsupported = (
        HARBORLINE_BASE.replace(
            '1.2 "Firm Period" means the first ninety (90) days of the then-current rolling forecast.\n\n',
            "",
        ).replace(
            "3.1 Firm Period. The first ninety (90) days of each rolling forecast are "
            "non-cancellable and non-returnable (NCNR).",
            "3.1 Firm Period Purchase. Customer shall purchase Firm Period NCNR materials within "
            "ninety (90) days after cancellation.",
        )
    )
    result = run_forecast_scenario(
        _base_only(unsupported),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert result.determination == "cannot_be_determined"
    assert result.firm_period_days is None
    assert "supported clause shape" in (result.reason or "")


def test_ct06_unsupported_firm_period_statement_conflicts_with_supported_shape() -> None:
    # Codex P2 on PR #56: do not drop an unsupported Firm Period duration that
    # conflicts with a remaining supported definition.
    conflicting = HARBORLINE_BASE.replace(
        "3.1 Firm Period. The first ninety (90) days of each rolling forecast are "
        "non-cancellable and non-returnable (NCNR).",
        "3.1 Firm Period. The Firm Period is one hundred twenty (120) days from receipt of each "
        "rolling forecast and is non-cancellable and non-returnable (NCNR).",
    )
    result = run_forecast_scenario(
        _base_only(conflicting),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.firm_period_days is None
    assert result.allowed_reduction_units is None
    assert "supported clause shape" in (result.reason or "")


def test_ct06_additional_unsupported_baseline_grant_withholds() -> None:
    # Codex P2 on PR #56: an extra applicable grant with an unsupported denominator
    # must withhold, not leave the original 20% grant as the only eligible clause.
    dual = HARBORLINE_BASE.replace(
        "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty "
        "percent (20%) without creating NCNR liability.",
        "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty "
        "percent (20%) without creating NCNR liability.\n\n"
        "3.4 Additional Flexibility. Customer may reduce the forecast outside the Firm Period by up "
        "to ten percent (10%) of the previous quarter's forecast without creating NCNR liability.",
    )
    result = run_forecast_scenario(
        _base_only(dual),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert result.determination == "cannot_be_determined"
    assert result.status is None
    assert result.allowed_reduction_units is None
    assert result.flexibility_percent is None
    assert "baseline" in (result.reason or "").lower()


def test_ct06_baseline_bypass_issued_previous_quarter_cannot_be_determined() -> None:
    bypass = HARBORLINE_BASE.replace(
        "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "without creating NCNR liability.",
        "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "of the forecast issued in the previous quarter without creating NCNR liability.",
    )
    result = run_forecast_scenario(
        _base_only(bypass),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert result.determination == "cannot_be_determined"
    assert result.allowed_reduction_units is None
    assert "baseline" in (result.reason or "").lower()


def test_ct06_baseline_bypass_calculated_against_previous_quarter_cannot_be_determined() -> None:
    cases = (
        "calculated against the previous quarter's forecast",
        "based on the previous quarter's forecast",
        "measured against the previous quarter's forecast",
    )
    for phrase in cases:
        bypass = HARBORLINE_BASE.replace(
            "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
            "without creating NCNR liability.",
            "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
            f"{phrase} without creating NCNR liability.",
        )
        result = run_forecast_scenario(
            _base_only(bypass),
            product="NW-100",
            forecast_units=10_000,
            proposed_reduction_units=1_500,
            timing="outside_firm_period",
        )
        assert result.determination == "cannot_be_determined", phrase
        assert result.allowed_reduction_units is None, phrase
        assert "baseline" in (result.reason or "").lower(), phrase


def test_ct06_other_product_unsupported_baseline_does_not_block_selected_sku() -> None:
    # Codex P2 5079449517: defer product-scoped unsupported baseline until the
    # SKU-aware pass so NW-200 wording cannot withhold an NW-100 result.
    dual = HARBORLINE_BASE.replace(
        "3.3 Flexibility. Customer may reduce the forecast outside the Firm Period by up to twenty "
        "percent (20%) without creating NCNR liability.",
        "3.3 Flexibility. Customer may reduce the forecast for product NW-100 outside the Firm Period "
        "by up to twenty percent (20%) without creating NCNR liability.\n\n"
        "3.4 Alternate Flexibility. Customer may reduce the forecast for product NW-200 outside the "
        "Firm Period by up to ten percent (10%) of the previous quarter's forecast without creating "
        "NCNR liability.",
    )
    selected = run_forecast_scenario(
        _base_only(dual),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert selected.determination == "supported"
    assert selected.status == "Within stated flexibility"
    assert selected.flexibility_percent == "20"
    assert selected.allowed_reduction_units == "2000"
    assert selected.reason is None

    other = run_forecast_scenario(
        _base_only(dual),
        product="NW-200",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert other.determination == "cannot_be_determined"
    assert other.allowed_reduction_units is None
    assert "baseline" in (other.reason or "").lower()


def test_ct06_other_product_unsupported_firm_period_does_not_block_selected_sku() -> None:
    # Codex P2 5079449517: product-scoped unsupported Firm Period wording waits
    # for the SKU-aware pass.
    dual = HARBORLINE_BASE.replace(
        "3.1 Firm Period. The first ninety (90) days of each rolling forecast are "
        "non-cancellable and non-returnable (NCNR).",
        "3.1 Firm Period. For product NW-100, the first ninety (90) days of each rolling forecast "
        "are non-cancellable and non-returnable (NCNR).\n\n"
        "3.4 Firm Period NW-200. For product NW-200, the Firm Period is one hundred twenty (120) "
        "days from receipt of each rolling forecast and is non-cancellable and non-returnable "
        "(NCNR).",
    ).replace(
        '"Firm Period" means the first ninety (90) days of the then-current rolling forecast.',
        '"Firm Period" means, for product NW-100, the first ninety (90) days of the then-current '
        "rolling forecast.",
    )
    selected = run_forecast_scenario(
        _base_only(dual),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert selected.determination == "supported"
    assert selected.status == "Within stated flexibility"
    assert selected.firm_period_days == 90
    assert selected.allowed_reduction_units == "2000"
    assert selected.reason is None

    other = run_forecast_scenario(
        _base_only(dual),
        product="NW-200",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert other.determination == "cannot_be_determined"
    assert other.firm_period_days is None
    assert "supported clause shape" in (other.reason or "")


def test_ct06_following_sentence_valuation_based_on_does_not_reject_grant() -> None:
    # Codex P2 5079449523 / regression vs main: a following sentence's "based on"
    # valuation is not the reduction percentage's baseline.
    with_valuation = HARBORLINE_BASE.replace(
        "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "without creating NCNR liability.",
        "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
        "without creating NCNR liability. Finished goods are valued based on the contract price.",
    )
    result = run_forecast_scenario(
        _base_only(with_valuation),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=1_500,
        timing="outside_firm_period",
    )
    assert result.determination == "supported"
    assert result.status == "Within stated flexibility"
    assert result.flexibility_percent == "20"
    assert result.allowed_reduction_units == "2000"
    assert result.reason is None


def test_ct06_reduction_grant_baseline_variants_still_withhold() -> None:
    # Same grant-sentence baseline checks must still fail closed inside the grant.
    cases = (
        "based on the prior quarter's forecast",
        "of the rolling 12-month forecast",
        "measured against the annual plan",
        "of the forecast issued in the previous quarter",
        "calculated against the previous quarter's forecast",
    )
    for phrase in cases:
        other = HARBORLINE_BASE.replace(
            "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
            "without creating NCNR liability.",
            "Customer may reduce the forecast outside the Firm Period by up to twenty percent (20%) "
            f"{phrase} without creating NCNR liability.",
        )
        result = run_forecast_scenario(
            _base_only(other),
            product="NW-100",
            forecast_units=10_000,
            proposed_reduction_units=1_500,
            timing="outside_firm_period",
        )
        assert result.determination == "cannot_be_determined", phrase
        assert result.allowed_reduction_units is None, phrase
        assert "baseline" in (result.reason or "").lower(), phrase


# --- CT-07: standard-materials purchase-window valuation ---

STANDARD_MATERIALS_30_DAY_AMENDMENT = (
    'This Amendment No. 3 is entered into as of May 1, 2025 (the "Amendment Effective Date"), '
    "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
    "A. Section 4.2 of the Agreement is deleted and replaced in its entirety with the following:\n\n"
    "4.2 Standard Materials. Customer shall be liable for Excess and Obsolete standard materials "
    "only when those materials were purchased within thirty (30) days of the forecast demand date.\n\n"
    "E. Except as amended above, the Agreement remains in full force.\n"
)

UNAPPLIED_STANDARD_MATERIALS_AMENDMENT = (
    'This Amendment No. 4 is entered into as of May 15, 2025 (the "Amendment Effective Date"), '
    "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
    # Avoid the word "forecast" so CT-05's flexibility unapplied gate does not fire; this path
    # must withhold only the standard-materials line.
    "A. Section 4.2 of the Agreement is amended by changing the standard-materials purchase window "
    "to forty-five (45) days.\n\n"
    "E. Except as amended above, the Agreement remains in full force.\n"
)


def _harborline_with_amendments(*amendments: tuple[str, str]) -> AnalysisRequest:
    return AnalysisRequest(
        base_name="Harborline MSA",
        base_text=HARBORLINE_BASE,
        base_filename="harborline_msa.txt",
        amendments=[(name, text, None) for name, text in amendments],
        amendment_filenames=[f"synthetic_{index}.txt" for index, _item in enumerate(amendments, start=1)],
    )


def test_ct07_ac1_within_window_at_45_and_60_days() -> None:
    for days in (45, 60):
        result = run_forecast_scenario(
            _with_amendment(HARBORLINE_AMENDMENT),
            product="NW-100",
            forecast_units=10_000,
            proposed_reduction_units=3_000,
            timing="outside_firm_period",
            unique_materials_actual_cost_usd="4500.00",
            finished_goods_units=400,
            standard_materials_actual_cost_usd="3000.00",
            purchase_to_demand_days=days,
        )
        assert result.determination == "supported", days
        assert result.status == "Exceeds stated flexibility", days
        assert result.combined_eo_value == "USD 9,460.00", days
        assert result.unique_materials_value == "USD 4,500.00", days
        assert result.finished_goods_value == "USD 4,960.00", days
        assert result.standard_materials_status == "Within the standard-materials purchase window", days
        assert result.standard_materials_window_days == 60, days
        assert result.standard_materials_value == "USD 3,000.00", days
        assert result.standard_materials_note is None, days
        assert result.standard_materials_withheld_reason is None, days
        assert result.assumption_label == ASSUMPTION_HEADING, days
        assert result.standard_materials_citation is not None, days
        assert result.standard_materials_citation.section == "4.2", days
        assert result.standard_materials_citation.document_name in {
            "Harborline MSA",
            "harborline_msa.txt",
            "Amendment No. 1",
        }, days
        # Never folded into other totals.
        assert result.combined_eo_value != "USD 12,460.00", days


def test_ct07_ac2_outside_window_at_61_and_90_days() -> None:
    for days in (61, 90):
        result = run_forecast_scenario(
            _with_amendment(HARBORLINE_AMENDMENT),
            product="NW-100",
            forecast_units=10_000,
            proposed_reduction_units=3_000,
            timing="outside_firm_period",
            unique_materials_actual_cost_usd="4500.00",
            finished_goods_units=400,
            standard_materials_actual_cost_usd="3000.00",
            purchase_to_demand_days=days,
        )
        assert result.combined_eo_value == "USD 9,460.00", days
        assert result.standard_materials_status == "Outside the standard-materials purchase window", days
        assert result.standard_materials_window_days == 60, days
        assert result.standard_materials_value is None, days
        assert result.standard_materials_note is not None, days
        assert "not met" in result.standard_materials_note.lower(), days
        assert "owes nothing" not in result.standard_materials_note.lower(), days
        assert "owes nothing" not in (result.reason or "").lower(), days


def test_ct07_ac3_controlling_amendment_30_day_window() -> None:
    request = _harborline_with_amendments(
        ("Amendment No. 1", HARBORLINE_AMENDMENT),
        ("Amendment No. 3", STANDARD_MATERIALS_30_DAY_AMENDMENT),
    )
    outside = run_forecast_scenario(
        request,
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
        standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=45,
    )
    assert outside.standard_materials_status == "Outside the standard-materials purchase window"
    assert outside.standard_materials_value is None
    assert outside.standard_materials_window_days == 30
    assert outside.standard_materials_citation is not None
    assert outside.standard_materials_citation.document_name == "Amendment No. 3"

    inside = run_forecast_scenario(
        request,
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
        standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=30,
    )
    assert inside.standard_materials_status == "Within the standard-materials purchase window"
    assert inside.standard_materials_value == "USD 3,000.00"
    assert inside.standard_materials_window_days == 30
    assert inside.standard_materials_citation is not None
    assert inside.standard_materials_citation.document_name == "Amendment No. 3"
    assert inside.standard_materials_citation.section == "4.2"


def test_ct07_ac4_partial_and_unsupported_inputs() -> None:
    # (a) only cost or only days -> both inputs needed
    only_cost = run_forecast_scenario(
        _with_amendment(HARBORLINE_AMENDMENT),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
        standard_materials_actual_cost_usd="3000.00",
    )
    assert only_cost.combined_eo_value == "USD 9,460.00"
    assert only_cost.standard_materials_value is None
    assert only_cost.standard_materials_status is None
    assert only_cost.standard_materials_note is not None
    assert "both" in only_cost.standard_materials_note.lower()

    only_days = run_forecast_scenario(
        _with_amendment(HARBORLINE_AMENDMENT),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
        purchase_to_demand_days=45,
    )
    assert only_days.combined_eo_value == "USD 9,460.00"
    assert only_days.standard_materials_value is None
    assert only_days.standard_materials_note is not None
    assert "both" in only_days.standard_materials_note.lower()

    zero_cost_blank_days = run_forecast_scenario(
        _with_amendment(HARBORLINE_AMENDMENT),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
        standard_materials_actual_cost_usd="0",
    )
    assert zero_cost_blank_days.standard_materials_note is not None
    assert "both" in zero_cost_blank_days.standard_materials_note.lower()

    # (b) both blank -> CT-05 unchanged with not calculated
    blank = run_forecast_scenario(
        _with_amendment(HARBORLINE_AMENDMENT),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
    )
    assert blank.combined_eo_value == "USD 9,460.00"
    assert blank.standard_materials_note == "Standard materials: not calculated"
    assert blank.standard_materials_value is None
    assert blank.standard_materials_status is None
    assert blank.standard_materials_citation is not None
    assert blank.standard_materials_citation.section == "4.2"

    # (c) conditional Section 4.2
    conditional = HARBORLINE_BASE.replace(
        "only when those materials were purchased within sixty (60) days of the forecast demand date.",
        "only when those materials were purchased within sixty (60) days of the forecast demand date "
        "and Manufacturer gives notice within ten (10) days.",
    )
    cond = run_forecast_scenario(
        _base_only(conditional),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
        standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=45,
    )
    assert cond.combined_eo_value == "USD 9,460.00"
    assert cond.standard_materials_value is None
    assert cond.standard_materials_status is None
    assert cond.standard_materials_withheld_reason is not None

    # (d) different reference date
    po_date = HARBORLINE_BASE.replace(
        "of the forecast demand date.",
        "of the purchase order date.",
    )
    other_ref = run_forecast_scenario(
        _base_only(po_date),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
        standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=45,
    )
    assert other_ref.combined_eo_value == "USD 9,460.00"
    assert other_ref.standard_materials_value is None
    assert other_ref.standard_materials_withheld_reason is not None

    # (e) second operative standard-materials clause OR unapplied amendment
    dual = HARBORLINE_BASE.replace(
        "4.2 Standard Materials. Customer shall be liable for Excess and Obsolete standard materials "
        "only when those materials were purchased within sixty (60) days of the forecast demand date.",
        "4.2 Standard Materials. Customer shall be liable for Excess and Obsolete standard materials "
        "only when those materials were purchased within sixty (60) days of the forecast demand date.\n\n"
        "4.3 Alternate Standard Materials. Customer shall be liable for Excess and Obsolete standard "
        "materials only when those materials were purchased within thirty (30) days of the forecast "
        "demand date.",
    )
    second = run_forecast_scenario(
        _base_only(dual),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
        standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=45,
    )
    assert second.combined_eo_value == "USD 9,460.00"
    assert second.standard_materials_value is None
    assert second.standard_materials_withheld_reason is not None
    assert "more than one" in second.standard_materials_withheld_reason.lower()

    unapplied = run_forecast_scenario(
        _with_amendment(UNAPPLIED_STANDARD_MATERIALS_AMENDMENT, "Amendment No. 4"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
        standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=45,
    )
    assert unapplied.combined_eo_value == "USD 9,460.00"
    assert unapplied.standard_materials_value is None
    assert unapplied.standard_materials_withheld_reason is not None
    assert "was not applied" in unapplied.standard_materials_withheld_reason.lower()

    # Codex P1: generic unapplied warning that does not name Section 4.2 still
    # withholds when the amendment text itself touches the purchase window.
    generic_unapplied = (
        'This Amendment No. 4 is entered into as of May 15, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. Section 4.2 of the Agreement is amended as follows: the purchase window is reduced "
        "to thirty (30) days.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    generic = run_forecast_scenario(
        _with_amendment(generic_unapplied, "Amendment No. 4"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
        standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=45,
    )
    assert generic.combined_eo_value == "USD 9,460.00"
    assert generic.standard_materials_value is None
    assert generic.standard_materials_status is None
    assert generic.standard_materials_withheld_reason is not None
    assert "was not applied" in generic.standard_materials_withheld_reason.lower()

    # (f) cedarline unchanged
    cedar = run_forecast_scenario(
        AnalysisRequest(base_name="Cedarline Terms", base_text=CEDARLINE, amendments=[]),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=45,
    )
    assert cedar.determination == "cannot_be_determined"
    assert cedar.status is None
    assert cedar.standard_materials_value is None
    assert cedar.standard_materials_status is None


def test_ct07_ac5_invalid_inputs_http_400() -> None:
    base_doc = {"name": "Harborline MSA", "role": "base", "text": HARBORLINE_BASE}
    for payload in (
        {
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 3000,
            "timing": "outside_firm_period",
            "standard_materials_actual_cost_usd": -1,
            "purchase_to_demand_days": 45,
            "base": base_doc,
        },
        {
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 3000,
            "timing": "outside_firm_period",
            "standard_materials_actual_cost_usd": "1.234",
            "purchase_to_demand_days": 45,
            "base": base_doc,
        },
        {
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 3000,
            "timing": "outside_firm_period",
            "standard_materials_actual_cost_usd": "EUR 3000",
            "purchase_to_demand_days": 45,
            "base": base_doc,
        },
        {
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 3000,
            "timing": "outside_firm_period",
            "standard_materials_actual_cost_usd": "3000.00",
            "purchase_to_demand_days": -1,
            "base": base_doc,
        },
        {
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 3000,
            "timing": "outside_firm_period",
            "standard_materials_actual_cost_usd": "3000.00",
            "purchase_to_demand_days": "45.5",
            "base": base_doc,
        },
        {
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 3000,
            "timing": "outside_firm_period",
            "standard_materials_actual_cost_usd": "3000.00",
            "purchase_to_demand_days": "abc",
            "base": base_doc,
        },
    ):
        response = client.post("/v1/forecast-scenarios", json=payload)
        assert response.status_code == 400, payload
        assert "determination" not in response.json() or response.json().get("determination") is None

    ok_zero = client.post(
        "/v1/forecast-scenarios",
        json={
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 3000,
            "timing": "outside_firm_period",
            "standard_materials_actual_cost_usd": "0.00",
            "purchase_to_demand_days": 0,
            "base": base_doc,
        },
    )
    assert ok_zero.status_code == 200
    body = ok_zero.json()
    assert body["standard_materials_status"] == "Within the standard-materials purchase window"
    assert body["standard_materials_value"] == "USD 0.00"
    assert body["reliance_record"] is False
    assert body["approval"] is False


def test_ct07_ac6_within_flexibility_and_unapplied_pricing() -> None:
    within = run_forecast_scenario(
        _base_only(),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=2_000,
        timing="outside_firm_period",
        standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=45,
    )
    assert within.status == "Within stated flexibility"
    assert within.standard_materials_value is None
    assert within.standard_materials_status is None
    assert within.standard_materials_note is not None
    assert "does not exceed stated flexibility" in within.standard_materials_note.lower()

    priced = run_forecast_scenario(
        _with_amendment(UNAPPLIED_PRICE_AMENDMENT, "Amendment No. 5"),
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
        standard_materials_actual_cost_usd="3000.00",
        purchase_to_demand_days=45,
    )
    assert priced.forecast_revenue_removed is None
    assert priced.finished_goods_value is None
    assert priced.price_withheld_reason is not None
    assert priced.standard_materials_status == "Within the standard-materials purchase window"
    assert priced.standard_materials_value == "USD 3,000.00"


def test_ct07_ac7_no_persistence_and_flags() -> None:
    before_versions = get_repository().versions("ct07-no-store")
    before_audit = get_repository().list_audit()
    response = client.post(
        "/v1/forecast-scenarios",
        json={
            "agreement_key": "ct07-no-store",
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 3000,
            "timing": "outside_firm_period",
            "unique_materials_actual_cost_usd": "4500.00",
            "finished_goods_units": 400,
            "standard_materials_actual_cost_usd": "3000.00",
            "purchase_to_demand_days": 45,
            "base": {"name": "Harborline MSA", "role": "base", "text": HARBORLINE_BASE},
            "amendments": [
                {
                    "name": "Amendment No. 1",
                    "role": "amendment",
                    "text": HARBORLINE_AMENDMENT,
                    "filename": "harborline_amendment_1.txt",
                }
            ],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["reliance_record"] is False
    assert body["approval"] is False
    assert body["standard_materials_value"] == "USD 3,000.00"
    assert get_repository().versions("ct07-no-store") == before_versions
    assert get_repository().list_audit() == before_audit


def _run_ct07_outside_flex(
    request: AnalysisRequest,
    *,
    standard_materials_actual_cost_usd: str | int | bool | None = "3000.00",
    purchase_to_demand_days: str | int | bool | None = 45,
):
    return run_forecast_scenario(
        request,
        product="NW-100",
        forecast_units=10_000,
        proposed_reduction_units=3_000,
        timing="outside_firm_period",
        unique_materials_actual_cost_usd="4500.00",
        finished_goods_units=400,
        standard_materials_actual_cost_usd=standard_materials_actual_cost_usd,
        purchase_to_demand_days=purchase_to_demand_days,
    )


def test_ct07_negated_standard_materials_clause_withholds_value() -> None:
    # Separate section: Customer is not liable for standard materials without approval.
    negated = _run_ct07_outside_flex(
        _base_only(
            HARBORLINE_BASE
            + "\n\n4.3 Standard Materials Exception. Customer shall not be liable for standard "
            "materials purchased without prior written approval.\n"
        )
    )
    assert negated.combined_eo_value == "USD 9,460.00"
    assert negated.standard_materials_value is None
    assert negated.standard_materials_status is None
    assert negated.standard_materials_withheld_reason is not None

    excluded = _run_ct07_outside_flex(
        _base_only(
            HARBORLINE_BASE
            + "\n\n4.3 Standard Materials Exception. Standard materials purchased without prior "
            "written approval are excluded from Customer liability.\n"
        )
    )
    assert excluded.combined_eo_value == "USD 9,460.00"
    assert excluded.standard_materials_value is None
    assert excluded.standard_materials_status is None
    assert excluded.standard_materials_withheld_reason is not None


def test_ct07_unapplied_section_42_window_amendment_withholds_value() -> None:
    amendment = (
        'This Amendment No. 4 is entered into as of May 15, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. Section 4.2 of the Agreement is amended as follows: the purchase window is reduced "
        "to thirty (30) days.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    result = _run_ct07_outside_flex(_with_amendment(amendment, "Amendment No. 4"))
    assert result.combined_eo_value == "USD 9,460.00"
    assert result.standard_materials_value is None
    assert result.standard_materials_status is None
    assert result.standard_materials_window_days is None
    assert result.standard_materials_withheld_reason is not None
    assert "was not applied" in result.standard_materials_withheld_reason.lower()


def test_ct07_unapplied_sm_window_amendment_without_section_number_withholds() -> None:
    # CT-07-AC4 edge: window change that never cites "Section 4.2" must still warn
    # and withhold, rather than silently keeping the unamended 60-day value.
    amendment = (
        'This Amendment No. 4 is entered into as of May 15, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. The standard materials purchase window is reduced to thirty (30) days.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    request = _with_amendment(amendment, "Amendment No. 4")
    analysis = analyze(request)
    assert any(
        "was not applied" in warning.lower() and "Amendment No. 4" in warning
        for warning in analysis.warnings
    ), analysis.warnings
    result = _run_ct07_outside_flex(request)
    assert result.combined_eo_value == "USD 9,460.00"
    assert result.standard_materials_value is None
    assert result.standard_materials_status is None
    assert result.standard_materials_window_days is None
    assert result.standard_materials_withheld_reason is not None
    assert "was not applied" in result.standard_materials_withheld_reason.lower()


def test_ct07_unapplied_sm_window_amendment_wrapped_across_newline_withholds() -> None:
    # Wrapped unsectioned window change must still warn and withhold at 45 days.
    amendment = (
        'This Amendment No. 4 is entered into as of May 15, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. The standard materials purchase window\n"
        "is reduced to thirty (30) days.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    request = _with_amendment(amendment, "Amendment No. 4")
    analysis = analyze(request)
    assert any(
        "was not applied" in warning.lower() and "Amendment No. 4" in warning
        for warning in analysis.warnings
    ), analysis.warnings
    result = _run_ct07_outside_flex(request)
    assert result.combined_eo_value == "USD 9,460.00"
    assert result.standard_materials_value is None
    assert result.standard_materials_status is None
    assert result.standard_materials_window_days is None
    assert result.standard_materials_withheld_reason is not None
    assert "was not applied" in result.standard_materials_withheld_reason.lower()


def test_ct07_unapplied_hyphenated_sm_window_amendment_withholds() -> None:
    # Hyphenated "standard-materials" without a section cite must still warn and withhold.
    amendment = (
        'This Amendment No. 4 is entered into as of May 15, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. The standard-materials purchase window is reduced to thirty (30) days.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    request = _with_amendment(amendment, "Amendment No. 4")
    analysis = analyze(request)
    assert any(
        "was not applied" in warning.lower() and "Amendment No. 4" in warning
        for warning in analysis.warnings
    ), analysis.warnings
    result = _run_ct07_outside_flex(request)
    assert result.combined_eo_value == "USD 9,460.00"
    assert result.standard_materials_value is None
    assert result.standard_materials_status is None
    assert result.standard_materials_window_days is None
    assert result.standard_materials_withheld_reason is not None
    assert "was not applied" in result.standard_materials_withheld_reason.lower()


def test_ct07_bool_standard_materials_inputs_are_rejected() -> None:
    request = _base_only()
    for bad in (
        {"standard_materials_actual_cost_usd": True, "purchase_to_demand_days": 45},
        {"standard_materials_actual_cost_usd": False, "purchase_to_demand_days": 45},
        {"standard_materials_actual_cost_usd": "3000.00", "purchase_to_demand_days": True},
        {"standard_materials_actual_cost_usd": "3000.00", "purchase_to_demand_days": False},
    ):
        with pytest.raises(ValueError):
            _run_ct07_outside_flex(
                request,
                standard_materials_actual_cost_usd=bad["standard_materials_actual_cost_usd"],
                purchase_to_demand_days=bad["purchase_to_demand_days"],
            )

    base_doc = {"name": "Harborline MSA", "role": "base", "text": HARBORLINE_BASE}
    for payload in (
        {
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 3000,
            "timing": "outside_firm_period",
            "standard_materials_actual_cost_usd": True,
            "purchase_to_demand_days": 45,
            "base": base_doc,
        },
        {
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 3000,
            "timing": "outside_firm_period",
            "standard_materials_actual_cost_usd": False,
            "purchase_to_demand_days": 45,
            "base": base_doc,
        },
        {
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 3000,
            "timing": "outside_firm_period",
            "standard_materials_actual_cost_usd": "3000.00",
            "purchase_to_demand_days": True,
            "base": base_doc,
        },
        {
            "product": "NW-100",
            "forecast_units": 10000,
            "proposed_reduction_units": 3000,
            "timing": "outside_firm_period",
            "standard_materials_actual_cost_usd": "3000.00",
            "purchase_to_demand_days": False,
            "base": base_doc,
        },
    ):
        response = client.post("/v1/forecast-scenarios", json=payload)
        assert response.status_code in (400, 422), payload
        body = response.json()
        assert body.get("standard_materials_value") is None
        assert body.get("determination") is None
