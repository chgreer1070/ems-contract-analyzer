import { readFileSync } from "node:fs";
import { rm, stat } from "node:fs/promises";
import path from "node:path";
import { expect, test } from "@playwright/test";
import { analyzeAgreementText, runForecastScenario, runPriceScenario } from "../lib/contracttwinCoreClient";
import {
  buildMatterReadingRequest,
  projectReadingCalendar,
  projectReadingCitations,
  projectReadingDeadlineWarnings,
  projectReadingDeadlines,
  projectReadingFacts,
  type MatterReadingDocument,
} from "../lib/matterDocumentReading.mjs";

const matterId = "00000000-0000-4000-8000-000000000010";
const baseId = "00000000-0000-4000-8000-0000000000a1";
const wordId = "00000000-0000-4000-8000-0000000000a2";

test("a matter reads its own text and keeps Word comments off the agreement path", async ({ page }) => {
  await page.route(`**/api/matters/${matterId}/documents`, (route) =>
    route.fulfill({
      json: {
        ok: true,
        mode: "database",
        documents: [
          {
            id: baseId,
            filename: "sample-msa.txt",
            document_type: "MSA",
            extraction_method: "PLAIN_TEXT",
            extraction_status: "EXTRACTED",
            integrity_status: "SERVER_VERIFIED",
            security_scan_status: "CLEAN",
            deletion_status: "ACTIVE",
            source_status: "DRAFT",
          },
          {
            id: wordId,
            filename: "redline.docx",
            document_type: "AMENDMENT",
            extraction_method: "DOCX_OOXML_EVIDENCE",
            extraction_status: "EXTRACTED",
            integrity_status: "SERVER_VERIFIED",
            security_scan_status: "CLEAN",
            deletion_status: "ACTIVE",
            source_status: "CURRENT",
          },
        ],
      },
    }),
  );
  const savedSnapshots: Array<Record<string, unknown>> = [];
  await page.route(`**/api/matters/${matterId}/reading/snapshots`, async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({
        json: {
          ok: true,
          relianceRecord: false,
          approval: false,
          disclaimer: "Saved reading snapshot — not an approval, not a decision, and not legal-reliance evidence.",
          snapshots: savedSnapshots,
        },
      });
      return;
    }
    const body = route.request().postDataJSON() as Record<string, unknown>;
    expect(body.relianceRecord).toBe(false);
    expect(body.approval).toBe(false);
    expect(body.readingBindingToken).toBe("e".repeat(64));
    const snapshot = {
      id: "00000000-0000-4000-8000-0000000000s1",
      analysisId: body.analysisId,
      engineVersion: body.engineVersion,
      snapshotHash: "b".repeat(64),
      createdAt: "2025-11-16T12:00:00.000Z",
      disclaimer: "Saved reading snapshot — not an approval, not a decision, and not legal-reliance evidence.",
      relianceRecord: false,
      approval: false,
    };
    savedSnapshots.unshift(snapshot);
    await route.fulfill({
      json: {
        ok: true,
        relianceRecord: false,
        approval: false,
        disclaimer: snapshot.disclaimer,
        snapshot,
      },
    });
  });
  await page.route(`**/api/matters/${matterId}/reading`, async (route) => {
    const body = route.request().postDataJSON() as { baseDocumentId?: string; amendmentDocumentIds?: string[] };
    expect(body.baseDocumentId).toBe(baseId);
    expect(body.amendmentDocumentIds).toEqual([]);
    await route.fulfill({
      json: {
        ok: true,
        relianceRecord: false,
        approval: false,
        analysisId: "analysis-synthetic-harborline",
        engineVersion: "contracttwin-test-1",
        documentShas: [{ documentId: baseId, serverSha256: "a".repeat(64) }],
        readingBindingToken: "e".repeat(64),
        calendar: [],
        exposure: { domains: [] },
        disclaimer: "This is a reading aid. It is not a legal conclusion.",
        notes: ["sample-msa.txt is still a draft."],
        warnings: ["An amendment replacement could not be read."],
        operativeStatusUncertain: true,
        facts: [
          {
            id: "fact-1",
            kind: "fact",
            statement: "The payment term is 30 days.",
            operative: true,
            citations: [{ quote: "Payment is thirty (30) days.", originalFilename: "sample-msa.txt", section: "1.1", sourceDocumentId: baseId }],
          },
        ],
        impacts: [
          {
            kind: null,
            citations: [],
            source_fact_ids: [],
            domain: "pricing",
            area: "cash",
            summary: "The dollar effect cannot be determined.",
            amount: null,
            determination: "cannot_be_determined",
          },
        ],
      },
    });
  });

  await page.goto(`/matters/${matterId}`);
  await expect(page.getByTestId("matter-document-reading")).toContainText("not an approval");
  await expect(page.getByTestId("matter-document-reading")).toContainText("does not save this as a decision");
  await expect(page.getByTestId("word-evidence-note")).toContainText("redline.docx");
  await expect(page.getByTestId("word-evidence-note")).toContainText("comments and redlines stay off the agreement path");
  await page.getByTestId("reading-base").selectOption(baseId);
  await page.getByTestId("read-documents").click();
  await expect(page.getByTestId("matter-reading-disclaimer")).toContainText("not a legal conclusion");
  await expect(page.getByTestId("matter-reading-quote")).toContainText("thirty (30) days");
  await expect(page.getByTestId("matter-reading-note")).toContainText("still a draft");
  await expect(page.getByTestId("matter-reading-impact")).toContainText("cannot be determined");
  await expect(page.getByTestId("matter-reading-warning")).toContainText("could not be read");
  await expect(page.getByTestId("matter-reading-fact")).toContainText("Contractual fact — current in this conditional reading; operative status requires review");
  await expect(page.getByTestId("matter-reading-fact")).not.toContainText("In force");
  await expect(page.getByTestId("matter-reading-impact")).not.toContainText("USD");
  await page.getByTestId("save-reading-snapshot").click();
  await expect(page.getByTestId("reading-snapshot-saved")).toContainText("not an approval");
  await expect(page.getByTestId("reading-snapshot-item")).toContainText("not an approval");
  await expect(page.getByTestId("reading-snapshot-list")).toContainText("NOT AN APPROVAL");
  await page.screenshot({ path: test.info().outputPath("matter-reading-non-reliance-snapshot.png"), fullPage: true });
});

test("a matter can read an accepted Word agreement", async ({ page }) => {
  const wordBaseId = "00000000-0000-4000-8000-0000000000d1";
  await page.route(`**/api/matters/${matterId}/documents`, (route) =>
    route.fulfill({
      json: {
        ok: true,
        mode: "database",
        documents: [
          {
            id: wordBaseId,
            filename: "harborline-msa.docx",
            document_type: "MSA",
            extraction_method: "DOCX_OOXML_EVIDENCE",
            extraction_status: "EXTRACTED",
            integrity_status: "SERVER_VERIFIED",
            security_scan_status: "CLEAN",
            deletion_status: "ACTIVE",
            source_status: "EXECUTED",
          },
        ],
      },
    }),
  );
  await page.route(`**/api/matters/${matterId}/reading`, async (route) => {
    const body = route.request().postDataJSON() as { baseDocumentId?: string; amendmentDocumentIds?: string[] };
    expect(body.baseDocumentId).toBe(wordBaseId);
    expect(body.amendmentDocumentIds).toEqual([]);
    await route.fulfill({
      json: {
        ok: true,
        relianceRecord: false,
        approval: false,
        disclaimer: "This is a reading aid. It is not a legal conclusion.",
        notes: ["harborline-msa.docx: Comments and tracked changes stay off the operative agreement path."],
        warnings: [],
        operativeStatusUncertain: true,
        facts: [
          {
            id: "fact-docx-1",
            kind: "fact",
            statement: "The payment term is 30 days.",
            operative: true,
            citations: [
              {
                quote: "Customer shall pay each undisputed invoice within thirty (30) days after the invoice date.",
                originalFilename: "harborline-msa.docx",
                section: "1.1",
                sourceDocumentId: wordBaseId,
              },
            ],
          },
        ],
        impacts: [],
      },
    });
  });

  await page.setViewportSize({ width: 1440, height: 1100 });
  await page.goto(`/matters/${matterId}`);
  await expect(page.getByTestId("matter-document-reading")).toContainText("Word agreements use accepted wording only");
  await page.getByTestId("reading-base").selectOption(wordBaseId);
  await page.getByTestId("read-documents").click();
  await expect(page.getByTestId("matter-reading-fact")).toContainText("The payment term is 30 days.");
  await expect(page.getByTestId("matter-reading-quote")).toContainText("thirty (30) days");
  await expect(page.getByTestId("matter-reading-note")).toContainText("Comments and tracked changes stay off the operative agreement path");
  await page.getByTestId("matter-document-reading").screenshot({ path: "test-results/docx-matter-reading.png" });
  await page.screenshot({ path: "test-results/docx-matter-reading-full.png", fullPage: true });
});

test("amendments are sent in selection order without a user-confirmed chronology", async ({ page }) => {
  const earlierId = "00000000-0000-4000-8000-0000000000b1";
  const laterId = "00000000-0000-4000-8000-0000000000b2";
  const documents = [[baseId, "Base", "MSA"], [laterId, "Later", "AMENDMENT"], [earlierId, "Earlier", "AMENDMENT"]].map(([id, filename, document_type]) => ({
    id, filename, document_type, extraction_method: "PLAIN_TEXT", extraction_status: "EXTRACTED", integrity_status: "SERVER_VERIFIED", security_scan_status: "CLEAN", deletion_status: "ACTIVE", source_status: "EXECUTED",
  }));
  const posts: Array<{ baseDocumentId?: string; amendmentDocumentIds?: string[]; amendmentOrderConfirmed?: boolean }> = [];
  await page.route(`**/api/matters/${matterId}/documents`, route => route.fulfill({ json: { ok: true, documents } }));
  await page.route(`**/api/matters/${matterId}/reading/snapshots`, route => route.fulfill({
    json: { ok: true, relianceRecord: false, approval: false, disclaimer: "Saved reading snapshot — not an approval.", snapshots: [] },
  }));
  await page.route(`**/api/matters/${matterId}/reading`, async route => {
    posts.push(route.request().postDataJSON());
    await route.fulfill({ json: {
      ok: true,
      relianceRecord: false,
      approval: false,
      analysisId: "analysis-synthetic-order",
      engineVersion: "contracttwin-test-1",
      documentShas: [{ documentId: baseId, serverSha256: "a".repeat(64) }],
      calendar: [],
      exposure: { domains: [] },
      disclaimer: "This is a reading aid. It is not a legal conclusion.",
      notes: [],
      warnings: [],
      operativeStatusUncertain: false,
      impacts: [],
      facts: [
        { id: "payment", kind: "fact", operative: true, statement: "The payment term is 30 days.", citations: [{ quote: "within thirty (30) days", originalFilename: "Later", section: "1.1", sourceDocumentId: laterId }] },
      ],
    } });
  });
  await page.goto(`/matters/${matterId}`);
  await page.getByTestId("reading-base").selectOption(baseId);
  await page.getByLabel("Later", { exact: true }).check();
  await page.getByLabel("Earlier", { exact: true }).check();
  await expect(page.getByTestId("reading-amendment-order")).toContainText("effective date written in each amendment");
  await expect(page.getByTestId("reading-amendment-order")).toContainText("ambiguous");
  await expect(page.getByRole("button", { name: "Move earlier" })).toHaveCount(0);
  await expect(page.getByLabel(/I have reviewed and confirm/)).toHaveCount(0);
  await expect(page.getByTestId("read-documents")).toBeEnabled();
  await page.getByTestId("read-documents").click();
  await expect(page.getByTestId("matter-reading-fact")).toContainText("The payment term is 30 days.");
  await page.getByTestId("matter-document-reading").screenshot({ path: "test-results/stated-date-reading.png" });
  await page.getByLabel("Later", { exact: true }).uncheck();
  await page.getByLabel("Earlier", { exact: true }).uncheck();
  await page.getByLabel("Earlier", { exact: true }).check();
  await page.getByLabel("Later", { exact: true }).check();
  await page.getByTestId("read-documents").click();
  await expect(page.getByTestId("matter-reading-fact")).toContainText("The payment term is 30 days.");
  expect(posts).toEqual([
    { baseDocumentId: baseId, amendmentDocumentIds: [laterId, earlierId] },
    { baseDocumentId: baseId, amendmentDocumentIds: [earlierId, laterId] },
  ]);
  expect(posts.every(post => post.amendmentOrderConfirmed === undefined)).toBe(true);
});

test("an undated amendment and a tied date are shown with the stated reason", async ({ page }) => {
  const undatedId = "00000000-0000-4000-8000-0000000000c1";
  const documents = [[baseId, "Base", "MSA"], [undatedId, "Undated", "AMENDMENT"]].map(([id, filename, document_type]) => ({
    id, filename, document_type, extraction_method: "PLAIN_TEXT", extraction_status: "EXTRACTED", integrity_status: "SERVER_VERIFIED", security_scan_status: "CLEAN", deletion_status: "ACTIVE", source_status: "EXECUTED",
  }));
  await page.route(`**/api/matters/${matterId}/documents`, route => route.fulfill({ json: { ok: true, documents } }));
  await page.route(`**/api/matters/${matterId}/reading/snapshots`, route => route.fulfill({
    json: { ok: true, relianceRecord: false, approval: false, disclaimer: "Saved reading snapshot — not an approval.", snapshots: [] },
  }));
  await page.route(`**/api/matters/${matterId}/reading`, async route => {
    await route.fulfill({
      status: 400,
      json: { ok: false, error: "Undated has no stated effective date, so it was not read. An amendment is ordered only by the effective date written in that amendment." },
    });
  });
  await page.goto(`/matters/${matterId}`);
  await page.getByTestId("reading-base").selectOption(baseId);
  await page.getByLabel("Undated", { exact: true }).check();
  await page.getByTestId("read-documents").click();
  await expect(page.getByTestId("matter-reading-error")).toContainText("no stated effective date");
  await page.route(`**/api/matters/${matterId}/reading`, async route => {
    await route.fulfill({
      status: 400,
      json: { ok: false, error: "Earlier and Later state the same effective date 2025-03-01, so their order is ambiguous and the reading stopped." },
    });
  });
  await page.getByTestId("read-documents").click();
  await expect(page.getByTestId("matter-reading-error")).toContainText("ambiguous");
  await expect(page.getByTestId("matter-reading-fact")).toHaveCount(0);
});

test("notice deadlines show Harborline amended, base-only, missing business day, and February 29 assumption cases", async ({ page }) => {
  const serviceUrl = process.env.CONTRACTTWIN_CORE_URL ?? "http://127.0.0.1:8080";
  const apiKey = process.env.CONTRACTTWIN_API_KEY ?? "e2e-reading-key";
  const configDir = path.resolve(__dirname, "..");
  const fixturesDir = path.resolve(configDir, "..", "contracttwin", "tests", "fixtures");

  const msaDocId = "00000000-0000-4000-8000-0000000000d1";
  const amendDocId = "00000000-0000-4000-8000-0000000000d2";
  const noBizDocId = "00000000-0000-4000-8000-0000000000d3";
  const leapDocId = "00000000-0000-4000-8000-0000000000d4";

  const texts: Record<string, string> = {
    [msaDocId]: readFileSync(path.join(fixturesDir, "harborline_msa.txt"), "utf8"),
    [amendDocId]: readFileSync(path.join(fixturesDir, "harborline_amendment_1.txt"), "utf8"),
    [noBizDocId]:
      "1. Notices\n\n1.1 E&O Notice. Customer shall give written notice of claimed Excess and Obsolete inventory no later than ten (10) business days after June 30, 2025.\n",
    [leapDocId]: [
      "LEAP AGREEMENT",
      "",
      'This Leap Agreement is entered into as of February 29, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.',
      "",
      "The initial term begins on the Effective Date and continues until March 1, 2025.",
      "",
      "1. Pricing",
      "",
      "1.1 Price Notice. Manufacturer shall give written notice at least sixty (60) days before each anniversary of the Effective Date before an annual price adjustment may take effect.",
      "",
    ].join("\n"),
  };

  const docs = [
    [msaDocId, "harborline_msa.txt", "MSA"],
    [amendDocId, "harborline_amendment_1.txt", "AMENDMENT"],
    [noBizDocId, "missing-business-day.txt", "MSA"],
    [leapDocId, "leap-msa.txt", "MSA"],
  ].map(([id, filename, document_type]) => ({
    id,
    filename,
    document_type,
    extraction_method: "PLAIN_TEXT",
    extraction_status: "EXTRACTED",
    integrity_status: "SERVER_VERIFIED",
    security_scan_status: "CLEAN",
    deletion_status: "ACTIVE",
    source_status: "EXECUTED",
  }));

  const readingDocs: MatterReadingDocument[] = docs.map((doc) => ({
    id: doc.id,
    filename: doc.filename,
    documentType: doc.document_type,
    extractionMethod: doc.extraction_method,
    extractionStatus: doc.extraction_status,
    integrityStatus: doc.integrity_status,
    securityScanStatus: doc.security_scan_status,
    deletionStatus: doc.deletion_status,
    sourceStatus: doc.source_status,
  }));

  await page.setViewportSize({ width: 1280, height: 1400 });
  await page.route(`**/api/matters/${matterId}/documents`, (route) =>
    route.fulfill({ json: { ok: true, mode: "database", documents: docs } }),
  );
  await page.route(`**/api/matters/${matterId}/reading/snapshots`, (route) =>
    route.fulfill({
      json: { ok: true, relianceRecord: false, approval: false, disclaimer: "Saved reading snapshot — not an approval.", snapshots: [] },
    }),
  );
  await page.route(`**/api/matters/${matterId}/reading/deadlines`, async (route) => {
    const body = route.request().postDataJSON() as { baseDocumentId: string; amendmentDocumentIds?: string[] };
    const req = buildMatterReadingRequest({
      documents: readingDocs,
      chunksByDocumentId: new Map(Object.entries(texts).map(([id, text]) => [id, [text]])),
      baseDocumentId: body.baseDocumentId,
      amendmentDocumentIds: body.amendmentDocumentIds ?? [],
    });
    const analysis = await analyzeAgreementText(
      serviceUrl,
      { agreement_key: `e2e-deadlines:${matterId}`, base: req.base, amendments: req.amendments },
      { apiKey },
    );
    const deadlines = projectReadingDeadlines(analysis, req.documents);
    const warnings = projectReadingDeadlineWarnings(analysis.warnings);
    await route.fulfill({
      json: {
        ok: true,
        relianceRecord: false,
        approval: false,
        disclaimer: analysis.disclaimer,
        notes: req.notes,
        warnings,
        operativeStatusUncertain: warnings.length > 0 || req.notes.length > 0,
        documents: req.documents,
        deadlines,
      },
    });
  });
  await page.route(`**/api/matters/${matterId}/reading`, async (route) => {
    if (route.request().url().endsWith("/reading/deadlines")) {
      await route.fallback();
      return;
    }
    const body = route.request().postDataJSON() as { baseDocumentId: string; amendmentDocumentIds?: string[] };
    const req = buildMatterReadingRequest({
      documents: readingDocs,
      chunksByDocumentId: new Map(Object.entries(texts).map(([id, text]) => [id, [text]])),
      baseDocumentId: body.baseDocumentId,
      amendmentDocumentIds: body.amendmentDocumentIds ?? [],
    });
    const analysis = await analyzeAgreementText(
      serviceUrl,
      { agreement_key: `e2e-reading:${matterId}`, base: req.base, amendments: req.amendments },
      { apiKey },
    );
    await route.fulfill({
      json: {
        ok: true,
        relianceRecord: false,
        approval: false,
        disclaimer: analysis.disclaimer,
        notes: req.notes,
        warnings: analysis.warnings,
        operativeStatusUncertain: analysis.warnings.length > 0 || req.notes.length > 0,
        documents: req.documents,
        facts: projectReadingFacts(analysis, req.documents),
        calendar: projectReadingCalendar(analysis, req.documents),
        deadlines: projectReadingDeadlines(analysis, req.documents),
        impacts: analysis.exposure.domains.flatMap((domain) =>
          domain.impacts.map((impact) => ({
            domain: domain.domain,
            area: impact.area,
            summary: impact.summary,
            amount: impact.amount,
            determination: impact.determination,
            kind: impact.kind,
            citations: projectReadingCitations(impact.citations, req.documents),
            source_fact_ids: impact.source_fact_ids,
          })),
        ),
      },
    });
  });

  const saveVerifiedScreenshot = async (filename: string) => {
    const outPath = path.resolve(configDir, "test-results", filename);
    await rm(outPath, { force: true });
    await page.getByTestId("matter-document-reading").screenshot({ path: outPath });
    const fileStat = await stat(outPath);
    expect(fileStat.isFile(), `${filename} is missing`).toBe(true);
    expect(fileStat.size, `${filename} is empty`).toBeGreaterThan(0);
  };

  await page.goto(`/matters/${matterId}`);

  // Case (1): Harborline base + Amendment No. 1 (AC1, AC2, AC4)
  await page.getByTestId("reading-base").selectOption(msaDocId);
  await page.getByLabel("harborline_amendment_1.txt", { exact: true }).check();
  await page.getByTestId("read-deadlines").click();

  const section = page.getByTestId("matter-reading-deadlines-section");
  await expect(section.getByRole("heading", { name: "Notice deadlines", exact: true })).toBeVisible();
  await expect(page.getByTestId("matter-reading-deadlines-note")).toHaveText(
    "This list is not a reminder, sends no notice, and is not a decision.",
  );

  const eoRow = page.getByTestId("matter-reading-deadline").filter({ hasText: "2025-07-14" });
  await expect(eoRow).toContainText("Calculated inference");
  await expect(eoRow).toContainText(
    "5.3 E&O Notice. Customer shall give written notice of claimed Excess and Obsolete inventory no later than ten (10) business days after the end of the calendar quarter in which the inventory became Excess and Obsolete. For the calendar quarter ending June 30, 2025, that notice is due ten (10) business days after June 30, 2025.",
  );
  await expect(eoRow).toContainText("harborline_amendment_1.txt · Section 5.3");
  await expect(eoRow).toContainText(
    '1.1 "Business Day" means any day other than a Saturday or Sunday. The parties agree that public holidays are not excluded.',
  );
  await expect(eoRow).toContainText("harborline_msa.txt · Section 1.1");

  // AC4: 2025-07-21 appears nowhere with amendment selected
  await expect(section).not.toContainText("2025-07-21");

  // AC2: two price-notice dates 2024-11-16 and 2025-11-16, each with >= 2 distinct quotes
  const priceRows = page.getByTestId("matter-reading-deadline").filter({ hasText: "Price-adjustment notice" });
  await expect(priceRows).toHaveCount(2);
  await expect(priceRows.nth(0)).toContainText("2024-11-16");
  await expect(priceRows.nth(1)).toContainText("2025-11-16");
  expect(new Set(await priceRows.nth(0).getByTestId("matter-reading-deadline-quote").allInnerTexts()).size).toBeGreaterThanOrEqual(2);
  expect(new Set(await priceRows.nth(1).getByTestId("matter-reading-deadline-quote").allInnerTexts()).size).toBeGreaterThanOrEqual(2);

  await saveVerifiedScreenshot("ct02-ac1-harborline-amended.png");

  // Verify "Notice deadlines" also renders under the facts when "Read these documents" is clicked
  await page.getByTestId("read-documents").click();
  await expect(page.getByTestId("matter-reading-fact").first()).toBeVisible();
  await expect(page.getByTestId("matter-reading-deadlines-section").getByRole("heading", { name: "Notice deadlines", exact: true })).toBeVisible();
  await expect(page.getByTestId("matter-reading-deadline").filter({ hasText: "2025-07-14" })).toContainText("Calculated inference");

  // Case (2) AC3(a): Harborline base only -> E&O rule only, no E&O date
  await page.getByLabel("harborline_amendment_1.txt", { exact: true }).uncheck();
  await page.getByTestId("read-deadlines").click();
  const baseEoRow = page.getByTestId("matter-reading-deadline").filter({ hasText: "Excess-and-obsolete notice is due 15 business days" });
  await expect(baseEoRow).toContainText("Contractual fact");
  await expect(baseEoRow).toContainText("Date cannot be determined");
  await expect(baseEoRow).toContainText("The clause states the rule. It does not list every quarter-end.");
  await expect(baseEoRow).toContainText("harborline_msa.txt · Section 5.3");
  await expect(section).not.toContainText("2025-07-14");
  await expect(section).not.toContainText("2025-07-21");

  await saveVerifiedScreenshot("ct02-ac3a-harborline-base-only.png");

  // Case (3) AC3(b): Made-up inline text with no business-day meaning -> E&O undated with reason
  await page.getByTestId("reading-base").selectOption(noBizDocId);
  await page.getByTestId("read-deadlines").click();
  const noBizRow = page.getByTestId("matter-reading-deadline").filter({ hasText: "business-day meaning is missing" });
  await expect(noBizRow).toContainText("Contractual fact");
  await expect(noBizRow).toContainText("Date cannot be determined");
  await expect(noBizRow).toContainText("missing-business-day.txt · Section 1.1");
  await expect(section).not.toContainText("2025-07-14");

  // Case (4) AC5: Made-up inline text with February 29 effective date -> Assumption item + 2024-12-30 and 2025-02-28 naming it
  await page.getByTestId("reading-base").selectOption(leapDocId);
  await page.getByTestId("read-deadlines").click();
  const assumptionRow = page.getByTestId("matter-reading-deadline").filter({
    has: page.getByTestId("matter-reading-deadline-kind").filter({ hasText: /^Assumption$/ }),
  });
  await expect(assumptionRow).toHaveCount(1);
  await expect(assumptionRow).toContainText("2025 has no February 29");
  await expect(assumptionRow).toContainText("Date cannot be determined");
  await expect(assumptionRow).toContainText(
    'This Leap Agreement is entered into as of February 29, 2024 (the "Effective Date"), by and between Northwind Devices, Inc. and Harborline Manufacturing, LLC.',
  );
  await expect(assumptionRow).toContainText("leap-msa.txt · Section Preamble");

  const feb28Row = page.getByTestId("matter-reading-deadline").filter({ hasText: "The anniversary of the effective date in 2025 is 2025-02-28." });
  const dec30Row = page.getByTestId("matter-reading-deadline").filter({ hasText: "Price-adjustment notice for the 2025-02-28 anniversary is due 2024-12-30" });
  await expect(feb28Row.getByTestId("matter-reading-deadline-depends-on")).toContainText("Depends on Assumption (assumption-");
  await expect(dec30Row.getByTestId("matter-reading-deadline-depends-on")).toContainText("Depends on Assumption (assumption-");

  await saveVerifiedScreenshot("ct02-ac5-feb29-assumption.png");
});

test("CT-03 typed quarter-end counts Harborline base and refuses bad input", async ({ page }) => {
  const serviceUrl = process.env.CONTRACTTWIN_CORE_URL ?? "http://127.0.0.1:8080";
  const apiKey = process.env.CONTRACTTWIN_API_KEY ?? "e2e-reading-key";
  const configDir = path.resolve(__dirname, "..");
  const fixturesDir = path.resolve(configDir, "..", "contracttwin", "tests", "fixtures");

  const msaDocId = "00000000-0000-4000-8000-0000000000e1";
  const amendDocId = "00000000-0000-4000-8000-0000000000e2";
  const texts: Record<string, string> = {
    [msaDocId]: readFileSync(path.join(fixturesDir, "harborline_msa.txt"), "utf8"),
    [amendDocId]: readFileSync(path.join(fixturesDir, "harborline_amendment_1.txt"), "utf8"),
  };
  const docs = [
    [msaDocId, "harborline_msa.txt", "MSA"],
    [amendDocId, "harborline_amendment_1.txt", "AMENDMENT"],
  ].map(([id, filename, document_type]) => ({
    id,
    filename,
    document_type,
    extraction_method: "PLAIN_TEXT",
    extraction_status: "EXTRACTED",
    integrity_status: "SERVER_VERIFIED",
    security_scan_status: "CLEAN",
    deletion_status: "ACTIVE",
    source_status: "EXECUTED",
  }));
  const readingDocs: MatterReadingDocument[] = docs.map((doc) => ({
    id: doc.id,
    filename: doc.filename,
    documentType: doc.document_type,
    extractionMethod: doc.extraction_method,
    extractionStatus: doc.extraction_status,
    integrityStatus: doc.integrity_status,
    securityScanStatus: doc.security_scan_status,
    deletionStatus: doc.deletion_status,
    sourceStatus: doc.source_status,
  }));

  await page.setViewportSize({ width: 1280, height: 1400 });
  await page.route(`**/api/matters/${matterId}/documents`, (route) =>
    route.fulfill({ json: { ok: true, mode: "database", documents: docs } }),
  );
  await page.route(`**/api/matters/${matterId}/reading/snapshots`, (route) =>
    route.fulfill({
      json: { ok: true, relianceRecord: false, approval: false, disclaimer: "Saved reading snapshot — not an approval.", snapshots: [] },
    }),
  );
  await page.route(`**/api/matters/${matterId}/reading/deadlines`, async (route) => {
    const body = route.request().postDataJSON() as {
      baseDocumentId: string;
      amendmentDocumentIds?: string[];
      typedQuarterEnd?: string;
    };
    if (body.typedQuarterEnd) {
      const value = body.typedQuarterEnd;
      if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) {
        await route.fulfill({
          status: 400,
          json: {
            ok: false,
            error: "Use a calendar quarter-end as YYYY-MM-DD (March 31, June 30, September 30, or December 31).",
          },
        });
        return;
      }
      const [year, month, day] = value.split("-").map(Number);
      const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
      const lengths = [0, 31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
      if (month < 1 || month > 12 || day < 1 || day > lengths[month]) {
        await route.fulfill({
          status: 400,
          json: { ok: false, error: "That is not a real calendar date. Use YYYY-MM-DD." },
        });
        return;
      }
      if (!["03-31", "06-30", "09-30", "12-31"].includes(value.slice(5))) {
        await route.fulfill({
          status: 400,
          json: {
            ok: false,
            error: "That date is not a calendar quarter-end. Use March 31, June 30, September 30, or December 31.",
          },
        });
        return;
      }
    }
    const req = buildMatterReadingRequest({
      documents: readingDocs,
      chunksByDocumentId: new Map(Object.entries(texts).map(([id, text]) => [id, [text]])),
      baseDocumentId: body.baseDocumentId,
      amendmentDocumentIds: body.amendmentDocumentIds ?? [],
    });
    const analysis = await analyzeAgreementText(
      serviceUrl,
      {
        agreement_key: `e2e-ct03:${matterId}`,
        base: req.base,
        amendments: req.amendments,
        ...(body.typedQuarterEnd ? { typed_quarter_end: body.typedQuarterEnd } : {}),
      },
      { apiKey },
    );
    const deadlines = projectReadingDeadlines(analysis, req.documents);
    const warnings = projectReadingDeadlineWarnings(analysis.warnings);
    await route.fulfill({
      json: {
        ok: true,
        relianceRecord: false,
        approval: false,
        disclaimer: analysis.disclaimer,
        notes: req.notes,
        warnings,
        operativeStatusUncertain: warnings.length > 0 || req.notes.length > 0,
        documents: req.documents,
        deadlines,
      },
    });
  });

  const saveVerifiedScreenshot = async (filename: string) => {
    const outPath = path.resolve(configDir, "test-results", filename);
    await rm(outPath, { force: true });
    await page.getByTestId("matter-document-reading").screenshot({ path: outPath });
    const fileStat = await stat(outPath);
    expect(fileStat.isFile(), `${filename} is missing`).toBe(true);
    expect(fileStat.size, `${filename} is empty`).toBeGreaterThan(0);
  };

  await page.goto(`/matters/${matterId}`);
  await page.getByTestId("reading-base").selectOption(msaDocId);
  await page.getByTestId("read-deadlines").click();

  // CT-03-AC2: base only without typed date stays undated
  const baseEoRow = page.getByTestId("matter-reading-deadline").filter({ hasText: "Excess-and-obsolete notice is due 15 business days" });
  await expect(baseEoRow).toContainText("Date cannot be determined");
  await expect(page.getByTestId("matter-reading-typed-quarter-end")).toBeVisible();

  // CT-03-AC1: typed 2025-06-30 -> 2025-07-21 assumption
  await page.getByTestId("typed-quarter-end-input").fill("2025-06-30");
  await page.getByTestId("count-typed-quarter-end").click();
  const assumed = page.getByTestId("matter-reading-deadline").filter({ hasText: "2025-07-21" });
  await expect(assumed).toHaveCount(1);
  await expect(assumed).toContainText("Assumption");
  await expect(assumed).toContainText("Your date, not from the contract");
  await expect(assumed).toContainText("2025-06-30");
  await expect(assumed).toContainText(
    "5.3 E&O Notice. Customer shall give written notice of claimed Excess and Obsolete inventory no later than fifteen (15) business days after the end of the calendar quarter in which the inventory became Excess and Obsolete.",
  );
  await expect(assumed).toContainText("harborline_msa.txt · Section 5.3");
  await expect(assumed).toContainText(
    '1.1 "Business Day" means any day other than a Saturday or Sunday. The parties agree that public holidays are not excluded.',
  );
  await expect(assumed).toContainText("harborline_msa.txt · Section 1.1");
  await saveVerifiedScreenshot("ct03-ac1-typed-quarter-end.png");

  // CT-03-AC4: bad input refused with plain error and no counted date from that input
  await page.getByTestId("reading-base").selectOption(msaDocId);
  await page.getByTestId("read-deadlines").click();
  await page.getByTestId("typed-quarter-end-input").fill("06/30/2025");
  await page.getByTestId("count-typed-quarter-end").click();
  await expect(page.getByTestId("typed-quarter-end-error")).toContainText("YYYY-MM-DD");
  await expect(page.getByTestId("matter-reading-deadline").filter({ hasText: "2025-07-21" })).toHaveCount(0);
  await saveVerifiedScreenshot("ct03-ac4-bad-typed-quarter-end.png");

  // CT-03-AC3: amendment names quarter-end; typed input is hidden after dated inference
  await page.getByLabel("harborline_amendment_1.txt", { exact: true }).check();
  await page.getByTestId("read-deadlines").click();
  await expect(page.getByTestId("matter-reading-deadline").filter({ hasText: "2025-07-14" })).toContainText("Calculated inference");
  await expect(page.getByTestId("matter-reading-typed-quarter-end")).toHaveCount(0);

  await test.step("Overlapping substitution keeps one cited hold beside mixed E&O triggers", async () => {
    texts[amendDocId] = [
      'This Amendment is entered into as of December 1, 2025 (the "Amendment Effective Date").',
      'Section 2.4 is amended by substituting "thirty (30)" for "sixty (60)".',
    ].join("\n\n");
    texts[msaDocId] += "\n\n9. Notices\n\n9.1 Supplier shall give E&O notice two (2) business days before the calendar quarter ending June 30, 2026.\n";
    await page.getByTestId("read-deadlines").click();
    const rows = page.getByTestId("matter-reading-deadline");
    const hold = rows.filter({ hasText: "price-notice date for the 2026-01-15 anniversary" });
    await expect(hold).toHaveCount(1);
    await expect(hold.getByTestId("matter-reading-deadline-date")).toHaveText("Date cannot be determined");
    await expect(hold.getByTestId("matter-reading-deadline-basis")).toContainText("More than one deadline");
    await expect(hold).toContainText("harborline_msa.txt");
    await expect(hold).toContainText("harborline_amendment_1.txt");
    await expect(rows.filter({ hasText: /2025-11-16|2025-12-16/ })).toHaveCount(0);
    await expect(page.getByTestId("typed-quarter-end-input")).toBeVisible();
    await expect(rows.filter({ hasText: "2026-06-26" })).toContainText("Calculated inference");
  });
});

test("CT-04 price increase scenario shows Harborline within/exceeds caps and clears on input change", async ({ page }) => {
  const serviceUrl = process.env.CONTRACTTWIN_CORE_URL ?? "http://127.0.0.1:8080";
  const apiKey = process.env.CONTRACTTWIN_API_KEY ?? "e2e-reading-key";
  const configDir = path.resolve(__dirname, "..");
  const fixturesDir = path.resolve(configDir, "..", "contracttwin", "tests", "fixtures");
  const artifactsDir = "/opt/cursor/artifacts";

  const msaDocId = "00000000-0000-4000-8000-0000000000e1";
  const amendDocId = "00000000-0000-4000-8000-0000000000e2";
  const noCapDocId = "00000000-0000-4000-8000-0000000000e3";

  const harborlineBase = readFileSync(path.join(fixturesDir, "harborline_msa.txt"), "utf8");
  const harborlineAmendment = readFileSync(path.join(fixturesDir, "harborline_amendment_1.txt"), "utf8");
  const noCapText = harborlineBase.replace(
    "2.3 Adjustment Cap. Any annual price adjustment shall not exceed three percent (3%) of the prior unit price.\n\n",
    "",
  );

  const texts: Record<string, string> = {
    [msaDocId]: harborlineBase,
    [amendDocId]: harborlineAmendment,
    [noCapDocId]: noCapText,
  };

  const docs = [
    [msaDocId, "harborline_msa.txt", "MSA"],
    [amendDocId, "harborline_amendment_1.txt", "AMENDMENT"],
    [noCapDocId, "harborline_msa_no_cap.txt", "MSA"],
  ].map(([id, filename, document_type]) => ({
    id,
    filename,
    document_type,
    extraction_method: "PLAIN_TEXT",
    extraction_status: "EXTRACTED",
    integrity_status: "SERVER_VERIFIED",
    security_scan_status: "CLEAN",
    deletion_status: "ACTIVE",
    source_status: "EXECUTED",
  }));

  const readingDocs: MatterReadingDocument[] = docs.map((doc) => ({
    id: doc.id,
    filename: doc.filename,
    documentType: doc.document_type,
    extractionMethod: doc.extraction_method,
    extractionStatus: doc.extraction_status,
    integrityStatus: doc.integrity_status,
    securityScanStatus: doc.security_scan_status,
    deletionStatus: doc.deletion_status,
    sourceStatus: doc.source_status,
  }));

  await page.setViewportSize({ width: 1280, height: 1600 });
  await page.route(`**/api/matters/${matterId}/documents`, (route) =>
    route.fulfill({ json: { ok: true, mode: "database", documents: docs } }),
  );
  await page.route(`**/api/matters/${matterId}/reading/snapshots`, (route) =>
    route.fulfill({
      json: { ok: true, relianceRecord: false, approval: false, disclaimer: "Saved reading snapshot — not an approval.", snapshots: [] },
    }),
  );

  const fulfillReading = async (route: { request: () => { postDataJSON: () => unknown }; fulfill: (response: { json: unknown }) => Promise<void> }) => {
    const body = route.request().postDataJSON() as { baseDocumentId: string; amendmentDocumentIds?: string[] };
    const req = buildMatterReadingRequest({
      documents: readingDocs,
      chunksByDocumentId: new Map(Object.entries(texts).map(([id, text]) => [id, [text]])),
      baseDocumentId: body.baseDocumentId,
      amendmentDocumentIds: body.amendmentDocumentIds ?? [],
    });
    const analysis = await analyzeAgreementText(
      serviceUrl,
      { agreement_key: `e2e-price-scenario-reading:${matterId}`, base: req.base, amendments: req.amendments },
      { apiKey },
    );
    await route.fulfill({
      json: {
        ok: true,
        relianceRecord: false,
        approval: false,
        analysisId: analysis.analysis_id,
        engineVersion: analysis.engine_version,
        documentShas: (body.amendmentDocumentIds ?? []).concat(body.baseDocumentId).map((documentId) => ({
          documentId,
          serverSha256: "a".repeat(64),
        })),
        readingBindingToken: "e".repeat(64),
        disclaimer: analysis.disclaimer,
        notes: req.notes,
        warnings: analysis.warnings,
        operativeStatusUncertain: analysis.warnings.length > 0 || req.notes.length > 0,
        documents: req.documents,
        facts: projectReadingFacts(analysis, req.documents),
        calendar: projectReadingCalendar(analysis, req.documents),
        deadlines: projectReadingDeadlines(analysis, req.documents),
        exposure: analysis.exposure,
        impacts: analysis.exposure.domains.flatMap((domain) =>
          domain.impacts.map((impact) => ({
            domain: domain.domain,
            area: impact.area,
            summary: impact.summary,
            amount: impact.amount,
            determination: impact.determination,
            kind: impact.kind,
            citations: projectReadingCitations(impact.citations, req.documents),
            source_fact_ids: impact.source_fact_ids,
          })),
        ),
      },
    });
  };

  await page.route(`**/api/matters/${matterId}/reading/price-scenario`, async (route) => {
    const body = route.request().postDataJSON() as {
      baseDocumentId: string;
      amendmentDocumentIds?: string[];
      product: string;
      proposedIncreasePercent: string;
      quantity?: string;
    };
    const req = buildMatterReadingRequest({
      documents: readingDocs,
      chunksByDocumentId: new Map(Object.entries(texts).map(([id, text]) => [id, [text]])),
      baseDocumentId: body.baseDocumentId,
      amendmentDocumentIds: body.amendmentDocumentIds ?? [],
    });
    const scenario = await runPriceScenario(
      serviceUrl,
      {
        agreement_key: `e2e-price-scenario:${matterId}`,
        base: req.base,
        amendments: req.amendments,
        product: body.product,
        proposed_increase_percent: body.proposedIncreasePercent,
        quantity: body.quantity ? Number(body.quantity) : null,
      },
      { apiKey },
    );
    await route.fulfill({
      json: {
        ok: true,
        relianceRecord: false,
        approval: false,
        notes: req.notes,
        documents: req.documents,
        scenario: {
          determination: scenario.determination,
          status: scenario.status,
          reason: scenario.reason,
          product: scenario.product,
          proposedIncreasePercent: scenario.proposed_increase_percent,
          quantity: scenario.quantity,
          contractUnitPrice: scenario.contract_unit_price,
          proposedUnitPrice: scenario.proposed_unit_price,
          maximumUnitPrice: scenario.maximum_unit_price,
          difference: scenario.difference,
          capPercent: scenario.cap_percent,
          proposedRevenueIncrease: scenario.proposed_revenue_increase,
          revenueIncreaseAtCap: scenario.revenue_increase_at_cap,
          amountAboveCap: scenario.amount_above_cap,
          priceCitation: scenario.price_citation
            ? projectReadingCitations([scenario.price_citation], req.documents)[0]
            : null,
          capCitation: scenario.cap_citation
            ? projectReadingCitations([scenario.cap_citation], req.documents)[0]
            : null,
          assumptionLabel: scenario.assumption_label,
          scenarioNote: scenario.scenario_note,
          noticePointer: scenario.notice_pointer,
        },
      },
    });
  });

  await page.route(`**/api/matters/${matterId}/reading`, async (route) => {
    if (route.request().url().endsWith("/reading/price-scenario")) {
      await route.fallback();
      return;
    }
    await fulfillReading(route);
  });

  const saveVerifiedScreenshot = async (filename: string) => {
    const outPath = path.resolve(artifactsDir, filename);
    await rm(outPath, { force: true });
    await page.getByTestId("matter-reading-price-scenario").screenshot({ path: outPath });
    const fileStat = await stat(outPath);
    expect(fileStat.isFile(), `${filename} is missing`).toBe(true);
    expect(fileStat.size, `${filename} is empty`).toBeGreaterThan(0);
  };

  await page.goto(`/matters/${matterId}`);

  // CT-04-AC1: Harborline base only, NW-100 at 2% within cap
  await page.getByTestId("reading-base").selectOption(msaDocId);
  await page.getByTestId("read-documents").click();
  await expect(page.getByTestId("matter-reading-price-scenario")).toBeVisible();
  await page.getByTestId("price-scenario-product").selectOption("NW-100");
  await page.getByTestId("price-scenario-increase").fill("2");
  await page.getByTestId("price-scenario-submit").click();
  await expect(page.getByTestId("price-scenario-assumption")).toContainText('Assumption — "Your inputs, not from the contract"');
  await expect(page.getByTestId("price-scenario-note")).toContainText("One annual adjustment, treating the cited contract price as the prior unit price");
  await expect(page.getByTestId("price-scenario-proposed-price")).toHaveText("USD 12.6480");
  await expect(page.getByTestId("price-scenario-max-price")).toHaveText("USD 12.7720");
  await expect(page.getByTestId("price-scenario-status")).toHaveText("Within stated cap");
  await expect(page.getByTestId("price-scenario-price-quote")).toContainText("Section 2.1");
  await expect(page.getByTestId("price-scenario-cap-quote")).toContainText("Section 2.3");
  await saveVerifiedScreenshot("ct04-ac1-harborline-2pct-within-cap.png");

  await page.getByTestId("price-scenario-increase").fill("3");
  await page.getByTestId("price-scenario-submit").click();
  await expect(page.getByTestId("price-scenario-status")).toHaveText("Within stated cap");
  await expect(page.getByTestId("price-scenario-proposed-price")).toHaveText("USD 12.7720");

  // CT-04-AC2: base + amendment, 5%, qty 10,000 exceeds cap with revenue totals
  await page.getByLabel("harborline_amendment_1.txt", { exact: true }).check();
  await page.getByTestId("read-documents").click();
  await page.getByTestId("price-scenario-product").selectOption("NW-100");
  await page.getByTestId("price-scenario-increase").fill("5");
  await page.getByTestId("price-scenario-quantity").fill("10000");
  await page.getByTestId("price-scenario-submit").click();
  await expect(page.getByTestId("price-scenario-proposed-price")).toHaveText("USD 13.0200");
  await expect(page.getByTestId("price-scenario-status")).toHaveText("Exceeds stated cap");
  await expect(page.getByTestId("price-scenario-proposed-revenue")).toHaveText("USD 6,200.00");
  await expect(page.getByTestId("price-scenario-capped-revenue")).toHaveText("USD 3,720.00");
  await expect(page.getByTestId("price-scenario-above-cap")).toHaveText("USD 2,480.00");
  await saveVerifiedScreenshot("ct04-ac2-harborline-5pct-qty-exceeds.png");

  // No-quantity response omits revenue totals
  await page.getByTestId("price-scenario-quantity").fill("");
  await page.getByTestId("price-scenario-submit").click();
  await expect(page.getByTestId("price-scenario-status")).toHaveText("Exceeds stated cap");
  await expect(page.getByTestId("price-scenario-proposed-revenue")).toHaveCount(0);

  // CT-04-AC4(a): Section 2.3 removed -> Cannot be determined (screenshot)
  await page.getByTestId("reading-base").selectOption(noCapDocId);
  await page.getByTestId("read-documents").click();
  await page.getByTestId("price-scenario-product").selectOption("NW-100");
  await page.getByTestId("price-scenario-increase").fill("2");
  await page.getByTestId("price-scenario-submit").click();
  await expect(page.getByTestId("price-scenario-undetermined")).toContainText("Cannot be determined");
  await expect(page.getByTestId("price-scenario-undetermined")).toContainText("No operative annual price adjustment cap");
  await expect(page.getByTestId("price-scenario-supported")).toHaveCount(0);
  await saveVerifiedScreenshot("ct04-ac4a-missing-cap-cannot-be-determined.png");

  // CT-04-AC5: changing an input clears the displayed result
  await page.getByTestId("reading-base").selectOption(msaDocId);
  await page.getByTestId("read-documents").click();
  await page.getByTestId("price-scenario-product").selectOption("NW-100");
  await page.getByTestId("price-scenario-increase").fill("2");
  await page.getByTestId("price-scenario-submit").click();
  await expect(page.getByTestId("price-scenario-result")).toBeVisible();
  await page.getByTestId("price-scenario-increase").fill("4");
  await expect(page.getByTestId("price-scenario-result")).toHaveCount(0);
  await saveVerifiedScreenshot("ct04-ac5-cleared-on-input-change.png");
});

test("CT-05 forecast reduction scenario shows Harborline within/exceeds flexibility and clears on input change", async ({ page }) => {
  const serviceUrl = process.env.CONTRACTTWIN_CORE_URL ?? "http://127.0.0.1:8080";
  const apiKey = process.env.CONTRACTTWIN_API_KEY ?? "e2e-reading-key";
  const configDir = path.resolve(__dirname, "..");
  const fixturesDir = path.resolve(configDir, "..", "contracttwin", "tests", "fixtures");
  const artifactsDir = "/opt/cursor/artifacts";

  const msaDocId = "00000000-0000-4000-8000-0000000000f1";
  const amendDocId = "00000000-0000-4000-8000-0000000000f2";

  const harborlineBase = readFileSync(path.join(fixturesDir, "harborline_msa.txt"), "utf8");
  const harborlineAmendment = readFileSync(path.join(fixturesDir, "harborline_amendment_1.txt"), "utf8");

  const texts: Record<string, string> = {
    [msaDocId]: harborlineBase,
    [amendDocId]: harborlineAmendment,
  };

  const docs = [
    [msaDocId, "harborline_msa.txt", "MSA"],
    [amendDocId, "harborline_amendment_1.txt", "AMENDMENT"],
  ].map(([id, filename, document_type]) => ({
    id,
    filename,
    document_type,
    extraction_method: "PLAIN_TEXT",
    extraction_status: "EXTRACTED",
    integrity_status: "SERVER_VERIFIED",
    security_scan_status: "CLEAN",
    deletion_status: "ACTIVE",
    source_status: "EXECUTED",
  }));

  const readingDocs: MatterReadingDocument[] = docs.map((doc) => ({
    id: doc.id,
    filename: doc.filename,
    documentType: doc.document_type,
    extractionMethod: doc.extraction_method,
    extractionStatus: doc.extraction_status,
    integrityStatus: doc.integrity_status,
    securityScanStatus: doc.security_scan_status,
    deletionStatus: doc.deletion_status,
    sourceStatus: doc.source_status,
  }));

  const projectScenarioCitation = (
    citation: { document_id: string; document_name: string; section: string | null; quote: string } | null,
    documents: Array<{ id: string; filename: string; serviceName: string }>,
  ) => {
    if (!citation) return null;
    return projectReadingCitations([citation], documents)[0] ?? null;
  };

  await page.setViewportSize({ width: 1280, height: 1800 });
  await page.route(`**/api/matters/${matterId}/documents`, (route) =>
    route.fulfill({ json: { ok: true, mode: "database", documents: docs } }),
  );
  await page.route(`**/api/matters/${matterId}/reading/snapshots`, (route) =>
    route.fulfill({
      json: { ok: true, relianceRecord: false, approval: false, disclaimer: "Saved reading snapshot — not an approval.", snapshots: [] },
    }),
  );

  const fulfillReading = async (route: { request: () => { postDataJSON: () => unknown }; fulfill: (response: { json: unknown }) => Promise<void> }) => {
    const body = route.request().postDataJSON() as { baseDocumentId: string; amendmentDocumentIds?: string[] };
    const req = buildMatterReadingRequest({
      documents: readingDocs,
      chunksByDocumentId: new Map(Object.entries(texts).map(([id, text]) => [id, [text]])),
      baseDocumentId: body.baseDocumentId,
      amendmentDocumentIds: body.amendmentDocumentIds ?? [],
    });
    const analysis = await analyzeAgreementText(
      serviceUrl,
      { agreement_key: `e2e-forecast-scenario-reading:${matterId}`, base: req.base, amendments: req.amendments },
      { apiKey },
    );
    await route.fulfill({
      json: {
        ok: true,
        relianceRecord: false,
        approval: false,
        analysisId: analysis.analysis_id,
        engineVersion: analysis.engine_version,
        documentShas: (body.amendmentDocumentIds ?? []).concat(body.baseDocumentId).map((documentId) => ({
          documentId,
          serverSha256: "a".repeat(64),
        })),
        readingBindingToken: "e".repeat(64),
        disclaimer: analysis.disclaimer,
        notes: req.notes,
        warnings: analysis.warnings,
        operativeStatusUncertain: analysis.warnings.length > 0 || req.notes.length > 0,
        documents: req.documents,
        facts: projectReadingFacts(analysis, req.documents),
        calendar: projectReadingCalendar(analysis, req.documents),
        deadlines: projectReadingDeadlines(analysis, req.documents),
        exposure: analysis.exposure,
        impacts: analysis.exposure.domains.flatMap((domain) =>
          domain.impacts.map((impact) => ({
            domain: domain.domain,
            area: impact.area,
            summary: impact.summary,
            amount: impact.amount,
            determination: impact.determination,
            kind: impact.kind,
            citations: projectReadingCitations(impact.citations, req.documents),
            source_fact_ids: impact.source_fact_ids,
          })),
        ),
      },
    });
  };

  await page.route(`**/api/matters/${matterId}/reading/forecast-scenario`, async (route) => {
    const body = route.request().postDataJSON() as {
      baseDocumentId: string;
      amendmentDocumentIds?: string[];
      product: string;
      forecastUnits: string;
      proposedReductionUnits: string;
      timing: "outside_firm_period" | "inside_firm_period";
      uniqueMaterialsActualCostUsd?: string;
      finishedGoodsUnits?: string;
      standardMaterialsActualCostUsd?: string;
      purchaseToDemandDays?: string;
    };
    const req = buildMatterReadingRequest({
      documents: readingDocs,
      chunksByDocumentId: new Map(Object.entries(texts).map(([id, text]) => [id, [text]])),
      baseDocumentId: body.baseDocumentId,
      amendmentDocumentIds: body.amendmentDocumentIds ?? [],
    });
    const scenario = await runForecastScenario(
      serviceUrl,
      {
        agreement_key: `e2e-forecast-scenario:${matterId}`,
        base: req.base,
        amendments: req.amendments,
        product: body.product,
        forecast_units: body.forecastUnits,
        proposed_reduction_units: body.proposedReductionUnits,
        timing: body.timing,
        unique_materials_actual_cost_usd: body.uniqueMaterialsActualCostUsd ?? null,
        finished_goods_units: body.finishedGoodsUnits ? Number(body.finishedGoodsUnits) : null,
        standard_materials_actual_cost_usd: body.standardMaterialsActualCostUsd ?? null,
        purchase_to_demand_days: body.purchaseToDemandDays ?? null,
      },
      { apiKey },
    );
    await route.fulfill({
      json: {
        ok: true,
        relianceRecord: false,
        approval: false,
        notes: req.notes,
        documents: req.documents,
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
          flexibilityCitation: projectScenarioCitation(scenario.flexibility_citation, req.documents),
          firmPeriodCitation: projectScenarioCitation(scenario.firm_period_citation, req.documents),
          ncnrPurchaseCitation: projectScenarioCitation(scenario.ncnr_purchase_citation, req.documents),
          priceCitation: projectScenarioCitation(scenario.price_citation, req.documents),
          eoCitation: projectScenarioCitation(scenario.eo_citation, req.documents),
          standardMaterialsCitation: projectScenarioCitation(scenario.standard_materials_citation, req.documents),
          assumptionLabel: scenario.assumption_label,
          scenarioNote: scenario.scenario_note,
          noticePointer: scenario.notice_pointer,
        },
      },
    });
  });

  await page.route(`**/api/matters/${matterId}/reading`, async (route) => {
    if (route.request().url().endsWith("/reading/forecast-scenario")) {
      await route.fallback();
      return;
    }
    await fulfillReading(route);
  });

  const saveVerifiedScreenshot = async (filename: string) => {
    const outPath = path.resolve(artifactsDir, filename);
    await rm(outPath, { force: true });
    await page.getByTestId("matter-reading-forecast-scenario").screenshot({ path: outPath });
    const fileStat = await stat(outPath);
    expect(fileStat.isFile(), `${filename} is missing`).toBe(true);
    expect(fileStat.size, `${filename} is empty`).toBeGreaterThan(0);
  };

  await page.goto(`/matters/${matterId}`);

  // CT-05-AC1: Harborline base, outside Firm Period, 10,000 / 1,500 and 2,000
  await page.getByTestId("reading-base").selectOption(msaDocId);
  await page.getByTestId("read-documents").click();
  await expect(page.getByTestId("matter-reading-forecast-scenario")).toBeVisible();
  await page.getByTestId("forecast-scenario-product").fill("NW-100");
  await page.getByTestId("forecast-scenario-forecast").fill("10000");
  await page.getByTestId("forecast-scenario-reduction").fill("1500");
  await page.getByTestId("forecast-scenario-timing").selectOption("outside_firm_period");
  await page.getByTestId("forecast-scenario-submit").click();
  await expect(page.getByTestId("forecast-scenario-assumption")).toContainText('Assumption — "Your inputs, not from the contract"');
  await expect(page.getByTestId("forecast-scenario-note")).toContainText(
    "One reduction to the forecast outside the Firm Period. Forecast revenue removed and E&O inventory value are separate figures",
  );
  await expect(page.getByTestId("forecast-scenario-firm-days")).toHaveText("90 days");
  await expect(page.getByTestId("forecast-scenario-flexibility")).toHaveText("20%");
  await expect(page.getByTestId("forecast-scenario-allowed")).toHaveText("2000");
  await expect(page.getByTestId("forecast-scenario-beyond")).toHaveText("0");
  await expect(page.getByTestId("forecast-scenario-status")).toHaveText("Within stated flexibility");
  await saveVerifiedScreenshot("ct05-ac1-harborline-1500-within-flexibility.png");

  await page.getByTestId("forecast-scenario-reduction").fill("2000");
  await page.getByTestId("forecast-scenario-unique-cost").fill("4500.00");
  await page.getByTestId("forecast-scenario-finished-goods").fill("400");
  await page.getByTestId("forecast-scenario-submit").click();
  await expect(page.getByTestId("forecast-scenario-status")).toHaveText("Within stated flexibility");
  await expect(page.getByTestId("forecast-scenario-revenue-removed")).toHaveText("USD 24,800.00");
  await expect(page.getByTestId("forecast-scenario-eo-trigger-note")).toContainText("not met");
  await expect(page.getByTestId("forecast-scenario-combined-eo")).toHaveCount(0);
  await expect(page.getByTestId("forecast-scenario-eo-trigger-note")).not.toContainText("owes nothing");

  // CT-05-AC2: base + Amendment No. 1, 10,000 / 3,000 exceeds with E&O
  await page.getByLabel("harborline_amendment_1.txt", { exact: true }).check();
  await page.getByTestId("read-documents").click();
  await page.getByTestId("forecast-scenario-product").fill("NW-100");
  await page.getByTestId("forecast-scenario-forecast").fill("10000");
  await page.getByTestId("forecast-scenario-reduction").fill("3000");
  await page.getByTestId("forecast-scenario-timing").selectOption("outside_firm_period");
  await page.getByTestId("forecast-scenario-unique-cost").fill("4500.00");
  await page.getByTestId("forecast-scenario-finished-goods").fill("400");
  await page.getByTestId("forecast-scenario-submit").click();
  await expect(page.getByTestId("forecast-scenario-firm-days")).toHaveText("120 days");
  await expect(page.getByTestId("forecast-scenario-allowed")).toHaveText("2000");
  await expect(page.getByTestId("forecast-scenario-within")).toHaveText("2000");
  await expect(page.getByTestId("forecast-scenario-beyond")).toHaveText("1000");
  await expect(page.getByTestId("forecast-scenario-remaining")).toHaveText("7000");
  await expect(page.getByTestId("forecast-scenario-status")).toHaveText("Exceeds stated flexibility");
  await expect(page.getByTestId("forecast-scenario-revenue-removed")).toHaveText("USD 37,200.00");
  await expect(page.getByTestId("forecast-scenario-revenue-beyond")).toHaveText("USD 12,400.00");
  await expect(page.getByTestId("forecast-scenario-unique-value")).toHaveText("USD 4,500.00");
  await expect(page.getByTestId("forecast-scenario-finished-value")).toHaveText("USD 4,960.00");
  await expect(page.getByTestId("forecast-scenario-combined-eo")).toHaveText("USD 9,460.00");
  await expect(page.getByTestId("forecast-scenario-standard-materials")).toHaveText("Standard materials: not calculated");
  await expect(page.getByTestId("forecast-scenario-firm-quote")).toContainText("harborline_amendment_1.txt");
  await expect(page.getByTestId("forecast-scenario-firm-quote")).toContainText("120");
  await saveVerifiedScreenshot("ct05-ac2-harborline-amendment-exceeds-eo.png");

  // CT-07-AC1: standard materials within the 60-day purchase window
  await page.getByTestId("forecast-scenario-standard-cost").fill("3000.00");
  await page.getByTestId("forecast-scenario-purchase-days").fill("45");
  await page.getByTestId("forecast-scenario-submit").click();
  await expect(page.getByTestId("forecast-scenario-assumption")).toContainText('Assumption — "Your inputs, not from the contract"');
  await expect(page.getByTestId("forecast-scenario-combined-eo")).toHaveText("USD 9,460.00");
  await expect(page.getByTestId("forecast-scenario-standard-status")).toHaveText("Within the standard-materials purchase window");
  await expect(page.getByTestId("forecast-scenario-standard-window")).toHaveText("60 days");
  await expect(page.getByTestId("forecast-scenario-standard-value")).toHaveText("USD 3,000.00");
  await expect(page.getByTestId("forecast-scenario-standard-quote")).toContainText("Section 4.2");
  await saveVerifiedScreenshot("ct07-ac1-standard-materials-within-window.png");

  // CT-07-AC2: outside the purchase window — no dollar value, never "owes nothing"
  await page.getByTestId("forecast-scenario-purchase-days").fill("61");
  await page.getByTestId("forecast-scenario-submit").click();
  await expect(page.getByTestId("forecast-scenario-standard-status")).toHaveText("Outside the standard-materials purchase window");
  await expect(page.getByTestId("forecast-scenario-standard-value")).toHaveCount(0);
  await expect(page.getByTestId("forecast-scenario-standard-materials")).toContainText("not met");
  await expect(page.getByTestId("forecast-scenario-standard-materials")).not.toContainText("owes nothing");
  await saveVerifiedScreenshot("ct07-ac2-standard-materials-outside-window.png");

  // CT-05-AC4(f): inside Firm Period on base + Amendment No. 1
  await page.getByTestId("forecast-scenario-timing").selectOption("inside_firm_period");
  await page.getByTestId("forecast-scenario-submit").click();
  await expect(page.getByTestId("forecast-scenario-undetermined")).toContainText("Cannot be determined");
  await expect(page.getByTestId("forecast-scenario-undetermined")).toContainText("120-day");
  await expect(page.getByTestId("forecast-scenario-supported")).toHaveCount(0);
  await saveVerifiedScreenshot("ct05-ac4f-inside-firm-period-cannot-be-determined.png");

  // CT-05-AC5 / CT-07-AC5: changing an input clears the displayed result
  await page.getByTestId("forecast-scenario-timing").selectOption("outside_firm_period");
  await page.getByTestId("forecast-scenario-submit").click();
  await expect(page.getByTestId("forecast-scenario-result")).toBeVisible();
  await page.getByTestId("forecast-scenario-reduction").fill("2500");
  await expect(page.getByTestId("forecast-scenario-result")).toHaveCount(0);
  await page.getByTestId("forecast-scenario-reduction").fill("3000");
  await page.getByTestId("forecast-scenario-submit").click();
  await expect(page.getByTestId("forecast-scenario-result")).toBeVisible();
  await page.getByTestId("forecast-scenario-standard-cost").fill("2500.00");
  await expect(page.getByTestId("forecast-scenario-result")).toHaveCount(0);
  await saveVerifiedScreenshot("ct05-ac5-cleared-on-input-change.png");
});
