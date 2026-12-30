"""One annual price-increase scenario for one named product.

This path is temporary and non-persisting. It never saves a reading, never
appends an audit event, and never treats the result as a price change, notice,
or approval. All arithmetic stays here so callers do no money math.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal, NamedTuple

from pydantic import BaseModel, ConfigDict

from contracttwin.models import AgreementAnalysis, Citation, Fact
from contracttwin.pipeline import AnalysisRequest, analyze

ASSUMPTION_HEADING = 'Assumption — "Your inputs, not from the contract"'
SCENARIO_NOTE = (
    "One annual adjustment, treating the cited contract price as the prior unit price. "
    "Revenue only, not margin. Not a price change, a notice, or an approval."
)
NOTICE_POINTER = (
    "Price-notice dates stay on the existing notice calendar. This scenario does not "
    "recalculate notice dates."
)

Determination = Literal["supported", "cannot_be_determined"]
CapStatus = Literal["Within stated cap", "Exceeds stated cap"]

_UNIT_PRICE_SCALE = Decimal("0.0001")
_REVENUE_SCALE = Decimal("0.01")

_CONDITIONAL_CAP = re.compile(
    r"\bunless\b|\bprovided\s+that\b|\bexcept\s+(?:when|if|that|as)\b|"
    r"\bsubject\s+to\s+(?:the\s+)?(?:customer|buyer|purchaser)\b|"
    r"\bif\s+(?:the\s+)?customer\s+agrees\b|\bwith\s+(?:the\s+)?(?:customer|buyer)\s+consent\b|"
    r"\bcustomer\s+agrees\s+otherwise\b",
    re.IGNORECASE,
)
_ANNUAL = re.compile(r"\bannual\b", re.IGNORECASE)
_PRIOR_UNIT = re.compile(r"\bprior\s+unit\s+price\b", re.IGNORECASE)
_CAP_WORDS = re.compile(r"(?:shall\s+)?not\s+exceed|\bcap(?:ped)?\b", re.IGNORECASE)
_PRICE_ADJUST = re.compile(r"\bprice\s+(?:adjustment|increase|change|revision)s?\b", re.IGNORECASE)
_UNAPPLIED_SCHEDULE = re.compile(
    r"changes a schedule, exhibit, or annex",
    re.IGNORECASE,
)
_UNAPPLIED_AMENDMENT = re.compile(r"\bwas not applied(?: in full)?\b", re.IGNORECASE)
_PRICE_OR_CAP_CHANGE = re.compile(
    r"\b(?:unit\s+price|price\s+adjustment|adjustment\s+cap|pricing|section\s+2\.1|section\s+2\.3)\b",
    re.IGNORECASE,
)
_PRICING_SCHEDULE_LINE = re.compile(
    r"\b(?:pricing|price)\s+schedule\b|\bschedule\b[^\n]{0,40}\b(?:pric|unit\s+price|USD|US\$|\$)",
    re.IGNORECASE,
)
_NAMED_PRODUCT = re.compile(r"\bproduct\s+([A-Za-z][A-Za-z0-9-]*)", re.IGNORECASE)
_NEXT_SECTION = re.compile(r"^\s*(?:\d+(?:\.\d+)+\b|[A-Z]\.\s)")
_WRAP_CONTINUATION = re.compile(
    r"^(?:unless|provided|except|subject|if|with|and|or|but|for)\b",
    re.IGNORECASE,
)


class PriceScenarioCitation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    document_name: str
    section: str | None = None
    quote: str


class PriceScenarioResult(BaseModel):
    """Temporary annual price-increase check. Not stored and not an approval."""

    model_config = ConfigDict(extra="forbid")

    determination: Determination
    status: CapStatus | None = None
    reason: str | None = None
    product: str
    proposed_increase_percent: str
    quantity: int | None = None
    contract_unit_price: str | None = None
    proposed_unit_price: str | None = None
    maximum_unit_price: str | None = None
    difference: str | None = None
    cap_percent: str | None = None
    proposed_revenue_increase: str | None = None
    revenue_increase_at_cap: str | None = None
    amount_above_cap: str | None = None
    price_citation: PriceScenarioCitation | None = None
    cap_citation: PriceScenarioCitation | None = None
    assumption_label: str = ASSUMPTION_HEADING
    scenario_note: str = SCENARIO_NOTE
    notice_pointer: str = NOTICE_POINTER
    reliance_record: Literal[False] = False
    approval: Literal[False] = False


def run_price_scenario(
    request: AnalysisRequest,
    *,
    product: str,
    proposed_increase_percent: str | float | int | Decimal,
    quantity: int | None = None,
) -> PriceScenarioResult:
    """Analyze text in memory and return one temporary price-increase scenario."""

    analysis = analyze(request)
    document_texts = [request.base_text, *[text for _name, text, _date in request.amendments]]
    return evaluate_price_scenario(
        analysis,
        product=product,
        proposed_increase_percent=proposed_increase_percent,
        quantity=quantity,
        document_texts=document_texts,
    )


def evaluate_price_scenario(
    analysis: AgreementAnalysis,
    *,
    product: str,
    proposed_increase_percent: str | float | int | Decimal,
    quantity: int | None = None,
    document_texts: list[str] | None = None,
) -> PriceScenarioResult:
    """Evaluate one product scenario from an already-built reading."""

    sku = product.strip()
    increase = _as_percent(proposed_increase_percent)
    base = PriceScenarioResult(
        determination="cannot_be_determined",
        product=sku,
        proposed_increase_percent=_percent_text(increase),
        quantity=quantity,
    )

    schedule_reason = _unapplied_pricing_schedule_reason(analysis.warnings)
    if schedule_reason is not None:
        return base.model_copy(update={"reason": schedule_reason})

    texts = document_texts or []
    price_fact, price_reason = _eligible_unit_price(analysis, sku, texts)
    if price_fact is None:
        return base.model_copy(update={"reason": price_reason})

    cap_fact, cap_reason = _eligible_annual_cap(analysis.facts, sku, texts)
    if cap_fact is None:
        return base.model_copy(update={"reason": cap_reason})

    contract = Decimal(str(price_fact.attributes["unit_price"]))
    cap_percent = Decimal(str(cap_fact.attributes["adjustment_cap_percent"]))
    proposed_exact = contract * (Decimal("1") + increase / Decimal("100"))
    maximum_exact = contract * (Decimal("1") + cap_percent / Decimal("100"))
    proposed = proposed_exact.quantize(_UNIT_PRICE_SCALE, rounding=ROUND_HALF_UP)
    maximum = maximum_exact.quantize(_UNIT_PRICE_SCALE, rounding=ROUND_HALF_UP)
    difference = (proposed_exact - maximum_exact).quantize(_UNIT_PRICE_SCALE, rounding=ROUND_HALF_UP)
    # Compare the stated percents, not the rounded display prices, so 3.0001% still exceeds a 3% cap.
    status: CapStatus = "Within stated cap" if increase <= cap_percent else "Exceeds stated cap"

    update: dict[str, object] = {
        "determination": "supported",
        "status": status,
        "reason": None,
        "contract_unit_price": _format_unit(contract, written=str(price_fact.attributes["unit_price"])),
        "proposed_unit_price": _format_unit(proposed),
        "maximum_unit_price": _format_unit(maximum),
        "difference": _format_unit(difference),
        "cap_percent": str(cap_fact.attributes["adjustment_cap_percent"]),
        "price_citation": _citation(price_fact),
        "cap_citation": _citation(cap_fact),
    }

    if quantity is not None:
        proposed_increase_amount = (contract * (increase / Decimal("100"))).quantize(
            _UNIT_PRICE_SCALE, rounding=ROUND_HALF_UP
        )
        capped_increase_amount = (contract * (cap_percent / Decimal("100"))).quantize(
            _UNIT_PRICE_SCALE, rounding=ROUND_HALF_UP
        )
        proposed_revenue = (proposed_increase_amount * Decimal(quantity)).quantize(
            _REVENUE_SCALE, rounding=ROUND_HALF_UP
        )
        capped_revenue = (capped_increase_amount * Decimal(quantity)).quantize(
            _REVENUE_SCALE, rounding=ROUND_HALF_UP
        )
        above = max(proposed_revenue - capped_revenue, Decimal("0.00")).quantize(
            _REVENUE_SCALE, rounding=ROUND_HALF_UP
        )
        update["proposed_revenue_increase"] = _format_revenue(proposed_revenue)
        update["revenue_increase_at_cap"] = _format_revenue(capped_revenue)
        update["amount_above_cap"] = _format_revenue(above)

    return base.model_copy(update=update)


class UnitPriceReading(NamedTuple):
    """One eligible unit price, or why there is none and the prices behind that."""

    fact: Fact | None
    reason: str = ""
    code: Literal["UNSUPPORTED_SHAPE", "AMBIGUOUS_SHAPE"] | None = None
    cited: tuple[Fact, ...] = ()


def _eligible_unit_price(
    analysis: AgreementAnalysis,
    sku: str,
    document_texts: list[str],
) -> tuple[Fact | None, str]:
    reading = read_unit_price(analysis, sku, document_texts)
    return reading.fact, reading.reason


def read_unit_price(analysis: AgreementAnalysis, sku: str, document_texts: list[str]) -> UnitPriceReading:
    facts = analysis.facts
    named = [
        fact
        for fact in facts
        if fact.operative
        and fact.kind == "fact"
        and fact.attributes.get("sku") == sku
        and "unit_price" in fact.attributes
    ]
    if not named:
        any_for_sku = [
            fact for fact in facts if fact.attributes.get("sku") == sku and "unit_price" in fact.attributes
        ]
        if not any_for_sku and not _sku_appears_in_texts(sku, document_texts, facts):
            raise ValueError(f"Unknown product: {sku}.")
        # Prefer the conditional/tiered warning when that is why the rate was withheld.
        for warning in analysis.warnings:
            if "conditional or tiered pricing" in warning.lower():
                return UnitPriceReading(
                    None,
                    "The stated price is conditional or tiered, so the increase cannot be determined.",
                    "UNSUPPORTED_SHAPE",
                )
        return UnitPriceReading(None, f"No operative unit price was found for product {sku}.", "UNSUPPORTED_SHAPE")

    eligible: list[Fact] = []
    for fact in named:
        currency = fact.attributes.get("currency")
        per_unit = fact.attributes.get("per_unit")
        quote = _clause_text(fact, document_texts)
        if currency != "USD":
            return UnitPriceReading(
                None,
                "The stated price is not an unconditional USD per-unit price, so the increase cannot be determined.",
                "UNSUPPORTED_SHAPE",
                (fact,),
            )
        if per_unit is not True:
            return UnitPriceReading(
                None,
                "The stated price is not an unconditional USD per-unit price, so the increase cannot be determined.",
                "UNSUPPORTED_SHAPE",
                (fact,),
            )
        if quote and _looks_per_thousand(quote):
            return UnitPriceReading(
                None,
                "The stated price is not an unconditional USD per-unit price, so the increase cannot be determined.",
                "UNSUPPORTED_SHAPE",
                (fact,),
            )
        if quote and _CONDITIONAL_CAP.search(quote):
            return UnitPriceReading(
                None,
                "The stated price is conditional or tiered, so the increase cannot be determined.",
                "UNSUPPORTED_SHAPE",
                (fact,),
            )
        eligible.append(fact)

    if len(eligible) != 1:
        return UnitPriceReading(
            None,
            f"More than one operative unit price applies to product {sku}, so the increase cannot be determined.",
            "AMBIGUOUS_SHAPE",
            tuple(eligible),
        )
    return UnitPriceReading(eligible[0])


def _sku_appears_in_texts(sku: str, document_texts: list[str], facts: list[Fact]) -> bool:
    token = re.compile(rf"\b{re.escape(sku)}\b")
    if any(token.search(text) for text in document_texts):
        return True
    return any(
        token.search(fact.statement) or any(token.search(citation.quote) for citation in fact.citations)
        for fact in facts
    )


def _eligible_annual_cap(facts: list[Fact], sku: str, document_texts: list[str]) -> tuple[Fact | None, str]:
    caps = [
        fact
        for fact in facts
        if fact.operative and fact.kind == "fact" and "adjustment_cap_percent" in fact.attributes
    ]
    if not caps:
        return None, "No operative annual price adjustment cap was found, so the increase cannot be determined."

    eligible: list[Fact] = []
    for fact in caps:
        quote = _clause_text(fact, document_texts)
        if not quote:
            return None, "The annual price adjustment cap citation is missing, so the increase cannot be determined."
        if not _ANNUAL.search(quote) or not _PRIOR_UNIT.search(quote) or not _CAP_WORDS.search(quote):
            return (
                None,
                "The cited text is not an unconditional annual cap on the prior unit price, so the increase cannot be determined.",
            )
        if not _PRICE_ADJUST.search(quote) and "adjustment" not in quote.lower():
            return (
                None,
                "The cited text is not an unconditional annual cap on the prior unit price, so the increase cannot be determined.",
            )
        if _CONDITIONAL_CAP.search(quote):
            return (
                None,
                "The stated annual price adjustment cap is conditional, so the increase cannot be determined.",
            )
        named = {match.group(1) for match in _NAMED_PRODUCT.finditer(quote)}
        if named and sku not in named:
            return (
                None,
                f"The annual price adjustment cap does not apply to product {sku}, so the increase cannot be determined.",
            )
        eligible.append(fact)

    if len(eligible) != 1:
        return (
            None,
            "More than one operative annual price adjustment cap applies, so the increase cannot be determined.",
        )
    return eligible[0], ""


def _unapplied_pricing_schedule_reason(warnings: list[str]) -> str | None:
    for warning in warnings:
        if _UNAPPLIED_SCHEDULE.search(warning) and (
            _PRICING_SCHEDULE_LINE.search(warning) or re.search(r"\bpric", warning, re.IGNORECASE)
        ):
            return (
                "A pricing-schedule amendment was not applied, so the increase cannot be determined."
            )
        if _UNAPPLIED_AMENDMENT.search(warning) and _PRICE_OR_CAP_CHANGE.search(warning):
            return (
                "An amendment that changes price or the annual cap was not applied, so the increase cannot be determined."
            )
    return None


def _looks_per_thousand(quote: str) -> bool:
    return bool(re.search(r"\bper\s+thousand\b|\bper\s+1,?000\b", quote, re.IGNORECASE))


def _primary_quote(fact: Fact) -> str:
    return fact.citations[0].quote if fact.citations else ""


def _clause_text(fact: Fact, document_texts: list[str]) -> str:
    """Return the cited sentence plus wrapped continuation lines from the same clause."""

    quote = _primary_quote(fact)
    if not quote:
        return ""
    for text in document_texts:
        start = text.find(quote)
        if start < 0:
            continue
        extra: list[str] = []
        for line in text[start + len(quote) :].splitlines():
            stripped = line.strip()
            if not stripped:
                if extra:
                    break
                continue
            if _NEXT_SECTION.match(stripped):
                break
            if not extra and not stripped[:1].islower() and not _WRAP_CONTINUATION.match(stripped):
                break
            extra.append(stripped)
        if extra:
            return f"{quote} {' '.join(extra)}"
        return quote
    return quote


def _citation(fact: Fact) -> PriceScenarioCitation:
    citation: Citation = fact.citations[0]
    return PriceScenarioCitation(
        document_id=citation.document_id,
        document_name=citation.document_name,
        section=citation.section or fact.section,
        quote=citation.quote,
    )


def _as_percent(value: str | float | int | Decimal) -> Decimal:
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError) as exc:
        raise ValueError("The proposed increase must be a number.") from exc
    if amount.is_nan() or amount.is_infinite():
        raise ValueError("The proposed increase must be a number.")
    if amount < 0 or amount > 100:
        raise ValueError("The proposed increase must be from 0 through 100.")
    return amount


def _percent_text(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _format_unit(amount: Decimal, *, written: str | None = None) -> str:
    if written is not None and amount == Decimal(written):
        return f"USD {written}"
    quantized = amount.quantize(_UNIT_PRICE_SCALE, rounding=ROUND_HALF_UP)
    return f"USD {quantized}"


def _format_revenue(amount: Decimal) -> str:
    quantized = amount.quantize(_REVENUE_SCALE, rounding=ROUND_HALF_UP)
    sign = "-" if quantized < 0 else ""
    absolute = abs(quantized)
    whole, _, fraction = f"{absolute:.2f}".partition(".")
    grouped = f"{int(whole):,}"
    return f"USD {sign}{grouped}.{fraction}"
