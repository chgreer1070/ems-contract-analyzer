"""CT-03: optional typed quarter-end for undated quarterly E&O notice counting."""

from __future__ import annotations

from pathlib import Path

import pytest

from contracttwin.pipeline import AnalysisRequest, analyze

FIXTURES = Path(__file__).parent / "fixtures"


def _harborline_base() -> str:
    return (FIXTURES / "harborline_msa.txt").read_text(encoding="utf8")


def _harborline_amendment() -> str:
    return (FIXTURES / "harborline_amendment_1.txt").read_text(encoding="utf8")


def test_ct03_ac1_harborline_base_with_typed_quarter_end_counts_as_assumption() -> None:
    result = analyze(
        AnalysisRequest(
            base_name="Harborline MSA",
            base_text=_harborline_base(),
            amendments=[],
            typed_quarter_end="2025-06-30",
        )
    )
    assumed = [entry for entry in result.calendar if entry.date == "2025-07-21"]
    assert len(assumed) == 1
    entry = assumed[0]
    assert entry.kind == "assumption"
    assert entry.domain == "excess_and_obsolete"
    assert "Your date, not from the contract" in entry.description
    assert "2025-06-30" in entry.description
    assert "15 business days" in entry.description
    assert "Your date, not from the contract" in entry.basis
    quotes = [citation.quote for citation in entry.citations]
    assert any("15" in quote and "business days" in quote and "calendar quarter" in quote for quote in quotes)
    assert any("Business Day" in quote for quote in quotes)
    assert not any(fact.kind == "assumption" and "2025-06-30" in fact.statement for fact in result.facts)
    # Typed date must not be written into stored document records or their source text.
    assert all("2025-06-30" not in document.name for document in result.documents)
    assert "2025-06-30" not in _harborline_base()


def test_ct03_ac2_harborline_base_without_typed_date_stays_undated() -> None:
    result = analyze(
        AnalysisRequest(
            base_name="Harborline MSA",
            base_text=_harborline_base(),
            amendments=[],
        )
    )
    eo = [entry for entry in result.calendar if entry.domain == "excess_and_obsolete"]
    assert eo
    assert not any(entry.date for entry in eo)
    assert any(
        entry.date is None and "cannot be determined" in entry.description and "does not list every quarter-end" in entry.basis
        for entry in eo
    )


def test_ct03_ac3_named_quarter_end_beats_typed_date() -> None:
    result = analyze(
        AnalysisRequest(
            base_name="Harborline MSA",
            base_text=_harborline_base(),
            amendments=[("Amendment No. 1", _harborline_amendment(), "2025-03-01")],
            typed_quarter_end="2025-09-30",
        )
    )
    dated = [entry for entry in result.calendar if entry.domain == "excess_and_obsolete" and entry.date]
    assert len(dated) == 1
    assert dated[0].date == "2025-07-14"
    assert dated[0].kind == "inference"
    assert not any(entry.date and "2025-09-30" in entry.description for entry in result.calendar)
    assert any(
        "typed quarter-end 2025-09-30 was not used" in warning and "names the quarter-end" in warning
        for warning in result.warnings
    )


def test_ct03_ac5_guards_still_block_typed_quarter_end() -> None:
    missing_meaning = """1. Notices

1.1 E&O Notice. Customer shall give written notice of claimed Excess and Obsolete inventory no later than ten (10) business days after June 30, 2025.
"""
    missing = analyze(
        AnalysisRequest(
            base_name="Missing business day",
            base_text=missing_meaning,
            amendments=[],
            typed_quarter_end="2025-06-30",
        )
    )
    assert not any(entry.date for entry in missing.calendar if entry.domain in {"excess_and_obsolete", "notice"})
    assert any(
        entry.date is None and "business-day meaning is missing" in entry.description
        for entry in missing.calendar
    )
    assert any("typed quarter-end 2025-06-30 was not used" in warning for warning in missing.warnings)

    holidays = """1. Definitions

1.1 "Business Day" means any day other than a Saturday, Sunday, or public holiday.

2. Notices

2.1 E&O Notice. Customer shall give written notice of claimed Excess and Obsolete inventory no later than ten (10) business days after June 30, 2025.
"""
    blocked = analyze(
        AnalysisRequest(
            base_name="Holidays without list",
            base_text=holidays,
            amendments=[],
            typed_quarter_end="2025-06-30",
        )
    )
    assert not any(entry.date for entry in blocked.calendar if entry.domain in {"excess_and_obsolete", "notice"})
    assert any(
        entry.date is None and "excludes holidays but does not list them" in entry.description
        for entry in blocked.calendar
    )


def test_invalid_typed_quarter_end_is_rejected() -> None:
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        analyze(
            AnalysisRequest(
                base_name="Harborline MSA",
                base_text=_harborline_base(),
                amendments=[],
                typed_quarter_end="06/30/2025",
            )
        )


def test_typed_quarter_end_changes_analysis_id() -> None:
    base = _harborline_base()
    without = analyze(AnalysisRequest(base_name="Harborline MSA", base_text=base, amendments=[]))
    with_typed = analyze(
        AnalysisRequest(
            base_name="Harborline MSA",
            base_text=base,
            amendments=[],
            typed_quarter_end="2025-06-30",
        )
    )
    assert without.analysis_id != with_typed.analysis_id
