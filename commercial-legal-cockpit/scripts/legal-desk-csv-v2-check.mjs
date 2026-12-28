import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { build } from "esbuild";
import { readFileSync, writeFileSync, unlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { assertSchemaMigrationManifestMatchesRepository } from "./schema-migration-manifest.mjs";

const root = process.cwd();
const migrationName = "017_legal_desk_csv_v2_fields.sql";
const rollbackName = "017_legal_desk_csv_v2_fields_down.sql";

const manifest = await assertSchemaMigrationManifestMatchesRepository(root);
assert.equal(manifest.migrations.at(-1)?.filename, migrationName, "Legal Desk CSV v2 must be the latest contiguous migration receipt");

const migration = readFileSync(join(root, "db/migrations", migrationName), "utf8");
assert.doesNotMatch(migration, /^\s*(BEGIN|COMMIT)\b/im, "forward migration must not wrap its own transaction");
assert.match(migration, /add column if not exists signed_date date/i);
assert.match(migration, /obligation_id text/);
assert.match(migration, /contract_terms_v2_enums_check/);
assert.match(migration, /contract_terms_v2_priority_tags_check/);
assert.match(migration, /contract_terms_v2_deadline_check/);
assert.match(migration, /contract_terms_v2_csv_row_check/);
assert.match(migration, /idx_contract_terms_priority_tags/);
assert.match(migration, /idx_contract_terms_fixed_iso_date/);
assert.match(migration, /idx_contract_terms_deadline_anchor/);
assert.match(migration, /idx_contract_terms_domain/);
assert.match(migration, /uq_contract_terms_run_obligation_id/);

const rollback = readFileSync(join(root, "db/rollbacks", rollbackName), "utf8");
assert.match(rollback, /drop index if exists public\.uq_contract_terms_run_obligation_id/i);
assert.match(rollback, /drop index if exists public\.idx_contract_terms_domain/i);
assert.match(rollback, /drop index if exists public\.idx_contract_terms_deadline_anchor/i);
assert.match(rollback, /drop index if exists public\.idx_contract_terms_fixed_iso_date/i);
assert.match(rollback, /drop index if exists public\.idx_contract_terms_priority_tags/i);
assert.match(rollback, /drop constraint if exists contract_terms_v2_csv_row_check/i);
assert.match(rollback, /drop constraint if exists contract_terms_v2_deadline_check/i);
assert.match(rollback, /drop constraint if exists contract_terms_v2_priority_tags_check/i);
assert.match(rollback, /drop constraint if exists contract_terms_v2_enums_check/i);
assert.match(rollback, /drop column if exists obligation_id/i);
assert.match(rollback, /drop column if exists signed_date/i);
assert.doesNotMatch(rollback, /^\s*.*\bDROP\b.*\bCASCADE\b/im, "rollback must remain non-CASCADE");

const controls = JSON.parse(readFileSync(join(root, "lib/critical-database-controls.json"), "utf8"));
for (const name of [
  "signed_date","obligation_id","domain","priority_tags","owner_note","deadline_text","deadline_value",
  "deadline_unit","deadline_anchor","fixed_iso_date","consequence","operative","quote_check_status"
]) {
  assert.ok(controls.columns.some((row) => row.name === name), `critical controls must track column ${name}`);
}
for (const name of [
  "contract_terms_v2_enums_check","contract_terms_v2_priority_tags_check",
  "contract_terms_v2_deadline_check","contract_terms_v2_csv_row_check"
]) {
  assert.ok(controls.constraints.some((row) => row.name === name), `critical controls must track constraint ${name}`);
}
for (const name of [
  "idx_contract_terms_priority_tags","idx_contract_terms_fixed_iso_date","idx_contract_terms_deadline_anchor",
  "idx_contract_terms_domain","uq_contract_terms_run_obligation_id"
]) {
  assert.ok(controls.indexes.some((row) => row.name === name), `critical controls must track index ${name}`);
}

const result = await build({
  entryPoints: [join(root, "lib/termEngine.ts")],
  bundle: true,
  write: false,
  platform: "node",
  format: "cjs",
  alias: { "@": root },
  plugins: [{
    name: "stub-heavy",
    setup(buildApi) {
      buildApi.onResolve({ filter: /^(?:@\/lib\/analysisEngine|@\/lib\/docxEvidence|@\/lib\/engineVersions)$/ }, (args) => ({
        path: args.path,
        namespace: "stub"
      }));
      buildApi.onLoad({ filter: /.*/, namespace: "stub" }, (args) => {
        if (String(args.path).includes("engineVersions")) {
          return { contents: "module.exports = { TERM_PROMPT_VERSION: 'test', TERM_SCHEMA_VERSION: 'test' };", loader: "js" };
        }
        return { contents: "module.exports = { sourceContainsExcerpt: () => true, proposedTextContainsExcerpt: () => true, readDocxProjection: () => null };", loader: "js" };
      });
    }
  }]
});

const outfile = join(tmpdir(), `legal-desk-csv-v2-${process.pid}.cjs`);
writeFileSync(outfile, result.outputFiles[0].text);
const require = createRequire(import.meta.url);
let termEngine;
try {
  termEngine = require(outfile);
} finally {
  unlinkSync(outfile);
}

assert.equal(typeof termEngine.LEGAL_DESK_DOMAIN_TO_CLAUSE_FAMILY, "object");
assert.deepEqual(termEngine.LEGAL_DESK_DOMAIN_TO_CLAUSE_FAMILY, {
  pricing: "pricing_repricing",
  ncnr: "long_lead_ncnr",
  excess_and_obsolete: "excess_obsolete_inventory",
  notice: "other",
  definition: "other",
  survival: "other",
  precedence: "other",
  liability: "other",
  indemnity: "indemnity",
  warranty: "warranty",
  termination: "termination",
  forecast: "forecasting_demand",
  consignment: "consigned_inventory",
  general: "other"
});
assert.equal(Object.keys(termEngine.LEGAL_DESK_DOMAIN_TO_CLAUSE_FAMILY).length, 14);

const graph = readFileSync(join(root, "app/api/matters/[id]/graph/route.ts"), "utf8");
const workspace = readFileSync(join(root, "app/api/matters/[id]/workspace/route.ts"), "utf8");
const versions = readFileSync(join(root, "app/api/matters/[id]/versions/route.ts"), "utf8");

for (const source of [graph, workspace]) {
  for (const field of [
    "t.obligation_id","t.domain","t.priority_tags","t.owner_note","t.deadline_text","t.deadline_value",
    "t.deadline_unit","t.deadline_anchor","t.fixed_iso_date::text as fixed_iso_date","t.consequence",
    "t.operative","t.quote_check_status","av.signed_date::text as signed_date"
  ]) {
    assert.ok(source.includes(field), `read-path must project ${field}`);
  }
}
assert.ok(versions.includes("av.signed_date::text as signed_date"), "versions route must project signed_date");

console.log("Legal Desk CSV v2 checks passed: migration receipt, SQL structure, TypeScript domain map, and read-path projections.");
