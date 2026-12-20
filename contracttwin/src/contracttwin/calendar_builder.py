"""Build notice and deadline dates from cited facts.

A date is included only when the text states it, or when it can be counted
from dates and day counts the text states. Otherwise the entry has no date and
says the date cannot be determined.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from contracttwin.models import CalendarEntry, Fact
from contracttwin.quote_check import Candidate, review_candidates
from contracttwin.textutil import parse_iso_date, stable_id


def build_calendar(
    facts: list[Fact],
    documents: dict[str, tuple[str, str]],
    typed_quarter_end: str | None = None,
) -> tuple[list[CalendarEntry], list[Fact], list[str]]:
    warnings: list[str] = []
    derived: list[Candidate] = []
    entries: list[CalendarEntry] = []

    effective = _one(facts, "date_role", "agreement_effective")
    term_end = _one(facts, "date_role", "term_end")
    amendments = [fact for fact in facts if fact.attributes.get("date_role") == "amendment_effective" and fact.operative]
    business_day = _business_day_rule(facts)
    price_notice = _one_attr(facts, "notice_days_before_anniversary")
    eo_notice = _one_attr(facts, "notice_business_days")
    typed = _validated_typed_quarter_end(typed_quarter_end)

    for fact in [effective, term_end, *amendments]:
        if fact is None:
            continue
        iso = str(fact.attributes.get("date"))
        entries.append(_from_fact(fact, iso, "The date is stated in the cited text."))

    if price_notice and effective and term_end:
        entries.extend(_anniversaries(price_notice, effective, term_end, derived, documents, warnings))
    elif price_notice:
        entries.append(
            _undated(
                price_notice,
                "The price-notice rule is stated, but the calendar date cannot be determined because the effective date or the term end is missing.",
            )
        )

    if eo_notice:
        entries.extend(
            _business_day_notice(
                eo_notice,
                business_day,
                derived,
                documents,
                warnings,
                typed_quarter_end=typed,
            )
        )

    for notice, days, kind in _period_notices(facts, [price_notice, eo_notice]):
        entries.extend(_period_notice(notice, days, kind, term_end, derived, documents, warnings))

    extra_facts, rejected = review_candidates(derived, documents)
    for item in rejected:
        warnings.append(item.reason)
    return entries, extra_facts, warnings


def _validated_typed_quarter_end(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    return parse_iso_date(value).isoformat()


def _anniversaries(
    notice: Fact,
    effective: Fact,
    term_end: Fact,
    derived: list[Candidate],
    documents: dict[str, tuple[str, str]],
    warnings: list[str],
) -> list[CalendarEntry]:
    start = parse_iso_date(str(effective.attributes["date"]))
    end = parse_iso_date(str(term_end.attributes["date"]))
    days = int(notice.attributes["notice_days_before_anniversary"])
    entries: list[CalendarEntry] = []
    year = start.year + 1
    while year <= start.year + 40:
        anniversary, assumed = _anniversary(start, year)
        if anniversary > end:
            break
        assumption_id = None
        if assumed:
            effective_citation = effective.citations[0]
            assumption = Candidate(
                kind="assumption",
                domain="notice",
                statement=(
                    f"The effective date is February 29. {year} has no February 29, so the anniversary "
                    "was placed on February 28. The agreement does not state this convention."
                ),
                operative=True,
                section=effective.section,
                citation_section=effective_citation.section,
                document_id=effective_citation.document_id,
                document_name=effective_citation.document_name,
                quote=effective_citation.quote,
                attributes={"assumption": "february-29-anniversary"},
            )
            accepted, rejected = review_candidates([assumption], documents)
            if rejected or not accepted:
                warnings.append("A February 29 anniversary could not be cited, so that year was skipped.")
                year += 1
                continue
            derived.append(assumption)
            assumption_id = accepted[0].id
        notice_date = anniversary - timedelta(days=days)
        inference = _inference_candidate(
            statement=f"The anniversary of the effective date in {year} is {anniversary.isoformat()}.",
            notice=notice,
            extra=[effective, term_end],
            attributes={"date": anniversary.isoformat(), "date_role": "anniversary"},
            depends=[effective.id, term_end.id] + ([assumption_id] if assumption_id else []),
        )
        derived.append(inference)
        notice_inference = _inference_candidate(
            statement=(
                f"Price-adjustment notice for the {anniversary.isoformat()} anniversary is due "
                f"{notice_date.isoformat()}, which is {days} days before that anniversary."
            ),
            notice=notice,
            extra=[effective, term_end],
            attributes={"date": notice_date.isoformat(), "date_role": "price_notice"},
            depends=[effective.id, term_end.id, notice.id] + ([assumption_id] if assumption_id else []),
        )
        derived.append(notice_inference)
        entries.append(
            CalendarEntry(
                id=stable_id("calendar", anniversary.isoformat(), "anniversary"),
                kind="inference",
                domain="pricing",
                description=inference.statement,
                date=anniversary.isoformat(),
                operative=True,
                citations=_quotes(notice, effective, term_end),
                basis="Counted one year at a time from the stated effective date, through the stated term end.",
                depends_on=inference.depends_on,
            )
        )
        entries.append(
            CalendarEntry(
                id=stable_id("calendar", notice_date.isoformat(), "price-notice"),
                kind="inference",
                domain="notice",
                description=notice_inference.statement,
                date=notice_date.isoformat(),
                operative=True,
                citations=_quotes(notice, effective, term_end),
                basis=f"The cited clause requires notice {days} days before each anniversary. These are calendar days, not business days.",
                depends_on=notice_inference.depends_on,
            )
        )
        year += 1
    return entries


def _business_day_notice(
    notice: Fact,
    business_day: Fact | None,
    derived: list[Candidate],
    documents: dict[str, tuple[str, str]],
    warnings: list[str],
    typed_quarter_end: str | None = None,
) -> list[CalendarEntry]:
    days = int(notice.attributes["notice_business_days"])
    text_anchor = notice.attributes.get("anchor_date")
    text_anchor = text_anchor if isinstance(text_anchor, str) else None
    about_inventory = notice.attributes.get("notice_topic") == "excess_and_obsolete"
    recurring = (
        f"Excess-and-obsolete notice is due {days} business days after the end of the calendar quarter. "
        "A date for any quarter the text does not name cannot be determined."
        if about_inventory
        else f"Notice is due {days} business days after the stated anchor. A date the text does not name cannot be determined."
    )
    entries = [
        CalendarEntry(
            id=stable_id("calendar", notice.id, "recurring-notice"),
            kind="fact",
            domain="excess_and_obsolete" if about_inventory else "notice",
            description=recurring,
            date=None,
            operative=notice.operative,
            citations=list(notice.citations),
            basis="The clause states the rule. It does not list every quarter-end.",
            depends_on=[notice.id],
        )
    ]
    # A contract-named quarter-end always wins. Never override it with a typed date.
    if text_anchor and typed_quarter_end:
        warnings.append(
            f"The typed quarter-end {typed_quarter_end} was not used because the contract text "
            f"already names the quarter-end {text_anchor}."
        )
    use_typed = text_anchor is None and typed_quarter_end is not None
    anchor = text_anchor if text_anchor is not None else typed_quarter_end
    if anchor is None:
        return entries
    if business_day is None or business_day.attributes.get("business_day_weekends_excluded") is not True:
        missing_meaning = (
            f"The text names {anchor} and {days} business days, but the business-day meaning is missing, so the notice date cannot be determined."
            if not use_typed
            else (
                f"A typed quarter-end {anchor} was provided with {days} business days, but the business-day meaning is missing, "
                "so the notice date cannot be determined."
            )
        )
        entries.append(_undated(notice, missing_meaning))
        return entries
    if business_day.attributes.get("business_day_holidays_excluded") is True:
        entries.append(
            _undated(
                notice,
                f"The text excludes holidays but does not list them, so the notice date after {anchor} cannot be determined.",
            )
        )
        return entries
    counted = _add_business_days(parse_iso_date(anchor), days)
    if about_inventory:
        counted_statement = (
            f"Excess-and-obsolete notice for the quarter ending {anchor} is due {counted.isoformat()}, "
            f"which is {days} business days after that date."
        )
    else:
        counted_statement = (
            f"Notice is due {counted.isoformat()}, which is {days} business days after {anchor}."
        )
    if use_typed:
        # Assumption only: do not invent a derived fact or write the typed date into fact text.
        assert typed_quarter_end is not None
        entries.append(
            CalendarEntry(
                id=stable_id("calendar", counted.isoformat(), "eo-notice-typed"),
                kind="assumption",
                domain="excess_and_obsolete" if about_inventory else "notice",
                description=(
                    f"{counted_statement} Your date, not from the contract. "
                    f"Counted from the typed quarter-end {typed_quarter_end}."
                ),
                date=counted.isoformat(),
                operative=True,
                citations=_quotes(notice, business_day),
                basis=(
                    "Your date, not from the contract. "
                    "Business days are the days the cited definition leaves in: Monday through Friday, with no holiday removed."
                ),
                depends_on=[notice.id, business_day.id],
            )
        )
        return entries
    inference = _inference_candidate(
        statement=counted_statement,
        notice=notice,
        extra=[business_day],
        attributes={"date": counted.isoformat(), "date_role": "eo_notice"},
        depends=[notice.id, business_day.id],
    )
    accepted, rejected = review_candidates([inference], documents)
    if rejected or not accepted:
        warnings.append(rejected[0].reason if rejected else "The business-day notice could not be cited.")
        return entries
    derived.append(inference)
    entries.append(
        CalendarEntry(
            id=stable_id("calendar", counted.isoformat(), "eo-notice"),
            kind="inference",
            domain="excess_and_obsolete" if about_inventory else "notice",
            description=inference.statement,
            date=counted.isoformat(),
            operative=True,
            citations=_quotes(notice, business_day),
            basis="Business days are the days the cited definition leaves in: Monday through Friday, with no holiday removed.",
            depends_on=[notice.id, business_day.id],
        )
    )
    return entries


# Day-count notice periods that are not tied to an anniversary or a business-day anchor.
# The more specific reading of a sentence wins: a termination or end-of-life sentence
# also yields a general ``notice_days`` fact, and only one calendar entry is kept for it.
_PERIOD_KEYS: tuple[tuple[str, str], ...] = (
    ("termination_notice_days", "termination"),
    ("eol_notice_days", "end_of_life"),
    ("notice_days", "general"),
)

_PERIOD_LABELS = {
    "termination": "Termination notice",
    "end_of_life": "End-of-life notice",
    "general": "Notice",
}

_UNDATED_REASONS = {
    "termination": (
        "It is counted back from a termination date the terminating party chooses, "
        "so no calendar date can be determined from the text."
    ),
    "end_of_life": (
        "It is counted back from an end-of-life or last-time-buy date the text does not state, "
        "so no calendar date can be determined."
    ),
    "general": "The text does not state a dated event to count it from, so no calendar date can be determined.",
}

# A notice period is dated only when the sentence itself counts it back from the end of the term,
# for example "at least ninety (90) days before the expiration of the initial term".
_BEFORE_TERM_END = re.compile(
    r"\b(?:before|prior\s+to)\s+(?:the\s+)?(?:scheduled\s+)?(?:expiration|expiry|end)\s+of\s+"
    r"(?:the\s+|this\s+)?(?:initial\s+|then[-\s]current\s+|current\s+)?(?:term|agreement)\b",
    re.IGNORECASE,
)
_RENEWS = re.compile(r"\brenew|then[-\s]current", re.IGNORECASE)


def _period_notices(facts: list[Fact], handled: list[Fact | None]) -> list[tuple[Fact, int, str]]:
    seen: set[tuple[str, str]] = {
        (citation.document_id, citation.quote)
        for fact in handled
        if fact is not None
        for citation in fact.citations
    }
    seen_periods: set[tuple[str, str, int]] = set()
    found: list[tuple[Fact, int, str]] = []
    for key, kind in _PERIOD_KEYS:
        for fact in facts:
            if not fact.operative or fact.attributes.get("conflicting") is True:
                continue
            value = fact.attributes.get(key)
            if not isinstance(value, int) or isinstance(value, bool) or not fact.citations:
                continue
            sources = {(citation.document_id, citation.quote) for citation in fact.citations}
            periods = {(document_id, quote, value) for document_id, quote in sources}
            if sources & seen or periods & seen_periods:
                continue
            seen_periods |= periods
            found.append((fact, value, kind))
    return found


def _period_notice(
    notice: Fact,
    days: int,
    kind: str,
    term_end: Fact | None,
    derived: list[Candidate],
    documents: dict[str, tuple[str, str]],
    warnings: list[str],
) -> list[CalendarEntry]:
    label = _PERIOD_LABELS[kind]
    quote = " ".join(citation.quote for citation in notice.citations)
    tied_to_term_end = _BEFORE_TERM_END.search(quote) is not None
    if not tied_to_term_end:
        return [
            _undated(
                notice,
                f"{label} period is {days} days. {_UNDATED_REASONS[kind]}",
                basis="The cited clause states the notice period but no date to count it from.",
                suffix="notice-period",
            )
        ]
    if term_end is None:
        return [
            _undated(
                notice,
                f"{label} is due {days} days before the end of the term, but the text does not state "
                "when the term ends, so the notice date cannot be determined.",
                basis="The cited clause counts the notice back from the end of the term. The term end is not stated.",
                suffix="notice-period",
            )
        ]
    end = parse_iso_date(str(term_end.attributes["date"]))
    due = end - timedelta(days=days)
    statement = (
        f"{label} for the term ending {end.isoformat()} is due {due.isoformat()}, "
        f"which is {days} days before that date."
    )
    inference = _inference_candidate(
        statement=statement,
        notice=notice,
        extra=[term_end],
        attributes={"date": due.isoformat(), "date_role": f"{kind}_notice"},
        depends=[notice.id, term_end.id],
    )
    accepted, rejected = review_candidates([inference], documents)
    if rejected or not accepted:
        warnings.append(rejected[0].reason if rejected else f"The {label.lower()} date could not be cited.")
        return [
            _undated(
                notice,
                f"{label} is due {days} days before the end of the term, but the counted date could not be cited, "
                "so the notice date cannot be determined.",
                suffix="notice-period",
            )
        ]
    derived.append(inference)
    basis = f"Counted {days} calendar days back from the stated term end, as the cited clause requires."
    if _RENEWS.search(quote):
        basis += " Only the stated term end is dated. A renewal term ends on a date the text does not state."
    return [
        CalendarEntry(
            id=stable_id("calendar", due.isoformat(), f"{kind}-notice"),
            kind="inference",
            domain=notice.domain,
            description=statement,
            date=due.isoformat(),
            operative=True,
            citations=_quotes(notice, term_end),
            basis=basis,
            depends_on=[notice.id, term_end.id],
        )
    ]


def _anniversary(effective: date, year: int) -> tuple[date, bool]:
    try:
        return effective.replace(year=year), False
    except ValueError:
        return date(year, 2, 28), True


def _add_business_days(anchor: date, days: int) -> date:
    current = anchor
    remaining = days
    while remaining:
        current += timedelta(days=1)
        if current.weekday() < 5:
            remaining -= 1
    return current


def _inference_candidate(
    statement: str,
    notice: Fact,
    extra: list[Fact],
    attributes: dict[str, str | int | float | bool | None],
    depends: list[str],
) -> Candidate:
    first = notice.citations[0]
    candidate = Candidate(
        kind="inference",
        domain=notice.domain,
        statement=statement,
        operative=True,
        section=notice.section,
        citation_section=first.section,
        document_id=first.document_id,
        document_name=first.document_name,
        quote=first.quote,
        attributes=attributes,
        depends_on=[item for item in depends if item],
    )
    for fact in extra:
        citation = fact.citations[0]
        if citation.quote == first.quote and citation.document_id == first.document_id:
            continue
        candidate.extra_quotes.append((citation.document_id, citation.document_name, citation.section, citation.quote))
    return candidate


def _from_fact(fact: Fact, iso: str, basis: str) -> CalendarEntry:
    return CalendarEntry(
        id=stable_id("calendar", fact.id, iso),
        kind="fact",
        domain=fact.domain,
        description=fact.statement,
        date=iso,
        operative=fact.operative,
        citations=list(fact.citations),
        basis=basis,
        depends_on=[fact.id],
    )


def _undated(
    fact: Fact,
    description: str,
    basis: str = "The cited text does not supply every date needed to count this deadline.",
    suffix: str = "undated",
) -> CalendarEntry:
    return CalendarEntry(
        id=stable_id("calendar", fact.id, suffix),
        kind="fact",
        domain=fact.domain,
        description=description,
        date=None,
        operative=fact.operative,
        citations=list(fact.citations),
        basis=basis,
        depends_on=[fact.id],
    )


def _quotes(*facts: Fact):
    citations = []
    seen: set[tuple[str, str]] = set()
    for fact in facts:
        for citation in fact.citations:
            key = (citation.document_id, citation.quote)
            if key in seen:
                continue
            seen.add(key)
            citations.append(citation)
    return citations


def _one(facts: list[Fact], key: str, value: str) -> Fact | None:
    matches = [fact for fact in facts if fact.operative and fact.attributes.get(key) == value]
    return matches[0] if matches else None


def _one_attr(facts: list[Fact], key: str) -> Fact | None:
    matches = [
        fact
        for fact in facts
        if fact.operative and key in fact.attributes and fact.attributes.get("conflicting") is not True
    ]
    values = {fact.attributes[key] for fact in matches}
    if len(values) != 1:
        return None
    return matches[-1]


def _business_day_rule(facts: list[Fact]) -> Fact | None:
    matches = [
        fact
        for fact in facts
        if fact.operative and fact.domain == "definition" and fact.attributes.get("defined_term") == "Business Day"
    ]
    return matches[-1] if matches else None
