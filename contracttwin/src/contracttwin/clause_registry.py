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
from contracttwin.precedence import text_blocks, unparsed_amendment_text
from contracttwin.textutil import _NUMBER_WORDS, normalize_newlines

REGISTRY_VERSION = "forecast-clause-registry-1.0.0"

DeterminationName = Literal[
    "firm_period_duration",
    "forecast_reduction_flexibility",
    "eo_inventory_valuation",
    "standard_materials_window",
]
ReasonCode = Literal[
    "UNSUPPORTED_SHAPE",
    "AMBIGUOUS_SHAPE",
    "UNRESOLVED_REFERENCE",
    "INVALID_ROLE",
    "BASELINE_MISMATCH",
]
EvidenceUse = Literal["controlling", "context", "withheld"]

FIRM: DeterminationName = "firm_period_duration"
FLEX: DeterminationName = "forecast_reduction_flexibility"
EO: DeterminationName = "eo_inventory_valuation"
SM: DeterminationName = "standard_materials_window"
ALL: frozenset[str] = frozenset({FIRM, FLEX, EO, SM})


class RoleSpan(BaseModel):
    """One semantic role. Offsets are absent when the clause was changed word by word."""

    model_config = ConfigDict(extra="forbid")

    role: str
    text: str
    start: int | None = None
    end: int | None = None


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
    use: EvidenceUse
    shape_id: str | None = None
    shape_version: int | None = None
    roles: list[RoleSpan] = Field(default_factory=list)


class ClauseDetermination(BaseModel):
    """Whether one determination was read from a registered shape. Not an approval."""

    model_config = ConfigDict(extra="forbid")

    determination: DeterminationName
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

    def source(document_id: str, name: str, section: str | None, quote: str, start: int | None = None) -> Source:
        if start is None:
            found = texts.get(document_id, "").find(quote) if quote else -1
            start = found if found >= 0 else None
        record = records.get(document_id)
        return Source(document_id, name, record.sha256 if record else "", section, quote, start)

    pieces: list[Piece] = []
    for clause in clauses:
        text = clause.text
        cuts = [0, *[m.start() for m in _SEPARATE_CLAUSE.finditer(text) if m.start() > 0], len(text)]
        label = None if clause.section == "Preamble" else clause.section
        whole = source(clause.document_id, clause.document_name, label, text)
        for index, (start, end) in enumerate(zip(cuts, cuts[1:])):
            part = text[start:end].rstrip()
            if clause.sources:
                # Changed word by word: cite the instruction and the lines it changed.
                sources = tuple(
                    source(item.document_id, item.document_name, item.section, item.quote) for item in clause.sources
                )
            else:
                offset = None if whole.start is None else whole.start + start
                sources = (
                    source(clause.document_id, clause.document_name, label if index == 0 else None, part, offset),
                )
            pieces.append(Piece(clause.section, clause.clause_id, part, sources, detached=index > 0))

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
            verbatim = source.quote == piece.text and source.start is not None
            for name, text in item.match.groupdict().items():
                if text is None or name == "section":
                    continue
                start, end = item.match.span(name)
                roles.append(RoleSpan(
                    role=name, text=text,
                    start=source.start + start if verbatim else None,
                    end=source.start + end if verbatim else None,
                ))
        result.append(ClauseEvidence(
            document_id=source.document_id, document_name=source.document_name, document_sha256=source.sha256,
            clause_id=piece.clause_id, section=source.section, quote=source.quote, start=source.start,
            end=None if source.start is None else source.start + len(source.quote), use=use,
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
        reached = (
            owner
            or _on_topic(name, piece.text)
            or _cites(piece.text, owned)
            or (piece.detached and piece.section in owned)
        )
        if not reached:
            continue
        if shape is None:
            if name != EO and _only_inventory_liability(piece):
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
        withheld.sort(key=lambda item: 0 if _on_topic(name, item.piece.text) else 1)
        code, reason = _DIAGNOSE[name](withheld[0].piece, bool(controlling))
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

    unresolved = _unresolved_reference(name, readings, controlling, context, flexibility_sections)
    if unresolved is not None:
        reason, item = unresolved
        return hold("UNRESOLVED_REFERENCE", reason, [item])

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
        "UNSUPPORTED_SHAPE",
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
) -> ClauseEvidence:
    """Cite text found by a screen outside the registry."""

    for index, document in enumerate(analysis.documents):
        if document.document_id != document_id:
            continue
        text = normalize_newlines(document_texts[index]) if index < len(document_texts) else ""
        start = text.find(quote)
        return ClauseEvidence(
            document_id=document_id, document_name=document_name, document_sha256=document.sha256, section=section,
            quote=quote, start=start if start >= 0 else None, end=start + len(quote) if start >= 0 else None,
            use="withheld",
        )
    raise ValueError(f"{document_name} is not a document in this reading.")


def term_evidence(name: DeterminationName, readings: list[Reading]) -> list[ClauseEvidence]:
    """The first operative clause on this subject, supported or not."""

    for item in readings:
        if not item.piece.unapplied and _on_topic(name, item.piece.text):
            return _evidence(item, "context")
    return []
