// ILLUSTRATIVE DATA ONLY.
// Every amount, clause reference and explanation below is invented for a UI prototype.
// None of it describes a real customer, Flex agreement, price or inventory position.

export type EoWaterfallStepKind = "total" | "reduction" | "residual";

export type EoWaterfallStep = {
  id: string;
  label: string;
  kind: EoWaterfallStepKind;
  /** Amount in US dollars. Reductions are stored as positive numbers and drawn downward. */
  amount: number;
  clauseRef: string;
  explanation: string;
};

export const eoWaterfallAsOf = "Illustrative scenario, not tied to a matter";

export const eoWaterfallSteps: EoWaterfallStep[] = [
  {
    id: "total",
    label: "Total E&O",
    kind: "total",
    amount: 18_400_000,
    clauseRef: "Sec. 9.1 (illustrative)",
    explanation: "Excess and obsolete inventory identified against the most recent forecast reduction, before any allocation of responsibility."
  },
  {
    id: "customer-liable",
    label: "Customer liable",
    kind: "reduction",
    amount: 9_600_000,
    clauseRef: "Sec. 12.3 (illustrative)",
    explanation: "Material purchased within the authorized lead-time window that the customer is obligated to purchase or reimburse."
  },
  {
    id: "disputed",
    label: "Disputed",
    kind: "reduction",
    amount: 3_100_000,
    clauseRef: "Sec. 12.5 (illustrative)",
    explanation: "Material the customer contends was purchased outside forecast authority. Recovery depends on the dispute resolution process."
  },
  {
    id: "flex-risk",
    label: "Flex risk",
    kind: "residual",
    amount: 5_700_000,
    clauseRef: "Sec. 12.7 (illustrative)",
    explanation: "Residual exposure that, on this illustrative reading, remains with the supplier after customer-liable and disputed amounts."
  }
];
