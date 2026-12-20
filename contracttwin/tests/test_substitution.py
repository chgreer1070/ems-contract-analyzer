"""Word substitutions and restated sections are applied only when the instruction is clear."""

from __future__ import annotations

from contracttwin.pipeline import AnalysisRequest, analyze

BASE = """MANUFACTURING AGREEMENT

This Agreement is entered into as of January 15, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.

The initial term begins on the Effective Date and continues until January 15, 2027.

1. Pricing

1.1 Payment. Customer shall pay each undisputed invoice within sixty (60) days after the invoice date. Late invoices follow Section 2.1.

1.2 Unit Prices. The unit price for product NW-100 is USD 12.40 per unit.

1.3 Price Notice. Manufacturer shall give written notice at least sixty (60) days before each anniversary of the Effective Date before an annual price adjustment may take effect.

2. Orders

2.1 Firm Period. The first ninety (90) days of each rolling forecast are non-cancellable and non-returnable (NCNR).
"""


def _amendment(date: str, *instructions: str) -> str:
    body = "\n\n".join(instructions)
    return f'AMENDMENT\n\nThis Amendment is entered into as of {date} (the "Amendment Effective Date").\n\n{body}\n'


def _read(*amendments: tuple[str, str]):
    return analyze(
        AnalysisRequest(
            base_name="Base",
            base_text=BASE,
            amendments=[(name, text, None) for name, text in amendments],
        )
    )


def _operative(result, key):
    return {fact.attributes[key] for fact in result.facts if fact.operative and key in fact.attributes}


def _unapplied(result):
    return [warning for warning in result.warnings if "was not applied" in warning]


def test_quoted_substitution_changes_the_operative_term_and_cites_instruction_and_original() -> None:
    instruction = 'A. Section 2.1 of the Agreement is hereby amended by deleting "ninety (90)" and substituting "one hundred twenty (120)" in its place.'
    result = _read(("Amendment 1", _amendment("March 1, 2025", instruction)))
    assert _operative(result, "ncnr_days") == {120}
    firm = next(fact for fact in result.facts if fact.operative and fact.attributes.get("ncnr_days") == 120)
    assert firm.citations[0].document_id == "doc-amendment-1"
    assert firm.citations[0].quote == instruction
    assert firm.citations[1].document_id == "doc-base"
    assert firm.citations[1].section == "2.1"
    assert "ninety (90) days" in firm.citations[1].quote
    assert firm.attributes.get("changed_by_substitution") is True
    old = next(fact for fact in result.facts if fact.attributes.get("ncnr_days") == 90)
    assert old.operative is False
    record = next(fact for fact in result.facts if fact.attributes.get("substitution_section") == "2.1")
    assert record.domain == "precedence"
    assert record.attributes["substituted_from"] == "ninety (90)"
    assert record.attributes["substituted_to"] == "one hundred twenty (120)"
    assert [citation.document_id for citation in record.citations] == ["doc-amendment-1", "doc-base"]
    clauses = [clause for clause in result.clause_register if clause.section == "2.1"]
    assert [clause.operative for clause in clauses] == [False, True]
    assert clauses[0].superseded_by_document_id == "doc-amendment-1"
    assert clauses[1].citation.quote == instruction
    assert not _unapplied(result)
    assert result.rejected == []


def test_substituting_x_for_y_with_curly_quotes() -> None:
    instruction = "A. Section 1.1 is amended by substituting \u201cforty-five (45) days\u201d for \u201csixty (60) days\u201d."
    result = _read(("Amendment 1", _amendment("March 1, 2025", instruction)))
    assert _operative(result, "net_days") == {45}
    assert not _unapplied(result)


def test_unchanged_lines_of_a_substituted_section_keep_their_own_citation() -> None:
    unchanged = "Manufacturer shall send each invoice by email as described in Section 2.1."
    text = BASE.replace(" Late invoices follow Section 2.1.", "\n" + unchanged)
    result = analyze(
        AnalysisRequest(
            base_name="Base",
            base_text=text,
            amendments=[("Amendment 1", _amendment("March 1, 2025", 'A. Section 1.1 is amended by substituting "thirty (30)" for "sixty (60)".'), None)],
        )
    )
    assert _operative(result, "net_days") == {30}
    xref = next(item for item in result.cross_references if item.from_section == "1.1")
    assert xref.document_id == "doc-base"
    assert xref.citation.quote == unchanged
    duty = next(item for item in result.obligation_register if item.operative and item.statement == unchanged)
    assert (duty.citation.document_id, duty.citation.quote) == ("doc-base", unchanged)
    changed = next(item for item in result.obligation_register if item.operative and "thirty (30)" in item.statement)
    assert changed.citation.document_id == "doc-amendment-1"
    assert result.rejected == []


def test_substitution_respects_amendment_dates_not_input_order() -> None:
    first = _amendment("March 1, 2025", 'A. Section 1.1 is amended by substituting "forty-five (45)" for "sixty (60)".')
    second = _amendment("June 1, 2025", 'A. Section 1.1 is amended by substituting "thirty (30)" for "forty-five (45)".')
    result = _read(("Second", second), ("First", first))
    assert _operative(result, "net_days") == {30}
    superseded = {fact.attributes["net_days"] for fact in result.facts if not fact.operative and "net_days" in fact.attributes}
    assert superseded == {60, 45}
    current = next(fact for fact in result.facts if fact.operative and fact.attributes.get("net_days") == 30)
    names = [citation.document_name for citation in current.citations]
    assert names == ["Second", "First", "Base"]
    assert not _unapplied(result)


def test_substitution_after_a_replacement_changes_the_replaced_text() -> None:
    replace = _amendment(
        "March 1, 2025",
        "A. Section 1.1 of the Agreement is deleted in its entirety and replaced with the following:\n\n"
        "1.1 Payment. Customer shall pay each undisputed invoice within fifty (50) days after the invoice date.",
    )
    substitute = _amendment("June 1, 2025", 'A. Section 1.1 is amended by substituting "forty (40)" for "fifty (50)".')
    result = _read(("Replace", replace), ("Substitute", substitute))
    assert _operative(result, "net_days") == {40}
    current = next(fact for fact in result.facts if fact.operative and fact.attributes.get("net_days") == 40)
    assert [citation.document_name for citation in current.citations] == ["Substitute", "Replace"]


def test_restated_section_phrasings_replace_the_section() -> None:
    for phrase in (
        "is deleted in its entirety and replaced with the following:",
        "is amended and restated in its entirety to read as follows:",
        "is replaced in its entirety with the following:",
        "is deleted and replaced with the following:",
    ):
        amendment = _amendment(
            "March 1, 2025",
            f"A. Section 1.1 of the Agreement {phrase}\n\n"
            "1.1 Payment. Customer shall pay each undisputed invoice within twenty (20) days after the invoice date.",
        )
        result = _read(("Amendment 1", amendment))
        assert _operative(result, "net_days") == {20}, phrase
        assert not _unapplied(result), phrase


def test_substitution_feeds_the_notice_calendar() -> None:
    instruction = 'A. Section 1.3 is amended by substituting "ninety (90)" for "sixty (60)".'
    result = _read(("Amendment 1", _amendment("March 1, 2025", instruction)))
    dated = {entry.date for entry in result.calendar}
    # 90 days before the 2025-01-15 and 2026-01-15 anniversaries.
    assert "2024-10-17" in dated
    assert "2025-10-17" in dated
    assert "2024-11-16" not in dated
    notice = next(entry for entry in result.calendar if entry.date == "2025-10-17")
    assert any(citation.quote == instruction for citation in notice.citations)


def test_old_words_not_in_the_section_are_unresolved() -> None:
    result = _read(("Amendment 1", _amendment("March 1, 2025", 'A. Section 1.1 is amended by substituting "thirty (30)" for "ninety (90)".')))
    assert _operative(result, "net_days") == {60}
    warnings = _unapplied(result)
    assert len(warnings) == 1
    assert '"ninety (90)" does not appear in the current text of Section 1.1' in warnings[0]


def test_old_words_that_appear_twice_are_unresolved_unless_every_place_is_named() -> None:
    text = BASE.replace(
        "Late invoices follow Section 2.1.",
        "Disputed invoices are due sixty (60) days after resolution.",
    )

    def read(instruction: str):
        return analyze(
            AnalysisRequest(
                base_name="Base",
                base_text=text,
                amendments=[("Amendment 1", _amendment("March 1, 2025", instruction), None)],
            )
        )

    ambiguous = read('A. Section 1.1 is amended by substituting "thirty (30)" for "sixty (60)".')
    assert _operative(ambiguous, "net_days") == {60}
    assert any("appears 2 times" in warning for warning in _unapplied(ambiguous))

    every = read('A. Section 1.1 is amended by substituting "thirty (30)" for "sixty (60)" in each place it appears.')
    assert not _unapplied(every)
    assert 60 not in _operative(every, "net_days")


def test_missing_section_is_unresolved() -> None:
    result = _read(("Amendment 1", _amendment("March 1, 2025", 'A. Section 9.4 is amended by substituting "thirty (30)" for "sixty (60)".')))
    warnings = _unapplied(result)
    assert len(warnings) == 1
    assert "Section 9.4 is not in the agreement as amended so far" in warnings[0]


def test_unclear_instruction_is_unresolved() -> None:
    result = _read(("Amendment 1", _amendment("March 1, 2025", "A. Section 1.1 is amended by adding a late fee.")))
    assert _operative(result, "net_days") == {60}
    warnings = _unapplied(result)
    assert len(warnings) == 1
    assert "does not name both the words to remove and the words to put in their place" in warnings[0]


def test_plain_substitution_with_two_fors_is_unresolved() -> None:
    result = _read(
        ("Amendment 1", _amendment("March 1, 2025", "A. Section 1.1 is amended by substituting thirty (30) days for orders for sixty (60) days."))
    )
    assert _operative(result, "net_days") == {60}
    assert any("could not be told apart" in warning for warning in _unapplied(result))


def test_schedule_change_is_unresolved_and_section_change_still_applies() -> None:
    result = _read(
        (
            "Amendment 1",
            _amendment(
                "March 1, 2025",
                'A. Section 1.1 is amended by substituting "thirty (30)" for "sixty (60)".',
                "B. Schedule A is deleted and replaced with the attached Schedule A.",
            ),
        )
    )
    assert _operative(result, "net_days") == {30}
    warnings = _unapplied(result)
    assert len(warnings) == 1
    assert warnings[0].startswith("Amendment 1 was not applied in full.")
    assert "schedule, exhibit, or annex" in warnings[0]
    assert not any("could not be read" in warning for warning in result.warnings)


def test_a_bare_deletion_is_warned_and_left_in_force() -> None:
    result = _read(("Amendment 1", _amendment("March 1, 2025", "A. Section 2.1 is deleted in its entirety.")))
    assert _operative(result, "ncnr_days") == {90}
    assert any("was not applied" in warning for warning in result.warnings)
