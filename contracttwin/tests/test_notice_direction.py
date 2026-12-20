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


def test_ambiguous_or_unsupported_count_is_visible_without_a_date() -> None:
    for phrase in (
        "after shipment. A separate invoice is dated January 5, 2026",
        "before or after the quarter ending March 31, 2026",
        "after January 5, 2026 or January 6, 2026, whichever is later",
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


def test_recurring_quarter_notice_keeps_the_undated_reason() -> None:
    result = _read(
        "Customer shall give E&O notice fifteen (15) business days after the end of the calendar quarter."
    )
    (entry,) = result.calendar
    assert entry.date is None
    assert entry.basis == "The clause states the rule. It does not list every quarter-end."
    assert entry.citations[0].section == "2.1"
