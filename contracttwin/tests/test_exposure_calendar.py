"""Dollar impacts stay blank unless the text states the amount. Dates follow the text."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from contracttwin.ingest import extract_upload
from contracttwin.pipeline import AnalysisRequest, analyze


def test_stated_inventory_amount_is_the_only_supported_impact() -> None:
    text = """1. Inventory

1.1 Liability. Customer shall pay an Excess and Obsolete exposure of USD 10000.00 for the named program.
"""
    result = analyze(AnalysisRequest(base_name="Stated amount", base_text=text, amendments=[]))
    domains = {item.domain: item for item in result.exposure.domains}
    inventory = next(impact for impact in domains["excess_and_obsolete"].impacts if impact.area == "inventory")
    assert inventory.determination == "supported"
    assert inventory.kind == "fact"
    assert inventory.amount == "10000.00"
    assert inventory.currency == "USD"
    assert inventory.citations
    assert "USD 10000.00" in inventory.citations[0].quote
    for impact in domains["excess_and_obsolete"].impacts:
        if impact.area != "inventory":
            assert impact.determination == "cannot_be_determined"
            assert "cannot be determined" in impact.summary
    for impact in domains["pricing"].impacts:
        assert impact.determination == "cannot_be_determined"


def test_february_29_anniversary_is_labeled_as_an_assumption() -> None:
    text = """LEAP AGREEMENT

This Leap Agreement is entered into as of February 29, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.

The initial term begins on the Effective Date and continues until March 1, 2025.

1. Pricing

1.1 Price Notice. Manufacturer shall give written notice at least sixty (60) days before each anniversary of the Effective Date before an annual price adjustment may take effect.
"""
    result = analyze(AnalysisRequest(base_name="Leap", base_text=text, amendments=[]))
    assumptions = [fact for fact in result.facts if fact.kind == "assumption"]
    assert len(assumptions) == 1
    assert "February 28" in assumptions[0].statement
    assert assumptions[0].citations
    assert "February 29, 2024" in assumptions[0].citations[0].quote
    dated = {entry.date for entry in result.calendar}
    assert "2025-02-28" in dated
    assert "2024-12-30" in dated
    notice = next(entry for entry in result.calendar if entry.date == "2024-12-30")
    assert assumptions[0].id in notice.depends_on


def test_a_boxed_or_footnote_notice_keeps_its_place_on_derived_deadlines() -> None:
    notice = (
        "Manufacturer shall give written notice at least sixty (60) days before each anniversary "
        "of the Effective Date before an annual price adjustment may take effect."
    )
    preamble = """This Agreement is entered into as of January 15, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.

The initial term begins on the Effective Date and continues until January 15, 2026.
"""
    cases = (
        (f"[text box] {notice}", "Text box in section 1"),
        (f"[footnote 1] {notice}", "Footnote 1"),
    )
    for labeled, place in cases:
        text = f"{preamble}\n1. Pricing\n\n{labeled}\n"
        result = analyze(AnalysisRequest(base_name="Boxed notice", base_text=text, amendments=[]))
        source = next(fact for fact in result.facts if fact.attributes.get("notice_days_before_anniversary") == 60)
        assert source.section == "1"
        assert source.citations[0].section == place
        assert source.citations[0].quote == notice
        derived = [
            fact
            for fact in result.facts
            if fact.kind == "inference" and any(item.quote == notice for item in fact.citations)
        ]
        assert derived, place
        for fact in derived:
            assert fact.section == "1", place
            cited = next(item for item in fact.citations if item.quote == notice)
            assert cited.section == place
            assert cited.quote == notice
        for entry in result.calendar:
            for citation in entry.citations:
                if citation.quote == notice:
                    assert citation.section == place


def test_a_preamble_text_box_date_names_the_box_and_derived_deadlines_keep_it() -> None:
    """A date in a text box before the first numbered heading is still a preamble date.

    The citation names the box and quotes only its words. A counted deadline
    keeps that same place. Synthetic sentences only.
    """

    effective = 'This Agreement is entered into as of January 1, 2026 (the "Effective Date").'
    term = "The initial term begins on the Effective Date and continues until January 1, 2028."
    notice = (
        "Manufacturer shall give written notice at least sixty (60) days before each anniversary "
        "of the Effective Date before an annual price adjustment may take effect."
    )
    cases = (
        (f"[text box] {effective}", f"[text box] {term}", "Text box in section Preamble"),
        (f"[text box] [text box] {effective}", f"[text box] [text box] {term}", "Text box in section Preamble"),
        (f"[footnote 2] {effective}", f"[footnote 2] {term}", "Footnote 2"),
        (effective, term, "Preamble"),
    )
    for effective_line, term_line, place in cases:
        text = f"{effective_line}\n{term_line}\n1. Pricing\n\n{notice}\n"
        result = analyze(AnalysisRequest(base_name="Preamble box date", base_text=text, amendments=[]))
        dated = {
            fact.attributes.get("date_role"): fact
            for fact in result.facts
            if fact.attributes.get("date_role") in {"agreement_effective", "term_end"}
        }
        assert set(dated) == {"agreement_effective", "term_end"}, place
        assert dated["agreement_effective"].section == "Preamble"
        assert dated["term_end"].section == "Preamble"
        assert dated["agreement_effective"].citations[0].section == place
        assert dated["term_end"].citations[0].section == place
        assert dated["agreement_effective"].citations[0].quote == effective
        assert dated["term_end"].citations[0].quote == term
        assert "[text box]" not in dated["agreement_effective"].citations[0].quote
        assert "[footnote" not in dated["agreement_effective"].citations[0].quote
        inherited = [
            citation
            for fact in result.facts
            for citation in fact.citations
            if citation.quote in {effective, term}
        ]
        inherited.extend(
            citation
            for entry in result.calendar
            for citation in entry.citations
            if citation.quote in {effective, term}
        )
        assert inherited, place
        for citation in inherited:
            assert citation.section == place
            assert citation.quote in {effective, term}
        notice_fact = next(fact for fact in result.facts if fact.attributes.get("notice_days_before_anniversary") == 60)
        assert notice_fact.section == "1"
        assert notice_fact.citations[0].section == "1"
        assert notice_fact.citations[0].quote == notice

    extracted = extract_upload("synthetic-preamble-box.docx", _preamble_date_box(effective, term))
    assert f"[text box] {effective}" in extracted.text.splitlines()
    assert extracted.text.index(effective) < extracted.text.index("1. Pricing")
    read = analyze(AnalysisRequest(base_name="Word preamble box", base_text=extracted.text, amendments=[]))
    word_date = next(fact for fact in read.facts if fact.attributes.get("date_role") == "agreement_effective")
    assert word_date.section == "Preamble"
    assert word_date.citations[0].section == "Text box in section Preamble"
    assert word_date.citations[0].quote == effective
    assert word_date.citations[0].quote in extracted.text


def test_a_text_box_with_no_numbered_heading_is_not_called_section_1() -> None:
    """A date box in a file with no numbered headings stays in the preamble.

    The citation does not invent section 1. Synthetic sentences only.
    """

    effective = 'This Agreement is entered into as of January 1, 2026 (the "Effective Date").'
    term = "The initial term begins on the Effective Date and continues until January 1, 2028."
    text = f"[text box] {effective}\n[text box] {term}\n"
    result = analyze(AnalysisRequest(base_name="No numbered headings", base_text=text, amendments=[]))
    dated = {
        fact.attributes.get("date_role"): fact
        for fact in result.facts
        if fact.attributes.get("date_role") in {"agreement_effective", "term_end"}
    }
    assert set(dated) == {"agreement_effective", "term_end"}
    for fact in dated.values():
        assert fact.section == "Preamble"
        assert fact.citations[0].section == "Text box in section Preamble"
        assert fact.citations[0].section != "Text box in section 1"
    extracted = extract_upload("synthetic-no-heading-box.docx", _preamble_date_box(effective, term, heading=False))
    assert "1. Pricing" not in extracted.text
    assert extracted.text.splitlines() == [f"[text box] {effective}", f"[text box] {term}"]
    read = analyze(AnalysisRequest(base_name="Word file with no numbered headings", base_text=extracted.text, amendments=[]))
    word_date = next(fact for fact in read.facts if fact.attributes.get("date_role") == "agreement_effective")
    assert word_date.section == "Preamble"
    assert word_date.citations[0].section == "Text box in section Preamble"
    assert word_date.citations[0].quote == effective
    assert "Text box in section 1" not in {citation.section for fact in read.facts for citation in fact.citations}


def _preamble_date_box(effective: str, term: str, *, heading: bool = True) -> bytes:
    """A made-up Word file. The date sentences sit in a text box, before section 1 when a heading is included."""

    def xml(value: str) -> str:
        return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")

    def boxed(value: str) -> str:
        return (
            "<w:p><w:r><w:drawing><w:txbxContent><w:p><w:r><w:t>"
            f"{xml(value)}</w:t></w:r></w:p></w:txbxContent></w:drawing></w:r></w:p>"
        )

    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    {boxed(effective)}
    {boxed(term)}
    {"<w:p><w:r><w:t>1. Pricing</w:t></w:r></w:p>" if heading else ""}
  </w:body>
</w:document>
"""
    buffer = BytesIO()
    with ZipFile(buffer, "w") as package:
        package.writestr("word/document.xml", document)
    return buffer.getvalue()


def test_business_day_date_is_not_counted_when_the_meaning_is_missing() -> None:
    text = """1. Notices

1.1 E&O Notice. Customer shall give written notice no later than ten (10) business days after June 30, 2025.
"""
    result = analyze(AnalysisRequest(base_name="Undefined business day", base_text=text, amendments=[]))
    assert not any(entry.date == "2025-07-14" for entry in result.calendar)
    assert any(entry.date is None and "cannot be determined" in entry.description for entry in result.calendar)


_TERM_PREAMBLE = """TERM AGREEMENT

This Agreement is entered into as of January 15, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.

The initial term begins on the Effective Date and continues until January 14, 2027.
"""

_NO_TERM_END_PREAMBLE = """TERM AGREEMENT

This Agreement is entered into as of January 15, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.
"""


def _calendar_for(text: str):
    result = analyze(AnalysisRequest(base_name="Notice periods", base_text=text, amendments=[]))
    return result


def _entries_citing(result, words: str):
    return [entry for entry in result.calendar if any(words in citation.quote for citation in entry.citations)]


def test_termination_notice_tied_to_the_stated_term_end_is_dated() -> None:
    clause = (
        "4.1 Non-Renewal. Either party may terminate this Agreement by written notice at least "
        "ninety (90) days before the expiration of the then-current term."
    )
    result = _calendar_for(f"{_TERM_PREAMBLE}\n4. Termination\n\n{clause}\n")
    entries = _entries_citing(result, "4.1 Non-Renewal")
    # The sentence yields a termination fact and a general notice fact. Only one entry is kept.
    assert len(entries) == 1
    entry = entries[0]
    assert entry.date == "2026-10-16"
    assert entry.kind == "inference"
    assert entry.domain == "termination"
    assert entry.operative is True
    assert "90 days before" in entry.description
    assert "renewal term" in entry.basis
    quotes = [citation.quote for citation in entry.citations]
    assert clause in quotes
    assert any("January 14, 2027" in quote for quote in quotes)
    source = next(fact for fact in result.facts if fact.attributes.get("termination_notice_days") == 90)
    term_end = next(fact for fact in result.facts if fact.attributes.get("date_role") == "term_end")
    assert entry.depends_on == [source.id, term_end.id]
    derived = [fact for fact in result.facts if fact.attributes.get("date_role") == "termination_notice"]
    assert len(derived) == 1
    assert derived[0].kind == "inference"
    assert derived[0].attributes["date"] == "2026-10-16"


def test_termination_notice_before_a_chosen_termination_date_stays_undated() -> None:
    clause = (
        "4.1 Convenience. Either party may terminate this Agreement for convenience by written notice "
        "at least ninety (90) days before the termination date."
    )
    result = _calendar_for(f"{_TERM_PREAMBLE}\n4. Termination\n\n{clause}\n")
    entries = _entries_citing(result, "4.1 Convenience")
    assert len(entries) == 1
    entry = entries[0]
    assert entry.date is None
    assert entry.kind == "fact"
    assert entry.domain == "termination"
    assert "90 days" in entry.description
    assert "no calendar date can be determined" in entry.description
    assert entry.citations[0].quote == clause


def test_term_end_notice_without_a_stated_term_end_stays_undated() -> None:
    clause = (
        "4.1 Non-Renewal. Either party may terminate this Agreement by written notice at least "
        "ninety (90) days before the expiration of the initial term."
    )
    result = _calendar_for(f"{_NO_TERM_END_PREAMBLE}\n4. Termination\n\n{clause}\n")
    entries = _entries_citing(result, "4.1 Non-Renewal")
    assert len(entries) == 1
    assert entries[0].date is None
    assert "does not state when the term ends" in entries[0].description
    assert not any(fact.attributes.get("date_role") == "termination_notice" for fact in result.facts)


def test_end_of_life_notice_tied_to_the_stated_term_end_is_dated() -> None:
    clause = (
        "5.2 End of Life. Manufacturer shall give written notice of end-of-life at least one hundred eighty (180) "
        "days before the expiration of the initial term."
    )
    result = _calendar_for(f"{_TERM_PREAMBLE}\n5. Supply\n\n{clause}\n")
    entries = _entries_citing(result, "5.2 End of Life")
    assert len(entries) == 1
    entry = entries[0]
    assert entry.date == "2026-07-18"
    assert entry.kind == "inference"
    assert entry.description.startswith("End-of-life notice for the term ending 2027-01-14")


def test_end_of_life_notice_before_a_last_time_buy_date_stays_undated() -> None:
    text = (Path(__file__).parent / "fixtures" / "cedarline_terms.txt").read_text(encoding="utf-8")
    result = _calendar_for(text)
    entries = _entries_citing(result, "5.2 End of Life")
    assert len(entries) == 1
    entry = entries[0]
    assert entry.date is None
    assert entry.description.startswith("End-of-life notice period is 180 days.")
    assert "last-time-buy date the text does not state" in entry.description


def test_general_notice_period_tied_to_the_stated_term_end_is_dated() -> None:
    clause = (
        "6.1 Quality Changes. Manufacturer shall give written notice at least sixty (60) days prior to the end "
        "of the initial term of any change to its quality system."
    )
    result = _calendar_for(f"{_TERM_PREAMBLE}\n6. Quality\n\n{clause}\n")
    entries = _entries_citing(result, "6.1 Quality Changes")
    assert len(entries) == 1
    entry = entries[0]
    assert entry.date == "2026-11-15"
    assert entry.kind == "inference"
    assert entry.domain == "notice"
    assert "renewal" not in entry.basis


def test_general_notice_period_with_no_anchor_stays_undated() -> None:
    clause = "6.1 Quality Changes. Manufacturer shall give written notice at least sixty (60) days before any change to its quality system."
    result = _calendar_for(f"{_TERM_PREAMBLE}\n6. Quality\n\n{clause}\n")
    entries = _entries_citing(result, "6.1 Quality Changes")
    assert len(entries) == 1
    entry = entries[0]
    assert entry.date is None
    assert entry.domain == "notice"
    assert entry.description.startswith("Notice period is 60 days.")
    assert "does not state a dated event" in entry.description


def test_convenience_notice_is_not_dated_from_a_nearby_term_end_phrase() -> None:
    clause = (
        "4.1 Convenience. Either party may terminate this Agreement on ninety (90) days' "
        "written notice at any time before the expiration of the initial term."
    )
    result = _calendar_for(f"{_TERM_PREAMBLE}\n4. Termination\n\n{clause}\n")
    entries = _entries_citing(result, "4.1 Convenience")
    assert len(entries) == 1
    assert entries[0].date is None
    assert entries[0].domain == "termination"
    assert "no calendar date can be determined" in entries[0].description
    assert not any(fact.attributes.get("date_role") == "termination_notice" for fact in result.facts)
    assert "2026-10-16" not in {entry.date for entry in result.calendar}


def test_only_the_day_count_tied_to_term_end_is_dated_in_a_shared_quote() -> None:
    clause = (
        "4.1 Notices. Either party may terminate this Agreement for convenience by written notice "
        "at least ninety (90) days before the termination date. Manufacturer shall give written notice "
        "at least sixty (60) days before the expiration of the initial term of any change to its quality system."
    )
    result = _calendar_for(f"{_TERM_PREAMBLE}\n4. Termination\n\n{clause}\n")
    entries = _entries_citing(result, "4.1 Notices")
    dated = [entry for entry in entries if entry.date]
    undated = [entry for entry in entries if entry.date is None]
    assert [entry.date for entry in dated] == ["2026-11-15"]
    assert dated[0].domain == "notice"
    assert any(entry.domain == "termination" and "90 days" in entry.description for entry in undated)
    assert "2026-10-16" not in {entry.date for entry in result.calendar}


def test_disagreeing_termination_periods_in_one_section_stay_unresolved() -> None:
    text = f"""{_TERM_PREAMBLE}
4. Termination

4.1 Non-Renewal. Either party may terminate this Agreement by written notice at least ninety (90) days before the expiration of the initial term.

4.1 Non-Renewal. Either party may terminate this Agreement by written notice at least sixty (60) days before the expiration of the initial term.
"""
    result = _calendar_for(text)
    periods = [
        fact
        for fact in result.facts
        if fact.operative and fact.attributes.get("termination_notice_days") in {90, 60}
    ]
    assert {fact.attributes["termination_notice_days"] for fact in periods} == {90, 60}
    assert all(fact.attributes.get("conflicting") is True for fact in periods)
    assert any("Section 4.1 states more than one termination notice days" in warning for warning in result.warnings)
    assert not any(entry.date in {"2026-10-16", "2026-11-15"} for entry in result.calendar)
    assert not any(
        fact.attributes.get("date_role") in {"termination_notice", "general_notice"}
        for fact in result.facts
    )


def test_same_line_keeps_both_termination_and_end_of_life_notices() -> None:
    clause = (
        "5.2 Combined. Either party may terminate this Agreement for convenience by written notice "
        "at least ninety (90) days before the termination date, and Manufacturer shall give written "
        "notice of end-of-life at least ninety (90) days before any last-time-buy date."
    )
    result = _calendar_for(f"{_TERM_PREAMBLE}\n5. Supply\n\n{clause}\n")
    entries = _entries_citing(result, "5.2 Combined")
    domains = {entry.domain for entry in entries}
    assert domains == {"termination", "forecast"}
    assert len(entries) == 2
    assert all(entry.date is None for entry in entries)
    assert any(entry.description.startswith("Termination notice period is 90 days.") for entry in entries)
    assert any(entry.description.startswith("End-of-life notice period is 90 days.") for entry in entries)
    assert any(fact.attributes.get("eol_notice_days") == 90 for fact in result.facts)
    assert any(fact.attributes.get("termination_notice_days") == 90 for fact in result.facts)


def test_superseded_notice_periods_are_left_off_the_calendar() -> None:
    base = f"""{_TERM_PREAMBLE}
4. Termination

4.1 Convenience. Either party may terminate this Agreement for convenience by written notice at least thirty (30) days before the termination date.
"""
    amendment = """AMENDMENT

This Amendment is entered into as of March 1, 2025 (the "Amendment Effective Date").

A. Section 4.1 of the Agreement is deleted and replaced in its entirety with the following:

4.1 Convenience. Either party may terminate this Agreement for convenience by written notice at least sixty (60) days before the termination date.
"""
    result = analyze(
        AnalysisRequest(base_name="Base", base_text=base, amendments=[("Amendment 1", amendment, None)])
    )
    periods = [entry for entry in result.calendar if entry.domain == "termination"]
    assert len(periods) == 1
    assert "60 days" in periods[0].description
    assert periods[0].date is None
