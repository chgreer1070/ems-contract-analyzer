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
    notices = [entry for entry in result.calendar if entry.description.startswith("Price-adjustment notice")]
    assert [entry.date for entry in notices] == ["2024-11-16", "2025-10-17", "2026-10-17"]
    old, current, _ = notices
    assert not old.operative and current.operative
    assert old.citations[0].document_id == "doc-base"
    assert instruction not in [citation.quote for citation in old.citations]
    assert current.citations[0].quote == instruction
    sources = {fact.id: fact for fact in result.facts}
    for entry, days in zip(notices, (60, 90, 90)):
        assert any(sources[i].attributes.get("notice_days_before_anniversary") == days for i in entry.depends_on)
        derived = next(f for f in result.facts if f.attributes.get("date_role") == "price_notice"
                       and f.attributes["date"] == entry.date)
        assert derived.operative == entry.operative
        assert derived.citations == entry.citations


def test_removed_term_end_trigger_cannot_date_a_termination_notice() -> None:
    clause = (
        "4.1 Either party may terminate this Agreement by written notice at least "
        "ninety (90) days before the expiration of the then-current term."
    )
    instruction = ('A. Section 4.1 is amended by substituting "the termination date" '
                   'for "the expiration of the then-current term".')
    result = analyze(AnalysisRequest("Base", BASE + "\n" + clause, [
        ("Change", _amendment("March 1, 2025", instruction), None)
    ]))
    (entry,) = [e for e in result.calendar if e.domain == "termination"]
    assert entry.date is None
    assert "90 days" in entry.description
    assert [c.quote for c in entry.citations] == [instruction, clause]
    assert not any(f.attributes.get("date_role") == "termination_notice" for f in result.facts)


def test_same_line_reference_survives_an_unrelated_substitution() -> None:
    instruction = 'A. Section 1.1 is amended by substituting "thirty (30)" for "sixty (60)".'
    result = _read(("Change", _amendment("March 1, 2025", instruction)))
    assert _operative(result, "net_days") == {30}
    (ref,) = [r for r in result.cross_references if r.from_section == "1.1"]
    assert ref.to_section == "2.1" and ref.resolved and ref.operative
    assert ref.document_id == ref.citation.document_id == "doc-base"
    assert "Late invoices follow Section 2.1." in ref.citation.quote
    assert ref.citation.quote in BASE
    assert [c.document_id for c in ref.citations] == ["doc-amendment-1", "doc-base"]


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


def _price_dates(result):
    return [e.date for e in result.calendar if e.description.startswith("Price-adjustment notice")]


def test_restatements_and_substitutions_use_written_dates_in_reverse_input_order() -> None:
    first = _amendment(
        "March 1, 2025",
        "Section 1.3 is amended and restated in its entirety to read as follows:\n\n"
        "1.3 Price Notice. Give written notice ninety (90) days before each anniversary of the Effective Date.",
    )
    second = _amendment("March 1, 2026", 'Section 1.3 is amended by substituting "thirty (30)" for "ninety (90)".')
    result = analyze(AnalysisRequest("Base", BASE, [
        ("Second", second, "2024-01-01"), ("First", first, "2026-03-01")
    ]))
    assert _price_dates(result) == ["2024-11-16", "2025-10-17", "2026-12-16"]
    assert _operative(result, "notice_days_before_anniversary") == {30}
    assert not result.rejected
    for entry, name in zip(
        (e for e in result.calendar if e.description.startswith("Price-adjustment notice")),
        ("Base", "First", "Second"), strict=True,
    ):
        assert entry.citations[0].document_name == name
        assert all(c.quote in {"Base": BASE, "First": first, "Second": second}[c.document_name] for c in entry.citations)


def test_price_notice_transition_on_exact_new_deadline_and_on_old_deadline() -> None:
    change = 'Section 1.3 is amended by substituting "ninety (90)" for "sixty (60)".'
    exact = _read(("Change", _amendment("October 17, 2025", change)))
    assert _price_dates(exact) == ["2024-11-16", "2025-10-17", "2026-10-17"]
    for when in ("October 18, 2025", "November 16, 2025"):
        gap = _read(("Change", _amendment(when, change)))
        assert _price_dates(gap) == ["2024-11-16", "2026-10-17"]
        assert any("2026-01-15" in w and "cannot be determined" in w for w in gap.warnings)
        assert any(e.date is None and "2026-01-15" in e.description for e in gap.calendar)
    later = _read(("Change", _amendment("November 17, 2025", change)))
    assert _price_dates(later) == ["2024-11-16", "2025-11-16", "2026-10-17"]


def _restate_price_notice(subject: str, extra: str = "") -> str:
    return (
        "Section 1.3 is amended and restated in its entirety to read as follows:\n\n"
        f"1.3 Price Notice. {subject} written notice at least thirty (30) days before each anniversary "
        f"of the Effective Date before an annual price adjustment may take effect.{extra}"
    )


def test_two_plausible_deadlines_require_review_for_only_that_anniversary() -> None:
    substitution = 'Section 1.3 is amended by substituting "thirty (30)" for "sixty (60)".'
    for base, change in (
        (BASE, substitution),
        (BASE, _restate_price_notice("Manufacturer is required to give")),
        (BASE, _restate_price_notice("Give")),
        (BASE.replace("Manufacturer shall give", "Give"), _restate_price_notice("Manufacturer shall give")),
    ):
        # Both dates qualify only when the change takes effect after the old
        # November 16 deadline and on or before the new December 16 deadline.
        for when in ("November 17, 2025", "December 1, 2025", "December 16, 2025"):
            amendment = _amendment(when, change)
            result = analyze(AnalysisRequest("Base", base, [("Change", amendment, None)]))
            assert _price_dates(result) == ["2024-11-16", "2026-12-16"], (when, change)
            (hold,) = [e for e in result.calendar if e.date is None and "price-notice" in e.description]
            assert hold.operative and "2026-01-15" in hold.description and "cannot be determined" in hold.description
            assert "More than one deadline" in hold.basis
            assert {c.document_name for c in hold.citations} == {"Change", "Base"}
            assert result.warnings.count(hold.description) == 1
            assert sum(e.date == "2026-01-15" for e in result.calendar) == 1
            assert any(c.document_name == "Base" and "sixty (60)" in c.quote for c in hold.citations)
            assert any(c.document_name == "Change" and "thirty (30)" in c.quote for c in hold.citations)
            rules = [f for f in result.facts if "notice_days_before_anniversary" in f.attributes]
            assert len(rules) == 2 and all(f.id in hold.depends_on for f in rules)
            assert not any(f.attributes.get("date_role") == "price_notice"
                           and f.attributes["date"] in {"2025-11-16", "2025-12-16"} for f in result.facts)


def test_restated_notice_keeps_an_independent_party_in_the_same_section() -> None:
    customer = " Customer shall give written notice forty-five (45) days before each anniversary of the Effective Date."
    base = BASE.replace("may take effect.", "may take effect." + customer)
    change = _restate_price_notice("Manufacturer is required to give", customer)
    amendment = _amendment("December 1, 2025", change)
    result = analyze(AnalysisRequest("Base", base, [("Change", amendment, None)]))
    assert sorted(_price_dates(result)) == [
        "2024-11-16", "2024-12-01", "2025-12-01", "2026-12-01", "2026-12-16",
    ]
    (hold,) = [e for e in result.calendar if e.date is None and "2026-01-15" in e.description]
    assert all(f.id not in hold.depends_on for f in result.facts if f.attributes.get("notice_party") == "customer")


def test_ending_an_anniversary_rule_preserves_history_only() -> None:
    instruction = ('Section 1.3 is amended by substituting "after acceptance of the revised price" '
                   'for "before each anniversary of the Effective Date".')
    result = _read(("Change", _amendment("March 1, 2025", instruction)))
    assert _price_dates(result) == ["2024-11-16"]
    assert not _operative(result, "notice_days_before_anniversary")
    assert not any("anniversary" in w for w in result.warnings)
    # Historical anniversary deadlines stay; the replacement ordinary notice still
    # needs its own undated calendar entry and must not be suppressed by old quotes.
    (replacement,) = [
        entry for entry in result.calendar
        if entry.date is None and entry.domain == "notice" and "60 days" in entry.description
    ]
    assert "no calendar date can be determined" in replacement.description
    assert _operative(result, "notice_days") == {60}


def test_new_term_end_trigger_can_span_two_verbatim_sources() -> None:
    clause = "4.1 Either party may terminate by notice ninety (90) days before the termination date."
    change = 'Section 4.1 is amended by substituting "the expiration of the initial term" for "the termination date".'
    result = analyze(AnalysisRequest("Base", BASE + "\n" + clause, [
        ("Change", _amendment("March 1, 2025", change), None)
    ]))
    (entry,) = [e for e in result.calendar if e.domain == "termination"]
    assert entry.date == "2026-10-17"
    assert [c.quote for c in entry.citations[:2]] == [change, clause]
    (inference,) = [f for f in result.facts if f.attributes.get("date_role") == "termination_notice"]
    assert inference.citations == entry.citations and not result.rejected


def test_removed_anchor_is_not_recovered_from_another_sentence_or_earlier_instruction() -> None:
    clause = (
        "4.1 Either party may terminate by notice ninety (90) days before the end of the term. "
        "Pricing remains fixed before the expiration of the term."
    )
    first = 'Section 4.1 is amended by substituting "before the termination date" for "before the end of the term".'
    second = 'Section 4.1 is amended by substituting "sixty (60)" for "ninety (90)".'
    result = analyze(AnalysisRequest("Base", BASE + "\n" + clause, [
        ("Second", _amendment("June 1, 2025", second), None),
        ("First", _amendment("March 1, 2025", first), None),
    ]))
    (entry,) = [e for e in result.calendar if e.domain == "termination"]
    assert entry.date is None and "60 days" in entry.description
    assert [c.quote for c in entry.citations] == [second, first, clause]


def test_retargeted_reference_preserves_verbatim_chain_and_known_status() -> None:
    first = 'Section 1.1 is amended by substituting "Section 9.9" for "Section 2.1".'
    second = 'Section 1.1 is amended by substituting "thirty (30)" for "sixty (60)".'
    result = _read(("First", _amendment("March 1, 2025", first)), ("Second", _amendment("June 1, 2025", second)))
    (ref,) = result.cross_references
    assert ref.to_section == "9.9" and not ref.resolved
    assert ref.citation.quote == first
    assert ref.document_id == ref.citation.document_id == "doc-amendment-1"
    assert [c.quote for c in ref.citations[:2]] == [second, first]
    assert ref.citations[-1].quote in BASE
    assert not any(r.to_section == "2.1" for r in result.cross_references)


def test_reference_with_partial_target_change_or_deletion() -> None:
    change = 'Section 1.1 is amended by substituting "1.2" for "2.1".'
    result = _read(("Change", _amendment("March 1, 2025", change)))
    (ref,) = result.cross_references
    assert ref.to_section == "1.2" and ref.resolved
    assert ref.citation.quote == change and ref.citations[-1].quote in BASE
    remove = 'Section 1.1 is amended by substituting "the invoice policy" for "Section 2.1".'
    assert not _read(("Remove", _amendment("March 1, 2025", remove))).cross_references


def test_term_end_and_alternative_trigger_remain_undated() -> None:
    clause = "4.1 Either party may terminate by notice ninety (90) days before the end of the term."
    instruction = ('Section 4.1 is amended by substituting "the end of the term or the termination date, '
                   'whichever is earlier" for "the end of the term".')
    result = analyze(AnalysisRequest("Base", BASE + "\n" + clause, [
        ("Change", _amendment("March 1, 2025", instruction), None)
    ]))
    (entry,) = [e for e in result.calendar if e.domain == "termination"]
    assert entry.date is None and "alternative triggers" in entry.description
    assert [c.quote for c in entry.citations] == [instruction, clause]


def test_new_annual_rule_never_dates_a_pre_amendment_anniversary() -> None:
    original = BASE.replace("before each anniversary of the Effective Date", "after acceptance of the revised price")
    change = ('Section 1.3 is amended by substituting "before each anniversary of the Effective Date" '
              'for "after acceptance of the revised price".')
    result = analyze(AnalysisRequest("Base", original, [("Change", _amendment("March 1, 2025", change), None)]))
    assert _price_dates(result) == ["2025-11-16", "2026-11-16"]
    assert not any("anniversary" in w for w in result.warnings)


def test_unchanged_annual_line_survives_other_changes_to_the_same_section() -> None:
    original = BASE.replace("1.3 Price Notice. ", "1.3 Price Notice. Submit by mail.\n")
    change = 'Section 1.3 is amended by substituting "by email" for "by mail".'
    result = analyze(AnalysisRequest("Base", original, [("Change", _amendment("March 1, 2025", change), None)]))
    assert _price_dates(result) == ["2024-11-16", "2025-11-16", "2026-11-16"]
    assert not result.rejected
    for e in result.calendar:
        if e.description.startswith("Price-adjustment notice"):
            assert e.citations[0].document_id == "doc-base"
            assert not any(c.quote == change for c in e.citations)


def test_changed_footnote_reference_keeps_the_locator_and_source_words() -> None:
    footnote = "Late invoices follow Section 2.1 for all orders."
    original = BASE.replace(" Late invoices follow Section 2.1.", "\n[footnote 7] " + footnote)
    change = 'Section 1.1 is amended by substituting "new orders" for "all orders".'
    result = analyze(AnalysisRequest("Base", original, [("Change", _amendment("March 1, 2025", change), None)]))
    (ref,) = result.cross_references
    assert ref.resolved and ref.citation.section == "Footnote 7"
    assert ref.citation.quote == footnote
    assert [c.quote for c in ref.citations] == [change, footnote]
