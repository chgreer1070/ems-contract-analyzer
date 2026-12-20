import { validateDisputedEoAmount, type DisputeBasis } from "./economics";
import { reconcileInventory, type InventoryReconciliation } from "./inventoryReconciliation";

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
  agreement_version_id?: string | null;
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
  document_id?: string | null;
  clause_family?: string | null;
  section_label?: string | null;
  filename?: string | null;
  page_number?: number | null;
  review_status?: string | null;
};

export type EoFindingRecord = {
  document_id?: string | null;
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

type EoVersionRecord = {
  id: string;
  documents?: Array<{
    documentId: string;
    sourceStatus?: string | null;
    deletionStatus?: string | null;
  }> | null;
};

function eligibleEvidence<T extends { document_id?: string | null; review_status?: string | null }>(
  rows: T[], documentIds: Set<string>
): T[] {
  return rows.filter(row => Boolean(row.document_id && documentIds.has(row.document_id))
    && !EXCLUDED_STATUSES.has(String(row.review_status || "UNREVIEWED")));
}

// A version package can include several executed instruments. A document relationship
// alone does not prove which clause controls this issue. Abstain on competing locators.
function uniqueLocator<T extends { document_id?: string | null; review_status?: string | null }>(
  rows: T[], loc: (row: T) => string
): T | null {
  if (new Set(rows.map(row => row.document_id)).size !== 1) return null;
  const rank = (row: T) => STATUS_RANK[String(row.review_status)] || 0;
  const maxRank = Math.max(...rows.map(rank));
  const best = rows.filter(row => rank(row) === maxRank);
  return new Set(best.map(loc)).size === 1 ? best[0] : null;
}

function findClauseRef(families: string[], terms: EoTermRecord[], findings: EoFindingRecord[]): EoClauseRef | null {
  const termLocator = (t: EoTermRecord) => [t.section_label?.trim(), t.filename, t.page_number ? `p. ${t.page_number}` : null].filter(Boolean).join(" · ");
  const findingLocator = (f: EoFindingRecord) => f.source_locator?.trim() || "";
  for (const family of families) {
    const termMatches = terms.filter(t => t.clause_family === family && (t.section_label?.trim() || t.page_number));
    if (termMatches.length) {
      const term = uniqueLocator(termMatches, termLocator);
      return term && { source: "term", clauseFamily: family, label: termLocator(term), reviewStatus: String(term.review_status || "UNREVIEWED") };
    }
    const findingMatches = findings.filter(f => f.clause_family === family && findingLocator(f));
    if (findingMatches.length) {
      const finding = uniqueLocator(findingMatches, findingLocator);
      return finding && { source: "finding", clauseFamily: family, label: findingLocator(finding), reviewStatus: String(finding.review_status || "UNREVIEWED") };
    }
  }
  return null;
}

/** Thrown when a specifically requested economics run is not an eligible run of this matter. */
export class EoRunNotFoundError extends Error {}

function checkInventory(inputs: Record<string, unknown>, total: number | null, residual: number | null): { valid: boolean; basis?: DisputeBasis } {
  const stock = finiteNumber(inputs.inventoryOnHand);
  const ncnr = finiteNumber(inputs.ncnrExposure);
  const cut = finiteNumber(inputs.forecastReductionPct);
  const cover = finiteNumber(inputs.terminationCoveragePct);
  if ((inputs.inventoryOnHand != null && (stock === null || stock < 0)) ||
      (inputs.ncnrExposure != null && (ncnr === null || ncnr < 0)) ||
      (inputs.forecastReductionPct != null && (cut === null || cut < 0 || cut > 100)) ||
      (inputs.terminationCoveragePct != null && (cover === null || cover < 0 || cover > 100))) return { valid: false };

  // Older records may lack some inputs. Check every equation that can be
  // reconstructed, including zero balances, before falling back to coverage.
  const ledgerless = inputs.inventoryReconciliation === undefined;
  const matches = (actual: number, expected: number, scale: number) => actual === expected ||
    (ledgerless && actual > 0 && expected > 0 &&
      Math.abs(actual - expected) <= Math.min(0.0001, Number.EPSILON * scale * 4));
  if (total !== null && stock !== null && ncnr !== null && cut !== null &&
      !matches(total, (stock + ncnr) * (cut / 100), total)) return { valid: false };
  if (total !== null && residual !== null && cover !== null &&
      !matches(residual, total * (1 - cover / 100), total)) return { valid: false };

  const basis = stock !== null && ncnr !== null && cut !== null && cover !== null
    ? { inventoryOnHand: stock, ncnrExposure: ncnr, forecastReductionPct: cut, terminationCoveragePct: cover }
    : undefined;
  if (ledgerless) return { valid: true, basis };
  if (!basis || total === null || residual === null) return { valid: false };
  const evidence = record(inputs.inventoryReconciliation) as Partial<InventoryReconciliation>;
  if (typeof evidence.grossStock !== "number" || typeof evidence.grossNcnr !== "number") return { valid: false };
  const check = reconcileInventory(evidence.grossStock, evidence.grossNcnr, evidence.ledger);
  if (!check.ok || !check.evidence || check.inventoryOnHand !== inputs.inventoryOnHand ||
      check.ncnrExposure !== inputs.ncnrExposure ||
      Object.entries(check.evidence).some(([k,v]) => evidence[k as keyof InventoryReconciliation] !== v)) return { valid: false };
  return { valid: true, basis };
}

export function deriveEoWaterfall(
  sources: { economicsRuns: EoEconomicsRunRecord[]; terms?: EoTermRecord[]; findings?: EoFindingRecord[]; agreementVersions?: EoVersionRecord[] },
  options: { runId?: string | null } = {}
): EoWaterfall {
  const runs = sources.economicsRuns || [];
  const defaultRun = selectEconomicsRun(runs);
  let run = defaultRun;
  if (options.runId) {
    const requested = runs.find(r => r.id === options.runId && !EXCLUDED_STATUSES.has(String(r.review_status || "UNREVIEWED")));
    if (!requested) throw new EoRunNotFoundError("Economics run not found for this matter.");
    run = requested;
  }
  const scopedVersion = run?.agreement_version_id
    ? sources.agreementVersions?.find(version => version.id === run.agreement_version_id)
    : undefined;
  const documentIds = new Set((scopedVersion?.documents || [])
    .filter(doc => doc.sourceStatus === "EXECUTED" && doc.deletionStatus === "ACTIVE")
    .map(doc => doc.documentId));
  const terms = eligibleEvidence(sources.terms || [], documentIds);
  const findings = eligibleEvidence(sources.findings || [], documentIds);
  const warnings: string[] = [];

  let total: number | null = null;
  let customerLiable: number | null = null;
  let unrecovered: number | null = null;
  let disputeBasis: DisputeBasis | undefined;

  if (run) {
    const inputs = record(run.inputs);
    const outputs = record(run.outputs);
    total = finiteNumber(outputs.strandedInventoryExposure);
    unrecovered = finiteNumber(outputs.terminationExposure);
    const coveragePct = finiteNumber(inputs.terminationCoveragePct);
    const inventory = checkInventory(inputs, total, unrecovered);
    disputeBasis = inventory.basis;
    if ((total !== null && total < 0) ||
        (unrecovered !== null && (total === null || unrecovered < 0 || unrecovered > total)) ||
        (outputs.strandedInventoryExposure != null && total === null) ||
        (outputs.terminationExposure != null && unrecovered === null) ||
        !inventory.valid) {
      warnings.push("Inconsistent stored E&O amounts or inventory evidence. Reconcile and rerun before use.");
      total = unrecovered = null;
    } else if (total !== null && total > 0 && inputs.inventoryReconciliation === undefined) {
      warnings.push("No inventory ledger on this run. Overlap and prior recoveries are unverified. Treat totals as a scenario only.");
    }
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
      else if (unrecovered !== null && !validateDisputedEoAmount(value, unrecovered, 1e15, disputeBasis).ok) warnings.push("The recorded disputed E&O amount exceeds the uncovered amount or has invalid precision and was not used.");
      else if (unrecovered === null) warnings.push("A disputed E&O amount is recorded, but the unrecovered exposure is not determinable, so it was not used.");
      else disputed = value;
    }
  }
  const flexRisk = unrecovered === null ? null : disputed === null ? unrecovered : Math.max(0, unrecovered - disputed);
  if (run && flexRisk !== null && disputed === null) warnings.push("No disputed E&O amount is recorded on the economics run. Flex risk is shown before any disputed amount is resolved.");

  const steps: EoStep[] = [
    { id: "total", label: "Total E&O", kind: "total", amount: total, clauseRef: findClauseRef(EO_CLAUSE_FAMILIES.total, terms, findings),
      explanation: total === null ? "Requires a persisted economics run with inventory, NCNR and forecast-reduction inputs." : "Stranded inventory exposure from the economics run: inventory on hand plus incremental NCNR commitments, multiplied by the forecast-reduction scenario." },
    { id: "customer-liable", label: "Customer liable", kind: "reduction", amount: customerLiable, clauseRef: findClauseRef(EO_CLAUSE_FAMILIES["customer-liable"], terms, findings),
      explanation: customerLiable === null ? "Requires a persisted termination recovery coverage input." : "Portion of total E&O recoverable from the customer at the termination recovery coverage recorded in the economics run." },
    { id: "disputed", label: "Disputed", kind: "reduction", amount: disputed, clauseRef: disputed === null ? null : findClauseRef(EO_CLAUSE_FAMILIES.disputed, terms, findings),
      explanation: disputed === null ? "No disputed E&O amount is recorded on the selected economics run. Counsel may record one from a source document. It is never estimated." : "Disputed E&O amount recorded by counsel on the economics run. It is subject to the same reviewer validation as the run's other inputs. The clause is contract context, not evidence of the recorded amount. Recovery depends on resolution of the dispute." },
    { id: "flex-risk", label: "Flex risk", kind: "residual", amount: flexRisk, clauseRef: findClauseRef(EO_CLAUSE_FAMILIES["flex-risk"], terms, findings),
      explanation: flexRisk === null ? "Cannot be computed until total E&O and the customer-liable portion are determinable." : "Unrecovered E&O exposure from the economics run. It includes any amount that may later be disputed." }
  ];

  if (run && steps.some(step => step.amount !== null && step.clauseRef === null)) {
    warnings.push("Contract clause evidence is unresolved for one or more amounts: no unambiguous source on an active executed document in the selected agreement version.");
  }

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
