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
