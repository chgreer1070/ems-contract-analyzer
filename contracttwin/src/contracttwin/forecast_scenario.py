"""One forecast-reduction scenario outside (or inside) the Firm Period.

This path is temporary and non-persisting. It never saves a reading, never
appends an audit event, and never treats the result as a claim, notice, or
approval. All arithmetic stays here so callers do no money or unit math.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal

from pydantic import BaseModel, ConfigDict

from contracttwin.models import AgreementAnalysis, Citation, Fact
from contracttwin.pipeline import AnalysisRequest, analyze
from contracttwin.precedence import text_blocks, unparsed_amendment_text
from contracttwin.textutil import trailing_number_words
from contracttwin.price_scenario import (
    _NAMED_PRODUCT,
    _NEXT_SECTION,
    _citation as _price_citation,
    _eligible_unit_price,
    _format_revenue,
    _sku_appears_in_texts,
    _unapplied_pricing_schedule_reason,
)

ASSUMPTION_HEADING = 'Assumption — "Your inputs, not from the contract"'
SCENARIO_NOTE = (
    "One reduction to the forecast outside the Firm Period. Forecast revenue "
    "removed and E&O inventory value are separate figures. Not a claim, a notice, "
    "or an approval."
)
NOTICE_POINTER = (
    "E&O notice dates stay on the existing notice calendar. This scenario does not "
    "recalculate notice dates."
)
STANDARD_MATERIALS_LABEL = "Standard materials: not calculated"
STANDARD_MATERIALS_BOTH_INPUTS_NOTE = (
    "Standard materials: both the actual cost and the days between purchase and "
    "the forecast demand date are needed."
)
STANDARD_MATERIALS_WITHIN_FLEX_NOTE = (
    "The reduction does not exceed stated flexibility. Standard materials are not "
    "valued for this scenario."
)
STANDARD_MATERIALS_OUTSIDE_WINDOW_NOTE = (
    "The cited standard-materials purchase-window condition is not met."
)

Determination = Literal["supported", "cannot_be_determined"]
FlexibilityStatus = Literal["Within stated flexibility", "Exceeds stated flexibility"]
StandardMaterialsStatus = Literal[
    "Within the standard-materials purchase window",
    "Outside the standard-materials purchase window",
]
Timing = Literal["outside_firm_period", "inside_firm_period"]

_REVENUE_SCALE = Decimal("0.01")
_COST_SCALE = Decimal("0.01")

_DOWNSIDE = re.compile(r"\breduc(?:e|es|ed|ing|tion)?\b", re.IGNORECASE)
_OUTSIDE_FIRM = re.compile(r"\boutside\s+the\s+firm\s+period\b", re.IGNORECASE)
_UPSIDE_ONLY = re.compile(r"\bupside\b|\bincrease\b|\babove\s+the\b", re.IGNORECASE)
# Customer-side forecast-reduction permission only. Manufacturer/Supplier rights
# are not treated as support for the customer forecast-reduction scenario.
_CUSTOMER_SIDE_PARTY = r"(?:the\s+)?(?:customer|buyer|purchaser)"
_SUPPLIER_SIDE_PARTY = r"(?:the\s+)?(?:manufacturer|supplier|seller|flex|ems(?:\s+provider)?)"
_REDUCE_PERMISSION = (
    r"(?:may|can|shall\s+be\s+(?:entitled|permitted)\s+to|"
    r"is\s+(?:entitled|permitted|allowed)\s+to|"
    r"has\s+(?:the\s+)?right\s+to)\s+reduce"
)
_AFFIRMATIVE_REDUCE = re.compile(
    rf"\b{_CUSTOMER_SIDE_PARTY}\s+{_REDUCE_PERMISSION}\b",
    re.IGNORECASE,
)
_SUPPLIER_REDUCE = re.compile(
    rf"\b{_SUPPLIER_SIDE_PARTY}\s+{_REDUCE_PERMISSION}\b",
    re.IGNORECASE,
)
_NEGATED_REDUCE = re.compile(
    rf"\b{_CUSTOMER_SIDE_PARTY}\s+(?:may\s+not|shall\s+not|cannot|can\s+not|must\s+not|will\s+not|"
    r"is\s+not\s+(?:permitted|entitled|allowed)\s+to|"
    r"not\s+permitted\s+to)\s+reduc(?:e|ing)\b|"
    r"\b(?:no\s+right\s+to|"
    r"prohibited\s+from)\s+reduc(?:e|ing)\b",
    re.IGNORECASE,
)
# Percentages only count when they quantify the customer's reduction grant itself
# (or an equivalent flexibility/reduction allowance phrase). An unrelated percent
# on the same line — e.g. manufacturer safety-stock retention — does not bind.
_PERCENT_CAPTURE = (
    r"(?:(?P<label>[A-Za-z\-]+)\s+percent(?:\s*\((?P<p1>\d+(?:\.\d+)?)\s*%?\))?|"
    r"(?P<p2>\d+(?:\.\d+)?)\s*%)"
)
_CUSTOMER_DOWNWARD_GRANT = (
    r"(?:may|can|shall\s+be\s+(?:entitled|permitted)\s+to|"
    r"is\s+(?:entitled|permitted|allowed)\s+to|"
    r"has\s+(?:the\s+)?right\s+to)\s+"
    r"(?:reduce|decrease|adjust\s+downward)"
)
_CUSTOMER_REDUCTION_BOUND_PERCENT = re.compile(
    rf"\b{_CUSTOMER_SIDE_PARTY}\s+{_CUSTOMER_DOWNWARD_GRANT}\b"
    rf"(?:(?!\.)[\s\S]){{0,160}}?"
    rf"(?:by\s+up\s+to|by|up\s+to)\s+{_PERCENT_CAPTURE}",
    re.IGNORECASE,
)
_FLEXIBILITY_OF_PERCENT = re.compile(
    rf"\bflexibility\b\s+(?:of|at|up\s+to)\s+{_PERCENT_CAPTURE}",
    re.IGNORECASE,
)
_PERCENT_THEN_FLEXIBILITY = re.compile(
    rf"{_PERCENT_CAPTURE}\s+(?:forecast[\s-]*)?flexibility\b",
    re.IGNORECASE,
)
_PERCENT_THEN_REDUCTION = re.compile(
    rf"\b(?:up\s+to\s+)?{_PERCENT_CAPTURE}\s+(?:forecast[\s-]*)?reduction\b",
    re.IGNORECASE,
)
_REDUCTION_OF_PERCENT = re.compile(
    rf"\breduction\b\s+(?:of\s+)?(?:up\s+to\s+)?{_PERCENT_CAPTURE}",
    re.IGNORECASE,
)
# E&O clauses that name a specific flexibility section must bind to that section.
_FLEXIBILITY_SECTION_CITE = re.compile(
    r"(?:flexibility|forecast[\s-]*reduction)[^\n.]{0,80}?\b(?:section|§)\s*"
    r"(?P<section>\d+(?:\.\d+)*)\b|"
    r"\b(?:section|§)\s*(?P<section2>\d+(?:\.\d+)*)\b[^\n.]{0,40}?"
    r"\b(?:flexibility|forecast[\s-]*reduction)\b",
    re.IGNORECASE,
)
# Fail-closed: any conditional / prerequisite connective on the operative grant
# withholds determination. Scope/period qualifiers (outside the Firm Period,
# for product X) are not matched by these patterns.
_CONDITIONAL_FLEX = re.compile(
    r"\bonly\s+if\b|"
    r"\bif\s+and\s+only\s+if\b|"
    r"\bprovided(?:\s*,?\s*however)?(?:\s+that)?\b|"
    r"\bsubject\s+to\b|"
    r"\bconditioned\s+(?:on|upon)\b|"
    r"\bcontingent\s+(?:on|upon)\b|"
    r"\bso\s+long\s+as\b|"
    r"\bas\s+long\s+as\b|"
    r"\bunless\b|"
    r"\bexcept\s+(?:when|if|that|as)\b|"
    r"\bprior\s+(?:written\s+)?(?:notice|consent|approval)\b|"
    r"\bwritten\s+(?:notice|consent|approval)\b|"
    r"\bupon\s+(?:prior\s+)?(?:written\s+)?(?:notice|consent|approval)\b|"
    r"\bat\s+least\b[^\n.]{0,40}?\bdays['’]?\s+(?:prior\s+)?(?:written\s+)?notice\b|"
    r"\brequires?\b|"
    r"\bmutual\s+agreement\b|"
    r"\bonly\s+with\b|"
    r"\bif\s+(?:the\s+)?(?:manufacturer|customer)\s+agrees\b|"
    r"\bwith\s+(?:the\s+)?(?:manufacturer|customer|buyer)\s+consent\b|"
    r"\bmanufacturer\s+agrees\s+otherwise\b|\bcustomer\s+agrees\s+otherwise\b",
    re.IGNORECASE,
)
_UNAPPLIED_SCHEDULE = re.compile(r"changes a schedule, exhibit, or annex", re.IGNORECASE)
_UNAPPLIED_AMENDMENT = re.compile(r"\bwas not applied(?: in full)?\b", re.IGNORECASE)
_FLEX_OR_FORECAST_CHANGE = re.compile(
    r"\b(?:section\s+3\.3|flexibility|forecast\s+schedule|firm\s+period|"
    r"ncnr|forecast)\b",
    re.IGNORECASE,
)
_EO_OR_LIABILITY_CHANGE = re.compile(
    r"\b(?:section\s+4\.1|e\s*&\s*o|excess\s+and\s+obsolete|"
    r"unique\s+materials|finished\s+goods|liability\s+for)\b",
    re.IGNORECASE,
)
_STANDARD_MATERIALS_CHANGE = re.compile(
    r"\b(?:section\s+4\.2|standard[\s-]+materials?|commodity[\s-]+materials?|"
    r"(?:standard|commodity)[\s-]+materials?\s+purchase\s+window|"
    r"purchase\s+window\b(?:[^\n]|\n(?!\n)){0,80}\b(?:standard|commodity)[\s-]+materials?)\b",
    re.IGNORECASE,
)
_FORECAST_SCHEDULE_LINE = re.compile(
    r"\bforecast\s+schedule\b|\bschedule\b[^\n]{0,40}\bforecast\b",
    re.IGNORECASE,
)
_UNIQUE_AT_ACTUAL_COST = re.compile(
    r"\bunique\s+(?:materials?|components?)\s+at\s+"
    r"(?:(?:the\s+|manufacturer'?s\s+)?)?actual\s+cost\b",
    re.IGNORECASE,
)
_FINISHED_AT_CONTRACT_PRICE = re.compile(
    r"\bfinished\s+goods?\s+at\s+(?:the\s+)?contract\s+price\b",
    re.IGNORECASE,
)
_UNIQUE_AT_CONTRACT_PRICE = re.compile(
    r"\bunique\s+(?:materials?|components?)\s+at\s+(?:the\s+)?contract\s+price\b",
    re.IGNORECASE,
)
_FINISHED_AT_ACTUAL_COST = re.compile(
    r"\bfinished\s+goods?\s+at\s+"
    r"(?:(?:the\s+|manufacturer'?s\s+)?)?actual\s+cost\b",
    re.IGNORECASE,
)
_FORECAST_REDUCTION = re.compile(r"\bforecast\s+reduction\b", re.IGNORECASE)
_FLEXIBILITY_REF = re.compile(r"\bflexibility\b", re.IGNORECASE)
_EO_OUTSIDE_FLEXIBILITY = re.compile(
    r"\bforecast\s+reduction\s+outside\s+the\s+(?:stated\s+)?flexibility\b|"
    r"\boutside\s+the\s+(?:stated\s+)?flexibility\b",
    re.IGNORECASE,
)
_EO_WITHIN_FLEXIBILITY = re.compile(
    r"\bforecast\s+reduction\s+within\s+the\s+(?:stated\s+)?flexibility\b|"
    r"\bwithin\s+the\s+(?:stated\s+)?flexibility\b",
    re.IGNORECASE,
)
# Same fail-closed conditional / prerequisite guard as flexibility.
_CONDITIONAL_EO = _CONDITIONAL_FLEX
# Customer-side exposure only. Manufacturer/Supplier/Seller/Flex liability is not
# treated as support for the customer forecast-reduction E&O scenario.
_EO_LIABILITY_VERB = (
    r"(?:shall\s+be\s+liable|is\s+liable|"
    r"shall\s+be\s+responsible|is\s+responsible|"
    r"shall\s+(?:pay|reimburse|purchase)|"
    r"is\s+obligated\s+to\s+(?:pay|reimburse|purchase))"
)
_AFFIRMATIVE_EO_LIABILITY = re.compile(
    rf"\b{_CUSTOMER_SIDE_PARTY}\s+{_EO_LIABILITY_VERB}\b",
    re.IGNORECASE,
)
_SUPPLIER_EO_LIABILITY = re.compile(
    rf"\b{_SUPPLIER_SIDE_PARTY}\s+{_EO_LIABILITY_VERB}\b",
    re.IGNORECASE,
)
_NEGATED_EO_LIABILITY = re.compile(
    rf"\b{_CUSTOMER_SIDE_PARTY}\s+(?:shall\s+not\s+be\s+liable|is\s+not\s+liable|"
    r"shall\s+not\s+be\s+responsible|is\s+not\s+responsible|"
    r"is\s+not\s+obligated\s+to\s+(?:pay|reimburse|purchase))\b|"
    r"\b(?:no\s+liability|"
    r"waives?\b[^\n.]{0,60}\bliability)\b",
    re.IGNORECASE,
)
_SECTION_BOUNDARY = re.compile(
    r"^\s*(?:\d+(?:\.\d+)+\b|\d+\.\s+\S|[A-Z]\.\s)",
)
_SUBSTITUTION_INSTRUCTION = re.compile(
    r"^\s*[A-Z]\.\s+Section\b[\s\S]*\bsubstitut(?:ing|e)\b",
    re.IGNORECASE,
)
_NCNR_PURCHASE = re.compile(
    r"\bshall\s+purchase\s+all\s+ncnr\s+materials\b|"
    r"\bpurchase\s+all\s+ncnr\s+materials\b|"
    r"\bncnr\s+purchase\b",
    re.IGNORECASE,
)
_NCNR_PURCHASE_DEADLINE = re.compile(
    r"\bpurchase\b.{0,100}\b(?:within|after|of)\b|"
    r"\b(?:within|after)\b.{0,40}\b(?:cancellation|termination)\b",
    re.IGNORECASE | re.DOTALL,
)
_FIRM_PERIOD_MENTION = re.compile(r"\bfirm\s+period\b", re.IGNORECASE)
_STANDARD_MATERIALS = re.compile(r"\b(?:standard|commodity)[\s-]+materials?\b", re.IGNORECASE)
# Harborline §4.2 form only: customer liability for E&O standard materials when
# purchased within N days of the forecast demand date. Extra conditions, other
# reference dates, and non-day units are outside this allowlist.
_STANDARD_MATERIALS_WINDOW_DAYS = (
    r"(?:(?P<label>[A-Za-z\-]+)\s+\((?P<d1>\d+)\)\s+days?|(?P<d2>\d+)\s+days?)"
)
_SUPPORTED_STANDARD_MATERIALS = re.compile(
    # Heading may be "4.2 Standard Materials." or the title alone after section split.
    rf"^(?:(?:\d+(?:\.\d+)*\s+)?Standard\s+Materials\.\s+)?"
    rf"{_CUSTOMER_SIDE_PARTY}\s+{_EO_LIABILITY_VERB}\s+"
    rf"for\s+(?:Excess\s+and\s+Obsolete\s+)?standard\s+materials?\s+"
    rf"only\s+when\s+those\s+materials\s+were\s+purchased\s+within\s+"
    rf"{_STANDARD_MATERIALS_WINDOW_DAYS}\s+"
    rf"of\s+the\s+forecast\s+demand\s+date\.?\s*$",
    re.IGNORECASE,
)
# Affirmative and negated liability both count as operative standard-materials
# screening so a second "shall not be liable" section cannot be ignored.
_STANDARD_MATERIALS_LIABILITY_VERB = (
    rf"(?:{_EO_LIABILITY_VERB}|"
    r"shall\s+not\s+be\s+liable|is\s+not\s+liable|"
    r"shall\s+not\s+be\s+responsible|is\s+not\s+responsible|"
    r"is\s+not\s+obligated\s+to\s+(?:pay|reimburse|purchase))"
)
_STANDARD_MATERIALS_LIABILITY_MENTION = re.compile(
    rf"\b(?:{_CUSTOMER_SIDE_PARTY}|{_SUPPLIER_SIDE_PARTY})\s+{_STANDARD_MATERIALS_LIABILITY_VERB}\b"
    rf"(?:(?!\n\n)[\s\S]){{0,240}}?"
    rf"\bstandard\s+materials?\b|"
    rf"\bstandard\s+materials?\b"
    rf"(?:(?!\n\n)[\s\S]){{0,240}}?"
    rf"\b(?:{_CUSTOMER_SIDE_PARTY}|{_SUPPLIER_SIDE_PARTY})\s+{_STANDARD_MATERIALS_LIABILITY_VERB}\b",
    re.IGNORECASE,
)
# Exclusion / negation that does not use a party + verb pair still counts as an
# operative standard-materials clause so a second exception section cannot be ignored.
_STANDARD_MATERIALS_EXCLUSION_PHRASE = (
    r"(?:shall\s+not\s+be\s+liable|is\s+not\s+liable|"
    r"shall\s+not\s+be\s+responsible|is\s+not\s+responsible|"
    r"is\s+not\s+obligated\s+to\s+(?:pay|reimburse|purchase)|"
    r"not\s+liable|no\s+liability|"
    r"exclud(?:e|es|ed|ing)|exclusion|"
    r"waives?\b[^\n.]{0,40}\bliability|waiv(?:ed|er)|"
    r"liabilit(?:y|ies)|prior\s+(?:written\s+)?approval|subject\s+to)"
)
_STANDARD_MATERIALS_EXCLUSION_MENTION = re.compile(
    rf"\b{_STANDARD_MATERIALS_EXCLUSION_PHRASE}\b"
    rf"(?:(?!\n\n)[\s\S]){{0,240}}?"
    rf"\bstandard\s+materials?\b|"
    rf"\bstandard\s+materials?\b"
    rf"(?:(?!\n\n)[\s\S]){{0,240}}?"
    rf"\b{_STANDARD_MATERIALS_EXCLUSION_PHRASE}\b",
    re.IGNORECASE,
)

_APPROVAL_DEPENDENCY = re.compile(r"\b(?:approv\w*|authoriz\w*|consent\w*)\b", re.IGNORECASE)

# Strict Firm Period duration allowlist. Extracted ncnr_days alone is not enough:
# a post-cancellation NCNR purchase deadline also carries that attribute and must
# never bind as the forecast's firm / non-cancellable window.
_DAYS_LITERAL = r"(?:[A-Za-z\-]+\s+\(\d+\)\s+days?|\d+\s+days?)"
_SUPPORTED_FIRM_PERIOD_DEFINITION = re.compile(
    rf'"\s*firm\s+period\s*"\s*means\b'
    rf"(?:(?!\n\n)[\s\S]){{0,240}}?"
    rf"\bfirst\b"
    rf"(?:(?!\n\n)[\s\S]){{0,80}}?"
    rf"{_DAYS_LITERAL}"
    rf"(?:(?!\n\n)[\s\S]){{0,160}}?"
    rf"\bforecast\b",
    re.IGNORECASE,
)
_SUPPORTED_FIRM_PERIOD_OPERATIVE = re.compile(
    rf"\bfirst\b"
    rf"(?:(?!\n\n)[\s\S]){{0,80}}?"
    rf"{_DAYS_LITERAL}"
    rf"(?:(?!\n\n)[\s\S]){{0,120}}?"
    rf"\b(?:each\s+)?(?:rolling\s+)?forecast\b"
    rf"(?:(?!\n\n)[\s\S]){{0,160}}?"
    rf"\b(?:non[\s-]?cancellable|non[\s-]?returnable|ncnr)\b",
    re.IGNORECASE,
)

# Reduction % may only apply to the scenario forecast when unadorned or when the
# denominator is an allowed current-forecast qualifier followed immediately by
# clause punctuation or "without ...". Trailing modifiers and calculated/based/
# measured-against phrases fail closed.
_BASELINE_CONNECTIVE = re.compile(
    r"^\s+(?:of|calculated\s+against|based\s+on|measured\s+against)\s+(?:the\s+)?",
    re.IGNORECASE,
)
_SUPPORTED_REDUCTION_BASELINE = re.compile(
    r"^(?:"
    r"then[\s-]?current\s+rolling\s+forecast|"
    r"then[\s-]?current\s+forecast|"
    r"current\s+forecast|"
    r"submitted\s+forecast|"
    r"rolling\s+forecast|"
    r"forecast"
    r")\b",
    re.IGNORECASE,
)
_BASELINE_TRAILER = re.compile(
    r"^\s*(?:$|[.,;:]|without\b)",
    re.IGNORECASE,
)


class ForecastScenarioCitation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    document_name: str
    section: str | None = None
    quote: str


class ForecastScenarioResult(BaseModel):
    """Temporary forecast-reduction check. Not stored and not an approval."""

    model_config = ConfigDict(extra="forbid")

    determination: Determination
    status: FlexibilityStatus | None = None
    reason: str | None = None
    product: str
    forecast_units: str
    proposed_reduction_units: str
    timing: Timing
    firm_period_days: int | None = None
    flexibility_percent: str | None = None
    allowed_reduction_units: str | None = None
    reduction_within_flexibility: str | None = None
    reduction_beyond_flexibility: str | None = None
    remaining_forecast_units: str | None = None
    contract_unit_price: str | None = None
    forecast_revenue_removed: str | None = None
    revenue_beyond_flexibility: str | None = None
    unique_materials_value: str | None = None
    finished_goods_value: str | None = None
    combined_eo_value: str | None = None
    eo_trigger_met: bool | None = None
    eo_trigger_note: str | None = None
    standard_materials_note: str | None = None
    standard_materials_status: StandardMaterialsStatus | None = None
    standard_materials_window_days: int | None = None
    standard_materials_value: str | None = None
    standard_materials_withheld_reason: str | None = None
    price_withheld_reason: str | None = None
    eo_withheld_reason: str | None = None
    flexibility_citation: ForecastScenarioCitation | None = None
    firm_period_citation: ForecastScenarioCitation | None = None
    ncnr_purchase_citation: ForecastScenarioCitation | None = None
    price_citation: ForecastScenarioCitation | None = None
    eo_citation: ForecastScenarioCitation | None = None
    standard_materials_citation: ForecastScenarioCitation | None = None
    assumption_label: str = ASSUMPTION_HEADING
    scenario_note: str = SCENARIO_NOTE
    notice_pointer: str = NOTICE_POINTER
    reliance_record: Literal[False] = False
    approval: Literal[False] = False


def run_forecast_scenario(
    request: AnalysisRequest,
    *,
    product: str,
    forecast_units: str | int | Decimal,
    proposed_reduction_units: str | int | Decimal,
    timing: Timing,
    unique_materials_actual_cost_usd: str | int | Decimal | None = None,
    finished_goods_units: int | None = None,
    standard_materials_actual_cost_usd: str | int | Decimal | None = None,
    purchase_to_demand_days: str | int | None = None,
) -> ForecastScenarioResult:
    """Analyze text in memory and return one temporary forecast-reduction scenario."""

    analysis = analyze(request)
    document_texts = [request.base_text, *[text for _name, text, _date in request.amendments]]
    return evaluate_forecast_scenario(
        analysis,
        product=product,
        forecast_units=forecast_units,
        proposed_reduction_units=proposed_reduction_units,
        timing=timing,
        unique_materials_actual_cost_usd=unique_materials_actual_cost_usd,
        finished_goods_units=finished_goods_units,
        standard_materials_actual_cost_usd=standard_materials_actual_cost_usd,
        purchase_to_demand_days=purchase_to_demand_days,
        document_texts=document_texts,
    )


def evaluate_forecast_scenario(
    analysis: AgreementAnalysis,
    *,
    product: str,
    forecast_units: str | int | Decimal,
    proposed_reduction_units: str | int | Decimal,
    timing: Timing,
    unique_materials_actual_cost_usd: str | int | Decimal | None = None,
    finished_goods_units: int | None = None,
    standard_materials_actual_cost_usd: str | int | Decimal | None = None,
    purchase_to_demand_days: str | int | None = None,
    document_texts: list[str] | None = None,
) -> ForecastScenarioResult:
    """Evaluate one forecast-reduction scenario from an already-built reading."""

    sku = product.strip()
    forecast = _as_positive_whole_units(forecast_units, label="forecast")
    reduction = _as_positive_whole_units(proposed_reduction_units, label="reduction")
    if reduction > forecast:
        raise ValueError("The proposed reduction cannot be greater than the forecast.")
    if timing not in ("outside_firm_period", "inside_firm_period"):
        raise ValueError("Choose whether the reduction is outside or inside the Firm Period.")

    unique_cost = _optional_unique_cost(unique_materials_actual_cost_usd)
    finished_goods = _optional_finished_goods(finished_goods_units, reduction=reduction)
    unique_supplied = unique_materials_actual_cost_usd is not None and str(unique_materials_actual_cost_usd).strip() != ""
    finished_supplied = finished_goods_units is not None
    standard_cost = _optional_standard_materials_cost(standard_materials_actual_cost_usd)
    purchase_days = _optional_purchase_to_demand_days(purchase_to_demand_days)
    standard_cost_supplied = (
        standard_materials_actual_cost_usd is not None
        and str(standard_materials_actual_cost_usd).strip() != ""
    )
    purchase_days_supplied = purchase_to_demand_days is not None and str(purchase_to_demand_days).strip() != ""

    base = ForecastScenarioResult(
        determination="cannot_be_determined",
        product=sku,
        forecast_units=_units_text(forecast),
        proposed_reduction_units=_units_text(reduction),
        timing=timing,
    )

    texts = document_texts or []

    # Forecast-flexibility terms are checked before the product so a contract with
    # no supported flexibility still returns "Cannot be determined" even when it
    # names no product.
    schedule_reason = _unapplied_flexibility_reason(analysis.warnings)
    if schedule_reason is not None:
        return base.model_copy(update={"reason": schedule_reason})
    firm_stale = _unapplied_section_reason(
        analysis.warnings,
        _operative_attribute_sections(analysis, "ncnr_days"),
        label="the Firm Period",
        outcome="the reduction cannot be determined",
    )
    if firm_stale is not None:
        return base.model_copy(update={"reason": firm_stale})
    flex_stale = _unapplied_section_reason(
        analysis.warnings,
        _operative_attribute_sections(analysis, "flexibility_percent"),
        label="forecast-reduction flexibility",
        outcome="the reduction cannot be determined",
    )
    if flex_stale is not None:
        return base.model_copy(update={"reason": flex_stale})

    flex_fact, flex_reason = _eligible_flexibility(analysis, texts)
    if flex_fact is None:
        return base.model_copy(update={"reason": flex_reason})

    firm_fact, firm_days, firm_reason = _eligible_firm_period(
        analysis.facts,
        analysis=analysis,
        document_texts=texts,
    )
    if firm_fact is None:
        return base.model_copy(update={"reason": firm_reason})

    flex_citation = _scenario_citation(flex_fact)
    firm_citation = _scenario_citation(firm_fact)
    ncnr_citation = _ncnr_purchase_citation(analysis)

    # Product eligibility only after flexibility and firm-period terms exist.
    # Inside-Firm-Period timing still needs the selected product so Firm Period
    # statements scoped to other SKUs are not treated as contradictions.
    if not _sku_appears_in_texts(sku, texts, analysis.facts) and not any(
        fact.attributes.get("sku") == sku for fact in analysis.facts
    ):
        raise ValueError(f"Unknown product: {sku}.")

    # A product-scoped flexibility / Firm Period clause must cover the selected product.
    # Agreement-wide Harborline §3.3 / §3.1 names no product and still applies.
    flex_fact, flex_reason = _eligible_flexibility(analysis, texts, sku=sku)
    if flex_fact is None:
        return base.model_copy(update={"reason": flex_reason})
    flex_citation = _scenario_citation(flex_fact)

    firm_fact, firm_days, firm_reason = _eligible_firm_period(
        analysis.facts,
        sku=sku,
        analysis=analysis,
        document_texts=texts,
    )
    if firm_fact is None:
        return base.model_copy(update={"reason": firm_reason})
    firm_citation = _scenario_citation(firm_fact)

    if timing == "inside_firm_period":
        reason = (
            f"A reduction inside the Firm Period cannot be determined from the cited "
            f"{firm_days}-day Firm Period"
        )
        if ncnr_citation is not None:
            reason += " and the NCNR purchase clause"
        reason += ". No units or dollars are calculated for this timing."
        return base.model_copy(
            update={
                "reason": reason,
                "firm_period_days": firm_days,
                "flexibility_percent": str(flex_fact.attributes["flexibility_percent"]),
                "flexibility_citation": flex_citation,
                "firm_period_citation": firm_citation,
                "ncnr_purchase_citation": ncnr_citation,
            }
        )

    flexibility = Decimal(str(flex_fact.attributes["flexibility_percent"]))
    allowed = forecast * (flexibility / Decimal("100"))
    within = min(reduction, allowed)
    beyond = reduction - within
    remaining = forecast - reduction
    # Compare exact values before any display formatting.
    status: FlexibilityStatus = (
        "Within stated flexibility" if reduction <= allowed else "Exceeds stated flexibility"
    )

    update: dict[str, object] = {
        "determination": "supported",
        "status": status,
        "reason": None,
        "firm_period_days": firm_days,
        "flexibility_percent": str(flex_fact.attributes["flexibility_percent"]),
        "allowed_reduction_units": _units_text(allowed),
        "reduction_within_flexibility": _units_text(within),
        "reduction_beyond_flexibility": _units_text(beyond),
        "remaining_forecast_units": _units_text(remaining),
        "flexibility_citation": flex_citation,
        "firm_period_citation": firm_citation,
        "ncnr_purchase_citation": ncnr_citation,
    }

    price_fact, price_reason = _try_unit_price(analysis, sku, texts)
    unit_price: Decimal | None = None
    if price_fact is None:
        update["price_withheld_reason"] = price_reason
    else:
        unit_price = Decimal(str(price_fact.attributes["unit_price"]))
        update["contract_unit_price"] = (
            f"USD {price_fact.attributes['unit_price']}"
            if unit_price == Decimal(str(price_fact.attributes["unit_price"]))
            else f"USD {unit_price}"
        )
        update["price_citation"] = _scenario_citation_from_price(_price_citation(price_fact))
        revenue_removed = (reduction * unit_price).quantize(_REVENUE_SCALE, rounding=ROUND_HALF_UP)
        beyond_revenue = (beyond * unit_price).quantize(_REVENUE_SCALE, rounding=ROUND_HALF_UP)
        update["forecast_revenue_removed"] = _format_revenue(revenue_removed)
        update["revenue_beyond_flexibility"] = _format_revenue(beyond_revenue)

    eo_section, eo_reason = _eligible_eo_clause(
        analysis,
        texts,
        sku=sku,
        flexibility_section=flex_fact.section,
    )

    if status == "Within stated flexibility":
        update["eo_trigger_met"] = False
        update["eo_trigger_note"] = (
            "The cited E&O trigger is not met by this reduction because the reduction "
            "is within the stated flexibility. Inventory is not valued under that clause "
            "for this scenario."
        )
        if eo_section is not None:
            update["eo_citation"] = _eo_scenario_citation(eo_section, analysis, texts)
        # Never value inventory under Section 4.1 when within flexibility.
        # Never say the customer owes nothing.
    else:
        if eo_section is None:
            update["eo_withheld_reason"] = eo_reason
            update["eo_trigger_met"] = False
        else:
            update["eo_trigger_met"] = True
            update["eo_citation"] = _eo_scenario_citation(eo_section, analysis, texts)
            if unique_supplied:
                assert unique_cost is not None
                update["unique_materials_value"] = _format_revenue(unique_cost)
            if finished_supplied:
                assert finished_goods is not None
                if unit_price is None:
                    # Keep the unit split; withhold finished-goods dollars with the price reason.
                    update["eo_withheld_reason"] = (
                        update.get("price_withheld_reason")
                        or "Finished goods cannot be valued without an eligible USD unit price."
                    )
                else:
                    finished_value = (Decimal(finished_goods) * unit_price).quantize(
                        _REVENUE_SCALE, rounding=ROUND_HALF_UP
                    )
                    update["finished_goods_value"] = _format_revenue(finished_value)
                    if unique_supplied:
                        assert unique_cost is not None
                        combined = (unique_cost + finished_value).quantize(
                            _REVENUE_SCALE, rounding=ROUND_HALF_UP
                        )
                        update["combined_eo_value"] = _format_revenue(combined)

    # Standard-materials value is never folded into unique/finished/combined E&O or
    # forecast revenue. It does not depend on unit price.
    update.update(
        _standard_materials_result(
            analysis,
            texts,
            sku=sku,
            flexibility_status=status,
            cost_supplied=standard_cost_supplied,
            days_supplied=purchase_days_supplied,
            standard_cost=standard_cost,
            purchase_days=purchase_days,
        )
    )

    return base.model_copy(update=update)


def _eligible_flexibility(
    analysis: AgreementAnalysis,
    document_texts: list[str],
    sku: str | None = None,
) -> tuple[Fact | None, str]:
    candidates = [
        fact
        for fact in analysis.facts
        if fact.operative and fact.kind == "fact" and "flexibility_percent" in fact.attributes
    ]
    if not candidates:
        return (
            None,
            "No operative downside forecast-reduction flexibility outside the Firm Period was found, "
            "so the reduction cannot be determined.",
        )

    texts_by_id = _document_texts_by_id(analysis, document_texts)
    eligible: list[Fact] = []
    scoped_away = False
    rejected_reason: str | None = None
    for fact in candidates:
        quote = _flexibility_evaluation_text(fact, analysis, document_texts, texts_by_id)
        if not quote:
            return (
                None,
                "The forecast-flexibility citation is missing, so the reduction cannot be determined.",
            )
        if _UPSIDE_ONLY.search(quote) and not _DOWNSIDE.search(quote):
            continue
        if not _DOWNSIDE.search(quote) or not _OUTSIDE_FIRM.search(quote):
            continue
        if (
            _NEGATED_REDUCE.search(quote)
            or _SUPPLIER_REDUCE.search(quote)
            or not _AFFIRMATIVE_REDUCE.search(quote)
        ):
            rejected_reason = (
                "The cited forecast-flexibility clause does not affirmatively grant the customer a "
                "right to reduce the forecast, so the reduction cannot be determined."
            )
            continue
        # Product scope before conditional rejection so another product's
        # conditional clause cannot block an independently supported grant.
        if sku is not None:
            named = {match.group(1) for match in _NAMED_PRODUCT.finditer(quote)}
            if named and sku not in named:
                scoped_away = True
                continue
        if _CONDITIONAL_FLEX.search(quote):
            rejected_reason = (
                "The stated forecast-reduction flexibility is conditional, so the reduction cannot be determined."
            )
            continue
        percent = _normalize_percent_text(str(fact.attributes["flexibility_percent"]))
        if percent not in _bound_customer_reduction_percents(quote):
            rejected_reason = (
                "The cited percentage is not bound to the customer's forecast-reduction grant, "
                "so the reduction cannot be determined."
            )
            continue
        if not _reduction_percent_uses_supported_baseline(quote, percent):
            rejected_reason = (
                "The cited reduction percentage is stated against a forecast baseline that is not "
                "the current scenario forecast, so the reduction cannot be determined."
            )
            if sku is None:
                named = {match.group(1) for match in _NAMED_PRODUCT.finditer(quote)}
                if named:
                    # Product-scoped unsupported baseline waits for the SKU-aware
                    # pass so another product's wording cannot block existence.
                    continue
            # An applicable (or agreement-wide) grant whose denominator cannot be
            # evaluated must withhold even if another grant would otherwise bind.
            return None, rejected_reason
        eligible.append(fact)

    if not eligible:
        # Prefer a product-matched rejection (e.g. conditional) over "does not apply"
        # when another product's clause only set scoped_away.
        if rejected_reason is not None:
            return None, rejected_reason
        if scoped_away and sku is not None:
            return (
                None,
                f"The stated forecast-reduction flexibility does not apply to product {sku}, "
                "so the reduction cannot be determined.",
            )
        return (
            None,
            "No operative downside forecast-reduction flexibility outside the Firm Period was found, "
            "so the reduction cannot be determined.",
        )
    if len(eligible) != 1:
        if sku is None:
            # Existence check only. Uniqueness waits for the product-aware pass so
            # separate per-product flexibility clauses are not rejected early.
            return eligible[0], ""
        return (
            None,
            "More than one operative downside forecast-reduction flexibility applies, "
            "so the reduction cannot be determined.",
        )
    return eligible[0], ""


def _prefer_firm_period(facts: list[Fact]) -> Fact:
    # Prefer a Firm Period definition or section that states the days clearly.
    return sorted(
        facts,
        key=lambda fact: (
            0 if fact.section in {"1.2", "3.1"} else 1,
            fact.section or "",
        ),
    )[0]


def _firm_period_evaluation_text(
    fact: Fact,
    analysis: AgreementAnalysis,
    document_texts: list[str],
    texts_by_id: dict[str, str],
) -> str:
    """Text used to decide Firm Period product scope.

    Prefer the conformed operative section body so a word-substituted day count
    keeps the product scope from the underlying clause, not the amendment
    instruction. Citations on the fact remain unchanged for response provenance.
    """

    if fact.section:
        for section in analysis.operative_sections:
            if not section.operative or section.section != fact.section:
                continue
            wrapped = _conformed_section_evaluation_text(
                section,
                analysis,
                document_texts,
                texts_by_id,
            )
            if wrapped:
                return wrapped
    return _primary_quote(fact) or fact.statement


def _firm_period_named_products(
    fact: Fact,
    *,
    analysis: AgreementAnalysis | None = None,
    document_texts: list[str] | None = None,
    texts_by_id: dict[str, str] | None = None,
) -> set[str]:
    if analysis is not None and document_texts is not None:
        by_id = texts_by_id or _document_texts_by_id(analysis, document_texts)
        quote = _firm_period_evaluation_text(fact, analysis, document_texts, by_id)
    else:
        quote = _primary_quote(fact) or fact.statement
    return {match.group(1) for match in _NAMED_PRODUCT.finditer(quote)}


def _eligible_firm_period(
    facts: list[Fact],
    sku: str | None = None,
    *,
    analysis: AgreementAnalysis | None = None,
    document_texts: list[str] | None = None,
) -> tuple[Fact | None, int | None, str]:
    candidates = [
        fact
        for fact in facts
        if fact.operative and fact.kind == "fact" and "ncnr_days" in fact.attributes
    ]
    if not candidates:
        return (
            None,
            None,
            "No operative Firm Period was found, so the reduction cannot be determined.",
        )

    texts_by_id = (
        _document_texts_by_id(analysis, document_texts)
        if analysis is not None and document_texts is not None
        else None
    )

    applicable: list[Fact] = []
    scoped_away = False
    shape_rejected = False
    unsupported_firm_statement = False
    for fact in candidates:
        if analysis is not None and document_texts is not None:
            by_id = texts_by_id or {}
            quote = _firm_period_evaluation_text(fact, analysis, document_texts, by_id)
        else:
            quote = _primary_quote(fact) or fact.statement
        named = _firm_period_named_products(
            fact,
            analysis=analysis,
            document_texts=document_texts,
            texts_by_id=texts_by_id,
        )
        if sku is not None and named and sku not in named:
            scoped_away = True
            continue
        if _supported_firm_period_shape(quote):
            applicable.append(fact)
            continue
        # Purchase deadlines share ncnr_days but are not Firm Period duration.
        if _NCNR_PURCHASE.search(quote) or _NCNR_PURCHASE_DEADLINE.search(quote):
            shape_rejected = True
            continue
        if _FIRM_PERIOD_MENTION.search(quote) or re.search(r"\bNCNR\s+commitment\b", quote, re.I):
            if sku is None and named:
                # Product-scoped unsupported Firm Period waits for the SKU-aware
                # pass so another product's wording cannot block existence.
                continue
            # Unsupported but applicable Firm Period wording must not be dropped
            # in favor of a remaining supported shape.
            unsupported_firm_statement = True
            continue
        shape_rejected = True

    if unsupported_firm_statement:
        return (
            None,
            None,
            "An operative Firm Period statement is not in a supported clause shape, "
            "so the reduction cannot be determined.",
        )

    if sku is None:
        # Existence check: agreement-wide Firm Periods must agree. Product-scoped
        # disagreements wait for the product-aware pass (same pattern as flexibility).
        unscoped = [
            fact
            for fact in applicable
            if not _firm_period_named_products(
                fact,
                analysis=analysis,
                document_texts=document_texts,
                texts_by_id=texts_by_id,
            )
        ]
        if unscoped:
            values = {int(fact.attributes["ncnr_days"]) for fact in unscoped}
            if len(values) != 1:
                return (
                    None,
                    None,
                    "The operative Firm Period statements disagree, so the reduction cannot be determined.",
                )
            preferred = _prefer_firm_period(unscoped)
            return preferred, next(iter(values)), ""
        if applicable:
            preferred = _prefer_firm_period(applicable)
            return preferred, int(preferred.attributes["ncnr_days"]), ""
        if shape_rejected:
            return (
                None,
                None,
                "No operative Firm Period duration was found in a supported clause shape, "
                "so the reduction cannot be determined.",
            )
        return (
            None,
            None,
            "No operative Firm Period was found, so the reduction cannot be determined.",
        )

    if not applicable:
        if scoped_away:
            return (
                None,
                None,
                f"The operative Firm Period does not apply to product {sku}, "
                "so the reduction cannot be determined.",
            )
        if shape_rejected:
            return (
                None,
                None,
                "No operative Firm Period duration was found in a supported clause shape, "
                "so the reduction cannot be determined.",
            )
        return (
            None,
            None,
            "No operative Firm Period was found, so the reduction cannot be determined.",
        )

    values = {int(fact.attributes["ncnr_days"]) for fact in applicable}
    if len(values) != 1:
        return (
            None,
            None,
            "The operative Firm Period statements disagree, so the reduction cannot be determined.",
        )
    preferred = _prefer_firm_period(applicable)
    return preferred, next(iter(values)), ""


def _eligible_eo_clause(
    analysis: AgreementAnalysis,
    document_texts: list[str],
    sku: str | None = None,
    flexibility_section: str | None = None,
):
    """Bind E&O inventory dollars only on the supported liability clause shape.

    Supported shape (all required): affirmative customer liability; unique materials
    at actual cost; finished goods at contract price; trigger on forecast reduction
    outside stated flexibility; no conditional / prerequisite connective; product
    and cited flexibility-section scope when named.
    """

    eo_sections = {
        section.section
        for section in analysis.operative_sections
        if section.operative
        and section.section
        and _EO_OR_LIABILITY_CHANGE.search(section.title or "")
        # Standard-materials purchase-window clauses (Harborline §4.2) also mention
        # Excess and Obsolete, but an unapplied §4.2 amendment must not withhold
        # unique/finished-goods E&O dollars under §4.1.
        and not _is_standard_materials_only_clause(section.title or "")
    }
    stale_eo = _unapplied_eo_reason(analysis.warnings, eo_sections)
    if stale_eo is not None:
        return None, stale_eo
    texts_by_id = _document_texts_by_id(analysis, document_texts)
    matches = []
    rejected_reason: str | None = None
    scoped_away = False
    for section in analysis.operative_sections:
        if not section.operative:
            continue
        text = _conformed_section_evaluation_text(
            section,
            analysis,
            document_texts,
            texts_by_id,
        )
        if not (
            _FORECAST_REDUCTION.search(text)
            and _FLEXIBILITY_REF.search(text)
        ):
            continue
        if _UNIQUE_AT_CONTRACT_PRICE.search(text) or _FINISHED_AT_ACTUAL_COST.search(text):
            rejected_reason = (
                "The cited E&O clause does not bind unique materials to actual cost and finished "
                "goods to the contract price, so E&O inventory value cannot be determined."
            )
            continue
        if not (
            _UNIQUE_AT_ACTUAL_COST.search(text)
            and _FINISHED_AT_CONTRACT_PRICE.search(text)
        ):
            continue
        if _NEGATED_EO_LIABILITY.search(text) or _SUPPLIER_EO_LIABILITY.search(text) or (
            not _AFFIRMATIVE_EO_LIABILITY.search(text)
        ):
            rejected_reason = (
                "The cited E&O clause does not affirmatively assign customer liability for unique "
                "materials and finished goods, so E&O inventory value cannot be determined."
            )
            continue
        if _EO_WITHIN_FLEXIBILITY.search(text) or not _EO_OUTSIDE_FLEXIBILITY.search(text):
            rejected_reason = (
                "The cited E&O clause does not trigger on a forecast reduction outside stated "
                "flexibility, so E&O inventory value cannot be determined."
            )
            continue
        if _CONDITIONAL_EO.search(text):
            rejected_reason = (
                "The cited E&O clause is conditional, so E&O inventory value cannot be determined."
            )
            continue
        cited_flex_sections = _cited_flexibility_sections(text)
        if (
            cited_flex_sections
            and flexibility_section is not None
            and flexibility_section not in cited_flex_sections
        ):
            cited = ", ".join(sorted(cited_flex_sections))
            rejected_reason = (
                f"The cited E&O clause references flexibility in Section {cited} rather than "
                f"the selected Section {flexibility_section}, so E&O inventory value cannot be determined."
            )
            continue
        if sku is not None:
            named = {match.group(1) for match in _NAMED_PRODUCT.finditer(text)}
            if named and sku not in named:
                scoped_away = True
                continue
        matches.append(section)
    if not matches:
        if scoped_away and sku is not None:
            return (
                None,
                f"The cited E&O clause does not apply to product {sku}, "
                "so E&O inventory value cannot be determined.",
            )
        return (
            None,
            rejected_reason
            or (
                "No operative E&O clause matching unique materials at actual cost and finished goods "
                "at the contract price for a forecast reduction outside stated flexibility was found, "
                "so E&O inventory value cannot be determined."
            ),
        )
    if len(matches) != 1:
        return (
            None,
            "More than one operative E&O inventory-valuation clause applies, "
            "so E&O inventory value cannot be determined.",
        )
    return matches[0], ""


def _section_continuation_lines(remainder: str) -> list[str]:
    """Read continuation lines until the next section boundary or blank gap."""

    extra: list[str] = []
    for line in remainder.splitlines():
        stripped = line.strip()
        if not stripped:
            if extra:
                break
            continue
        if _SECTION_BOUNDARY.match(stripped) or _NEXT_SECTION.match(stripped):
            break
        extra.append(stripped)
    return extra


def _wrapped_section_text(
    title: str,
    document_texts: list[str],
    *,
    document_id: str | None = None,
    texts_by_id: dict[str, str] | None = None,
) -> str:
    """Return the section title plus the rest of that section's body.

    Ordinary capitalized clause bodies under a standalone numbered heading are
    included. Reading stops at the next numbered section, lettered instruction,
    or a blank line after body text has started.

    When ``document_id`` is set, only that document is searched so a reused
    heading in a replacement amendment is not confused with the base text.
    A conformed/synthesized title that is absent from the named document is
    returned as-is (no cross-document fallback).
    """

    if not title:
        return ""
    if document_id is not None and texts_by_id is not None:
        text = texts_by_id.get(document_id, "")
        if text:
            start = text.find(title)
            if start >= 0:
                extra = _section_continuation_lines(text[start + len(title) :])
                if extra:
                    return f"{title} {' '.join(extra)}"
                return title
        return title
    for text in document_texts:
        start = text.find(title)
        if start < 0:
            continue
        extra = _section_continuation_lines(text[start + len(title) :])
        if extra:
            return f"{title} {' '.join(extra)}"
        return title
    return title


def _full_clause_text(
    fact: Fact,
    document_texts: list[str],
    *,
    texts_by_id: dict[str, str] | None = None,
) -> str:
    """Return the cited sentence plus the rest of that section's body.

    Unlike price-scenario clause wrapping, a capitalized restriction on the next
    line of the same section is included so flexibility conditions are visible.
    Continuations are read from the citation's source document when known.
    """

    quote = _primary_quote(fact)
    if not quote:
        return ""
    if fact.citations and texts_by_id is not None:
        citation = fact.citations[0]
        text = texts_by_id.get(citation.document_id, "")
        if text:
            start = text.find(quote)
            if start >= 0:
                extra = _section_continuation_lines(text[start + len(quote) :])
                if extra:
                    return f"{quote} {' '.join(extra)}"
                return quote
        return quote
    for text in document_texts:
        start = text.find(quote)
        if start < 0:
            continue
        extra = _section_continuation_lines(text[start + len(quote) :])
        if extra:
            return f"{quote} {' '.join(extra)}"
        return quote
    return quote


def _is_substitution_instruction(quote: str) -> bool:
    return bool(_SUBSTITUTION_INSTRUCTION.search(quote.strip()))


def _apply_substitutions_from_document(
    body: str,
    section_number: str,
    document_id: str,
    analysis: AgreementAnalysis,
) -> str:
    """Apply word substitutions recorded from one amendment onto a section body."""

    text = body
    for fact in analysis.facts:
        if fact.attributes.get("substitution_section") != section_number:
            continue
        if not fact.citations or fact.citations[0].document_id != document_id:
            continue
        old = fact.attributes.get("substituted_from")
        new = fact.attributes.get("substituted_to")
        if isinstance(old, str) and isinstance(new, str) and old in text:
            text = text.replace(old, new)
    return text


def _verbatim_section_body_before(
    section_number: str,
    document_id: str,
    analysis: AgreementAnalysis,
    texts_by_id: dict[str, str],
) -> str:
    """Full section body that ``document_id`` amended, including continuation lines."""

    for clause in analysis.clause_register:
        if clause.section != section_number:
            continue
        if clause.superseded_by_document_id != document_id:
            continue
        quote = clause.citation.quote or ""
        src = texts_by_id.get(clause.document_id, "")
        if quote and src and quote in src and not _is_substitution_instruction(quote):
            return quote
        # Prior version was itself word-substituted (citation is its instruction).
        prior = _verbatim_section_body_before(
            section_number,
            clause.document_id,
            analysis,
            texts_by_id,
        )
        if prior:
            return _apply_substitutions_from_document(
                prior,
                section_number,
                clause.document_id,
                analysis,
            )
    return ""


def _conformed_section_evaluation_text(
    section,
    analysis: AgreementAnalysis,
    document_texts: list[str],
    texts_by_id: dict[str, str],
) -> str:
    """Section text used for eligibility, including unchanged continuation lines.

    Word-substituted titles are synthesized and may be absent from the amendment
    document. Rebuild from the underlying verbatim section body (with earlier
    substitutions applied), then apply this document's substitutions, so a
    next-line restriction on the base section is not dropped.
    """

    title = section.title or ""
    if not title:
        return ""
    named = texts_by_id.get(section.document_id, "")
    if title in named:
        return _wrapped_section_text(
            title,
            document_texts,
            document_id=section.document_id,
            texts_by_id=texts_by_id,
        )
    prior = _verbatim_section_body_before(
        section.section,
        section.document_id,
        analysis,
        texts_by_id,
    )
    if not prior:
        return title
    conformed = _apply_substitutions_from_document(
        prior,
        section.section,
        section.document_id,
        analysis,
    )
    return " ".join(part for part in (line.strip() for line in conformed.splitlines()) if part)


def _flexibility_evaluation_text(
    fact: Fact,
    analysis: AgreementAnalysis,
    document_texts: list[str],
    texts_by_id: dict[str, str],
) -> str:
    """Text used to decide whether a flexibility fact is eligible.

    Prefer the operative section body so a word-substituted percentage is
    evaluated against the conformed clause, not the amendment instruction.
    Citations on the fact remain unchanged for response provenance.
    """

    if fact.section:
        for section in analysis.operative_sections:
            if not section.operative or section.section != fact.section:
                continue
            wrapped = _conformed_section_evaluation_text(
                section,
                analysis,
                document_texts,
                texts_by_id,
            )
            if wrapped:
                return wrapped
    return _full_clause_text(fact, document_texts, texts_by_id=texts_by_id) or _primary_quote(fact)


def _document_texts_by_id(
    analysis: AgreementAnalysis,
    document_texts: list[str],
) -> dict[str, str]:
    by_id: dict[str, str] = {}
    for index, document in enumerate(analysis.documents):
        if index < len(document_texts):
            by_id[document.document_id] = document_texts[index]
    return by_id


def _eo_scenario_citation(
    section,
    analysis: AgreementAnalysis,
    document_texts: list[str],
) -> ForecastScenarioCitation:
    """Cite verbatim text from a named source document for an E&O section.

    Word-substituted sections are synthesized; their reconstructed title is not
    a quote from either the MSA or the amendment. Prefer the clause-register
    citation (amendment instruction for substitutions), then any verbatim title.
    """

    texts_by_id = _document_texts_by_id(analysis, document_texts)
    for clause in analysis.clause_register:
        if not clause.operative or clause.section != section.section:
            continue
        if clause.document_id != section.document_id:
            continue
        citation = clause.citation
        named = texts_by_id.get(citation.document_id, "")
        if citation.quote and citation.quote in named:
            return ForecastScenarioCitation(
                document_id=citation.document_id,
                document_name=citation.document_name,
                section=citation.section or clause.section,
                quote=citation.quote,
            )
    title = section.title or ""
    named = texts_by_id.get(section.document_id, "")
    if title and title in named:
        return ForecastScenarioCitation(
            document_id=section.document_id,
            document_name=section.document_name,
            section=section.section,
            quote=title,
        )
    # Last resort: keep section identity, but never invent a quote that is not
    # present in the named document when a shorter verbatim slice is available.
    for document_id, text in texts_by_id.items():
        if title and title in text:
            document_name = next(
                (document.name for document in analysis.documents if document.document_id == document_id),
                section.document_name,
            )
            return ForecastScenarioCitation(
                document_id=document_id,
                document_name=document_name,
                section=section.section,
                quote=title,
            )
    return ForecastScenarioCitation(
        document_id=section.document_id,
        document_name=section.document_name,
        section=section.section,
        quote=title,
    )


def _unapplied_standard_materials_from_amendment_text(
    analysis: AgreementAnalysis,
    document_texts: list[str],
) -> tuple[str, ForecastScenarioCitation] | None:
    """Withhold SM when an unapplied amendment's source text touches §4.2 / SM."""

    texts_by_id = _document_texts_by_id(analysis, document_texts)
    for document in analysis.documents:
        if document.role != "amendment":
            continue
        unapplied = any(
            document.name in warning and _UNAPPLIED_AMENDMENT.search(warning)
            for warning in analysis.warnings
        )
        if not unapplied:
            continue
        text = texts_by_id.get(document.document_id, "")
        # The ledger records specific failed substitutions/schedule changes separately.
        # Only inspect unmapped material, not a successfully applied replacement
        # that happens to share a document with an unrelated unread instruction.
        for index, block in text_blocks(unparsed_amendment_text(text)):
            if not _STANDARD_MATERIALS_CHANGE.search(block):
                continue
            # Masking keeps line breaks, so the same lines of the source are the quote.
            lines = text.split("\n")[index : index + block.count("\n") + 1]
            return (
                "An amendment that changes Section 4.2 or the standard-materials clause "
                "was not applied, so standard materials cannot be valued.",
                ForecastScenarioCitation(
                    document_id=document.document_id,
                    document_name=document.name,
                    quote="\n".join(lines),
                ),
            )
    return None


def _is_standard_materials_only_clause(text: str) -> bool:
    """True for a standard-materials window clause that is not unique/finished E&O."""

    if not _STANDARD_MATERIALS.search(text):
        return False
    if _UNIQUE_AT_ACTUAL_COST.search(text) or _FINISHED_AT_CONTRACT_PRICE.search(text):
        return False
    if _UNIQUE_AT_CONTRACT_PRICE.search(text) or _FINISHED_AT_ACTUAL_COST.search(text):
        return False
    return True


def _standard_materials_window_days(match: re.Match[str]) -> int:
    raw = match.groupdict().get("d1") or match.groupdict().get("d2")
    assert raw is not None
    return int(raw)


def _standard_materials_result(
    analysis: AgreementAnalysis,
    document_texts: list[str],
    *,
    sku: str,
    flexibility_status: FlexibilityStatus,
    cost_supplied: bool,
    days_supplied: bool,
    standard_cost: Decimal | None,
    purchase_days: int | None,
) -> dict[str, object]:
    """Build the separate standard-materials line. Never folds into other totals."""

    section, window_days, reason, hold_citation = _eligible_standard_materials_clause(
        analysis,
        document_texts,
        sku=sku,
    )
    citation: ForecastScenarioCitation | None = None
    if section is not None:
        citation = _eo_scenario_citation(section, analysis, document_texts)

    # Both blank: CT-05 unchanged — quote Section 4.2 as not calculated when present.
    if not cost_supplied and not days_supplied:
        if section is None and citation is None:
            # Keep a citation when an unsupported / multi-clause section still exists.
            fallback = _standard_materials_citation_fallback(analysis, document_texts)
            if fallback is not None:
                return {
                    "standard_materials_note": STANDARD_MATERIALS_LABEL,
                    "standard_materials_citation": fallback,
                }
            return {}
        return {
            "standard_materials_note": STANDARD_MATERIALS_LABEL,
            "standard_materials_citation": citation,
        }

    # Only one input (including explicit 0 cost with blank days): both needed.
    if cost_supplied != days_supplied:
        result: dict[str, object] = {
            "standard_materials_note": STANDARD_MATERIALS_BOTH_INPUTS_NOTE,
        }
        if citation is not None:
            result["standard_materials_citation"] = citation
        else:
            fallback = _standard_materials_citation_fallback(analysis, document_texts)
            if fallback is not None:
                result["standard_materials_citation"] = fallback
        return result

    # Both supplied. Within flexibility: never value standard materials.
    if flexibility_status == "Within stated flexibility":
        result = {
            "standard_materials_note": STANDARD_MATERIALS_WITHIN_FLEX_NOTE,
        }
        if citation is not None:
            result["standard_materials_citation"] = citation
            if window_days is not None:
                result["standard_materials_window_days"] = window_days
        else:
            fallback = _standard_materials_citation_fallback(analysis, document_texts)
            if fallback is not None:
                result["standard_materials_citation"] = fallback
        return result

    if section is None or window_days is None:
        return {
            "standard_materials_withheld_reason": reason
            or (
                "No operative standard-materials purchase-window clause in a supported "
                "shape was found, so standard materials cannot be valued."
            ),
            "standard_materials_citation": hold_citation,
        }

    assert standard_cost is not None and purchase_days is not None
    assert citation is not None
    if purchase_days <= window_days:
        return {
            "standard_materials_status": "Within the standard-materials purchase window",
            "standard_materials_window_days": window_days,
            "standard_materials_value": _format_revenue(standard_cost),
            "standard_materials_citation": citation,
        }
    return {
        "standard_materials_status": "Outside the standard-materials purchase window",
        "standard_materials_window_days": window_days,
        "standard_materials_note": STANDARD_MATERIALS_OUTSIDE_WINDOW_NOTE,
        "standard_materials_citation": citation,
    }


def _standard_materials_citation_fallback(
    analysis: AgreementAnalysis,
    document_texts: list[str],
) -> ForecastScenarioCitation | None:
    """Cite an operative standard-materials section even when the shape is withheld."""

    texts_by_id = _document_texts_by_id(analysis, document_texts)
    for section in analysis.operative_sections:
        if not section.operative:
            continue
        text = _conformed_section_evaluation_text(
            section,
            analysis,
            document_texts,
            texts_by_id,
        )
        if _STANDARD_MATERIALS.search(text):
            return _eo_scenario_citation(section, analysis, document_texts)
    for fact in analysis.facts:
        if (
            fact.operative
            and "standard_material_window_days" in fact.attributes
            and fact.citations
        ):
            return _scenario_citation(fact)
    return None


def _eligible_standard_materials_clause(
    analysis: AgreementAnalysis,
    document_texts: list[str],
    *,
    sku: str | None = None,
) -> tuple[object | None, int | None, str, ForecastScenarioCitation | None]:
    """Bind standard-materials dollars only on the Harborline §4.2 allowlist shape.

    Supported shape: affirmative customer liability for Excess and Obsolete
    standard materials only when purchased within N days of the forecast demand
    date. Conditional extras, negated/supplier liability, other reference dates,
    week/month windows, product scope away from the selected SKU, a second
    operative standard-materials clause, and unapplied Section 4.2 amendments
    all withhold. The last item cites the clause behind a hold when one is known.
    """

    if analysis.standard_materials_holds:
        hold = analysis.standard_materials_holds[0]
        return (
            None,
            None,
            f"{hold.document_name} has a clause that changes the treatment of standard materials and was not "
            "applied to the purchase window, so standard materials cannot be valued until the cited clause is reviewed.",
            ForecastScenarioCitation(**hold.model_dump()),
        )
    sm_sections = {
        section.section
        for section in analysis.operative_sections
        if section.operative
        and section.section
        and _STANDARD_MATERIALS_CHANGE.search(section.title or "")
    }
    stale = _unapplied_section_reason(
        analysis.warnings,
        sm_sections,
        label="Section 4.2 or the standard-materials clause",
        outcome="standard materials cannot be valued",
    )
    if stale is None:
        for warning in analysis.warnings:
            if _UNAPPLIED_AMENDMENT.search(warning) and _STANDARD_MATERIALS_CHANGE.search(warning):
                stale = (
                    "An amendment that changes Section 4.2 or the standard-materials clause "
                    "was not applied, so standard materials cannot be valued."
                )
                break
    if stale is None:
        # Some unapplied warnings are generic and do not name the section. Inspect
        # the unapplied amendment's own text so a §4.2 / standard-materials change
        # still withholds the standard-materials line.
        unread = _unapplied_standard_materials_from_amendment_text(
            analysis,
            document_texts,
        )
        if unread is not None:
            return None, None, *unread
    if stale is not None:
        return None, None, stale, None

    texts_by_id = _document_texts_by_id(analysis, document_texts)
    candidates: list[tuple[object, str]] = []
    for section in analysis.operative_sections:
        if not section.operative:
            continue
        text = _conformed_section_evaluation_text(
            section,
            analysis,
            document_texts,
            texts_by_id,
        )
        if not _STANDARD_MATERIALS.search(text):
            continue
        if not (
            _STANDARD_MATERIALS_LIABILITY_MENTION.search(text)
            or _STANDARD_MATERIALS_EXCLUSION_MENTION.search(text)
            or re.search(r"\b(?:liabilit(?:y|ies)|waiv(?:e|ed|es|er)|approval|approved|consent|reimburs\w*|exclu\w*|subject\s+to|unless|except)\b", text, re.I)
        ):
            continue
        candidates.append((section, text))

    if not candidates:
        return (
            None,
            None,
            "No operative standard-materials purchase-window clause was found, "
            "so standard materials cannot be valued.",
            None,
        )
    if len(candidates) != 1:
        others = [
            (section, text)
            for section, text in candidates
            if not _SUPPORTED_STANDARD_MATERIALS.match(" ".join(text.split()))
        ]
        dependency = next((section for section, text in others if _APPROVAL_DEPENDENCY.search(text)), None)
        if dependency is not None:
            return (
                None,
                None,
                f"Section {dependency.section} ties standard materials to an approval or authorization, and this "
                "reading cannot confirm it was given, so standard materials cannot be valued.",
                _eo_scenario_citation(dependency, analysis, document_texts),
            )
        named_sections = ", ".join(f"Section {section.section}" for section, _text in candidates)
        return (
            None,
            None,
            f"More than one operative standard-materials clause applies ({named_sections}), "
            "so standard materials cannot be valued.",
            _eo_scenario_citation((others or candidates)[-1][0], analysis, document_texts),
        )

    section, text = candidates[0]
    if sku is not None:
        named = {match.group(1) for match in _NAMED_PRODUCT.finditer(text)}
        if named and sku not in named:
            return (
                None,
                None,
                f"The cited standard-materials clause does not apply to product {sku}, "
                "so standard materials cannot be valued.",
                None,
            )

    # Collapse whitespace so a wrapped section heading + body still matches.
    compact = " ".join(text.split())
    match = _SUPPORTED_STANDARD_MATERIALS.match(compact)
    if match is None:
        return (
            None,
            None,
            "The cited standard-materials clause is not in a supported purchase-window "
            "shape, so standard materials cannot be valued.",
            None,
        )
    if _NEGATED_EO_LIABILITY.search(text) or _SUPPLIER_EO_LIABILITY.search(text):
        return (
            None,
            None,
            "The cited standard-materials clause does not affirmatively assign customer "
            "liability, so standard materials cannot be valued.",
            None,
        )
    # The allowlist regex is end-anchored, so extra notice/approval conditions,
    # other reference dates, and week/month windows already fail the shape match.
    days = _standard_materials_window_days(match)
    label = match.group("label")
    if label and trailing_number_words(label) != days:
        return None, None, "The written standard-materials window cannot be verified against the digits.", None
    return section, days, "", None


def _ncnr_purchase_citation(analysis: AgreementAnalysis) -> ForecastScenarioCitation | None:
    for section in analysis.operative_sections:
        if not section.operative:
            continue
        if _NCNR_PURCHASE.search(section.title or ""):
            return ForecastScenarioCitation(
                document_id=section.document_id,
                document_name=section.document_name,
                section=section.section,
                quote=section.title,
            )
    for fact in analysis.facts:
        if not fact.operative or not fact.citations:
            continue
        quote = fact.citations[0].quote
        if _NCNR_PURCHASE.search(quote):
            return _scenario_citation(fact)
    return None


_SECTION_NUMBER_IN_WARNING = re.compile(r"\bSection\s+(\d+(?:\.\d+)*)\b", re.IGNORECASE)


def _operative_attribute_sections(analysis: AgreementAnalysis, attribute: str) -> set[str]:
    return {
        fact.section
        for fact in analysis.facts
        if fact.operative and fact.section and attribute in fact.attributes
    }


def _unapplied_targets_sections(warnings: list[str], sections: set[str]) -> bool:
    if not sections:
        return False
    for warning in warnings:
        if not _UNAPPLIED_AMENDMENT.search(warning):
            continue
        for match in _SECTION_NUMBER_IN_WARNING.finditer(warning):
            if match.group(1) in sections:
                return True
    return False


def _unapplied_section_reason(
    warnings: list[str],
    sections: set[str],
    *,
    label: str,
    outcome: str,
) -> str | None:
    if _unapplied_targets_sections(warnings, sections):
        return f"An amendment that changes {label} was not applied, so {outcome}."
    return None


def _unapplied_flexibility_reason(warnings: list[str]) -> str | None:
    for warning in warnings:
        if _UNAPPLIED_SCHEDULE.search(warning) and (
            _FORECAST_SCHEDULE_LINE.search(warning) or re.search(r"\bforecast\b", warning, re.I)
        ):
            return (
                "A forecast-schedule amendment was not applied, so the reduction cannot be determined."
            )
        if _UNAPPLIED_AMENDMENT.search(warning) and _FLEX_OR_FORECAST_CHANGE.search(warning):
            return (
                "An amendment that changes Section 3.3 or the forecast schedule was not applied, "
                "so the reduction cannot be determined."
            )
    return None


def _unapplied_eo_reason(warnings: list[str], sections: set[str] | None = None) -> str | None:
    section_reason = _unapplied_section_reason(
        warnings,
        sections or set(),
        label="Section 4.1 or E&O liability",
        outcome="E&O inventory value cannot be determined",
    )
    if section_reason is not None:
        return section_reason
    for warning in warnings:
        if _UNAPPLIED_AMENDMENT.search(warning) and _EO_OR_LIABILITY_CHANGE.search(warning):
            return (
                "An amendment that changes Section 4.1 or E&O liability was not applied, "
                "so E&O inventory value cannot be determined."
            )
    return None


def _try_unit_price(
    analysis: AgreementAnalysis,
    sku: str,
    document_texts: list[str],
) -> tuple[Fact | None, str]:
    stale_price = _unapplied_pricing_schedule_reason(analysis.warnings)
    if stale_price is not None:
        return None, stale_price.replace(
            "so the increase cannot be determined.",
            "so forecast revenue removed cannot be determined.",
        )
    try:
        fact, reason = _eligible_unit_price(analysis, sku, document_texts)
    except ValueError as exc:
        # Unknown product is a hard input error; surface it.
        if str(exc).startswith("Unknown product:"):
            raise
        return None, str(exc)
    if fact is None:
        # Reuse CT-04 eligibility wording, adapted to this forecast-revenue path.
        return None, reason.replace(
            "so the increase cannot be determined.",
            "so forecast revenue removed cannot be determined.",
        )
    return fact, reason


def _as_positive_whole_units(value: str | int | Decimal, *, label: str) -> Decimal:
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError) as exc:
        raise ValueError(f"The {label} must be a positive whole number.") from exc
    if amount.is_nan() or amount.is_infinite():
        raise ValueError(f"The {label} must be a positive whole number.")
    if amount <= 0 or amount != amount.to_integral_value():
        raise ValueError(f"The {label} must be a positive whole number.")
    return amount


def _optional_unique_cost(value: str | int | Decimal | None) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError) as exc:
        raise ValueError("Unique materials actual cost must be a non-negative USD amount with at most two decimals.") from exc
    if amount.is_nan() or amount.is_infinite() or amount < 0:
        raise ValueError("Unique materials actual cost must be a non-negative USD amount with at most two decimals.")
    if amount.as_tuple().exponent < -2:
        raise ValueError("Unique materials actual cost must be a non-negative USD amount with at most two decimals.")
    return amount.quantize(_COST_SCALE, rounding=ROUND_HALF_UP)


def _optional_standard_materials_cost(value: str | int | Decimal | None) -> Decimal | None:
    if isinstance(value, bool):
        raise ValueError(
            "Standard materials actual cost must be a non-negative USD amount with at most two decimals."
        )
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip()
    # USD-only numeric amount. Reject currency labels and non-numeric text.
    if not re.fullmatch(r"\d+(?:\.\d{1,2})?", text):
        raise ValueError(
            "Standard materials actual cost must be a non-negative USD amount with at most two decimals."
        )
    try:
        amount = Decimal(text)
    except (InvalidOperation, AttributeError) as exc:
        raise ValueError(
            "Standard materials actual cost must be a non-negative USD amount with at most two decimals."
        ) from exc
    if amount.is_nan() or amount.is_infinite() or amount < 0:
        raise ValueError(
            "Standard materials actual cost must be a non-negative USD amount with at most two decimals."
        )
    return amount.quantize(_COST_SCALE, rounding=ROUND_HALF_UP)


def _optional_purchase_to_demand_days(value: str | int | None) -> int | None:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return None
    if isinstance(value, bool):
        raise ValueError(
            "Days between purchase and the forecast demand date must be a non-negative whole number."
        )
    if isinstance(value, int):
        if value < 0:
            raise ValueError(
                "Days between purchase and the forecast demand date must be a non-negative whole number."
            )
        return value
    text = str(value).strip()
    if not re.fullmatch(r"\d+", text):
        raise ValueError(
            "Days between purchase and the forecast demand date must be a non-negative whole number."
        )
    return int(text)


def _optional_finished_goods(value: int | None, *, reduction: Decimal) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError("Finished goods units must be a whole number from 0 through the proposed reduction.")
    if Decimal(value) > reduction:
        raise ValueError("Finished goods units cannot be greater than the proposed reduction.")
    return value


def _units_text(value: Decimal) -> str:
    """Exact unit text — never round fractional allowances up."""

    normalized = value.normalize()
    if normalized == normalized.to_integral_value():
        return format(normalized.quantize(Decimal("1")), "f")
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _primary_quote(fact: Fact) -> str:
    return fact.citations[0].quote if fact.citations else ""


def _normalize_percent_text(value: str) -> str:
    return format(Decimal(value).normalize(), "f")


def _percent_literal_value(match: re.Match[str]) -> str | None:
    raw = match.groupdict().get("p1") or match.groupdict().get("p2")
    if raw is None:
        return None
    return _normalize_percent_text(raw)


def _customer_reduction_percent_patterns() -> tuple[re.Pattern[str], ...]:
    return (
        _CUSTOMER_REDUCTION_BOUND_PERCENT,
        _FLEXIBILITY_OF_PERCENT,
        _PERCENT_THEN_FLEXIBILITY,
        _PERCENT_THEN_REDUCTION,
        _REDUCTION_OF_PERCENT,
    )


def _bound_customer_reduction_percents(text: str) -> set[str]:
    """Percents that syntactically quantify the customer's reduction/flexibility grant."""

    bound: set[str] = set()
    for pattern in _customer_reduction_percent_patterns():
        for match in pattern.finditer(text):
            value = _percent_literal_value(match)
            if value is not None:
                bound.add(value)
    return bound


def _supported_firm_period_shape(text: str) -> bool:
    """True only for explicitly supported Firm Period duration clause shapes."""

    return bool(
        _SUPPORTED_FIRM_PERIOD_DEFINITION.search(text)
        or _SUPPORTED_FIRM_PERIOD_OPERATIVE.search(text)
    )


def _reduction_grant_sentence_tail(tail: str) -> str:
    """Keep only the grant sentence after the bound percent.

    Following sentences (for example a finished-goods valuation line) are not
    part of the reduction percentage's baseline.
    """

    sentence_end = re.search(r"[.!?]\s+(?=[\"'A-Z])", tail)
    if sentence_end is not None:
        return tail[: sentence_end.start() + 1]
    paragraph_end = re.search(r"\n\n", tail)
    if paragraph_end is not None:
        return tail[: paragraph_end.start()]
    return tail


def _supported_baseline_tail(tail: str) -> bool:
    """True when a post-percent tail is unadorned or an allowed current-forecast baseline."""

    grant_tail = _reduction_grant_sentence_tail(tail)
    connective = _BASELINE_CONNECTIVE.match(grant_tail)
    if connective is None:
        # Unadorned grant. A later calculated/based/measured phrase still fails closed
        # if it modifies this same grant sentence (not a following sentence).
        later = re.search(
            r"\b(?:calculated\s+against|based\s+on|measured\s+against)\b",
            grant_tail,
            re.IGNORECASE,
        )
        return later is None
    body = grant_tail[connective.end() :].strip()
    qualifier = _SUPPORTED_REDUCTION_BASELINE.match(body)
    if qualifier is None:
        return False
    return bool(_BASELINE_TRAILER.match(body[qualifier.end() :]))


def _reduction_percent_uses_supported_baseline(text: str, percent: str) -> bool:
    """True when every binding of this percent uses the scenario forecast (or none).

    Unadorned grants (`by up to 20%`) are supported. An `of` / `calculated against` /
    `based on` / `measured against` denominator must name the forecast, current
    forecast, submitted forecast, rolling forecast, then-current forecast, or
    then-current rolling forecast, and that qualifier must be followed immediately
    by clause punctuation or `without ...`. Extra trailing modifiers fail closed.
    """

    saw_binding = False
    for pattern in _customer_reduction_percent_patterns():
        for match in pattern.finditer(text):
            value = _percent_literal_value(match)
            if value != percent:
                continue
            saw_binding = True
            if not _supported_baseline_tail(text[match.end() :]):
                return False
    return saw_binding


def _cited_flexibility_sections(text: str) -> set[str]:
    cited: set[str] = set()
    for match in _FLEXIBILITY_SECTION_CITE.finditer(text):
        cited.add(match.group("section") or match.group("section2"))
    return cited


def _scenario_citation(fact: Fact) -> ForecastScenarioCitation:
    citation: Citation = fact.citations[0]
    return ForecastScenarioCitation(
        document_id=citation.document_id,
        document_name=citation.document_name,
        section=citation.section or fact.section,
        quote=citation.quote,
    )


def _scenario_citation_from_price(citation) -> ForecastScenarioCitation:
    return ForecastScenarioCitation(
        document_id=citation.document_id,
        document_name=citation.document_name,
        section=citation.section,
        quote=citation.quote,
    )
