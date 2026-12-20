// Derives an E&O inventory waterfall from a matter's existing persisted records.
// No figure is estimated here: an amount is either read or computed from a
// persisted economics run, or it is reported as not determinable from sources.

export const NOT_DETERMINABLE = "Not determinable from sources";

export type EoStepId = "total" | "customer-liable" | "disputed" | "flex-risk";
export type EoStepKind = "total" | "reduction" | "residual";

export type EoClauseRef = {
  source: "term" | "finding";
  clauseFamily: string;
  label: string;
  reviewStatus: string;
};

export type EoStep = {
  id: EoStepId;
  label: string;
  kind: EoStepKind;
  /** US dollars, or null when the figure cannot be determined from persisted sources. */
  amount: number | null;
  clauseRef: EoClauseRef | null;
  explanation: string;
};

export type EoBasis = {
  economicsRunId: string;
  reviewStatus: string;
  formulaVersion: string | null;
  agreementVersion: string | null;
  authoritative: boolean;
  createdAt: string | null;
};

export type EoWaterfall = {
  source: "matter" | "illustrative";
  basis: EoBasis | null;
  /** Run the default selection would use. Differs from basis only when a specific run was requested. */
  defaultRunId?: string | null;
  steps: EoStep[];
  warnings: string[];
};

export type EoEconomicsRunRecord = {
  id: string;
  inputs: unknown;
  outputs: unknown;
  formula_version?: string | null;
  review_status?: string | null;
  is_authoritative?: boolean | null;
  version_number?: number | null;
  version_label?: string | null;
  version_status?: string | null;
  created_at?: string | null;
};

export type EoTermRecord = {
  clause_family?: string | null;
  section_label?: string | null;
  filename?: string | null;
  page_number?: number | null;
  review_status?: string | null;
};

export type EoFindingRecord = {
  clause_family?: string | null;
  source_locator?: string | null;
  issue?: string | null;
  review_status?: string | null;
};

/** Clause families searched for each step, in priority order. Families come from lib/termEngine.ts. */
export const EO_CLAUSE_FAMILIES: Record<EoStepId, string[]> = {
  total: ["excess_obsolete_inventory", "long_lead_ncnr"],
  "customer-liable": ["excess_obsolete_inventory", "termination"],
  disputed: ["excess_obsolete_inventory", "forecasting_demand"],
  "flex-risk": ["termination", "excess_obsolete_inventory"]
};

const EXCLUDED_STATUSES = new Set(["REJECTED", "SUPERSEDED"]);
const STATUS_RANK: Record<string, number> = { VALIDATED: 2, UNREVIEWED: 1 };

function record(value: unknown): Record<string, unknown> {
  if (value && typeof value === "object" && !Array.isArray(value)) return value as Record<string, unknown>;
  if (typeof value === "string") {
    try { const parsed = JSON.parse(value); if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed; } catch { /* not JSON */ }
  }
  return {};
}

function finiteNumber(value: unknown): number | null {
  const n = typeof value === "string" && value.trim() !== "" ? Number(value) : value;
  return typeof n === "number" && Number.isFinite(n) ? n : null;
}

/** Selects the economics run that best represents the matter: authoritative, then validated, then newest unreviewed. */
export function selectEconomicsRun(runs: EoEconomicsRunRecord[]): EoEconomicsRunRecord | null {
  const eligible = runs.filter(run => !EXCLUDED_STATUSES.has(String(run.review_status || "UNREVIEWED")));
  const newest = (a: EoEconomicsRunRecord, b: EoEconomicsRunRecord) => String(b.created_at || "").localeCompare(String(a.created_at || ""));
  const authoritative = eligible.filter(run => run.is_authoritative === true).sort(newest);
  if (authoritative.length) return authoritative[0];
  const validated = eligible.filter(run => run.review_status === "VALIDATED").sort(newest);
  if (validated.length) return validated[0];
  return eligible.sort(newest)[0] || null;
}

export function findClauseRef(families: string[], terms: EoTermRecord[], findings: EoFindingRecord[]): EoClauseRef | null {
  for (const family of families) {
    const termMatches = terms
      .filter(t => t.clause_family === family && !EXCLUDED_STATUSES.has(String(t.review_status || "")))
      .sort((a, b) => (STATUS_RANK[String(b.review_status)] || 0) - (STATUS_RANK[String(a.review_status)] || 0));
    const term = termMatches[0];
    if (term) {
      const parts = [term.section_label || "Unlabeled section", term.filename, term.page_number ? `p. ${term.page_number}` : null].filter(Boolean);
      return { source: "term", clauseFamily: family, label: parts.join(" · "), reviewStatus: String(term.review_status || "UNREVIEWED") };
    }
    const findingMatches = findings
      .filter(f => f.clause_family === family && !EXCLUDED_STATUSES.has(String(f.review_status || "")))
      .sort((a, b) => (STATUS_RANK[String(b.review_status)] || 0) - (STATUS_RANK[String(a.review_status)] || 0));
    const finding = findingMatches[0];
    if (finding) {
      return { source: "finding", clauseFamily: family, label: finding.source_locator || finding.issue || "Unlocated finding", reviewStatus: String(finding.review_status || "UNREVIEWED") };
    }
  }
  return null;
}

/** Thrown when a specifically requested economics run is not an eligible run of this matter. */
export class EoRunNotFoundError extends Error {}

export function deriveEoWaterfall(
  sources: { economicsRuns: EoEconomicsRunRecord[]; terms?: EoTermRecord[]; findings?: EoFindingRecord[] },
  options: { runId?: string | null } = {}
): EoWaterfall {
  const terms = sources.terms || [];
  const findings = sources.findings || [];
  const runs = sources.economicsRuns || [];
  const defaultRun = selectEconomicsRun(runs);
  let run = defaultRun;
  if (options.runId) {
    const requested = runs.find(r => r.id === options.runId && !EXCLUDED_STATUSES.has(String(r.review_status || "UNREVIEWED")));
    if (!requested) throw new EoRunNotFoundError("Economics run not found for this matter.");
    run = requested;
  }
  const warnings: string[] = [];

  let total: number | null = null;
  let customerLiable: number | null = null;
  let unrecovered: number | null = null;

  if (run) {
    const inputs = record(run.inputs);
    const outputs = record(run.outputs);
    total = finiteNumber(outputs.strandedInventoryExposure);
    unrecovered = finiteNumber(outputs.terminationExposure);
    const coveragePct = finiteNumber(inputs.terminationCoveragePct);
    if (total !== null && unrecovered !== null) customerLiable = Math.max(0, total - unrecovered);
    else if (total !== null && coveragePct !== null) customerLiable = total * Math.min(100, Math.max(0, coveragePct)) / 100;
    if (total !== null && customerLiable !== null && unrecovered === null) unrecovered = Math.max(0, total - customerLiable);
    if (run.review_status !== "VALIDATED") warnings.push("The economics run behind these figures has not been validated by an authorized reviewer.");
  } else {
    warnings.push("No persisted economics run exists for this matter, so no E&O amount can be determined.");
  }

  // Disputed comes only from the optional counsel-recorded input on the run. It is never estimated.
  // Math, when every figure is determinable:
  //   Total E&O       = strandedInventoryExposure
  //   Customer liable = Total E&O - terminationExposure
  //   Disputed        = inputs.disputedEoAmount            (0 <= Disputed <= terminationExposure)
  //   Flex risk       = terminationExposure - Disputed
  //   so Total E&O    = Customer liable + Disputed + Flex risk
  let disputed: number | null = null;
  if (run) {
    const raw = record(run.inputs).disputedEoAmount;
    if (raw !== undefined && raw !== null && !(typeof raw === "string" && raw.trim() === "")) {
      const value = finiteNumber(raw);
      if (value === null || value < 0) warnings.push("The recorded disputed E&O amount is not a valid non-negative number and was not used.");
      else if (unrecovered !== null && value > unrecovered + 0.005) warnings.push("The recorded disputed E&O amount exceeds the unrecovered exposure and was not used.");
      else if (unrecovered === null) warnings.push("A disputed E&O amount is recorded, but the unrecovered exposure is not determinable, so it was not used.");
      else disputed = value;
    }
  }
  const flexRisk = unrecovered === null ? null : disputed === null ? unrecovered : Math.max(0, unrecovered - disputed);
  if (run && flexRisk !== null && disputed === null) warnings.push("No disputed E&O amount is recorded on the economics run. Flex risk is shown before any disputed amount is resolved.");

  const steps: EoStep[] = [
    { id: "total", label: "Total E&O", kind: "total", amount: total, clauseRef: findClauseRef(EO_CLAUSE_FAMILIES.total, terms, findings),
      explanation: total === null ? "Requires a persisted economics run with inventory, NCNR and forecast-reduction inputs." : "Stranded inventory exposure from the economics run: inventory on hand plus NCNR commitments, multiplied by the forecast-reduction scenario." },
    { id: "customer-liable", label: "Customer liable", kind: "reduction", amount: customerLiable, clauseRef: findClauseRef(EO_CLAUSE_FAMILIES["customer-liable"], terms, findings),
      explanation: customerLiable === null ? "Requires a persisted termination recovery coverage input." : "Portion of total E&O recoverable from the customer at the termination recovery coverage recorded in the economics run." },
    { id: "disputed", label: "Disputed", kind: "reduction", amount: disputed, clauseRef: disputed === null ? null : findClauseRef(EO_CLAUSE_FAMILIES.disputed, terms, findings),
      explanation: disputed === null ? "No disputed E&O amount is recorded on the selected economics run. Counsel may record one from a source document. It is never estimated." : "Disputed E&O amount recorded by counsel on the economics run. It is subject to the same reviewer validation as the run's other inputs. Recovery depends on resolution of the dispute." },
    { id: "flex-risk", label: "Flex risk", kind: "residual", amount: flexRisk, clauseRef: findClauseRef(EO_CLAUSE_FAMILIES["flex-risk"], terms, findings),
      explanation: flexRisk === null ? "Cannot be computed until total E&O and the customer-liable portion are determinable." : "Unrecovered E&O exposure from the economics run. It includes any amount that may later be disputed." }
  ];

  const basis: EoBasis | null = run ? {
    economicsRunId: run.id,
    reviewStatus: String(run.review_status || "UNREVIEWED"),
    formulaVersion: run.formula_version || null,
    agreementVersion: run.version_number ? `v${run.version_number}${run.version_label ? ` · ${run.version_label}` : ""}${run.version_status ? ` · ${run.version_status}` : ""}` : null,
    authoritative: run.is_authoritative === true,
    createdAt: run.created_at || null
  } : null;

  return { source: "matter", basis, defaultRunId: defaultRun?.id ?? null, steps, warnings };
}
