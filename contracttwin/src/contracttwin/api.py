"""HTTP service for one agreement reading.

Readings are stored in SQLite so they survive a restart. Each agreement can
have more than one version. The service does not write the cockpit database,
and it does not decide that a reading is approved.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3

from fastapi import APIRouter, Depends, FastAPI, File, Form, Header, HTTPException, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from contracttwin.ingest import MAX_DOCUMENTS, MAX_UPLOAD_BYTES, Extraction, IngestError, extract_upload
from contracttwin.llm import OptionalLlmExtractor
from contracttwin.models import (
    AgreementAnalysis,
    AgreementInput,
    Annotation,
    AuditEvent,
    InputDocument,
    ReadingVersion,
    Revision,
)
from contracttwin.obligations_csv import (
    ObligationsCsvError,
    build_analysis_from_obligations_csv,
    parse_obligations_csv,
)
from contracttwin.pipeline import AnalysisRequest, analyze
from contracttwin.forecast_scenario import ForecastScenarioResult, Timing, run_forecast_scenario
from contracttwin.price_scenario import PriceScenarioResult, run_price_scenario
from contracttwin.repository import ReadingRepository, SqliteReadingRepository
from contracttwin.textutil import sha256_text

_repository: ReadingRepository | None = None
_repository_path: str | None = None


def create_app() -> FastAPI:
    app = FastAPI(
        title="ContractTwin Core",
        version="0.2.0",
        summary="Source-grounded reading of an EMS customer agreement and its amendments.",
    )
    protected = APIRouter(dependencies=[Depends(require_api_key)])

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "contracttwin-core", "version": "0.2.0"}

    @protected.post("/v1/documents/extract", response_model=DocumentExtraction)
    async def extract_document(
        file: UploadFile = File(...),
        actor: str = Depends(require_api_key),
    ) -> DocumentExtraction:
        """Return operative text for one upload. Comments and redlines stay off that text."""

        name = file.filename or ""
        if not name or "/" in name or "\\" in name:
            raise HTTPException(status_code=400, detail="Each uploaded file needs its own plain file name.")
        try:
            data = await _read_capped(file)
            # Parsing Word packages is CPU-bound; keep the event loop free for other requests.
            extraction = await run_in_threadpool(extract_upload, name, data)
        except (IngestError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        # SQLite audit writes are blocking; keep them off the event loop.
        await run_in_threadpool(
            get_repository().append_audit,
            actor,
            "document.extracted",
            None,
            None,
            f"Extracted operative text from {name}.",
        )
        return DocumentExtraction(
            filename=name,
            text=extraction.text,
            revisions=list(extraction.revisions),
            annotations=list(extraction.annotations),
            warnings=list(extraction.warnings),
        )

    @protected.post("/v1/agreements", response_model=AgreementAnalysis)
    def create_agreement(body: AgreementInput, actor: str = Depends(require_api_key)) -> AgreementAnalysis:
        if body.base.role != "base":
            raise HTTPException(status_code=400, detail="The first document must be the base agreement.")
        if body.base.text is None:
            raise HTTPException(status_code=400, detail="The base agreement needs text. Use the file endpoint for PDF or Word.")
        if 1 + len(body.amendments) > MAX_DOCUMENTS:
            raise HTTPException(status_code=400, detail=f"Send at most {MAX_DOCUMENTS} documents.")
        for amendment in body.amendments:
            if amendment.role != "amendment":
                raise HTTPException(status_code=400, detail="Later documents must be amendments.")
            if amendment.text is None:
                raise HTTPException(status_code=400, detail=f"{amendment.name} needs text.")
        base = Extraction(text=body.base.text)
        amendments = [Extraction(text=item.text or "") for item in body.amendments]
        return _read(body, base, amendments, actor)

    @protected.post("/v1/price-scenarios", response_model=PriceScenarioResult)
    def create_price_scenario(body: PriceScenarioRequest, actor: str = Depends(require_api_key)) -> PriceScenarioResult:
        """Temporary annual price-increase check. Not stored and not written to the audit log."""

        del actor  # Authenticated caller only; this path never records the request.
        if body.base.role != "base":
            raise HTTPException(status_code=400, detail="The first document must be the base agreement.")
        if body.base.text is None:
            raise HTTPException(status_code=400, detail="The base agreement needs text.")
        if 1 + len(body.amendments) > MAX_DOCUMENTS:
            raise HTTPException(status_code=400, detail=f"Send at most {MAX_DOCUMENTS} documents.")
        for amendment in body.amendments:
            if amendment.role != "amendment":
                raise HTTPException(status_code=400, detail="Later documents must be amendments.")
            if amendment.text is None:
                raise HTTPException(status_code=400, detail=f"{amendment.name} needs text.")
        try:
            quantity = _optional_quantity(body.quantity)
            return run_price_scenario(
                AnalysisRequest(
                    base_name=body.base.name,
                    base_text=body.base.text,
                    base_manifest_effective_date=body.base.effective_date,
                    base_filename=body.base.filename,
                    amendments=[
                        (item.name, item.text or "", item.effective_date) for item in body.amendments
                    ],
                    amendment_filenames=[item.filename for item in body.amendments],
                    extractor=_selected_extractor(),
                ),
                product=body.product,
                proposed_increase_percent=body.proposed_increase_percent,
                quantity=quantity,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @protected.post("/v1/forecast-scenarios", response_model=ForecastScenarioResult)
    def create_forecast_scenario(
        body: ForecastScenarioRequest, actor: str = Depends(require_api_key)
    ) -> ForecastScenarioResult:
        """Temporary forecast-reduction check. Not stored and not written to the audit log."""

        del actor  # Authenticated caller only; this path never records the request.
        if body.base.role != "base":
            raise HTTPException(status_code=400, detail="The first document must be the base agreement.")
        if body.base.text is None:
            raise HTTPException(status_code=400, detail="The base agreement needs text.")
        if 1 + len(body.amendments) > MAX_DOCUMENTS:
            raise HTTPException(status_code=400, detail=f"Send at most {MAX_DOCUMENTS} documents.")
        for amendment in body.amendments:
            if amendment.role != "amendment":
                raise HTTPException(status_code=400, detail="Later documents must be amendments.")
            if amendment.text is None:
                raise HTTPException(status_code=400, detail=f"{amendment.name} needs text.")
        try:
            timing = _forecast_timing(body.timing)
            unique_cost = body.unique_materials_actual_cost_usd
            finished_goods = _optional_finished_goods(body.finished_goods_units)
            return run_forecast_scenario(
                AnalysisRequest(
                    base_name=body.base.name,
                    base_text=body.base.text,
                    base_manifest_effective_date=body.base.effective_date,
                    base_filename=body.base.filename,
                    amendments=[
                        (item.name, item.text or "", item.effective_date) for item in body.amendments
                    ],
                    amendment_filenames=[item.filename for item in body.amendments],
                    extractor=_selected_extractor(),
                ),
                product=body.product,
                forecast_units=body.forecast_units,
                proposed_reduction_units=body.proposed_reduction_units,
                timing=timing,
                unique_materials_actual_cost_usd=unique_cost,
                finished_goods_units=finished_goods,
                standard_materials_actual_cost_usd=body.standard_materials_actual_cost_usd,
                purchase_to_demand_days=body.purchase_to_demand_days,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @protected.post("/v1/agreements/files", response_model=AgreementAnalysis)
    async def create_agreement_from_files(
        manifest: str = Form(...),
        files: list[UploadFile] = File(...),
        actor: str = Depends(require_api_key),
    ) -> AgreementAnalysis:
        try:
            payload = json.loads(manifest)
            body = AgreementInput.model_validate(payload)
        except (json.JSONDecodeError, ValidationError) as exc:
            raise HTTPException(status_code=400, detail="The manifest is not a valid agreement description.") from exc
        if 1 + len(body.amendments) > MAX_DOCUMENTS:
            raise HTTPException(status_code=400, detail=f"Send at most {MAX_DOCUMENTS} documents.")
        uploaded: dict[str, tuple[str, bytes]] = {}
        try:
            if len(files) > MAX_DOCUMENTS:
                raise ValueError(f"Send at most {MAX_DOCUMENTS} files.")
            for upload in files:
                name = upload.filename or ""
                if not name or "/" in name or "\\" in name or name in uploaded:
                    raise ValueError("Each uploaded file needs its own plain file name.")
                uploaded[name] = (name, await _read_capped(upload))
            base = _extraction_for(body.base, uploaded)
            amendments = [_extraction_for(item, uploaded) for item in body.amendments]
        except (IngestError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _read(body, base, amendments, actor)

    @protected.post("/v1/agreements/obligations-csv", response_model=AgreementAnalysis)
    async def import_obligations_csv(
        response: Response,
        file: UploadFile = File(...),
        source: UploadFile = File(...),
        agreement_key: str | None = Form(default=None),
        actor: str = Depends(require_api_key),
    ) -> AgreementAnalysis:
        """Import a Native v2 obligations CSV with exact-quote verification. Synthetic data only in tests."""

        csv_name = file.filename or ""
        if not csv_name.lower().endswith(".csv"):
            raise HTTPException(status_code=400, detail="The obligations upload must be a .csv file.")
        try:
            csv_bytes = await _read_capped(file)
            source_bytes = await _read_capped(source)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            source_text = source_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail="The source file is not valid UTF-8.") from exc

        form_key = (agreement_key or "").strip() or None
        try:
            stored, import_result = await run_in_threadpool(
                _import_obligations_csv,
                csv_bytes,
                source_text,
                source.filename,
                form_key,
                actor,
            )
        except ObligationsCsvError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=409,
                detail="A concurrent write blocked storing this obligations CSV import.",
            ) from exc
        response.headers["X-Import-Result"] = import_result
        return stored

    @protected.get("/v1/agreements/{analysis_id}", response_model=AgreementAnalysis)
    def get_agreement(analysis_id: str, actor: str = Depends(require_api_key)) -> AgreementAnalysis:
        found = get_repository().get(analysis_id)
        if found is None:
            raise HTTPException(status_code=404, detail="No reading with that id is stored.")
        get_repository().append_audit(actor, "reading.read", found.agreement_key, found.analysis_id, "Read a stored reading.")
        return found

    @protected.get("/v1/agreement-versions", response_model=list[ReadingVersion])
    def list_versions(agreement_key: str, actor: str = Depends(require_api_key)) -> list[ReadingVersion]:
        if not agreement_key.strip():
            raise HTTPException(status_code=400, detail="Provide an agreement_key.")
        versions = get_repository().versions(agreement_key)
        get_repository().append_audit(actor, "versions.listed", agreement_key, None, f"Listed {len(versions)} versions.")
        return versions

    @protected.post("/v1/agreements/{analysis_id}/looked-at")
    def mark_looked_at(analysis_id: str, actor: str = Depends(require_api_key)) -> dict[str, str]:
        found = get_repository().get(analysis_id)
        if found is None:
            raise HTTPException(status_code=404, detail="No reading with that id is stored.")
        message = "A person looked at this sample. This is not an approval."
        get_repository().append_audit(actor, "reading.looked_at", found.agreement_key, found.analysis_id, message)
        return {"analysis_id": found.analysis_id, "message": message}

    @protected.get("/v1/audit", response_model=list[AuditEvent])
    def list_audit() -> list[AuditEvent]:
        return get_repository().list_audit()

    app.include_router(protected)
    return app


class DocumentExtraction(BaseModel):
    """Operative agreement text from one file. Revisions and comments are separate."""

    model_config = ConfigDict(extra="forbid")

    filename: str
    text: str
    revisions: list[Revision] = Field(default_factory=list)
    annotations: list[Annotation] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class PriceScenarioRequest(BaseModel):
    """Non-persisting annual price-increase inputs. The scenario is never stored."""

    model_config = ConfigDict(extra="forbid")

    base: InputDocument
    amendments: list[InputDocument] = Field(default_factory=list)
    agreement_key: str | None = Field(default=None, max_length=200)
    product: str = Field(min_length=1, max_length=80)
    proposed_increase_percent: str | float | int
    quantity: int | None = None


class ForecastScenarioRequest(BaseModel):
    """Non-persisting forecast-reduction inputs. The scenario is never stored."""

    model_config = ConfigDict(extra="forbid")

    base: InputDocument
    amendments: list[InputDocument] = Field(default_factory=list)
    agreement_key: str | None = Field(default=None, max_length=200)
    product: str = Field(min_length=1, max_length=80)
    forecast_units: str | int | float
    proposed_reduction_units: str | int | float
    timing: str
    unique_materials_actual_cost_usd: str | int | float | None = None
    finished_goods_units: int | None = None
    standard_materials_actual_cost_usd: str | int | float | None = None
    purchase_to_demand_days: str | int | None = None

    @field_validator("standard_materials_actual_cost_usd", "purchase_to_demand_days", mode="before")
    @classmethod
    def _reject_bool_standard_materials_inputs(cls, value: object) -> object:
        # JSON true/false must not become 1/0. The core API rejects Python bools too.
        if isinstance(value, bool):
            raise ValueError("Boolean values are not accepted for standard-materials inputs.")
        return value


def require_api_key(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> str:
    expected = os.environ.get("CONTRACTTWIN_API_KEY", "")
    if not expected:
        raise HTTPException(status_code=503, detail="The service has no API key configured.")
    presented = ""
    if authorization and authorization.lower().startswith("bearer "):
        presented = authorization[7:].strip()
    elif x_api_key:
        presented = x_api_key.strip()
    if not presented or not _keys_match(presented, expected):
        raise HTTPException(status_code=401, detail="The API key was missing or wrong.")
    return _key_fingerprint(presented)


def get_repository() -> ReadingRepository:
    global _repository, _repository_path
    path = os.environ.get("CONTRACTTWIN_DB_PATH", "data/contracttwin.sqlite")
    if _repository is None or _repository_path != path:
        _repository = SqliteReadingRepository(path)
        _repository_path = path
    return _repository


def clear_store() -> None:
    """Point the service at the current database path, dropping a test file if asked."""

    global _repository, _repository_path
    path = os.environ.get("CONTRACTTWIN_DB_PATH", "data/contracttwin.sqlite")
    if os.environ.get("CONTRACTTWIN_DB_RESET") == "1" and os.path.exists(path):
        os.remove(path)
    _repository = None
    _repository_path = None


def _import_obligations_csv(
    csv_bytes: bytes,
    source_text: str,
    source_filename: str | None,
    form_agreement_key: str | None,
    actor: str,
) -> tuple[AgreementAnalysis, str]:
    """Parse, quote-check, and store a CSV import. Blocking; call from a worker thread."""

    parsed = parse_obligations_csv(csv_bytes, form_agreement_key=form_agreement_key)
    analysis = build_analysis_from_obligations_csv(
        parsed,
        source_text=source_text,
        source_filename=source_filename,
    )
    repository = get_repository()
    # created/reused comes from the store itself so overlapping identical imports
    # cannot both report "created" from a stale versions() snapshot.
    stored, created = repository.save_with_status(analysis, parsed.agreement_key)
    import_result = "created" if created else "reused"
    action = "reading.created" if created else "reading.reused"
    repository.append_audit(
        actor,
        action,
        stored.agreement_key,
        stored.analysis_id,
        f"Version {stored.version} of the obligations CSV reading.",
    )
    return stored, import_result


def _read(body: AgreementInput, base: Extraction, amendments: list[Extraction], actor: str) -> AgreementAnalysis:
    request = AnalysisRequest(
        base_name=body.base.name,
        base_text=base.text,
        base_manifest_effective_date=body.base.effective_date,
        base_filename=body.base.filename,
        amendments=[(item.name, extraction.text, item.effective_date) for item, extraction in zip(body.amendments, amendments, strict=True)],
        amendment_filenames=[item.filename for item in body.amendments],
        extractor=_selected_extractor(),
        typed_quarter_end=body.typed_quarter_end,
    )
    try:
        analysis = analyze(request)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _attach(analysis, [base, *amendments])
    agreement_key = (body.agreement_key or "").strip() or f"base-{sha256_text(base.text)[:16]}"
    repository = get_repository()
    prior = {item.analysis_id for item in repository.versions(agreement_key)}
    stored = repository.save(analysis, agreement_key)
    action = "reading.reused" if stored.analysis_id in prior else "reading.created"
    repository.append_audit(
        actor,
        action,
        stored.agreement_key,
        stored.analysis_id,
        f"Version {stored.version} of the agreement reading.",
    )
    return stored


def _attach(analysis: AgreementAnalysis, extractions: list[Extraction]) -> None:
    for document, extraction in zip(analysis.documents, extractions, strict=False):
        document.revisions = list(extraction.revisions)
        document.annotations = list(extraction.annotations)
        document.extraction_warnings = list(extraction.warnings)
        analysis.warnings.extend(extraction.warnings)


def _extraction_for(document, uploaded: dict[str, tuple[str, bytes]]) -> Extraction:
    if document.filename:
        if document.filename not in uploaded:
            raise ValueError(f"The upload is missing {document.filename}.")
        filename, data = uploaded[document.filename]
        return extract_upload(filename, data)
    if document.text:
        return Extraction(text=document.text)
    raise ValueError(f"{document.name} needs a file or text.")


async def _read_capped(upload: UploadFile) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        block = await upload.read(65536)
        if not block:
            break
        total += len(block)
        if total > MAX_UPLOAD_BYTES:
            raise ValueError(f"A file is larger than {MAX_UPLOAD_BYTES} bytes.")
        chunks.append(block)
    if not chunks:
        raise ValueError("An uploaded file is empty.")
    return b"".join(chunks)


def _selected_extractor() -> OptionalLlmExtractor | None:
    if os.environ.get("CONTRACTTWIN_EXTRACTOR") != "llm":
        return None
    return OptionalLlmExtractor()


def _key_fingerprint(secret: str) -> str:
    return "key:" + hashlib.sha256(secret.encode("utf-8")).hexdigest()[:12]


def _keys_match(presented: str, expected: str) -> bool:
    return hmac.compare_digest(
        hashlib.sha256(presented.encode("utf-8")).digest(),
        hashlib.sha256(expected.encode("utf-8")).digest(),
    )


def _optional_quantity(value: int | None) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError("Quantity must be a positive whole number when provided.")
    return value


def _optional_finished_goods(value: int | None) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError("Finished goods units must be a whole number from 0 through the proposed reduction.")
    return value


def _forecast_timing(value: str) -> Timing:
    timing = (value or "").strip()
    if timing not in ("outside_firm_period", "inside_firm_period"):
        raise ValueError("Choose whether the reduction is outside or inside the Firm Period.")
    return timing  # type: ignore[return-value]


app = create_app()
