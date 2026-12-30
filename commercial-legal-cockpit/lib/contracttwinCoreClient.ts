/**
 * Thin caller for the separate Python reading service in `/contracttwin`.
 *
 * This file is not used by the cockpit's legal-reliance path. Nothing here
 * approves a term, stores a matter, or treats the response as a decision.
 * The service address is passed in by the caller. It is not a production default.
 */

export type StatementKind = "fact" | "inference" | "assumption";

export type ImpactArea = "margin" | "cash" | "working_capital" | "inventory";

export type Determination = "supported" | "cannot_be_determined";

export type ContractTwinCitation = {
  document_id: string;
  document_name: string;
  section: string | null;
  quote: string;
};

export type ContractTwinDocument = {
  name: string;
  role: "base" | "amendment";
  text: string;
  filename?: string | null;
  effective_date?: string | null;
};

export type ContractTwinAgreementRequest = {
  base: ContractTwinDocument;
  amendments?: ContractTwinDocument[];
  agreement_key?: string;
  /** Optional user-supplied quarter-end (YYYY-MM-DD). Never written into document text. */
  typed_quarter_end?: string | null;
};

export type ContractTwinImpact = {
  area: ImpactArea;
  determination: Determination;
  kind: StatementKind | null;
  summary: string;
  amount: string | null;
  currency: string | null;
  source_fact_ids: string[];
  citations: ContractTwinCitation[];
};

export type ContractTwinCalendarEntry = {
  id: string;
  kind: StatementKind;
  domain: string;
  description: string;
  date: string | null;
  operative: boolean;
  basis: string;
  typed_quarter_end_eligible?: boolean | null;
  depends_on: string[];
  citations: ContractTwinCitation[];
};

export type ContractTwinAnalysis = {
  analysis_id: string;
  engine_version: string;
  extractor: string;
  fallback_used: boolean;
  review_required: boolean;
  disclaimer: string;
  clause_register: Array<{
    id: string;
    section: string;
    title: string;
    operative: boolean;
    survives_termination: boolean;
    document_id: string;
    citation: ContractTwinCitation;
  }>;
  obligation_register: Array<{
    id: string;
    kind: "fact";
    domain: string;
    statement: string;
    operative: boolean;
    section: string | null;
    citation: ContractTwinCitation;
  }>;
  facts: Array<{
    id: string;
    kind: StatementKind;
    domain: string;
    statement: string;
    operative: boolean;
    depends_on?: string[];
    attributes?: Record<string, string | number | boolean | null>;
    citations: ContractTwinCitation[];
  }>;
  calendar: ContractTwinCalendarEntry[];
  exposure: {
    domains: Array<{
      domain: "pricing" | "ncnr" | "excess_and_obsolete";
      impacts: ContractTwinImpact[];
    }>;
  };
  rejected: Array<{ statement: string; reason: string }>;
  warnings: string[];
};

export class ContractTwinRequestError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ContractTwinRequestError";
    this.status = status;
  }
}

export type ContractTwinDocumentExtraction = {
  filename: string;
  text: string;
  revisions: Array<{ kind: "insertion" | "deletion"; text: string; location: string }>;
  annotations: Array<{ kind: "comment"; text: string; author: string | null; location: string; operative: false }>;
  warnings: string[];
};

/** Join a service base URL (which may include a path prefix) with an API path. */
export function contractTwinServiceUrl(serviceUrl: string, apiPath: string): string {
  const base = serviceUrl.endsWith("/") ? serviceUrl : `${serviceUrl}/`;
  const relative = apiPath.replace(/^\//, "");
  return new URL(relative, base).toString();
}

async function readJsonBody<T>(response: Response): Promise<T> {
  let raw: string;
  try {
    raw = await response.text();
  } catch {
    throw new ContractTwinRequestError(
      `ContractTwin reading service returned ${response.status} and the response body could not be read.`,
      response.status,
    );
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw) as unknown;
  } catch {
    throw new ContractTwinRequestError(
      `ContractTwin reading service returned a non-JSON response (${response.status}).`,
      response.status >= 400 ? response.status : 502,
    );
  }
  if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new ContractTwinRequestError(
      `ContractTwin reading service returned an invalid JSON response (${response.status}).`,
      response.status >= 400 ? response.status : 502,
    );
  }
  return parsed as T;
}

/** Thin helpers for the separate Python reading service. Not on the legal-reliance path. */
export class ContractTwinCoreClient {
  static async extractDocumentText(
    serviceUrl: string,
    file: { filename: string; bytes: ArrayBuffer | Uint8Array; mimeType: string },
    options: { apiKey: string; fetchImpl?: typeof fetch },
  ): Promise<ContractTwinDocumentExtraction> {
    const fetchImpl = options.fetchImpl ?? fetch;
    const form = new FormData();
    const blob = new Blob([file.bytes as BlobPart], { type: file.mimeType });
    form.append("file", blob, file.filename);
    const response = await fetchImpl(contractTwinServiceUrl(serviceUrl, "/v1/documents/extract"), {
      method: "POST",
      headers: {
        accept: "application/json",
        "x-api-key": options.apiKey,
      },
      body: form,
    });
    if (!response.ok) {
      throw new ContractTwinRequestError(await readServiceError(response), response.status);
    }
    const body = await readJsonBody<ContractTwinDocumentExtraction>(response);
    if (typeof body.text !== "string" || !body.text.trim()) {
      throw new ContractTwinRequestError("The Word file produced no operative agreement text.", 400);
    }
    if (body.text.includes("CONTRACTTWIN_DOCX_EVIDENCE_V1")) {
      throw new ContractTwinRequestError("Word evidence projections cannot be used as agreement text.", 400);
    }
    return body;
  }

  static async analyzeAgreementText(
    serviceUrl: string,
    body: ContractTwinAgreementRequest,
    options: { apiKey: string; fetchImpl?: typeof fetch },
  ): Promise<ContractTwinAnalysis> {
    return analyzeAgreementText(serviceUrl, body, options);
  }
}

async function readServiceError(response: Response): Promise<string> {
  let detail = "";
  try {
    detail = await response.text();
  } catch {
    return `ContractTwin reading service returned ${response.status} and the error body could not be read.`;
  }
  let message = `ContractTwin reading service returned ${response.status}: ${detail}`;
  try {
    const parsed = JSON.parse(detail) as { detail?: unknown };
    if (typeof parsed.detail === "string" && parsed.detail.trim()) message = parsed.detail;
  } catch {
    // The service sometimes returns plain text. Keep that text in the message above.
  }
  return message;
}

export async function analyzeAgreementText(
  serviceUrl: string,
  body: ContractTwinAgreementRequest,
  options: { apiKey: string; fetchImpl?: typeof fetch },
): Promise<ContractTwinAnalysis> {
  const fetchImpl = options.fetchImpl ?? fetch;
  const response = await fetchImpl(contractTwinServiceUrl(serviceUrl, "/v1/agreements"), {
    method: "POST",
    headers: {
      "content-type": "application/json",
      accept: "application/json",
      "x-api-key": options.apiKey,
    },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    throw new ContractTwinRequestError(await readServiceError(response), response.status);
  }
  return readJsonBody<ContractTwinAnalysis>(response);
}

export type ContractTwinPriceScenarioRequest = ContractTwinAgreementRequest & {
  product: string;
  proposed_increase_percent: string | number;
  quantity?: number | null;
};

export type ContractTwinPriceScenarioResult = {
  determination: "supported" | "cannot_be_determined";
  status: "Within stated cap" | "Exceeds stated cap" | null;
  reason: string | null;
  product: string;
  proposed_increase_percent: string;
  quantity: number | null;
  contract_unit_price: string | null;
  proposed_unit_price: string | null;
  maximum_unit_price: string | null;
  difference: string | null;
  cap_percent: string | null;
  proposed_revenue_increase: string | null;
  revenue_increase_at_cap: string | null;
  amount_above_cap: string | null;
  price_citation: ContractTwinCitation | null;
  cap_citation: ContractTwinCitation | null;
  assumption_label: string;
  scenario_note: string;
  notice_pointer: string;
  reliance_record: false;
  approval: false;
};

export async function runPriceScenario(
  serviceUrl: string,
  body: ContractTwinPriceScenarioRequest,
  options: { apiKey: string; fetchImpl?: typeof fetch },
): Promise<ContractTwinPriceScenarioResult> {
  const fetchImpl = options.fetchImpl ?? fetch;
  const response = await fetchImpl(contractTwinServiceUrl(serviceUrl, "/v1/price-scenarios"), {
    method: "POST",
    headers: {
      "content-type": "application/json",
      accept: "application/json",
      "x-api-key": options.apiKey,
    },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    throw new ContractTwinRequestError(await readServiceError(response), response.status);
  }
  return readJsonBody<ContractTwinPriceScenarioResult>(response);
}

export type ContractTwinForecastScenarioRequest = ContractTwinAgreementRequest & {
  product: string;
  forecast_units: string | number;
  proposed_reduction_units: string | number;
  timing: "outside_firm_period" | "inside_firm_period";
  unique_materials_actual_cost_usd?: string | number | null;
  finished_goods_units?: number | null;
  standard_materials_actual_cost_usd?: string | number | null;
  purchase_to_demand_days?: string | number | null;
};

export type ContractTwinClauseReasonCode =
  | "UNSUPPORTED_SHAPE"
  | "AMBIGUOUS_SHAPE"
  | "UNRESOLVED_REFERENCE"
  | "INVALID_ROLE"
  | "BASELINE_MISMATCH"
  | "LIABILITY_LIMIT"
  | "AMENDMENT_NOT_APPLIED"
  | "AMBIGUOUS_CITATION";

export type ContractTwinSourceSpan = { document_id: string; start: number; end: number; text: string };

export type ContractTwinClauseDetermination = {
  determination:
    | "firm_period_duration"
    | "forecast_reduction_flexibility"
    | "eo_inventory_valuation"
    | "standard_materials_window"
    // Reported only when the price was withheld.
    | "unit_price";
  outcome: "supported" | "withheld" | "not_evaluated";
  value: string | null;
  unit: string | null;
  reason_code: ContractTwinClauseReasonCode | null;
  reason: string | null;
  blocked_by: ContractTwinClauseDetermination["determination"][];
  evidence: Array<
    ContractTwinCitation & {
      document_sha256: string;
      clause_id: string | null;
      start: number | null;
      end: number | null;
      // Why there are no offsets. Absent when the reading service predates it.
      location_note?: string | null;
      use: "controlling" | "context" | "withheld";
      shape_id: string | null;
      shape_version: number | null;
      roles: Array<{
        role: string;
        text: string;
        start: number | null;
        end: number | null;
        spans: ContractTwinSourceSpan[];
      }>;
    }
  >;
};

export type ContractTwinForecastScenarioResult = {
  determination: "supported" | "cannot_be_determined";
  status: "Within stated flexibility" | "Exceeds stated flexibility" | null;
  reason: string | null;
  product: string;
  forecast_units: string;
  proposed_reduction_units: string;
  timing: "outside_firm_period" | "inside_firm_period";
  firm_period_days: number | null;
  flexibility_percent: string | null;
  allowed_reduction_units: string | null;
  reduction_within_flexibility: string | null;
  reduction_beyond_flexibility: string | null;
  remaining_forecast_units: string | null;
  contract_unit_price: string | null;
  forecast_revenue_removed: string | null;
  revenue_beyond_flexibility: string | null;
  unique_materials_value: string | null;
  finished_goods_value: string | null;
  combined_eo_value: string | null;
  // null means unknown (the E&O clause was withheld), never "not met".
  eo_trigger_met: boolean | null;
  eo_trigger_note: string | null;
  standard_materials_note: string | null;
  standard_materials_status:
    | "Within the standard-materials purchase window"
    | "Outside the standard-materials purchase window"
    | null;
  standard_materials_window_days: number | null;
  standard_materials_value: string | null;
  standard_materials_withheld_reason: string | null;
  price_withheld_reason: string | null;
  eo_withheld_reason: string | null;
  flexibility_citation: ContractTwinCitation | null;
  firm_period_citation: ContractTwinCitation | null;
  ncnr_purchase_citation: ContractTwinCitation | null;
  price_citation: ContractTwinCitation | null;
  eo_citation: ContractTwinCitation | null;
  standard_materials_citation: ContractTwinCitation | null;
  assumption_label: string;
  scenario_note: string;
  notice_pointer: string;
  // Absent when the reading service predates the clause registry.
  registry_version?: string;
  clause_determinations?: ContractTwinClauseDetermination[];
  reliance_record: false;
  approval: false;
};

export async function runForecastScenario(
  serviceUrl: string,
  body: ContractTwinForecastScenarioRequest,
  options: { apiKey: string; fetchImpl?: typeof fetch },
): Promise<ContractTwinForecastScenarioResult> {
  const fetchImpl = options.fetchImpl ?? fetch;
  const response = await fetchImpl(contractTwinServiceUrl(serviceUrl, "/v1/forecast-scenarios"), {
    method: "POST",
    headers: {
      "content-type": "application/json",
      accept: "application/json",
      "x-api-key": options.apiKey,
    },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    throw new ContractTwinRequestError(await readServiceError(response), response.status);
  }
  return readJsonBody<ContractTwinForecastScenarioResult>(response);
}

export async function markAgreementLookedAt(
  serviceUrl: string,
  analysisId: string,
  options: { apiKey: string; fetchImpl?: typeof fetch },
): Promise<{ message: string }> {
  const fetchImpl = options.fetchImpl ?? fetch;
  const response = await fetchImpl(
    contractTwinServiceUrl(serviceUrl, `/v1/agreements/${encodeURIComponent(analysisId)}/looked-at`),
    {
      method: "POST",
      headers: { accept: "application/json", "x-api-key": options.apiKey },
    },
  );
  if (!response.ok) {
    throw new ContractTwinRequestError(await readServiceError(response), response.status);
  }
  return readJsonBody<{ message: string }>(response);
}

export function describeImpact(impact: ContractTwinImpact): string {
  switch (impact.determination) {
    case "supported":
      return impact.amount
        ? `${impact.summary} Amount: ${impact.amount} ${impact.currency ?? ""}.`.trim()
        : impact.summary;
    case "cannot_be_determined":
      return impact.summary;
    default: {
      const unexpected: never = impact.determination;
      return unexpected;
    }
  }
}
