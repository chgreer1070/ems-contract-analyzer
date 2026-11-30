import { accessErrorResponse, requireMatterAccess } from "@/lib/access";
import { databaseConfigured, query } from "@/lib/db";
import { deriveEoWaterfall, EO_CLAUSE_FAMILIES } from "@/lib/eoWaterfall";
import { internalErrorResponse } from "@/lib/safeErrors";

const FAMILIES = [...new Set(Object.values(EO_CLAUSE_FAMILIES).flat())];

// Read-only. Returns derived amounts, clause locators and review status only;
// no source excerpts, review notes or reviewer identities leave the server.
export async function GET(request: Request, context: { params: Promise<{ id: string }> }) {
  try {
    if (!databaseConfigured()) return Response.json({ ok: false, error: "The E&O waterfall requires DATABASE_URL." }, { status: 503 });
    const { id } = await context.params;
    const principal = await requireMatterAccess(request, id, false);
    if (principal.demo) return Response.json({ ok: false, error: "Persistent matter data is disabled in demo mode." }, { status: 503 });
    const [economics, terms, findings] = await Promise.all([
      query<any>(`select er.id,er.inputs,er.outputs,er.formula_version,er.review_status,er.created_at,
                         av.version_number,av.label version_label,av.status version_status,
                         (er.id=av.authoritative_economics_run_id) is_authoritative
                    from economics_runs er left join agreement_versions av on av.id=er.agreement_version_id
                   where er.matter_id=$1 order by er.created_at desc limit 20`, [id]),
      query<any>(`select t.clause_family,t.section_label,d.filename,dc.page_number,t.review_status
                    from contract_terms t join documents d on d.id=t.document_id
                    left join document_chunks dc on dc.id=t.chunk_id
                   where t.matter_id=$1 and t.clause_family=any($2::text[]) and t.review_status not in ('SUPERSEDED','REJECTED')
                   order by t.created_at`, [id, FAMILIES]),
      query<any>(`select clause_family,source_locator,issue,review_status from findings
                   where matter_id=$1 and clause_family=any($2::text[]) and review_status not in ('SUPERSEDED','REJECTED')
                   order by created_at desc`, [id, FAMILIES])
    ]);
    const waterfall = deriveEoWaterfall({ economicsRuns: economics.rows, terms: terms.rows, findings: findings.rows });
    return Response.json({ ok: true, waterfall });
  } catch (error) {
    const access = accessErrorResponse(error); if (access) return access;
    return internalErrorResponse(error, "The E&O waterfall could not be loaded.");
  }
}
