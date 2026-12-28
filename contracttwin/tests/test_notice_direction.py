"""Synthetic deadline regressions. Check rules and citations as well as dates."""

from contracttwin.pipeline import AnalysisRequest, analyze


def _read(clauses: str, meaning: str = "any day except Saturday and Sunday"):
    text = f'1. Definitions\n\n1.1 "Business Day" means {meaning}.\n\n2. Notices\n\n2.1 {clauses}'
    return analyze(AnalysisRequest("Synthetic", text, []))


def test_quarter_direction_changes_the_rule_and_the_count() -> None:
    for direction, expected in (("before", "2026-03-27"), ("after", "2026-04-02")):
        result = _read(
            f"Customer shall give E&O notice two (2) business days {direction} "
            "the end of the calendar quarter ending March 31, 2026."
        )
        dated = [entry for entry in result.calendar if entry.date]
        assert [entry.date for entry in dated] == [expected]
        assert f"days {direction}" in dated[0].description
        assert {citation.section for citation in dated[0].citations} == {"1.1", "2.1"}
        assert len(dated[0].depends_on) == 2


def test_separate_notices_keep_parties_anchors_and_identity_even_in_one_section() -> None:
    result = _read(
        "Customer shall give notice two (2) business days after January 2, 2026. "
        "Manufacturer shall give notice three (3) business days after January 2, 2026. "
        "Manufacturer shall give notice two (2) business days after January 5, 2026."
    )
    dated = [entry for entry in result.calendar if entry.date]
    assert sorted(entry.date for entry in dated) == ["2026-01-06", "2026-01-07", "2026-01-07"]
    assert len({entry.id for entry in dated}) == 3
    facts = {fact.id: fact for fact in result.facts}
    assert [facts[e.depends_on[0]].attributes["notice_party"] for e in dated] == [
        "customer", "manufacturer", "manufacturer"
    ]


def test_coordinated_notices_bind_each_party_to_its_own_trigger() -> None:
    clause = (
        "Customer shall give E&O notice two (2) business days after January 2, 2026, "
        "and Manufacturer shall give notice three (3) business days after January 5, 2026."
    )
    result = _read(clause)
    facts = {fact.id: fact for fact in result.facts}
    assert [(facts[e.depends_on[0]].attributes["notice_party"], e.date) for e in result.calendar] == [
        ("customer", "2026-01-06"), ("manufacturer", "2026-01-08")
    ]
    assert all(e.citations[0].quote == "2.1 " + clause for e in result.calendar)
    assert [e.domain for e in result.calendar] == ["excess_and_obsolete", "notice"]


def test_eo_heading_and_explicit_followup_keep_the_inventory_topic() -> None:
    for text in (
        "E&O Notice. Customer shall give notice two (2) business days after January 2, 2026.",
        "Customer shall give E&O notice two (2) business days after the end of the calendar quarter. "
        "For the specified quarter, that notice is due two (2) business days after January 2, 2026.",
    ):
        result = _read(text)
        assert [(e.date, e.domain) for e in result.calendar if e.date] == [("2026-01-06", "excess_and_obsolete")]


def test_calendar_day_notice_survives_a_business_day_notice_on_the_same_line() -> None:
    text = """This Agreement is entered into as of January 15, 2024 (the "Effective Date").
The initial term continues until December 31, 2026.

1. Definitions

1.1 "Business Day" means any day except Saturday and Sunday.

2. Notices

2.1 Customer shall give notice two (2) business days after January 2, 2026. Manufacturer shall give written notice of termination thirty (30) days before the end of the initial term.
"""
    result = analyze(AnalysisRequest("Synthetic", text, []))
    notices = [e for e in result.calendar if e.citations[0].section == "2.1"]
    assert [(e.domain, e.date) for e in notices] == [("notice", "2026-01-06"), ("termination", "2026-12-01")]
    assert all(e.citations[0].quote == text.splitlines()[-1] for e in notices)
    assert all(len(e.depends_on) == 2 for e in notices)

    # The only term-end trigger now belongs to the business-day count.
    unrelated = text.replace("after January 2, 2026", "before the end of the initial term").replace(
        "(30) days before the end of the initial term", "(30) days before termination"
    )
    held = analyze(AnalysisRequest("Synthetic", unrelated, []))
    termination = [e for e in held.calendar if e.domain == "termination"]
    assert len(termination) == 1 and termination[0].date is None


def test_ambiguous_or_unsupported_count_is_visible_without_a_date() -> None:
    for phrase in (
        "after shipment. A separate invoice is dated January 5, 2026",
        "before or after the quarter ending March 31, 2026",
        "after January 5, 2026 or January 6, 2026, whichever is later",
        "after January 5, 2026 and January 6, 2026",
        "after January 5, 2026 or thirty (30) days before the end of the initial term, whichever is earlier",
    ):
        result = _read(f"Customer shall give notice two (2) business days {phrase}.")
        assert result.calendar and all(entry.date is None for entry in result.calendar)
        assert all(entry.citations and "cannot be determined" in entry.description for entry in result.calendar)


def test_weekend_inclusion_is_explicit_and_conflicting_definitions_block_counting() -> None:
    clause = "Customer shall give notice two (2) business days after January 2, 2026."
    result = _read(clause, "any day including Saturday and Sunday")
    assert [entry.date for entry in result.calendar if entry.date] == ["2026-01-04"]
    for text in (
        clause + '\n\n2.2 "Business Day" means any day including Saturday and Sunday.',
        clause + " Customer shall give notice three (3) business days after January 2, 2026.",
    ):
        held = _read(text)
        assert held.calendar and all(e.date is None and "cannot be determined" in e.description for e in held.calendar)


def test_independent_before_anniversary_notices_keep_section_and_party_deadlines() -> None:
    """Codex P2 discussion_r5057686069: group histories by section and notice scope."""
    text = """This Agreement is entered into as of January 15, 2024 (the "Effective Date").
The initial term continues until January 15, 2027.

1. Pricing

1.3 Manufacturer Notice. Manufacturer shall give written notice sixty (60) days before each anniversary of the Effective Date.
1.4 Customer Notice. Customer shall give written notice thirty (30) days before each anniversary of the Effective Date.
"""
    result = analyze(AnalysisRequest("Independent anniversaries", text, []))
    notices = [
        entry for entry in result.calendar
        if entry.description.startswith("Price-adjustment notice")
    ]
    by_section = {
        entry.citations[0].section: sorted(
            e.date for e in notices if e.citations[0].section == entry.citations[0].section
        )
        for entry in notices
    }
    assert by_section["1.3"] == ["2024-11-16", "2025-11-16", "2026-11-16"]
    assert by_section["1.4"] == ["2024-12-16", "2025-12-16", "2026-12-16"]
    facts = {fact.id: fact for fact in result.facts}
    assert {facts[entry.depends_on[2]].attributes["notice_party"] for entry in notices if "60 days" in entry.description} == {
        "manufacturer"
    }
    assert {facts[entry.depends_on[2]].attributes["notice_party"] for entry in notices if "30 days" in entry.description} == {
        "customer"
    }
    # Codex P2 discussion_r5062272472: unique IDs; shared anniversaries not duplicated.
    assert len({entry.id for entry in result.calendar}) == len(result.calendar)
    anniversary_dates = [
        entry.date for entry in result.calendar
        if entry.description.startswith("The anniversary of the effective date")
    ]
    assert anniversary_dates == sorted(set(anniversary_dates)) == ["2025-01-15", "2026-01-15", "2027-01-15"]


def test_independent_same_period_before_anniversary_notices_keep_unique_ids() -> None:
    """Codex P2 discussion_r5062272472: same lead time, different scopes, unique calendar IDs."""
    text = """This Agreement is entered into as of January 15, 2024 (the "Effective Date").
The initial term continues until January 15, 2027.

1. Pricing

1.3 Manufacturer Notice. Manufacturer shall give written notice sixty (60) days before each anniversary of the Effective Date.
1.4 Customer Notice. Customer shall give written notice sixty (60) days before each anniversary of the Effective Date.
"""
    result = analyze(AnalysisRequest("Same-period independent anniversaries", text, []))
    notices = [
        entry for entry in result.calendar
        if entry.description.startswith("Price-adjustment notice")
    ]
    assert len(notices) == 6
    assert sorted({entry.date for entry in notices}) == ["2024-11-16", "2025-11-16", "2026-11-16"]
    assert {entry.citations[0].section for entry in notices} == {"1.3", "1.4"}
    assert len({entry.id for entry in result.calendar}) == len(result.calendar)
    anniversary_dates = [
        entry.date for entry in result.calendar
        if entry.description.startswith("The anniversary of the effective date")
    ]
    assert anniversary_dates == ["2025-01-15", "2026-01-15", "2027-01-15"]


def test_before_and_after_anniversary_keep_distinct_directions_and_citations() -> None:
    text = """This Agreement is entered into as of January 15, 2024 (the "Effective Date").
The initial term continues until December 31, 2025.

1. Pricing

1.1 Customer shall give notice ten (10) days before each anniversary of the Effective Date.
1.2 Manufacturer shall give notice ten (10) days after each anniversary of the Effective Date.
1.3 Manufacturer shall give notice ten (10) days around each anniversary of the Effective Date.
"""
    result = analyze(AnalysisRequest("Anniversaries", text, []))
    notices = {e.citations[0].section: e for e in result.calendar if e.domain == "notice"}
    assert notices["1.1"].date == "2025-01-05" and "before" in notices["1.1"].description
    assert notices["1.2"].date == "2025-01-25" and "after" in notices["1.2"].description
    assert notices["1.3"].date is None and "cannot be determined" in notices["1.3"].description
    assert len({entry.id for entry in result.calendar}) == len(result.calendar)


def test_repeated_identical_anniversary_notices_keep_one_deadline_per_year() -> None:
    """Codex P2 on PR #50: duplicate same-party lead times are one deadline, not competitors."""
    text = """This Agreement is entered into as of January 15, 2024 (the "Effective Date").
The initial term continues until January 15, 2027.

1. Pricing

1.3 Price Notice. Manufacturer shall give written notice ten (10) days before each anniversary of the Effective Date. Manufacturer shall give written notice ten (10) days before each anniversary of the Effective Date.
"""
    result = analyze(AnalysisRequest("Repeated identical anniversary", text, []))
    rules = [fact for fact in result.facts if fact.attributes.get("notice_days_before_anniversary") == 10]
    assert len(rules) == 2
    notices = [
        entry for entry in result.calendar
        if entry.description.startswith("Price-adjustment notice")
    ]
    assert sorted(entry.date for entry in notices) == ["2025-01-05", "2026-01-05", "2027-01-05"]
    assert not any(
        entry.date is None and "More than one deadline" in (entry.basis or "")
        for entry in result.calendar
    )
    for entry in notices:
        assert all(rule.id in entry.depends_on for rule in rules)


def test_anniversary_notice_is_not_overridden_by_later_invoice_wording() -> None:
    """Codex P2 on PR #50: distant invoice wording must not reclassify anniversary notice."""
    text = """This Agreement is entered into as of January 15, 2024 (the "Effective Date").
The initial term continues until January 15, 2027.

1. Pricing

1.1 Payment. Customer shall pay each undisputed invoice within thirty (30) days after the invoice date.
1.3 Price Notice. Manufacturer shall give written notice ten (10) days before each anniversary of the Effective Date to propose an annual adjustment to the prices for products supplied under this Agreement, with any agreed adjustment reflected in the next invoice.
"""
    result = analyze(AnalysisRequest("Anniversary with invoice mention", text, []))
    assert {
        fact.attributes["notice_days_before_anniversary"]
        for fact in result.facts
        if "notice_days_before_anniversary" in fact.attributes
    } == {10}
    assert {
        fact.attributes["net_days"]
        for fact in result.facts
        if fact.operative and "net_days" in fact.attributes
    } == {30}
    assert not any(
        fact.operative and fact.attributes.get("net_days") == 10
        for fact in result.facts
    )
    notices = [
        entry for entry in result.calendar
        if entry.description.startswith("Price-adjustment notice")
    ]
    assert sorted(entry.date for entry in notices) == ["2025-01-05", "2026-01-05", "2027-01-05"]


def test_recurring_quarter_notice_keeps_the_undated_reason() -> None:
    result = _read(
        "Customer shall give E&O notice fifteen (15) business days after the end of the calendar quarter."
    )
    (entry,) = result.calendar
    assert entry.date is None
    assert entry.basis == "The clause states the rule. It does not list every quarter-end."
    assert entry.citations[0].section == "2.1"


def test_typed_quarter_end_does_not_fill_a_second_named_or_ambiguous_trigger() -> None:
    text = """1. Definitions

1.1 "Business Day" means any day except Saturday and Sunday.

2. Notices

2.1 Customer shall give E&O notice two (2) business days after the end of the calendar quarter.
For the quarter ending June 30, 2026, that E&O notice is due two (2) business days after June 30, 2026.
2.2 Manufacturer shall give E&O notice two (2) business days after the end of the calendar quarter.
2.3 Supplier shall give E&O notice two (2) business days after the quarter ending June 30, 2026 or September 30, 2026.
"""
    result = analyze(AnalysisRequest("Synthetic", text, [], typed_quarter_end="2026-03-31"))
    assert [(e.citations[0].section, e.kind, e.date) for e in result.calendar if e.date] == [
        ("2.1", "inference", "2026-07-02"), ("2.2", "assumption", "2026-04-02")
    ]
    assert any(e.citations[0].section == "2.3" and e.date is None for e in result.calendar)


def test_typed_quarter_end_rejects_non_quarter_dates_in_the_reader() -> None:
    import pytest

    for value in ("2026-03-30", "2026-3-31"):
        with pytest.raises(ValueError, match="YYYY-MM-DD"):
            analyze(AnalysisRequest("Synthetic", "1. Notices", [], typed_quarter_end=value))
