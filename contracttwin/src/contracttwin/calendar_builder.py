"""Build notice and deadline dates from cited facts.

A date is included only when the text states it, or when it can be counted
from dates and day counts the text states. Otherwise the entry has no date and
says the date cannot be determined.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from contracttwin.models import CalendarEntry, Fact
from contracttwin.quote_check import Candidate, review_candidates
from contracttwin.textutil import parse_iso_date, stable_id


def build_calendar(
    facts: list[Fact],
    documents: dict[str, tuple[str, str]],
    typed_quarter_end: str | None = None,
    *,
    amendment_dates: dict[str, date] | None = None,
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

    history = _price_history(facts, price_notice)
    if history and effective and term_end:
        # Only the stated dates accepted for ordering amendments may delimit a version.
        boundaries: dict[str, Fact] = {}
        for amendment in amendments:
            doc = amendment.citations[0].document_id
            if (amendment_dates or {}).get(doc) == parse_iso_date(str(amendment.attributes["date"])):
                boundaries.setdefault(doc, amendment)
        windows = _notice_windows(history, boundaries)
        if windows is None:
            message = "The price-notice date cannot be determined because an amendment effective date could not be cited."
            warnings.append(message)
            entries.append(_undated(history[-1], message))
        else:
            entries.extend(_anniversaries(windows, effective, term_end, derived, documents, warnings))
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


def _price_history(facts: list[Fact], current: Fact | None) -> list[Fact]:
    """A replacement can retire a rule altogether. Keep its prior deadlines."""
    rules = [
        fact for fact in facts
        if "notice_days_before_anniversary" in fact.attributes
        and (fact.operative or "notice_superseded_by" in fact.attributes)
    ]
    if current:
        return [rule for rule in rules if rule.section == current.section]
    # Never resolve competing current rules by picking a historical value.
    if any(rule.operative for rule in rules) or len({rule.section for rule in rules}) != 1:
        return []
    return rules


@dataclass(frozen=True)
class _NoticeWindow:
    rule: Fact
    first: date
    stop: date | None
    evidence: tuple[Fact, ...]

    def covers(self, day: date) -> bool:
        return self.first <= day and (self.stop is None or day < self.stop)


def _notice_windows(history: list[Fact], boundaries: dict[str, Fact]) -> list[_NoticeWindow] | None:
    windows = []
    for rule in history:
        source = rule.attributes.get("notice_version", "doc-base")
        successor = rule.attributes.get("notice_superseded_by")
        lower = boundaries.get(str(source))
        upper = boundaries.get(str(successor)) if successor is not None else None
        if (source != "doc-base" and lower is None) or (successor is not None and upper is None):
            return None
        first = parse_iso_date(str(lower.attributes["date"])) if lower else date.min
        stop = parse_iso_date(str(upper.attributes["date"])) if upper else None
        windows.append(_NoticeWindow(rule, first, stop, tuple(fact for fact in (lower, upper) if fact)))
    return windows


def _anniversaries(
    windows: list[_NoticeWindow],
    effective: Fact,
    term_end: Fact,
    derived: list[Candidate],
    documents: dict[str, tuple[str, str]],
    warnings: list[str],
) -> list[CalendarEntry]:
    start = parse_iso_date(str(effective.attributes["date"]))
    end = parse_iso_date(str(term_end.attributes["date"]))
    entries: list[CalendarEntry] = []
    for year in range(start.year + 1, min(start.year + 40, end.year) + 1):
        anniversary, assumed = _anniversary(start, year)
        if anniversary > end:
            break
        # Evaluate each lead time against its own [effective, superseded)
        # window. A longer or shorter lead time can leave zero or two dates.
        choices: dict[date, _NoticeWindow] = {}
        for window in windows:
            days = int(window.rule.attributes["notice_days_before_anniversary"])
            if days >= anniversary.toordinal():
                continue
            due = anniversary - timedelta(days=days)
            if due >= start and window.covers(due):
                choices[due] = window
        if not choices and not any(window.covers(anniversary) for window in windows):
            # The agreement did not yet have this rule, or it was removed.
            continue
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
                continue
            derived.append(assumption)
            assumption_id = accepted[0].id
        inference = _inference_candidate(
            statement=f"The anniversary of the effective date in {year} is {anniversary.isoformat()}.",
            notice=effective,
            extra=[term_end],
            attributes={"date": anniversary.isoformat(), "date_role": "anniversary"},
            depends=[effective.id, term_end.id] + ([assumption_id] if assumption_id else []),
        )
        derived.append(inference)
        entries.append(
            CalendarEntry(
                id=stable_id("calendar", anniversary.isoformat(), "anniversary"),
                kind="inference",
                domain="pricing",
                description=inference.statement,
                date=anniversary.isoformat(),
                operative=True,
                citations=_quotes(effective, term_end),
                basis="Counted one year at a time from the stated effective date, through the stated term end.",
                depends_on=inference.depends_on,
            )
        )
        if len(choices) != 1:
            message = (
                f"The price-notice date for the {anniversary.isoformat()} anniversary cannot be determined. "
                "Review the notice periods and their effective dates."
            )
            warnings.append(message)
            sources = [effective, term_end]
            for window in windows:
                sources.extend([window.rule, *window.evidence])
            hold = _undated(windows[-1].rule, message, suffix=f"price-notice-{year}")
            hold.citations = _quotes(*sources)
            hold.depends_on = list(dict.fromkeys([*inference.depends_on, *(f.id for f in sources)]))
            entries.append(hold)
            continue
        notice_date, selected = next(iter(choices.items()))
        notice, evidence = selected.rule, selected.evidence
        days = int(notice.attributes["notice_days_before_anniversary"])
        notice_inference = _inference_candidate(
            statement=(
                f"Price-adjustment notice for the {anniversary.isoformat()} anniversary is due "
                f"{notice_date.isoformat()}, which is {days} days before that anniversary."
            ),
            notice=notice,
            extra=[effective, term_end, *evidence],
            attributes={"date": notice_date.isoformat(), "date_role": "price_notice"},
            depends=[effective.id, term_end.id, notice.id, *(fact.id for fact in evidence)]
            + ([assumption_id] if assumption_id else []),
        )
        notice_inference.operative = notice.operative
        derived.append(notice_inference)
        entries.append(
            CalendarEntry(
                id=stable_id("calendar", anniversary.isoformat(), notice_date.isoformat(), "price-notice"),
                kind="inference",
                domain="notice",
                description=notice_inference.statement,
                date=notice_date.isoformat(),
                operative=notice.operative,
                citations=_quotes(notice, effective, term_end, *evidence),
                basis=f"The clause in force on the notice date requires {days} calendar days before the anniversary.",
                depends_on=notice_inference.depends_on,
            )
        )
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
    # Citations include the old words and the amendment instruction. Only
    # the trigger extracted from the conformed clause can authorize a date.
    if notice.attributes.get("ambiguous_term_end"):
        return [_undated(
            notice,
            f"{label} period is {days} days. The clause names alternative triggers, so the date cannot be determined.",
            basis="Review the competing triggers in the cited clause.",
            suffix="notice-period",
        )]
    if notice.attributes.get("before_term_end") is not True:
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
    if notice.attributes.get("mentions_renewal"):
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
    for citation in _quotes(notice, *extra)[1:]:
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
    seen: set[tuple[str, str | None, str]] = set()
    for fact in facts:
        for citation in fact.citations:
            key = (citation.document_id, citation.section, citation.quote)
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
