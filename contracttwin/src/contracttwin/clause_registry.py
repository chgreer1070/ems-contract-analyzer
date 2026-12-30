"""Closed registry of the clause shapes the forecast scenario may rely on (issue #55).

Default rule: a clause that touches a covered determination and is not a registered
shape withholds that determination. Each shape is one full-clause grammar, copied from
a reviewed CT-05/06/07 fixture. Adding or changing a shape is a reviewed code change
that also changes ``REGISTRY_VERSION``; nothing is learned from input text.

Only whitespace and letter case are normalized. Grammars run on the original text, so
every span is an original offset. Diagnostics at the bottom of this file choose the
wording and code of a hold. They never allow a value.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contracttwin.models import AgreementAnalysis
from contracttwin.pipeline import OperativeClause
from contracttwin.precedence import TextSpan, cut_spans, text_blocks, unparsed_amendment_text
from contracttwin.textutil import _NUMBER_WORDS, normalize_newlines

REGISTRY_VERSION = "forecast-clause-registry-1.2.0"

DeterminationName = Literal[
    "firm_period_duration",
    "forecast_reduction_flexibility",
    "eo_inventory_valuation",
    "standard_materials_window",
]
# "unit_price" is read outside this registry and is reported only when it is withheld.
ReportedName = DeterminationName | Literal["unit_price"]
ReasonCode = Literal[
    "UNSUPPORTED_SHAPE",
    "AMBIGUOUS_SHAPE",
    "UNRESOLVED_REFERENCE",
    "INVALID_ROLE",
    "BASELINE_MISMATCH",
    "LIABILITY_LIMIT",
    "AMENDMENT_NOT_APPLIED",
    "AMBIGUOUS_CITATION",
]
EvidenceUse = Literal["controlling", "context", "withheld"]

FIRM: DeterminationName = "firm_period_duration"
FLEX: DeterminationName = "forecast_reduction_flexibility"
EO: DeterminationName = "eo_inventory_valuation"
SM: DeterminationName = "standard_materials_window"
NOT_LOCATED = "This text is not in exactly one place in the document, so its position is not given."
ALL: frozenset[str] = frozenset({FIRM, FLEX, EO, SM})


class SourceSpan(BaseModel):
    """Exact characters in one source document."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    start: int
    end: int
    text: str


class RoleSpan(BaseModel):
    """One semantic role. ``spans`` joined in order is ``text``, across documents if words were changed.

    ``start`` and ``end`` are set only when the whole role sits inside the cited quote.
    """

    model_config = ConfigDict(extra="forbid")

    role: str
    text: str
    start: int | None = None
    end: int | None = None
    spans: list[SourceSpan] = Field(default_factory=list)


class ClauseEvidence(BaseModel):
    """Verbatim source text. Offsets are into the document with newlines normalized to LF."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    document_name: str
    document_sha256: str
    clause_id: str | None = None
    section: str | None = None
    quote: str
    start: int | None = None
    end: int | None = None
    # Set only when there are no offsets: why not.
    location_note: str | None = None
    use: EvidenceUse
    shape_id: str | None = None
    shape_version: int | None = None
    roles: list[RoleSpan] = Field(default_factory=list)


class ClauseDetermination(BaseModel):
    """Whether one determination was read from a registered shape. Not an approval."""

    model_config = ConfigDict(extra="forbid")

    determination: ReportedName
    outcome: Literal["supported", "withheld", "not_evaluated"]
    value: str | None = None
    unit: str | None = None
    reason_code: ReasonCode | None = None
    reason: str | None = None
    blocked_by: list[DeterminationName] = Field(default_factory=list)
    evidence: list[ClauseEvidence] = Field(default_factory=list)


@dataclass(frozen=True)
class Shape:
    shape_id: str
    version: int
    determination: DeterminationName
    # controlling: supplies the value. context: reviewed as not changing the value.
    role: Literal["controlling", "context"]
    grammar: str
    pattern: re.Pattern[str]
    fixture: str
    value_role: str | None = None
    unit: str | None = None
    # Determinations this clause was reviewed against. Any other one it touches withholds.
    reviewed_for: frozenset[str] = ALL


def _compile(grammar: str) -> re.Pattern[str]:
    return re.compile(grammar.replace(" ", r"\s+"), re.IGNORECASE)


def make_shape(
    shape_id: str,
    determination: DeterminationName,
    role: Literal["controlling", "context"],
    grammar: str,
    *,
    fixture: str,
    version: int = 1,
    value_role: str | None = None,
    unit: str | None = None,
    reviewed_for: frozenset[str] = ALL,
) -> Shape:
    return Shape(
        shape_id, version, determination, role, grammar, _compile(grammar), fixture, value_role, unit, reviewed_for
    )


# In a grammar a space means "one or more whitespace characters", so none may sit in a
# character class. ``x_words`` and ``x`` are the written number and its digits; both must agree.
_WORDS = r"[a-z]+(?:(?: |-)[a-z]+)*"
_NUMBER = r"[0-9]+(?:\.[0-9]+)*"
_SKU = r"[a-z][a-z0-9-]*"
_SECTION = rf"(?P<section>{_NUMBER}) "
_DETACHED = r"(?:[A-Z]|[0-9]+)\. "
_PERCENT = rf"(?P<percent_words>{_WORDS}) percent \((?P<percent>[0-9]+(?:\.[0-9]+)?)%\)"
_PRODUCT = rf"product (?P<product>{_SKU})"


def _days(role: str = "days", unit: str = "days") -> str:
    return rf"(?P<{role}_words>{_WORDS}) \((?P<{role}>[0-9]+)\) {unit}"


_FLEX_HEAD = r"(?:Alternate )?Flexibility\. Customer may reduce "
_FLEX_TAIL = r" without creating NCNR liability\."
_CURRENT_FORECAST = r"the (?:(?:current|submitted|rolling|then-current|then-current rolling) )?forecast"
_FIRM_TAIL = r" of (?P<anchor>each rolling forecast) are non-cancellable and non-returnable \(NCNR\)\."
_EO_BODY = (
    r"Customer (?:shall be|is) liable for Excess and Obsolete unique materials at (?P<unique_basis>Manufacturer's "
    r"actual cost) and for finished goods at (?P<finished_basis>the contract price) when the Excess and Obsolete "
    rf"inventory results from a forecast reduction outside the flexibility in Section (?P<flexibility_section>{_NUMBER})\."
)
_NOTICE = (
    r"E&O Notice\. Customer shall give written notice of claimed Excess and Obsolete inventory no later than "
    + _days("notice_days", "business days")
    + r" after the end of the calendar quarter in which the inventory became Excess and Obsolete\."
)
_TOOLING = r"Customer liability for tooling is waived"
_SM_ONLY = frozenset({SM})

REGISTRY: tuple[Shape, ...] = (
    # Firm Period duration: a first-N-days window of the rolling forecast.
    make_shape(
        "FRM-DEF-01", FIRM, "controlling",
        _SECTION + r'"Firm Period" means the first ' + _days() + r" of (?P<anchor>the then-current rolling forecast)\.",
        value_role="days", unit="days", fixture="harborline_msa 1.2; harborline_amendment_1 1.2",
    ),
    make_shape(
        "FRM-DEF-02", FIRM, "controlling",
        _SECTION + rf'"Firm Period" means, for {_PRODUCT}, the first ' + _days()
        + r" of (?P<anchor>the then-current rolling forecast)\.",
        value_role="days", unit="days", fixture="test_ct05_product_scoped_firm_period_resolves_for_selected_sku",
    ),
    make_shape(
        "FRM-OP-01", FIRM, "controlling",
        _SECTION + r"Firm Period\. The first " + _days() + _FIRM_TAIL,
        value_role="days", unit="days", fixture="harborline_msa 3.1; harborline_amendment_1 3.1",
    ),
    make_shape(
        "FRM-OP-02", FIRM, "controlling",
        _SECTION + rf"Firm Period(?: (?P<heading_product>{_SKU}))?\. For {_PRODUCT}, the first " + _days() + _FIRM_TAIL,
        value_role="days", unit="days", fixture="test_ct05_product_scoped_firm_period_resolves_for_selected_sku",
    ),
    # A purchase deadline is a different role. It is never a Firm Period duration.
    make_shape(
        "FRM-DDL-01", FIRM, "context",
        _SECTION + r"NCNR Purchase Deadline\. Customer shall purchase all NCNR materials within "
        + _days("purchase_deadline_days") + r" of cancellation\.",
        fixture="test_ct06_ncnr_purchase_deadline_is_not_firm_period",
    ),
    # Downside flexibility: a percentage of the scenario's own forecast.
    make_shape(
        "FLX-RED-01", FLEX, "controlling",
        _SECTION + _FLEX_HEAD + r"(?P<baseline>the forecast) outside the Firm Period by up to " + _PERCENT + _FLEX_TAIL,
        value_role="percent", unit="percent", fixture="harborline_msa 3.3",
    ),
    make_shape(
        "FLX-RED-02", FLEX, "controlling",
        _SECTION + _FLEX_HEAD + r"the forecast outside the Firm Period by up to " + _PERCENT
        + rf" of (?P<baseline>{_CURRENT_FORECAST})" + _FLEX_TAIL,
        value_role="percent", unit="percent", fixture="test_ct06_supported_current_forecast_baseline_still_binds",
    ),
    make_shape(
        "FLX-RED-03", FLEX, "controlling",
        _SECTION + _FLEX_HEAD + rf"(?P<baseline>the forecast) for {_PRODUCT} outside the Firm Period by up to "
        + _PERCENT + _FLEX_TAIL,
        value_role="percent", unit="percent", fixture="test_ct05_per_product_flexibility_clauses_resolve_for_selected_sku",
    ),
    make_shape(
        "FLX-RED-04", FLEX, "controlling",
        _SECTION + _FLEX_HEAD + r"(?P<baseline>the forecast) outside the Firm Period by up to " + _PERCENT + _FLEX_TAIL
        + r" Finished goods are valued based on the contract price\.",
        value_role="percent", unit="percent",
        fixture="test_ct06_following_sentence_valuation_based_on_does_not_reject_grant",
    ),
    # A grant over the annual forecast. Reviewed as not applying to the scenario forecast.
    make_shape(
        "FLX-ANN-01", FLEX, "context",
        _SECTION + r"Annual Flexibility\. Customer may reduce (?P<other_baseline>the annual forecast) by up to "
        + _PERCENT + _FLEX_TAIL,
        fixture="test_ct05_eo_citing_different_flexibility_section_withholds_inventory_value",
    ),
    # E&O inventory valuation.
    make_shape(
        "EOV-LIAB-01", EO, "controlling", _SECTION + r"E&O Liability\. " + _EO_BODY,
        value_role="flexibility_section", unit="section", fixture="harborline_msa 4.1",
    ),
    make_shape(
        "EOV-LIAB-02", EO, "controlling", _SECTION + rf"E&O Liability\. For {_PRODUCT}, " + _EO_BODY,
        value_role="flexibility_section", unit="section",
        fixture="test_ct05_product_scoped_eo_does_not_apply_to_other_sku",
    ),
    # Standard-materials purchase window.
    make_shape(
        "SMW-WIN-01", SM, "controlling",
        _SECTION + r"(?:Alternate )?Standard Materials\. Customer shall be liable for Excess and Obsolete standard "
        r"materials only when those materials were purchased within " + _days() + r" of (?P<anchor>the forecast demand date)\.",
        value_role="days", unit="days", fixture="harborline_msa 4.2; test_ct07_ac3_controlling_amendment_30_day_window",
    ),
    # Context: reviewed Harborline clauses that mention a covered term without setting a value.
    make_shape(
        "CTX-NCNR-DEF-01", FIRM, "context",
        _SECTION + r'"NCNR Materials" means components and materials that are non-cancellable and non-returnable once '
        r"Manufacturer places the purchase order\.",
        fixture="harborline_msa 1.3",
    ),
    make_shape(
        "CTX-NCNR-BUY-01", FIRM, "context",
        _SECTION + r"NCNR Purchase\. Customer shall purchase all NCNR Materials that Manufacturer procured in reliance on "
        rf"the Firm Period, as defined in Section (?P<ncnr_definition_section>{_NUMBER})\.",
        fixture="harborline_msa 3.2",
    ),
    make_shape(
        "CTX-TERMS-01", FIRM, "context",
        _SECTION + rf"Defined Terms\. NCNR Materials has the meaning given in Section (?P<ncnr_definition_section>{_NUMBER}), "
        rf"and the Firm Period has the meaning given in Section (?P<firm_definition_section>{_NUMBER})\.",
        fixture="harborline_msa 6.1",
    ),
    make_shape(
        "CTX-HEAD-01", FIRM, "context", _SECTION[:-1] + r"\. Forecast and NCNR", fixture="harborline_msa 3",
    ),
    make_shape(
        "CTX-HEAD-02", EO, "context", _SECTION[:-1] + r"\. Excess and Obsolete Inventory", fixture="harborline_msa 4",
    ),
    make_shape(
        "CTX-SURV-01", FIRM, "context",
        _SECTION + r"Surviving Terms\. Sections 3, 4, 5, and 7 survive expiration or termination of this Agreement\.",
        fixture="harborline_msa 7.1",
    ),
    make_shape(
        "CTX-EO-DEF-01", EO, "context",
        _SECTION + r'"Excess and Obsolete" or "E&O" means inventory that exceeds Customer\'s then-current forecast or that '
        r"Customer no longer requires because of a design or program change\.",
        fixture="harborline_msa 1.4",
    ),
    make_shape("CTX-EO-NOTICE-01", EO, "context", _SECTION + _NOTICE, fixture="harborline_msa 5.3"),
    make_shape(
        "CTX-EO-NOTICE-02", EO, "context",
        _SECTION + _NOTICE + r" For the calendar quarter ending June 30, 2025, that notice is due "
        + _days("dated_notice_days", "business days") + r" after June 30, 2025\.",
        fixture="harborline_amendment_1 5.3",
    ),
    # Context: separate amendment clauses stored inside a replaced section's text.
    make_shape(
        "CTX-SEP-01", SM, "context", _DETACHED + _TOOLING + r"\.",
        fixture="test_unrelated_or_nonoperative_waiver_beside_replacement_keeps_value[tooling]",
    ),
    make_shape(
        "CTX-SEP-02", SM, "context",
        _DETACHED + r"Customer liability for Excess and Obsolete unique materials is waived\.", reviewed_for=_SM_ONLY,
        fixture="test_unrelated_or_nonoperative_waiver_beside_replacement_keeps_value[unique-materials]",
    ),
    make_shape(
        "CTX-SEP-03", SM, "context",
        _DETACHED + _TOOLING + r"\. This waiver does not apply to standard materials\.", reviewed_for=_SM_ONLY,
        fixture="test_unrelated_or_nonoperative_waiver_beside_replacement_keeps_value[carve-out]",
    ),
    make_shape(
        "CTX-SEP-04", SM, "context",
        _DETACHED + _TOOLING + r"; standard materials are listed in Schedule C\.", reviewed_for=_SM_ONLY,
        fixture="test_unrelated_or_nonoperative_waiver_beside_replacement_keeps_value[mention-only]",
    ),
    make_shape(
        "CTX-SEP-05", SM, "context",
        _DETACHED + r'For reference only, an earlier draft read "Customer liability for standard materials is waived\."',
        reviewed_for=_SM_ONLY,
        fixture="test_unrelated_or_nonoperative_waiver_beside_replacement_keeps_value[quoted]",
    ),
    make_shape(
        "CTX-SEP-06", SM, "context",
        _DETACHED + r"The waiver of Customer liability for standard materials in Amendment No\. 2 is rescinded\.",
        reviewed_for=_SM_ONLY,
        fixture="test_unrelated_or_nonoperative_waiver_beside_replacement_keeps_value[rescinded]",
    ),
)


# --- Reading clauses ------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    document_id: str
    document_name: str
    sha256: str
    section: str | None
    quote: str
    start: int | None


@dataclass(frozen=True)
class Piece:
    """One clause: a section, or a separate lettered clause stored inside a section."""

    section: str
    clause_id: str | None
    text: str
    sources: tuple[Source, ...]
    spans: tuple[TextSpan, ...] = ()
    detached: bool = False
    unapplied: bool = False


@dataclass(frozen=True)
class ShapeMatch:
    shape: Shape
    match: re.Match[str]
    problem: str | None

    def role(self, name: str | None) -> str | None:
        return self.match.groupdict().get(name) if name else None

    @property
    def value(self) -> str:
        raw = self.role(self.shape.value_role)
        assert raw is not None
        if self.shape.unit == "section":
            return raw
        return format(Decimal(raw).normalize(), "f")


@dataclass(frozen=True)
class Reading:
    piece: Piece
    matches: tuple[ShapeMatch, ...]

    @property
    def ambiguous(self) -> bool:
        keys = {
            (item.shape.determination, item.shape.role, tuple(sorted(item.match.groupdict().items(), key=str)))
            for item in self.matches
        }
        return len(keys) > 1


@dataclass
class Finding:
    determination: DeterminationName
    value: str | None = None
    unit: str | None = None
    code: ReasonCode | None = None
    reason: str | None = None
    evidence: list[ClauseEvidence] = field(default_factory=list)
    # Sections that supply the value.
    sections: set[str] = field(default_factory=set)
    scoped_away: bool = False

    @property
    def supported(self) -> bool:
        return self.value is not None

    def report(self, blocked_by: Iterable[DeterminationName] = ()) -> ClauseDetermination:
        return ClauseDetermination(
            determination=self.determination,
            outcome="supported" if self.supported else "withheld",
            value=self.value,
            unit=self.unit if self.supported else None,
            reason_code=self.code,
            reason=self.reason,
            blocked_by=list(blocked_by),
            evidence=self.evidence,
        )


_SEPARATE_CLAUSE = re.compile(r"^(?=[ \t]*(?:[A-Z]|[0-9]+)\.[ \t]+\S)", re.MULTILINE)


def clauses_from(
    analysis: AgreementAnalysis, clauses: list[OperativeClause], document_texts: list[str]
) -> list[Piece]:
    """Every operative clause in full, then every amendment paragraph that was not applied."""

    records = {document.document_id: document for document in analysis.documents}
    texts = {
        document.document_id: normalize_newlines(document_texts[index])
        for index, document in enumerate(analysis.documents)
        if index < len(document_texts)
    }

    def source(document_id: str, name: str, section: str | None, quote: str, start: int | None) -> Source:
        record = records.get(document_id)
        return Source(document_id, name, record.sha256 if record else "", section, quote, start)

    pieces: list[Piece] = []
    for clause in clauses:
        text = clause.text
        cuts = [0, *[m.start() for m in _SEPARATE_CLAUSE.finditer(text) if m.start() > 0], len(text)]
        label = None if clause.section == "Preamble" else clause.section
        lines_at = _line_starts(clause.spans, texts)
        for index, (start, end) in enumerate(zip(cuts, cuts[1:])):
            part = text[start:end].rstrip()
            if clause.sources:
                # Changed word by word: cite the instruction and the lines it changed.
                sources = tuple(
                    source(
                        item.document_id, item.document_name, item.section, item.quote,
                        lines_at.get((item.document_id, item.quote), only_offset(texts.get(item.document_id, ""), item.quote)),
                    )
                    for item in clause.sources
                )
            else:
                offset = clause.spans[0].source_start + start if clause.spans else None
                sources = (
                    source(clause.document_id, clause.document_name, label if index == 0 else None, part, offset),
                )
            spans = tuple(cut_spans(clause.spans, start, start + len(part), -start))
            pieces.append(Piece(clause.section, clause.clause_id, part, sources, spans, detached=index > 0))

    for document in analysis.documents:
        if document.role != "amendment":
            continue
        text = texts.get(document.document_id, "")
        lines = text.split("\n")
        for index, block in text_blocks(unparsed_amendment_text(text)):
            quote = "\n".join(lines[index : index + block.count("\n") + 1])
            start = sum(len(line) + 1 for line in lines[:index])
            pieces.append(Piece("", None, block, (source(document.document_id, document.name, None, quote, start),),
                                unapplied=True))
    return pieces


def only_offset(text: str, quote: str) -> int | None:
    """Where a quote sits, or None when it is missing or appears more than once."""

    found = text.find(quote) if quote else -1
    return found if found >= 0 and text.find(quote, found + 1) < 0 else None


def _line_starts(spans: tuple[TextSpan, ...], texts: dict[str, str]) -> dict[tuple[str, str], int]:
    """Offsets of the whole source lines a section's words came from."""

    found: dict[tuple[str, str], int] = {}
    for span in spans:
        text = texts.get(span.document_id)
        if text is None or span.source_start + span.end - span.start > len(text):
            continue  # The text was not supplied, so there is no offset to give.
        cursor = text.rfind("\n", 0, span.source_start) + 1
        while cursor < span.source_start + span.end - span.start:
            end = text.find("\n", cursor)
            end = len(text) if end < 0 else end
            found.setdefault((span.document_id, text[cursor:end]), cursor)
            cursor = end + 1
    return found


def _role_problem(match: re.Match[str]) -> str | None:
    roles = {name: text for name, text in match.groupdict().items() if text is not None}
    for name, digits in roles.items():
        words = roles.get(f"{name}_words")
        if words is None:
            continue
        amount = Decimal(digits)
        if _NUMBER_WORDS.get(" ".join(words.lower().split())) != amount:
            return f'the written number "{words}" cannot be verified against {digits}'
        if amount <= 0 or (name == "percent" and amount > 100):
            return f"{digits} is outside the range this reading supports"
    heading = roles.get("heading_product")
    if heading is not None and heading.casefold() != roles["product"].casefold():
        return "the heading and the clause name different products"
    return None


def read_piece(piece: Piece) -> Reading:
    matches: list[ShapeMatch] = []
    if not piece.unapplied:
        for shape in REGISTRY:
            match = shape.pattern.fullmatch(piece.text)
            if match is None:
                continue
            section = match.groupdict().get("section")
            if (section is None) != piece.detached or (section is not None and section != piece.section):
                continue
            matches.append(ShapeMatch(shape, match, _role_problem(match)))
    return Reading(piece, tuple(matches))


def _evidence(reading: Reading, use: EvidenceUse) -> list[ClauseEvidence]:
    piece = reading.piece
    item = reading.matches[0] if reading.matches else None
    result: list[ClauseEvidence] = []
    for source in piece.sources:
        roles: list[RoleSpan] = []
        if item is not None:
            for name, text in item.match.groupdict().items():
                if text is None or name == "section":
                    continue
                start, end = item.match.span(name)
                spans = [
                    SourceSpan(
                        document_id=part.document_id, start=part.source_start,
                        end=part.source_start + part.end - part.start, text=piece.text[part.start : part.end],
                    )
                    for part in cut_spans(piece.spans, start, end, 0)
                ]
                inside = (
                    len(spans) == 1
                    and source.start is not None
                    and spans[0].document_id == source.document_id
                    and source.start <= spans[0].start
                    and spans[0].end <= source.start + len(source.quote)
                )
                roles.append(RoleSpan(
                    role=name, text=text, spans=spans,
                    start=spans[0].start if inside else None, end=spans[0].end if inside else None,
                ))
        result.append(ClauseEvidence(
            document_id=source.document_id, document_name=source.document_name, document_sha256=source.sha256,
            clause_id=piece.clause_id, section=source.section, quote=source.quote, start=source.start,
            end=None if source.start is None else source.start + len(source.quote),
            location_note=NOT_LOCATED if source.start is None else None, use=use,
            shape_id=item.shape.shape_id if item else None, shape_version=item.shape.version if item else None,
            roles=roles,
        ))
    return result


# --- Which clauses reach a determination ----------------------------------------------
# These decide what has to be a registered shape. They only ever add a clause to the
# check; they never accept one.

_FIRM_TOPIC = re.compile(r"\bfirm\b|\bfrozen\b|\bncnr\b|\bnon[\s-]*(?:cancel|return)", re.IGNORECASE)
_FORECAST_TERM = re.compile(r"\bforecasts?\b|\bfirm\s+period\b|\bncnr\b", re.IGNORECASE)
_CHANGE_TERM = re.compile(
    r"\breduc\w*|\bdecreas\w*|\bincreas\w*|\badjust\w*|\bcancels?\b|\blower\w*|\bdownward\b|\bupside\b|\bpercent\w*|%",
    re.IGNORECASE,
)
_FLEXIBILITY = re.compile(r"\bflexib\w*", re.IGNORECASE)
_EO_TOPIC = re.compile(
    r"\bunique\s+(?:materials?|components?)\b|\bfinished\s+goods?\b|\bobsolete\b(?!\s+standard\b)|\be\s*&\s*o\b",
    re.IGNORECASE,
)
_SM_TOPIC = re.compile(r"\b(?:standard|commodity)[\s-]+materials?\b", re.IGNORECASE)
_OVERRIDE = re.compile(r"\bnotwithstanding\b", re.IGNORECASE)
_CITED = re.compile(
    rf"(?:\b(?:sections?|articles?|clauses?|paragraphs?)|§+)\s*"
    rf"(?P<list>{_NUMBER}(?:(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or|through|to)\s+|\s*[-\u2013]\s*){_NUMBER})*)",
    re.IGNORECASE,
)
_RANGE = re.compile(r"\b(?:through|to)\b|[-\u2013]", re.IGNORECASE)
_EO_OPENING = _compile(
    _SECTION + rf"E&O Liability\. (?:For product {_SKU}, )?(?:Customer|Manufacturer) (?:shall|is)(?: not)?(?: be)? liable for "
)


# --- Liability limits -------------------------------------------------------------------
# A cap, waiver, or release of liability can change what Customer owes for inventory without
# naming inventory. So a clause that speaks to liability, or that limits payments, claims, or
# responsibility, withholds both inventory determinations unless every such sentence is one of
# the closed sentences below or is confined to the other inventory category. This screen never
# supplies a value.

_LIABILITY = re.compile(r"\bliab(?:le|ility|ilities)\b|\bexposure\b|\bnot\s+to\s+sue\b", re.IGNORECASE)
_CEILING = (
    r"\bcap(?:s|ped)?\b|\blimit(?:s|ed|ation|ations)?\b|\bexceed\w*|\bsurpass\w*|\bin\s+excess\s+of\b|\bmaximum\b|"
    r"\b(?:more|greater)\s+than\b|\babove\b|\bat\s+most\b|\blesser\s+of\b|\bup\s+to\b|\bwaiv\w*|\breleas\w*|"
    r"\bdischarg\w*|\bbar(?:s|red)\b"
)
# Each pair: what the sentence is about, and the words that would make it a limit.
_LIMITED_TERMS = tuple(
    (re.compile(term, re.IGNORECASE), re.compile(limit, re.IGNORECASE))
    for term, limit in (
        (
            r"\bdamages\b|\bpayable\b|\bindemni\w*|\bremed(?:y|ies)\b|\brecover\w*|"
            r"\b(?:required|obligated|obliged)\s+to\s+pay\b|\bowe[sd]?\b",
            _CEILING + r"|\baggregate\b|\bexclu\w*|\bdisclaim\w*|\bneither\b|\bnot?\b|\bnever\b|\bsole\b|\bwithout\b",
        ),
        (r"\bresponsib(?:le|ility|ilities)\b", _CEILING + r"|\bnot?\b|\bneither\b|\bceas\w*|\bends?\b|\bterminat\w*|\bexpir\w*"),
        (r"\bobligations?\b", _CEILING + r"|\bno\b|\bceas\w*|\bends?\b|\bterminat\w*|\bexpir\w*"),
        (r"\bclaims?\b|\bbears?\b|\bpay(?:s|ments?)?\b|\bamounts?\b", _CEILING),
    )
)
_LIMIT_HEADING = _compile(r"(?:Limitations? (?:of|on) Liability|Liability (?:Cap|Limit|Limitation)|Cap on Liability)[.:]?")
# A title that says nothing by itself.
_LIABILITY_TITLE = _compile(r"(?:E&O|Tooling|Freight) Liability\.")
_CLAUSE_LABEL = re.compile(rf"\s*(?:(?:[A-Z]\.|\([A-Za-z0-9]+\)|{_NUMBER}\.?)(?:\s+|$))?")
_SENTENCE_BREAK = re.compile(r"(?<!No\.)(?<!NO\.)(?<=[.;])\s+|\n[ \t]*\n")
# Not a limit on anything: the flexibility grant's own tail, and the name of an insurance policy.
_NOT_A_LIMIT = re.compile(r"\bwithout\s+creating\s+NCNR\s+liability\b|\bliability\s+insurance\b", re.IGNORECASE)
_REFERENCE_QUOTATION = _compile(
    r'For reference only, (?:an|the) earlier draft read (?:"[^"]*"|\u201c[^\u201d]*\u201d)\.?'
)
_MONEY = r"(?:USD |US\$|\$)[0-9][0-9,]*(?:\.[0-9]{2})?"
_CAPPED = rf"(?:(?:shall|will) not exceed|(?:is|shall be) (?:limited to|capped at)) {_MONEY}(?: in the aggregate)?"
_HOW_MUCH = r"(?:(?:total|maximum|aggregate|cumulative|entire) )*"
_UNDER = r"(?: to Customer)?(?: (?:under|arising under|arising out of) this Agreement)?"
_DAMAGE_KIND = r"(?:indirect|incidental|special|consequential|punitive|exemplary)"
_UNRELATED_LIMITS = tuple(
    _compile(grammar + r"[.;]?")
    for grammar in (
        # Only Manufacturer's own liability.
        rf"Manufacturer's {_HOW_MUCH}liability{_UNDER} {_CAPPED}",
        rf"In no event shall Manufacturer's {_HOW_MUCH}liability{_UNDER} exceed {_MONEY}",
        rf"(?:Manufacturer shall not|In no event shall Manufacturer) be liable(?: to Customer)? for (?:any )?"
        rf"{_DAMAGE_KIND}(?:(?:, (?:or |and )?| or | and ){_DAMAGE_KIND})* damages",
        # Liability for one named subject that is not inventory.
        rf"(?:Customer(?:'s)? )?{_HOW_MUCH}liability for (?:tooling|freight|warranty claims|breach of confidentiality) "
        rf"(?:is (?:hereby )?waived|{_CAPPED}|is subject to (?:Customer's )?prior written approval)",
        r"This waiver does not apply to standard materials",
    )
)
# Beside an unrelated limit, any of these may carry that limit to Customer or to inventory.
_CARRIES_ON = r"\b(?:same|also|likewise|each|either|both|neither)\b"
_CARRIES_A_LIMIT = re.compile(
    _CARRIES_ON + r"|\b(?:cap\w*|limit\w*|waiv\w*|this|such|it|customer|part(?:y|ies)|mutual\w*|reciprocal\w*)\b",
    re.IGNORECASE,
)
_EXTENDS_CLAUSE = re.compile(_CARRIES_ON, re.IGNORECASE)
_INVENTORY = {
    SM: r"(?:standard|commodity)[\s-]+materials?",
    EO: r"(?:unique\s+(?:materials?|components?)|finished\s+goods?)",
}
_ONLY_FOR = {
    name: re.compile(
        rf"\bliab(?:le|ility)\s+for\s+(?:excess\s+and\s+obsolete\s+)?{noun}\b|\b{noun}\s+liability\b|\A{noun}\b", re.IGNORECASE
    )
    for name, noun in _INVENTORY.items()
}
# "Only standard materials approved in writing are eligible." A sentence about one category from its first word.
_OPENS_WITH = {name: re.compile(rf"(?:only\s+)?{noun}\b", re.IGNORECASE) for name, noun in _INVENTORY.items()}
_INVENTORY_TITLE = {name: re.compile(rf"{noun}\.", re.IGNORECASE) for name, noun in _INVENTORY.items()}
_AMENDS_SECTION = _compile(rf"Section (?P<section>{_NUMBER}) (?:of the Agreement )?is (?:hereby )?amended ")
_LIABILITY_UNDER = _compile(rf"(?:Customer(?:'s)? )?liability under Section (?P<section>{_NUMBER}) ")
_THAT_LIABILITY = _compile(r"(?:such|this) liability ")
_REACHES_FURTHER = re.compile(
    r"\b(?:any|all|other|else|anything|everything|agreement|total|overall|entire|maximum)\b", re.IGNORECASE
)


# A limit need not use any of the words above ("The aggregate shall not exceed USD 10,000.00."). So in a
# clause that is not a registered shape, any ceiling, release, amount of money, negation, or shift of
# inventory cost withholds too, unless the sentence is one of the closed harmless sentences below.
_ANY_LIMIT = re.compile(
    _CEILING + r"|\baggregate\b|\bceilings?\b|\b(?:greater|higher|larger|over|beyond)\b|\bthe\s+most\b|\bstops?\s+at\b|"
    r"\btops?\s+out\b|\bfull\s+extent\b|\bexcus\w*|\bforgiv\w*|\breliev\w*|\babsolv\w*|\bexonerat\w*|\bharmless\b|"
    r"\brecourse\b|\bwrit(?:e|es|ten)[\s-]+offs?\b|\bown\s+(?:cost|expense|risk)\b|\b(?:free\s+of|no|without)\s+charge\b|"
    r"(?:\b(?:USD|EUR|GBP|CAD|MXN|CNY|JPY)|US\$|[$\u20ac\u00a3\u00a5])\s*[0-9]|\b(?:dollars|euros|pounds)\b|"
    r"\b[0-9][0-9,.]*\s*(?:USD|EUR|GBP|CAD|MXN|CNY|JPY)\b|"
    # Any negated or exclusive term may take a duty away, whatever the duty is called.
    r"\bnot\b|\bno\b(?!\.\s*[0-9])|\bcannot\b|\bnone\b|\bnothing\b|\bnever\b|\bneither\b|\bnor\b|\bwithout\b|\bonly\b|\bsole(?:ly)?\b|\bexclusiv\w*|"
    r"\bfixed\b|\brestrict\w*|\bpenalt\w*|\breimburs\w*|\bloss(?:es)?\b|\bassum(?:e|es|ed)\b|\bmade\s+whole\b|\bmake\s+whole\b|"
    r"\b(?:unsold|unused|leftover|overages?|excess)\b",
    re.IGNORECASE,
)
_ANY_LIMITED_TERMS = tuple(
    (re.compile(term, re.IGNORECASE), re.compile(limit, re.IGNORECASE))
    for term, limit in (
        (
            r"\baccountab\w*|\banswerable\b|\bcommit(?:ment|ments|ted)\b|\bcharge[sd]?\b|\bbilled\b|\bowe[sd]?\b|\bpay(?:s|able)?\b",
            r"\bnot?\b|\bnever\b|\bnothing\b|\bnone\b|\bneither\b|\bceas\w*|\bends?\b|\bterminat\w*|\bexpir\w*",
        ),
        (
            r"\binventor(?:y|ies)\b|\bsurplus\b|\bstock\b|\bmaterials?\b|\bcomponents?\b|\bgoods\b",
            r"\bcosts?\b|\bexpenses?\b|\brisks?\b|\bcredit\w*|\brefund\w*|\babsorb\w*|\bbears?\b|\breturn(?:s|ed)?\b|\bbuy[\s-]?back\b",
        ),
    )
)
_ADJUSTMENT_CAP_TITLE = _compile(r"(?:Price )?Adjustment Cap\.")
_HARMLESS_LIMITS = tuple(
    _compile(grammar + r"[.;]?")
    for grammar in (
        rf"(?:Section {_NUMBER} (?:of the Agreement )?is amended as follows: )?the unit price(?: for {_PRODUCT})? is {_MONEY}(?: per unit)?",
        rf"Section {_NUMBER} (?:of the Agreement )?is amended by (?:increasing|decreasing) the unit price for {_PRODUCT} "
        rf"to {_MONEY} per unit",
        rf"Any annual price adjustment shall not exceed {_PERCENT} of the prior unit price",
        rf"Manufacturer may audit up to {_WORDS} \([0-9]+\) facilities in each calendar year",
        r"The parties agree that public holidays are not excluded",
        r"Neither party is obligated to renew this Agreement",
        r"Neither party may assign this Agreement without (?:the other party's )?(?:prior )?written consent",
        r"Except as amended above, the Agreement remains in full force(?: and effect)?",
    )
)


def _hints_limit(sentence: str) -> bool:
    return bool(_ANY_LIMIT.search(sentence)) or any(
        term.search(sentence) and limit.search(sentence) for term, limit in _ANY_LIMITED_TERMS
    )


def _states_limit(sentence: str) -> bool:
    return bool(_LIABILITY.search(sentence)) or any(
        term.search(sentence) and limit.search(sentence) for term, limit in _LIMITED_TERMS
    )


def _sentences(text: str) -> list[str]:
    cleaned = _NOT_A_LIMIT.sub(" ", _REFERENCE_QUOTATION.sub(" ", text))
    sentences = (part[_CLAUSE_LABEL.match(part).end() :].strip() for part in _SENTENCE_BREAK.split(cleaned))
    found = [sentence for sentence in sentences if sentence]
    return found[1:] if len(found) > 1 and _LIABILITY_TITLE.fullmatch(found[0]) else found


def _other_sections(name: str, readings: list[Reading]) -> set[str]:
    """Sections that supply the other inventory determination."""

    return {
        item.piece.section for item in readings for match in item.matches
        if match.shape.role == "controlling" and match.shape.determination == (EO if name == SM else SM)
    }


def _only_other_inventory(name: str, sentence: str, other_sections: set[str], *, inside: bool, titled: bool) -> bool:
    """True when the one liability in this sentence is for the other inventory category."""

    own_topic, other = (_EO_TOPIC, SM) if name == EO else (_SM_TOPIC, EO)
    amends = _AMENDS_SECTION.match(sentence)
    under = _LIABILITY_UNDER.match(sentence)
    confined = (
        titled
        or (inside and _THAT_LIABILITY.match(sentence) is not None)
        or (amends is not None and amends.group("section") in other_sections)
        or (under is not None and under.group("section") in other_sections)
        or _ONLY_FOR[other].search(sentence) is not None
    )
    stated = sentence[amends.end() :] if amends is not None else sentence
    if not _states_limit(sentence):
        # Found only by the wider screen, so it need not say "liability". It must open with the other category.
        return bool(
            _OPENS_WITH[other].match(sentence) and not own_topic.search(stated) and not _REACHES_FURTHER.search(stated)
        )
    return (
        confined
        and len(_LIABILITY.findall(stated)) == 1
        and not own_topic.search(stated)
        and not _REACHES_FURTHER.search(stated)
    )


def _registered(piece: Piece | None, readings: list[Reading]) -> bool:
    return piece is not None and any(item.piece is piece and item.matches for item in readings)


def _limits_in(name: str, text: str, readings: list[Reading], piece: Piece | None) -> tuple[bool, bool]:
    """Whether the text may limit this determination, and whether it states any limit at all."""

    registered = _registered(piece, readings)

    other = SM if name == EO else EO
    other_sections = _other_sections(name, readings)
    inside = piece is not None and piece.section in other_sections
    sentences = _sentences(text)
    # "B. Standard Materials. Customer liability is waived." The title of a separate clause sets its scope.
    titled = piece is not None and piece.detached and bool(sentences) and bool(
        _INVENTORY_TITLE[other].fullmatch(sentences[0])
    )
    headed = unrelated = confined = harmless = False
    rest: list[str] = []
    for sentence in sentences:
        if _LIMIT_HEADING.fullmatch(sentence):
            headed = True
        elif any(pattern.fullmatch(sentence) for pattern in _UNRELATED_LIMITS):
            unrelated = True
        elif _ADJUSTMENT_CAP_TITLE.fullmatch(sentence):
            continue
        elif any(pattern.fullmatch(sentence) for pattern in _HARMLESS_LIMITS):
            harmless = True
        elif not _states_limit(sentence) and (registered or not _hints_limit(sentence)):
            rest.append(sentence)
        # "This liability ..." after a confined sentence refers back to it.
        elif _only_other_inventory(name, sentence, other_sections, inside=inside or confined, titled=titled):
            confined = True
        else:
            return True, True
    carried = (
        (headed and bool(rest))
        or (unrelated and any(_CARRIES_A_LIMIT.search(sentence) for sentence in rest))
        or ((confined or harmless) and any(_EXTENDS_CLAUSE.search(sentence) for sentence in rest))
    )
    return carried, headed or unrelated or carried


def limits_liability(name: str, text: str, readings: list[Reading], piece: Piece | None = None) -> bool:
    """True when the text may limit what Customer owes under this inventory determination."""

    return name in (EO, SM) and _limits_in(name, text, readings, piece)[0]


def limit_sections(name: str, readings: list[Reading]) -> set[str]:
    """Sections that state any liability limit. An unapplied change to one could make it reach Customer."""

    return {
        item.piece.section
        for item in readings
        if item.piece.section and not item.piece.unapplied and _limits_in(name, item.piece.text, readings, item.piece)[1]
    }


# --- Which forecast the reduction percentage is measured against ------------------------
# The scenario forecast is the rolling forecast that has the Firm Period. "Reduce the forecast
# outside the Firm Period by up to 20%" names it only while the agreement has one forecast.

_FORECAST_DEFINED = re.compile(
    r"[\"\u201c](?:the\s+)?(?:(?:then-current|current|submitted|rolling)\s+)*forecast[\"\u201d]\s+(?:means|has|refers|shall\s+mean)\b|"
    r"\bforecast\s+(?:means|refers\s+to|shall\s+mean)\b",
    re.IGNORECASE,
)
_SAME_FORECAST = _compile(
    _SECTION + r"[\"\u201c](?:Rolling )?Forecast[\"\u201d] means (?:the|Customer's) (?:(?:then-current|current) )?rolling forecast\."
)
_EARLIER = r"(?:prior|previous|preceding|last|earlier)"
_OTHER_FORECAST = re.compile(
    rf"\b(?:annual|yearly|quarterly|monthly|weekly|initial|original|binding|baseline|budget(?:ed)?|{_EARLIER})"
    r"(?:[\s-]+(?!rolling\b|written\b|notice\b|of\b|forecasts?\b)[\w'\u2019]+){0,2}[\s-]+forecasts?\b|"
    rf"\bforecasts?(?:\s+[\w-]+){{0,3}}\s+{_EARLIER}\s+(?!written\b|notice\b)",
    re.IGNORECASE,
)
_NAMES_ROLLING = re.compile(r"\b(?:current|rolling)\b", re.IGNORECASE)


def _competing_forecasts(readings: list[Reading], controlling: list[Reading], sku: str) -> list[Reading]:
    stated = all(_NAMES_ROLLING.search(item.matches[0].role("baseline") or "") for item in controlling)
    return [
        item
        for item in readings
        if not item.matches
        and not _limited_to_another_product(item.piece, sku)
        and not _SAME_FORECAST.fullmatch(item.piece.text)
        and (_FORECAST_DEFINED.search(item.piece.text) or (not stated and _OTHER_FORECAST.search(item.piece.text)))
    ]


# --- What "Excess and Obsolete" means -----------------------------------------------------
# Both inventory clauses turn on this defined term. Without the reviewed definition, or beside any other
# statement of what is Excess and Obsolete, neither can be valued.

_EO_WORDS = r"(?:excess(?:\s+(?:and|or|&)\s+obsolete)?|obsolete|e\s*&\s*o)(?:\s+(?:inventory|materials?|stock))?"
_EO_DEFINED = re.compile(
    rf"[\"\u201c]{_EO_WORDS}[\"\u201d]|\b{_EO_WORDS}\s+(?:means?|refers?\s+to|shall\s+mean|has\s+the\s+meaning|includes?|excludes?)\b",
    re.IGNORECASE,
)
_EO_MENTION = re.compile(r"\bobsolete\b|\be\s*&\s*o\b", re.IGNORECASE)
_EO_CATEGORY = re.compile(
    r"\bunique\s+(?:materials?|components?)\b|\bfinished\s+goods?\b|\b(?:standard|commodity)[\s-]+materials?\b", re.IGNORECASE
)


def _bears_on_eo_definition(text: str) -> bool:
    """Defines the term, or speaks of Excess and Obsolete inventory in general rather than one category."""

    return bool(
        _EO_DEFINED.search(text)
        or (_EO_MENTION.search(text) and not _EO_CATEGORY.search(text) and not _EO_OPENING.match(text))
    )


def _on_topic(name: str, text: str) -> bool:
    if _OVERRIDE.search(text):
        return True
    if name == FIRM:
        return bool(_FIRM_TOPIC.search(text))
    if name == FLEX:
        return bool(_FLEXIBILITY.search(text) or (_FORECAST_TERM.search(text) and _CHANGE_TERM.search(text)))
    return bool((_EO_TOPIC if name == EO else _SM_TOPIC).search(text))


def _cites(text: str, sections: set[str]) -> bool:
    """True when the text names one of these sections, or the article that contains it."""

    targets = sections | {number.rsplit(".", 1)[0] for number in sections if "." in number}
    for match in _CITED.finditer(text):
        listed = match.group("list")
        if targets and _RANGE.search(listed):
            return True
        if targets & set(re.findall(_NUMBER, listed)):
            return True
    return False


def _only_inventory_liability(piece: Piece) -> bool:
    """An E&O liability clause whose only link to the forecast terms is its trigger."""

    text = piece.text
    return bool(
        not piece.unapplied
        and _EO_OPENING.match(text)
        and not _OVERRIDE.search(text)
        and not _FIRM_TOPIC.search(text)
        and not re.search(r"%|\bpercent", text, re.IGNORECASE)
        and len(_FLEXIBILITY.findall(text)) <= 1
        and len(re.findall(r"\breduc\w*", text, re.IGNORECASE)) <= 1
    )


_OTHER_PRODUCT = tuple(
    _compile(_SECTION + opening)
    for opening in (
        _FLEX_HEAD + rf"the forecast for {_PRODUCT} outside the Firm Period by ",
        rf"Firm Period(?: (?P<heading_product>{_SKU}))?\. For {_PRODUCT}, ",
        rf'"Firm Period" means, for {_PRODUCT}, ',
        rf"E&O Liability\. For {_PRODUCT}, ",
    )
)


def _limited_to_another_product(piece: Piece, sku: str) -> bool:
    """An unregistered clause that opens with another product's scope and never leaves it."""

    if piece.detached or piece.unapplied:
        return False
    for pattern in _OTHER_PRODUCT:
        match = pattern.match(piece.text)
        if match is None or match.group("section") != piece.section or _role_problem(match):
            continue
        rest = piece.text[match.end() :]
        return (
            match.group("product").casefold() != sku.casefold()
            and sku.casefold() not in rest.casefold()
            and not re.search(r"\bproducts?\b", rest, re.IGNORECASE)
            and not re.search(r"[.;:]\s+\S", rest)
            and not _OVERRIDE.search(rest)
        )
    return False


# --- Deciding -------------------------------------------------------------------------

Diagnosis = tuple[ReasonCode, str]


def resolve(
    name: DeterminationName,
    readings: list[Reading],
    *,
    sku: str,
    flexibility_sections: set[str] | None = None,
) -> Finding:
    """Exactly one meaning from registered shapes, or a hold with its evidence."""

    controlling: list[Reading] = []
    context: list[Reading] = []
    withheld: list[Reading] = []
    invalid: list[Reading] = []
    ambiguous: list[Reading] = []
    scoped_away: list[Reading] = []
    owned = {
        item.piece.section
        for item in readings
        if any(m.shape.determination == name and m.shape.role == "controlling" for m in item.matches)
    }
    for item in readings:
        piece = item.piece
        shape = item.matches[0].shape if item.matches else None
        owner = any(m.shape.determination == name and m.shape.role == "controlling" for m in item.matches)
        limits = limits_liability(name, piece.text, readings, piece)
        reached = (
            owner
            or limits
            or _on_topic(name, piece.text)
            or (name in (EO, SM) and _bears_on_eo_definition(piece.text))
            or _cites(piece.text, owned)
            or (piece.detached and piece.section in owned)
        )
        if not reached:
            continue
        if shape is None:
            if name != EO and not limits and _only_inventory_liability(piece):
                continue
            if _limited_to_another_product(piece, sku):
                scoped_away.append(item)
            else:
                withheld.append(item)
        elif item.ambiguous:
            ambiguous.append(item)
        elif name not in shape.reviewed_for:
            withheld.append(item)
        else:
            product = item.matches[0].role("product")
            if product is not None and product.casefold() != sku.casefold():
                scoped_away.append(item)
            elif item.matches[0].problem is not None:
                invalid.append(item)
            else:
                (controlling if owner else context).append(item)

    def hold(code: ReasonCode, reason: str, items: list[Reading], *, scoped: bool = False) -> Finding:
        cited = [evidence for item in items for evidence in _evidence(item, "withheld")]
        return Finding(name, code=code, reason=reason, evidence=cited, scoped_away=scoped)

    if withheld:
        # The clause that states the term explains the hold better than one that refers to it.
        # A liability limit comes next, because it says why an otherwise supported clause is held.
        withheld.sort(key=lambda item: (
            not _on_topic(name, item.piece.text), not limits_liability(name, item.piece.text, readings, item.piece),
        ))
        first = withheld[0].piece
        if (
            name in (EO, SM) and not first.unapplied
            and _bears_on_eo_definition(first.text) and not _LIABILITY.search(first.text)
        ):
            code, reason = (
                "UNRESOLVED_REFERENCE",
                f"{_where(first)[0].upper()}{_where(first)[1:]} bears on the definition of Excess and Obsolete and is not "
                f"the supported definition, so {_OUTCOME[name]}.",
            )
        elif not _on_topic(name, first.text) and limits_liability(name, first.text, readings, first):
            code, reason = _diagnose_limit(name, first)
        else:
            code, reason = _DIAGNOSE[name](first, bool(controlling))
        return hold(code, reason, withheld)
    if ambiguous:
        return hold("AMBIGUOUS_SHAPE", f"{_LABEL[name]} can be read in more than one supported way, so {_OUTCOME[name]}.", ambiguous)
    if invalid:
        problem = invalid[0].matches[0].problem
        return hold("INVALID_ROLE", f"{_LABEL[name]} is not usable because {problem}, so {_OUTCOME[name]}.", invalid)

    values = {item.matches[0].value for item in controlling}
    if len(values) > 1:
        return hold("AMBIGUOUS_SHAPE", _CONFLICT[name](controlling), controlling)
    if not controlling:
        if scoped_away:
            return hold(
                "UNSUPPORTED_SHAPE", f"{_SCOPED[name]} does not apply to product {sku}, so {_OUTCOME[name]}.",
                scoped_away, scoped=True,
            )
        other_role = [item for item in context if item.matches[0].role("purchase_deadline_days")
                      or item.matches[0].role("other_baseline")]
        if name == FIRM and other_role:
            return hold(
                "INVALID_ROLE",
                "No operative Firm Period duration was found in a supported clause shape. The cited NCNR purchase "
                "deadline runs from cancellation and is not a Firm Period, so the reduction cannot be determined.",
                other_role,
            )
        if name == FLEX and other_role:
            return hold(
                "BASELINE_MISMATCH",
                "The only stated flexibility is a percentage of a forecast baseline other than the scenario forecast, "
                "so the reduction cannot be determined.",
                other_role,
            )
        return hold("UNSUPPORTED_SHAPE", _MISSING[name], [])

    if name == FLEX and (competing := _competing_forecasts(readings, controlling, sku)):
        if competing[0].piece.unapplied:
            return hold(*_unapplied(FLEX), [*competing, *controlling])
        return hold(
            "BASELINE_MISMATCH",
            f"{_where(competing[0].piece)[0].upper()}{_where(competing[0].piece)[1:]} names another forecast, so the "
            "baseline of the reduction percentage is not certain to be the scenario forecast and the reduction cannot "
            "be determined.",
            [*controlling, *competing],
        )

    unresolved = _unresolved_reference(name, readings, controlling, context, flexibility_sections)
    if unresolved is not None:
        reason, item = unresolved
        return hold("UNRESOLVED_REFERENCE", reason, [item])

    unlocated = [
        item for item in controlling if any(source.start is None for source in item.piece.sources)
    ]
    if unlocated:
        return hold(
            "AMBIGUOUS_CITATION",
            f"{_LABEL[name]} cannot be tied to one place in its source document, so {_OUTCOME[name]}.",
            unlocated,
        )

    order = [shape.shape_id for shape in REGISTRY]
    controlling.sort(key=lambda item: (
        order.index(item.matches[0].shape.shape_id), [int(part) for part in item.piece.section.split(".")],
    ))
    evidence = [entry for item in controlling for entry in _evidence(item, "controlling")]
    evidence += [entry for item in context for entry in _evidence(item, "context")]
    return Finding(
        name, value=next(iter(values)), unit=controlling[0].matches[0].shape.unit, evidence=evidence,
        sections={item.piece.section for item in controlling},
    )


def _unresolved_reference(
    name: DeterminationName,
    readings: list[Reading],
    controlling: list[Reading],
    context: list[Reading],
    flexibility_sections: set[str] | None,
) -> tuple[str, Reading] | None:
    """A cited section must be the clause the reference says it is."""

    def defined_by(*shape_ids: str) -> set[str]:
        return {
            item.piece.section for item in readings for match in item.matches if match.shape.shape_id in shape_ids
        }

    if name == FIRM:
        targets = {
            "firm_definition_section": defined_by("FRM-DEF-01", "FRM-DEF-02"),
            "ncnr_definition_section": defined_by("CTX-NCNR-DEF-01"),
        }
        for item in context:
            for role, sections in targets.items():
                cited = item.matches[0].role(role)
                if cited is not None and cited not in sections:
                    return (
                        f"Section {item.piece.section} relies on a definition in Section {cited} that is not a supported "
                        "definition in this agreement, so the reduction cannot be determined.",
                        item,
                    )
    if name in (EO, SM) and not defined_by("CTX-EO-DEF-01"):
        return (
            f"No supported definition of Excess and Obsolete was found, and the cited clause depends on it, so "
            f"{_OUTCOME[name]}.",
            controlling[0],
        )
    if name == EO:
        selected = flexibility_sections or set()
        for item in controlling:
            cited = item.matches[0].role("flexibility_section")
            if cited not in selected:
                shown = ", ".join(sorted(selected)) or "none"
                return (
                    f"The cited E&O clause references flexibility in Section {cited} rather than the selected "
                    f"Section {shown}, so E&O inventory value cannot be determined.",
                    item,
                )
    return None


# --- Wording of a hold ----------------------------------------------------------------

_OUTCOME = {
    FIRM: "the reduction cannot be determined",
    FLEX: "the reduction cannot be determined",
    EO: "E&O inventory value cannot be determined",
    SM: "standard materials cannot be valued",
}
_LABEL = {
    FIRM: "The cited Firm Period clause",
    FLEX: "The cited forecast-flexibility clause",
    EO: "The cited E&O clause",
    SM: "The cited standard-materials clause",
}
_SCOPED = {
    FIRM: "The operative Firm Period",
    FLEX: "The stated forecast-reduction flexibility",
    EO: "The cited E&O clause",
    SM: "The cited standard-materials clause",
}
_MISSING = {
    FIRM: "No operative Firm Period was found, so the reduction cannot be determined.",
    FLEX: "No operative downside forecast-reduction flexibility outside the Firm Period was found, "
          "so the reduction cannot be determined.",
    EO: "No operative E&O clause matching unique materials at actual cost and finished goods at the contract price "
        "for a forecast reduction outside stated flexibility was found, so E&O inventory value cannot be determined.",
    SM: "No operative standard-materials purchase-window clause was found, so standard materials cannot be valued.",
}


def _sections_text(items: list[Reading]) -> str:
    return ", ".join(f"Section {item.piece.section}" for item in items)


_CONFLICT: dict[str, Callable[[list[Reading]], str]] = {
    FIRM: lambda items: f"The operative Firm Period statements disagree ({_sections_text(items)}), "
                        "so the reduction cannot be determined.",
    FLEX: lambda items: f"More than one operative downside forecast-reduction flexibility applies ({_sections_text(items)}), "
                        "so the reduction cannot be determined.",
    EO: lambda items: f"More than one operative E&O inventory-valuation clause applies ({_sections_text(items)}), "
                      "so E&O inventory value cannot be determined.",
    SM: lambda items: f"More than one operative standard-materials clause applies ({_sections_text(items)}), "
                      "so standard materials cannot be valued.",
}
_CONDITION = re.compile(
    r"\bonly\s+(?:if|with)\b|\bprovided\b|\bsubject\s+to\b|\bcondition\w*|\bcontingent\b|\b(?:so|as)\s+long\s+as\b|"
    r"\bunless\b|\bexcept\b|\b(?:notice|consent|approval)\b|\brequires?\b|\bmutual\s+agreement\b",
    re.IGNORECASE,
)
_SUPPLIER = r"(?:manufacturer|supplier|seller|flex)"
_NOT_CUSTOMER_GRANT = re.compile(
    rf"\bcustomer\s+(?:may|shall|must|will|can)\s*not\s+reduce\b|\b{_SUPPLIER}\s+(?:may|can)\s+reduce\b", re.IGNORECASE
)
_NOT_CUSTOMER_LIABILITY = re.compile(
    rf"\bcustomer\s+(?:shall\s+not\s+be|is\s+not)\s+liable\b|\b{_SUPPLIER}\s+(?:shall\s+be|is)\s+liable\b", re.IGNORECASE
)
_GRANT_OBJECT = re.compile(r"\bcustomer\s+may\s+reduce\s+(?P<object>.*?)\s+(?:outside|by|up\s+to)\b", re.IGNORECASE | re.DOTALL)
_GRANT_PERCENT = re.compile(r"\bby\s+(?:up\s+to\s+)?(?:[a-z\s-]+\(\s*)?[0-9]+(?:\.[0-9]+)?\s*%\)?(?P<tail>.*)", re.IGNORECASE | re.DOTALL)
_DENOMINATOR = re.compile(r"\s+(?:of|calculated\s+against|based\s+on|measured\s+against)\b", re.IGNORECASE)
_SCENARIO_OBJECT = re.compile(rf"the\s+forecast(?:\s+for\s+product\s+{_SKU})?", re.IGNORECASE)
_SCENARIO_DENOMINATOR = _compile(rf" of {_CURRENT_FORECAST} without ")
_APPROVAL = re.compile(r"\b(?:approv\w*|authoriz\w*|consent\w*)\b", re.IGNORECASE)


def _unapplied(name: str) -> Diagnosis:
    return (
        "AMENDMENT_NOT_APPLIED",
        f"An amendment clause that may change {_TERM[name]} was not applied, so {_OUTCOME[name]}.",
    )


_TERM = {
    FIRM: "the Firm Period",
    FLEX: "forecast-reduction flexibility",
    EO: "Section 4.1 or E&O liability",
    SM: "Section 4.2 or the standard-materials clause",
}


def _where(piece: Piece) -> str:
    return "the preamble" if piece.section == "Preamble" else f"Section {piece.section}"


def _diagnose_limit(name: str, piece: Piece) -> Diagnosis:
    if piece.unapplied:
        return (
            "AMENDMENT_NOT_APPLIED",
            f"An amendment clause that may limit Customer's liability was not applied, so {_OUTCOME[name]}.",
        )
    return (
        "LIABILITY_LIMIT",
        f"A liability limit in {_where(piece)} may reduce what Customer owes, and this reading cannot confirm that it "
        f"does not apply, so {_OUTCOME[name]}.",
    )


def _diagnose_firm(piece: Piece, _has_supported: bool) -> Diagnosis:
    if piece.unapplied:
        return _unapplied(FIRM)
    return (
        "UNSUPPORTED_SHAPE",
        f"An operative Firm Period statement in {_where(piece)} is not in a supported clause shape, "
        "so the reduction cannot be determined.",
    )


def _diagnose_flexibility(piece: Piece, _has_supported: bool) -> Diagnosis:
    if piece.unapplied:
        return _unapplied(FLEX)
    text = piece.text
    if _NOT_CUSTOMER_GRANT.search(text):
        return (
            "INVALID_ROLE",
            "The cited forecast-flexibility clause does not affirmatively grant the customer a right to reduce the "
            "forecast, so the reduction cannot be determined.",
        )
    grant = _GRANT_OBJECT.search(text)
    if grant is not None:
        percent = _GRANT_PERCENT.search(text, grant.start())
        tail = percent.group("tail") if percent else ""
        if _CONDITION.search(text):
            return (
                "UNSUPPORTED_SHAPE",
                "The stated forecast-reduction flexibility is conditional, so the reduction cannot be determined.",
            )
        if percent is None:
            return (
                "INVALID_ROLE",
                "The cited percentage is not bound to the customer's forecast-reduction grant, "
                "so the reduction cannot be determined.",
            )
        if (_DENOMINATOR.match(tail) and not _SCENARIO_DENOMINATOR.match(tail)) or not _SCENARIO_OBJECT.fullmatch(
            grant.group("object")
        ):
            return (
                "BASELINE_MISMATCH",
                "The cited reduction percentage is not stated against a baseline this reading can match to the "
                "current scenario forecast, so the reduction cannot be determined.",
            )
    return (
        "UNSUPPORTED_SHAPE",
        f"A clause in {_where(piece)} bears on forecast-reduction flexibility and is not in a supported clause shape, "
        "so the reduction cannot be determined.",
    )


def _diagnose_eo(piece: Piece, _has_supported: bool) -> Diagnosis:
    if piece.unapplied:
        return _unapplied(EO)
    text = piece.text
    if _NOT_CUSTOMER_LIABILITY.search(text):
        return (
            "INVALID_ROLE",
            "The cited E&O clause does not affirmatively assign customer liability for unique materials and finished "
            "goods, so E&O inventory value cannot be determined.",
        )
    if re.search(r"\bunique\s+materials\s+at\s+the\s+contract\s+price\b", text, re.IGNORECASE):
        return (
            "INVALID_ROLE",
            "The cited E&O clause does not bind unique materials to actual cost and finished goods to the contract "
            "price, so E&O inventory value cannot be determined.",
        )
    if re.search(r"\bwithin\s+the\s+(?:stated\s+)?flexibility\b", text, re.IGNORECASE):
        return (
            "UNSUPPORTED_SHAPE",
            "The cited E&O clause does not trigger on a forecast reduction outside stated flexibility, "
            "so E&O inventory value cannot be determined.",
        )
    if _CONDITION.search(text):
        return "UNSUPPORTED_SHAPE", "The cited E&O clause is conditional, so E&O inventory value cannot be determined."
    return (
        "UNSUPPORTED_SHAPE",
        f"A clause in {_where(piece)} bears on E&O inventory and is not in a supported clause shape, "
        "so E&O inventory value cannot be determined.",
    )


def _diagnose_standard(piece: Piece, has_supported: bool) -> Diagnosis:
    if piece.unapplied:
        return _unapplied(SM)
    if has_supported and _APPROVAL.search(piece.text):
        return (
            "UNSUPPORTED_SHAPE",
            f"{_where(piece)} ties standard materials to an approval or authorization, and this reading cannot confirm "
            "it was given, so standard materials cannot be valued.",
        )
    if _NOT_CUSTOMER_LIABILITY.search(piece.text):
        return (
            "INVALID_ROLE",
            f"The cited standard-materials clause in {_where(piece)} does not affirmatively assign customer liability, "
            "so standard materials cannot be valued.",
        )
    return (
        "UNSUPPORTED_SHAPE",
        f"The cited standard-materials clause in {_where(piece)} is not in a supported purchase-window shape, "
        "so standard materials cannot be valued.",
    )


_DIAGNOSE: dict[str, Callable[[Piece, bool], Diagnosis]] = {
    FIRM: _diagnose_firm,
    FLEX: _diagnose_flexibility,
    EO: _diagnose_eo,
    SM: _diagnose_standard,
}


def topic_sections(name: DeterminationName, readings: list[Reading]) -> set[str]:
    """Sections an unapplied amendment could change in a way that reaches this determination."""

    return {
        item.piece.section
        for item in readings
        if item.piece.section
        and not item.piece.unapplied
        and _on_topic(name, item.piece.text)
        and not (item.matches and item.matches[0].shape.determination != name)
        and not (name != EO and not item.matches and _only_inventory_liability(item.piece))
    }


def amendment_evidence(
    analysis: AgreementAnalysis, document_texts: list[str], warning: str
) -> list[ClauseEvidence]:
    """Cite the amendment line behind a "was not applied" warning."""

    result: list[ClauseEvidence] = []
    for index, document in enumerate(analysis.documents):
        if document.role != "amendment" or index >= len(document_texts) or not warning.startswith(document.name):
            continue
        text = normalize_newlines(document_texts[index])
        cursor = 0
        for line in text.split("\n"):
            if line.strip() and f'"{line.strip()}"' in warning:
                result.append(ClauseEvidence(
                    document_id=document.document_id, document_name=document.name, document_sha256=document.sha256,
                    quote=line, start=cursor, end=cursor + len(line), use="withheld",
                ))
            cursor += len(line) + 1
    return result


def document_evidence(
    analysis: AgreementAnalysis,
    document_texts: list[str],
    document_id: str,
    document_name: str,
    section: str | None,
    quote: str,
    *,
    start: int | None = None,
) -> list[ClauseEvidence]:
    """Cite text found outside the registry: at ``start`` when it is known, or else every place it appears."""

    for index, document in enumerate(analysis.documents):
        if document.document_id != document_id:
            continue
        text = normalize_newlines(document_texts[index]) if index < len(document_texts) else ""
        found = [start] if start is not None else [m.start() for m in re.finditer(re.escape(quote), text)] if quote else []
        return [
            ClauseEvidence(
                document_id=document_id, document_name=document_name, document_sha256=document.sha256, section=section,
                quote=quote, start=place, end=None if place is None else place + len(quote),
                location_note=NOT_LOCATED if place is None else None, use="withheld",
            )
            for place in (found or [None])
        ]
    raise ValueError(f"{document_name} is not a document in this reading.")


def locate(
    analysis: AgreementAnalysis,
    document_texts: list[str],
    readings: list[Reading],
    document_id: str,
    section: str | None,
    quote: str,
) -> int | None:
    """The one place a quote was taken from: its operative section, or else its only place in the document."""

    places = {
        source.start + offset
        for item in readings
        if not item.piece.unapplied and section is not None and item.piece.section == section
        for source in item.piece.sources
        if source.document_id == document_id and source.start is not None
        and (offset := only_offset(source.quote, quote)) is not None
    }
    if len(places) == 1:
        return places.pop()
    for index, document in enumerate(analysis.documents):
        if document.document_id == document_id and index < len(document_texts):
            return only_offset(normalize_newlines(document_texts[index]), quote)
    return None


def term_evidence(name: DeterminationName, readings: list[Reading]) -> list[ClauseEvidence]:
    """The first operative clause on this subject, supported or not."""

    for item in readings:
        if not item.piece.unapplied and _on_topic(name, item.piece.text):
            return _evidence(item, "context")
    return []


def price_text_evidence(readings: list[Reading], sku: str) -> list[ClauseEvidence]:
    """Operative clauses that speak of price: those that name the product, or else all of them."""

    priced = [
        item for item in readings if not item.piece.unapplied and re.search(r"\bpric(?:e|es|ing)\b", item.piece.text, re.IGNORECASE)
    ]
    named = [item for item in priced if re.search(rf"\b{re.escape(sku)}\b", item.piece.text)]
    return [entry for item in named or priced for entry in _evidence(item, "withheld")]
