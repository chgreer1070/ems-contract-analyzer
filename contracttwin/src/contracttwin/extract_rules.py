"""Deterministic reading rules for the first-priority EMS terms.

The rules quote whole lines. They do not paraphrase a citation. A computed
date or dollar figure is not created here; later steps do that and label it.
"""

from __future__ import annotations

import re

from contracttwin.models import Citation
from contracttwin.precedence import Ledger, SectionVersion, line_sources
from contracttwin.pricing import conditional_price_lines, looks_like_price_table, read_prices
from contracttwin.quote_check import Candidate
from contracttwin.segment import match_heading
from contracttwin.terms import period_anchor, term_candidates
from contracttwin.textutil import (
    MIN_QUOTE_CHARS,
    AmbiguousAmendmentDate,
    amendment_effective_date_on_line,
    date_after_phrase,
    find_dates,
    iter_dates,
    joined_declaration,
    parenthetical_agrees,
)

DAYS_RE = re.compile(
    r"\b(?P<label>[A-Za-z][A-Za-z \-]{0,80}?)\s*\((?P<num>\d+)\)\s+(?P<unit>business days|days)\b",
    re.IGNORECASE,
)
PERCENT_RE = re.compile(
    r"\b(?P<label>[A-Za-z][A-Za-z \-]{0,80}?)\s+percent\s*\((?P<num>\d+(?:\.\d+)?)%\)",
    re.IGNORECASE,
)
PRICE_RE = re.compile(
    r"unit price for product (?P<sku>[A-Za-z0-9\-]+) is USD (?P<amount>\d+\.\d{2})",
    re.IGNORECASE,
)
DEFINITION_RE = re.compile(
    r"\"(?P<term>[^\"]+)\"(?:\s+or\s+\"(?P<alias>[^\"]+)\")?\s+means\s+(?P<meaning>.+)$"
)
SURVIVAL_RE = re.compile(
    r"Sections?\s+(?P<body>[0-9]+(?:\s*,\s*[0-9]+)*(?:\s*,?\s*and\s+[0-9]+)?)\s+survive",
    re.IGNORECASE,
)
EXPOSURE_RE = re.compile(
    r"(?P<what>Excess and Obsolete|margin|working capital|cash) exposure of USD (?P<amount>\d+\.\d{2})",
    re.IGNORECASE,
)
CROSS_RE = re.compile(r"Section\s+(\d+(?:\.\d+)*)")


def extract_rules(ledger: Ledger, amendments: list[tuple[str, str, str]]) -> tuple[list[Candidate], list[str]]:
    """`amendments` is (document_id, name, full text) in input order."""

    warnings: list[str] = []
    candidates: list[Candidate] = []
    if ledger.preamble is not None:
        candidates.extend(_preamble_facts(ledger.preamble, agreement=True))
    for versions in ledger.versions.values():
        for version in versions:
            candidates.extend(_section_facts(version, warnings))
    candidates.extend(substitution_facts(ledger))
    for document_id, name, text in amendments:
        # Lines before the first numbered heading are the preamble. A heading keeps its own number.
        section = "Preamble"
        raw_lines = text.split("\n")
        for index, raw_line in enumerate(raw_lines):
            header = match_heading(raw_line)
            if header is not None:
                section = header.group("num")
            # A text box or footnote stays in this section. The citation names that place.
            locator, line = _citation_locator(section, raw_line)
            wrapped = _wrapped_amendment_fact(
                raw_lines, index, text, document_id, name, section, locator, warnings
            )
            if wrapped is not None:
                candidates.append(wrapped)
            if "Amendment Effective Date" in line and find_dates(line):
                try:
                    dated = _date_fact(line, document_id, name, "amendment_effective", section)
                except AmbiguousAmendmentDate:
                    warnings.append(
                        f"{name} names more than one date for the Amendment Effective Date, so that line was not used."
                    )
                    dated = None
                if dated is not None:
                    if locator is not None:
                        dated.citation_section = locator
                    candidates.append(dated)
            if "this Amendment controls" in line:
                candidate = Candidate(
                    kind="fact",
                    domain="precedence",
                    statement="On and after its effective date, this amendment controls where it conflicts with the agreement.",
                    operative=True,
                    section=section,
                    document_id=document_id,
                    document_name=name,
                    quote=line,
                    attributes={"precedence": "amendment_controls"},
                )
                if locator is not None:
                    candidate.citation_section = locator
                candidates.append(candidate)
    return candidates, warnings


def _preamble_facts(version: SectionVersion, agreement: bool) -> list[Candidate]:
    found: list[Candidate] = []
    for raw_line in _lines(version.text):
        # A text box or footnote before the first numbered heading is still the preamble.
        # The fact keeps that section. The citation names the box or note and quotes its words.
        locator, line = _citation_locator(version.number, raw_line)
        if "Amendment Effective Date" in line:
            continue
        # "Effective Date" also appears in the term sentence as a cross-reference.
        # Only a line that sets the date ("entered into" / "as of") is the effective date.
        sets_effective_date = "entered into" in line.lower() or "as of" in line.lower()
        start = len(found)
        if agreement and sets_effective_date and re.search(r"\bEffective Date\b", line):
            dated = _date_fact(line, version.document_id, version.document_name, "agreement_effective", version.number)
            if dated is not None:
                found.append(dated)
        if agreement and re.search(r"\buntil\b", line):
            dated = _date_fact(line, version.document_id, version.document_name, "term_end", version.number)
            if dated is not None:
                found.append(dated)
        if locator is not None:
            for candidate in found[start:]:
                candidate.citation_section = locator
    return found


def _section_facts(version: SectionVersion, warnings: list[str]) -> list[Candidate]:
    found: list[Candidate] = []
    withheld_prices = conditional_price_lines(version.text, warnings, version.number)
    for index, raw_line in enumerate(version.text.split("\n")):
        if not raw_line.strip():
            continue
        locator, line = _citation_locator(version.number, raw_line)
        start = len(found)
        found.extend(_definitions(line, version))
        found.extend(_days(line, version, warnings))
        found.extend(_percents(line, version, warnings))
        price = PRICE_RE.search(line) if index not in withheld_prices else None
        if price is None and index not in withheld_prices:
            found.extend(_broad_prices(line, version, warnings))
        if price and not _span_is_historical(line, price.start(), price.end()):
            per_unit = "per unit" in line.lower()
            amount = price.group("amount")
            sku = price.group("sku")
            statement = (
                f"The unit price for product {sku} is USD {amount} per unit."
                if per_unit
                else f"The text states a price of USD {amount} for product {sku}."
            )
            found.append(
                Candidate(
                    kind="fact",
                    domain="pricing",
                    statement=statement,
                    operative=version.operative,
                    section=version.number,
                    document_id=version.document_id,
                    document_name=version.document_name,
                    quote=line,
                    attributes={
                        "sku": sku,
                        "unit_price": amount,
                        "currency": "USD",
                        "per_unit": per_unit,
                    },
                )
            )
        if not _line_negates_exposure(line):
            for exposure in EXPOSURE_RE.finditer(line):
                if _span_is_historical(line, exposure.start(), exposure.end()):
                    continue
                area = _explicit_area(exposure.group("what"))
                found.append(
                    Candidate(
                        kind="fact",
                        domain=_explicit_domain(area),
                        statement=f"The text states a {area.replace('_', ' ')} exposure of USD {exposure.group('amount')}.",
                        operative=version.operative,
                        section=version.number,
                        document_id=version.document_id,
                        document_name=version.document_name,
                        quote=line,
                        attributes={
                            "explicit_amount": exposure.group("amount"),
                            "explicit_currency": "USD",
                            "explicit_area": area,
                        },
                    )
                )
        survival = SURVIVAL_RE.search(line)
        if survival:
            numbers = ",".join(re.findall(r"\d+", survival.group("body")))
            found.append(
                Candidate(
                    kind="fact",
                    domain="survival",
                    statement=f"Sections {numbers.replace(',', ', ')} survive expiration or termination.",
                    operative=version.operative,
                    section=version.number,
                    document_id=version.document_id,
                    document_name=version.document_name,
                    quote=line,
                    attributes={"surviving_sections": numbers},
                )
            )
        if _is_obligation(line):
            found.append(
                Candidate(
                    kind="fact",
                    domain=_domain_for_line(line),
                    statement=line.strip(),
                    operative=version.operative,
                    section=version.number,
                    document_id=version.document_id,
                    document_name=version.document_name,
                    quote=line,
                    attributes={"obligation": True},
                )
            )
        if "calendar quarter ending" in line.lower():
            quarter_end = date_after_phrase(line, "ending")
            if quarter_end is not None:
                found.append(
                    Candidate(
                        kind="fact",
                        domain="notice",
                        statement=f"The text names the calendar quarter ending {quarter_end.isoformat()} for this notice.",
                        operative=version.operative,
                        section=version.number,
                        document_id=version.document_id,
                        document_name=version.document_name,
                        quote=line,
                        attributes={"quarter_end": quarter_end.isoformat()},
                    )
                )
        found.extend(term_candidates(line, version, warnings))
        if locator is not None:
            for candidate in found[start:]:
                candidate.citation_section = locator
        if version.line_sources is not None:
            _cite_line_sources(found[start:], version.line_sources[index], line)
    return found


def _source_citation(source: tuple[str, str, str, str]) -> tuple[str, str, str, str]:
    """(document_id, document_name, cited section, quote) for one stored source line."""

    document_id, document_name, section, raw_line = source
    locator, quote = _citation_locator(section, raw_line)
    return document_id, document_name, locator or section, quote


def _cite_line_sources(candidates: list[Candidate], sources: list[tuple[str, str, str, str]], line: str) -> None:
    """A line made by a word substitution is in no single document.

    Cite what it rests on instead: the amendment's instruction, then the line it changed.
    An unchanged line is cited where its words are written.
    """

    cited = [_source_citation(source) for source in sources]
    first, rest = cited[0], cited[1:]
    changed = first[3] != line
    for candidate in candidates:
        candidate.document_id, candidate.document_name, candidate.citation_section, candidate.quote = first
        candidate.extra_quotes = [*rest, *candidate.extra_quotes]
        if changed:
            candidate.attributes["changed_by_substitution"] = True


def substitution_facts(ledger: Ledger) -> list[Candidate]:
    """One fact per applied word substitution, citing the instruction and the words it changed."""

    found: list[Candidate] = []
    for item in ledger.substitutions:
        document_id, document_name, section, quote = _source_citation(item.instruction)
        places = "each place it appears" if item.count > 1 else "one place"
        extra: list[tuple[str, str, str, str | None]] = []
        for source in item.originals:
            citation = _source_citation(source)
            if citation not in extra and citation[3] != quote:
                extra.append(citation)
        found.append(
            Candidate(
                kind="fact",
                domain="precedence",
                statement=(
                    f'{document_name} replaces "{item.old}" with "{item.new}" in Section {item.number} '
                    f"({places}). The changed section is read as amended."
                ),
                operative=True,
                section=item.number,
                document_id=document_id,
                document_name=document_name,
                quote=quote,
                citation_section=section,
                extra_quotes=extra,
                attributes={
                    "substitution_section": item.number,
                    "substituted_from": item.old,
                    "substituted_to": item.new,
                    "substitution_count": item.count,
                },
            )
        )
    return found


_FOOTNOTE_LINE = re.compile(r"^\[footnote (?P<id>[^\]\n]+)\] (?P<body>.+)$")
_TEXT_BOX_LINE = re.compile(r"^\[text box\] (?P<body>.+)$")


def _citation_locator(section_number: str, line: str) -> tuple[str | None, str]:
    """Keep the numbered section for comparisons, and name the quote's place.

    A nested box is stored as ``[text box] [text box] ...``. Peel every leading
    marker so the quote is the words themselves. The place name stays the
    outer marker. A footnote marker already carries the number on the page,
    or ``XML id N`` when that number cannot be counted.
    """

    locator: str | None = None
    body = line
    while True:
        footnote = _FOOTNOTE_LINE.match(body)
        if footnote and footnote.group("body").strip():
            if locator is None:
                locator = f"Footnote {footnote.group('id').strip()}"
            body = footnote.group("body").strip()
            continue
        box = _TEXT_BOX_LINE.match(body)
        if box and box.group("body").strip():
            if locator is None:
                locator = f"Text box in section {section_number}"
            body = box.group("body").strip()
            continue
        break
    if locator is None:
        return None, line
    return locator, body


def _broad_prices(line: str, version: SectionVersion, warnings: list[str]) -> list[Candidate]:
    """Unit prices in other phrasings. The original "unit price for product" sentence is read above."""

    if looks_like_price_table(line):
        message = (
            f"Section {version.number} looks like a price table. Prices in tables are not read yet, "
            "so no unit price was taken from it."
        )
        if message not in warnings:
            warnings.append(message)
        return []
    found: list[Candidate] = []
    # read_prices skips amounts the text calls former or superseded.
    for reading in read_prices(line, warnings, version.number):
        attributes: dict[str, str | int | float | bool | None] = {
            "unit_price": reading.amount,
            "currency": reading.currency,
            "currency_as_written": reading.written_currency,
            "per_unit": reading.per_unit,
            "price_scope": reading.scope,
        }
        if reading.sku is not None:
            attributes["sku"] = reading.sku
        found.append(
            Candidate(
                kind="fact",
                domain="pricing",
                statement=reading.statement,
                operative=version.operative,
                section=version.number,
                document_id=version.document_id,
                document_name=version.document_name,
                quote=line,
                attributes=attributes,
            )
        )
    return found


def _definitions(line: str, version: SectionVersion) -> list[Candidate]:
    match = DEFINITION_RE.search(line)
    if not match:
        return []
    terms = [match.group("term")]
    if match.group("alias"):
        terms.append(match.group("alias"))
    found: list[Candidate] = []
    for term in terms:
        attributes: dict[str, str | int | float | bool | None] = {"defined_term": term}
        day_match = DAYS_RE.search(match.group("meaning"))
        if day_match and parenthetical_agrees(day_match.group("label"), int(day_match.group("num"))):
            if _is_firm_or_ncnr(term, line):
                attributes["ncnr_days"] = int(day_match.group("num"))
        if term.casefold() == "business day":
            meaning = match.group("meaning").strip().casefold()
            # A mention of Saturday and Sunday alone proves neither inclusion nor exclusion.
            meaning = re.sub(r"\. (?:the parties agree that )?public holidays are not excluded\.?$", "", meaning)
            rule = re.fullmatch(
                r"(?:any|every|a) (?:calendar )?day,? (other than|except|excluding|including) "
                r"(?:a )?saturday,? (?:and |or )?(?:a )?sunday(?:,? (?:and |or )?(?:a )?(?:public )?holidays?)?\.?",
                meaning,
            )
            if rule:
                excludes = rule[1] != "including"
                attributes["business_day_weekends_excluded"] = excludes
                attributes["business_day_holidays_excluded"] = excludes and "holiday" in meaning
            elif meaning.rstrip(".") in ("monday through friday", "monday to friday"):
                attributes["business_day_weekends_excluded"] = True
                attributes["business_day_holidays_excluded"] = False
        found.append(
            Candidate(
                kind="fact",
                domain="definition",
                statement=f'"{term}" means {match.group("meaning").strip()}',
                operative=version.operative,
                section=version.number,
                document_id=version.document_id,
                document_name=version.document_name,
                quote=line,
                attributes=attributes,
            )
        )
    return found


_NOTICE_PARTIES = r"customer|manufacturer|supplier|buyer|seller|either party"
_NOTICE_VERB = r"\s+(?:shall|must|may)\b"
_NOTICE_PARTY = re.compile(rf"\b({_NOTICE_PARTIES}){_NOTICE_VERB}", re.I)
# A coordinated obligation starts a new scope only with its own party and verb.
# Keep alternatives and lists of dates together for the ambiguity check.
_NOTICE_BOUNDARY = re.compile(rf"[.;]|\band\s+(?=(?:{_NOTICE_PARTIES}){_NOTICE_VERB})", re.I)


def independent_notice_period(quote: str, days: int) -> str | None:
    """Identify a separate calendar-day rule in a quote already used for another notice."""
    scopes = [
        scope for scope in _NOTICE_BOUNDARY.split(quote)
        if re.search(rf"\({days}\)\s+days\b", scope, re.I)
    ]
    if len(scopes) != 1 or "notice" not in scopes[0].lower():
        return None
    scope = scopes[0]
    if len(DAYS_RE.findall(scope)) != 1 or re.search(r"\b(or|whichever|anniversary)\b", scope, re.I):
        return None
    return scope


def _days(line: str, version: SectionVersion, warnings: list[str]) -> list[Candidate]:
    found: list[Candidate] = []
    for match in DAYS_RE.finditer(line):
        digits = int(match.group("num"))
        if not parenthetical_agrees(match.group("label"), digits):
            warnings.append(
                f"Section {version.number} writes a number that does not match the digits in parentheses, so that number was not used."
            )
            continue
        unit = match.group("unit").lower()
        domain, key = _day_key(line, unit, match.start(), match.end())
        if key is None:
            continue
        historical = _span_is_historical(line, match.start(), match.end())
        operative = version.operative and not historical
        attributes: dict[str, str | int | float | bool | None] = {key: digits}
        if key.startswith("notice_"):
            *previous, prefix = _NOTICE_BOUNDARY.split(line[:match.start("num")])
            party = _NOTICE_PARTY.search(prefix)
            if party:
                attributes["notice_party"] = party[1].casefold()
        if key == "notice_days":
            attributes.update(period_anchor(line, match))
        if key in ("notice_days_before_anniversary", "notice_days_after_anniversary",
                   "notice_days_unresolved_anniversary") and not historical:
            # A version can inherit an unchanged line from a different document.
            # Its lifetime belongs to the section, not to the first citation.
            attributes["notice_version"] = version.document_id
            if version.superseded_by_document_id:
                attributes["notice_superseded_by"] = version.superseded_by_document_id
        if key == "notice_business_days":
            # Only bind a date immediately following this count and its trigger.
            # Never borrow the next date from a second sentence or another obligation.
            suffix = _NOTICE_BOUNDARY.split(line[match.end():], maxsplit=1)[0]
            relation = re.match(r"\s+(before|prior to|after|following)\s+", suffix, re.I)
            if relation:
                direction = "before" if relation[1].lower() in ("before", "prior to") else "after"
                attributes["anchor_relation"] = f"business_days_{direction}"
                target = suffix[relation.end():]
                quarter = re.match(r"(?:the )?(?:end of (?:the )?)?(?:calendar )?quarter\b", target, re.I)
                if quarter:
                    attributes["quarter_notice"] = True
                    rest = target[quarter.end():].strip(" ,")
                    # A typed date may fill a recurring quarter-end. It must
                    # never replace a failed date parse or a competing trigger.
                    if (
                        (not rest or re.match(r"^in which\b", rest, re.I))
                        and not re.search(r"\b(?:or|whichever|unless|except)\b|\d", rest, re.I)
                    ):
                        attributes["quarter_input_eligible"] = True
                    target = re.sub(r"^ending\s+", "", rest, flags=re.I)
                dates = iter_dates(re.split(r",?\s+see also\b", target, maxsplit=1, flags=re.I)[0])
                if len(dates) == 1 and dates[0][0] == 0 and not re.search(r"\b(?:or|whichever)\b", target, re.I):
                    attributes["anchor_date"] = dates[0][1].isoformat()
            # A heading or an explicit reference to "that notice" can supply
            # the topic. Never import another obligation's date or party.
            topic_text = prefix + suffix
            if previous and (
                re.fullmatch(r"\s*(?:\d+\s+)?(?:E&O|Excess and Obsolete) Notice\s*", previous[-1], re.I)
                or re.search(r"\b(?:that|such|this) notice\b", prefix, re.I)
            ):
                topic_text = previous[-1] + " " + topic_text
            attributes["notice_topic"] = (
                "excess_and_obsolete" if re.search(r"\b(?:obsolete|e&o)\b", topic_text, re.I) else "general"
            )
        found.append(
            Candidate(
                kind="fact",
                domain=domain,
                statement=_day_statement(key, digits, operative, line),
                operative=operative,
                section=version.number,
                document_id=version.document_id,
                document_name=version.document_name,
                quote=line,
                attributes=attributes,
            )
        )
    return found


def _percents(line: str, version: SectionVersion, warnings: list[str]) -> list[Candidate]:
    found: list[Candidate] = []
    for match in PERCENT_RE.finditer(line):
        digits = float(match.group("num"))
        if not parenthetical_agrees(match.group("label"), int(digits)):
            warnings.append(
                f"Section {version.number} writes a percent that does not match the digits in parentheses, so that percent was not used."
            )
            continue
        if re.search(r"shall not exceed|not exceed|\bcap\b", line, re.IGNORECASE):
            domain = "pricing"
            key = "adjustment_cap_percent"
            statement = f"The annual price adjustment cap is {match.group('num')} percent."
        elif "reduc" in line.lower() or "flexib" in line.lower():
            domain = "ncnr"
            key = "flexibility_percent"
            statement = f"Forecast flexibility outside the firm period is {match.group('num')} percent."
        else:
            continue
        found.append(
            Candidate(
                kind="fact",
                domain=domain,
                statement=statement,
                operative=version.operative,
                section=version.number,
                document_id=version.document_id,
                document_name=version.document_name,
                quote=line,
                attributes={key: match.group("num")},
            )
        )
    return found


def _wrapped_amendment_fact(
    lines: list[str],
    index: int,
    document_text: str,
    document_id: str,
    document_name: str,
    section: str,
    locator: str | None,
    warnings: list[str],
) -> Candidate | None:
    """A date whose label starts on the next line, quoted from the source lines."""

    try:
        wrapped = joined_declaration(lines, index)
    except AmbiguousAmendmentDate:
        warnings.append(
            f"{document_name} names more than one date for the Amendment Effective Date, so that line was not used."
        )
        return None
    if wrapped is None:
        return None
    _found, label_index = wrapped
    bodies: list[str] = []
    for raw in lines[index : label_index + 1]:
        _place, body = _citation_locator(section, raw)
        if body.strip():
            bodies.append(body)
    if not bodies:
        return None
    words = "\n".join(bodies)
    raw_slice = "\n".join(lines[index : label_index + 1])
    date_body = bodies[0]
    label_body = bodies[-1]
    extra: str | None = None
    if words in document_text and len(words) >= MIN_QUOTE_CHARS:
        quote = words
    elif (
        len(date_body) >= MIN_QUOTE_CHARS
        and date_body in document_text
        and label_body in document_text
    ):
        quote = date_body
        extra = label_body if label_body != date_body else None
    elif raw_slice in document_text and len(raw_slice) >= MIN_QUOTE_CHARS:
        quote = raw_slice
    else:
        return None
    label_words = label_body.lstrip()
    head = re.match(
        r'(\d{4}\s*)?\((?:the|this)\s*"Amendment Effective Date"\)?',
        label_words,
        re.IGNORECASE,
    )
    if head is None:
        return None
    logical = date_body.rstrip() + " " + head.group(0)
    try:
        dated = _date_fact(logical, document_id, document_name, "amendment_effective", section)
    except AmbiguousAmendmentDate:
        warnings.append(
            f"{document_name} names more than one date for the Amendment Effective Date, so that line was not used."
        )
        return None
    if dated is None:
        return None
    dated.quote = quote
    if locator is not None:
        dated.citation_section = locator
    if extra is not None:
        cited_section = dated.citation_section or section
        dated.extra_quotes.append((document_id, document_name, cited_section, extra))
    return dated


def _date_fact(line: str, document_id: str, document_name: str, role: str, section: str | None) -> Candidate | None:
    if role == "term_end":
        found = date_after_phrase(line, "until")
    elif role == "amendment_effective":
        found = amendment_effective_date_on_line(line)
    else:
        found = date_after_phrase(line, "as of") or date_after_phrase(line, "entered into")
    if found is None:
        return None
    iso = found.isoformat()
    labels = {
        "agreement_effective": f"The agreement effective date is {iso}.",
        "amendment_effective": f"The amendment effective date is {iso}.",
        "term_end": f"The stated term runs until {iso}.",
    }
    return Candidate(
        kind="fact",
        domain="general",
        statement=labels[role],
        operative=True,
        section=section,
        document_id=document_id,
        document_name=document_name,
        quote=line,
        attributes={"date": iso, "date_role": role},
    )


def _anniversary_notice_key(line: str, end: int) -> tuple[str, str]:
    direction = re.match(
        r"\s+(before|prior to|after|following)\s+(?:each|every) (?:annual )?anniversary of (?:the )?effective date\b",
        line[end:], re.I,
    )
    if not direction:
        return "notice", "notice_days_unresolved_anniversary"
    tail = _NOTICE_BOUNDARY.split(line[end + direction.end():], maxsplit=1)[0]
    if re.match(r"\s*,?\s*(?:or|whichever|unless|except)\b", tail, re.I):
        return "notice", "notice_days_unresolved_anniversary"
    if direction[1].lower() in ("after", "following"):
        return "notice", "notice_days_after_anniversary"
    return "notice", "notice_days_before_anniversary"


def _day_key(line: str, unit: str, start: int, end: int) -> tuple[str, str | None]:
    # Keep payment-term cues local to the count. Expanding the window for a
    # distant anniversary trigger must not let a later "invoice" reclassify it.
    local = line[max(0, start - 80) : min(len(line), end + 80)].lower()
    window = local
    left = _NOTICE_BOUNDARY.split(line[:end])[-1]
    right = _NOTICE_BOUNDARY.split(line[end:], maxsplit=1)[0]
    anniversary_scope = "notice" in left.lower() and "anniversary" in right.lower()
    if anniversary_scope:
        window = (left + right).lower()
    if unit == "business days" and "notice" in window:
        return "notice", "notice_business_days"
    # A directly matched anniversary trigger outranks invoice/net wording in the
    # same obligation, including when that wording sits near the day count.
    if anniversary_scope and unit == "days":
        return _anniversary_notice_key(line, end)
    if unit == "days" and ("invoice" in local or re.search(r"\bnet\b", local)):
        return "pricing", "net_days"
    if "non-cancellable" in window or "ncnr" in window or "firm period" in window:
        return "ncnr", "ncnr_days"
    if "notice" in window and unit == "days" and "anniversary" in window:
        return _anniversary_notice_key(line, end)
    if "notice" in window and unit == "days":
        return "notice", "notice_days"
    if "standard materials" in window:
        return "excess_and_obsolete", "standard_material_window_days"
    return "general", None


def _day_statement(key: str, digits: int, operative: bool, line: str) -> str:
    status = "Operative" if operative else "Superseded"
    if key == "net_days" and "invoice" in line.lower():
        payment = f"{status} payment term is {digits} days after the invoice date."
    elif key == "net_days":
        payment = f"{status} payment term is {digits} days."
    else:
        payment = ""
    statements = {
        "net_days": payment,
        "ncnr_days": f"{status} non-cancellable, non-returnable firm period is {digits} days.",
        "notice_business_days": f"{status} notice period is {digits} business days.",
        "notice_days_before_anniversary": f"{status} price notice must be given {digits} days before the anniversary.",
        "notice_days_after_anniversary": f"{status} price notice must be given {digits} days after the anniversary.",
        "notice_days_unresolved_anniversary": f"{status} notice period is {digits} days. The anniversary rule requires review.",
        "notice_days": f"{status} notice period is {digits} days.",
        "standard_material_window_days": f"{status} standard-material window is {digits} days.",
    }
    return statements[key]


def _span_is_historical(line: str, start: int, end: int) -> bool:
    """True when this number, not an earlier sentence, is described as already replaced."""

    window = line[start : min(len(line), end + 24)].lower()
    return bool(re.search(r"\b(no longer|formerly|previously|previous|superseded)\b", window))


def _line_negates_exposure(line: str) -> bool:
    return bool(re.search(r"\b(does not|do not|not state|never states|is not)\b", line, re.IGNORECASE))


def _domain_for_line(line: str) -> str:
    lowered = line.lower()
    if "indemnif" in lowered:
        return "indemnity"
    if "warrant" in lowered:
        return "warranty"
    if "consign" in lowered:
        return "consignment"
    if "terminat" in lowered:
        return "termination"
    if "forecast" in lowered or "end-of-life" in lowered or "end of life" in lowered or "last time buy" in lowered:
        return "forecast"
    if "liability" in lowered:
        return "liability"
    if "notice" in lowered:
        return "notice"
    if "excess and obsolete" in lowered or "e&o" in lowered or "inventory" in lowered:
        return "excess_and_obsolete"
    if "ncnr" in lowered or "non-cancellable" in lowered or "firm period" in lowered or "forecast" in lowered:
        return "ncnr"
    if "price" in lowered or "invoice" in lowered or "pay" in lowered:
        return "pricing"
    if "survive" in lowered:
        return "survival"
    return "general"


def _is_obligation(line: str) -> bool:
    return bool(re.search(r"\b(shall|must)\b", line, re.IGNORECASE))


def _is_firm_or_ncnr(term: str, line: str) -> bool:
    blob = f"{term} {line}".lower()
    return "firm period" in blob or "ncnr" in blob or "non-cancellable" in blob


def _explicit_area(phrase: str) -> str:
    lowered = phrase.lower()
    if lowered == "margin":
        return "margin"
    if lowered == "cash":
        return "cash"
    if lowered == "working capital":
        return "working_capital"
    return "inventory"


def _explicit_domain(area: str) -> str:
    if area == "inventory":
        return "excess_and_obsolete"
    return "pricing"


def _lines(text: str) -> list[str]:
    return [line for line in text.split("\n") if line.strip()]


def cross_references(version: SectionVersion) -> list[tuple[str, str, list[Citation]]]:
    """Find targets in the conformed text and keep the verbatim sources of that exact line."""
    found = []
    for index, line in enumerate(version.text.split("\n")):
        for match in CROSS_RE.finditer(line):
            target = match.group(1)
            if target == version.number:
                continue
            citations = []
            for source in line_sources(version, index, line):
                doc, name, section, quote = _source_citation(source)
                citations.append(Citation(document_id=doc, document_name=name, section=section, quote=quote))
            found.append((target, line, citations))
    return found
