"use client";

import { useEffect, useRef, useState } from "react";
import { WithheldDeterminations, type WithheldDetermination } from "@/components/WithheldDeterminations";
import { readingFactLabel } from "@/lib/matterDocumentReading.mjs";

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
};

type ReadingFact = {
  statement: string;
  operative: boolean;
  id: string;
  kind: "fact" | "inference" | "assumption";
  attributes?: Record<string, string | number | boolean | null>;
  citations: Array<{ quote: string; originalFilename: string; section: string | null; sourceDocumentId: string | null }>;
};

type PriceScenarioCitation = {
  quote: string;
  originalFilename: string;
  section: string | null;
  sourceDocumentId: string | null;
};

type PriceScenarioResult = {
  determination: "supported" | "cannot_be_determined";
  status: "Within stated cap" | "Exceeds stated cap" | null;
  reason: string | null;
  product: string;
  proposedIncreasePercent: string;
  quantity: number | null;
  contractUnitPrice: string | null;
  proposedUnitPrice: string | null;
  maximumUnitPrice: string | null;
  difference: string | null;
  capPercent: string | null;
  proposedRevenueIncrease: string | null;
  revenueIncreaseAtCap: string | null;
  amountAboveCap: string | null;
  priceCitation: PriceScenarioCitation | null;
  capCitation: PriceScenarioCitation | null;
  assumptionLabel: string;
  scenarioNote: string;
  noticePointer: string;
};

type ForecastScenarioResult = {
  determination: "supported" | "cannot_be_determined";
  status: "Within stated flexibility" | "Exceeds stated flexibility" | null;
  reason: string | null;
  product: string;
  forecastUnits: string;
  proposedReductionUnits: string;
  timing: "outside_firm_period" | "inside_firm_period";
  firmPeriodDays: number | null;
  flexibilityPercent: string | null;
  allowedReductionUnits: string | null;
  reductionWithinFlexibility: string | null;
  reductionBeyondFlexibility: string | null;
  remainingForecastUnits: string | null;
  contractUnitPrice: string | null;
  forecastRevenueRemoved: string | null;
  revenueBeyondFlexibility: string | null;
  uniqueMaterialsValue: string | null;
  finishedGoodsValue: string | null;
  combinedEoValue: string | null;
  eoTriggerMet: boolean | null;
  eoTriggerNote: string | null;
  standardMaterialsNote: string | null;
  standardMaterialsStatus:
    | "Within the standard-materials purchase window"
    | "Outside the standard-materials purchase window"
    | null;
  standardMaterialsWindowDays: number | null;
  standardMaterialsValue: string | null;
  standardMaterialsWithheldReason: string | null;
  priceWithheldReason: string | null;
  eoWithheldReason: string | null;
  flexibilityCitation: PriceScenarioCitation | null;
  firmPeriodCitation: PriceScenarioCitation | null;
  ncnrPurchaseCitation: PriceScenarioCitation | null;
  priceCitation: PriceScenarioCitation | null;
  eoCitation: PriceScenarioCitation | null;
  standardMaterialsCitation: PriceScenarioCitation | null;
  withheldDeterminations?: WithheldDetermination[];
  assumptionLabel: string;
  scenarioNote: string;
  noticePointer: string;
};

type ReadingImpact = {
  kind: "fact" | "inference" | "assumption" | null;
  citations: ReadingFact["citations"];
  source_fact_ids: string[];
  domain: string;
  area: string;
  summary: string;
  amount: string | null;
  determination: "supported" | "cannot_be_determined";
};

type ReadingCalendarEntry = {
  id: string;
  kind: "fact" | "inference" | "assumption";
  domain: string;
  description: string;
  date: string | null;
  operative: boolean;
  basis: string;
  typed_quarter_end_eligible?: boolean | null;
  depends_on: string[];
  citations: ReadingFact["citations"];
};

type ReadingDeadline = ReadingCalendarEntry;

type ReadingResponse = {
  disclaimer: string;
  notes: string[];
  warnings: string[];
  operativeStatusUncertain: boolean;
  facts: ReadingFact[];
  calendar: ReadingCalendarEntry[];
  deadlines?: ReadingDeadline[];
  impacts: ReadingImpact[];
  analysisId: string;
  engineVersion: string;
  documentShas: Array<{ documentId: string; serverSha256: string }>;
  exposure: Record<string, unknown>;
  readingBindingToken: string;
};

type SavedReadingSnapshot = {
  id: string;
  analysisId: string;
  engineVersion: string;
  snapshotHash: string;
  createdAt: string;
  disclaimer: string;
  relianceRecord: false;
  approval: false;
};

type DeadlinesResponse = {
  disclaimer: string;
  notes: string[];
  warnings: string[];
  operativeStatusUncertain: boolean;
  deadlines: ReadingDeadline[];
};

const CALENDAR_TOPICS: Record<string, string> = {
  general: "Agreement date",
  pricing: "Price anniversary",
  notice: "Notice",
  termination: "Termination notice",
  forecast: "End-of-life notice",
  excess_and_obsolete: "Excess-and-obsolete notice",
};

function calendarTopic(entry: ReadingCalendarEntry): string {
  return CALENDAR_TOPICS[entry.domain] ?? "Deadline";
}

const box = {
  background: "white",
  border: "1px solid #e0e5ea",
  borderRadius: 12,
  padding: "14px 16px",
} as const;

function canRead(document: StoredDocument) {
  return (
    document.deletion_status === "ACTIVE" &&
    document.security_scan_status === "CLEAN" &&
    document.integrity_status === "SERVER_VERIFIED" &&
    document.extraction_status === "EXTRACTED" &&
    (document.extraction_method === "PLAIN_TEXT" ||
      document.extraction_method === "PDF_TEXT" ||
      document.extraction_method === "DOCX_OOXML_EVIDENCE")
  );
}

function impactLine(impact: ReadingImpact): string {
  switch (impact.determination) {
    case "supported":
      return impact.amount ? `${impact.summary} ${impact.amount}` : impact.summary;
    case "cannot_be_determined":
      return impact.summary;
    default: {
      const unexpected: never = impact.determination;
      return unexpected;
    }
  }
}

function deadlineKindLabel(kind: ReadingDeadline["kind"]): string {
  switch (kind) {
    case "fact":
      return "Contractual fact";
    case "inference":
      return "Calculated inference";
    case "assumption":
      return "Assumption";
    default: {
      const unexpected: never = kind;
      return unexpected;
    }
  }
}

function needsTypedQuarterEndInput(deadlines: ReadingDeadline[]): boolean {
  const eo = deadlines.filter((item) => item.domain === "excess_and_obsolete" && item.operative);
  if (eo.length === 0) return false;
  if (eo.some((item) => typeof item.typed_quarter_end_eligible === "boolean")) {
    return eo.some((item) => item.date === null && item.kind === "fact" && item.typed_quarter_end_eligible === true);
  }
  const hasDatedEo = eo.some((item) => item.date !== null);
  const hasUndatedNamedRule = eo.some(
    (item) => item.date === null && item.basis.includes("does not list every quarter-end"),
  );
  return hasUndatedNamedRule && !hasDatedEo;
}

function namedProductsFromReading(
  facts: ReadingFact[],
  options?: { requireUnitPrice?: boolean },
): string[] {
  const requireUnitPrice = options?.requireUnitPrice === true;
  const products = new Set<string>();
  for (const fact of facts) {
    const sku = fact.attributes?.sku;
    if (typeof sku !== "string" || !sku.trim()) {
      continue;
    }
    if (requireUnitPrice && fact.attributes?.unit_price == null) {
      continue;
    }
    products.add(sku.trim());
  }
  return [...products].sort();
}

function PriceIncreaseScenarioSection({
  products,
  product,
  proposedIncrease,
  quantity,
  busy,
  error,
  result,
  onProductChange,
  onProposedIncreaseChange,
  onQuantityChange,
  onSubmit,
}: {
  products: string[];
  product: string;
  proposedIncrease: string;
  quantity: string;
  busy: boolean;
  error: string | null;
  result: PriceScenarioResult | null;
  onProductChange: (value: string) => void;
  onProposedIncreaseChange: (value: string) => void;
  onQuantityChange: (value: string) => void;
  onSubmit: () => void;
}) {
  return (
    <div data-testid="matter-reading-price-scenario" style={{ margin: "0 0 14px" }}>
      <h3 style={{ margin: "0 0 6px", fontSize: 16 }}>Check a price increase</h3>
      <p style={{ margin: "0 0 10px", fontSize: 13, color: "#3d4a55" }}>
        Temporary scenario only. It is not saved, not a notice, and not an approval.
      </p>
      <div style={{ display: "grid", gap: 8, maxWidth: 420 }}>
        <label style={{ fontSize: 13, fontWeight: 700 }}>
          Product
          <select
            data-testid="price-scenario-product"
            disabled={products.length === 0}
            value={product}
            onChange={(event) => onProductChange(event.target.value)}
            style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box" }}
          >
            <option value="">{products.length === 0 ? "No named product price in this reading" : "Choose a product"}</option>
            {products.map((sku) => (
              <option key={sku} value={sku}>
                {sku}
              </option>
            ))}
          </select>
        </label>
        <label style={{ fontSize: 13, fontWeight: 700 }}>
          Proposed annual increase (%)
          <input
            data-testid="price-scenario-increase"
            type="text"
            inputMode="decimal"
            placeholder="2"
            value={proposedIncrease}
            onChange={(event) => onProposedIncreaseChange(event.target.value)}
            style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box" }}
          />
        </label>
        <label style={{ fontSize: 13, fontWeight: 700 }}>
          Quantity (optional)
          <input
            data-testid="price-scenario-quantity"
            type="text"
            inputMode="numeric"
            placeholder="10000"
            value={quantity}
            onChange={(event) => onQuantityChange(event.target.value)}
            style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box" }}
          />
        </label>
        <button
          type="button"
          data-testid="price-scenario-submit"
          disabled={busy || !product || !proposedIncrease.trim()}
          onClick={onSubmit}
          style={{ padding: "9px 13px", border: "1px solid #17212b", borderRadius: 8, background: "white", color: "#17212b", fontWeight: 800, width: "fit-content" }}
        >
          {busy ? "Checking…" : "Check this increase"}
        </button>
      </div>
      {error ? (
        <p data-testid="price-scenario-error" role="alert" style={{ margin: "10px 0 0", fontSize: 13, color: "#8a1f11" }}>
          {error}
        </p>
      ) : null}
      {result ? (
        <div data-testid="price-scenario-result" style={{ marginTop: 12, padding: "10px 12px", border: "1px solid #e0e5ea", borderRadius: 8 }}>
          <p data-testid="price-scenario-assumption" style={{ margin: "0 0 6px", fontWeight: 700 }}>
            {result.assumptionLabel}
          </p>
          <p data-testid="price-scenario-note" style={{ margin: "0 0 8px", fontSize: 13, color: "#3d4a55" }}>
            {result.scenarioNote}
          </p>
          <p data-testid="price-scenario-notice-pointer" style={{ margin: "0 0 8px", fontSize: 13, color: "#3d4a55" }}>
            {result.noticePointer}
          </p>
          {result.determination === "cannot_be_determined" ? (
            <p data-testid="price-scenario-undetermined" style={{ margin: 0 }}>
              Cannot be determined — {result.reason}
            </p>
          ) : (
            <div data-testid="price-scenario-supported" style={{ display: "grid", gap: 4, fontSize: 14 }}>
              <div>Contract unit price: <strong data-testid="price-scenario-contract-price">{result.contractUnitPrice}</strong></div>
              <div>Proposed unit price: <strong data-testid="price-scenario-proposed-price">{result.proposedUnitPrice}</strong></div>
              <div>Maximum unit price at the {result.capPercent}% cap: <strong data-testid="price-scenario-max-price">{result.maximumUnitPrice}</strong></div>
              <div>Difference (proposed minus cap maximum): <strong data-testid="price-scenario-difference">{result.difference}</strong></div>
              <div>Status: <strong data-testid="price-scenario-status">{result.status}</strong></div>
              {result.quantity != null ? (
                <>
                  <div>Proposed revenue increase for {result.quantity.toLocaleString()} units: <strong data-testid="price-scenario-proposed-revenue">{result.proposedRevenueIncrease}</strong></div>
                  <div>Revenue increase at the cap: <strong data-testid="price-scenario-capped-revenue">{result.revenueIncreaseAtCap}</strong></div>
                  <div>Amount of proposal above the cap: <strong data-testid="price-scenario-above-cap">{result.amountAboveCap}</strong></div>
                </>
              ) : null}
            </div>
          )}
          {result.priceCitation ? (
            <blockquote data-testid="price-scenario-price-quote" style={{ marginTop: 8 }}>
              {result.priceCitation.quote}
              <footer>
                {result.priceCitation.originalFilename}
                {result.priceCitation.section ? ` · Section ${result.priceCitation.section}` : ""}
              </footer>
            </blockquote>
          ) : null}
          {result.capCitation ? (
            <blockquote data-testid="price-scenario-cap-quote" style={{ marginTop: 8 }}>
              {result.capCitation.quote}
              <footer>
                {result.capCitation.originalFilename}
                {result.capCitation.section ? ` · Section ${result.capCitation.section}` : ""}
              </footer>
            </blockquote>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function ForecastReductionScenarioSection({
  products,
  product,
  forecastUnits,
  proposedReduction,
  timing,
  uniqueMaterialsCost,
  finishedGoodsUnits,
  standardMaterialsCost,
  purchaseToDemandDays,
  busy,
  error,
  result,
  onProductChange,
  onForecastUnitsChange,
  onProposedReductionChange,
  onTimingChange,
  onUniqueMaterialsCostChange,
  onFinishedGoodsUnitsChange,
  onStandardMaterialsCostChange,
  onPurchaseToDemandDaysChange,
  onSubmit,
}: {
  products: string[];
  product: string;
  forecastUnits: string;
  proposedReduction: string;
  timing: "" | "outside_firm_period" | "inside_firm_period";
  uniqueMaterialsCost: string;
  finishedGoodsUnits: string;
  standardMaterialsCost: string;
  purchaseToDemandDays: string;
  busy: boolean;
  error: string | null;
  result: ForecastScenarioResult | null;
  onProductChange: (value: string) => void;
  onForecastUnitsChange: (value: string) => void;
  onProposedReductionChange: (value: string) => void;
  onTimingChange: (value: "" | "outside_firm_period" | "inside_firm_period") => void;
  onUniqueMaterialsCostChange: (value: string) => void;
  onFinishedGoodsUnitsChange: (value: string) => void;
  onStandardMaterialsCostChange: (value: string) => void;
  onPurchaseToDemandDaysChange: (value: string) => void;
  onSubmit: () => void;
}) {
  return (
    <div data-testid="matter-reading-forecast-scenario" style={{ margin: "0 0 14px" }}>
      <h3 style={{ margin: "0 0 6px", fontSize: 16 }}>Check a forecast reduction</h3>
      <p style={{ margin: "0 0 10px", fontSize: 13, color: "#3d4a55" }}>
        Temporary scenario only. It is not saved, not a claim, and not an approval.
      </p>
      <div style={{ display: "grid", gap: 8, maxWidth: 420 }}>
        <label style={{ fontSize: 13, fontWeight: 700 }}>
          Product
          <input
            data-testid="forecast-scenario-product"
            list="forecast-scenario-product-options"
            type="text"
            placeholder={products.length === 0 ? "Enter a product (for example NW-100)" : "Choose or enter a product"}
            value={product}
            onChange={(event) => onProductChange(event.target.value)}
            style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box" }}
          />
          {products.length > 0 ? (
            <datalist id="forecast-scenario-product-options">
              {products.map((sku) => (
                <option key={sku} value={sku} />
              ))}
            </datalist>
          ) : null}
        </label>
        <label style={{ fontSize: 13, fontWeight: 700 }}>
          Forecast units
          <input
            data-testid="forecast-scenario-forecast"
            type="text"
            inputMode="numeric"
            placeholder="10000"
            value={forecastUnits}
            onChange={(event) => onForecastUnitsChange(event.target.value)}
            style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box" }}
          />
        </label>
        <label style={{ fontSize: 13, fontWeight: 700 }}>
          Proposed reduction (units)
          <input
            data-testid="forecast-scenario-reduction"
            type="text"
            inputMode="numeric"
            placeholder="1500"
            value={proposedReduction}
            onChange={(event) => onProposedReductionChange(event.target.value)}
            style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box" }}
          />
        </label>
        <label style={{ fontSize: 13, fontWeight: 700 }}>
          Timing
          <select
            data-testid="forecast-scenario-timing"
            value={timing}
            onChange={(event) => onTimingChange(event.target.value as "" | "outside_firm_period" | "inside_firm_period")}
            style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box" }}
          >
            <option value="">Choose timing</option>
            <option value="outside_firm_period">Outside the Firm Period</option>
            <option value="inside_firm_period">Inside the Firm Period</option>
          </select>
        </label>
        <label style={{ fontSize: 13, fontWeight: 700 }}>
          Unique materials actual cost (USD, optional)
          <input
            data-testid="forecast-scenario-unique-cost"
            type="text"
            inputMode="decimal"
            placeholder="4500.00"
            value={uniqueMaterialsCost}
            onChange={(event) => onUniqueMaterialsCostChange(event.target.value)}
            style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box" }}
          />
        </label>
        <label style={{ fontSize: 13, fontWeight: 700 }}>
          Finished goods units (optional)
          <input
            data-testid="forecast-scenario-finished-goods"
            type="text"
            inputMode="numeric"
            placeholder="400"
            value={finishedGoodsUnits}
            onChange={(event) => onFinishedGoodsUnitsChange(event.target.value)}
            style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box" }}
          />
        </label>
        <label style={{ fontSize: 13, fontWeight: 700 }}>
          Standard materials actual cost (USD, optional)
          <input
            data-testid="forecast-scenario-standard-cost"
            type="text"
            inputMode="decimal"
            placeholder="3000.00"
            value={standardMaterialsCost}
            onChange={(event) => onStandardMaterialsCostChange(event.target.value)}
            style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box" }}
          />
        </label>
        <label style={{ fontSize: 13, fontWeight: 700 }}>
          Days between purchase and forecast demand date (optional)
          <input
            data-testid="forecast-scenario-purchase-days"
            type="text"
            inputMode="numeric"
            placeholder="45"
            value={purchaseToDemandDays}
            onChange={(event) => onPurchaseToDemandDaysChange(event.target.value)}
            style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box" }}
          />
        </label>
        <button
          type="button"
          data-testid="forecast-scenario-submit"
          disabled={busy || !product || !forecastUnits.trim() || !proposedReduction.trim() || !timing}
          onClick={onSubmit}
          style={{ padding: "9px 13px", border: "1px solid #17212b", borderRadius: 8, background: "white", color: "#17212b", fontWeight: 800, width: "fit-content" }}
        >
          {busy ? "Checking…" : "Check this reduction"}
        </button>
      </div>
      {error ? (
        <p data-testid="forecast-scenario-error" role="alert" style={{ margin: "10px 0 0", fontSize: 13, color: "#8a1f11" }}>
          {error}
        </p>
      ) : null}
      {result ? (
        <div data-testid="forecast-scenario-result" style={{ marginTop: 12, padding: "10px 12px", border: "1px solid #e0e5ea", borderRadius: 8 }}>
          <p data-testid="forecast-scenario-assumption" style={{ margin: "0 0 6px", fontWeight: 700 }}>
            {result.assumptionLabel}
          </p>
          <p data-testid="forecast-scenario-note" style={{ margin: "0 0 8px", fontSize: 13, color: "#3d4a55" }}>
            {result.scenarioNote}
          </p>
          <p data-testid="forecast-scenario-notice-pointer" style={{ margin: "0 0 8px", fontSize: 13, color: "#3d4a55" }}>
            {result.noticePointer}
          </p>
          {result.determination === "cannot_be_determined" ? (
            <p data-testid="forecast-scenario-undetermined" style={{ margin: 0 }}>
              Cannot be determined — {result.reason}
            </p>
          ) : (
            <div data-testid="forecast-scenario-supported" style={{ display: "grid", gap: 4, fontSize: 14 }}>
              <div>Firm Period: <strong data-testid="forecast-scenario-firm-days">{result.firmPeriodDays} days</strong></div>
              <div>Flexibility: <strong data-testid="forecast-scenario-flexibility">{result.flexibilityPercent}%</strong></div>
              <div>Allowed reduction: <strong data-testid="forecast-scenario-allowed">{result.allowedReductionUnits}</strong></div>
              <div>Within flexibility: <strong data-testid="forecast-scenario-within">{result.reductionWithinFlexibility}</strong></div>
              <div>Beyond flexibility: <strong data-testid="forecast-scenario-beyond">{result.reductionBeyondFlexibility}</strong></div>
              <div>Remaining forecast: <strong data-testid="forecast-scenario-remaining">{result.remainingForecastUnits}</strong></div>
              <div>Status: <strong data-testid="forecast-scenario-status">{result.status}</strong></div>
              {result.contractUnitPrice ? (
                <div>Contract unit price: <strong data-testid="forecast-scenario-unit-price">{result.contractUnitPrice}</strong></div>
              ) : null}
              {result.forecastRevenueRemoved ? (
                <div>Forecast revenue removed: <strong data-testid="forecast-scenario-revenue-removed">{result.forecastRevenueRemoved}</strong></div>
              ) : null}
              {result.revenueBeyondFlexibility ? (
                <div>Revenue for units beyond flexibility: <strong data-testid="forecast-scenario-revenue-beyond">{result.revenueBeyondFlexibility}</strong></div>
              ) : null}
              {result.priceWithheldReason ? (
                <div data-testid="forecast-scenario-price-withheld">Price dollars withheld — {result.priceWithheldReason}</div>
              ) : null}
              <div>
                E&O trigger:{" "}
                <strong data-testid="forecast-scenario-eo-trigger">
                  {result.eoTriggerMet === true ? "Met" : result.eoTriggerMet === false ? "Not met" : "Cannot be determined"}
                </strong>
              </div>
              {result.eoTriggerNote ? (
                <div data-testid="forecast-scenario-eo-trigger-note">{result.eoTriggerNote}</div>
              ) : null}
              {result.uniqueMaterialsValue ? (
                <div>Unique materials value: <strong data-testid="forecast-scenario-unique-value">{result.uniqueMaterialsValue}</strong></div>
              ) : null}
              {result.finishedGoodsValue ? (
                <div>Finished goods value: <strong data-testid="forecast-scenario-finished-value">{result.finishedGoodsValue}</strong></div>
              ) : null}
              {result.combinedEoValue ? (
                <div>Combined E&O inventory value: <strong data-testid="forecast-scenario-combined-eo">{result.combinedEoValue}</strong></div>
              ) : null}
              {result.eoWithheldReason ? (
                <div data-testid="forecast-scenario-eo-withheld">E&O dollars withheld — {result.eoWithheldReason}</div>
              ) : null}
              {result.standardMaterialsStatus ? (
                <div>
                  Standard materials:{" "}
                  <strong data-testid="forecast-scenario-standard-status">{result.standardMaterialsStatus}</strong>
                </div>
              ) : null}
              {result.standardMaterialsWindowDays != null ? (
                <div>
                  Standard-materials purchase window:{" "}
                  <strong data-testid="forecast-scenario-standard-window">{result.standardMaterialsWindowDays} days</strong>
                </div>
              ) : null}
              {result.standardMaterialsValue ? (
                <div>
                  Standard materials value:{" "}
                  <strong data-testid="forecast-scenario-standard-value">{result.standardMaterialsValue}</strong>
                </div>
              ) : null}
              {result.standardMaterialsNote ? (
                <div data-testid="forecast-scenario-standard-materials">{result.standardMaterialsNote}</div>
              ) : null}
              {result.standardMaterialsWithheldReason ? (
                <div data-testid="forecast-scenario-standard-withheld">
                  Standard materials withheld — {result.standardMaterialsWithheldReason}
                </div>
              ) : null}
            </div>
          )}
          <WithheldDeterminations items={result.withheldDeterminations ?? []} />
          {result.flexibilityCitation ? (
            <blockquote data-testid="forecast-scenario-flexibility-quote" style={{ marginTop: 8 }}>
              {result.flexibilityCitation.quote}
              <footer>
                {result.flexibilityCitation.originalFilename}
                {result.flexibilityCitation.section ? ` · Section ${result.flexibilityCitation.section}` : ""}
              </footer>
            </blockquote>
          ) : null}
          {result.firmPeriodCitation ? (
            <blockquote data-testid="forecast-scenario-firm-quote" style={{ marginTop: 8 }}>
              {result.firmPeriodCitation.quote}
              <footer>
                {result.firmPeriodCitation.originalFilename}
                {result.firmPeriodCitation.section ? ` · Section ${result.firmPeriodCitation.section}` : ""}
              </footer>
            </blockquote>
          ) : null}
          {result.ncnrPurchaseCitation ? (
            <blockquote data-testid="forecast-scenario-ncnr-quote" style={{ marginTop: 8 }}>
              {result.ncnrPurchaseCitation.quote}
              <footer>
                {result.ncnrPurchaseCitation.originalFilename}
                {result.ncnrPurchaseCitation.section ? ` · Section ${result.ncnrPurchaseCitation.section}` : ""}
              </footer>
            </blockquote>
          ) : null}
          {result.priceCitation ? (
            <blockquote data-testid="forecast-scenario-price-quote" style={{ marginTop: 8 }}>
              {result.priceCitation.quote}
              <footer>
                {result.priceCitation.originalFilename}
                {result.priceCitation.section ? ` · Section ${result.priceCitation.section}` : ""}
              </footer>
            </blockquote>
          ) : null}
          {result.eoCitation ? (
            <blockquote data-testid="forecast-scenario-eo-quote" style={{ marginTop: 8 }}>
              {result.eoCitation.quote}
              <footer>
                {result.eoCitation.originalFilename}
                {result.eoCitation.section ? ` · Section ${result.eoCitation.section}` : ""}
              </footer>
            </blockquote>
          ) : null}
          {result.standardMaterialsCitation ? (
            <blockquote data-testid="forecast-scenario-standard-quote" style={{ marginTop: 8 }}>
              {result.standardMaterialsCitation.quote}
              <footer>
                {result.standardMaterialsCitation.originalFilename}
                {result.standardMaterialsCitation.section ? ` · Section ${result.standardMaterialsCitation.section}` : ""}
              </footer>
            </blockquote>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function NoticeDeadlinesSection({
  deadlines,
  typedQuarterEnd,
  onTypedQuarterEndChange,
  onCountTypedQuarterEnd,
  typedQuarterEndBusy,
  typedQuarterEndError,
}: {
  deadlines: ReadingDeadline[];
  typedQuarterEnd: string;
  onTypedQuarterEndChange: (value: string) => void;
  onCountTypedQuarterEnd: () => void;
  typedQuarterEndBusy: boolean;
  typedQuarterEndError: string | null;
}) {
  const assumptionsById = new Map(
    deadlines.filter((item) => item.kind === "assumption").map((item) => [item.id, item]),
  );
  const showTypedInput = needsTypedQuarterEndInput(deadlines);
  return (
    <div data-testid="matter-reading-deadlines-section" style={{ marginTop: 14 }}>
      <h3 style={{ margin: "0 0 6px", fontSize: 16 }}>Notice deadlines</h3>
      <p data-testid="matter-reading-deadlines-note" style={{ margin: "0 0 10px", fontSize: 13, color: "#3d4a55" }}>
        This list is not a reminder, sends no notice, and is not a decision.
      </p>
      {showTypedInput ? (
        <div data-testid="matter-reading-typed-quarter-end" style={{ marginBottom: 12, display: "grid", gap: 8, maxWidth: 420 }}>
          <label style={{ fontSize: 13, fontWeight: 700 }}>
            Quarter-end date (YYYY-MM-DD)
            <input
              data-testid="typed-quarter-end-input"
              type="text"
              inputMode="numeric"
              placeholder="2025-06-30"
              disabled={typedQuarterEndBusy}
              value={typedQuarterEnd}
              onChange={(event) => onTypedQuarterEndChange(event.target.value)}
              style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box" }}
            />
          </label>
          <button
            type="button"
            data-testid="count-typed-quarter-end"
            disabled={typedQuarterEndBusy || !typedQuarterEnd.trim()}
            onClick={onCountTypedQuarterEnd}
            style={{ padding: "9px 13px", border: "1px solid #17212b", borderRadius: 8, background: "white", color: "#17212b", fontWeight: 800, width: "fit-content" }}
          >
            {typedQuarterEndBusy ? "Counting…" : "Count from this quarter-end"}
          </button>
          {typedQuarterEndError ? (
            <p data-testid="typed-quarter-end-error" role="alert" style={{ margin: 0, fontSize: 13, color: "#8a1f11" }}>
              {typedQuarterEndError}
            </p>
          ) : null}
        </div>
      ) : null}
      {deadlines.length === 0 ? (
        <p data-testid="matter-reading-deadlines-empty">No counted notice deadlines were found in these documents.</p>
      ) : (
        <ul>
          {deadlines.map((deadline) => {
            const dependentAssumptions = deadline.depends_on
              .map((id) => assumptionsById.get(id))
              .filter((item): item is ReadingDeadline => item !== undefined);
            return (
              <li key={deadline.id} data-testid="matter-reading-deadline">
                <strong data-testid="matter-reading-deadline-kind">{deadlineKindLabel(deadline.kind)}</strong>
                {" · "}
                <span data-testid="matter-reading-deadline-date">{deadline.date ?? "Date cannot be determined"}</span>
                {` — ${deadline.description}`}
                <div data-testid="matter-reading-deadline-basis"><small>{deadline.basis}</small></div>
                {dependentAssumptions.map((assumption) => (
                  <div key={assumption.id} data-testid="matter-reading-deadline-depends-on">
                    <small>Depends on Assumption ({assumption.id}): {assumption.description}</small>
                  </div>
                ))}
                {deadline.citations.map((citation, index) => (
                  <blockquote key={index} data-testid="matter-reading-deadline-quote">
                    {citation.quote}
                    <footer>
                      {citation.originalFilename}
                      {citation.section ? ` · Section ${citation.section}` : ""}
                      {citation.sourceDocumentId ? ` · Source ${citation.sourceDocumentId}` : ""}
                    </footer>
                  </blockquote>
                ))}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export default function MatterDocumentReading({ matterId }: { matterId: string }) {
  // A matter change must discard selections, confirmations and in-flight response state.
  return <MatterDocumentReadingForMatter key={matterId} matterId={matterId} />;
}

function MatterDocumentReadingForMatter({ matterId }: { matterId: string }) {
  const [documents, setDocuments] = useState<StoredDocument[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [baseId, setBaseId] = useState("");
  const [amendmentIds, setAmendmentIds] = useState<string[]>([]);
  const [busyTarget, setBusyTarget] = useState<
    "reading" | "deadlines" | "typed-quarter-end" | "price-scenario" | "forecast-scenario" | null
  >(null);
  const [reading, setReading] = useState<ReadingResponse | null>(null);
  const [snapshots, setSnapshots] = useState<SavedReadingSnapshot[]>([]);
  const [snapshotsError, setSnapshotsError] = useState<string | null>(null);
  const [saveBusy, setSaveBusy] = useState(false);
  const [saveNote, setSaveNote] = useState<string | null>(null);
  const [deadlinesReading, setDeadlinesReading] = useState<DeadlinesResponse | null>(null);
  const [typedQuarterEnd, setTypedQuarterEnd] = useState("");
  const [typedQuarterEndError, setTypedQuarterEndError] = useState<string | null>(null);
  const [priceProduct, setPriceProduct] = useState("");
  const [priceIncrease, setPriceIncrease] = useState("");
  const [priceQuantity, setPriceQuantity] = useState("");
  const [priceScenario, setPriceScenario] = useState<PriceScenarioResult | null>(null);
  const [priceScenarioError, setPriceScenarioError] = useState<string | null>(null);
  const [forecastProduct, setForecastProduct] = useState("");
  const [forecastUnits, setForecastUnits] = useState("");
  const [forecastReduction, setForecastReduction] = useState("");
  const [forecastTiming, setForecastTiming] = useState<"" | "outside_firm_period" | "inside_firm_period">("");
  const [forecastUniqueCost, setForecastUniqueCost] = useState("");
  const [forecastFinishedGoods, setForecastFinishedGoods] = useState("");
  const [forecastStandardCost, setForecastStandardCost] = useState("");
  const [forecastPurchaseDays, setForecastPurchaseDays] = useState("");
  const [forecastScenario, setForecastScenario] = useState<ForecastScenarioResult | null>(null);
  const [forecastScenarioError, setForecastScenarioError] = useState<string | null>(null);
  const readingGenerationRef = useRef(0);
  const priceScenarioGenerationRef = useRef(0);
  const forecastScenarioGenerationRef = useRef(0);
  const activeReadingAnalysisIdRef = useRef<string | null>(null);
  const busy = busyTarget !== null;

  function clearTypedQuarterEnd() {
    setTypedQuarterEnd("");
    setTypedQuarterEndError(null);
  }

  function clearPriceScenario() {
    priceScenarioGenerationRef.current += 1;
    setPriceScenario(null);
    setPriceScenarioError(null);
    // An input change invalidates the in-flight request, so it must not leave the page stuck on Checking….
    setBusyTarget((current) => (current === "price-scenario" ? null : current));
  }

  function clearForecastScenario() {
    forecastScenarioGenerationRef.current += 1;
    setForecastScenario(null);
    setForecastScenarioError(null);
    // An input change invalidates the in-flight request, so it must not leave the page stuck on Checking….
    setBusyTarget((current) => (current === "forecast-scenario" ? null : current));
  }

  function resetPriceScenarioInputs() {
    clearPriceScenario();
    setPriceProduct("");
    setPriceIncrease("");
    setPriceQuantity("");
  }

  function resetForecastScenarioInputs() {
    clearForecastScenario();
    setForecastProduct("");
    setForecastUnits("");
    setForecastReduction("");
    setForecastTiming("");
    setForecastUniqueCost("");
    setForecastFinishedGoods("");
    setForecastStandardCost("");
    setForecastPurchaseDays("");
  }

  useEffect(() => {
    let cancelled = false;
    fetch(`/api/matters/${matterId}/documents`, { cache: "no-store" })
      .then(async (response) => {
        const body = (await response.json()) as { error?: string; documents?: StoredDocument[] };
        if (!response.ok) throw new Error(body.error || "The matter documents could not be loaded.");
        if (!cancelled) setDocuments(body.documents ?? []);
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(reason instanceof Error ? reason.message : "The matter documents could not be loaded.");
      });
    setSnapshotsError(null);
    fetch(`/api/matters/${matterId}/reading/snapshots`, { cache: "no-store" })
      .then(async (response) => {
        const body = (await response.json()) as { error?: string; snapshots?: SavedReadingSnapshot[] };
        if (!response.ok) throw new Error(body.error || "Saved reading snapshots could not be loaded.");
        if (!cancelled) {
          setSnapshotsError(null);
          setSnapshots(body.snapshots ?? []);
        }
      })
      .catch((reason: unknown) => {
        if (!cancelled) {
          setSnapshots([]);
          setSnapshotsError(reason instanceof Error ? reason.message : "Saved reading snapshots could not be loaded.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [matterId]);

  const readable = (documents ?? []).filter(canRead);
  const bases = readable.filter((document) => document.document_type !== "AMENDMENT");
  const amendments = readable.filter((document) => document.document_type === "AMENDMENT");
  const wordFiles = (documents ?? []).filter((document) => document.extraction_method === "DOCX_OOXML_EVIDENCE");

  async function readDocuments() {
    const generation = ++readingGenerationRef.current;
    activeReadingAnalysisIdRef.current = null;
    setBusyTarget("reading");
    setError(null);
    setReading(null);
    setSaveNote(null);
    setDeadlinesReading(null);
    setTypedQuarterEndError(null);
    resetPriceScenarioInputs();
    resetForecastScenarioInputs();
    try {
      const response = await fetch(`/api/matters/${matterId}/reading`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ baseDocumentId: baseId, amendmentDocumentIds: amendmentIds }),
      });
      const body = (await response.json()) as ReadingResponse & { error?: string };
      if (!response.ok) throw new Error(body.error || "The matter reading could not be completed.");
      if (generation !== readingGenerationRef.current) return;
      activeReadingAnalysisIdRef.current = body.analysisId;
      setReading(body);
    } catch (reason: unknown) {
      if (generation !== readingGenerationRef.current) return;
      setError(reason instanceof Error ? reason.message : "The matter reading could not be completed.");
    } finally {
      if (generation === readingGenerationRef.current) setBusyTarget(null);
    }
  }

  async function checkPriceScenario() {
    const generation = ++priceScenarioGenerationRef.current;
    setBusyTarget("price-scenario");
    setPriceScenarioError(null);
    setPriceScenario(null);
    try {
      const payload: {
        baseDocumentId: string;
        amendmentDocumentIds: string[];
        product: string;
        proposedIncreasePercent: string;
        quantity?: string;
      } = {
        baseDocumentId: baseId,
        amendmentDocumentIds: amendmentIds,
        product: priceProduct,
        proposedIncreasePercent: priceIncrease.trim(),
      };
      if (priceQuantity.trim()) payload.quantity = priceQuantity.trim();
      const response = await fetch(`/api/matters/${matterId}/reading/price-scenario`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = (await response.json()) as { ok?: boolean; error?: string; scenario?: PriceScenarioResult; relianceRecord?: boolean; approval?: boolean };
      if (!response.ok) throw new Error(body.error || "The price scenario could not be completed.");
      if (generation !== priceScenarioGenerationRef.current) return;
      if (!body.scenario) throw new Error("The price scenario could not be completed.");
      setPriceScenario(body.scenario);
    } catch (reason: unknown) {
      if (generation !== priceScenarioGenerationRef.current) return;
      setPriceScenarioError(reason instanceof Error ? reason.message : "The price scenario could not be completed.");
    } finally {
      if (generation === priceScenarioGenerationRef.current) setBusyTarget(null);
    }
  }

  async function checkForecastScenario() {
    const generation = ++forecastScenarioGenerationRef.current;
    setBusyTarget("forecast-scenario");
    setForecastScenarioError(null);
    setForecastScenario(null);
    try {
      if (!forecastTiming) throw new Error("Choose whether the reduction is outside or inside the Firm Period.");
      const payload: {
        baseDocumentId: string;
        amendmentDocumentIds: string[];
        product: string;
        forecastUnits: string;
        proposedReductionUnits: string;
        timing: "outside_firm_period" | "inside_firm_period";
        uniqueMaterialsActualCostUsd?: string;
        finishedGoodsUnits?: string;
        standardMaterialsActualCostUsd?: string;
        purchaseToDemandDays?: string;
      } = {
        baseDocumentId: baseId,
        amendmentDocumentIds: amendmentIds,
        product: forecastProduct,
        forecastUnits: forecastUnits.trim(),
        proposedReductionUnits: forecastReduction.trim(),
        timing: forecastTiming,
      };
      if (forecastUniqueCost.trim()) payload.uniqueMaterialsActualCostUsd = forecastUniqueCost.trim();
      if (forecastFinishedGoods.trim()) payload.finishedGoodsUnits = forecastFinishedGoods.trim();
      if (forecastStandardCost.trim()) payload.standardMaterialsActualCostUsd = forecastStandardCost.trim();
      if (forecastPurchaseDays.trim()) payload.purchaseToDemandDays = forecastPurchaseDays.trim();
      const response = await fetch(`/api/matters/${matterId}/reading/forecast-scenario`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = (await response.json()) as {
        ok?: boolean;
        error?: string;
        scenario?: ForecastScenarioResult;
        relianceRecord?: boolean;
        approval?: boolean;
      };
      if (!response.ok) throw new Error(body.error || "The forecast scenario could not be completed.");
      if (generation !== forecastScenarioGenerationRef.current) return;
      if (!body.scenario) throw new Error("The forecast scenario could not be completed.");
      setForecastScenario(body.scenario);
    } catch (reason: unknown) {
      if (generation !== forecastScenarioGenerationRef.current) return;
      setForecastScenarioError(reason instanceof Error ? reason.message : "The forecast scenario could not be completed.");
    } finally {
      if (generation === forecastScenarioGenerationRef.current) setBusyTarget(null);
    }
  }

  async function readDeadlines(options?: { typedQuarterEnd?: string }) {
    const typed = options?.typedQuarterEnd;
    readingGenerationRef.current += 1;
    activeReadingAnalysisIdRef.current = null;
    setBusyTarget(typed !== undefined ? "typed-quarter-end" : "deadlines");
    setError(null);
    setSaveNote(null);
    if (typed === undefined) {
      setReading(null);
      setDeadlinesReading(null);
      setTypedQuarterEndError(null);
      resetPriceScenarioInputs();
      resetForecastScenarioInputs();
    } else {
      setTypedQuarterEndError(null);
    }
    try {
      const response = await fetch(`/api/matters/${matterId}/reading/deadlines`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          baseDocumentId: baseId,
          amendmentDocumentIds: amendmentIds,
          ...(typed ? { typedQuarterEnd: typed } : {}),
        }),
      });
      const body = (await response.json()) as DeadlinesResponse & { error?: string };
      if (!response.ok) {
        const message = body.error || "The matter reading could not be completed.";
        if (typed !== undefined) {
          setTypedQuarterEndError(message);
          return;
        }
        throw new Error(message);
      }
      setReading(null);
      setDeadlinesReading(body);
      setTypedQuarterEndError(null);
    } catch (reason: unknown) {
      const message = reason instanceof Error ? reason.message : "The matter reading could not be completed.";
      if (typed !== undefined) setTypedQuarterEndError(message);
      else setError(message);
    } finally {
      setBusyTarget(null);
    }
  }

  async function saveSnapshot() {
    if (!reading) return;
    const generation = readingGenerationRef.current;
    const analysisId = reading.analysisId;
    setSaveBusy(true);
    setSaveNote(null);
    setError(null);
    try {
      const response = await fetch(`/api/matters/${matterId}/reading/snapshots`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          analysisId: reading.analysisId,
          engineVersion: reading.engineVersion,
          documentShas: reading.documentShas,
          facts: reading.facts,
          calendar: reading.calendar,
          exposure: reading.exposure,
          readingBindingToken: reading.readingBindingToken,
          relianceRecord: false,
          approval: false,
        }),
      });
      const body = (await response.json()) as { error?: string; snapshot?: SavedReadingSnapshot; disclaimer?: string };
      if (!response.ok) throw new Error(body.error || "The reading snapshot could not be saved.");
      if (body.snapshot) {
        setSnapshotsError(null);
        setSnapshots((current) => [body.snapshot!, ...current.filter((row) => row.id !== body.snapshot!.id)]);
      }
      // Compare against live refs so a newer read cannot inherit this save's "Saved" note.
      if (generation !== readingGenerationRef.current) return;
      if (activeReadingAnalysisIdRef.current !== analysisId) return;
      setSaveNote(body.disclaimer || "Saved reading snapshot — not an approval.");
    } catch (reason: unknown) {
      if (generation !== readingGenerationRef.current) return;
      if (activeReadingAnalysisIdRef.current !== analysisId) return;
      setError(reason instanceof Error ? reason.message : "The reading snapshot could not be saved.");
    } finally {
      setSaveBusy(false);
    }
  }

  return (
    <section data-testid="matter-document-reading" style={{ maxWidth: 1600, margin: "18px auto 0", padding: "0 30px" }}>
      <div style={box}>
        <div style={{ fontSize: 11, fontWeight: 800, letterSpacing: ".12em", color: "#607080" }}>
          THIS MATTER · NOT AN APPROVAL
        </div>
        <h2 style={{ margin: "6px 0 8px", fontSize: 18 }}>Read this matter&apos;s documents</h2>
        <p style={{ margin: "0 0 12px", color: "#3d4a55", fontSize: 14, lineHeight: 1.45 }}>
          This reads the extracted text of files stored on this matter. Word agreements use accepted wording only.
          Comments and tracked changes stay off the agreement path. It is not an approval, it does not send a notice,
          and it does not change contract text. The cockpit does not save this as a decision.
        </p>
        {documents === null && !error ? <p>Loading this matter&apos;s documents.</p> : null}
        {error ? <p data-testid="matter-reading-error">{error}</p> : null}
        {documents && bases.length === 0 ? (
          <p>This matter has no plain-text, PDF, or Word agreement ready to read.</p>
        ) : null}
        {bases.length > 0 ? (
          <div style={{ display: "grid", gap: 10 }}>
            <label style={{ fontSize: 13, fontWeight: 700 }}>
              Base agreement
              <select
                data-testid="reading-base"
                disabled={busy}
                value={baseId}
                onChange={(event) => {
                  setBaseId(event.target.value);
                  activeReadingAnalysisIdRef.current = null;
                  setReading(null);
                  setDeadlinesReading(null);
                  setSaveNote(null);
                  clearTypedQuarterEnd();
                  resetPriceScenarioInputs();
                  resetForecastScenarioInputs();
                }}
                style={{ display: "block", marginTop: 4, padding: 8, maxWidth: 480 }}
              >
                <option value="">Choose a document</option>
                {bases.map((document) => (
                  <option key={document.id} value={document.id}>
                    {document.filename} ({document.document_type}, {document.source_status})
                  </option>
                ))}
              </select>
            </label>
            {amendments.length > 0 ? (
              <fieldset data-testid="reading-amendments" style={{ border: "1px solid #e0e5ea", borderRadius: 8 }}>
                <legend style={{ fontSize: 13, fontWeight: 700 }}>Amendments</legend>
                {amendments.map((document) => (
                  <label key={document.id} style={{ display: "block", fontSize: 13 }}>
                    <input
                      type="checkbox"
                      disabled={busy}
                      checked={amendmentIds.includes(document.id)}
                      onChange={(event) => {
                        activeReadingAnalysisIdRef.current = null;
                        setReading(null);
                        setDeadlinesReading(null);
                        setSaveNote(null);
                        clearTypedQuarterEnd();
                        resetPriceScenarioInputs();
                        resetForecastScenarioInputs();
                        setAmendmentIds((current) =>
                          event.target.checked ? [...current, document.id] : current.filter((id) => id !== document.id),
                        );
                      }}
                    />{" "}
                    {document.filename}
                  </label>
                ))}
              </fieldset>
            ) : null}
            {amendmentIds.length > 0 ? (
              <p data-testid="reading-amendment-order">
                Amendments are read by the effective date written in each amendment. The order you select them does not
                matter. An amendment with no stated effective date is refused. If two amendments state the same effective
                date, the reading stops because that order is ambiguous. A section an amendment replaces, restates, or changes
                word for word (&ldquo;substituting X for Y&rdquo;) is read as amended and cites both the amendment and the original
                text. A change the reading cannot pin to one place is listed as a warning, and the earlier text stays.
              </p>
            ) : null}
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                data-testid="read-documents"
                disabled={!baseId || busy}
                onClick={() => void readDocuments()}
                style={{ padding: "9px 13px", border: 0, borderRadius: 8, background: "#17212b", color: "white", fontWeight: 800 }}
              >
                {busyTarget === "reading" ? "Reading…" : "Read these documents"}
              </button>
              <button
                type="button"
                data-testid="read-deadlines"
                disabled={!baseId || busy}
                onClick={() => void readDeadlines()}
                style={{ padding: "9px 13px", border: "1px solid #17212b", borderRadius: 8, background: "white", color: "#17212b", fontWeight: 800 }}
              >
                {busyTarget === "deadlines" ? "Reading deadlines…" : "Read notice deadlines"}
              </button>
            </div>
          </div>
        ) : null}
        {wordFiles.length > 0 ? (
          <p data-testid="word-evidence-note" style={{ fontSize: 13, color: "#3d4a55" }}>
            Word sources use accepted wording only; comments and redlines stay off the agreement path:{" "}
            {wordFiles.map((document) => document.filename).join(", ")}.
          </p>
        ) : null}
        {reading ? (
          <div style={{ marginTop: 14 }}>
            <p data-testid="matter-reading-disclaimer">{reading.disclaimer}</p>
            {reading.notes.map((note) => (
              <p key={note} data-testid="matter-reading-note">{note}</p>
            ))}
            {reading.warnings.map((warning, index) => <p role="alert" key={index} data-testid="matter-reading-warning">{warning}</p>)}
            <button
              type="button"
              data-testid="save-reading-snapshot"
              disabled={saveBusy}
              onClick={() => void saveSnapshot()}
              style={{ margin: "8px 0 12px", padding: "9px 13px", border: "1px solid #17212b", borderRadius: 8, background: "white", color: "#17212b", fontWeight: 800 }}
            >
              {saveBusy ? "Saving…" : "Save non-reliance snapshot"}
            </button>
            {saveNote ? <p data-testid="reading-snapshot-saved">{saveNote}</p> : null}
            <PriceIncreaseScenarioSection
              products={namedProductsFromReading(reading.facts, { requireUnitPrice: true })}
              product={priceProduct}
              proposedIncrease={priceIncrease}
              quantity={priceQuantity}
              busy={busyTarget === "price-scenario"}
              error={priceScenarioError}
              result={priceScenario}
              onProductChange={(value) => {
                clearPriceScenario();
                setPriceProduct(value);
              }}
              onProposedIncreaseChange={(value) => {
                clearPriceScenario();
                setPriceIncrease(value);
              }}
              onQuantityChange={(value) => {
                clearPriceScenario();
                setPriceQuantity(value);
              }}
              onSubmit={() => void checkPriceScenario()}
            />
            <ForecastReductionScenarioSection
              products={namedProductsFromReading(reading.facts, { requireUnitPrice: false })}
              product={forecastProduct}
              forecastUnits={forecastUnits}
              proposedReduction={forecastReduction}
              timing={forecastTiming}
              uniqueMaterialsCost={forecastUniqueCost}
              finishedGoodsUnits={forecastFinishedGoods}
              standardMaterialsCost={forecastStandardCost}
              purchaseToDemandDays={forecastPurchaseDays}
              busy={busyTarget === "forecast-scenario"}
              error={forecastScenarioError}
              result={forecastScenario}
              onProductChange={(value) => {
                clearForecastScenario();
                setForecastProduct(value);
              }}
              onForecastUnitsChange={(value) => {
                clearForecastScenario();
                setForecastUnits(value);
              }}
              onProposedReductionChange={(value) => {
                clearForecastScenario();
                setForecastReduction(value);
              }}
              onTimingChange={(value) => {
                clearForecastScenario();
                setForecastTiming(value);
              }}
              onUniqueMaterialsCostChange={(value) => {
                clearForecastScenario();
                setForecastUniqueCost(value);
              }}
              onFinishedGoodsUnitsChange={(value) => {
                clearForecastScenario();
                setForecastFinishedGoods(value);
              }}
              onStandardMaterialsCostChange={(value) => {
                clearForecastScenario();
                setForecastStandardCost(value);
              }}
              onPurchaseToDemandDaysChange={(value) => {
                clearForecastScenario();
                setForecastPurchaseDays(value);
              }}
              onSubmit={() => void checkForecastScenario()}
            />
            <ul>
              {reading.facts.map((fact) => (
                <li key={fact.id} data-testid="matter-reading-fact">
                  {readingFactLabel(fact, reading.operativeStatusUncertain)}
                  {fact.statement}
                  {fact.citations.map((citation, index) => (
                    <blockquote key={index} data-testid="matter-reading-quote">
                      {citation.quote}
                      <footer>{citation.originalFilename}{citation.section ? ` · Section ${citation.section}` : ""}{citation.sourceDocumentId ? ` · Source ${citation.sourceDocumentId}` : ""}</footer>
                    </blockquote>
                  ))}
                </li>
              ))}
            </ul>
            <section aria-labelledby={`matter-reading-calendar-${matterId}`} data-testid="matter-reading-calendar">
              <h3 id={`matter-reading-calendar-${matterId}`} style={{ margin: "14px 0 4px", fontSize: 15 }}>Notice calendar</h3>
              <p style={{ margin: "0 0 6px", fontSize: 13, color: "#3d4a55" }}>
                Dates appear only when the cited text states them or they can be counted from dates and day counts the
                text states. Every other deadline is listed as undated with the reason. Nothing here sends a notice.
              </p>
              {(reading.calendar ?? []).length === 0 ? (
                <p data-testid="matter-reading-calendar-empty">The reading found no notice dates or deadlines.</p>
              ) : (
                <ul>
                  {(reading.calendar ?? []).map((entry) => (
                    <li key={entry.id} data-testid="matter-reading-calendar-entry">
                      <strong data-testid="matter-reading-calendar-date">
                        {entry.date ? <time dateTime={entry.date}>{entry.date}</time> : "Undated"}
                      </strong>
                      {" · "}
                      {calendarTopic(entry)}
                      {" — "}
                      {readingFactLabel(entry, reading.operativeStatusUncertain)}
                      {entry.description}
                      {entry.basis ? <small style={{ display: "block" }}>{entry.date ? "How this date was found" : "Why it is undated"}: {entry.basis}</small> : null}
                      {entry.citations.map((citation, index) => (
                        <blockquote key={index} data-testid="matter-reading-calendar-quote">
                          {citation.quote}
                          <footer>{citation.originalFilename}{citation.section ? ` · Section ${citation.section}` : ""}{citation.sourceDocumentId ? ` · Source ${citation.sourceDocumentId}` : ""}</footer>
                        </blockquote>
                      ))}
                      {entry.depends_on.length > 0 ? <small style={{ display: "block" }}>Source statements: {entry.depends_on.join(", ")}</small> : null}
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <NoticeDeadlinesSection
              deadlines={reading.deadlines ?? []}
              typedQuarterEnd={typedQuarterEnd}
              onTypedQuarterEndChange={setTypedQuarterEnd}
              onCountTypedQuarterEnd={() => void readDeadlines({ typedQuarterEnd })}
              typedQuarterEndBusy={busyTarget === "typed-quarter-end"}
              typedQuarterEndError={typedQuarterEndError}
            />
            <ul>
              {reading.impacts.map((impact) => (
                <li key={`${impact.domain}-${impact.area}`} data-testid="matter-reading-impact">
                  {impact.kind ? { fact: "Contractual fact", inference: "Calculated inference", assumption: "Assumption" }[impact.kind] : "Not determined"} — {impact.area}: {impactLine(impact)}
                  {impact.citations.map((citation, index) => (
                    <blockquote key={index}>
                      {citation.quote}
                      <footer>{citation.originalFilename}{citation.section ? ` · Section ${citation.section}` : ""}{citation.sourceDocumentId ? ` · Source ${citation.sourceDocumentId}` : ""}</footer>
                    </blockquote>
                  ))}
                  {impact.source_fact_ids.length > 0 ? <small>Source statements: {impact.source_fact_ids.join(", ")}</small> : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {deadlinesReading ? (
          <div data-testid="matter-reading-deadlines" style={{ marginTop: 14 }}>
            <p data-testid="matter-reading-disclaimer">{deadlinesReading.disclaimer}</p>
            {deadlinesReading.notes.map((note) => (
              <p key={note} data-testid="matter-reading-note">{note}</p>
            ))}
            {deadlinesReading.warnings.map((warning, index) => (
              <p role="alert" key={index} data-testid="matter-reading-warning">{warning}</p>
            ))}
            <NoticeDeadlinesSection
              deadlines={deadlinesReading.deadlines}
              typedQuarterEnd={typedQuarterEnd}
              onTypedQuarterEndChange={setTypedQuarterEnd}
              onCountTypedQuarterEnd={() => void readDeadlines({ typedQuarterEnd })}
              typedQuarterEndBusy={busyTarget === "typed-quarter-end"}
              typedQuarterEndError={typedQuarterEndError}
            />
          </div>
        ) : null}
        <div data-testid="reading-snapshot-list" style={{ marginTop: 14 }}>
          <div style={{ fontSize: 11, fontWeight: 800, letterSpacing: ".12em", color: "#607080" }}>
            SAVED READING SNAPSHOTS · NOT AN APPROVAL
          </div>
          {snapshotsError ? (
            <p role="alert" data-testid="reading-snapshot-list-error" style={{ margin: "6px 0 0", color: "#8a1f11", fontSize: 13 }}>
              {snapshotsError}
            </p>
          ) : snapshots.length === 0 ? (
            <p style={{ margin: "6px 0 0", color: "#3d4a55", fontSize: 13 }}>No non-reliance reading snapshots are saved on this matter yet.</p>
          ) : (
            <ul style={{ margin: "8px 0 0", paddingLeft: 18 }}>
              {snapshots.map((snapshot) => (
                <li key={snapshot.id} data-testid="reading-snapshot-item">
                  Saved {snapshot.createdAt} · engine {snapshot.engineVersion} · hash {snapshot.snapshotHash.slice(0, 12)}… · not an approval
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
}
