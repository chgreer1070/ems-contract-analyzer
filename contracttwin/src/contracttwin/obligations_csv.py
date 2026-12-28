"""Validate and map a Native v2 obligations CSV into an AgreementAnalysis.

This path never calls the LLM or rule extractors. It only accepts rows whose
verbatim quotes appear exactly in the supplied source text.
"""

from __future__ import annotations

import calendar
import csv
import io
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from contracttwin.exposure import build_exposure
from contracttwin.models import (
    AgreementAnalysis,
    CalendarEntry,
    DISCLAIMER,
    DocumentRecord,
    ENGINE_VERSION,
    Fact,
    Obligation,
    ObligationsCsvRow,
)
from contracttwin.quote_check import Candidate, review_candidates
from contracttwin.textutil import MIN_QUOTE_CHARS, sha256_text, stable_id

MAX_CSV_DATA_ROWS = 5000

CSV_COLUMNS: tuple[str, ...] = (
    "agreement_key",
    "agreement_name",
    "signed_date",
    "id",
    "clause",
    "domain",
    "priority_tags",
    "obligation",
    "owner",
    "owner_note",
    "trigger",
    "deadline_text",
    "deadline_value",
    "deadline_unit",
    "deadline_anchor",
    "fixed_iso_date",
    "consequence",
    "operative",
    "verbatim_quote",
    "quote_check_status",
)

REQUIRED_NONEMPTY: frozenset[str] = frozenset(
    {
        "agreement_key",
        "agreement_name",
        "id",
        "clause",
        "domain",
        "obligation",
        "owner",
        "trigger",
        "deadline_text",
        "deadline_unit",
        "deadline_anchor",
        "operative",
        "verbatim_quote",
        "quote_check_status",
    }
)

DOMAIN_VALUES: frozenset[str] = frozenset(
    {
        "pricing",
        "ncnr",
        "excess_and_obsolete",
        "notice",
        "definition",
        "survival",
        "precedence",
        "liability",
        "indemnity",
        "warranty",
        "termination",
        "forecast",
        "consignment",
        "general",
    }
)

OWNER_VALUES: frozenset[str] = frozenset({"Flex", "Customer", "Mutual", "Third Party", "TBD"})
PRIORITY_TAG_VALUES: frozenset[str] = frozenset({"pricing", "ncnr", "e_and_o", "notice_deadline"})
DEADLINE_UNITS: frozenset[str] = frozenset(
    {"hours", "days", "business_days", "working_days", "weeks", "months", "years", "none"}
)
DEADLINE_ANCHORS: frozenset[str] = frozenset({"signed_date", "trigger_event", "calendar_date", "none"})
OPERATIVE_VALUES: frozenset[str] = frozenset({"true", "false"})
QUOTE_CHECK_STATUSES: frozenset[str] = frozenset(
    {"verified_exact", "verified_normalized", "not_checked", "failed"}
)

OWNER_GUIDANCE = (
    "Use owner value Customer and put the customer name or sub-owner in owner_note."
)

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ObligationsCsvError(Exception):
    """CSV import failed. `status_code` is 400 or 422."""

    def __init__(self, status_code: int, errors: list[dict[str, Any]] | None = None, message: str | None = None) -> None:
        self.status_code = status_code
        self.errors = errors or []
        self.message = message or "The obligations CSV was not imported."
        super().__init__(self.message)

    def detail(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "code": "invalid_obligations_csv",
            "message": self.message,
        }
        if self.errors:
            body["errors"] = self.errors
        return body


@dataclass(frozen=True)
class ParsedObligationsCsv:
    rows: list[ObligationsCsvRow]
    agreement_key: str
    agreement_name: str
    signed_date: str | None
    canonical_rows: list[dict[str, str]]


def parse_obligations_csv(
    csv_bytes: bytes,
    *,
    form_agreement_key: str | None = None,
) -> ParsedObligationsCsv:
    """Parse and validate the CSV body. Quote checks happen separately."""

    if not csv_bytes:
        raise ObligationsCsvError(400, message="The uploaded CSV file is empty.")
    try:
        text = csv_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ObligationsCsvError(400, message="The CSV file is not valid UTF-8.") from exc
    if text.startswith("\ufeff"):
        text = text[1:]
    if not text.strip():
        raise ObligationsCsvError(400, message="The uploaded CSV file is empty.")

    try:
        reader = csv.reader(io.StringIO(text), strict=True)
        header = next(reader)
    except StopIteration as exc:
        raise ObligationsCsvError(400, message="The uploaded CSV file is empty.") from exc
    except csv.Error as exc:
        raise ObligationsCsvError(400, message=f"The CSV file is malformed: {exc}.") from exc

    _validate_header(header)

    raw_rows: list[tuple[int, dict[str, str]]] = []
    try:
        for index, cells in enumerate(reader, start=2):
            if len(raw_rows) >= MAX_CSV_DATA_ROWS:
                raise ObligationsCsvError(
                    400,
                    message=f"The CSV has more than {MAX_CSV_DATA_ROWS} data rows.",
                )
            if len(cells) != len(CSV_COLUMNS):
                raise ObligationsCsvError(
                    422,
                    errors=[
                        {
                            "row": index,
                            "id": cells[3] if len(cells) > 3 else None,
                            "column": None,
                            "code": "wrong_field_count",
                            "message": (
                                f"Row {index} has {len(cells)} fields; "
                                f"expected {len(CSV_COLUMNS)}."
                            ),
                        }
                    ],
                )
            raw_rows.append((index, dict(zip(CSV_COLUMNS, cells, strict=True))))
    except csv.Error as exc:
        raise ObligationsCsvError(400, message=f"The CSV file is malformed: {exc}.") from exc

    if not raw_rows:
        raise ObligationsCsvError(400, message="The CSV has no data rows.")

    agreement_keys = {row["agreement_key"].strip() for _, row in raw_rows}
    if len(agreement_keys) != 1:
        raise ObligationsCsvError(
            400,
            message="The CSV must use exactly one agreement_key for every row.",
        )
    agreement_key = next(iter(agreement_keys))
    if not agreement_key:
        raise ObligationsCsvError(
            422,
            errors=[
                {
                    "row": raw_rows[0][0],
                    "id": raw_rows[0][1].get("id") or None,
                    "column": "agreement_key",
                    "code": "missing_required",
                    "message": "agreement_key is required.",
                }
            ],
        )
    if len(agreement_key) > 200:
        raise ObligationsCsvError(
            422,
            errors=[
                {
                    "row": raw_rows[0][0],
                    "id": raw_rows[0][1].get("id") or None,
                    "column": "agreement_key",
                    "code": "too_long",
                    "message": "agreement_key must be at most 200 characters.",
                }
            ],
        )
    if form_agreement_key is not None and form_agreement_key != agreement_key:
        raise ObligationsCsvError(
            400,
            message=(
                "The form agreement_key does not match the CSV agreement_key "
                f"({agreement_key!r})."
            ),
        )

    names = {row["agreement_name"] for _, row in raw_rows}
    signed_dates = {row["signed_date"] for _, row in raw_rows}
    meta_errors: list[dict[str, Any]] = []
    if len(names) != 1:
        meta_errors.append(
            {
                "row": raw_rows[0][0],
                "id": raw_rows[0][1].get("id") or None,
                "column": "agreement_name",
                "code": "inconsistent_agreement_metadata",
                "message": "All rows must use the same agreement_name.",
            }
        )
    if len(signed_dates) != 1:
        meta_errors.append(
            {
                "row": raw_rows[0][0],
                "id": raw_rows[0][1].get("id") or None,
                "column": "signed_date",
                "code": "inconsistent_agreement_metadata",
                "message": "All rows must use the same signed_date.",
            }
        )
    if meta_errors:
        raise ObligationsCsvError(422, errors=meta_errors)

    agreement_name = next(iter(names))
    if len(agreement_name.strip()) > 200:
        raise ObligationsCsvError(
            422,
            errors=[
                {
                    "row": raw_rows[0][0],
                    "id": raw_rows[0][1].get("id") or None,
                    "column": "agreement_name",
                    "code": "too_long",
                    "message": "agreement_name must be at most 200 characters.",
                }
            ],
        )

    signed_raw = next(iter(signed_dates))
    signed_date = _blank_to_none(signed_raw)
    if signed_date is not None:
        signed_error = _date_error(signed_date, "signed_date")
        if signed_error is not None:
            raise ObligationsCsvError(
                422,
                errors=[
                    {
                        "row": raw_rows[0][0],
                        "id": raw_rows[0][1].get("id") or None,
                        "column": "signed_date",
                        "code": "invalid_date",
                        "message": signed_error,
                    }
                ],
            )

    errors: list[dict[str, Any]] = []
    seen_ids: dict[str, int] = {}
    validated: list[ObligationsCsvRow] = []
    canonical: list[dict[str, str]] = []

    for row_number, cells in raw_rows:
        row_id = cells["id"].strip() or None
        row_errors = _validate_row(row_number, cells, signed_date)
        if cells["id"].strip():
            prior = seen_ids.get(cells["id"].strip())
            if prior is not None:
                row_errors.append(
                    {
                        "row": row_number,
                        "id": cells["id"].strip(),
                        "column": "id",
                        "code": "duplicate_id",
                        "message": f"id {cells['id'].strip()!r} already appeared on row {prior}.",
                    }
                )
            else:
                seen_ids[cells["id"].strip()] = row_number
        if row_errors:
            errors.extend(row_errors)
            continue
        row = _to_model(cells)
        validated.append(row)
        canonical.append({column: cells[column] for column in CSV_COLUMNS})

    if errors:
        raise ObligationsCsvError(422, errors=errors)

    return ParsedObligationsCsv(
        rows=validated,
        agreement_key=agreement_key,
        agreement_name=agreement_name.strip(),
        signed_date=signed_date,
        canonical_rows=canonical,
    )


def build_analysis_from_obligations_csv(
    parsed: ParsedObligationsCsv,
    *,
    source_text: str,
    source_filename: str | None,
) -> AgreementAnalysis:
    """Quote-verify every row, then map into AgreementAnalysis. Raises on any failure."""

    documents = {"doc-base": (parsed.agreement_name, source_text)}
    candidates: list[Candidate] = []
    for row in parsed.rows:
        candidates.append(
            Candidate(
                kind="fact",
                domain=row.domain,
                statement=row.obligation,
                operative=row.operative,
                section=row.clause,
                document_id="doc-base",
                document_name=parsed.agreement_name,
                quote=row.verbatim_quote,
                attributes=_fact_attributes(row),
                depends_on=[],
            )
        )

    facts: list[Fact] = []
    errors: list[dict[str, Any]] = []
    used_fact_ids: set[str] = set()
    for row_number, row, candidate in zip(
        range(2, 2 + len(parsed.rows)),
        parsed.rows,
        candidates,
        strict=True,
    ):
        # Per-row review keeps quote failures tied to the CSV row id. A shared
        # seen-set then restores fact-id uniqueness across the whole import.
        accepted, rejected = review_candidates([candidate], documents)
        if rejected:
            item = rejected[0]
            code = (
                "short_quote"
                if item.quote is not None and len(item.quote) < MIN_QUOTE_CHARS
                else "quote_mismatch"
            )
            if item.quote is None or item.quote == "":
                code = "missing_required"
            errors.append(
                {
                    "row": row_number,
                    "id": row.id,
                    "column": "verbatim_quote",
                    "code": code,
                    "message": item.reason,
                }
            )
            continue
        facts.append(_unique_fact(accepted[0], used_fact_ids))
    if errors:
        raise ObligationsCsvError(422, errors=errors)

    obligations: list[Obligation] = []
    calendar: list[CalendarEntry] = []
    for row, fact in zip(parsed.rows, facts, strict=True):
        obligations.append(
            Obligation(
                id=f"obl-{row.id}",
                kind="fact",
                domain=row.domain,
                statement=row.obligation,
                operative=row.operative,
                section=row.clause,
                citation=fact.citations[0],
            )
        )
        calendar_entry = _calendar_entry(row, fact)
        if calendar_entry is not None:
            calendar.append(calendar_entry)

    canonical_json = json.dumps(
        parsed.canonical_rows,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    content_id = stable_id("csv-import", ENGINE_VERSION, canonical_json, sha256_text(source_text))

    return AgreementAnalysis(
        analysis_id=content_id,
        engine_version=ENGINE_VERSION,
        extractor="obligations-csv-v2",
        fallback_used=False,
        review_required=True,
        disclaimer=DISCLAIMER,
        documents=[
            DocumentRecord(
                document_id="doc-base",
                name=parsed.agreement_name,
                role="base",
                filename=source_filename,
                manifest_effective_date=None,
                sha256=sha256_text(source_text),
                character_count=len(source_text),
                order=0,
            )
        ],
        operative_sections=[],
        clause_register=[],
        obligation_register=obligations,
        facts=facts,
        cross_references=[],
        calendar=calendar,
        exposure=build_exposure(facts),
        rejected=[],
        warnings=[],
    )


def _validate_header(header: list[str]) -> None:
    errors: list[dict[str, Any]] = []
    seen: set[str] = set()
    for name in header:
        if name in seen:
            errors.append(
                {
                    "row": 1,
                    "id": None,
                    "column": name,
                    "code": "duplicate_column",
                    "message": f"Column {name!r} is duplicated in the header.",
                }
            )
        seen.add(name)
    for name in CSV_COLUMNS:
        if name not in seen:
            errors.append(
                {
                    "row": 1,
                    "id": None,
                    "column": name,
                    "code": "missing_column",
                    "message": f"Required column {name!r} is missing.",
                }
            )
    for name in header:
        if name not in CSV_COLUMNS:
            errors.append(
                {
                    "row": 1,
                    "id": None,
                    "column": name,
                    "code": "unexpected_column",
                    "message": f"Column {name!r} is not part of the obligations CSV v2 header.",
                }
            )
    if not errors and list(header) != list(CSV_COLUMNS):
        errors.append(
            {
                "row": 1,
                "id": None,
                "column": None,
                "code": "reordered_columns",
                "message": "CSV columns must appear in the exact required order.",
            }
        )
    if errors:
        raise ObligationsCsvError(422, errors=errors)


def _validate_row(row_number: int, cells: dict[str, str], signed_date: str | None) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    row_id = cells["id"].strip() or None

    def err(column: str | None, code: str, message: str) -> None:
        errors.append(
            {
                "row": row_number,
                "id": row_id,
                "column": column,
                "code": code,
                "message": message,
            }
        )

    for column in REQUIRED_NONEMPTY:
        if not cells[column].strip():
            err(column, "missing_required", f"{column} is required.")

    if cells["agreement_key"].strip() and len(cells["agreement_key"].strip()) > 200:
        err("agreement_key", "too_long", "agreement_key must be at most 200 characters.")
    if cells["agreement_name"].strip() and len(cells["agreement_name"].strip()) > 200:
        err("agreement_name", "too_long", "agreement_name must be at most 200 characters.")

    domain = cells["domain"].strip()
    if domain and domain not in DOMAIN_VALUES:
        err("domain", "invalid_enum", f"domain must be one of: {', '.join(sorted(DOMAIN_VALUES))}.")

    owner = cells["owner"].strip()
    if owner and owner not in OWNER_VALUES:
        err(
            "owner",
            "invalid_enum",
            (
                f"owner {owner!r} is not allowed. Allowed values: Flex, Customer, Mutual, "
                f"Third Party, TBD. {OWNER_GUIDANCE}"
            ),
        )

    tags_raw = cells["priority_tags"].strip()
    if tags_raw:
        tags = tags_raw.split("|")
        if len(tags) != len(set(tags)):
            err("priority_tags", "invalid_enum", "priority_tags must be unique pipe-delimited values.")
        for tag in tags:
            if tag not in PRIORITY_TAG_VALUES:
                err(
                    "priority_tags",
                    "invalid_enum",
                    (
                        f"priority_tags value {tag!r} is not allowed. "
                        f"Allowed: {', '.join(sorted(PRIORITY_TAG_VALUES))}."
                    ),
                )
                break

    unit = cells["deadline_unit"].strip()
    if unit and unit not in DEADLINE_UNITS:
        err(
            "deadline_unit",
            "invalid_enum",
            f"deadline_unit must be one of: {', '.join(sorted(DEADLINE_UNITS))}.",
        )

    anchor = cells["deadline_anchor"].strip()
    if anchor and anchor not in DEADLINE_ANCHORS:
        err(
            "deadline_anchor",
            "invalid_enum",
            f"deadline_anchor must be one of: {', '.join(sorted(DEADLINE_ANCHORS))}.",
        )

    operative = cells["operative"].strip()
    if operative and operative not in OPERATIVE_VALUES:
        err("operative", "invalid_enum", "operative must be true or false.")

    quote_status = cells["quote_check_status"].strip()
    if quote_status and quote_status not in QUOTE_CHECK_STATUSES:
        err(
            "quote_check_status",
            "invalid_enum",
            f"quote_check_status must be one of: {', '.join(sorted(QUOTE_CHECK_STATUSES))}.",
        )
    elif quote_status and quote_status != "verified_exact":
        err(
            "quote_check_status",
            "quote_not_importable",
            "Only quote_check_status verified_exact can be imported.",
        )

    value_raw = cells["deadline_value"].strip()
    deadline_value: int | None = None
    if unit == "none":
        if value_raw:
            err(
                "deadline_value",
                "inconsistent_deadline",
                "deadline_value must be blank when deadline_unit is none.",
            )
    elif unit:
        if not value_raw:
            err(
                "deadline_value",
                "missing_required",
                "deadline_value is required when deadline_unit is not none.",
            )
        elif re.fullmatch(r"[0-9]+", value_raw) is None or len(value_raw) > 6:
            err(
                "deadline_value",
                "invalid_number",
                "deadline_value must be a non-negative integer of at most 6 digits.",
            )
        else:
            deadline_value = int(value_raw)

    if anchor == "none" and unit and unit != "none":
        err(
            "deadline_unit",
            "inconsistent_deadline",
            "deadline_unit must be none when deadline_anchor is none.",
        )

    fixed_raw = cells["fixed_iso_date"].strip()
    fixed = _blank_to_none(fixed_raw)
    if fixed is not None:
        fixed_message = _date_error(fixed, "fixed_iso_date")
        if fixed_message is not None:
            err("fixed_iso_date", "invalid_date", fixed_message)

    if anchor in {"trigger_event", "none"} and fixed is not None:
        err(
            "fixed_iso_date",
            "inconsistent_deadline",
            f"fixed_iso_date must be blank when deadline_anchor is {anchor}.",
        )
    elif anchor == "calendar_date":
        if fixed is None:
            err(
                "fixed_iso_date",
                "missing_required",
                "fixed_iso_date is required when deadline_anchor is calendar_date.",
            )
        elif fixed is not None and _date_error(fixed, "fixed_iso_date") is None:
            deadline_text = cells["deadline_text"]
            quote = cells["verbatim_quote"]
            if fixed not in deadline_text and fixed not in quote:
                err(
                    "fixed_iso_date",
                    "inconsistent_deadline",
                    "fixed_iso_date must appear in deadline_text or verbatim_quote.",
                )
    elif anchor == "signed_date":
        if signed_date is None:
            err(
                "signed_date",
                "missing_required",
                "signed_date is required when deadline_anchor is signed_date.",
            )
        elif unit and unit != "none" and deadline_value is not None and fixed is not None:
            if _date_error(fixed, "fixed_iso_date") is None:
                try:
                    expected = _add_duration(parse_iso_date(signed_date), deadline_value, unit)
                except (OverflowError, ValueError) as exc:
                    err(
                        "deadline_unit",
                        "inconsistent_deadline",
                        f"The deadline duration is outside the supported date range: {exc}.",
                    )
                else:
                    if fixed != expected.isoformat():
                        err(
                            "fixed_iso_date",
                            "inconsistent_deadline",
                            (
                                f"fixed_iso_date {fixed!r} does not match "
                                f"signed_date + duration ({expected.isoformat()})."
                            ),
                        )
        elif unit and unit != "none" and deadline_value is not None and fixed is None:
            err(
                "fixed_iso_date",
                "missing_required",
                "fixed_iso_date is required when deadline_anchor is signed_date.",
            )
        elif unit == "none" and fixed is not None and fixed != signed_date:
            err(
                "fixed_iso_date",
                "inconsistent_deadline",
                (
                    "When deadline_anchor is signed_date and deadline_unit is none, "
                    "fixed_iso_date must be blank or equal signed_date."
                ),
            )

    quote = cells["verbatim_quote"]
    if quote.strip() and len(quote) < MIN_QUOTE_CHARS:
        err(
            "verbatim_quote",
            "short_quote",
            f"verbatim_quote must be at least {MIN_QUOTE_CHARS} characters.",
        )

    return errors


def _to_model(cells: dict[str, str]) -> ObligationsCsvRow:
    value_raw = cells["deadline_value"].strip()
    return ObligationsCsvRow(
        agreement_key=cells["agreement_key"].strip(),
        agreement_name=cells["agreement_name"].strip(),
        signed_date=_blank_to_none(cells["signed_date"]),
        id=cells["id"].strip(),
        clause=cells["clause"].strip(),
        domain=cells["domain"].strip(),  # type: ignore[arg-type]
        priority_tags=_blank_to_none(cells["priority_tags"]),
        obligation=cells["obligation"].strip(),
        owner=cells["owner"].strip(),  # type: ignore[arg-type]
        owner_note=_blank_to_none(cells["owner_note"]),
        trigger=cells["trigger"].strip(),
        deadline_text=cells["deadline_text"].strip(),
        deadline_value=int(value_raw) if value_raw else None,
        deadline_unit=cells["deadline_unit"].strip(),  # type: ignore[arg-type]
        deadline_anchor=cells["deadline_anchor"].strip(),  # type: ignore[arg-type]
        fixed_iso_date=_blank_to_none(cells["fixed_iso_date"]),
        consequence=_blank_to_none(cells["consequence"]),
        operative=cells["operative"].strip() == "true",
        verbatim_quote=cells["verbatim_quote"],
        quote_check_status=cells["quote_check_status"].strip(),  # type: ignore[arg-type]
    )


def _fact_attributes(row: ObligationsCsvRow) -> dict[str, str | int | float | bool | None]:
    return {
        "agreement_name": row.agreement_name,
        "signed_date": row.signed_date,
        "csv_row_id": row.id,
        "priority_areas": row.priority_tags,
        "owner": row.owner,
        "owner_note": row.owner_note,
        "trigger": row.trigger,
        "deadline_text": row.deadline_text,
        "deadline_value": row.deadline_value,
        "deadline_unit": row.deadline_unit,
        "deadline_anchor": row.deadline_anchor,
        "fixed_iso_date": row.fixed_iso_date,
        "consequence": row.consequence,
        "quote_check_status": "verified_exact",
    }


def _unique_fact(fact: Fact, seen: set[str]) -> Fact:
    """Keep fact ids unique across one CSV import after per-row quote checks."""

    base = fact.id
    ident = base
    counter = 2
    while ident in seen:
        ident = f"{base}-{counter}"
        counter += 1
    seen.add(ident)
    if ident == fact.id:
        return fact
    return fact.model_copy(update={"id": ident})


def _calendar_entry(row: ObligationsCsvRow, fact: Fact) -> CalendarEntry | None:
    tags = set((row.priority_tags or "").split("|")) if row.priority_tags else set()
    if row.deadline_anchor == "none" and "notice_deadline" not in tags:
        return None
    calculated = row.deadline_anchor == "signed_date" and row.fixed_iso_date is not None
    kind = "inference" if calculated else "fact"
    if row.fixed_iso_date is not None:
        basis = f"Fixed date from {row.deadline_anchor}; deadline text: {row.deadline_text}"
    else:
        basis = (
            f"No fixed date; deadline anchor: {row.deadline_anchor}; trigger: {row.trigger}"
        )
    return CalendarEntry(
        id=f"cal-{row.id}",
        kind=kind,  # type: ignore[arg-type]
        domain=row.domain,
        description=f"[{row.id}] {row.obligation} — Deadline: {row.deadline_text} (Trigger: {row.trigger})",
        date=row.fixed_iso_date,
        operative=row.operative,
        citations=list(fact.citations),
        basis=basis,
        depends_on=[fact.id],
    )


def _blank_to_none(value: str) -> str | None:
    stripped = value.strip()
    return stripped if stripped else None


def _date_error(value: str, column: str) -> str | None:
    try:
        parse_iso_date(value)
    except ValueError:
        return f"{column} must be a real calendar date in YYYY-MM-DD form."
    return None


def parse_iso_date(value: str) -> date:
    if ISO_DATE_RE.fullmatch(value) is None:
        raise ValueError(f"Dates must be YYYY-MM-DD. Received {value!r}.")
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(f"Dates must be YYYY-MM-DD. Received {value!r}.") from exc


def _add_duration(anchor: date, value: int, unit: str) -> date:
    if unit == "hours":
        return (datetime.combine(anchor, datetime.min.time()) + timedelta(hours=value)).date()
    if unit == "days":
        return anchor + timedelta(days=value)
    if unit in {"business_days", "working_days"}:
        return _add_business_days(anchor, value)
    if unit == "weeks":
        return anchor + timedelta(weeks=value)
    if unit == "months":
        return _add_months(anchor, value)
    if unit == "years":
        return _add_months(anchor, value * 12)
    raise ValueError(f"Cannot add duration for deadline_unit {unit!r}.")


def _add_business_days(anchor: date, days: int) -> date:
    """Add Monday-Friday business days in constant time.

    Full weeks of five business days equal seven calendar days. Weekend start
    dates are treated like the preceding Friday, matching the previous
    day-by-day loop.
    """

    if days == 0:
        return anchor
    start = anchor
    weekday = start.weekday()
    if weekday >= 5:
        start = start - timedelta(days=weekday - 4)
        weekday = 4
    days_left_this_week = 4 - weekday
    if days <= days_left_this_week:
        return start + timedelta(days=days)
    remaining = days - days_left_this_week
    friday = start + timedelta(days=days_left_this_week)
    weeks, remainder = divmod(remaining, 5)
    result = friday + timedelta(days=weeks * 7)
    if remainder:
        result += timedelta(days=2 + remainder)
    return result


def _add_months(anchor: date, months: int) -> date:
    year = anchor.year + (anchor.month - 1 + months) // 12
    month = (anchor.month - 1 + months) % 12 + 1
    day = min(anchor.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)
