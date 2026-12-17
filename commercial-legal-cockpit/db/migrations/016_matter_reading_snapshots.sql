-- Append-only, hash-bound non-reliance snapshots of ContractTwin matter readings.
-- These rows are never approvals and are never legal-reliance evidence.

create table if not exists matter_reading_snapshots (
  id uuid primary key default gen_random_uuid(),
  matter_id uuid not null references matters(id) on delete cascade,
  analysis_id text not null check (char_length(analysis_id) between 1 and 200),
  engine_version text not null check (char_length(engine_version) between 1 and 100),
  document_shas jsonb not null,
  facts jsonb not null,
  calendar jsonb not null,
  exposure jsonb not null,
  snapshot_hash text not null check (snapshot_hash ~ '^[0-9a-f]{64}$'),
  reliance_record boolean not null default false check (reliance_record = false),
  approval boolean not null default false check (approval = false),
  created_by text not null check (char_length(created_by) between 1 and 200),
  created_at timestamptz not null
);

create index if not exists idx_matter_reading_snapshots_matter_created
  on matter_reading_snapshots(matter_id, created_at desc, id desc);

create or replace function enforce_matter_reading_snapshot_binding() returns trigger as $$
declare
  bound jsonb;
  expected_hash text;
  created_at_text text;
begin
  if tg_op <> 'INSERT' then
    raise exception 'matter_reading_snapshots is append-only';
  end if;
  if new.reliance_record is distinct from false or new.approval is distinct from false then
    raise exception 'Matter reading snapshots cannot be reliance records or approvals';
  end if;
  if new.created_at is null then
    raise exception 'Matter reading snapshot requires created_at';
  end if;
  if jsonb_typeof(new.document_shas) is distinct from 'array' or
     jsonb_array_length(new.document_shas) < 1 or
     jsonb_typeof(new.facts) is distinct from 'array' or
     jsonb_typeof(new.calendar) is distinct from 'array' or
     jsonb_typeof(new.exposure) is distinct from 'object' then
    raise exception 'Matter reading snapshot requires document SHAs, facts, calendar, and exposure';
  end if;
  created_at_text := to_char((new.created_at at time zone 'utc'), 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"');
  bound := jsonb_build_object(
    'analysisId', new.analysis_id,
    'approval', false,
    'calendar', new.calendar,
    'createdAt', created_at_text,
    'createdBy', new.created_by,
    'documentShas', new.document_shas,
    'engineVersion', new.engine_version,
    'exposure', new.exposure,
    'facts', new.facts,
    'matterId', lower(new.matter_id::text),
    'relianceRecord', false
  );
  -- Unqualified digest()/canonical_jsonb_text() resolve via search_path (public, extensions).
  expected_hash := encode(digest(convert_to(canonical_jsonb_text(bound), 'UTF8'), 'sha256'), 'hex');
  if lower(new.snapshot_hash) is distinct from expected_hash then
    raise exception 'Matter reading snapshot hash does not match its bound payload';
  end if;
  new.snapshot_hash := expected_hash;
  new.reliance_record := false;
  new.approval := false;
  return new;
end;
$$ language plpgsql
set search_path = pg_catalog, public, extensions, pg_temp;

create or replace function enforce_matter_reading_snapshots_append_only() returns trigger as $$
begin
  if tg_op = 'UPDATE' then
    raise exception 'matter_reading_snapshots is append-only';
  end if;
  if tg_op = 'DELETE' then
    -- Direct deletes are blocked. Parent-matter ON DELETE CASCADE is allowed once the matter row is gone
    -- (same matter-scoped cleanup pattern as documents/findings and Graphify Review 1).
    if exists (select 1 from public.matters m where m.id = old.matter_id) then
      raise exception 'matter_reading_snapshots is append-only';
    end if;
    return old;
  end if;
  return null;
end;
$$ language plpgsql
set search_path = pg_catalog, public, extensions, pg_temp;

create or replace function prevent_matter_reading_snapshots_truncate() returns trigger as $$
begin
  raise exception 'matter_reading_snapshots is append-only';
end;
$$ language plpgsql
set search_path = pg_catalog, public, extensions, pg_temp;

drop trigger if exists trg_matter_reading_snapshot_binding on matter_reading_snapshots;
create trigger trg_matter_reading_snapshot_binding
before insert on matter_reading_snapshots
for each row execute function enforce_matter_reading_snapshot_binding();

drop trigger if exists trg_matter_reading_snapshots_append_only on matter_reading_snapshots;
create trigger trg_matter_reading_snapshots_append_only
before update or delete on matter_reading_snapshots
for each row execute function enforce_matter_reading_snapshots_append_only();

drop trigger if exists trg_matter_reading_snapshots_no_truncate on matter_reading_snapshots;
create trigger trg_matter_reading_snapshots_no_truncate
before truncate on matter_reading_snapshots
for each statement execute function prevent_matter_reading_snapshots_truncate();

revoke execute on function public.enforce_matter_reading_snapshot_binding() from public;
revoke execute on function public.enforce_matter_reading_snapshots_append_only() from public;
revoke execute on function public.prevent_matter_reading_snapshots_truncate() from public;
