import { createHash } from "node:crypto";
import { get } from "@vercel/blob";
import { extractDocument } from "@/lib/documentExtraction";
import { accessErrorResponse, requireMatterAccess } from "@/lib/access";
import {
  ContractTwinRequestError,
  runForecastScenario,
  type ContractTwinClauseDetermination,
} from "@/lib/contracttwinCoreClient";
import { databaseConfigured, query } from "@/lib/db";
import { extractMatterDocxOperativeText } from "@/lib/matterDocxOperativeText";
import {
  MatterReadingError,
  assertReadable,
  buildMatterReadingRequest,
  parseForecastScenarioInputs,
  parseMatterReadingDocumentIds,
  projectReadingCitations,
  readMatterReadingBody,
  type MatterReadingDocument,
} from "@/lib/matterDocumentReading.mjs";
import { internalErrorResponse } from "@/lib/safeErrors";

type StoredDocument = {
  id: string;
  filename: string;
  document_type: string;
  extraction_method: string | null;
  extraction_status: string;
  integrity_status: string;
  security_scan_status: string;
  deletion_status: string;
  source_status: string;
  blob_pathname: string;
  mime_type: string;
  server_sha256: string;
};

function toReadingDocument(row: StoredDocument): MatterReadingDocument {
  return {
    id: row.id,
    filename: row.filename,
    documentType: row.document_type,
    extractionMethod: row.extraction_method,
    extractionStatus: row.extraction_status,
    integrityStatus: row.integrity_status,
    securityScanStatus: row.security_scan_status,
    deletionStatus: row.deletion_status,
    sourceStatus: row.source_status,
  };
}

function projectScenarioCitation(
  citation: { document_id: string; document_name: string; section: string | null; quote: string } | null,
  documents: Array<{ id: string; filename: string; serviceName: string }>,
) {
  if (!citation) return null;
  const [projected] = projectReadingCitations([citation], documents);
  return projected ?? null;
}

function projectWithheldDeterminations(
  determinations: ContractTwinClauseDetermination[],
  documents: Array<{ id: string; filename: string; serviceName: string }>,
) {
  return determinations
    .filter((item) => item.outcome === "withheld")
    .map((item) => ({
      determination: item.determination,
      reasonCode: item.reason_code,
      reason: item.reason,
      blockedBy: item.blocked_by,
      citations: item.evidence.map((evidence) => {
        const [projected] = projectReadingCitations([evidence], documents);
        return {
          quote: evidence.quote,
          section: evidence.section,
          originalFilename: projected.originalFilename,
          sourceDocumentId: projected.sourceDocumentId,
          start: evidence.start,
          end: evidence.end,
          locationNote: evidence.location_note ?? null,
        };
      }),
    }));
}

export async function POST(request: Request, context: { params: Promise<{ id: string }> }) {
  try {
    if (!databaseConfigured()) {
      return Response.json({ ok: false, error: "A matter reading needs the matter database." }, { status: 503 });
    }
    const { id } = await context.params;
    await requireMatterAccess(request, id, "VIEW");
    const serviceUrl = process.env.CONTRACTTWIN_CORE_URL;
    const apiKey = process.env.CONTRACTTWIN_API_KEY;
    if (!serviceUrl || !apiKey) return Response.json({ ok: false, error: "The reading service is not configured." }, { status: 503 });
    const body = await readMatterReadingBody(request);
    const { baseDocumentId, amendmentDocumentIds } = parseMatterReadingDocumentIds(body);
    const {
      product,
      forecastUnits,
      proposedReductionUnits,
      timing,
      uniqueMaterialsActualCostUsd,
      finishedGoodsUnits,
      standardMaterialsActualCostUsd,
      purchaseToDemandDays,
    } = parseForecastScenarioInputs(body);
    const ids = [baseDocumentId, ...amendmentDocumentIds];
    const loadSources = () =>
      query<StoredDocument>(
        `select id, filename, document_type, extraction_method, extraction_status, integrity_status,
                security_scan_status, deletion_status, source_status, blob_pathname, mime_type, server_sha256
           from documents
          where matter_id = $1 and id = any($2::uuid[])`,
        [id, ids],
      );
    const stored = await loadSources();
    const assertSourcesUnchanged = async () => {
      await requireMatterAccess(request, id, "VIEW");
      const current = await loadSources();
      const byId = new Map(current.rows.map((document) => [document.id, document]));
      if (
        current.rows.length !== stored.rows.length ||
        stored.rows.some((document) => {
          const latest = byId.get(document.id);
          return !latest || (Object.keys(document) as Array<keyof StoredDocument>).some((key) => latest[key] !== document[key]);
        })
      ) {
        throw new MatterReadingError("The source documents changed during reading. Reload the matter and try again.", 409);
      }
    };
    if (ids.length > 12 || new Set(ids).size !== ids.length) throw new MatterReadingError("Choose at most 12 distinct documents.", 400);
    if (stored.rows.length !== ids.length) throw new MatterReadingError("A selected document is not in this matter.", 404);
    const chunksByDocumentId = new Map<string, string[]>();
    const extractionWarnings: string[] = [];
    let totalCharacters = 0;
    for (const document of stored.rows) {
      assertReadable(toReadingDocument(document));
      const blob = await get(document.blob_pathname, { access: "private", token: process.env.BLOB_READ_WRITE_TOKEN });
      if (!blob || blob.statusCode !== 200 || !blob.stream) throw new MatterReadingError("The verified source file is unavailable.", 409);
      const bytes = await new Response(blob.stream).arrayBuffer();
      const sha = createHash("sha256").update(Buffer.from(bytes)).digest("hex");
      if (sha !== document.server_sha256?.toLowerCase()) throw new MatterReadingError("The source file no longer matches its verified hash.", 409);
      let operativeText: string;
      if (document.extraction_method === "DOCX_OOXML_EVIDENCE") {
        const extracted = await extractMatterDocxOperativeText({
          filename: document.filename,
          bytes,
          mimeType: document.mime_type,
          extractionMethod: document.extraction_method,
          serviceUrl,
          apiKey,
        });
        operativeText = extracted.text;
        extractionWarnings.push(...extracted.warnings.map((warning) => `${document.filename}: ${warning}`));
      } else {
        const extracted = await extractDocument(bytes, document.mime_type);
        if (extracted.method !== document.extraction_method || extracted.canonicalText === undefined) {
          throw new MatterReadingError("Canonical agreement text is unavailable.", 409);
        }
        operativeText = extracted.canonicalText;
        extractionWarnings.push(...extracted.warnings.map((warning) => `${document.filename}: ${warning}`));
      }
      totalCharacters += operativeText.length;
      if (totalCharacters > 1_500_000) throw new MatterReadingError("The extracted text is too large to read in one request.", 413);
      chunksByDocumentId.set(document.id, [operativeText]);
    }
    const reading = buildMatterReadingRequest({
      documents: stored.rows.map(toReadingDocument),
      chunksByDocumentId,
      baseDocumentId,
      amendmentDocumentIds,
    });
    await assertSourcesUnchanged();
    const scenario = await runForecastScenario(
      serviceUrl,
      {
        agreement_key: `matter-forecast-scenario:${id}`,
        base: reading.base,
        amendments: reading.amendments,
        product,
        forecast_units: forecastUnits,
        proposed_reduction_units: proposedReductionUnits,
        timing,
        unique_materials_actual_cost_usd: uniqueMaterialsActualCostUsd,
        finished_goods_units: finishedGoodsUnits,
        standard_materials_actual_cost_usd: standardMaterialsActualCostUsd,
        purchase_to_demand_days: purchaseToDemandDays,
      },
      { apiKey },
    );
    await assertSourcesUnchanged();
    // Temporary scenario only — never saved as a snapshot, decision, analysis, or audit event.
    return Response.json({
      ok: true,
      relianceRecord: false,
      approval: false,
      notes: [...reading.notes, ...extractionWarnings],
      documents: reading.documents,
      scenario: {
        determination: scenario.determination,
        status: scenario.status,
        reason: scenario.reason,
        product: scenario.product,
        forecastUnits: scenario.forecast_units,
        proposedReductionUnits: scenario.proposed_reduction_units,
        timing: scenario.timing,
        firmPeriodDays: scenario.firm_period_days,
        flexibilityPercent: scenario.flexibility_percent,
        allowedReductionUnits: scenario.allowed_reduction_units,
        reductionWithinFlexibility: scenario.reduction_within_flexibility,
        reductionBeyondFlexibility: scenario.reduction_beyond_flexibility,
        remainingForecastUnits: scenario.remaining_forecast_units,
        contractUnitPrice: scenario.contract_unit_price,
        forecastRevenueRemoved: scenario.forecast_revenue_removed,
        revenueBeyondFlexibility: scenario.revenue_beyond_flexibility,
        uniqueMaterialsValue: scenario.unique_materials_value,
        finishedGoodsValue: scenario.finished_goods_value,
        combinedEoValue: scenario.combined_eo_value,
        eoTriggerMet: scenario.eo_trigger_met,
        eoTriggerNote: scenario.eo_trigger_note,
        standardMaterialsNote: scenario.standard_materials_note,
        standardMaterialsStatus: scenario.standard_materials_status,
        standardMaterialsWindowDays: scenario.standard_materials_window_days,
        standardMaterialsValue: scenario.standard_materials_value,
        standardMaterialsWithheldReason: scenario.standard_materials_withheld_reason,
        priceWithheldReason: scenario.price_withheld_reason,
        eoWithheldReason: scenario.eo_withheld_reason,
        flexibilityCitation: projectScenarioCitation(scenario.flexibility_citation, reading.documents),
        firmPeriodCitation: projectScenarioCitation(scenario.firm_period_citation, reading.documents),
        ncnrPurchaseCitation: projectScenarioCitation(scenario.ncnr_purchase_citation, reading.documents),
        priceCitation: projectScenarioCitation(scenario.price_citation, reading.documents),
        eoCitation: projectScenarioCitation(scenario.eo_citation, reading.documents),
        standardMaterialsCitation: projectScenarioCitation(scenario.standard_materials_citation, reading.documents),
        registryVersion: scenario.registry_version ?? null,
        withheldDeterminations: projectWithheldDeterminations(scenario.clause_determinations ?? [], reading.documents),
        assumptionLabel: scenario.assumption_label,
        scenarioNote: scenario.scenario_note,
        noticePointer: scenario.notice_pointer,
      },
    });
  } catch (error) {
    const access = accessErrorResponse(error);
    if (access) return access;
    if (error instanceof MatterReadingError) return Response.json({ ok: false, error: error.message }, { status: error.status });
    if (error instanceof ContractTwinRequestError && error.status !== 400) {
      return internalErrorResponse(error, "The forecast scenario could not be completed.");
    }
    if (error instanceof ContractTwinRequestError) return Response.json({ ok: false, error: error.message }, { status: 400 });
    return internalErrorResponse(error, "The forecast scenario could not be completed.");
  }
}
