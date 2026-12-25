"use client";

import { upload } from "@vercel/blob/client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import EoWaterfallPanel from "@/components/EoWaterfallPanel";

type View = "overview" | "matters" | "intake" | "documents" | "risk" | "economics" | "approvals" | "governance";
type Risk = "Low" | "Medium" | "High" | "Critical";
type Matter = { dbId?:string; id:string; customer:string; agreement:string; region:string; revenue:number; stage:string; risk:Risk; nextAction:string; restricted?:boolean; status?:string };
type DocumentRow = { id:string; filename:string; document_type:string; version_label:string|null; mime_type:string; size_bytes:number; sha256:string|null; integrity_status:string; security_scan_status:string; extraction_status:string; extraction_method:string|null; page_count:number|null; source_status:string; uploaded_at:string };
type Finding = { id?:string; clauseFamily?:string; clause_family?:string; issue:string; risk:Risk; risk_level?:Risk; rationale:string; operationalConsequence?:string; operational_consequence?:string; primaryPosition?:string; primary_position?:string; fallback?:string; fallback_position?:string; noGo?:string; no_go_position?:string; approval?:string; approval_required?:string; sourceExcerpt?:string; source_excerpt?:string; sourceLocator?:string|null; source_locator?:string|null; uncertainty?:string; financialVariables?:string[]; financial_variables?:string[]; standardStatus?:"APPROVED"|"MISSING"|"ILLUSTRATIVE"; standard_status?:"APPROVED"|"MISSING"|"ILLUSTRATIVE"; standardVersion?:string|null; standard_version?:string|null; review_status?:string };
type EconomicsResult = { incrementalReceivable:number; workingCapitalCost:number; strandedInventoryExposure:number; warrantyReserve:number; terminationExposure:number; liabilityCapGap:number; grossProfit:number; totalModeledBurden:number; burdenAsPctOfGrossProfit:number };
type ReadinessConfig = { authenticationRequired:boolean;microsoftConfigured:boolean;databaseConfigured:boolean;privateBlobConfigured:boolean;malwareScannerConfigured:boolean;aiConfigured:boolean;ocrConfigured:boolean;legalRelianceEnabled:boolean };
 type Readiness = { principal?:{name:string;role:string;demo:boolean}; readiness?:{configured?:ReadinessConfig;infrastructureReady?:boolean;evidenceKernelReady?:boolean;evidenceKernelBlockers?:string[];legalRelianceReady?:boolean} };
type PortfolioMode = "loading" | "database" | "demo" | "error";
type Decision = { id:string; matter_id:string; matter_number:string; customer:string; decision_type:string; rationale:string; conditions:string|null; decision_status:string; required_approver_role:string|null; requested_at:string;agreement_version_id?:string|null;version_number?:number|null;version_label?:string|null;condition_count?:number;pending_condition_count?:number };
type AuditEvent = { id:string|number;event_time:string;actor_name:string;action:string;entity_type:string;entity_id?:string|null;metadata?:Record<string,unknown> };
type AgreementVersionSummary = { id:string;version_number:number;label:string;status:string };

const seedMatters:Matter[] = [
  {id:"CT-1042",customer:"Apex Mobility",agreement:"Global Manufacturing Services Agreement",region:"Americas",revenue:248000000,stage:"Customer redline",risk:"High",nextAction:"Resolve E&O and termination inventory"},
  {id:"CT-1038",customer:"Helios Systems",agreement:"Strategic Supply Agreement",region:"EMEA",revenue:132000000,stage:"Negotiation",risk:"Critical",nextAction:"Escalate liability cap and warranty tail"},
  {id:"CT-1033",customer:"Northstar Home",agreement:"EMS Master Agreement",region:"Americas",revenue:88000000,stage:"Renewal",risk:"Medium",nextAction:"Reprice payment-term economics"},
  {id:"CT-1029",customer:"Orion Medical",agreement:"Manufacturing SOW",region:"APAC",revenue:61000000,stage:"Signature prep",risk:"Low",nextAction:"Finalize signature package"}
];
const nav:[View,string][] = [["overview","Overview"],["matters","Matters"],["intake","Contract Intake"],["documents","Documents"],["risk","Clause Risk"],["economics","Economics"],["approvals","Approvals"],["governance","Governance"]];
const money=(v:number,compact=false)=>new Intl.NumberFormat("en-US",{style:"currency",currency:"USD",maximumFractionDigits:compact?1:0,notation:compact?"compact":"standard"}).format(v);
const bytes=(v:number)=>v>1024*1024?`${(v/(1024*1024)).toFixed(1)} MB`:`${Math.max(1,Math.round(v/1024))} KB`;
const normalizedRisk=(finding:Finding):Risk=>(finding.risk_level||finding.risk||"Medium") as Risk;
const standardStatus=(finding:Finding)=>finding.standardStatus||finding.standard_status||"MISSING";
const sourceExcerpt=(finding:Finding)=>finding.sourceExcerpt||finding.source_excerpt||"";
const sourceLocator=(finding:Finding)=>finding.sourceLocator||finding.source_locator||"Source locator not recorded";
const primaryPosition=(finding:Finding)=>finding.primaryPosition||finding.primary_position||"No approved position loaded.";
const fallbackPosition=(finding:Finding)=>finding.fallback||finding.fallback_position||"No approved fallback loaded.";
const noGo=(finding:Finding)=>finding.noGo||finding.no_go_position||"No approved no-go threshold loaded.";
const approval=(finding:Finding)=>finding.approval||finding.approval_required||"Legal approval required.";

function RiskBadge({risk}:{risk:Risk}){return <span className={`risk risk-${risk.toLowerCase()}`}>{risk}</span>}
function StatusBadge({value}:{value:string}){return <span className={`status-badge status-${value.toLowerCase().replace(/[^a-z0-9]+/g,"-")}`}>{value}</span>}
function Metric({label,value,note,tone=""}:{label:string;value:string;note:string;tone?:string}){return <div className={`metric ${tone}`}><div className="metric-label">{label}</div><div className="metric-value">{value}</div><div className="metric-note">{note}</div></div>}
function MatterPicker({matters,selected,onChange}:{matters:Matter[];selected:string;onChange:(id:string)=>void}){const real=matters.filter(m=>m.dbId);return <label className="matter-picker">Matter<select value={selected} onChange={e=>onChange(e.target.value)}><option value="">Select a persistent matter</option>{real.map(m=><option value={m.dbId} key={m.dbId}>{m.id} · {m.customer}</option>)}</select></label>}

function Overview({matters,onNavigate,readiness}:{matters:Matter[];onNavigate:(v:View)=>void;readiness:Readiness|null}){
  const revenue=matters.reduce((s,m)=>s+m.revenue,0); const state=readiness?.readiness; const r=state?.configured; const productionReady=Boolean(state?.legalRelianceReady);
  return <div className="stack">
    <section className="hero-panel"><div><div className="eyebrow">EXECUTIVE CONTROL CENTER</div><h1>Commercial legal decisions, translated into business consequences.</h1><p>Source-grounded contract review, deterministic economics, controlled negotiation standards and explicit human authority.</p></div><button className="primary" onClick={()=>onNavigate("intake")}>New contract review</button></section>
    <section className="mode-banner"><div><strong>{!readiness?"VERIFYING ACCESS":readiness.principal?.demo?"DEMO MODE":"AUTHENTICATED MODE"}</strong><span>{!readiness?"Control status is still loading.":readiness.principal?.demo?"Illustrative browser data only. Confidential contracts remain disabled.":`${readiness.principal?.name||"User"} · ${readiness.principal?.role||"role pending"}`}</span></div><StatusBadge value={productionReady?"Core services configured":"Hardening in progress"}/></section>
    <section className="metrics-grid"><Metric label="Revenue under review" value={money(revenue,true)} note={`${matters.length} visible matters`}/><Metric label="High / critical matters" value={String(matters.filter(m=>m.risk==="High"||m.risk==="Critical").length)} note="Need executive attention" tone="warn"/><Metric label="Source controls" value={r?.privateBlobConfigured&&r?.databaseConfigured?"Enabled":"Not configured"} note="Private storage + database"/><Metric label="Legal reliance gate" value={state?.legalRelianceReady?"Ready":r?.legalRelianceEnabled?"Blocked":"Off"} note={state?.evidenceKernelReady?"Release evidence is complete":"Known evidence-kernel blockers remain"} tone={state?.legalRelianceReady?"":"warn"}/></section>
    <section className="two-col"><div className="panel"><div className="panel-head"><div><div className="eyebrow">PORTFOLIO</div><h2>Priority matters</h2></div><button className="text-button" onClick={()=>onNavigate("matters")}>View all</button></div><div className="matter-list">{matters.length?matters.slice(0,4).map(m=><div className="matter-row" key={m.dbId||m.id}><div>{m.dbId?<a className="workspace-link" href={`/matters/${m.dbId}`}><strong>{m.customer}</strong></a>:<strong>{m.customer}</strong>}<span>{m.agreement}</span></div><div className="matter-meta"><RiskBadge risk={m.risk}/><strong>{money(m.revenue,true)}</strong></div></div>):<div className="empty-state">No matters are visible. Create a review matter when persistent legal state is available.</div>}</div></div>
    <div className="panel"><div className="eyebrow">CONTROL STATUS</div><h2>Production legal safeguards</h2><div className="control-list">{[["Microsoft SSO",r?.microsoftConfigured],["PostgreSQL matter state",r?.databaseConfigured],["Private source storage",r?.privateBlobConfigured],["Malware scanning",r?.malwareScannerConfigured],["Structured AI analysis",r?.aiConfigured],["Legal-reliance fail closed",r?.legalRelianceEnabled]].map(([label,ok])=><div key={String(label)}><span>{label}</span><StatusBadge value={ok?"Ready":"Pending"}/></div>)}</div><button className="secondary" onClick={()=>onNavigate("governance")}>Open governance controls</button></div></section>
    <section className="panel flow-panel"><div><div className="eyebrow">CONTRACTTWIN LOGIC</div><h2>From source to authorized decision</h2></div><div className="flow"><div>Source document</div><span>→</span><div>Verified obligation</div><span>→</span><div>Operational consequence</div><span>→</span><div>Deterministic economics</div><span>→</span><div>Human decision</div></div></section>
  </div>
}

function Matters({matters,selected,onSelect}:{matters:Matter[];selected:string;onSelect:(id:string)=>void}){return <section className="panel"><div className="page-title"><div><div className="eyebrow">PORTFOLIO WORKBENCH</div><h1>Contract matters</h1><p>Persistent matters are authorization-scoped; illustrative rows remain visibly separate and never represent live state.</p></div></div>{matters.length?<div className="table-wrap"><table><thead><tr><th>Matter</th><th>Customer / agreement</th><th>Revenue</th><th>Stage</th><th>Risk</th><th>Access</th><th>Next action</th><th>Workspace</th></tr></thead><tbody>{matters.map(m=><tr className={m.dbId===selected?"selected-row":""} key={m.dbId||m.id} onClick={()=>m.dbId&&onSelect(m.dbId)}><td><strong>{m.id}</strong><small>{m.region}</small></td><td><strong>{m.customer}</strong><small>{m.agreement}</small></td><td>{money(m.revenue,true)}</td><td>{m.stage}</td><td><RiskBadge risk={m.risk}/></td><td>{m.dbId?<StatusBadge value={m.restricted?"Restricted":"Persistent"}/>:<StatusBadge value="Illustrative"/>}</td><td>{m.nextAction}</td><td>{m.dbId?<a className="workspace-link" href={`/matters/${m.dbId}`}>Open workspace →</a>:<span className="subtle">Illustrative only</span>}</td></tr>)}</tbody></table></div>:<div className="empty-state">No matters are visible to this user.</div>}</section>}

function Intake({onCreated,canPersist,demo}:{onCreated:(m:Matter)=>void;canPersist:boolean;demo:boolean}){
  const [form,setForm]=useState({customer:"",agreement:"",region:"Americas",revenue:"100000000",restricted:true}); const [status,setStatus]=useState(""); const [busy,setBusy]=useState(false);
  const set=(k:string,v:string|boolean)=>setForm(p=>({...p,[k]:v}));
  const submit=async(e:React.FormEvent)=>{e.preventDefault();if(!form.customer||!form.agreement)return;if(!canPersist&&!demo){setStatus("Persistent matter creation is unavailable. No browser-only matter was created in this authenticated session.");return;}setBusy(true);setStatus("");try{if(canPersist){const r=await fetch("/api/matters",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({...form,revenue:Number(form.revenue)})});const j=await r.json();if(!r.ok)throw new Error(j.error||"Matter creation failed.");const x=j.matter;onCreated({dbId:x.id,id:x.matterNumber,customer:x.customer,agreement:x.agreement,region:x.region,revenue:x.revenue,stage:x.stage,risk:x.risk,nextAction:x.nextAction,restricted:x.restricted,status:x.status});setStatus(`Created ${x.matterNumber}.`);}else{const m:Matter={id:`DEMO-${Math.floor(1000+Math.random()*8000)}`,customer:form.customer,agreement:form.agreement,region:form.region,revenue:Number(form.revenue)||0,stage:"Illustrative intake",risk:"Medium",nextAction:"Illustrative browser state only"};onCreated(m);setStatus("Created an illustrative browser-only matter; nothing was persisted server-side.");}}catch(err){setStatus(err instanceof Error?err.message:"Matter creation failed.");}finally{setBusy(false)}};
  return <div className="two-col intake-layout"><section className="panel"><div className="eyebrow">NEW MATTER</div><h1>Contract intake</h1><p className="subtle">A restricted matter requires explicit membership. Browser-only intake is available only in the clearly labeled demonstration environment.</p>{!canPersist&&!demo&&<div className="notice">Persistent legal state is not available. Matter creation is disabled so authenticated work cannot fall back to illustrative browser data.</div>}<form className="form-grid" onSubmit={submit}><label>Customer<input value={form.customer} onChange={e=>set("customer",e.target.value)} placeholder="Customer name"/></label><label>Agreement<input value={form.agreement} onChange={e=>set("agreement",e.target.value)} placeholder="MSA, SOW, amendment…"/></label><label>Region<select value={form.region} onChange={e=>set("region",e.target.value)}><option>Americas</option><option>EMEA</option><option>APAC</option></select></label><label>Annual revenue<input type="number" value={form.revenue} onChange={e=>set("revenue",e.target.value)}/></label><label className="checkbox-row full"><input type="checkbox" checked={form.restricted} onChange={e=>set("restricted",e.target.checked)}/><span><strong>Restricted matter</strong><small>Limit access to owner, explicit members and admins.</small></span></label><button className="primary full" disabled={busy||(!canPersist&&!demo)}>{busy?"Creating…":demo?"Create illustrative matter":"Create review matter"}</button>{status&&<div className="notice full">{status}</div>}</form></section><aside className="panel"><div className="eyebrow">LEGAL INTAKE GATE</div><h2>Before analysis</h2><ol className="checklist"><li>Identify the executed/current document set.</li><li>Separate MSA, SOW, amendments, exhibits and quality/pricing documents.</li><li>Record superseded versions and document precedence.</li><li>Separate contract facts from business assumptions.</li><li>Do not rely on an AI finding until a lawyer validates the source and interpretation.</li></ol></aside></div>
}

async function sha256(file:File){const digest=await crypto.subtle.digest("SHA-256",await file.arrayBuffer());return Array.from(new Uint8Array(digest)).map(b=>b.toString(16).padStart(2,"0")).join("")}
function Documents({matters,selectedMatter,onMatterChange,documents,reload}:{matters:Matter[];selectedMatter:string;onMatterChange:(id:string)=>void;documents:DocumentRow[];reload:()=>Promise<void>}){
  const [file,setFile]=useState<File|null>(null); const [documentType,setDocumentType]=useState("MSA"); const [versionLabel,setVersionLabel]=useState("Current"); const [sourceStatus,setSourceStatus]=useState("CURRENT"); const [busy,setBusy]=useState(""); const [message,setMessage]=useState("");
  const uploadFile=async()=>{if(!file||!selectedMatter)return;setBusy("upload");setMessage("");try{const hash=await sha256(file);const safe=file.name.replace(/[^A-Za-z0-9._-]+/g,"-");await upload(`contracts/${selectedMatter}/${safe}`,file,{access:"private",handleUploadUrl:"/api/documents/upload",clientPayload:JSON.stringify({matterId:selectedMatter,documentType,versionLabel,filename:file.name,sha256:hash,sizeBytes:file.size,sourceStatus})});setMessage("Source stored privately and registered. Run the governed pipeline to scan the file before integrity verification, extraction, and analysis.");setFile(null);await reload();}catch(err){setMessage(err instanceof Error?err.message:"Upload failed.");}finally{setBusy("")}};
  const startPipeline=async(doc:DocumentRow)=>{setBusy(`pipeline-${doc.id}`);setMessage("");try{const r=await fetch(`/api/documents/${doc.id}/pipeline`,{method:"POST"});const j=await r.json();if(!r.ok)throw new Error(j.error||"Governed pipeline failed to start.");setMessage(`Governed pipeline started for ${doc.filename}. Security scanning runs before integrity verification, extraction, and analysis. Open the matter workspace to follow every stage.`);await reload();}catch(err){setMessage(err instanceof Error?err.message:"Governed pipeline failed to start.");}finally{setBusy("")}};
  return <div className="stack"><section className="panel"><div className="page-title"><div><div className="eyebrow">SOURCE WORKSPACE</div><h1>Contract documents</h1><p>Private storage, SHA-256 integrity verification, source extraction and provenance-preserving analysis.</p></div><MatterPicker matters={matters} selected={selectedMatter} onChange={onMatterChange}/></div>{!selectedMatter?<div className="empty-state">Select a persistent matter. Real document storage is deliberately unavailable for browser-only demo matters.</div>:<div className="upload-grid"><label>Document type<select value={documentType} onChange={e=>setDocumentType(e.target.value)}><option>MSA</option><option>SOW</option><option>AMENDMENT</option><option>EXHIBIT</option><option>QUALITY</option><option>PRICING</option><option>PURCHASE_ORDER</option><option>OTHER</option></select></label><label>Version<label className="sr-only">Version</label><input value={versionLabel} onChange={e=>setVersionLabel(e.target.value)}/></label><label>Source status<select value={sourceStatus} onChange={e=>setSourceStatus(e.target.value)}><option>CURRENT</option><option>EXECUTED</option><option>DRAFT</option><option>REFERENCE</option><option>SUPERSEDED</option></select></label><label className="file-control">Source file<input type="file" accept=".pdf,.docx,.txt,.xlsx" onChange={e=>setFile(e.target.files?.[0]||null)}/><small>{file?`${file.name} · ${bytes(file.size)}`:"PDF, DOCX, TXT or XLSX. Scanned PDFs may require OCR."}</small></label><button className="primary" onClick={uploadFile} disabled={!file||busy==="upload"}>{busy==="upload"?"Hashing & uploading…":"Upload private source"}</button></div>}{message&&<div className="notice">{message}</div>}</section>
  {selectedMatter&&<section className="panel"><div className="panel-head"><div><div className="eyebrow">DOCUMENT REGISTER</div><h2>Governed source-processing status</h2></div><button className="text-button" onClick={()=>void reload()}>Refresh</button></div><div className="notice"><strong>One controlled path.</strong> The governed pipeline performs malware scanning before integrity verification, extraction, and analysis. Direct extraction and synchronous analysis are not available here.</div>{documents.length===0?<div className="empty-state">No registered source documents.</div>:<div className="document-list">{documents.map(doc=><article className="document-card" key={doc.id}><div className="document-main"><div><strong>{doc.filename}</strong><span>{doc.document_type}{doc.version_label?` · ${doc.version_label}`:""} · {bytes(doc.size_bytes)}</span></div><div className="document-badges"><StatusBadge value={doc.source_status}/><StatusBadge value={`Scan ${doc.security_scan_status||"PENDING"}`}/><StatusBadge value={doc.integrity_status}/><StatusBadge value={doc.extraction_status}/></div></div><div className="document-meta"><span>SHA-256: {doc.sha256?`${doc.sha256.slice(0,12)}…`:"not recorded"}</span><span>{doc.page_count?`${doc.page_count} pages`:doc.extraction_method||"not extracted"}</span></div><div className="action-row"><a className="secondary link-button" href={`/api/documents/${doc.id}/content`} target="_blank" rel="noreferrer">View source</a><button className="primary" disabled={busy.includes(doc.id)} onClick={()=>void startPipeline(doc)}>{busy===`pipeline-${doc.id}`?"Starting governed pipeline…":"Run governed pipeline"}</button><a className="secondary link-button" href={`/matters/${selectedMatter}`}>Open matter workspace</a></div></article>)}</div>}</section>}</div>
}

function FindingCard({finding}:{finding:Finding}){const ss=standardStatus(finding);return <article className="finding panel"><div className="finding-top"><div><strong>{finding.issue}</strong><small>{finding.clauseFamily||finding.clause_family||"other"}</small></div><RiskBadge risk={normalizedRisk(finding)}/></div><p>{finding.rationale}</p>{(finding.operationalConsequence||finding.operational_consequence)&&<div className="consequence"><span>OPERATIONAL CONSEQUENCE</span>{finding.operationalConsequence||finding.operational_consequence}</div>}<div className="source"><span>SOURCE · {sourceLocator(finding)}</span>“{sourceExcerpt(finding)}”</div>{finding.uncertainty&&<div className="uncertainty"><strong>Uncertainty:</strong> {finding.uncertainty}</div>}<div className="standard-head"><span>Negotiation standard</span><StatusBadge value={ss}/></div><dl><dt>Primary</dt><dd>{primaryPosition(finding)}</dd><dt>Fallback</dt><dd>{fallbackPosition(finding)}</dd><dt>No-go</dt><dd>{noGo(finding)}</dd><dt>Approval</dt><dd>{approval(finding)}</dd></dl>{finding.review_status&&<StatusBadge value={finding.review_status}/>}</article>}
const illustrativeClause="Customer may terminate this Agreement for convenience upon thirty (30) days' notice. Supplier shall remain responsible for all excess inventory and non-cancelable, non-returnable commitments. Payment terms are Net 90. Supplier liability is unlimited for all claims, including consequential damages and lost profits.";
function RiskAnalyzer({findings,demo}:{findings:Finding[];demo:boolean}){
  const [text,setText]=useState(""); const [adHocFindings,setAdHocFindings]=useState<Finding[]>([]); const [status,setStatus]=useState(""); const [loading,setLoading]=useState(false);
  const analyze=async()=>{setLoading(true);setStatus("");setAdHocFindings([]);try{const r=await fetch("/api/analyze",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({text})});const j=await r.json();if(!r.ok)throw new Error(j.error||"Analysis failed.");const merged=(j.findings||[]).map((f:Finding)=>({...f,id:undefined,sourceLocator:"Ad-hoc text · not saved"}));setAdHocFindings(merged);setStatus(`${j.mode} · ${merged.length} ad-hoc finding(s) · ${j.rejectedUngroundedFindings||0} ungrounded rejected`);}catch(err){setStatus(err instanceof Error?err.message:"Analysis service unavailable.")}finally{setLoading(false)}};
  return <div className="stack"><section className="panel"><div className="page-title"><div><div className="eyebrow">AD-HOC ISSUE SPOTTING</div><h1>Clause risk analyzer</h1><p>Paste text for a temporary issue-spotting session. The text and results are not attached to a matter, saved as findings, or treated as source records.</p></div><StatusBadge value="Not saved"/></div><textarea className="clause-box" value={text} onChange={e=>{setText(e.target.value);setAdHocFindings([]);setStatus("")}} placeholder="Paste at least 20 characters of contract text for an ad-hoc review."/><div className="action-row"><button className="primary" onClick={analyze} disabled={loading||text.trim().length<20}>{loading?"Analyzing…":"Analyze ad-hoc text"}</button>{demo&&<button className="secondary" onClick={()=>{setText(illustrativeClause);setAdHocFindings([]);setStatus("")}} disabled={loading}>Load illustrative sample</button>}<span className="subtle">{status}</span></div></section>{adHocFindings.length>0&&<section className="stack"><div className="notice"><strong>Ad-hoc results · not saved.</strong> To create matter evidence, upload the source document and run its controlled analysis workflow.</div><div className="findings-grid">{adHocFindings.map((f,i)=><FindingCard finding={f} key={`${f.issue}-${i}`}/>)}</div></section>}{findings.length>0&&<section className="stack"><div className="panel-head"><div><div className="eyebrow">MATTER DOCUMENT FINDINGS</div><h2>Persisted review queue</h2><p className="subtle">Review dispositions require a substantive counsel note in the matter workspace.</p></div><StatusBadge value="Human review required"/></div><div className="findings-grid">{findings.map((f,i)=><FindingCard finding={f} key={f.id||`${f.issue}-${i}`}/>)}</div></section>}</div>
}

/** Blank omits the optional disputed E&O input. Non-numeric text is sent as typed so the server rejects it instead of silently dropping it. */
const disputedEoPayload=(raw:string)=>{const t=raw.trim();if(!t)return {};const n=Number(t);return {disputedEoAmount:Number.isFinite(n)?n:t};};
const emptyEconomicsInputs={annualRevenue:0,grossMarginPct:0,paymentDays:0,baselinePaymentDays:0,carryingCostPct:0,inventoryOnHand:0,ncnrExposure:0,forecastReductionPct:0,warrantyRatePct:0,terminationCoveragePct:0,liabilityCap:0,modeledClaim:0};
function Economics({matters,selectedMatter,onMatterChange,onSaved,onPreview}:{matters:Matter[];selectedMatter:string;onMatterChange:(id:string)=>void;onSaved?:(runId:string)=>void;onPreview?:()=>void}){
 const [inputs,setInputs]=useState(()=>({...emptyEconomicsInputs}));
 const [result,setResult]=useState<EconomicsResult|null>(null);
 const [formulaVersion,setFormulaVersion]=useState("");
 const [status,setStatus]=useState("");
 const [busy,setBusy]=useState(false);
 const [versions,setVersions]=useState<AgreementVersionSummary[]>([]);
 const [agreementVersionId,setAgreementVersionId]=useState("");
 const [inputsConfirmed,setInputsConfirmed]=useState(false);
 const [disputedEo,setDisputedEo]=useState("");
 const [disputedResult,setDisputedResult]=useState<number|null>(null);
 const [inventoryLedger,setInventoryLedger]=useState("");
 const [summary,setSummary]=useState<{overlap:number;recovered:number;net:number}|null>(null);
 const needsLedger=inputs.inventoryOnHand!==0||inputs.ncnrExposure!==0;
 const missingLedger=needsLedger&&!inventoryLedger.trim();
 const usd=new Intl.NumberFormat("en-US",{style:"currency",currency:"USD"});
 const request=useRef(0);
 const invalidate=useCallback(()=>{
   request.current++;
   setBusy(false);setInputsConfirmed(false);setResult(null);setSummary(null);
   setFormulaVersion("");setStatus("");setDisputedResult(null);
 },[]);
 const reset=useCallback(()=>{
   invalidate();setInputs({...emptyEconomicsInputs});setDisputedEo("");setInventoryLedger("");
 },[invalidate]);
 const update=(k:keyof typeof inputs,v:string)=>{
   const next={...inputs,[k]:Number(v)};
   if(!next.inventoryOnHand&&!next.ncnrExposure)setInventoryLedger("");
   setInputs(next);invalidate();
 };
 useEffect(()=>{
   let active=true;
   setVersions([]);setAgreementVersionId("");reset();
   const load=async()=>{
     try{
       const r=await fetch(`/api/matters/${encodeURIComponent(selectedMatter)}/versions`,{cache:"no-store"});
       const j=await r.json().catch(()=>({}));
       if(!r.ok)throw new Error(j.error||"Agreement versions could not be loaded.");
       if(!active)return;
       const available=(j.versions||[]).filter((v:AgreementVersionSummary)=>v.status==="WORKING"||v.status==="APPROVED");
       setVersions(available);
       if(!available.length)setStatus("Create a WORKING agreement version before saving economics.");
     }catch(err){if(active)setStatus(err instanceof Error?err.message:"Agreement versions could not be loaded.");}
   };
   if(selectedMatter)void load();
   return()=>{active=false;request.current++;};
 },[selectedMatter,reset]);
 const calculate=async(persist:boolean)=>{
   if(missingLedger){setStatus("Provide the inventory ledger before calculating.");return;}
   if(persist&&(!selectedMatter||!agreementVersionId)){setStatus("Select a persistent matter and a WORKING or APPROVED agreement version before saving this scenario.");return;}
   if(persist&&!inputsConfirmed){setStatus("Confirm that every input was reviewed for the selected matter and agreement version before saving.");return;}
   const id=++request.current;
   setBusy(true);setStatus("");setResult(null);setSummary(null);
   try{
     const r=await fetch("/api/economics",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({
       ...inputs,...disputedEoPayload(disputedEo),...(needsLedger?{inventoryLedger}:{}),
       persist,...(persist?{matterId:selectedMatter,agreementVersionId}:{})
     })});
     const j=await r.json();
     if(id!==request.current)return;
     if(!r.ok)throw new Error(j.error||"Economics calculation failed.");
     if(persist&&j.persisted!==true)throw new Error("The server calculated the scenario but did not confirm that it was saved.");
     if(needsLedger&&![j.inventorySummary?.overlap,j.inventorySummary?.recovered,j.inventorySummary?.net].every(Number.isFinite)){
       throw new Error("Missing inventory reconciliation. Review the run before relying on any amount.");
     }
     setSummary(j.inventorySummary??null);setResult(j.result);
     setDisputedResult(typeof j.disputedEoAmount==="number"?j.disputedEoAmount:null);
     setFormulaVersion(j.formulaVersion||"");
     const selectedVersion=versions.find(v=>v.id===agreementVersionId);
     setStatus(persist?`Scenario saved to v${selectedVersion?.version_number||"?"} as UNREVIEWED evidence.`:"Preview recalculated. This scenario was not saved.");
     if(persist&&typeof j.runId==="string")onSaved?.(j.runId);
     else if(!persist)onPreview?.();
   }catch(err){if(id===request.current)setStatus(err instanceof Error?err.message:"Economics calculation failed.");}
   finally{if(id===request.current)setBusy(false);}
 };
 const fields:[keyof typeof inputs,string,string][]=[["annualRevenue","Annual revenue","$"],["grossMarginPct","Gross margin","%"],["paymentDays","Customer payment days","days"],["baselinePaymentDays","Baseline payment days","days"],["carryingCostPct","Carrying cost","%"],["inventoryOnHand","Inventory on hand","$"],["ncnrExposure","NCNR commitments","$"],["forecastReductionPct","Forecast reduction","%"],["warrantyRatePct","Warranty reserve rate","%"],["terminationCoveragePct","Termination recovery coverage","%"],["liabilityCap","Liability cap","$"],["modeledClaim","Modeled claim","$"]];
 return <div className="economics-layout"><section className="panel"><div className="page-title"><div><div className="eyebrow">DETERMINISTIC MODEL</div><h1>Contract economics simulator</h1><p>Contract facts and business assumptions remain visible and separate; software performs the arithmetic.</p></div><MatterPicker matters={matters} selected={selectedMatter} onChange={onMatterChange}/></div><div className="notice"><strong>Enter matter-specific inputs.</strong> Changing matters or switching agreement versions clears these inputs. Calculations are never saved automatically.</div>{selectedMatter&&<label>Agreement version<select disabled={busy} value={agreementVersionId} onChange={e=>{if(agreementVersionId)reset();else invalidate();setAgreementVersionId(e.target.value);}}><option value="">Select WORKING or APPROVED version</option>{versions.map(v=><option key={v.id} value={v.id}>v{v.version_number} · {v.label} · {v.status}</option>)}</select></label>}<div className="input-grid">{fields.map(([k,l,u])=><label key={k}>{l}<div className="input-with-unit"><input disabled={busy} type="number" value={inputs[k]} onChange={e=>update(k,e.target.value)}/><span>{u}</span></div></label>)}</div>
 {needsLedger&&<div className="notice">
   <label htmlFor="inventory-ledger"><strong>Inventory ledger (required)</strong></label>
   <p id="inventory-ledger-help">Paste one line per item and source. Use ID, stock or ncnr, gross USD amount, open or recovered. Omit headers, currency symbols and thousands separators. Totals must match the two inputs above.</p>
   <textarea disabled={busy} required id="inventory-ledger" rows={5} spellCheck={false} style={{width:"100%",fontFamily:"monospace"}}
     aria-describedby="inventory-ledger-help inventory-ledger-rules" placeholder={"LOT-A,stock,40000,open\nLOT-A,ncnr,40000,open"}
     value={inventoryLedger} onChange={e=>{setInventoryLedger(e.target.value);invalidate();}}/>
   <small id="inventory-ledger-rules">Use the same ID across both sources for the same inventory. Matching amounts and status count once. Split partial overlaps into separate IDs. Recovered items are excluded. IDs ignore case and allow up to 80 letters, digits or . _ : -</small>
 </div>}
 <div className="input-grid optional-grid"><label className="optional-input">Disputed E&amp;O amount <em className="optional-tag">(optional)</em><div className="input-with-unit"><input disabled={busy} type="number" inputMode="decimal" min={0} placeholder="Leave blank if not determinable" value={disputedEo} onChange={e=>{setDisputedEo(e.target.value);invalidate();}} aria-describedby="disputed-eo-hint"/><span>$</span></div><small id="disputed-eo-hint">Enter only an amount stated in a source record, such as a customer dispute notice. Leave blank when not determinable. It must not exceed the unrecovered E&amp;O (termination exposure) and does not change the other modeled outputs.</small></label></div>{selectedMatter&&agreementVersionId&&<label className="checkbox-row full"><input type="checkbox" checked={inputsConfirmed} onChange={e=>setInputsConfirmed(e.target.checked)}/><span><strong>I verified every input for this matter and agreement version.</strong><small>Saving creates UNREVIEWED evidence; an authorized reviewer must still validate it.</small></span></label>}<div className="action-row"><button className="secondary" disabled={busy||missingLedger} onClick={()=>void calculate(false)}>{busy?"Calculating…":"Recalculate preview"}</button><button className="primary" disabled={busy||missingLedger||!selectedMatter||!agreementVersionId||!inputsConfirmed} onClick={()=>void calculate(true)}>{busy?"Saving…":"Save version-scoped scenario"}</button></div>{status&&<div className="notice">{status}</div>}</section><section className="panel results-panel"><div className="eyebrow">MODELED CONSEQUENCES</div><h2>Current scenario</h2>{result&&<><div className="result-total"><span>Total modeled burden</span><strong>{money(result.totalModeledBurden,true)}</strong><small>{result.burdenAsPctOfGrossProfit.toFixed(1)}% of modeled gross profit</small></div><div className="result-list"><div><span>Incremental receivable</span><b>{money(result.incrementalReceivable,true)}</b></div><div><span>Annual working-capital cost</span><b>{money(result.workingCapitalCost,true)}</b></div>
 {summary&&<>
   <div><span>Overlap removed</span><b>{usd.format(summary.overlap)}</b></div>
   <div><span>Prior recoveries removed</span><b>{usd.format(summary.recovered)}</b></div>
   <div><span>Net inventory before forecast reduction</span><b>{usd.format(summary.net)}</b></div>
 </>}
 <div><span>Stranded inventory</span><b>{money(result.strandedInventoryExposure,true)}</b></div><div><span>Termination exposure</span><b>{money(result.terminationExposure,true)}</b></div><div><span>Disputed E&amp;O (recorded)</span><b>{disputedResult===null?"Not determinable from sources":money(disputedResult,true)}</b></div><div><span>Warranty reserve</span><b>{money(result.warrantyReserve,true)}</b></div><div><span>Liability cap gap</span><b>{money(result.liabilityCapGap,true)}</b></div></div><div className="formula-note"><strong>Formula version:</strong> {formulaVersion||"not calculated"}<br/><strong>Visible logic:</strong> payment-day delta × revenue drives receivable; carrying-cost rate drives financing burden; net inventory × forecast reduction drives stranded inventory; unrecovered portion drives termination exposure.</div></>}</section></div>
}

const demoDecisions=[["Helios Systems","Liability cap","$28M modeled claim vs. $15M cap","GC / CFO","ESCALATE"],["Apex Mobility","E&O recovery","$9.6M stranded inventory scenario","BU President / Finance","NEGOTIATE"],["Northstar Home","Net 90 terms","$3.1M annual carrying-cost burden","Finance","NEGOTIATE"]];
function Approvals({decisions,demo}:{decisions:Decision[];demo:boolean}){return <section className="panel"><div className="page-title"><div><div className="eyebrow">DECISION AUTHORITY</div><h1>Approvals and escalations</h1><p>Disposition is available only inside the matter workspace, where the bound source, finding, economics, requester, conditions and agreement version can be reviewed together.</p></div></div><div className="approval-list">{decisions.length?decisions.map(d=><div className="approval-card" key={d.id}><div><strong>{d.customer}</strong><span>{d.decision_type}</span></div><p>{d.rationale}</p><div><small>Agreement state</small><b>{d.agreement_version_id?`v${d.version_number} · ${d.version_label}`:"Legacy unbound · cannot authorize execution"}</b></div><div><small>Required / conditions</small><b>{d.required_approver_role||"APPROVER"} · {d.pending_condition_count||0} pending</b></div><StatusBadge value={d.decision_status}/><a className="secondary link-button" href={`/matters/${d.matter_id}`}>Open full evidence</a></div>):demo?demoDecisions.map(r=><div className="approval-card" key={r[0]+r[1]}><div><strong>{r[0]}</strong><span>{r[1]}</span></div><p>{r[2]}</p><div><small>Required</small><b>{r[3]}</b></div><StatusBadge value="Illustrative"/><button className="secondary" disabled>{r[4]}</button></div>):<div className="empty-state">No decisions are visible to this user.</div>}</div></section>}

function Governance({readiness,matters,selectedMatter,onMatterChange}:{readiness:Readiness|null;matters:Matter[];selectedMatter:string;onMatterChange:(id:string)=>void}){const [events,setEvents]=useState<AuditEvent[]>([]);const [message,setMessage]=useState("");const loadAudit=async()=>{if(!selectedMatter)return;const r=await fetch(`/api/audit?matterId=${encodeURIComponent(selectedMatter)}`);const j=await r.json();if(r.ok)setEvents(j.events||[]);else setMessage(j.error||"Audit history unavailable.");};const r=readiness?.readiness?.configured;return <div className="stack"><section className="panel"><div className="page-title"><div><div className="eyebrow">GOVERNANCE & CONTROL</div><h1>Legal-system readiness</h1><p>No control below is satisfied by a UI label alone; protected operations enforce identity, role and matter access server-side.</p></div><MatterPicker matters={matters} selected={selectedMatter} onChange={onMatterChange}/></div><div className="readiness-grid">{[["Corporate SSO",r?.microsoftConfigured,"Microsoft Entra ID configured"],["Persistent legal state",r?.databaseConfigured,"PostgreSQL configured"],["Private source storage",r?.privateBlobConfigured,"Authenticated Vercel Blob access"],["Malware scanning",r?.malwareScannerConfigured,"Uploaded sources are scanned before extraction"],["Structured issue spotting",r?.aiConfigured,"OpenAI API configured"],["Legal reliance gate",r?.legalRelianceEnabled,"Fallback disabled; validated workflow only"],["Authentication required",r?.authenticationRequired,"Production routes require session"]].map(([label,ok,note])=><div className="readiness-card" key={String(label)}><StatusBadge value={ok?"Ready":"Pending"}/><strong>{label}</strong><span>{note}</span></div>)}</div></section><section className="two-col"><div className="panel"><div className="eyebrow">HUMAN AUTHORITY</div><h2>Non-autonomous boundaries</h2><ul className="governance-list"><li>AI findings enter as <strong>UNREVIEWED</strong>.</li><li>AI cannot invent company negotiation standards or approval authority.</li><li>Only approved, active standards may drive production negotiation positions.</li><li>Lawyers validate or reject findings against the source.</li><li>Approvers dispose exceptions; the system does not make binding commitments.</li><li>Deterministic financial formulas are versioned and separately auditable.</li></ul></div><div className="panel"><div className="eyebrow">SOURCE INTEGRITY</div><h2>Evidence chain</h2><ul className="governance-list"><li>Original source stored privately.</li><li>Malware scanning must report <strong>CLEAN</strong> before extraction.</li><li>Client SHA-256 captured before upload.</li><li>Server recomputes SHA-256 before extraction.</li><li>Mismatch stops processing.</li><li>PDF page provenance retained in source chunks.</li><li>Ungrounded AI excerpts are rejected before persistence.</li></ul></div></section><section className="panel"><div className="panel-head"><div><div className="eyebrow">APPEND-ONLY HISTORY</div><h2>Matter audit trail</h2></div><button className="secondary" disabled={!selectedMatter} onClick={()=>void loadAudit()}>Load audit history</button></div>{message&&<div className="notice">{message}</div>}{events.length?<div className="audit-list">{events.map(e=><div className="audit-row" key={e.id}><time>{new Date(e.event_time).toLocaleString()}</time><strong>{e.action}</strong><span>{e.actor_name}</span><small>{e.entity_type}{e.entity_id?` · ${e.entity_id}`:""}</small></div>)}</div>:<div className="empty-state">Select a persistent matter and load its audit history.</div>}</section></div>}

export default function CockpitV2(){
 const [view,setView]=useState<View>("overview");
 const [matters,setMatters]=useState<Matter[]>([]);
 const [portfolioMode,setPortfolioMode]=useState<PortfolioMode>("loading");
 const [portfolioMessage,setPortfolioMessage]=useState("");
 const [selectedMatter,setSelectedMatter]=useState("");
 // Signals for the E&O waterfall: a confirmed save reloads it from the persisted run; a preview only flags that nothing was saved.
 const [eoRefresh,setEoRefresh]=useState<{key:number;savedRunId:string|null;previewOnly:boolean}>({key:0,savedRunId:null,previewOnly:false});
 useEffect(()=>{setEoRefresh(p=>({key:p.key,savedRunId:null,previewOnly:false}))},[selectedMatter]);
 const onEconomicsSaved=useCallback((runId:string)=>setEoRefresh(p=>({key:p.key+1,savedRunId:runId,previewOnly:false})),[]);
 const onEconomicsPreview=useCallback(()=>setEoRefresh(p=>({...p,previewOnly:true})),[]);
 const [documents,setDocuments]=useState<DocumentRow[]>([]);
 const [findings,setFindings]=useState<Finding[]>([]);
 const [decisions,setDecisions]=useState<Decision[]>([]);
 const [readiness,setReadiness]=useState<Readiness|null>(null);
 const [loading,setLoading]=useState(true);

 const loadMatters=useCallback(async()=>{
  try{
   const response=await fetch("/api/matters",{cache:"no-store"});
   const payload=await response.json().catch(()=>({}));
   if(!response.ok)throw new Error(payload.error||"Live portfolio could not be loaded.");
   if(payload.mode==="demo"){
    setMatters([]);
    setSelectedMatter("");
    setPortfolioMode("demo");
    setPortfolioMessage("");
    return;
   }
   if(payload.mode!=="database")throw new Error("The portfolio service returned an unsupported operating mode.");
   const live:Matter[]=(payload.matters||[]).map((m:any)=>({dbId:m.id,id:m.matterNumber,customer:m.customer,agreement:m.agreement,region:m.region,revenue:m.revenue,stage:m.stage,risk:m.risk,nextAction:m.nextAction,restricted:m.restricted,status:m.status}));
   setMatters(live);
    setSelectedMatter(previous=>live.some(m=>m.dbId===previous)?previous:"");
   setPortfolioMode("database");
   setPortfolioMessage("");
  }catch(error){
   setMatters([]);
   setSelectedMatter("");
   setPortfolioMode("error");
   setPortfolioMessage(error instanceof Error?error.message:"Live portfolio could not be loaded.");
  }
 },[]);

 const loadDecisions=useCallback(async()=>{
  try{
   const response=await fetch("/api/decisions",{cache:"no-store"});
   const payload=await response.json().catch(()=>({}));
   setDecisions(response.ok&&payload.mode==="database"?payload.decisions||[]:[]);
  }catch{setDecisions([])}
 },[]);

 const loadReadiness=useCallback(async()=>{
  try{
   const response=await fetch("/api/readiness",{cache:"no-store"});
   const payload=await response.json().catch(()=>null);
   setReadiness(response.ok?payload:null);
  }catch{setReadiness(null)}
 },[]);

 useEffect(()=>{Promise.all([loadMatters(),loadDecisions(),loadReadiness()]).finally(()=>setLoading(false));},[loadMatters,loadDecisions,loadReadiness]);
 useEffect(()=>{
  if(loading||portfolioMode!=="demo")return;
  if(readiness?.principal?.demo===true){setMatters(previous=>previous.length?previous:seedMatters);return;}
  setMatters([]);
  setSelectedMatter("");
  setPortfolioMode("error");
  setPortfolioMessage(readiness?.principal?"Persistent matter storage is unavailable for this authenticated session.":"The application could not verify a demonstration session.");
 },[loading,portfolioMode,readiness]);

 const loadDocuments=useCallback(async()=>{if(!selectedMatter){setDocuments([]);return;}try{const r=await fetch(`/api/matters/${selectedMatter}/documents`,{cache:"no-store"});const j=await r.json();setDocuments(r.ok?j.documents||[]:[]);}catch{setDocuments([])}},[selectedMatter]);
 useEffect(()=>{void loadDocuments()},[loadDocuments]);
 const loadFindings=useCallback(async()=>{if(!selectedMatter){setFindings([]);return;}try{const r=await fetch(`/api/matters/${selectedMatter}/findings`,{cache:"no-store"});const j=await r.json().catch(()=>({}));setFindings(r.ok&&j.mode==="database"?j.findings||[]:[]);}catch{setFindings([])}},[selectedMatter]);
 useEffect(()=>{void loadFindings()},[loadFindings]);

 const addMatter=(matter:Matter)=>{setMatters(previous=>[matter,...previous]);if(matter.dbId)setSelectedMatter(matter.dbId)};
 const selected=matters.find(m=>m.dbId===selectedMatter);
 const currentTitle=useMemo(()=>nav.find(([id])=>id===view)?.[1]||"Cockpit",[view]);
 const configured=readiness?.readiness?.configured;
 const demo=readiness?.principal?.demo===true;
 const canPersist=Boolean(configured?.databaseConfigured&&portfolioMode==="database"&&!demo&&["LAWYER","APPROVER","ADMIN"].includes(readiness?.principal?.role||""));
 const sessionLabel=loading?"Checking controls…":demo?"Illustrative demonstration environment":readiness?.principal?`${readiness.principal.name||"Authenticated user"} · ${readiness.principal.role||"VIEWER"}`:"Control status unavailable";
 const statusLabel=loading?"Checking":demo?"Demo":readiness?.principal?"Protected":"Status unknown";

 return <div className="app-shell">
  <aside className="sidebar">
   <div className="brand"><div className="brand-mark">CT</div><div><strong>ContractTwin</strong><span>Commercial Legal Cockpit</span></div></div>
   <nav>{nav.map(([id,label])=><button key={id} className={view===id?"active":""} onClick={()=>setView(id)}>{label}</button>)}</nav>
   <div className="sidebar-foot"><small>Current matter</small><strong>{selected?selected.id:"None selected"}</strong><span>{selected?.customer||"Select a persistent matter"}</span>{selected&&<a href={`/matters/${selectedMatter}`} style={{color:"#c8d8e8",fontSize:11}}>Open matter workspace →</a>}</div>
  </aside>
  <main className="main">
   <header className="topbar"><div><span className="mobile-title">{currentTitle}</span><small>{sessionLabel}</small></div><div className="top-actions"><StatusBadge value={statusLabel}/>{selected&&<span className="matter-context">{selected.id} · {selected.customer}</span>}{readiness?.principal?.role==="ADMIN"&&<a className="secondary link-button" href="/admin">Admin controls</a>}</div></header>
   <div className="content">
    {demo&&<div className="notice"><strong>ILLUSTRATIVE DATA.</strong> All portfolio rows and browser-created matters in this environment are synthetic. Do not use them as evidence of a live agreement, workflow, or authorized decision.</div>}
    {portfolioMode==="error"&&<div className="notice"><strong>LIVE PORTFOLIO UNAVAILABLE.</strong> No illustrative portfolio data is shown in this session. {portfolioMessage}</div>}
    {view==="overview"&&<Overview matters={matters} onNavigate={setView} readiness={readiness}/>}
    {view==="matters"&&<Matters matters={matters} selected={selectedMatter} onSelect={setSelectedMatter}/>}
    {view==="intake"&&<Intake onCreated={addMatter} canPersist={canPersist} demo={demo}/>}
    {view==="documents"&&<Documents matters={matters} selectedMatter={selectedMatter} onMatterChange={setSelectedMatter} documents={documents} reload={loadDocuments}/>}
    {view==="risk"&&<RiskAnalyzer findings={findings} demo={demo}/>}
    {view==="economics"&&<Economics matters={matters} selectedMatter={selectedMatter} onMatterChange={setSelectedMatter} onSaved={onEconomicsSaved} onPreview={onEconomicsPreview}/>}
    {view==="economics"&&!loading&&<EoWaterfallPanel demo={demo} matterId={selectedMatter||null} refreshKey={eoRefresh.key} savedRunId={eoRefresh.savedRunId} previewOnly={eoRefresh.previewOnly}/>}
    {view==="approvals"&&<Approvals decisions={decisions} demo={demo}/>}
    {view==="governance"&&<Governance readiness={readiness} matters={matters} selectedMatter={selectedMatter} onMatterChange={setSelectedMatter}/>}
   </div>
  </main>
 </div>
}
