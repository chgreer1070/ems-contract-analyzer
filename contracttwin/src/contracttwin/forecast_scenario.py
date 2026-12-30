"""One forecast-reduction scenario outside (or inside) the Firm Period.

This path is temporary and non-persisting. It never saves a reading, never
appends an audit event, and never treats the result as a claim, notice, or
approval. All arithmetic stays here so callers do no money or unit math.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contracttwin.clause_registry import (
    EO,
    FIRM,
    FLEX,
    NOT_LOCATED,
    REGISTRY_VERSION,
    SM,
    ClauseDetermination,
    ClauseEvidence,
    DeterminationName,
    Finding,
    Reading,
    ReasonCode,
    amendment_evidence,
    clauses_from,
    document_evidence,
    limit_sections,
    limits_liability,
    locate,
    price_text_evidence,
    read_piece,
    resolve,
    term_evidence,
    topic_sections,
)
from contracttwin.models import AgreementAnalysis, Citation, Fact
from contracttwin.pipeline import AnalysisRequest, OperativeClause, analyze_with_clauses
from contracttwin.precedence import text_blocks, unparsed_amendment_text
from contracttwin.textutil import normalize_newlines
from contracttwin.price_scenario import (
    _citation as _price_citation,
    _format_revenue,
    _sku_appears_in_texts,
    _unapplied_pricing_schedule_reason,
    read_unit_price,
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
_NCNR_PURCHASE = re.compile(
    r"\bshall\s+purchase\s+all\s+ncnr\s+materials\b|"
    r"\bpurchase\s+all\s+ncnr\s+materials\b|"
    r"\bncnr\s+purchase\b",
    re.IGNORECASE,
)


class ForecastScenarioCitation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    document_name: str
    section: str | None = None
    quote: str
    # Offsets into the document with newlines normalized to LF. When the quote cannot be
    # tied to one place, there are none and ``location_note`` says so.
    start: int | None = None
    end: int | None = None
    location_note: str | None = None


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
    # None means unknown: the E&O clause was withheld or never reached. It is not "not met".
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
    # Which registered clause shape each figure rests on, or why it was withheld.
    registry_version: str = REGISTRY_VERSION
    clause_determinations: list[ClauseDetermination] = Field(default_factory=list)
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

    analysis, clauses = analyze_with_clauses(request)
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
        clauses=clauses,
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
    clauses: list[OperativeClause] | None = None,
) -> ForecastScenarioResult:
    """Evaluate one forecast-reduction scenario from an already-built reading.

    A saved reading carries no full clause text. Without ``clauses`` nothing can be
    matched to a registered shape, so the scenario is withheld.
    """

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

    # Every operative clause that reaches a covered determination must be a registered
    # shape. There is no other path to a value: see clause_registry.
    readings = [read_piece(piece) for piece in clauses_from(analysis, clauses or [], texts)]
    flex = _flexibility_finding(analysis, texts, readings, sku=sku)
    firm = _firm_period_finding(analysis, texts, readings, sku=sku)
    held = [finding for finding in (flex, firm) if not finding.supported]

    # A contract with no usable terms says so even when it names no product. Terms that
    # exist but do not cover an unnamed product are an input error, not a hold.
    if all(finding.scoped_away for finding in held) and not (
        _sku_appears_in_texts(sku, texts, analysis.facts)
        or any(fact.attributes.get("sku") == sku for fact in analysis.facts)
    ):
        raise ValueError(f"Unknown product: {sku}.")

    if held:
        blocked = [finding.determination for finding in held]
        return base.model_copy(
            update={
                "reason": held[0].reason,
                "clause_determinations": [
                    firm.report(),
                    flex.report(),
                    *(
                        ClauseDetermination(
                            determination=name,
                            outcome="withheld",
                            reason_code=held[0].code,
                            reason=f"This depends on a determination that was withheld. {held[0].reason}",
                            blocked_by=blocked,
                        )
                        for name in (EO, SM)
                    ),
                ],
            }
        )

    assert flex.value is not None and firm.value is not None
    firm_days = int(firm.value)
    flex_citation = _finding_citation(flex)
    firm_citation = _finding_citation(firm)
    ncnr_citation = _located(_ncnr_purchase_citation(analysis), analysis, texts, readings)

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
                "flexibility_percent": flex.value,
                "flexibility_citation": flex_citation,
                "firm_period_citation": firm_citation,
                "ncnr_purchase_citation": ncnr_citation,
                "clause_determinations": [
                    firm.report(),
                    flex.report(),
                    *(
                        ClauseDetermination(determination=name, outcome="not_evaluated", reason=reason)
                        for name in (EO, SM)
                    ),
                ],
            }
        )

    flexibility = Decimal(flex.value)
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
        "flexibility_percent": flex.value,
        "allowed_reduction_units": _units_text(allowed),
        "reduction_within_flexibility": _units_text(within),
        "reduction_beyond_flexibility": _units_text(beyond),
        "remaining_forecast_units": _units_text(remaining),
        "flexibility_citation": flex_citation,
        "firm_period_citation": firm_citation,
        "ncnr_purchase_citation": ncnr_citation,
    }

    price_fact, price_citation, price_hold = _try_unit_price(analysis, sku, texts, readings)
    unit_price: Decimal | None = None
    if price_fact is None:
        assert price_hold is not None
        update["price_withheld_reason"] = price_hold.reason
    else:
        unit_price = Decimal(str(price_fact.attributes["unit_price"]))
        update["contract_unit_price"] = (
            f"USD {price_fact.attributes['unit_price']}"
            if unit_price == Decimal(str(price_fact.attributes["unit_price"]))
            else f"USD {unit_price}"
        )
        update["price_citation"] = price_citation
        revenue_removed = (reduction * unit_price).quantize(_REVENUE_SCALE, rounding=ROUND_HALF_UP)
        beyond_revenue = (beyond * unit_price).quantize(_REVENUE_SCALE, rounding=ROUND_HALF_UP)
        update["forecast_revenue_removed"] = _format_revenue(revenue_removed)
        update["revenue_beyond_flexibility"] = _format_revenue(beyond_revenue)

    eo = _eo_finding(analysis, texts, readings, sku=sku, flexibility_sections=flex.sections)
    standard = _standard_materials_finding(analysis, texts, readings, sku=sku)
    update["clause_determinations"] = [
        *(finding.report() for finding in (firm, flex, eo, standard)),
        *([price_hold] if price_hold is not None else []),
    ]

    if not eo.supported:
        # A clause that cannot be read has an unknown trigger, whatever the reduction is.
        update["eo_withheld_reason"] = eo.reason
        update["eo_trigger_note"] = (
            "Whether the E&O trigger is met cannot be determined because the E&O clause was withheld."
        )
    elif status == "Within stated flexibility":
        update["eo_trigger_met"] = False
        update["eo_trigger_note"] = (
            "The cited E&O trigger is not met by this reduction because the reduction "
            "is within the stated flexibility. Inventory is not valued under that clause "
            "for this scenario."
        )
        update["eo_citation"] = _finding_citation(eo)
        # Never value inventory under Section 4.1 when within flexibility.
        # Never say the customer owes nothing.
    else:
        update["eo_trigger_met"] = True
        update["eo_citation"] = _finding_citation(eo)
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
            standard,
            _citation_from_evidence(term_evidence(SM, readings)),
            flexibility_status=status,
            cost_supplied=standard_cost_supplied,
            days_supplied=purchase_days_supplied,
            standard_cost=standard_cost,
            purchase_days=purchase_days,
        )
    )

    return base.model_copy(update=update)


def _document_texts_by_id(
    analysis: AgreementAnalysis,
    document_texts: list[str],
) -> dict[str, str]:
    by_id: dict[str, str] = {}
    for index, document in enumerate(analysis.documents):
        if index < len(document_texts):
            by_id[document.document_id] = document_texts[index]
    return by_id


def _citation_from_evidence(evidence: list[ClauseEvidence]) -> ForecastScenarioCitation | None:
    if not evidence:
        return None
    first = evidence[0]
    return ForecastScenarioCitation(
        document_id=first.document_id,
        document_name=first.document_name,
        section=first.section,
        quote=first.quote,
        start=first.start,
        end=first.end,
        location_note=first.location_note,
    )


def _located(
    citation: ForecastScenarioCitation | None,
    analysis: AgreementAnalysis,
    document_texts: list[str],
    readings: list[Reading],
) -> ForecastScenarioCitation | None:
    """Add offsets to a citation read outside the clause registry, or say why there are none."""

    if citation is None:
        return None
    start = locate(analysis, document_texts, readings, citation.document_id, citation.section, citation.quote)
    if start is None:
        return citation.model_copy(update={"location_note": NOT_LOCATED})
    return citation.model_copy(update={"start": start, "end": start + len(citation.quote)})


def _finding_citation(finding: Finding) -> ForecastScenarioCitation | None:
    return _citation_from_evidence(finding.evidence)


def _not_applied(
    name: DeterminationName,
    reason: str,
    warning: str,
    analysis: AgreementAnalysis,
    document_texts: list[str],
) -> Finding:
    """Hold for an amendment this reading could not apply. Cites its line when the warning names one."""

    return Finding(
        name,
        code="AMENDMENT_NOT_APPLIED",
        reason=reason,
        evidence=amendment_evidence(analysis, document_texts, warning),
    )


def _missing_amendment_text(
    name: DeterminationName, analysis: AgreementAnalysis, document_texts: list[str]
) -> Finding | None:
    for index, document in enumerate(analysis.documents):
        if document.role == "amendment" and index >= len(document_texts):
            return Finding(
                name,
                code="UNRESOLVED_REFERENCE",
                reason=f"The text of {document.name} was not supplied, so the reduction cannot be determined.",
            )
    return None


def _flexibility_finding(
    analysis: AgreementAnalysis, document_texts: list[str], readings: list[Reading], *, sku: str
) -> Finding:
    missing = _missing_amendment_text(FLEX, analysis, document_texts)
    if missing is not None:
        return missing
    stale = _unapplied_flexibility_reason(analysis.warnings) or _unapplied_section_reason(
        analysis.warnings,
        topic_sections(FLEX, readings),
        label="forecast-reduction flexibility",
        outcome="the reduction cannot be determined",
    )
    if stale is not None:
        return _not_applied(FLEX, *stale, analysis, document_texts)
    return resolve(FLEX, readings, sku=sku)


def _firm_period_finding(
    analysis: AgreementAnalysis, document_texts: list[str], readings: list[Reading], *, sku: str
) -> Finding:
    stale = _unapplied_section_reason(
        analysis.warnings,
        topic_sections(FIRM, readings),
        label="the Firm Period",
        outcome="the reduction cannot be determined",
    )
    if stale is not None:
        return _not_applied(FIRM, *stale, analysis, document_texts)
    return resolve(FIRM, readings, sku=sku)


def _eo_finding(
    analysis: AgreementAnalysis,
    document_texts: list[str],
    readings: list[Reading],
    *,
    sku: str,
    flexibility_sections: set[str],
) -> Finding:
    stale = _unapplied_eo_reason(analysis.warnings, topic_sections(EO, readings))
    if stale is None:
        stale = _unapplied_limit_reason(EO, analysis, document_texts, readings)
    if stale is not None:
        return _not_applied(EO, *stale, analysis, document_texts)
    return resolve(EO, readings, sku=sku, flexibility_sections=flexibility_sections)


def _unapplied_standard_materials_from_amendment_text(
    analysis: AgreementAnalysis,
    document_texts: list[str],
) -> tuple[str, list[ClauseEvidence]] | None:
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
        text = normalize_newlines(texts_by_id.get(document.document_id, ""))
        # The ledger records specific failed substitutions/schedule changes separately.
        # Only inspect unmapped material, not a successfully applied replacement
        # that happens to share a document with an unrelated unread instruction.
        for index, block in text_blocks(unparsed_amendment_text(text)):
            if not _STANDARD_MATERIALS_CHANGE.search(block):
                continue
            # Masking keeps line breaks, so the same lines of the source are the quote.
            source = text.split("\n")
            quote = "\n".join(source[index : index + block.count("\n") + 1])
            return (
                "An amendment that changes Section 4.2 or the standard-materials clause "
                "was not applied, so standard materials cannot be valued.",
                document_evidence(
                    analysis, document_texts, document.document_id, document.name, None, quote,
                    start=sum(len(line) + 1 for line in source[:index]),
                ),
            )
    return None


def _standard_materials_result(
    finding: Finding,
    fallback: ForecastScenarioCitation | None,
    *,
    flexibility_status: FlexibilityStatus,
    cost_supplied: bool,
    days_supplied: bool,
    standard_cost: Decimal | None,
    purchase_days: int | None,
) -> dict[str, object]:
    """Build the separate standard-materials line. Never folds into other totals.

    ``fallback`` cites a standard-materials clause that exists but was withheld.
    """

    window_days = int(finding.value) if finding.value is not None else None
    citation = _finding_citation(finding) if finding.supported else fallback

    # Both blank: CT-05 unchanged. Quote Section 4.2 as not calculated when present.
    if not cost_supplied and not days_supplied:
        if citation is None:
            return {}
        return {
            "standard_materials_note": STANDARD_MATERIALS_LABEL,
            "standard_materials_citation": citation,
        }

    # Only one input (including explicit 0 cost with blank days): both needed.
    if cost_supplied != days_supplied:
        return {
            "standard_materials_note": STANDARD_MATERIALS_BOTH_INPUTS_NOTE,
            "standard_materials_citation": citation,
        }

    # Both supplied. Within flexibility: never value standard materials.
    if flexibility_status == "Within stated flexibility":
        return {
            "standard_materials_note": STANDARD_MATERIALS_WITHIN_FLEX_NOTE,
            "standard_materials_citation": citation,
            "standard_materials_window_days": window_days,
        }

    if window_days is None:
        return {
            "standard_materials_withheld_reason": finding.reason,
            "standard_materials_citation": _finding_citation(finding),
        }

    assert standard_cost is not None and purchase_days is not None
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


def _standard_materials_finding(
    analysis: AgreementAnalysis, document_texts: list[str], readings: list[Reading], *, sku: str
) -> Finding:
    """Screens that only withhold, then the registry. The registry alone can supply a window."""

    if analysis.standard_materials_holds:
        hold = analysis.standard_materials_holds[0]
        in_base = any(d.document_id == hold.document_id and d.role == "base" for d in analysis.documents)
        return Finding(
            SM,
            code="UNSUPPORTED_SHAPE" if in_base else "AMENDMENT_NOT_APPLIED",
            reason=f"{hold.document_name} has a clause that changes the treatment of standard materials and was not "
            "applied to the purchase window, so standard materials cannot be valued until the cited clause is reviewed.",
            evidence=document_evidence(
                analysis, document_texts, hold.document_id, hold.document_name, hold.section, hold.quote
            ),
        )
    stale = _unapplied_section_reason(
        analysis.warnings,
        topic_sections(SM, readings),
        label="Section 4.2 or the standard-materials clause",
        outcome="standard materials cannot be valued",
    )
    if stale is None:
        for warning in analysis.warnings:
            if _UNAPPLIED_AMENDMENT.search(warning) and _STANDARD_MATERIALS_CHANGE.search(warning):
                stale = (
                    "An amendment that changes Section 4.2 or the standard-materials clause "
                    "was not applied, so standard materials cannot be valued.",
                    warning,
                )
                break
    if stale is not None:
        return _not_applied(SM, *stale, analysis, document_texts)
    # Some unapplied warnings are generic and do not name the section. Inspect the
    # amendment's own text so a Section 4.2 / standard-materials change still withholds.
    unread = _unapplied_standard_materials_from_amendment_text(analysis, document_texts)
    if unread is not None:
        reason, evidence = unread
        return Finding(SM, code="AMENDMENT_NOT_APPLIED", reason=reason, evidence=evidence)
    limit = _unapplied_limit_reason(SM, analysis, document_texts, readings)
    if limit is not None:
        return _not_applied(SM, *limit, analysis, document_texts)
    return resolve(SM, readings, sku=sku)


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


def _unapplied_section_reason(
    warnings: list[str],
    sections: set[str],
    *,
    label: str,
    outcome: str,
) -> tuple[str, str] | None:
    """The hold wording and the warning behind it, when an unapplied change names one of these sections."""

    for warning in warnings:
        if _UNAPPLIED_AMENDMENT.search(warning) and any(
            match.group(1) in sections for match in _SECTION_NUMBER_IN_WARNING.finditer(warning)
        ):
            return f"An amendment that changes {label} was not applied, so {outcome}.", warning
    return None


def _unapplied_limit_reason(
    name: DeterminationName, analysis: AgreementAnalysis, document_texts: list[str], readings: list[Reading]
) -> tuple[str, str] | None:
    """An instruction that states a liability limit, or changes a section that has one, and was not applied."""

    outcome = "E&O inventory value cannot be determined" if name == EO else "standard materials cannot be valued"
    for warning in analysis.warnings:
        if _UNAPPLIED_AMENDMENT.search(warning) and any(
            limits_liability(name, item.quote, readings) for item in amendment_evidence(analysis, document_texts, warning)
        ):
            return f"An amendment that may limit Customer's liability was not applied, so {outcome}.", warning
    return _unapplied_section_reason(
        analysis.warnings, limit_sections(name, readings), label="a liability limit", outcome=outcome
    )


def _unapplied_flexibility_reason(warnings: list[str]) -> tuple[str, str] | None:
    for warning in warnings:
        if _UNAPPLIED_SCHEDULE.search(warning) and (
            _FORECAST_SCHEDULE_LINE.search(warning) or re.search(r"\bforecast\b", warning, re.I)
        ):
            return (
                "A forecast-schedule amendment was not applied, so the reduction cannot be determined.",
                warning,
            )
        if _UNAPPLIED_AMENDMENT.search(warning) and _FLEX_OR_FORECAST_CHANGE.search(warning):
            return (
                "An amendment that changes Section 3.3 or the forecast schedule was not applied, "
                "so the reduction cannot be determined.",
                warning,
            )
    return None


def _unapplied_eo_reason(warnings: list[str], sections: set[str]) -> tuple[str, str] | None:
    section_reason = _unapplied_section_reason(
        warnings,
        sections,
        label="Section 4.1 or E&O liability",
        outcome="E&O inventory value cannot be determined",
    )
    if section_reason is not None:
        return section_reason
    for warning in warnings:
        if _UNAPPLIED_AMENDMENT.search(warning) and _EO_OR_LIABILITY_CHANGE.search(warning):
            return (
                "An amendment that changes Section 4.1 or E&O liability was not applied, "
                "so E&O inventory value cannot be determined.",
                warning,
            )
    return None


def _try_unit_price(
    analysis: AgreementAnalysis,
    sku: str,
    document_texts: list[str],
    readings: list[Reading],
) -> tuple[Fact | None, ForecastScenarioCitation | None, ClauseDetermination | None]:
    """The unit price and where it sits, or a coded hold that cites the text behind it."""

    def hold(code: ReasonCode, reason: str, evidence: list[ClauseEvidence]):
        # Reuse CT-04 eligibility wording, adapted to this forecast-revenue path.
        reason = reason.replace(
            "so the increase cannot be determined.", "so forecast revenue removed cannot be determined."
        )
        return None, None, ClauseDetermination(
            determination="unit_price", outcome="withheld", reason_code=code, reason=reason, evidence=evidence
        )

    def cite(fact: Fact) -> list[ClauseEvidence]:
        cited = _scenario_citation_from_price(_price_citation(fact))
        return document_evidence(
            analysis, document_texts, cited.document_id, cited.document_name, cited.section, cited.quote,
            start=locate(analysis, document_texts, readings, cited.document_id, cited.section, cited.quote),
        )

    for warning in analysis.warnings:
        stale = _unapplied_pricing_schedule_reason([warning])
        if stale is not None:
            return hold("AMENDMENT_NOT_APPLIED", stale, amendment_evidence(analysis, document_texts, warning))

    # An unknown product is a hard input error; it surfaces as ValueError.
    reading = read_unit_price(analysis, sku, document_texts)
    if reading.fact is None:
        assert reading.code is not None
        evidence = [entry for fact in reading.cited for entry in cite(fact)]
        return hold(reading.code, reading.reason, evidence or price_text_evidence(readings, sku))
    citation = _located(_scenario_citation_from_price(_price_citation(reading.fact)), analysis, document_texts, readings)
    assert citation is not None
    if citation.start is None:
        return hold(
            "AMBIGUOUS_CITATION",
            "The cited unit price cannot be tied to one place in its source document, so forecast revenue removed "
            "cannot be determined.",
            cite(reading.fact),
        )
    return reading.fact, citation, None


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
