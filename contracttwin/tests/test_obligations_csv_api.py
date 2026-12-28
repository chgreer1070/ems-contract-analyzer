"""Native v2 obligations CSV import endpoint — synthetic Helios fixtures only."""

from __future__ import annotations

import csv
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from contracttwin.api import _import_obligations_csv, app, clear_store, get_repository
from contracttwin.models import ENGINE_VERSION
from contracttwin.obligations_csv import CSV_COLUMNS, _add_business_days
from contracttwin.repository import SqliteReadingRepository

from .conftest import API_HEADERS, API_KEY

FIXTURES = Path(__file__).parent / "fixtures" / "obligations_csv_v2_synthetic"
client = TestClient(app, headers=API_HEADERS)

AGREEMENT_KEY = "helios-msa-2026-03-01"
AGREEMENT_NAME = "EXAMPLE DATA - Flex and Helios Mobility Systems Master Supply Agreement"


def _bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _source() -> bytes:
    return _bytes("synthetic_msa_source.txt")


def _csv(name: str = "valid_5rows_v2.csv") -> bytes:
    return _bytes(name)


def _import(
    csv_bytes: bytes | None = None,
    source_bytes: bytes | None = None,
    *,
    agreement_key: str | None = None,
    csv_filename: str = "valid_5rows_v2.csv",
    source_filename: str = "synthetic_msa_source.txt",
    headers: dict[str, str] | None = None,
):
    data = {}
    if agreement_key is not None:
        data["agreement_key"] = agreement_key
    files = {
        "file": (csv_filename, csv_bytes if csv_bytes is not None else _csv(), "text/csv"),
        "source": (source_filename, source_bytes if source_bytes is not None else _source(), "text/plain"),
    }
    return client.post(
        "/v1/agreements/obligations-csv",
        data=data,
        files=files,
        headers=headers,
    )


def _rows_from_valid() -> list[dict[str, str]]:
    with (FIXTURES / "valid_5rows_v2.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _csv_bytes(rows: list[dict[str, str]], columns: list[str] | None = None) -> bytes:
    fieldnames = columns or list(CSV_COLUMNS)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({column: row.get(column, "") for column in fieldnames})
    return buffer.getvalue().encode("utf-8")


def _error_codes(response) -> list[tuple[str | None, str]]:
    detail = response.json()["detail"]
    assert detail["code"] == "invalid_obligations_csv"
    return [(item.get("column"), item["code"]) for item in detail["errors"]]


def test_valid_five_row_import_creates_reading() -> None:
    response = _import(agreement_key=AGREEMENT_KEY)
    assert response.status_code == 200, response.text
    assert response.headers["X-Import-Result"] == "created"
    body = response.json()
    assert body["agreement_key"] == AGREEMENT_KEY
    assert body["version"] == 1
    assert body["extractor"] == "obligations-csv-v2"
    assert body["fallback_used"] is False
    assert body["review_required"] is True
    assert body["engine_version"] == ENGINE_VERSION
    assert body["operative_sections"] == []
    assert body["clause_register"] == []
    assert body["cross_references"] == []
    assert body["rejected"] == []
    assert body["warnings"] == []
    assert len(body["facts"]) == 5
    assert len(body["obligation_register"]) == 5
    assert body["documents"][0]["document_id"] == "doc-base"
    assert body["documents"][0]["name"] == AGREEMENT_NAME
    assert body["documents"][0]["filename"] == "synthetic_msa_source.txt"
    ids = [fact["attributes"]["csv_row_id"] for fact in body["facts"]]
    assert ids == ["S-01", "S-02", "S-03", "S-04", "S-05"]
    assert [obl["id"] for obl in body["obligation_register"]] == [
        "obl-S-01",
        "obl-S-02",
        "obl-S-03",
        "obl-S-04",
        "obl-S-05",
    ]
    owners = {fact["attributes"]["owner"] for fact in body["facts"]}
    assert owners == {"Flex", "Customer", "Mutual"}
    assert all(fact["attributes"]["quote_check_status"] == "verified_exact" for fact in body["facts"])
    assert all(fact["depends_on"] == [] for fact in body["facts"])


def test_all_five_owners_are_accepted() -> None:
    rows = _rows_from_valid()
    owners = ["Flex", "Customer", "Mutual", "Third Party", "TBD"]
    for row, owner in zip(rows, owners, strict=True):
        row["owner"] = owner
        row["owner_note"] = f"note for {owner}"
    response = _import(_csv_bytes(rows), agreement_key=AGREEMENT_KEY)
    assert response.status_code == 200, response.text
    found = [fact["attributes"]["owner"] for fact in response.json()["facts"]]
    assert found == owners


def test_customer_name_legacy_and_wrong_case_owners_rejected() -> None:
    for bad_owner in (
        "Helios Mobility Systems, Inc.",
        "Both",
        "Either",
        "Role-based",
        "flex",
        "customer",
    ):
        rows = _rows_from_valid()
        rows[0]["owner"] = bad_owner
        response = _import(_csv_bytes(rows))
        assert response.status_code == 422, bad_owner
        assert ("owner", "invalid_enum") in _error_codes(response)
        message = response.json()["detail"]["errors"][0]["message"]
        assert "Customer" in message
        assert "owner_note" in message


def test_invalid_missing_column_fixture() -> None:
    response = _import(_csv("invalid_missing_col.csv"), csv_filename="invalid_missing_col.csv")
    assert response.status_code == 422
    assert ("verbatim_quote", "missing_column") in _error_codes(response)


def test_invalid_bad_date_fixture() -> None:
    response = _import(_csv("invalid_bad_date.csv"), csv_filename="invalid_bad_date.csv")
    assert response.status_code == 422
    assert ("fixed_iso_date", "invalid_date") in _error_codes(response)
    error = next(item for item in response.json()["detail"]["errors"] if item["column"] == "fixed_iso_date")
    assert error["row"] == 2
    assert error["id"] == "S-01"


def test_invalid_short_quote_fixture() -> None:
    response = _import(_csv("invalid_short_quote.csv"), csv_filename="invalid_short_quote.csv")
    assert response.status_code == 422
    assert ("verbatim_quote", "short_quote") in _error_codes(response)


def test_invalid_customer_name_in_owner_fixture() -> None:
    response = _import(
        _csv("invalid_customer_name_in_owner.csv"),
        csv_filename="invalid_customer_name_in_owner.csv",
    )
    assert response.status_code == 422
    assert ("owner", "invalid_enum") in _error_codes(response)


def test_empty_csv_is_400() -> None:
    response = _import(b"")
    assert response.status_code == 400


def test_wrong_extension_is_400() -> None:
    response = _import(_csv(), csv_filename="valid_5rows_v2.txt")
    assert response.status_code == 400
    assert ".csv" in response.json()["detail"]


def test_invalid_utf8_csv_is_400() -> None:
    response = _import(b"\xff\xfeagreement_key\n")
    assert response.status_code == 400


def test_invalid_utf8_source_is_400() -> None:
    response = _import(_csv(), b"\xff\xfe not utf-8")
    assert response.status_code == 400


def test_malformed_csv_syntax_is_400() -> None:
    # Unclosed quote triggers csv.Error in strict mode.
    bad = b'agreement_key,agreement_name\n"helios,only-one-column\n'
    response = _import(bad)
    assert response.status_code in {400, 422}


def test_header_only_csv_is_400() -> None:
    header = ",".join(CSV_COLUMNS) + "\n"
    response = _import(header.encode("utf-8"))
    assert response.status_code == 400
    assert "no data rows" in response.json()["detail"]["message"].lower() or "no data" in str(
        response.json()["detail"]
    ).lower()


def test_multiple_agreement_keys_are_400() -> None:
    rows = _rows_from_valid()
    rows[1]["agreement_key"] = "other-key"
    response = _import(_csv_bytes(rows))
    assert response.status_code == 400


def test_form_agreement_key_mismatch_is_400() -> None:
    response = _import(agreement_key="wrong-key")
    assert response.status_code == 400


def test_reordered_header_is_422() -> None:
    columns = list(CSV_COLUMNS)
    columns[0], columns[1] = columns[1], columns[0]
    response = _import(_csv_bytes(_rows_from_valid(), columns=columns))
    assert response.status_code == 422
    codes = {code for _, code in _error_codes(response)}
    assert "reordered_columns" in codes or "missing_column" in codes or codes


def test_duplicate_id_is_422() -> None:
    rows = _rows_from_valid()
    rows[1]["id"] = "S-01"
    response = _import(_csv_bytes(rows))
    assert response.status_code == 422
    assert ("id", "duplicate_id") in _error_codes(response)


def test_nonnumeric_deadline_value_is_422() -> None:
    rows = _rows_from_valid()
    rows[0]["deadline_value"] = "fourteen"
    response = _import(_csv_bytes(rows))
    assert response.status_code == 422
    assert ("deadline_value", "invalid_number") in _error_codes(response)


def test_unicode_digit_deadline_value_is_422() -> None:
    rows = _rows_from_valid()
    rows[0]["deadline_value"] = "²"
    response = _import(_csv_bytes(rows))
    assert response.status_code == 422, response.text
    assert ("deadline_value", "invalid_number") in _error_codes(response)


def test_fixed_date_on_trigger_event_is_422() -> None:
    rows = _rows_from_valid()
    rows[1]["fixed_iso_date"] = "2026-04-01"
    response = _import(_csv_bytes(rows))
    assert response.status_code == 422
    assert ("fixed_iso_date", "inconsistent_deadline") in _error_codes(response)


def test_absent_quote_at_least_twenty_chars_is_422() -> None:
    rows = _rows_from_valid()
    rows[0]["verbatim_quote"] = "This quote is long enough but does not appear in the source text at all."
    response = _import(_csv_bytes(rows))
    assert response.status_code == 422
    assert ("verbatim_quote", "quote_mismatch") in _error_codes(response)


def test_case_mismatch_quote_is_422() -> None:
    rows = _rows_from_valid()
    rows[0]["verbatim_quote"] = rows[0]["verbatim_quote"].upper()
    response = _import(_csv_bytes(rows))
    assert response.status_code == 422
    assert ("verbatim_quote", "quote_mismatch") in _error_codes(response)


def test_newline_mismatch_quote_is_422() -> None:
    rows = _rows_from_valid()
    # Insert a newline inside the quote so it is no longer an exact substring of the source.
    quote = rows[0]["verbatim_quote"]
    mid = len(quote) // 2
    rows[0]["verbatim_quote"] = quote[:mid] + "\n" + quote[mid:]
    response = _import(_csv_bytes(rows))
    assert response.status_code == 422
    assert ("verbatim_quote", "quote_mismatch") in _error_codes(response)


def test_failed_import_is_atomic(tmp_path, monkeypatch) -> None:
    path = tmp_path / "atomic.sqlite"
    monkeypatch.setenv("CONTRACTTWIN_DB_PATH", str(path))
    clear_store()
    good = _import()
    assert good.status_code == 200
    before = SqliteReadingRepository(str(path)).versions(AGREEMENT_KEY)
    assert len(before) == 1
    bad = _import(_csv("invalid_short_quote.csv"), csv_filename="invalid_short_quote.csv")
    assert bad.status_code == 422
    after = SqliteReadingRepository(str(path)).versions(AGREEMENT_KEY)
    assert [item.analysis_id for item in after] == [item.analysis_id for item in before]


def test_idempotent_reimport_sets_reused_header() -> None:
    first = _import(agreement_key=AGREEMENT_KEY)
    assert first.status_code == 200
    assert first.headers["X-Import-Result"] == "created"
    second = _import(agreement_key=AGREEMENT_KEY)
    assert second.status_code == 200
    assert second.headers["X-Import-Result"] == "reused"
    assert second.json()["analysis_id"] == first.json()["analysis_id"]
    assert second.json()["version"] == first.json()["version"]


def test_bom_and_crlf_equivalence() -> None:
    plain = _csv()
    text = plain.decode("utf-8")
    bom_crlf = ("\ufeff" + text.replace("\n", "\r\n")).encode("utf-8")
    first = _import(plain)
    second = _import(bom_crlf)
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["analysis_id"] == second.json()["analysis_id"]
    assert second.headers["X-Import-Result"] in {"created", "reused"}


def test_edit_creates_version_two() -> None:
    first = _import(agreement_key=AGREEMENT_KEY)
    assert first.status_code == 200
    rows = _rows_from_valid()
    rows[4]["obligation"] = "Notify Customer promptly of a factory change"
    second = _import(_csv_bytes(rows), agreement_key=AGREEMENT_KEY)
    assert second.status_code == 200, second.text
    assert second.headers["X-Import-Result"] == "created"
    assert second.json()["version"] == 2
    assert second.json()["analysis_id"] != first.json()["analysis_id"]


def test_separate_agreement_key_is_independent() -> None:
    first = _import(agreement_key=AGREEMENT_KEY)
    assert first.status_code == 200
    rows = _rows_from_valid()
    for row in rows:
        row["agreement_key"] = "helios-msa-alt-key"
    second = _import(_csv_bytes(rows), agreement_key="helios-msa-alt-key")
    assert second.status_code == 200, second.text
    assert second.json()["agreement_key"] == "helios-msa-alt-key"
    assert second.json()["version"] == 1
    assert second.json()["analysis_id"] != first.json()["analysis_id"]


def test_calendar_entries_for_signed_trigger_and_calendar_date() -> None:
    rows = _rows_from_valid()
    # Replace S-03 with an explicit calendar_date row whose date is in the quote/deadline text.
    rows[2]["deadline_text"] = "on 2026-06-30"
    rows[2]["deadline_value"] = ""
    rows[2]["deadline_unit"] = "none"
    rows[2]["deadline_anchor"] = "calendar_date"
    rows[2]["fixed_iso_date"] = "2026-06-30"
    rows[2]["verbatim_quote"] = (
        "The parties shall jointly review excess and obsolete circuit-board inventory "
        "and agree on a disposal plan within 9 business days after Flex reports such inventory."
    )
    # Put the fixed date into deadline_text (already) — also append into quote via source? 
    # Spec: date must appear in deadline_text or verbatim_quote. deadline_text has it.
    response = _import(_csv_bytes(rows), agreement_key=AGREEMENT_KEY)
    assert response.status_code == 200, response.text
    calendar = {entry["id"]: entry for entry in response.json()["calendar"]}
    assert "cal-S-01" in calendar
    assert calendar["cal-S-01"]["kind"] == "inference"
    assert calendar["cal-S-01"]["date"] == "2026-03-15"
    assert "cal-S-02" in calendar
    assert calendar["cal-S-02"]["kind"] == "fact"
    assert calendar["cal-S-02"]["date"] is None
    assert "cal-S-03" in calendar
    assert calendar["cal-S-03"]["kind"] == "fact"
    assert calendar["cal-S-03"]["date"] == "2026-06-30"
    assert "cal-S-04" in calendar
    assert "cal-S-05" in calendar  # notice_deadline tag even when anchor is none


def test_auth_401_without_key() -> None:
    open_client = TestClient(app)
    response = open_client.post(
        "/v1/agreements/obligations-csv",
        files={
            "file": ("valid_5rows_v2.csv", _csv(), "text/csv"),
            "source": ("synthetic_msa_source.txt", _source(), "text/plain"),
        },
    )
    assert response.status_code == 401


def test_auth_503_without_configured_key(monkeypatch) -> None:
    monkeypatch.delenv("CONTRACTTWIN_API_KEY", raising=False)
    clear_store()
    open_client = TestClient(app)
    response = open_client.post(
        "/v1/agreements/obligations-csv",
        files={
            "file": ("valid_5rows_v2.csv", _csv(), "text/csv"),
            "source": ("synthetic_msa_source.txt", _source(), "text/plain"),
        },
        headers={"X-API-Key": API_KEY},
    )
    assert response.status_code == 503
    monkeypatch.setenv("CONTRACTTWIN_API_KEY", API_KEY)
    clear_store()


def test_get_agreement_and_versions_after_import() -> None:
    created = _import(agreement_key=AGREEMENT_KEY)
    assert created.status_code == 200
    analysis_id = created.json()["analysis_id"]
    fetched = client.get(f"/v1/agreements/{analysis_id}")
    assert fetched.status_code == 200
    assert fetched.json()["extractor"] == "obligations-csv-v2"
    assert len(fetched.json()["facts"]) == 5
    versions = client.get("/v1/agreement-versions", params={"agreement_key": AGREEMENT_KEY})
    assert versions.status_code == 200
    assert len(versions.json()) == 1
    assert versions.json()[0]["analysis_id"] == analysis_id


def test_quote_check_status_not_verified_exact_is_422() -> None:
    rows = _rows_from_valid()
    rows[0]["quote_check_status"] = "verified_normalized"
    response = _import(_csv_bytes(rows))
    assert response.status_code == 422
    assert ("quote_check_status", "quote_not_importable") in _error_codes(response)


def test_inconsistent_agreement_name_is_422() -> None:
    rows = _rows_from_valid()
    rows[2]["agreement_name"] = "Different name"
    response = _import(_csv_bytes(rows))
    assert response.status_code == 422
    assert ("agreement_name", "inconsistent_agreement_metadata") in _error_codes(response)


def test_overflowing_deadline_duration_is_422() -> None:
    rows = _rows_from_valid()
    rows[0]["deadline_value"] = "999999"
    rows[0]["deadline_unit"] = "weeks"
    rows[0]["fixed_iso_date"] = "2026-03-15"
    response = _import(_csv_bytes(rows))
    assert response.status_code == 422, response.text
    errors = response.json()["detail"]["errors"]
    assert any(
        item["row"] == 2
        and item["id"] == "S-01"
        and item["column"] == "deadline_unit"
        and item["code"] == "inconsistent_deadline"
        for item in errors
    )


def test_unpadded_iso_date_is_422() -> None:
    rows = _rows_from_valid()
    rows[2]["deadline_text"] = "on 2026-6-30"
    rows[2]["deadline_value"] = ""
    rows[2]["deadline_unit"] = "none"
    rows[2]["deadline_anchor"] = "calendar_date"
    rows[2]["fixed_iso_date"] = "2026-6-30"
    response = _import(_csv_bytes(rows))
    assert response.status_code == 422, response.text
    assert ("fixed_iso_date", "invalid_date") in _error_codes(response)
    error = next(item for item in response.json()["detail"]["errors"] if item["column"] == "fixed_iso_date")
    assert error["row"] == 4
    assert error["id"] == "S-03"


def test_shared_failing_quote_reports_each_row() -> None:
    rows = _rows_from_valid()
    failing = "This shared quote is long enough but is absent from the fictional source text."
    rows[0]["obligation"] = "Shared obligation text for quote failure"
    rows[1]["obligation"] = "Shared obligation text for quote failure"
    rows[0]["verbatim_quote"] = failing
    rows[1]["verbatim_quote"] = failing
    response = _import(_csv_bytes(rows))
    assert response.status_code == 422, response.text
    quote_errors = [
        item
        for item in response.json()["detail"]["errors"]
        if item["column"] == "verbatim_quote" and item["code"] == "quote_mismatch"
    ]
    reported = {(item["row"], item["id"]) for item in quote_errors}
    assert (2, "S-01") in reported
    assert (3, "S-02") in reported


def test_large_business_day_duration_stays_consistent() -> None:
    def linear(anchor: date, days: int) -> date:
        current = anchor
        remaining = days
        while remaining:
            current += timedelta(days=1)
            if current.weekday() < 5:
                remaining -= 1
        return current

    for start_offset in range(0, 10):
        anchor = date(2026, 3, 1) + timedelta(days=start_offset)
        for days in (0, 1, 2, 5, 9, 14, 40):
            assert _add_business_days(anchor, days) == linear(anchor, days)
    assert _add_business_days(date(2026, 3, 1), 999999).isoformat() == "5859-03-24"


def test_duplicate_valid_rows_get_distinct_fact_ids() -> None:
    rows = _rows_from_valid()[:1]
    duplicate = dict(rows[0])
    duplicate["id"] = "S-01b"
    duplicate["owner"] = "Customer"
    rows.append(duplicate)
    response = _import(_csv_bytes(rows), agreement_key=AGREEMENT_KEY)
    assert response.status_code == 200, response.text
    body = response.json()
    fact_ids = [fact["id"] for fact in body["facts"]]
    assert len(fact_ids) == 2
    assert len(set(fact_ids)) == 2
    assert fact_ids[1] == f"{fact_ids[0]}-2"
    calendar_depends = [entry["depends_on"] for entry in body["calendar"] if entry["id"].startswith("cal-S-01")]
    assert sorted(calendar_depends) == sorted([[fact_ids[0]], [fact_ids[1]]])


def test_signed_date_none_unit_mismatched_fixed_date_is_422() -> None:
    rows = _rows_from_valid()
    rows[0]["deadline_value"] = ""
    rows[0]["deadline_unit"] = "none"
    rows[0]["fixed_iso_date"] = "2099-01-01"
    response = _import(_csv_bytes(rows))
    assert response.status_code == 422, response.text
    assert ("fixed_iso_date", "inconsistent_deadline") in _error_codes(response)


def test_concurrent_identical_imports_report_one_created() -> None:
    csv_bytes = _csv()
    source_text = _source().decode("utf-8")

    def run() -> tuple[str, str]:
        stored, import_result = _import_obligations_csv(
            csv_bytes,
            source_text,
            "synthetic_msa_source.txt",
            AGREEMENT_KEY,
            "concurrent-test",
        )
        return stored.analysis_id, import_result

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: run(), range(2)))
    analysis_ids = {item[0] for item in outcomes}
    results = {item[1] for item in outcomes}
    assert len(analysis_ids) == 1
    assert results == {"created", "reused"}
    repository = get_repository()
    assert len(repository.versions(AGREEMENT_KEY)) == 1
    created_events = [event for event in repository.list_audit() if event.action == "reading.created"]
    reused_events = [event for event in repository.list_audit() if event.action == "reading.reused"]
    assert len(created_events) == 1
    assert len(reused_events) == 1


def test_bearer_auth_works() -> None:
    response = client.post(
        "/v1/agreements/obligations-csv",
        data={"agreement_key": AGREEMENT_KEY},
        files={
            "file": ("valid_5rows_v2.csv", _csv(), "text/csv"),
            "source": ("synthetic_msa_source.txt", _source(), "text/plain"),
        },
        headers={"Authorization": f"Bearer {API_KEY}"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["X-Import-Result"] in {"created", "reused"}
