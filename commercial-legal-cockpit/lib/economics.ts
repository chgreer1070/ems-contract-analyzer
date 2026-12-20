import { usdCents, type InventoryReconciliation } from "./inventoryReconciliation";
export { ECONOMICS_FORMULA_VERSION } from "@/lib/engineVersions";

export type EconomicsInput = {
  annualRevenue: number;
  grossMarginPct: number;
  paymentDays: number;
  baselinePaymentDays: number;
  carryingCostPct: number;
  inventoryOnHand: number;
  ncnrExposure: number;
  forecastReductionPct: number;
  warrantyRatePct: number;
  terminationCoveragePct: number;
  liabilityCap: number;
  modeledClaim: number;
};

/**
 * Inputs persisted on an economics run: the formula inputs plus optional contract facts.
 * disputedEoAmount is the E&O amount (US dollars) the customer disputes, recorded by counsel
 * from a source record. It does not change any formula output, so the governed formula version
 * is unchanged. Absent means "not determinable from sources"; it is never defaulted or estimated.
 * When present it is finite, non-negative and no greater than terminationExposure.
 */
export type EconomicsRunInputs = EconomicsInput & { disputedEoAmount?: number; inventoryReconciliation?: InventoryReconciliation };

export type EconomicsOutput = {
  incrementalReceivable: number;
  workingCapitalCost: number;
  strandedInventoryExposure: number;
  warrantyReserve: number;
  terminationExposure: number;
  liabilityCapGap: number;
  grossProfit: number;
  totalModeledBurden: number;
  burdenAsPctOfGrossProfit: number;
};

const finite = (value: number) => Number.isFinite(value) ? value : 0;
const nonNegative = (value: number) => Math.max(0, finite(value));
const pct = (value: number) => Math.min(100, Math.max(0, finite(value))) / 100;

/** Low-level formula. Call with reconciled net inventory, never raw overlapping balances. */
export function calculateEconomics(raw: EconomicsInput): EconomicsOutput {
  const annualRevenue = nonNegative(raw.annualRevenue);
  const grossMargin = pct(raw.grossMarginPct);
  const paymentDays = nonNegative(raw.paymentDays);
  const baselinePaymentDays = nonNegative(raw.baselinePaymentDays);
  const carryingCost = pct(raw.carryingCostPct);
  const inventory = nonNegative(raw.inventoryOnHand);
  const ncnr = nonNegative(raw.ncnrExposure);
  const forecastReduction = pct(raw.forecastReductionPct);
  const warrantyRate = pct(raw.warrantyRatePct);
  const terminationCoverage = pct(raw.terminationCoveragePct);
  const liabilityCap = nonNegative(raw.liabilityCap);
  const modeledClaim = nonNegative(raw.modeledClaim);

  const incrementalDays = Math.max(0, paymentDays - baselinePaymentDays);
  const incrementalReceivable = annualRevenue * (incrementalDays / 365);
  const workingCapitalCost = incrementalReceivable * carryingCost;
  const strandedInventoryExposure = (inventory + ncnr) * forecastReduction;
  const warrantyReserve = annualRevenue * warrantyRate;
  const terminationExposure = strandedInventoryExposure * (1 - terminationCoverage);
  const liabilityCapGap = Math.max(0, modeledClaim - liabilityCap);
  const grossProfit = annualRevenue * grossMargin;
  const totalModeledBurden = workingCapitalCost + warrantyReserve + terminationExposure + liabilityCapGap;
  const burdenAsPctOfGrossProfit = grossProfit > 0 ? (totalModeledBurden / grossProfit) * 100 : 0;

  return { incrementalReceivable, workingCapitalCost, strandedInventoryExposure, warrantyReserve, terminationExposure, liabilityCapGap, grossProfit, totalModeledBurden, burdenAsPctOfGrossProfit };
}

export type DisputedEoValidation = { ok: true; value: number | null } | { ok: false; error: string };

/** Validates the optional disputed E&O input. Blank, null or undefined is accepted as absent. */
export function validateDisputedEoAmount(raw: unknown, terminationExposure: number, maxAmount: number): DisputedEoValidation {
  if (raw === undefined || raw === null || (typeof raw === "string" && raw.trim() === "")) return { ok: true, value: null };
  if (typeof raw !== "number" || !Number.isFinite(raw)) return { ok: false, error: "disputedEoAmount must be a finite number, or omitted when not determinable." };
  if (raw < 0) return { ok: false, error: "disputedEoAmount cannot be negative." };
  if (raw > maxAmount) return { ok: false, error: "disputedEoAmount exceeds the supported modeling range." };
  if (usdCents(raw) === null) return { ok: false, error: "disputedEoAmount must use whole USD cents in the supported range." };
  // Only absorb binary representation noise, never a half-cent business tolerance.
  const noise = Math.min(0.0001, Number.EPSILON * Math.abs(terminationExposure) * 4);
  if (!Number.isFinite(terminationExposure) || terminationExposure < 0 || raw > terminationExposure + noise) return { ok: false, error: "disputedEoAmount cannot exceed the unrecovered E&O exposure (termination exposure) for this scenario." };
  return { ok: true, value: raw };
}
