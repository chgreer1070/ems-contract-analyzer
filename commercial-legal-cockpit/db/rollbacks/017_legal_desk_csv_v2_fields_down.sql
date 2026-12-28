-- Rollback: 017_legal_desk_csv_v2_fields_down.sql
-- Non-CASCADE. Drops only objects introduced by 017_legal_desk_csv_v2_fields.sql.
-- Keep outside db/migrations/ (forward migrations only).
-- For a manual local test, use psql --single-transaction -v ON_ERROR_STOP=1.

drop index if exists public.uq_contract_terms_run_obligation_id;
drop index if exists public.idx_contract_terms_domain;
drop index if exists public.idx_contract_terms_deadline_anchor;
drop index if exists public.idx_contract_terms_fixed_iso_date;
drop index if exists public.idx_contract_terms_priority_tags;

alter table public.contract_terms drop constraint if exists contract_terms_v2_csv_row_check;
alter table public.contract_terms drop constraint if exists contract_terms_v2_deadline_check;
alter table public.contract_terms drop constraint if exists contract_terms_v2_priority_tags_check;
alter table public.contract_terms drop constraint if exists contract_terms_v2_enums_check;

alter table public.contract_terms
  drop column if exists quote_check_status,
  drop column if exists operative,
  drop column if exists consequence,
  drop column if exists fixed_iso_date,
  drop column if exists deadline_anchor,
  drop column if exists deadline_unit,
  drop column if exists deadline_value,
  drop column if exists deadline_text,
  drop column if exists owner_note,
  drop column if exists priority_tags,
  drop column if exists domain,
  drop column if exists obligation_id;

alter table public.agreement_versions
  drop column if exists signed_date;
