import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { build } from "esbuild";
import { readFileSync, writeFileSync, unlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

process.env.BETTER_AUTH_SECRET ??= "matter-reading-snapshot-check-secret";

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
              withTransaction: async (fn) => fn({
                query: async (sql, params) => {
                  if (String(sql).includes("from documents")) {
                    const ids = params[1];
                    return {
                      rows: ids.map((id) => ({ id: String(id).toLowerCase(), server_sha256: "a".repeat(64) })),
                    };
                  }
                  if (String(sql).includes("canonical_jsonb_text")) {
                    return { rows: [{ hash: "c".repeat(64) }] };
                  }
                  if (String(sql).includes("insert into matter_reading_snapshots")) {
                    return {
                      rows: [{
                        id: "00000000-0000-4000-8000-000000000099",
                        matter_id: params[0],
                        analysis_id: params[1],
                        engine_version: params[2],
                        document_shas: JSON.parse(params[3]),
                        facts: JSON.parse(params[4]),
                        calendar: JSON.parse(params[5]),
                        exposure: JSON.parse(params[6]),
                        snapshot_hash: params[7],
                        reliance_record: false,
                        approval: false,
                        created_by: params[8],
                        created_at: params[9],
                      }],
                    };
                  }
                  return { rows: [] };
                },
              }),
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
let MatterReadingSnapshots;
let MatterReadingSnapshotError;
try {
  ({ MatterReadingSnapshots, MatterReadingSnapshotError } = require(outfile));
} finally {
  unlinkSync(outfile);
}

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

const relianceMessage = "Reading snapshots cannot be reliance records or approvals.";
assert.throws(
  () => MatterReadingSnapshots.assertPayload({ ...payload, relianceRecord: true }),
  (error) => error instanceof MatterReadingSnapshotError && error.message === relianceMessage,
);
assert.throws(
  () => MatterReadingSnapshots.assertPayload({ ...payload, approval: true }),
  (error) => error instanceof MatterReadingSnapshotError && error.message === relianceMessage,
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

const largeNumberPayload = {
  ...payload,
  facts: [{
    id: "fact-large",
    amount: 9_007_199_254_740_991,
    nested: { z: 1, a: "line\nbreak", "weird key": true },
    list: [null, true, false, 1e21],
  }],
  exposure: { domains: [{ domain: "pricing", score: 1e20, impacts: [{ amount: 123456789012345 }] }] },
};
const largeAccepted = MatterReadingSnapshots.assertPayload(largeNumberPayload);
assert.equal(largeAccepted.facts[0].amount, 9_007_199_254_740_991);
const largeBinding = { ...largeAccepted, matterId, createdBy, createdAt };
assert.match(MatterReadingSnapshots.snapshotHash(largeBinding), /^[0-9a-f]{64}$/);

const readingToken = MatterReadingSnapshots.signReadingBinding(matterId, accepted);
assert.match(readingToken, /^[0-9a-f]{64}$/);
MatterReadingSnapshots.assertReadingBinding(matterId, accepted, readingToken);
assert.equal(
  MatterReadingSnapshots.assertReadingBindingToken({ readingBindingToken: readingToken }),
  readingToken,
);
assert.throws(
  () => MatterReadingSnapshots.assertReadingBinding(matterId, accepted, "d".repeat(64)),
  (error) => error instanceof MatterReadingSnapshotError && /Reading binding does not match/i.test(error.message),
);
assert.throws(
  () => MatterReadingSnapshots.assertReadingBindingToken({}),
  (error) => error instanceof MatterReadingSnapshotError && /server-issued reading binding/i.test(error.message),
);
const forged = MatterReadingSnapshots.assertPayload({
  ...accepted,
  facts: [{ id: "forged", statement: "Invented operative term.", kind: "fact", operative: true, citations: [] }],
});
assert.throws(
  () => MatterReadingSnapshots.assertReadingBinding(matterId, forged, readingToken),
  (error) => error instanceof MatterReadingSnapshotError && /Reading binding does not match/i.test(error.message),
);
const forgedToken = MatterReadingSnapshots.signReadingBinding(matterId, forged);
assert.notEqual(forgedToken, readingToken);
assert.throws(
  () => MatterReadingSnapshots.assertReadingBinding(matterId, accepted, forgedToken),
  (error) => error instanceof MatterReadingSnapshotError && /Reading binding does not match/i.test(error.message),
);
assert.match(MatterReadingSnapshots.bindingSecret(), /./);
process.env.READING_SNAPSHOT_BINDING_SECRET = "dedicated-reading-snapshot-binding-secret";
process.env.BETTER_AUTH_SECRET = "short";
assert.equal(MatterReadingSnapshots.bindingSecret(), "dedicated-reading-snapshot-binding-secret");
process.env.READING_SNAPSHOT_BINDING_SECRET = "too-short";
process.env.BETTER_AUTH_SECRET = "matter-reading-snapshot-check-secret";
assert.throws(
  () => MatterReadingSnapshots.bindingSecret(),
  (error) =>
    error instanceof MatterReadingSnapshotError
    && error.status === 503
    && /READING_SNAPSHOT_BINDING_SECRET must be at least 16 characters/i.test(error.message),
);
delete process.env.READING_SNAPSHOT_BINDING_SECRET;
process.env.BETTER_AUTH_SECRET = "matter-reading-snapshot-check-secret";

const inserted = await MatterReadingSnapshots.insert(matterId, createdBy, accepted, createdAt);
assert.equal(inserted.snapshot_hash, "c".repeat(64));
assert.equal(inserted.reliance_record, false);
assert.equal(inserted.approval, false);

function handlerSource(routeSource, name) {
  const match = routeSource.match(new RegExp(`export async function ${name}\\([\\s\\S]*?\\n\\}`));
  assert.ok(match, `${name} handler must exist`);
  return match[0];
}

const routeSource = readFileSync(join(root, "app/api/matters/[id]/reading/snapshots/route.ts"), "utf8");
const getHandler = handlerSource(routeSource, "GET");
const postHandler = handlerSource(routeSource, "POST");
assert.match(routeSource, /const BODY_LIMIT = 786_432;/);
assert.match(routeSource, /Request body could not be read/);
assert.match(getHandler, /requireMatterAccess\(request,\s*id,\s*"VIEW"\)/);
assert.match(postHandler, /requireMatterAccess\(request,\s*id,\s*"EDIT"\)/);
assert.match(postHandler, /assertReadingBinding\(/);
assert.match(postHandler, /assertReadingBindingToken\(/);
assert.doesNotMatch(postHandler, /requireMatterAccess\(request,\s*id,\s*"VIEW"\)/);
assert.doesNotMatch(getHandler, /requireMatterAccess\(request,\s*id,\s*"EDIT"\)/);
assert.match(
  getHandler,
  /await requireMatterAccess\(request,\s*id,\s*"VIEW"\);\s*if\s*\(!databaseConfigured\(\)\)/,
);
assert.match(
  postHandler,
  /await requireMatterAccess\(request,\s*id,\s*"EDIT"\);\s*if\s*\(!databaseConfigured\(\)\)/,
);

const readingRoute = readFileSync(join(root, "app/api/matters/[id]/reading/route.ts"), "utf8");
assert.match(readingRoute, /signReadingBinding\(/);
assert.match(readingRoute, /readingBindingToken/);
assert.match(readingRoute, /citations:\s*projectReadingCitations\(impact\.citations,\s*reading\.documents\)/);
assert.match(readingRoute, /exposure,\s*\n\s*\}\);/);
assert.match(readingRoute, /impacts:\s*exposure\.domains\.flatMap/);

const uiSource = readFileSync(join(root, "components/MatterDocumentReading.tsx"), "utf8");
assert.match(uiSource, /readingGenerationRef/);
assert.match(uiSource, /activeReadingAnalysisIdRef/);
assert.match(uiSource, /generation !== readingGenerationRef\.current/);
assert.match(uiSource, /activeReadingAnalysisIdRef\.current !== analysisId/);
assert.match(uiSource, /finally \{\s*setSaveBusy\(false\);\s*\}/);
assert.match(uiSource, /reading-snapshot-list-error/);
assert.match(uiSource, /readingBindingToken:\s*reading\.readingBindingToken/);

const playwrightConfig = readFileSync(join(root, "playwright.config.ts"), "utf8");
assert.match(playwrightConfig, /reuseExistingServer:\s*false/);
assert.doesNotMatch(playwrightConfig, /PW_REUSE_SERVER/);

const schemaCheck = readFileSync(join(root, "scripts/schema-check.mjs"), "utf8");
assert.match(schemaCheck, /matter_reading_snapshots\[\\s\\S\]\*\?reliance_record/);
assert.match(schemaCheck, /enforce_matter_reading_snapshots_append_only/);

function activeSql(sql) {
  return sql
    .replace(/\r\n/g, "\n")
    .replace(/\r/g, "\n")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .split("\n")
    .map((line) => line.replace(/--.*$/, ""))
    .join("\n");
}

assert.equal(activeSql("-- keep me\r\nselect 1;\r\n"), "\nselect 1;\n");
assert.doesNotMatch(activeSql("-- encode(digest(x))\r\n"), /digest\(/);

const migration = readFileSync(join(root, "db/migrations/016_matter_reading_snapshots.sql"), "utf8");
const migrationActive = activeSql(migration);
assert.match(migrationActive, /encode\(\s*digest\(/);
assert.doesNotMatch(migrationActive, /public\.digest\(/);
assert.match(migrationActive, /search_path\s*=\s*pg_catalog,\s*public,\s*extensions,\s*pg_temp/);
assert.match(migrationActive, /'matterId',\s*lower\(new\.matter_id::text\)/);
assert.match(migrationActive, /'createdBy',\s*new\.created_by/);
assert.match(migrationActive, /'createdAt',\s*created_at_text/);
assert.match(migrationActive, /exists\s*\(\s*select\s+1\s+from\s+public\.matters/);
assert.match(migrationActive, /for each row execute function enforce_matter_reading_snapshot_binding\(/);
assert.match(migrationActive, /before truncate on matter_reading_snapshots/);
assert.match(migrationActive, /prevent_matter_reading_snapshots_truncate\(/);
assert.match(migrationActive, /on delete cascade/);

console.log("PASS matter reading snapshot hash binding, provenance, and non-reliance guards");
