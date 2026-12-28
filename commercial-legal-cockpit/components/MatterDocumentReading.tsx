"use client";

import { useEffect, useRef, useState } from "react";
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
  citations: Array<{ quote: string; originalFilename: string; section: string | null; sourceDocumentId: string | null }>;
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
  const [busyTarget, setBusyTarget] = useState<"reading" | "deadlines" | "typed-quarter-end" | null>(null);
  const [reading, setReading] = useState<ReadingResponse | null>(null);
  const [snapshots, setSnapshots] = useState<SavedReadingSnapshot[]>([]);
  const [snapshotsError, setSnapshotsError] = useState<string | null>(null);
  const [saveBusy, setSaveBusy] = useState(false);
  const [saveNote, setSaveNote] = useState<string | null>(null);
  const [deadlinesReading, setDeadlinesReading] = useState<DeadlinesResponse | null>(null);
  const [typedQuarterEnd, setTypedQuarterEnd] = useState("");
  const [typedQuarterEndError, setTypedQuarterEndError] = useState<string | null>(null);
  const readingGenerationRef = useRef(0);
  const activeReadingAnalysisIdRef = useRef<string | null>(null);
  const busy = busyTarget !== null;

  function clearTypedQuarterEnd() {
    setTypedQuarterEnd("");
    setTypedQuarterEndError(null);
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
