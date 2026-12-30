"""Apply amendments in effective-date order.

A later amendment replaces the same section number. Text that is not mentioned
stays in force from the base agreement. Replaced text is kept and marked as
no longer operative, so the earlier wording is still visible.

An amendment can also change words inside a section ("Section 1.1 is amended by
substituting "thirty (30)" for "sixty (60)""). That change is applied only when
the instruction names the section and both the old and the new words, and the
old words appear exactly once in the section as it stands (or the instruction
says to change every place they appear). The changed section is not a slice of
any one document, so each changed line keeps the sources it rests on: the
amendment's instruction and the line it changed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from contracttwin.segment import TEXT_BOX_LABEL, match_heading, segment
from contracttwin.textutil import AmbiguousAmendmentDate, UnreadableAmendmentDate, stated_amendment_effective_date

# Whole-section replacements. The instruction must end with a colon and a line break,
# so the new section text is the block that follows it.
_REPLACE_PHRASES = (
    r"(?:is\s+|are\s+)?(?:hereby\s+)?(?:"
    r"deleted and replaced in its entirety with"
    r"|deleted in its entirety and replaced with"
    r"|deleted and replaced with"
    r"|replaced in its entirety with"
    r"|amended and restated in its entirety(?: to read)? as follows"
    r"|amended and restated in its entirety to read"
    r")(?: the following)?:\s*\n+"
)
SECTION_REPLACEMENT_RE = re.compile(
    r"Section\s+(?P<num>\d+(?:\.\d+)*)\b[^\n]{0,120}?" + _REPLACE_PHRASES,
    re.IGNORECASE,
)
DEFINITION_REPLACEMENT_RE = re.compile(
    r"The definition of \"(?P<term>[^\"]+)\" in Section\s+(?P<num>\d+(?:\.\d+)*)\b[^\n]{0,120}?" + _REPLACE_PHRASES,
    re.IGNORECASE,
)

# Word substitutions inside one section. The instruction sits on one line.
_QUOTED = r"(?:\"(?P<{name}>[^\"\n]+)\"|\u201c(?P<{name}c>[^\u201d\n]+)\u201d)"
_SCOPE = r"(?P<every>\s*,?\s+(?:in each place (?:it|they|that phrase) appears?|each place (?:it|they) appears?|wherever (?:it|they) appears?|each time (?:it|they) appears?|in each instance))?"
_PLACE = r"(?:\s+(?:in its place|in their place|therefor))?"
_TARGET = (
    r"(?:The definition of (?:\"[^\"\n]+\"|\u201c[^\u201d\n]+\u201d) in )?"
    r"Section\s+(?P<num>\d+(?:\.\d+)*)\b(?:\s+of\s+(?:the|this)\s+Agreement)?"
    r"[^\n.]{0,60}?\bis\s+(?:hereby\s+)?amended\s+by\s+"
)
SUBSTITUTE_QUOTED_RE = re.compile(
    _TARGET
    + r"substituting\s+" + _QUOTED.format(name="new") + r"\s+for\s+" + _QUOTED.format(name="old")
    + _SCOPE + r"\s*\.",
    re.IGNORECASE,
)
REPLACE_QUOTED_RE = re.compile(
    _TARGET
    + r"(?:deleting|striking|replacing)\s+" + _QUOTED.format(name="old")
    + r"\s+(?:and\s+(?:substituting|inserting|replacing it with)|with)\s+" + _QUOTED.format(name="new")
    + _PLACE + _SCOPE + r"\s*\.",
    re.IGNORECASE,
)
# "substituting thirty (30) days for sixty (60) days." The words are not quoted, so
# the split is used only when " for " appears once and the sentence ends right after.
SUBSTITUTE_PLAIN_RE = re.compile(
    _TARGET + r"substituting\s+(?P<rest>[^\n\"\u201c\u201d]+?)" + _SCOPE + r"\s*\.[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
# Any sentence that tries to change a section, definition, or schedule in place.
SUBSTITUTION_ATTEMPT_RE = re.compile(
    r"(?:Section\s+\d+(?:\.\d+)*|The definition of)[^\n]{0,160}?\bis\s+(?:hereby\s+)?amended\s+by\b[^\n]*",
    re.IGNORECASE,
)
SCHEDULE_CHANGE_RE = re.compile(
    r"\b(?:Schedule|Exhibit|Annex|Appendix|Attachment)\s+[A-Z0-9][A-Za-z0-9.\-]*\b[^\n]{0,120}?"
    r"\b(?:amended|deleted|replaced|restated|substitut\w*)\b[^\n]*",
)

# A whole-section replacement this reader could not parse (no colon and new block, for example).
_SECTION_REPLACEMENT_MENTION = re.compile(
    r"Section\s+\d+(?:\.\d+)*\b[^\n]{0,120}?\b(?:deleted (?:in its entirety )?and replaced|replaced in its entirety|amended and restated)",
    re.IGNORECASE,
)

# A change this reader does not apply. "deleted and replaced" keeps its own warning.
# Also catch standard/commodity-materials purchase-window or liability edits that never
# name a section number — otherwise they are silently ignored and later readings can
# keep pricing against the unamended window.
# Soft wrap inside a sentence (one newline), not a blank-line paragraph break.
_SOFT_WRAP = r"(?:[^\n]|\n(?!\n))"
_UNREAD_CHANGE = re.compile(
    r"Section\s+\d+(?:\.\d+)*\b[^\n]{0,120}?\b(?:is|are)\s+(?:hereby\s+)?(?:amended|deleted|replaced|restated|struck)\b"
    r"|\bsubstitut(?:e|ed|es|ing)\b"
    r"|\b(?:standard|commodity)[\s-]+materials?\b"
    # Wrapped amendment lines and hyphenated "standard-materials" / "commodity-materials"
    # must still surface as unread; soft-wrap gaps stay inside one sentence/paragraph.
    rf"|\b(?:standard|commodity)[\s-]+materials?\b{_SOFT_WRAP}{{0,200}}?"
    rf"(?:purchase\s+)?window\b{_SOFT_WRAP}{{0,160}}?"
    r"\b(?:reduc(?:e|ed|es|ing)|amend(?:ed|s|ing)|chang(?:e|ed|es|ing)|replac(?:e|ed|es|ing)|set\s+to|shortened)\b"
    rf"|\b(?:purchase\s+)?window\b{_SOFT_WRAP}{{0,120}}?\b(?:standard|commodity)[\s-]+materials?\b{_SOFT_WRAP}{{0,160}}?"
    r"\b(?:reduc(?:e|ed|es|ing)|amend(?:ed|s|ing)|chang(?:e|ed|es|ing)|replac(?:e|ed|es|ing)|set\s+to|shortened)\b"
    rf"|\b(?:standard|commodity)[\s-]+materials?\b{_SOFT_WRAP}{{0,200}}?"
    rf"\b(?:excess\s+and\s+obsolete|e\s*&\s*o|liabilit(?:y|ies))\b{_SOFT_WRAP}{{0,160}}?"
    r"\b(?:amend(?:ed|s|ing)|chang(?:e|ed|es|ing)|replac(?:e|ed|es|ing)|waiv(?:e|ed|es|ing)|exclud(?:e|ed|es|ing)|reduc(?:e|ed|es|ing))\b",
    re.IGNORECASE,
)
# The next amendment instruction, not a lettered sentence inside the new section.
# A text-box label may sit between the line break and that instruction. The match
# is only the line break, so the replacement stays an exact slice of the source.
_TEXT_BOX_LABEL = re.escape(TEXT_BOX_LABEL)
NEXT_CLAUSE_RE = re.compile(
    rf"\n(?=(?:{_TEXT_BOX_LABEL})*[A-Z]\.\s+(?:Section\s+\d|The definition\b|Except\b))",
    re.IGNORECASE,
)

# A separate clause or list item inside a section body: "B.", "2.", or "(a)".
_CLAUSE_MARKER = re.compile(rf"\s*(?:{_TEXT_BOX_LABEL})*(?:[A-Z]\.|\d+\.|\([A-Za-z0-9]+\))\s+(?=\S)")
_MATERIALS_TARGET = re.compile(r"\b(?:(?:standard|commodity)[\s-]+materials?|section\s+4\.2)\b", re.IGNORECASE)
_MATERIALS_EFFECT = re.compile(
    r"\b(?:waiv\w*|releas\w*|exclu\w*|liab\w*|responsib\w*|obligat\w*|approv\w*|authoriz\w*|consent\w*|"
    r"reimburs\w*|subject\s+to|condition\w*|unless|except\w*|purchase\s+window)\b",
    re.IGNORECASE,
)
# "Such liability is waived." has no scope of its own, so inside the standard-materials
# section it is held for review. "Liability for tooling" states another scope and is not.
_UNSCOPED_REFERENCE = re.compile(
    r"\b(?:(?:such|these|those|all|foregoing)\s+materials?|this\s+section|"
    r"liabilit(?:y|ies)\b(?!\s+(?:for|under|with|arising|relating|related)\b)|"
    r"excess\s+and\s+obsolete\b(?!\s+(?:unique|finished)\b))",
    re.IGNORECASE,
)
# Wording that says the waiver it mentions does not reach these materials or is no longer in force.
_NO_WAIVER_EFFECT = re.compile(
    r"\b(?:this|that|such|the)\s+waiver\s+(?:does|shall)\s+not\s+(?:apply|extend)\b|"
    r"\bwaiver\b.*\b(?:is|are)\s+(?:hereby\s+)?(?:rescinded|revoked|withdrawn|superseded)\b",
    re.IGNORECASE | re.DOTALL,
)
_WAIVES = re.compile(r"\b(?:waives|(?:is|are)\s+(?:hereby\s+)?waived)\b", re.IGNORECASE)
_QUOTATION = re.compile(r"\"[^\"]*\"|\u201c[^\u201d]*\u201d")
_NOT_OPERATIVE_QUOTATION = re.compile(r"\b(?:for\s+reference\s+only|for\s+example|illustrat\w*|earlier\s+draft)\b", re.IGNORECASE)


@dataclass(frozen=True)
class TextSpan:
    """Characters ``start:end`` of a section's text, and where those same characters sit in a document."""

    start: int
    end: int
    document_id: str
    source_start: int


@dataclass
class SectionVersion:
    number: str
    title: str
    text: str
    document_id: str
    document_name: str
    operative: bool
    superseded_by_document_id: str | None = None
    survives_termination: bool = False
    # Set only on a section made by a word substitution. One entry per line of
    # ``text`` (split on "\n"): the sources that line rests on, each
    # (document_id, document_name, section_number, raw_line). The first source of
    # a changed line is the amendment's instruction.
    line_sources: list[list[tuple[str, str, str, str]]] | None = None
    # The instruction that made this version: (document_id, document_name, section, line).
    instruction: tuple[str, str, str, str] | None = None
    # Covers all of ``text`` in order. One span unless words were substituted.
    spans: tuple[TextSpan, ...] = ()

    @property
    def conformed(self) -> bool:
        return self.line_sources is not None


@dataclass
class AppliedSubstitution:
    number: str
    old: str
    new: str
    count: int
    instruction: tuple[str, str, str, str]
    # Sources of every line that was changed, before the change.
    originals: list[tuple[str, str, str, str]]


@dataclass
class PreparedDocument:
    document_id: str
    name: str
    role: str
    text: str
    manifest_effective_date: str | None
    filename: str | None = None
    order: int = 0


@dataclass
class Ledger:
    versions: dict[str, list[SectionVersion]] = field(default_factory=dict)
    preamble: SectionVersion | None = None
    warnings: list[str] = field(default_factory=list)
    substitutions: list[AppliedSubstitution] = field(default_factory=list)
    amendment_dates: dict[str, date] = field(default_factory=dict)
    # Standard-materials changes recorded inside a section body but not applied to the
    # purchase window: (document_id, document_name, section or None, verbatim quote).
    standard_materials_holds: list[tuple[str, str, str | None, str]] = field(default_factory=list)


def build_ledger(base: PreparedDocument, amendments: list[PreparedDocument]) -> Ledger:
    preamble, sections = segment(base.text)
    ledger = Ledger()
    if preamble is not None:
        ledger.preamble = SectionVersion(
            number="Preamble",
            title="Preamble",
            text=preamble.text,
            document_id=base.document_id,
            document_name=base.name,
            operative=True,
            # Only line breaks can come before the preamble.
            spans=_whole(preamble.text, base.document_id, len(base.text) - len(base.text.lstrip("\n"))),
        )
    for section in sections:
        ledger.versions.setdefault(section.number, []).append(
            SectionVersion(
                number=section.number,
                title=section.title,
                text=section.text,
                document_id=base.document_id,
                document_name=base.name,
                operative=True,
                spans=_whole(section.text, base.document_id, section.start),
            )
        )

    for stated, amendment in _in_stated_date_order(amendments):
        ledger.amendment_dates[amendment.document_id] = stated
        operations = _operations(amendment.text)
        substitutions = _substitutions(amendment.text)
        schedule_changes = _schedule_changes(amendment.text, operations, substitutions)
        unresolved: list[str] = []
        applied = 0
        if not operations and _SECTION_REPLACEMENT_MENTION.search(amendment.text):
            ledger.warnings.append(
                f"{amendment.name} mentions a replacement, but that replacement could not be read and was not applied. The earlier section was left unchanged."
            )
        elif _has_unparsed_change(amendment.text, substitutions, schedule_changes):
            if operations or substitutions:
                ledger.warnings.append(
                    f"{amendment.name} was not applied in full. An instruction was not a replacement this reading understands, "
                    "so that part was left unchanged."
                )
            else:
                ledger.warnings.append(
                    f"{amendment.name} was not applied. Its instructions were not a replacement this reading understands, "
                    "so the earlier text was left unchanged."
                )
        steps: list[tuple[int, str, object]] = [
            (start, "replace", (number, body, body_start)) for start, number, body, body_start in operations
        ]
        steps.extend((item.start, "substitute", item) for item in substitutions)
        steps.sort(key=lambda step: step[0])
        for start, kind, payload in steps:
            if kind == "replace":
                number, body, body_start = payload  # type: ignore[misc]
                if not body:
                    ledger.warnings.append(
                        f"{amendment.name} says it replaces section {number}, but the replacement text was empty."
                    )
                    continue
                if body not in amendment.text:
                    raise RuntimeError("Amendment replacement was not a verbatim slice of the amendment.")
                _replace(ledger, number, body, amendment, body_start)
                applied += 1
                continue
            reason = _substitute(ledger, payload, amendment)  # type: ignore[arg-type]
            if reason is None:
                applied += 1
            else:
                unresolved.append(reason)
        for line in schedule_changes:
            unresolved.append(
                f'"{line.strip()}" changes a schedule, exhibit, or annex. This reading applies changes to numbered sections only, '
                "so that change was not applied and the earlier schedule text, if any, is unchanged."
            )
        for reason in unresolved:
            lead = f"{amendment.name} was not applied in full." if applied else f"{amendment.name} was not applied."
            ledger.warnings.append(f"{lead} {reason}")
    _hold_standard_materials_changes(ledger, base.document_id)
    return ledger


def text_blocks(text: str) -> list[tuple[int, str]]:
    """Paragraphs and marked clauses, each with the index of its first line."""

    blocks: list[tuple[int, list[str]]] = []
    fresh = True
    for index, line in enumerate(text.split("\n")):
        if not line.strip():
            fresh = True
            continue
        if fresh or _CLAUSE_MARKER.match(line):
            blocks.append((index, []))
        blocks[-1][1].append(line)
        fresh = False
    return [(index, "\n".join(lines)) for index, lines in blocks]


def _changes_standard_materials(block: str, *, in_materials_section: bool) -> bool:
    """True when a clause may change who bears standard materials. Unclear scope counts."""

    text = _CLAUSE_MARKER.sub("", block, count=1)
    if _NOT_OPERATIVE_QUOTATION.search(text):
        text = _QUOTATION.sub(" ", text)
    sentences = re.split(r"(?<!No\.)(?<=[.;])\s+", text)
    # "Standard Materials. Customer liability is waived." The heading sets the scope.
    heading = sentences[0]
    titled = bool(
        len(heading.split()) <= 6
        and _MATERIALS_TARGET.search(heading)
        and not re.search(r"\b(?:is|are|shall|will|may|must)\b", heading, re.IGNORECASE)
    )
    return any(
        _MATERIALS_EFFECT.search(sentence)
        and (_WAIVES.search(sentence) or not _NO_WAIVER_EFFECT.search(sentence))
        and (
            titled
            or _MATERIALS_TARGET.search(sentence)
            or (in_materials_section and _UNSCOPED_REFERENCE.search(sentence))
        )
        for sentence in sentences
    )


def _hold_standard_materials_changes(ledger: Ledger, base_id: str) -> None:
    """Record later clauses in a section body that change standard materials.

    A replacement body runs to the next instruction this reader knows, so a separate
    clause such as "B. Customer liability for standard materials is waived." is stored
    inside it. The stored text stays verbatim; the clause is held for review instead.
    """

    for number, versions in ledger.versions.items():
        for version in versions:
            blocks = text_blocks(version.text)
            if not blocks:
                continue
            opening = blocks[0][1]
            in_materials_section = bool(_MATERIALS_TARGET.search(opening))
            for position, (index, block) in enumerate(blocks[1:], start=1):
                marked = bool(_CLAUSE_MARKER.match(block))
                # Under a bare heading, the next plain paragraph is the clause itself.
                if position == 1 and not marked and not _MATERIALS_EFFECT.search(opening):
                    continue
                separate = marked and version.document_id != base_id
                # A replaced section takes its own text with it. A separate amendment clause
                # stored under some other section is not undone by replacing that section.
                if not version.operative and (in_materials_section or not separate):
                    continue
                if not _changes_standard_materials(block, in_materials_section=in_materials_section):
                    continue
                document_id, name, _section, raw = line_sources(version, index, block.split("\n", 1)[0])[0]
                quote = block if version.line_sources is None else raw
                hold = (document_id, name, None if separate else number, quote)
                if hold in ledger.standard_materials_holds:
                    continue
                ledger.standard_materials_holds.append(hold)
                warning = (
                    f"{name} has a clause that changes the treatment of standard materials, but that clause "
                    "was not applied to the purchase window. Review it before relying on that window."
                )
                if warning not in ledger.warnings:
                    ledger.warnings.append(warning)


def _in_stated_date_order(amendments: list[PreparedDocument]) -> list[tuple[date, PreparedDocument]]:
    """Place each amendment by the effective date written in that amendment.

    Selection order and a date typed in beside the file are not used. Two
    amendments that state the same date are refused: input order must not
    break the tie. An amendment that does not state a date is refused.
    """

    dated: list[tuple[date, PreparedDocument]] = []
    for amendment in amendments:
        label = amendment.filename or amendment.name
        try:
            stated = stated_amendment_effective_date(amendment.text)
        except AmbiguousAmendmentDate:
            raise ValueError(
                f"{label} names an Amendment Effective Date, but more than one date on that line could be that date, "
                "so the reading stopped."
            ) from None
        except UnreadableAmendmentDate:
            raise ValueError(
                f"{label} names an Amendment Effective Date, but that date could not be read, "
                "so the reading stopped. A later date was not used to place the amendment."
            ) from None
        if stated is None:
            raise ValueError(
                f"{label} has no stated effective date, so it was not read. "
                "An amendment is ordered only by the effective date written in that amendment."
            )
        dated.append((stated, amendment))
    by_date: dict[date, list[str]] = {}
    for stated, amendment in dated:
        by_date.setdefault(stated, []).append(amendment.filename or amendment.name)
    for stated, labels in by_date.items():
        if len(labels) < 2:
            continue
        shown = f"{labels[0]} and {labels[1]}" if len(labels) == 2 else ", ".join(labels[:-1]) + ", and " + labels[-1]
        raise ValueError(
            f"{shown} state the same effective date {stated.isoformat()}, "
            "so their order is ambiguous and the reading stopped."
        )
    return sorted(dated, key=lambda item: item[0])


def _covered_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for pattern in (SECTION_REPLACEMENT_RE, DEFINITION_REPLACEMENT_RE):
        for match in pattern.finditer(text):
            remainder = text[match.end() :]
            boundary = NEXT_CLAUSE_RE.search(remainder)
            end = match.end() + boundary.start() if boundary else len(text)
            spans.append((match.start(), end))
    return spans


def _has_unparsed_change(text: str, substitutions: list["_Substitution"], schedule_lines: list[str]) -> bool:
    """True when a section change sits outside every instruction this reader recognized.

    A recognized substitution that could not be applied gets its own warning, so it is not counted here.
    """

    return bool(_UNREAD_CHANGE.search(unparsed_amendment_text(text, substitutions, schedule_lines)))


def unparsed_amendment_text(
    text: str,
    substitutions: list["_Substitution"] | None = None,
    schedule_lines: list[str] | None = None,
) -> str:
    """Mask parsed instructions; their application failures have separate warnings.

    Keep newline boundaries so words from unrelated amendment instructions
    cannot be joined into a false standard-materials change.
    """
    covered = _covered_spans(text)
    substitutions = _substitutions(text) if substitutions is None else substitutions
    if schedule_lines is None:
        schedule_lines = _schedule_changes(text, _operations(text), substitutions)
    # Keep the full line for citations, but never hide adjacent sentences.
    # Malformed instructions already report the entire line in a specific warning.
    covered.extend((item.line_start, item.line_end) for item in substitutions if item.problem)
    covered.extend((item.start, item.instruction_end) for item in substitutions
                   if item.instruction_end is not None)
    for line in schedule_lines:
        start = text.find(line)
        if start >= 0:
            covered.append((start, start + len(line)))
    chars = list(text)
    for start, end in covered:
        chars[start:end] = ["\n" if char == "\n" else " " for char in chars[start:end]]
    return "".join(chars)


def _operations(text: str) -> list[tuple[int, str, str, int]]:
    """Each whole-section replacement: instruction offset, section, new text, and the new text's offset."""

    found: list[tuple[int, str, str, int]] = []
    # "The definition of "X" in Section 1.2 is deleted and replaced with" is one instruction, not two.
    definition_ends = {match.end() for match in DEFINITION_REPLACEMENT_RE.finditer(text)}
    for match in SECTION_REPLACEMENT_RE.finditer(text):
        if match.end() in definition_ends:
            continue
        found.append((match.start(), match.group("num"), *_body_after(text, match.end())))
    for match in DEFINITION_REPLACEMENT_RE.finditer(text):
        found.append((match.start(), match.group("num"), *_body_after(text, match.end())))
    found.sort(key=lambda item: item[0])
    return found


def _body_after(text: str, start: int) -> tuple[str, int]:
    remainder = text[start:]
    boundary = NEXT_CLAUSE_RE.search(remainder)
    end = start + boundary.start() if boundary else len(text)
    body = text[start:end].lstrip("\n")
    return body.rstrip("\n"), end - len(body)


@dataclass
class _Substitution:
    start: int
    line_start: int
    line_end: int
    line: str
    number: str
    old: str | None
    new: str | None
    every: bool
    problem: str | None = None
    instruction_end: int | None = None
    # Offset of the new words in the amendment.
    new_start: int | None = None


def _substitutions(text: str) -> list[_Substitution]:
    """Every in-place change instruction, read or not. A covered replacement body is skipped."""

    covered = _covered_spans(text)
    found: list[_Substitution] = []
    seen_lines: set[int] = set()
    for attempt in SUBSTITUTION_ATTEMPT_RE.finditer(text):
        line_start = text.rfind("\n", 0, attempt.start()) + 1
        line_end = text.find("\n", attempt.start())
        line_end = len(text) if line_end < 0 else line_end
        if line_start in seen_lines:
            continue
        if any(start <= attempt.start() and attempt.end() <= end for start, end in covered):
            continue
        seen_lines.add(line_start)
        line = text[line_start:line_end]
        found.append(_read_substitution(line, line_start, line_end))
    return found


def _read_substitution(line: str, line_start: int, line_end: int) -> _Substitution:
    def quoted(match: re.Match[str], name: str) -> str:
        return match.group(name) or match.group(f"{name}c")

    def quoted_start(match: re.Match[str], name: str) -> int:
        return match.start(name) if match.group(name) else match.start(f"{name}c")

    for pattern in (SUBSTITUTE_QUOTED_RE, REPLACE_QUOTED_RE):
        match = pattern.search(line)
        if match is not None:
            return _Substitution(
                start=line_start + match.start(),
                instruction_end=line_start + match.end(),
                line_start=line_start,
                line_end=line_end,
                line=line,
                number=match.group("num"),
                old=quoted(match, "old"),
                new=quoted(match, "new"),
                every=bool(match.group("every")),
                new_start=line_start + quoted_start(match, "new"),
            )
    plain = SUBSTITUTE_PLAIN_RE.search(line)
    if plain is not None:
        rest = plain.group("rest")
        parts = re.split(r"\s+for\s+", rest)
        if len(parts) == 2 and parts[0].strip() and parts[1].strip():
            return _Substitution(
                start=line_start + plain.start(),
                instruction_end=line_start + plain.end(),
                line_start=line_start,
                line_end=line_end,
                line=line,
                number=plain.group("num"),
                old=parts[1].strip(),
                new=parts[0].strip(),
                every=bool(plain.group("every")),
                new_start=line_start + plain.start("rest") + len(parts[0]) - len(parts[0].lstrip()),
            )
        return _Substitution(
            start=line_start + plain.start(),
            line_start=line_start,
            line_end=line_end,
            line=line,
            number=plain.group("num"),
            old=None,
            new=None,
            every=False,
            problem=(
                f'"{line.strip()}" changes Section {plain.group("num")}, but the old words and the new words '
                "could not be told apart, so that change was not applied."
            ),
        )
    number = re.search(r"Section\s+(\d+(?:\.\d+)*)", line)
    target = f"Section {number.group(1)}" if number else "a section"
    return _Substitution(
        start=line_start,
        line_start=line_start,
        line_end=line_end,
        line=line,
        number=number.group(1) if number else "",
        old=None,
        new=None,
        every=False,
        problem=(
            f'"{line.strip()}" changes {target}, but it does not name both the words to remove and the words to put in '
            "their place in a form this reading understands, so that change was not applied."
        ),
    )


def _schedule_changes(
    text: str,
    operations: list[tuple[int, str, str, int]],
    substitutions: list[_Substitution],
) -> list[str]:
    covered = _covered_spans(text)
    covered.extend((item.line_start, item.line_end) for item in substitutions)
    lines: list[str] = []
    for match in SCHEDULE_CHANGE_RE.finditer(text):
        if any(start <= match.start() and match.end() <= end for start, end in covered):
            continue
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.start())
        line = text[line_start : len(text) if line_end < 0 else line_end]
        if line not in lines:
            lines.append(line)
    return lines


def _amendment_section(text: str, position: int) -> str:
    """The numbered heading the instruction sits under, or "Preamble"."""

    section = "Preamble"
    cursor = 0
    for raw in text.split("\n"):
        if cursor > position:
            break
        header = match_heading(raw)
        if header is not None:
            section = header.group("num")
        cursor += len(raw) + 1
    return section


def _substitute(ledger: Ledger, item: _Substitution, amendment: PreparedDocument) -> str | None:
    """Apply one word substitution. Return the reason when it cannot be applied."""

    if item.problem is not None:
        return item.problem
    assert item.old is not None and item.new is not None and item.new_start is not None
    number = item.number
    shown = f'"{item.line.strip()}"'
    current = [version for version in ledger.versions.get(number, []) if version.operative]
    if not current:
        return (
            f"{shown} changes Section {number}, but Section {number} is not in the agreement as amended so far, "
            "so the words to replace cannot be found."
        )
    if len(current) > 1:
        return f"{shown} changes Section {number}, but more than one version of that section is in force, so the target is unclear."
    prior = current[0]
    count = prior.text.count(item.old)
    if count == 0:
        return f'{shown} changes Section {number}, but "{item.old}" does not appear in the current text of Section {number}.'
    if count > 1 and not item.every:
        return (
            f'{shown} changes Section {number}, but "{item.old}" appears {count} times in that section '
            "and the instruction does not say which one."
        )
    if "\n" in item.old or "\n" in item.new:
        return f"{shown} changes words across a line break, which this reading does not apply."
    instruction = (
        amendment.document_id,
        amendment.name,
        _amendment_section(amendment.text, item.line_start),
        item.line,
    )
    old_lines = prior.text.split("\n")
    new_lines: list[str] = []
    sources: list[list[tuple[str, str, str, str]]] = []
    originals: list[tuple[str, str, str, str]] = []
    for index, line in enumerate(old_lines):
        before = line_sources(prior, index, line)
        if item.old in line:
            changed = line.replace(item.old, item.new)
            new_lines.append(changed)
            # The instruction first, then the sources of the line it changed.
            sources.append([instruction, *[source for source in before if source != instruction]])
            originals.extend(before)
        else:
            new_lines.append(line)
            sources.append(before)
    text = "\n".join(new_lines)
    prior.operative = False
    prior.superseded_by_document_id = amendment.document_id
    ledger.versions[number].append(
        SectionVersion(
            number=number,
            title=_title_from_body(number, text),
            text=text,
            document_id=amendment.document_id,
            document_name=amendment.name,
            operative=True,
            line_sources=sources,
            instruction=instruction,
            spans=_spliced(prior, item.old, item.new, amendment.document_id, item.new_start),
        )
    )
    ledger.substitutions.append(
        AppliedSubstitution(
            number=number,
            old=item.old,
            new=item.new,
            count=count,
            instruction=instruction,
            originals=originals,
        )
    )
    return None


def _whole(text: str, document_id: str, source_start: int) -> tuple[TextSpan, ...]:
    return (TextSpan(0, len(text), document_id, source_start),)


def cut_spans(spans: tuple[TextSpan, ...], start: int, end: int, shift: int) -> list[TextSpan]:
    """The part of ``spans`` that covers ``start:end``, renumbered by ``shift``."""

    result: list[TextSpan] = []
    for span in spans:
        low, high = max(start, span.start), min(end, span.end)
        if low < high:
            result.append(
                TextSpan(low + shift, high + shift, span.document_id, span.source_start + low - span.start)
            )
    return result


def _spliced(prior: SectionVersion, old: str, new: str, document_id: str, new_start: int) -> tuple[TextSpan, ...]:
    """Spans after a word change: kept words keep their source, new words point into the instruction."""

    result: list[TextSpan] = []
    cursor = shift = 0
    while (found := prior.text.find(old, cursor)) >= 0:
        result.extend(cut_spans(prior.spans, cursor, found, shift))
        result.append(TextSpan(found + shift, found + shift + len(new), document_id, new_start))
        cursor = found + len(old)
        shift += len(new) - len(old)
    result.extend(cut_spans(prior.spans, cursor, len(prior.text), shift))
    return tuple(result)


def line_sources(version: SectionVersion, index: int, line: str) -> list[tuple[str, str, str, str]]:
    if version.line_sources is not None:
        return list(version.line_sources[index])
    return [(version.document_id, version.document_name, version.number, line)]


def _replace(
    ledger: Ledger,
    number: str,
    body: str,
    amendment: PreparedDocument,
    body_start: int,
) -> None:
    title = _title_from_body(number, body)
    existing = ledger.versions.get(number, [])
    if not existing:
        ledger.warnings.append(
            f"{amendment.name} replaces section {number}, which was not in the base agreement. The new text was added."
        )
    for version in existing:
        if version.operative:
            version.operative = False
            version.superseded_by_document_id = amendment.document_id
    ledger.versions.setdefault(number, []).append(
        SectionVersion(
            number=number,
            title=title,
            text=body,
            document_id=amendment.document_id,
            document_name=amendment.name,
            operative=True,
            spans=_whole(body, amendment.document_id, body_start),
        )
    )


def _title_from_body(number: str, body: str) -> str:
    first = body.split("\n", 1)[0].strip()
    prefix = f"{number}."
    if first.startswith(prefix):
        first = first[len(prefix) :].strip()
    return first or number
