import { createHmac, timingSafeEqual } from "node:crypto";
import { query, withTransaction } from "@/lib/db";
import { canonicalStateHash, canonicalStateJson } from "@/lib/stateHash";
import type { PoolClient } from "pg";

export type MatterReadingDocumentSha = {
  documentId: string;
  serverSha256: string;
};

export type MatterReadingSnapshotPayload = {
  analysisId: string;
  engineVersion: string;
  documentShas: MatterReadingDocumentSha[];
  facts: unknown[];
  calendar: unknown[];
  exposure: Record<string, unknown>;
};

export type MatterReadingSnapshotBinding = MatterReadingSnapshotPayload & {
  matterId: string;
  createdBy: string;
  createdAt: string;
};

export type MatterReadingSnapshotRow = {
  id: string;
  matter_id: string;
  analysis_id: string;
  engine_version: string;
  document_shas: MatterReadingDocumentSha[];
  facts: unknown[];
  calendar: unknown[];
  exposure: Record<string, unknown>;
  snapshot_hash: string;
  reliance_record: boolean;
  approval: boolean;
  created_by: string;
  created_at: string;
};

const UUID_PATTERN = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const SHA_PATTERN = /^[0-9a-f]{64}$/i;
const CREATED_AT_PATTERN = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/;
const MAX_FACTS = 500;
const MAX_CALENDAR = 500;
const MAX_EXPOSURE_CHARS = 200_000;
const MAX_FACTS_CHARS = 200_000;
const MAX_CALENDAR_CHARS = 200_000;

export class MatterReadingSnapshotError extends Error {
  constructor(message: string, public status: number) {
    super(message);
    this.name = "MatterReadingSnapshotError";
  }
}

/**
 * Append-only non-reliance reading snapshots bound to document SHAs and analysis ids.
 * Not on the legal-reliance path. Never an approval.
 */
export class MatterReadingSnapshots {
  static disclaimer(): string {
    return "Saved reading snapshot — not an approval, not a decision, and not legal-reliance evidence.";
  }

  static utcCreatedAt(date = new Date()): string {
    return date.toISOString();
  }

  static bindingSecret(): string {
    const dedicated = process.env.READING_SNAPSHOT_BINDING_SECRET;
    if (dedicated !== undefined) {
      if (dedicated.length < 16) {
        throw new MatterReadingSnapshotError(
          "READING_SNAPSHOT_BINDING_SECRET must be at least 16 characters.",
          503,
        );
      }
      return dedicated;
    }
    const fallback = process.env.BETTER_AUTH_SECRET;
    if (fallback && fallback.length >= 16) return fallback;
    throw new MatterReadingSnapshotError("Reading snapshot binding is not configured.", 503);
  }

  static readingBindingMaterial(matterId: string, payload: MatterReadingSnapshotPayload) {
    return {
      analysisId: payload.analysisId,
      calendar: payload.calendar,
      documentShas: payload.documentShas,
      engineVersion: payload.engineVersion,
      exposure: payload.exposure,
      facts: payload.facts,
      matterId: matterId.toLowerCase(),
    };
  }

  static signReadingBinding(matterId: string, payload: MatterReadingSnapshotPayload): string {
    const body = canonicalStateJson(MatterReadingSnapshots.readingBindingMaterial(matterId, payload));
    return createHmac("sha256", MatterReadingSnapshots.bindingSecret()).update(body, "utf8").digest("hex");
  }

  static assertReadingBindingToken(body: unknown): string {
    if (!body || typeof body !== "object" || Array.isArray(body)) {
      throw new MatterReadingSnapshotError("A server-issued reading binding is required to save a snapshot.", 400);
    }
    const token = (body as Record<string, unknown>).readingBindingToken;
    if (typeof token !== "string" || !SHA_PATTERN.test(token)) {
      throw new MatterReadingSnapshotError("A server-issued reading binding is required to save a snapshot.", 400);
    }
    return token.toLowerCase();
  }

  static assertReadingBinding(matterId: string, payload: MatterReadingSnapshotPayload, token: string): void {
    const expected = MatterReadingSnapshots.signReadingBinding(matterId, payload);
    const left = Buffer.from(expected, "utf8");
    const right = Buffer.from(token.toLowerCase(), "utf8");
    if (left.length !== right.length || !timingSafeEqual(left, right)) {
      throw new MatterReadingSnapshotError("Reading binding does not match this snapshot payload.", 409);
    }
  }

  static boundMaterial(binding: MatterReadingSnapshotBinding) {
    return {
      analysisId: binding.analysisId,
      approval: false as const,
      calendar: binding.calendar,
      createdAt: binding.createdAt,
      createdBy: binding.createdBy,
      documentShas: binding.documentShas,
      engineVersion: binding.engineVersion,
      exposure: binding.exposure,
      facts: binding.facts,
      matterId: binding.matterId.toLowerCase(),
      relianceRecord: false as const,
    };
  }

  /**
   * Client-side preview hash only. Inserts always compute the authoritative hash in Postgres
   * with the same digest(canonical_jsonb_text(...)) expression as the binding trigger.
   */
  static snapshotHash(binding: MatterReadingSnapshotBinding): string {
    return canonicalStateHash(MatterReadingSnapshots.boundMaterial(binding));
  }

  static assertPayload(body: unknown): MatterReadingSnapshotPayload {
    if (!body || typeof body !== "object" || Array.isArray(body)) {
      throw new MatterReadingSnapshotError("JSON object required.", 400);
    }
    const record = body as Record<string, unknown>;
    if (typeof record.analysisId !== "string" || !record.analysisId.trim() || record.analysisId.length > 200) {
      throw new MatterReadingSnapshotError("analysisId is required.", 400);
    }
    if (typeof record.engineVersion !== "string" || !record.engineVersion.trim() || record.engineVersion.length > 100) {
      throw new MatterReadingSnapshotError("engineVersion is required.", 400);
    }
    if (!Array.isArray(record.documentShas) || record.documentShas.length < 1 || record.documentShas.length > 12) {
      throw new MatterReadingSnapshotError("documentShas must list 1 to 12 documents.", 400);
    }
    const documentShas: MatterReadingDocumentSha[] = record.documentShas.map((entry) => {
      if (!entry || typeof entry !== "object" || Array.isArray(entry)) {
        throw new MatterReadingSnapshotError("Each document SHA entry must be an object.", 400);
      }
      const row = entry as { documentId?: unknown; serverSha256?: unknown };
      if (typeof row.documentId !== "string" || !UUID_PATTERN.test(row.documentId)) {
        throw new MatterReadingSnapshotError("Each documentId must be a UUID.", 400);
      }
      if (typeof row.serverSha256 !== "string" || !SHA_PATTERN.test(row.serverSha256)) {
        throw new MatterReadingSnapshotError("Each serverSha256 must be a 64-character hex digest.", 400);
      }
      return { documentId: row.documentId.toLowerCase(), serverSha256: row.serverSha256.toLowerCase() };
    });
    if (new Set(documentShas.map((row) => row.documentId)).size !== documentShas.length) {
      throw new MatterReadingSnapshotError("documentShas must not repeat a document.", 400);
    }
    if (!Array.isArray(record.facts)) throw new MatterReadingSnapshotError("facts must be an array.", 400);
    if (!Array.isArray(record.calendar)) throw new MatterReadingSnapshotError("calendar must be an array.", 400);
    if (!record.exposure || typeof record.exposure !== "object" || Array.isArray(record.exposure)) {
      throw new MatterReadingSnapshotError("exposure must be an object.", 400);
    }
    if (record.facts.length > MAX_FACTS) throw new MatterReadingSnapshotError("facts exceeds the allowed size.", 400);
    if (record.calendar.length > MAX_CALENDAR) throw new MatterReadingSnapshotError("calendar exceeds the allowed size.", 400);
    if (JSON.stringify(record.facts).length > MAX_FACTS_CHARS) {
      throw new MatterReadingSnapshotError("facts exceeds the allowed size.", 400);
    }
    if (JSON.stringify(record.calendar).length > MAX_CALENDAR_CHARS) {
      throw new MatterReadingSnapshotError("calendar exceeds the allowed size.", 400);
    }
    if (JSON.stringify(record.exposure).length > MAX_EXPOSURE_CHARS) {
      throw new MatterReadingSnapshotError("exposure exceeds the allowed size.", 400);
    }
    if (record.relianceRecord === true || record.approval === true) {
      throw new MatterReadingSnapshotError("Reading snapshots cannot be reliance records or approvals.", 400);
    }
    return {
      analysisId: record.analysisId.trim(),
      engineVersion: record.engineVersion.trim(),
      documentShas,
      facts: record.facts,
      calendar: record.calendar,
      exposure: record.exposure as Record<string, unknown>,
    };
  }

  /**
   * Bind snapshot document SHAs to verified matter sources so callers cannot invent provenance.
   * Insert uses a transactional FOR SHARE check instead of this helper.
   */
  static async assertDocumentsBelongToMatter(matterId: string, documentShas: MatterReadingDocumentSha[]): Promise<void> {
    if (!UUID_PATTERN.test(matterId)) {
      throw new MatterReadingSnapshotError("Matter not found.", 404);
    }
    const ids = documentShas.map((row) => row.documentId);
    const result = await query<{ id: string; server_sha256: string }>(
      `select id::text as id, lower(server_sha256) as server_sha256
         from documents
        where matter_id = $1
          and id = any($2::uuid[])
          and deletion_status = 'ACTIVE'
          and integrity_status = 'SERVER_VERIFIED'`,
      [matterId, ids],
    );
    MatterReadingSnapshots.assertDocumentRowsMatch(documentShas, result.rows);
  }

  private static assertDocumentRowsMatch(
    documentShas: MatterReadingDocumentSha[],
    rows: Array<{ id: string; server_sha256: string }>,
  ): void {
    if (rows.length !== documentShas.length) {
      throw new MatterReadingSnapshotError("Every document must be a verified source on this matter.", 400);
    }
    const byId = new Map(rows.map((row) => [row.id.toLowerCase(), row.server_sha256]));
    for (const entry of documentShas) {
      const expected = byId.get(entry.documentId);
      if (!expected || expected !== entry.serverSha256) {
        throw new MatterReadingSnapshotError("Document hash does not match the verified matter source.", 409);
      }
    }
  }

  /**
   * Insert under one transaction: lock verified sources FOR SHARE, compute the Postgres
   * canonical hash, then insert so a concurrent delete/unverify cannot race past the check.
   */
  static async insert(
    matterId: string,
    createdBy: string,
    payload: MatterReadingSnapshotPayload,
    createdAt = MatterReadingSnapshots.utcCreatedAt(),
  ): Promise<MatterReadingSnapshotRow> {
    if (!UUID_PATTERN.test(matterId)) {
      throw new MatterReadingSnapshotError("Matter not found.", 404);
    }
    if (!CREATED_AT_PATTERN.test(createdAt)) {
      throw new MatterReadingSnapshotError("createdAt must be a UTC ISO-8601 timestamp with milliseconds.", 400);
    }
    return withTransaction(async (client: PoolClient) => {
      const ids = payload.documentShas.map((row) => row.documentId);
      const docs = await client.query<{ id: string; server_sha256: string }>(
        `select id::text as id, lower(server_sha256) as server_sha256
           from documents
          where matter_id = $1
            and id = any($2::uuid[])
            and deletion_status = 'ACTIVE'
            and integrity_status = 'SERVER_VERIFIED'
          for share`,
        [matterId, ids],
      );
      MatterReadingSnapshots.assertDocumentRowsMatch(payload.documentShas, docs.rows);
      const binding: MatterReadingSnapshotBinding = {
        ...payload,
        matterId: matterId.toLowerCase(),
        createdBy,
        createdAt,
      };
      const bound = MatterReadingSnapshots.boundMaterial(binding);
      const hashResult = await client.query<{ hash: string }>(
        `select encode(digest(convert_to(canonical_jsonb_text($1::jsonb), 'UTF8'), 'sha256'), 'hex') as hash`,
        [JSON.stringify(bound)],
      );
      const snapshotHash = hashResult.rows[0]?.hash;
      if (!snapshotHash || !SHA_PATTERN.test(snapshotHash)) {
        throw new MatterReadingSnapshotError("The reading snapshot hash could not be computed.", 500);
      }
      const result = await client.query<MatterReadingSnapshotRow>(
        `insert into matter_reading_snapshots (
            matter_id, analysis_id, engine_version, document_shas, facts, calendar, exposure,
            snapshot_hash, reliance_record, approval, created_by, created_at
          ) values (
            $1, $2, $3, $4::jsonb, $5::jsonb, $6::jsonb, $7::jsonb,
            $8, false, false, $9, $10::timestamptz
          )
          returning id, matter_id, analysis_id, engine_version, document_shas, facts, calendar, exposure,
                    snapshot_hash, reliance_record, approval, created_by, created_at`,
        [
          matterId,
          payload.analysisId,
          payload.engineVersion,
          JSON.stringify(payload.documentShas),
          JSON.stringify(payload.facts),
          JSON.stringify(payload.calendar),
          JSON.stringify(payload.exposure),
          snapshotHash,
          createdBy,
          createdAt,
        ],
      );
      const row = result.rows[0];
      if (!row) throw new MatterReadingSnapshotError("The reading snapshot could not be saved.", 500);
      return row;
    });
  }

  static async listForMatter(matterId: string): Promise<MatterReadingSnapshotRow[]> {
    const result = await query<MatterReadingSnapshotRow>(
      `select id, matter_id, analysis_id, engine_version, document_shas,
              '[]'::jsonb as facts, '[]'::jsonb as calendar, '{}'::jsonb as exposure,
              snapshot_hash, reliance_record, approval, created_by, created_at
         from matter_reading_snapshots
        where matter_id = $1
        order by created_at desc, id desc
        limit 50`,
      [matterId],
    );
    return result.rows;
  }

  static present(row: MatterReadingSnapshotRow) {
    return {
      id: row.id,
      matterId: row.matter_id,
      analysisId: row.analysis_id,
      engineVersion: row.engine_version,
      documentShas: row.document_shas,
      snapshotHash: row.snapshot_hash,
      relianceRecord: false as const,
      approval: false as const,
      createdBy: row.created_by,
      createdAt: row.created_at,
      disclaimer: MatterReadingSnapshots.disclaimer(),
    };
  }
}
