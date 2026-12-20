// ILLUSTRATIVE DATA ONLY.
// Every amount, clause reference and explanation below is invented for a UI prototype.
// None of it describes a real customer, Flex agreement, price or inventory position.
// Used only as the demo-mode fallback when no persistent matter data can be read.

import type { EoWaterfall } from "@/lib/eoWaterfall";

export const illustrativeEoWaterfall: EoWaterfall = {
  source: "illustrative",
  basis: null,
  warnings: [],
  steps: [
    { id: "total", label: "Total E&O", kind: "total", amount: 18_400_000,
      clauseRef: { source: "term", clauseFamily: "excess_obsolete_inventory", label: "Sec. 9.1 (illustrative)", reviewStatus: "ILLUSTRATIVE" },
      explanation: "Excess and obsolete inventory identified against the most recent forecast reduction, before any allocation of responsibility." },
    { id: "customer-liable", label: "Customer liable", kind: "reduction", amount: 9_600_000,
      clauseRef: { source: "term", clauseFamily: "excess_obsolete_inventory", label: "Sec. 12.3 (illustrative)", reviewStatus: "ILLUSTRATIVE" },
      explanation: "Material purchased within the authorized lead-time window that the customer is obligated to purchase or reimburse." },
    { id: "disputed", label: "Disputed", kind: "reduction", amount: 3_100_000,
      clauseRef: { source: "term", clauseFamily: "excess_obsolete_inventory", label: "Sec. 12.5 (illustrative)", reviewStatus: "ILLUSTRATIVE" },
      explanation: "Material the customer contends was purchased outside forecast authority. Recovery depends on the dispute resolution process." },
    { id: "flex-risk", label: "Flex risk", kind: "residual", amount: 5_700_000,
      clauseRef: { source: "term", clauseFamily: "termination", label: "Sec. 12.7 (illustrative)", reviewStatus: "ILLUSTRATIVE" },
      explanation: "Residual exposure that, on this illustrative reading, remains with the supplier after customer-liable and disputed amounts." }
  ]
};
