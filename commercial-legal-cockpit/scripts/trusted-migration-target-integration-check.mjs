import assert from "node:assert/strict";
import {randomBytes} from "node:crypto";
import pg from "pg";
import {assertTrustedMigrationTarget,verifiedDatabaseConnectionConfig} from "./database-connection-config.mjs";

const {Client}=pg;
if(
  process.env.CI!=="true"||
  process.env.GITHUB_ACTIONS!=="true"||
  process.env.CI_DATABASE_CONTROL_FIXTURE!=="disposable-postgres-service"
){
  throw new Error("Trusted migration-target integration is restricted to the marked disposable GitHub Actions PostgreSQL service.");
}
const adminUrl=new URL(process.env.DATABASE_URL||"");
if(!["localhost","127.0.0.1","[::1]"].includes(adminUrl.hostname)||decodeURIComponent(adminUrl.pathname)!=="/contracttwin"){
  throw new Error("Trusted migration-target integration refused a non-loopback or non-ephemeral owner target.");
}

function quoteIdentifier(value){return `"${String(value).replaceAll('"','""')}"`;}
function connect(url,name){return new Client(verifiedDatabaseConnectionConfig(url.toString(),name));}

// The disposable superuser stands in for Neon's cloud_admin. A non-superuser
// database owner stands in for neondb_owner and installs pgcrypto itself, so
// PostgreSQL assigns the member functions to the bootstrap superuser.
const suffix=randomBytes(6).toString("hex");
const ownerRole=`contracttwin_target_owner_${suffix}`;
const ownerPassword=randomBytes(32).toString("hex");
const databaseName=`contracttwin_target_${suffix}`;
const maintenanceUrl=new URL(adminUrl);maintenanceUrl.pathname="/postgres";
const foreignUrl=new URL(adminUrl);foreignUrl.pathname=`/${databaseName}`;
const ownerUrl=new URL(foreignUrl);ownerUrl.username=ownerRole;ownerUrl.password=ownerPassword;

const admin=connect(maintenanceUrl,"contracttwin-trusted-target-admin");
let roleCreated=false;let databaseCreated=false;let passed=0;
const onlyObjectOwnership=/^Error: Migration target failed trusted public-schema controls: public_objects_trusted$/;

try{
  await admin.connect();
  await admin.query(`create role ${quoteIdentifier(ownerRole)} login password '${ownerPassword}' nosuperuser nocreatedb nocreaterole noreplication nobypassrls`);
  roleCreated=true;
  await admin.query(`create database ${quoteIdentifier(databaseName)} owner ${quoteIdentifier(ownerRole)}`);
  databaseCreated=true;
  const owner=connect(ownerUrl,"contracttwin-trusted-target-owner");
  const foreign=connect(foreignUrl,"contracttwin-trusted-target-foreign");
  try{
    await owner.connect();
    await foreign.connect();
    await assertTrustedMigrationTarget(owner);
    passed+=1;

    await owner.query("create extension pgcrypto");
    const members=(await owner.query(`
      select count(*)::int total,
             count(*) filter(where p.proowner<>d.datdba)::int foreign_owned
        from pg_catalog.pg_proc p
        join pg_catalog.pg_database d on d.datname=pg_catalog.current_database()
       where p.pronamespace='public'::regnamespace
    `)).rows[0];
    assert.ok(members.total>0,"pgcrypto must install functions in public");
    assert.equal(members.foreign_owned,members.total,"fixture must reproduce provider-owned pgcrypto functions");
    await assertTrustedMigrationTarget(owner);
    passed+=1;

    // An extension-owned relation takes the same exemption as an extension function.
    await foreign.query("create view public.extension_member_view as select 1 as value");
    await assert.rejects(()=>assertTrustedMigrationTarget(owner),onlyObjectOwnership,"a foreign-owned view must fail before it is an extension member");
    passed+=1;
    await foreign.query("alter extension pgcrypto add view public.extension_member_view");
    await assertTrustedMigrationTarget(owner);
    passed+=1;

    const negatives=[
      ["foreign-owned table","create table public.foreign_table(id integer)","drop table public.foreign_table"],
      ["foreign-owned function","create function public.foreign_function() returns integer language sql as 'select 1'","drop function public.foreign_function()"],
      // An ordinary dependency on the extension (deptype n) is not membership.
      ["foreign-owned view that only uses pgcrypto","create view public.foreign_dependent as select public.digest('a'::text,'sha256'::text) as value","drop view public.foreign_dependent"],
      // deptype x (DEPENDS ON EXTENSION) is not membership either.
      ["foreign-owned function marked as depending on pgcrypto","create function public.foreign_marked() returns integer language sql as 'select 1'; alter function public.foreign_marked() depends on extension pgcrypto","drop function public.foreign_marked()"],
      ["former extension member","alter extension pgcrypto drop function public.digest(text,text)","alter extension pgcrypto add function public.digest(text,text)"]
    ];
    for(const [label,create,remove] of negatives){
      await foreign.query(create);
      await assert.rejects(()=>assertTrustedMigrationTarget(owner),onlyObjectOwnership,`${label} must still fail`);
      await foreign.query(remove);
      await assertTrustedMigrationTarget(owner);
      passed+=1;
    }
  }finally{
    await owner.end();
    await foreign.end();
  }
}finally{
  if(databaseCreated)await admin.query(`drop database ${quoteIdentifier(databaseName)} with (force)`);
  if(roleCreated)await admin.query(`drop role ${quoteIdentifier(ownerRole)}`);
  await admin.end();
}
console.log(`Trusted migration-target integration passed (${passed} cases): provider-owned extension members are accepted; other foreign-owned public relations and functions are rejected.`);
