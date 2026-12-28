-- Migration: 017_legal_desk_csv_v2_fields.sql
-- Requires migrations 001 through 016.
-- No BEGIN/COMMIT: commercial-legal-cockpit/scripts/migrate.mjs runs migrations in one transaction.
-- For a manual local test, use psql --single-transaction -v ON_ERROR_STOP=1.
-- Additive only. Existing rows are not updated.

alter table public.agreement_versions
  add column if not exists signed_date date;

alter table public.contract_terms
  add column if not exists obligation_id text,
  add column if not exists domain text,
  add column if not exists priority_tags text[] not null default '{}'::text[],
  add column if not exists owner_note text,
  add column if not exists deadline_text text,
  add column if not exists deadline_value integer,
  add column if not exists deadline_unit text,
  add column if not exists deadline_anchor text,
  add column if not exists fixed_iso_date date,
  add column if not exists consequence text,
  add column if not exists operative boolean,
  add column if not exists quote_check_status text;

alter table public.contract_terms drop constraint if exists contract_terms_v2_enums_check;
alter table public.contract_terms add constraint contract_terms_v2_enums_check check (
  (domain is null or domain in ('pricing','ncnr','excess_and_obsolete','notice','definition','survival','precedence','liability','indemnity','warranty','termination','forecast','consignment','general'))
  and (deadline_unit is null or deadline_unit in ('hours','days','business_days','working_days','weeks','months','years','none'))
  and (deadline_anchor is null or deadline_anchor in ('signed_date','trigger_event','calendar_date','none'))
  and (quote_check_status is null or quote_check_status in ('verified_exact','verified_normalized','not_checked','failed'))
  and (deadline_value is null or deadline_value between 0 and 999999)
);

alter table public.contract_terms drop constraint if exists contract_terms_v2_priority_tags_check;
alter table public.contract_terms add constraint contract_terms_v2_priority_tags_check check (
  priority_tags <@ array['pricing','ncnr','e_and_o','notice_deadline']::text[]
  and array_position(priority_tags, null::text) is null
  and (array_ndims(priority_tags) is null or array_ndims(priority_tags) = 1)
  and cardinality(priority_tags) =
      (case when 'pricing' = any(priority_tags) then 1 else 0 end)
    + (case when 'ncnr' = any(priority_tags) then 1 else 0 end)
    + (case when 'e_and_o' = any(priority_tags) then 1 else 0 end)
    + (case when 'notice_deadline' = any(priority_tags) then 1 else 0 end)
);

alter table public.contract_terms drop constraint if exists contract_terms_v2_deadline_check;
alter table public.contract_terms add constraint contract_terms_v2_deadline_check check (
  (deadline_unit is null and deadline_value is null and deadline_anchor is null and fixed_iso_date is null)
  or (
    deadline_unit is not null and deadline_anchor is not null
    and ((deadline_unit = 'none' and deadline_value is null) or (deadline_unit <> 'none' and deadline_value is not null))
    and (deadline_anchor <> 'none' or deadline_unit = 'none')
    and (deadline_anchor not in ('trigger_event','none') or fixed_iso_date is null)
    and (deadline_anchor <> 'calendar_date' or fixed_iso_date is not null)
  )
);

alter table public.contract_terms drop constraint if exists contract_terms_v2_csv_row_check;
alter table public.contract_terms add constraint contract_terms_v2_csv_row_check check (
  (
    obligation_id is null and domain is null and owner_note is null and deadline_text is null
    and deadline_value is null and deadline_unit is null and deadline_anchor is null
    and fixed_iso_date is null and consequence is null and operative is null
    and quote_check_status is null and cardinality(priority_tags) = 0
  )
  or (
    obligation_id is not null and length(btrim(obligation_id)) > 0
    and domain is not null
    and deadline_text is not null and length(btrim(deadline_text)) > 0
    and deadline_unit is not null and deadline_anchor is not null
    and operative is not null and quote_check_status is not null
    and party is not null and party in ('Flex','Customer','Mutual','Third Party','TBD')
  )
);

create index if not exists idx_contract_terms_priority_tags
  on public.contract_terms using gin (priority_tags);
create index if not exists idx_contract_terms_fixed_iso_date
  on public.contract_terms (fixed_iso_date)
  where fixed_iso_date is not null;
create index if not exists idx_contract_terms_deadline_anchor
  on public.contract_terms (deadline_anchor, fixed_iso_date);
create index if not exists idx_contract_terms_domain
  on public.contract_terms (matter_id, domain);
create unique index if not exists uq_contract_terms_run_obligation_id
  on public.contract_terms (analysis_run_id, obligation_id)
  where obligation_id is not null;
