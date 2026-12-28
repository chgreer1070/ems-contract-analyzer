"""CT-04 annual price-increase scenario: arithmetic, guards, and no persistence."""

from __future__ import annotations

from fastapi.testclient import TestClient

from contracttwin.api import app, get_repository
from contracttwin.pipeline import AnalysisRequest
from contracttwin.price_scenario import ASSUMPTION_HEADING, SCENARIO_NOTE, run_price_scenario

from .conftest import API_HEADERS, read_fixture

client = TestClient(app, headers=API_HEADERS)

HARBORLINE_BASE = read_fixture("harborline_msa.txt")
HARBORLINE_AMENDMENT = read_fixture("harborline_amendment_1.txt")

PREAMBLE = (
    'This Contract Manufacturing Services Agreement (the "Agreement") is entered into as of '
    'January 15, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. ("Customer") '
    'and Harborline Manufacturing, LLC ("Manufacturer").\n'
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


def test_ct04_ac1_harborline_base_two_and_three_percent_within_cap() -> None:
    two = run_price_scenario(_base_only(), product="NW-100", proposed_increase_percent="2")
    assert two.determination == "supported"
    assert two.status == "Within stated cap"
    assert two.contract_unit_price == "USD 12.40"
    assert two.proposed_unit_price == "USD 12.6480"
    assert two.maximum_unit_price == "USD 12.7720"
    assert two.cap_percent == "3"
    assert two.proposed_revenue_increase is None
    assert two.revenue_increase_at_cap is None
    assert two.amount_above_cap is None
    assert two.assumption_label == ASSUMPTION_HEADING
    assert two.scenario_note == SCENARIO_NOTE
    assert two.price_citation is not None
    assert two.price_citation.section == "2.1"
    assert "USD 12.40 per unit" in two.price_citation.quote
    assert two.cap_citation is not None
    assert two.cap_citation.section == "2.3"
    assert "prior unit price" in two.cap_citation.quote
    assert two.reliance_record is False
    assert two.approval is False

    three = run_price_scenario(_base_only(), product="NW-100", proposed_increase_percent="3")
    assert three.status == "Within stated cap"
    assert three.proposed_unit_price == "USD 12.7720"
    assert three.maximum_unit_price == "USD 12.7720"
    assert three.difference == "USD 0.0000"


def test_ct04_ac2_five_percent_with_and_without_quantity() -> None:
    with_qty = run_price_scenario(
        _with_amendment(HARBORLINE_AMENDMENT),
        product="NW-100",
        proposed_increase_percent="5",
        quantity=10_000,
    )
    assert with_qty.determination == "supported"
    assert with_qty.status == "Exceeds stated cap"
    assert with_qty.proposed_unit_price == "USD 13.0200"
    assert with_qty.proposed_revenue_increase == "USD 6,200.00"
    assert with_qty.revenue_increase_at_cap == "USD 3,720.00"
    assert with_qty.amount_above_cap == "USD 2,480.00"

    without_qty = run_price_scenario(
        _with_amendment(HARBORLINE_AMENDMENT),
        product="NW-100",
        proposed_increase_percent="5",
    )
    assert without_qty.status == "Exceeds stated cap"
    assert without_qty.proposed_unit_price == "USD 13.0200"
    assert without_qty.proposed_revenue_increase is None
    assert without_qty.revenue_increase_at_cap is None
    assert without_qty.amount_above_cap is None
    assert without_qty.quantity is None


def test_ct04_ac3_amendments_control_cap_and_price() -> None:
    lower_cap = (
        'This Amendment No. 2 is entered into as of April 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. Section 2.3 of the Agreement is deleted and replaced in its entirety with the following:\n\n"
        "2.3 Adjustment Cap. Any annual price adjustment shall not exceed two percent (2%) of the prior unit price.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    capped = run_price_scenario(_with_amendment(lower_cap, "Amendment No. 2"), product="NW-100", proposed_increase_percent="3")
    assert capped.status == "Exceeds stated cap"
    assert capped.maximum_unit_price == "USD 12.6480"
    assert capped.cap_percent == "2"
    assert capped.cap_citation is not None
    assert capped.cap_citation.document_name == "Amendment No. 2"
    assert "two percent (2%)" in capped.cap_citation.quote

    new_price = (
        'This Amendment No. 3 is entered into as of May 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. Section 2.1 of the Agreement is deleted and replaced in its entirety with the following:\n\n"
        "2.1 Unit Prices. The unit price for product NW-100 is USD 12.00 per unit.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    priced = run_price_scenario(_with_amendment(new_price, "Amendment No. 3"), product="NW-100", proposed_increase_percent="3")
    assert priced.status == "Within stated cap"
    assert priced.contract_unit_price == "USD 12.00"
    assert priced.proposed_unit_price == "USD 12.3600"
    assert priced.price_citation is not None
    assert priced.price_citation.document_name == "Amendment No. 3"


def test_ct04_ac4_unsupported_variants_cannot_be_determined() -> None:
    # (a) Section 2.3 removed
    no_cap = HARBORLINE_BASE.replace(
        "2.3 Adjustment Cap. Any annual price adjustment shall not exceed three percent (3%) of the prior unit price.\n\n",
        "",
    )
    a = run_price_scenario(_base_only(no_cap), product="NW-100", proposed_increase_percent="2")
    assert a.determination == "cannot_be_determined"
    assert a.status is None
    assert a.contract_unit_price is None
    assert a.proposed_unit_price is None
    assert a.maximum_unit_price is None
    assert a.difference is None
    assert "No operative annual price adjustment cap" in (a.reason or "")

    # (b) second operative 5% cap in another section
    dual_cap = HARBORLINE_BASE.replace(
        "2.4 Price Notice.",
        "2.35 Alternate Cap. Any annual price adjustment shall not exceed five percent (5%) of the prior unit price.\n\n"
        "2.4 Price Notice.",
    )
    b = run_price_scenario(_base_only(dual_cap), product="NW-100", proposed_increase_percent="2")
    assert b.determination == "cannot_be_determined"
    assert "More than one operative annual price adjustment cap" in (b.reason or "")
    assert b.proposed_unit_price is None

    # (c) tiered Section 2.1
    tiered = HARBORLINE_BASE.replace(
        "2.1 Unit Prices. The unit price for product NW-100 is USD 12.40 per unit.",
        "2.1 Unit Prices. The unit price for product NW-100 is USD 12.40 per unit for orders of 1,000+ units.",
    )
    c = run_price_scenario(_base_only(tiered), product="NW-100", proposed_increase_percent="2")
    assert c.determination == "cannot_be_determined"
    assert "conditional or tiered" in (c.reason or "").lower() or "No operative unit price" in (c.reason or "")
    assert c.status is None
    assert c.proposed_unit_price is None

    # (d) conditional Section 2.3
    conditional = HARBORLINE_BASE.replace(
        "Any annual price adjustment shall not exceed three percent (3%) of the prior unit price.",
        "Any annual price adjustment shall not exceed three percent (3%) of the prior unit price unless Customer agrees otherwise.",
    )
    d = run_price_scenario(_base_only(conditional), product="NW-100", proposed_increase_percent="2")
    assert d.determination == "cannot_be_determined"
    assert "conditional" in (d.reason or "").lower()
    assert d.proposed_unit_price is None

    # (e) unapplied pricing-schedule amendment
    schedule = (
        'This Amendment No. 4 is entered into as of June 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. Schedule A (Pricing) is amended and replaced with the pricing list attached hereto.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    e = run_price_scenario(_with_amendment(schedule, "Amendment No. 4"), product="NW-100", proposed_increase_percent="2")
    assert e.determination == "cannot_be_determined"
    assert "pricing-schedule amendment was not applied" in (e.reason or "")
    assert e.proposed_unit_price is None

    # (f) bare $ price or price per thousand
    bare = HARBORLINE_BASE.replace(
        "The unit price for product NW-100 is USD 12.40 per unit.",
        "The unit price for product NW-100 is $12.40 per unit.",
    )
    f_bare = run_price_scenario(_base_only(bare), product="NW-100", proposed_increase_percent="2")
    assert f_bare.determination == "cannot_be_determined"
    assert "not an unconditional USD per-unit price" in (f_bare.reason or "")

    per_thousand = HARBORLINE_BASE.replace(
        "The unit price for product NW-100 is USD 12.40 per unit.",
        "The unit price for product NW-100 is USD 12.40 per thousand.",
    )
    f_thou = run_price_scenario(_base_only(per_thousand), product="NW-100", proposed_increase_percent="2")
    assert f_thou.determination == "cannot_be_determined"
    assert "not an unconditional USD per-unit price" in (f_thou.reason or "")


def test_ct04_review_guards_wrapped_cap_product_scope_unapplied_price_and_rounding() -> None:
    wrapped = HARBORLINE_BASE.replace(
        "2.3 Adjustment Cap. Any annual price adjustment shall not exceed three percent (3%) of the prior unit price.",
        "2.3 Adjustment Cap. Any annual price adjustment shall not exceed three percent (3%) of the prior unit price\n"
        "unless Customer agrees otherwise.",
    )
    wrapped_result = run_price_scenario(_base_only(wrapped), product="NW-100", proposed_increase_percent="2")
    assert wrapped_result.determination == "cannot_be_determined"
    assert "conditional" in (wrapped_result.reason or "").lower()
    assert wrapped_result.proposed_unit_price is None

    other_product_cap = HARBORLINE_BASE.replace(
        "Any annual price adjustment shall not exceed three percent (3%) of the prior unit price.",
        "Any annual price adjustment for product NW-200 shall not exceed three percent (3%) of the prior unit price.",
    )
    scoped = run_price_scenario(_base_only(other_product_cap), product="NW-100", proposed_increase_percent="2")
    assert scoped.determination == "cannot_be_determined"
    assert "does not apply to product NW-100" in (scoped.reason or "")
    assert scoped.proposed_unit_price is None

    unapplied_price = (
        'This Amendment No. 5 is entered into as of June 1, 2025 (the "Amendment Effective Date"), '
        "by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.\n\n"
        "A. Section 2.1 of the Agreement is amended by increasing the unit price for product NW-100 to USD 20.00 per unit.\n\n"
        "E. Except as amended above, the Agreement remains in full force.\n"
    )
    stale = run_price_scenario(
        _with_amendment(unapplied_price, "Amendment No. 5"),
        product="NW-100",
        proposed_increase_percent="2",
    )
    assert stale.determination == "cannot_be_determined"
    assert "was not applied" in (stale.reason or "")
    assert stale.contract_unit_price is None
    assert stale.proposed_unit_price is None

    just_over = run_price_scenario(_base_only(), product="NW-100", proposed_increase_percent="3.0001")
    assert just_over.determination == "supported"
    assert just_over.status == "Exceeds stated cap"
    assert just_over.maximum_unit_price == "USD 12.7720"


def test_ct04_ac6_price_scenario_endpoint_does_not_persist_or_audit() -> None:
    before_versions = get_repository().versions("ct04-no-store")
    before_audit = get_repository().list_audit()
    response = client.post(
        "/v1/price-scenarios",
        json={
            "agreement_key": "ct04-no-store",
            "product": "NW-100",
            "proposed_increase_percent": "2",
            "base": {"name": "Harborline MSA", "role": "base", "text": HARBORLINE_BASE, "filename": "harborline_msa.txt"},
            "amendments": [],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["determination"] == "supported"
    assert body["status"] == "Within stated cap"
    assert body["proposed_unit_price"] == "USD 12.6480"
    assert body["reliance_record"] is False
    assert body["approval"] is False
    assert body["assumption_label"] == ASSUMPTION_HEADING
    assert get_repository().versions("ct04-no-store") == before_versions
    assert get_repository().list_audit() == before_audit


def test_ct04_api_rejects_bad_quantity_and_unknown_product() -> None:
    bad_qty = client.post(
        "/v1/price-scenarios",
        json={
            "product": "NW-100",
            "proposed_increase_percent": "2",
            "quantity": 0,
            "base": {"name": "Harborline MSA", "role": "base", "text": HARBORLINE_BASE},
        },
    )
    assert bad_qty.status_code == 400

    unknown = client.post(
        "/v1/price-scenarios",
        json={
            "product": "NW-999",
            "proposed_increase_percent": "2",
            "base": {"name": "Harborline MSA", "role": "base", "text": HARBORLINE_BASE},
        },
    )
    assert unknown.status_code == 400
    assert "Unknown product" in unknown.json()["detail"]
