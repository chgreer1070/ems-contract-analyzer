import type { ContractTwinAnalysis, ContractTwinCitation, StatementKind } from "./contracttwinCoreClient";

export class MatterReadingError extends Error {
  status: number;
  constructor(message: string, status?: number);
}

export const MATTER_READING_LIMITS: { documents: number; characters: number; bodyBytes: number };

export function readMatterReadingBody(request: Request): Promise<unknown>;
export function parseMatterReadingDocumentIds(body: unknown): { baseDocumentId: string; amendmentDocumentIds: string[] };
/** Optional typed quarter-end (YYYY-03-31 / YYYY-06-30 / YYYY-09-30 / YYYY-12-31), or null when omitted. */
export function parseTypedQuarterEnd(body: unknown): string | null;
/** Product, proposed increase percent, and optional quantity. Cockpit does no money math. */
export function parsePriceScenarioInputs(body: unknown): {
  product: string;
  proposedIncreasePercent: string;
  quantity: number | null;
};
/** Product, forecast, reduction, timing, and optional inventory. Cockpit does no money or unit math. */
export function parseForecastScenarioInputs(body: unknown): {
  product: string;
  forecastUnits: number;
  proposedReductionUnits: number;
  timing: "outside_firm_period" | "inside_firm_period";
  uniqueMaterialsActualCostUsd: string | null;
  finishedGoodsUnits: number | null;
  standardMaterialsActualCostUsd: string | null;
  purchaseToDemandDays: number | null;
};

export type MatterReadingDocument = {
  id: string;
  filename: string;
  documentType: string;
  extractionMethod: string | null;
  extractionStatus: string;
  integrityStatus: string;
  securityScanStatus: string;
  deletionStatus: string;
  sourceStatus: string;
};

export type MatterReadingPayload = {
  name: string;
  role: "base" | "amendment";
  text: string;
  filename: string;
};

export type ProjectedReadingCitation = ContractTwinCitation & {
  sourceDocumentId: string | null;
  originalFilename: string;
};

export type ProjectedReadingDeadline = {
  id: string;
  kind: StatementKind;
  domain: string;
  description: string;
  date: string | null;
  operative: boolean;
  basis: string;
  typed_quarter_end_eligible?: boolean | null;
  depends_on: string[];
  citations: ProjectedReadingCitation[];
};

export function textFromChunks(document: MatterReadingDocument, chunks: string[]): string;

export function buildMatterReadingRequest(input: {
  documents: MatterReadingDocument[];
  chunksByDocumentId: Map<string, string[]>;
  baseDocumentId: string;
  amendmentDocumentIds: string[];
}): {
  base: MatterReadingPayload;
  amendments: MatterReadingPayload[];
  notes: string[];
  documents: Array<{
    id: string;
    filename: string;
    serviceName: string;
    documentType: string;
    sourceStatus: string;
    extractionMethod: string | null;
  }>;
};

export function assertReadable(document: MatterReadingDocument): void;
export function projectReadingFacts(
  analysis: ContractTwinAnalysis,
  documents: Array<{ id: string; filename: string; serviceName: string }>,
): Array<ContractTwinAnalysis["facts"][number] & { citations: ProjectedReadingCitation[] }>;
export type MatterReadingCalendarEntry = {
  id: string;
  kind: StatementKind;
  domain: string;
  description: string;
  date: string | null;
  operative: boolean;
  basis: string;
  depends_on: string[];
  citations: ProjectedReadingCitation[];
};
export function projectReadingCalendar(
  analysis: ContractTwinAnalysis,
  documents: Array<{ id: string; filename: string; serviceName: string }>,
): MatterReadingCalendarEntry[];
export function projectReadingDeadlines(
  analysis: ContractTwinAnalysis,
  documents: Array<{ id: string; filename: string; serviceName: string }>,
): ProjectedReadingDeadline[];
export function projectReadingDeadlineWarnings(warnings: string[]): string[];
export function readingFactLabel(fact: { kind: string; operative: boolean }, uncertain: boolean): string;

export function projectReadingCitations(
  citations: ContractTwinCitation[],
  documents: Array<{ id: string; filename: string; serviceName: string }>,
): ProjectedReadingCitation[];
