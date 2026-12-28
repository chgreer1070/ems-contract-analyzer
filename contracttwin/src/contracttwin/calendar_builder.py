"""Build notice and deadline dates from cited facts.

A date is included only when the text states it, or when it can be counted
from dates and day counts the text states. Otherwise the entry has no date and
says the date cannot be determined.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from contracttwin.extract_rules import independent_notice_period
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
    conflicts = []
    for role in ("agreement_effective", "term_end"):
        anchors = [fact for fact in facts if fact.operative and fact.attributes.get("date_role") == role]
        if len({item.attributes.get("date") for item in anchors}) > 1:
            conflicts.extend(anchors)
            warnings.append(f"Conflicting {role.replace('_', ' ')} dates. The notice date cannot be determined.")
            if role == "agreement_effective":
                effective = None
            else:
                term_end = None
    amendments = [fact for fact in facts if fact.attributes.get("date_role") == "amendment_effective" and fact.operative]
    business_day = _business_day_rule(facts)
    typed = _typed_notice_dates(facts, typed_quarter_end, warnings)

    for fact in [effective, term_end, *amendments]:
        if fact is None:
            continue
        iso = str(fact.attributes.get("date"))
        entries.append(_from_fact(fact, iso, "The date is stated in the cited text."))

    handled: list[Fact | None] = []
    # Only the stated dates accepted for ordering amendments may delimit a version.
    boundaries: dict[str, Fact] = {}
    for amendment in amendments:
        doc = amendment.citations[0].document_id
        if (amendment_dates or {}).get(doc) == parse_iso_date(str(amendment.attributes["date"])):
            boundaries.setdefault(doc, amendment)
    # Shared agreement anniversaries are emitted once; per-rule notice IDs stay distinct.
    emitted_anniversaries: set[str] = set()
    for history in _anniversary_histories(facts):
        current = next((rule for rule in reversed(history) if rule.operative), None)
        if history and effective and term_end:
            windows = _notice_windows(history, boundaries)
            if windows is None:
                message = "The price-notice date cannot be determined because an amendment effective date could not be cited."
                warnings.append(message)
                hold = _undated(history[-1], message)
                hold.citations = _quotes(history[-1], *history)
                hold.depends_on = [rule.id for rule in history]
                entries.append(hold)
            else:
                entries.extend(
                    _anniversaries(
                        windows, effective, term_end, derived, documents, warnings, emitted_anniversaries
                    )
                )
            # Date historical anniversary deadlines without marking superseded
            # quotations as handling a later ordinary replacement notice.
            handled.extend(rule for rule in history if rule.operative)
        elif current or conflicts:
            rule = current or history[-1]
            reason = "conflicting dates are stated" if conflicts else "the effective date or the term end is missing"
            hold = _undated(rule, f"The price-notice rule is stated, but the calendar date cannot be determined because {reason}.")
            hold.citations = _quotes(rule, *history, *conflicts)
            hold.depends_on = list(dict.fromkeys(item.id for item in history + conflicts))
            entries.append(hold)
            handled.append(rule)

    for notice in facts:
        attrs = notice.attributes
        if not notice.operative or "notice_business_days" not in attrs:
            continue
        handled.append(notice)
        if attrs.get("conflicting"):
            entries.append(_undated(notice, "The notice date cannot be determined. Review the trigger and period."))
        else:
            entries.extend(_business_day_notice(
                notice, business_day, derived, documents, warnings, typed.get(notice.id),
                eligible=notice.id in typed,
            ))

    for notice, days, kind, scope in _period_notices(facts, handled):
        entries.extend(_period_notice(notice, days, kind, scope, term_end, derived, documents, warnings))

    extra_facts, rejected = review_candidates(derived, documents)
    for item in rejected:
        warnings.append(item.reason)
    return entries, extra_facts, warnings


def _typed_notice_dates(facts: list[Fact], value: str | None, warnings: list[str]) -> dict[str, str | None]:
    """Bind a user assumption only to unresolved quarterly inventory rules."""
    if value and (parse_iso_date(value).isoformat() != value or value[5:] not in {"03-31", "06-30", "09-30", "12-31"}):
        raise ValueError("Use a calendar quarter-end as YYYY-MM-DD.")
    notices = [
        f for f in facts if f.operative and "notice_business_days" in f.attributes
        and f.attributes.get("notice_topic") == "excess_and_obsolete"
    ]
    named = [f for f in notices if f.attributes.get("anchor_date")]

    def same_rule(rule: Fact, example: Fact) -> bool:
        # The contract may state its example in a second sentence, using
        # "that notice" without repeating the party or the quarter-end label.
        a, b = rule.attributes, example.attributes
        return (
            rule.section == example.section
            and any(x.document_id == y.document_id for x in rule.citations for y in example.citations)
            and all(a.get(k) == b.get(k) for k in ("notice_business_days", "anchor_relation"))
            and (not a.get("notice_party") or not b.get("notice_party") or a["notice_party"] == b["notice_party"])
        )

    eligible = {
        f.id: value for f in notices
        if f.attributes.get("quarter_input_eligible") and not f.attributes.get("conflicting")
        and not any(same_rule(f, example) for example in named)
    }
    if value and not eligible:
        reason = (
            f"the contract text already names the quarter-end {named[0].attributes['anchor_date']}"
            if named else "no unambiguous undated quarterly E&O notice was found"
        )
        warnings.append(f"The typed quarter-end {value} was not used because {reason}.")
    return eligible


_ANNIVERSARY_KEYS = (
    "notice_days_before_anniversary", "notice_days_after_anniversary",
    "notice_days_unresolved_anniversary",
)


def _anniversary_histories(facts: list[Fact]) -> list[list[Fact]]:
    """Link adjacent versions, keeping independent simultaneous duties separate."""
    sections = {}
    for fact in facts:
        attrs = fact.attributes
        direction = next((key for key in _ANNIVERSARY_KEYS if key in attrs), None)
        version = attrs.get("notice_version")
        if not direction or not (fact.operative or "notice_superseded_by" in attrs):
            continue
        # Multiple substitutions within one instrument share one effective instant.
        # Keep the intermediate evidence but give it no independent time in force.
        if not fact.operative and version and version == attrs.get("notice_superseded_by"):
            continue
        versions = sections.setdefault(fact.section, {})
        scope = (attrs.get("notice_party"), direction)
        versions.setdefault(version, {}).setdefault(scope, []).append(fact)

    histories = []
    for versions in sections.values():
        chains = []
        for version, current in versions.items():
            prior = [chain for chain in chains if version is not None
                     and chain[-1].attributes.get("notice_superseded_by") == version]
            remaining = dict(current)
            # Match unique stable duties first. A sole replacement can change
            # direction or party, including a simultaneous change of both.
            for priority in ("both", "party", "sole"):
                def matches(chain, scope):
                    previous = chain[-1].attributes
                    return priority == "sole" or (
                        previous.get("notice_party") == scope[0]
                        and (priority == "party" or scope[1] in previous)
                    )

                for key in list(remaining):
                    candidates = [chain for chain in prior if matches(chain, key)]
                    if len(candidates) != 1:
                        continue
                    chosen = candidates[0]
                    if sum(matches(chosen, k) for k in remaining) == 1:
                        chosen.extend(remaining.pop(key))
                        prior.remove(chosen)
            chains.extend(list(group) for group in remaining.values())
        histories.extend(chains)
    return histories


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
        source = rule.attributes.get("notice_version")
        if source is None:
            return None
        successor = rule.attributes.get("notice_superseded_by")
        lower = boundaries.get(str(source))
        upper = boundaries.get(str(successor)) if successor is not None else None
        if (source != "doc-base" and lower is None) or (successor is not None and upper is None):
            return None
        first = parse_iso_date(str(lower.attributes["date"])) if lower else date.min
        stop = parse_iso_date(str(upper.attributes["date"])) if upper else None
        if stop is not None and stop <= first:
            return None
        windows.append(_NoticeWindow(rule, first, stop, tuple(fact for fact in (lower, upper) if fact)))
    return windows


def _anniversaries(
    windows: list[_NoticeWindow],
    effective: Fact,
    term_end: Fact,
    derived: list[Candidate],
    documents: dict[str, tuple[str, str]],
    warnings: list[str],
    emitted_anniversaries: set[str],
) -> list[CalendarEntry]:
    start = parse_iso_date(str(effective.attributes["date"]))
    end = parse_iso_date(str(term_end.attributes["date"]))
    entries: list[CalendarEntry] = []
    if all("notice_days_unresolved_anniversary" in w.rule.attributes for w in windows):
        return [_undated(w.rule, "The notice date cannot be determined. Review the trigger and period.")
                for w in windows if w.rule.operative]
    if end.year > start.year + 40:
        warnings.append("Annual notices beyond the 40-year calculation limit require separate review.")
    for year in range(start.year + 1, min(start.year + 40, end.year) + 1):
        anniversary, assumed = _anniversary(start, year)
        if anniversary > end:
            break
        # Evaluate each lead time against its own [effective, superseded)
        # window. A longer or shorter lead time can leave zero or two dates.
        choices: list[tuple[date, _NoticeWindow, str, int]] = []
        unresolved = False
        for window in windows:
            attrs = window.rule.attributes
            if "notice_days_unresolved_anniversary" in attrs:
                # Unsupported direction is not a license to invent a date.
                days = int(attrs["notice_days_unresolved_anniversary"])
                # Even if the amendment falls between anniversary and possible
                # deadline, the unknown direction can affect this anniversary.
                for sign in (-1, 1):
                    try:
                        possible = anniversary + timedelta(days=sign * days)
                    except OverflowError:
                        unresolved = True
                        continue
                    if window.covers(possible) or window.covers(anniversary):
                        unresolved = True
                continue
            direction = "after" if "notice_days_after_anniversary" in attrs else "before"
            days = int(attrs[f"notice_days_{direction}_anniversary"])
            try:
                due = anniversary + timedelta(days=days if direction == "after" else -days)
            except OverflowError:
                if window.covers(anniversary):
                    unresolved = True
                continue
            if due >= start and window.covers(due):
                if attrs.get("conflicting"):
                    unresolved = True
                else:
                    choices.append((due, window, direction, days))
        # Identical repeats of the same lead time are one deadline, not competitors.
        # Keep every duplicate rule in evidence so all citations remain available.
        collapsed: list[tuple[date, _NoticeWindow, str, int]] = []
        by_due: dict[date, int] = {}
        for due, window, direction, days in choices:
            if due in by_due:
                idx = by_due[due]
                prior_due, prior, prior_dir, prior_days = collapsed[idx]
                seen = {fact.id for fact in (*prior.evidence, prior.rule)}
                extras: list[Fact] = []
                for fact in (window.rule, *window.evidence):
                    if fact.id not in seen:
                        seen.add(fact.id)
                        extras.append(fact)
                merged = _NoticeWindow(
                    rule=prior.rule,
                    first=prior.first,
                    stop=prior.stop,
                    evidence=(*prior.evidence, *extras),
                )
                collapsed[idx] = (prior_due, merged, prior_dir, prior_days)
            else:
                by_due[due] = len(collapsed)
                collapsed.append((due, window, direction, days))
        choices = collapsed
        if not choices and not unresolved and not any(window.covers(anniversary) for window in windows):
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
            if not any(item.kind == "assumption" and item.statement == assumption.statement for item in derived):
                derived.append(assumption)
            assumption_id = accepted[0].id
        anniversary_iso = anniversary.isoformat()
        # One shared anniversary entry per date keeps single-history IDs stable.
        emit_anniversary = anniversary_iso not in emitted_anniversaries
        anniversary_depends = [effective.id, term_end.id] + ([assumption_id] if assumption_id else [])
        if emit_anniversary:
            emitted_anniversaries.add(anniversary_iso)
            inference = _inference_candidate(
                statement=f"The anniversary of the effective date in {year} is {anniversary_iso}.",
                notice=effective,
                extra=[term_end],
                attributes={"date": anniversary_iso, "date_role": "anniversary"},
                depends=anniversary_depends,
            )
            derived.append(inference)
            entries.append(
                CalendarEntry(
                    id=stable_id("calendar", anniversary_iso, "anniversary"),
                    kind="inference",
                    domain="pricing",
                    description=inference.statement,
                    date=anniversary_iso,
                    operative=True,
                    citations=_quotes(effective, term_end),
                    basis="Counted one year at a time from the stated effective date, through the stated term end.",
                    depends_on=inference.depends_on,
                )
            )
        if anniversary < windows[0].first or unresolved or len(choices) != 1:
            if anniversary < windows[0].first:
                reason = "The anniversary predates the first applicable notice rule. Review retroactivity."
            elif unresolved:
                reason = "The direction, period or supported date range is uncertain. Review the cited text."
            elif len(choices) > 1:
                reason = (
                    "More than one deadline falls within the period when its notice rule was in force. "
                    "Review both versions immediately. Do not rely on the later date."
                )
            else:
                reason = "No candidate deadline falls within its rule's effective period. Review the transition."
            message = f"The price-notice date for the {anniversary_iso} anniversary cannot be determined. {reason}"
            warnings.append(message)
            sources = [effective, term_end]
            for window in windows:
                sources.extend([window.rule, *window.evidence])
            hold = _undated(windows[-1].rule, message, suffix=f"price-notice-{year}")
            hold.basis = reason
            hold.citations = _quotes(windows[-1].rule, *sources)
            hold.depends_on = list(dict.fromkeys([*anniversary_depends, *(f.id for f in sources)]))
            entries.append(hold)
            continue
        notice_date, selected, direction, days = choices[0]
        notice, evidence = selected.rule, selected.evidence
        notice_inference = _inference_candidate(
            statement=(
                f"Price-adjustment notice for the {anniversary.isoformat()} anniversary is due "
                f"{notice_date.isoformat()}, which is {days} days {direction} that anniversary."
            ),
            notice=notice,
            extra=[effective, term_end, *evidence],
            attributes={"date": notice_date.isoformat(), "date_role": "price_notice"},
            depends=[effective.id, term_end.id, notice.id, *(fact.id for fact in evidence)]
            + ([assumption_id] if assumption_id else []),
        )
        notice_inference.operative = notice.operative
        basis = (f"The clause in force on the notice date requires {days} calendar days {direction} "
                 "the anniversary. Assumes prospective amendments. Review retroactive or special transition terms.")
        if notice_date > end:
            basis += " The calculated date is after the stated term end. Review survival or renewal before relying on it."
            warnings.append(f"The price-notice date {notice_date.isoformat()} is after the stated term end; survival or renewal requires review.")
        derived.append(notice_inference)
        entries.append(
            CalendarEntry(
                id=stable_id("calendar", notice.id, anniversary.isoformat(), notice_date.isoformat(), "price-notice"),
                kind="inference",
                domain="notice",
                description=notice_inference.statement,
                date=notice_date.isoformat(),
                operative=notice.operative,
                citations=_quotes(notice, effective, term_end, *evidence),
                basis=basis,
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
    *, eligible: bool = False,
) -> list[CalendarEntry]:
    days = int(notice.attributes["notice_business_days"])
    anchor = notice.attributes.get("anchor_date")
    about_inventory = notice.attributes.get("notice_topic") == "excess_and_obsolete"
    relation = notice.attributes.get("anchor_relation")
    if relation not in ("business_days_before", "business_days_after"):
        return [_undated(notice, f"Notice period is {days} business days. The direction cannot be determined.")]
    direction = "before" if relation == "business_days_before" else "after"
    quarter = notice.attributes.get("quarter_notice") is True
    label = "Excess-and-obsolete notice" if about_inventory else "Notice"
    target = "the end of the calendar quarter" if quarter else "the stated trigger"
    recurring = (
        f"{label} is due {days} business days {direction} {target}. "
        "A date for any trigger the text does not name cannot be determined."
    )
    # A dated example following a recurring clause is not a second recurring rule.
    entries: list[CalendarEntry] = []
    use_typed = not isinstance(anchor, str) and typed_quarter_end is not None
    if not isinstance(anchor, str):
        entries.append(CalendarEntry(
            id=stable_id("calendar", notice.id, "recurring-notice"),
            kind="fact",
            domain="excess_and_obsolete" if about_inventory else "notice",
            description=recurring,
            typed_quarter_end_eligible=eligible,
            date=None,
            operative=notice.operative,
            citations=list(notice.citations),
            basis=("The clause states the rule. It does not list every quarter-end."
                   if quarter else "The cited clause states a business-day notice rule."),
            depends_on=[notice.id],
        ))
        if typed_quarter_end is None:
            return entries
        anchor = typed_quarter_end
    if business_day is None or business_day.attributes.get("business_day_weekends_excluded") is None:
        source = "The typed quarter-end is" if use_typed else "The text names"
        entries.append(
            _undated(
                notice,
                f"{source} {anchor} and the period is {days} business days, but the business-day meaning is missing or ambiguous, so the notice date cannot be determined.",
            )
        )
        return entries
    if business_day.attributes.get("business_day_holidays_excluded") is True:
        entries.append(
            _undated(
                notice,
                f"The text excludes holidays but does not list them, so the notice date {direction} {anchor} cannot be determined.",
            )
        )
        return entries
    trigger = parse_iso_date(anchor)
    try:
        if business_day.attributes["business_day_weekends_excluded"]:
            count = _subtract_business_days if direction == "before" else _add_business_days
            counted = count(trigger, days)
            basis = "Business days are the days the cited definition leaves in: Monday through Friday, with no holiday removed."
        else:
            counted = trigger + timedelta(days=days if direction == "after" else -days)
            basis = "The cited definition includes Saturdays and Sundays. No holiday is removed."
    except OverflowError:
        entries.append(_undated(notice, "The notice falls outside the supported date range."))
        return entries
    subject = f"{label} for the quarter ending {anchor}" if quarter else label
    counted_statement = (
        f"{subject} is due {counted.isoformat()}, which is {days} business days {direction} {anchor}."
    )
    if use_typed:
        entries.append(CalendarEntry(
            id=stable_id("calendar", notice.id, anchor, counted.isoformat(), "eo-notice-typed"),
            kind="assumption",
            domain="excess_and_obsolete",
            description=f"{counted_statement} Your date, not from the contract. Counted from the typed quarter-end {anchor}.",
            date=counted.isoformat(),
            operative=True,
            citations=_quotes(notice, business_day),
            basis=f"Your date, not from the contract. {basis}",
            depends_on=[notice.id, business_day.id],
        ))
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
        return [_undated(notice, "The notice date cannot be determined because the required citation failed.")]
    derived.append(inference)
    entries.append(
        CalendarEntry(
            id=stable_id("calendar", notice.id, counted.isoformat(), "eo-notice"),
            kind="inference",
            domain="excess_and_obsolete" if about_inventory else "notice",
            description=inference.statement,
            date=counted.isoformat(),
            operative=True,
            citations=_quotes(notice, business_day),
            basis=basis,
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


def _period_notices(facts: list[Fact], handled: list[Fact | None]) -> list[tuple[Fact, int, str, str]]:
    seen: set[tuple[str, str]] = {
        (citation.document_id, citation.quote)
        for fact in handled
        if fact is not None
        for citation in fact.citations
    }
    # A citation covers the whole source line. An ordinary day count extracted
    # independently can share that line with a business-day or anniversary rule.
    ordinary_periods = {
        (citation.document_id, citation.quote, fact.attributes["notice_days"])
        for fact in facts
        if fact.operative and "notice_days" in fact.attributes and not fact.attributes.get("conflicting")
        for citation in fact.citations
    }
    seen_periods: set[tuple[str, str, int]] = set()
    found: list[tuple[Fact, int, str, str]] = []
    for key, kind in _PERIOD_KEYS:
        for fact in facts:
            if not fact.operative or fact.attributes.get("conflicting") is True:
                continue
            value = fact.attributes.get(key)
            if not isinstance(value, int) or isinstance(value, bool) or not fact.citations:
                continue
            sources = {(citation.document_id, citation.quote) for citation in fact.citations}
            periods = {(document_id, quote, value) for document_id, quote in sources}
            if periods & seen_periods or (sources & seen and not periods & ordinary_periods):
                continue
            quote = " ".join(citation.quote for citation in fact.citations)
            scope = independent_notice_period(quote, value) if sources & seen else quote
            if scope is None:
                continue
            seen_periods |= periods
            found.append((fact, value, kind, scope))
    return found


def _period_notice(
    notice: Fact,
    days: int,
    kind: str,
    scope: str,
    term_end: Fact | None,
    derived: list[Candidate],
    documents: dict[str, tuple[str, str]],
    warnings: list[str],
) -> list[CalendarEntry]:
    label = _PERIOD_LABELS[kind]
    # Citations include the old words and the amendment instruction. Only
    # the trigger extracted from the conformed clause can authorize a date.
    # Do not re-scan the full citation chain: superseded wording can still match.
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
    if notice.attributes.get("mentions_renewal") or _RENEWS.search(scope):
        basis += " Only the stated term end is dated. A renewal term ends on a date the text does not state."
    return [
        CalendarEntry(
            id=stable_id("calendar", notice.id, due.isoformat(), f"{kind}-notice"),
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


def _subtract_business_days(anchor: date, days: int) -> date:
    current = anchor
    remaining = days
    while remaining:
        current -= timedelta(days=1)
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
    # Substitution notices can rest on an instruction and the original quoted language.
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


def _business_day_rule(facts: list[Fact]) -> Fact | None:
    matches = [
        fact
        for fact in facts
        if fact.operative and fact.domain == "definition"
        and str(fact.attributes.get("defined_term")).casefold() == "business day"
    ]
    conventions = {
        (fact.attributes.get("business_day_weekends_excluded"), fact.attributes.get("business_day_holidays_excluded"))
        for fact in matches
    }
    return matches[-1] if len(conventions) == 1 else None
