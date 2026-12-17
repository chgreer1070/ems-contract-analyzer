import { accessErrorResponse, requireMatterAccess } from "@/lib/access";
import { databaseConfigured } from "@/lib/db";
import {
  MatterReadingSnapshotError,
  MatterReadingSnapshots,
} from "@/lib/matterReadingSnapshots";
import { internalErrorResponse } from "@/lib/safeErrors";

const BODY_LIMIT = 262_144;

async function readBody(request: Request): Promise<unknown> {
  const reader = request.body?.getReader();
  if (!reader) throw new MatterReadingSnapshotError("JSON body required.", 400);
  const chunks: Uint8Array[] = [];
  let size = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > BODY_LIMIT) {
      await reader.cancel();
      throw new MatterReadingSnapshotError("Request exceeds 256 KiB.", 413);
    }
    chunks.push(value);
  }
  try {
    return JSON.parse(Buffer.concat(chunks).toString("utf8")) as unknown;
  } catch {
    throw new MatterReadingSnapshotError("Valid JSON required.", 400);
  }
}

export async function GET(request: Request, context: { params: Promise<{ id: string }> }) {
  try {
    if (!databaseConfigured()) {
      return Response.json({ ok: false, error: "Reading snapshots need the matter database." }, { status: 503 });
    }
    const { id } = await context.params;
    await requireMatterAccess(request, id, "VIEW");
    const snapshots = await MatterReadingSnapshots.listForMatter(id);
    return Response.json({
      ok: true,
      relianceRecord: false,
      approval: false,
      disclaimer: MatterReadingSnapshots.disclaimer(),
      snapshots: snapshots.map((row) => MatterReadingSnapshots.present(row)),
    });
  } catch (error) {
    const access = accessErrorResponse(error);
    if (access) return access;
    if (error instanceof MatterReadingSnapshotError) return Response.json({ ok: false, error: error.message }, { status: error.status });
    return internalErrorResponse(error, "The reading snapshots could not be loaded.");
  }
}

export async function POST(request: Request, context: { params: Promise<{ id: string }> }) {
  try {
    if (!databaseConfigured()) {
      return Response.json({ ok: false, error: "Reading snapshots need the matter database." }, { status: 503 });
    }
    const { id } = await context.params;
    const principal = await requireMatterAccess(request, id, "EDIT");
    const body = await readBody(request);
    const payload = MatterReadingSnapshots.assertPayload(body);
    const readingBindingToken = MatterReadingSnapshots.assertReadingBindingToken(body);
    MatterReadingSnapshots.assertReadingBinding(id, payload, readingBindingToken);
    const row = await MatterReadingSnapshots.insert(id, principal.userId, payload);
    return Response.json({
      ok: true,
      relianceRecord: false,
      approval: false,
      disclaimer: MatterReadingSnapshots.disclaimer(),
      snapshot: MatterReadingSnapshots.present(row),
    });
  } catch (error) {
    const access = accessErrorResponse(error);
    if (access) return access;
    if (error instanceof MatterReadingSnapshotError) return Response.json({ ok: false, error: error.message }, { status: error.status });
    return internalErrorResponse(error, "The reading snapshot could not be saved.");
  }
}
