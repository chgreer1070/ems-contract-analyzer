import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { build } from "esbuild";
import { readFileSync, writeFileSync, unlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const root = process.cwd();
const result = await build({
  entryPoints: [join(root, "lib/matterReadingSnapshots.ts")],
  bundle: true,
  write: false,
  platform: "node",
  format: "cjs",
  alias: { "@": root },
  plugins: [
    {
      name: "stub-db",
      setup(buildApi) {
        buildApi.onResolve({ filter: /^(?:@\/lib\/db|\.\/db)$/ }, () => ({ path: "db-stub", namespace: "stub" }));
        buildApi.onLoad({ filter: /.*/, namespace: "stub" }, () => ({
          contents: `
            module.exports = {
              query: async (sql, params) => {
                if (String(sql).includes("from documents")) {
                  const ids = params[1];
                  return {
                    rows: ids.map((id) => ({ id: String(id).toLowerCase(), server_sha256: "a".repeat(64) })),
                  };
                }
                return { rows: [] };
              },
              databaseConfigured: () => true,
            };
          `,
          loader: "js",
        }));
      },
    },
  ],
});

const outfile = join(tmpdir(), `matter-reading-snapshots-${process.pid}.cjs`);
writeFileSync(outfile, result.outputFiles[0].text);
const require = createRequire(import.meta.url);
const { MatterReadingSnapshots, MatterReadingSnapshotError } = require(outfile);
unlinkSync(outfile);

const payload = {
  analysisId: "analysis-synthetic-1",
  engineVersion: "contracttwin-test-1",
  documentShas: [
    {
      documentId: "00000000-0000-4000-8000-0000000000a1",
      serverSha256: "a".repeat(64),
    },
  ],
  facts: [{ id: "fact-1", statement: "Payment is thirty days.", kind: "fact", operative: true, citations: [] }],
  calendar: [{ id: "cal-1", description: "Notice anniversary", date: "2025-11-16", kind: "fact", operative: true, citations: [] }],
  exposure: { domains: [{ domain: "pricing", impacts: [] }] },
};

const matterId = "00000000-0000-4000-8000-000000000010";
const createdBy = "lawyer-1";
const createdAt = "2025-11-16T12:00:00.000Z";
const binding = { ...payload, matterId, createdBy, createdAt };
const hash = MatterReadingSnapshots.snapshotHash(binding);
assert.match(hash, /^[0-9a-f]{64}$/);
assert.equal(MatterReadingSnapshots.snapshotHash(binding), hash);
assert.match(MatterReadingSnapshots.disclaimer(), /not an approval/i);
assert.match(MatterReadingSnapshots.disclaimer(), /not legal-reliance/i);

const accepted = MatterReadingSnapshots.assertPayload({ ...payload, relianceRecord: false, approval: false });
assert.equal(accepted.analysisId, payload.analysisId);
assert.equal(accepted.documentShas[0].serverSha256, "a".repeat(64));
assert.equal(accepted.documentShas[0].documentId, payload.documentShas[0].documentId);

assert.throws(
  () => MatterReadingSnapshots.assertPayload({
    ...payload,
    documentShas: [
      { documentId: "00000000-0000-4000-8000-0000000000A1", serverSha256: "a".repeat(64) },
      { documentId: "00000000-0000-4000-8000-0000000000a1", serverSha256: "b".repeat(64) },
    ],
  }),
  (error) => error instanceof MatterReadingSnapshotError && /must not repeat a document/i.test(error.message),
);

assert.throws(
  () => MatterReadingSnapshots.assertPayload({ ...payload, relianceRecord: true }),
  (error) => error instanceof MatterReadingSnapshotError && /cannot be reliance/i.test(error.message),
);
assert.throws(
  () => MatterReadingSnapshots.assertPayload({ ...payload, approval: true }),
  (error) => error instanceof MatterReadingSnapshotError && /cannot be reliance|approvals/i.test(error.message),
);
assert.throws(
  () => MatterReadingSnapshots.assertPayload({ ...payload, documentShas: [] }),
  (error) => error instanceof MatterReadingSnapshotError && /documentShas/i.test(error.message),
);

await MatterReadingSnapshots.assertDocumentsBelongToMatter(matterId, accepted.documentShas);
await assert.rejects(
  () => MatterReadingSnapshots.assertDocumentsBelongToMatter(matterId, [
    { documentId: "00000000-0000-4000-8000-0000000000a1", serverSha256: "b".repeat(64) },
  ]),
  (error) => error instanceof MatterReadingSnapshotError && /does not match the verified matter source/i.test(error.message),
);

const material = MatterReadingSnapshots.boundMaterial(binding);
assert.equal(material.relianceRecord, false);
assert.equal(material.approval, false);
assert.equal(material.matterId, matterId);
assert.equal(material.createdBy, createdBy);
assert.equal(material.createdAt, createdAt);

const routeSource = readFileSync(join(root, "app/api/matters/[id]/reading/snapshots/route.ts"), "utf8");
assert.match(routeSource, /export async function POST[\s\S]*requireMatterAccess\(request,\s*id,\s*"EDIT"\)/);
assert.match(routeSource, /assertDocumentsBelongToMatter/);
assert.doesNotMatch(routeSource, /export async function POST[\s\S]*requireMatterAccess\(request,\s*id,\s*"VIEW"\)/);

const playwrightConfig = readFileSync(join(root, "playwright.config.ts"), "utf8");
assert.match(playwrightConfig, /reuseExistingServer:\s*false/);
assert.doesNotMatch(playwrightConfig, /PW_REUSE_SERVER/);

const schemaCheck = readFileSync(join(root, "scripts/schema-check.mjs"), "utf8");
assert.match(schemaCheck, /matter_reading_snapshots\[\\s\\S\]\*\?reliance_record/);
assert.match(schemaCheck, /enforce_matter_reading_snapshots_append_only/);

const migration = readFileSync(join(root, "db/migrations/016_matter_reading_snapshots.sql"), "utf8");
assert.match(migration, /public\.digest\(/);
assert.match(migration, /search_path = pg_catalog, public, extensions, pg_temp/);
assert.match(migration, /'matterId', lower\(new\.matter_id::text\)/);
assert.match(migration, /'createdBy', new\.created_by/);
assert.match(migration, /'createdAt', created_at_text/);
assert.match(migration, /exists \(select 1 from public\.matters/);

console.log("PASS matter reading snapshot hash binding, provenance, and non-reliance guards");
