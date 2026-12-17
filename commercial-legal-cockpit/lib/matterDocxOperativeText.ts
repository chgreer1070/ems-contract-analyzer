/**
 * Shared Word → operative-text path for matter reading and notice deadlines.
 * Local package checks stay fail-closed; remote text is cross-checked against
 * verified body paragraphs from the local evidence receipt.
 *
 * Returned warnings are plain messages (no filename prefix). Callers prefix
 * with the document filename so notes match other extraction paths.
 */
import { extractDocument } from "@/lib/documentExtraction";
import type { DocxEvidence } from "@/lib/docxEvidence";
import { ContractTwinCoreClient } from "@/lib/contracttwinCoreClient";
import { MatterReadingError } from "@/lib/matterDocumentReading.mjs";

function normalizeText(value: string): string {
  return value.replace(/\s+/g, " ").trim();
}

/**
 * Verify remote operative text against local body evidence in one linear pass.
 * Comment "leak" checks only fire when comment text is not already part of the
 * expected body text, so short reviewer notes like "1" or "a" do not 409.
 */
export function assertDocxRemoteMatchesLocalEvidence(
  filename: string,
  evidence: DocxEvidence,
  remoteText: string,
): void {
  const bodyParagraphs = evidence.stories
    .filter((story) => story.kind === "body")
    .flatMap((story) => story.paragraphs)
    .map((paragraph) => normalizeText(paragraph.proposedText))
    .filter((paragraph) => paragraph.length > 0);
  if (bodyParagraphs.length === 0) {
    throw new MatterReadingError(`${filename} has no readable body text for verification.`, 409);
  }

  const remote = normalizeText(remoteText);
  const expectedBody = bodyParagraphs.join("\n");
  let cursor = 0;
  for (const paragraph of bodyParagraphs) {
    const index = remote.indexOf(paragraph, cursor);
    if (index === -1) {
      throw new MatterReadingError(
        `${filename} remote extraction does not match the verified Word package body text.`,
        409,
      );
    }
    cursor = index + paragraph.length;
  }

  for (const comment of evidence.comments) {
    const commentText = normalizeText(comment.text);
    if (!commentText) continue;
    // Only treat as a leak when the comment is not already ordinary body wording.
    if (expectedBody.includes(commentText)) continue;
    if (remote.includes(commentText)) {
      throw new MatterReadingError(
        `${filename} returned comment text on the operative agreement path.`,
        409,
      );
    }
  }
}

export async function extractMatterDocxOperativeText(args: {
  filename: string;
  bytes: ArrayBuffer;
  mimeType: string;
  extractionMethod: string | null;
  serviceUrl: string;
  apiKey: string;
}): Promise<{ text: string; warnings: string[] }> {
  const packageCheck = await extractDocument(args.bytes, args.mimeType);
  if (
    packageCheck.method !== "DOCX_OOXML_EVIDENCE" ||
    packageCheck.method !== args.extractionMethod ||
    !packageCheck.docxEvidence ||
    packageCheck.docxEvidence.analysisEligible !== true
  ) {
    throw new MatterReadingError(
      `${args.filename} is unsupported, corrupted, or ambiguous and cannot be read as the agreement.`,
      409,
    );
  }
  const extracted = await ContractTwinCoreClient.extractDocumentText(
    args.serviceUrl,
    { filename: args.filename, bytes: args.bytes, mimeType: args.mimeType },
    { apiKey: args.apiKey },
  );
  assertDocxRemoteMatchesLocalEvidence(args.filename, packageCheck.docxEvidence, extracted.text);
  const warnings: string[] = [];
  if (extracted.revisions.length > 0 || extracted.annotations.length > 0) {
    warnings.push("Comments and tracked changes stay off the operative agreement path.");
  }
  warnings.push(...extracted.warnings);
  return { text: extracted.text, warnings };
}
