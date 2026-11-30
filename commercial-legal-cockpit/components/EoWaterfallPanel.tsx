"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { NOT_DETERMINABLE, type EoStep, type EoWaterfall } from "@/lib/eoWaterfall";
import { illustrativeEoWaterfall } from "@/lib/fixtures/eoWaterfall";

type Bar = EoStep & { top: number; bottom: number; placeholder: boolean };
type Props = {
  /** Demo sessions cannot read persistent matters and fall back to the illustrative fixture. */
  demo: boolean;
  /** Persistent matter id. When set without `waterfall`, the panel loads it from the API. */
  matterId?: string | null;
  /** Pre-derived waterfall, for callers that already hold the matter's records. */
  waterfall?: EoWaterfall | null;
  className?: string;
};

const money = (n: number) => `$${(n / 1_000_000).toFixed(1)}M`;
const tickLabel = (n: number) => `$${Math.round(n / 1_000_000)}M`;
const STEP = 5_000_000;

function buildBars(steps: EoStep[]): Bar[] {
  let running: number | null = null;
  return steps.map(step => {
    if (step.amount === null) {
      const level = running ?? 0;
      return { ...step, top: level, bottom: level, placeholder: true };
    }
    if (step.kind === "total") { running = step.amount; return { ...step, top: step.amount, bottom: 0, placeholder: false }; }
    if (step.kind === "reduction") {
      const top: number = running ?? step.amount;
      running = Math.max(0, top - step.amount);
      return { ...step, top, bottom: running, placeholder: false };
    }
    return { ...step, top: step.amount, bottom: 0, placeholder: false };
  });
}

export default function EoWaterfallPanel({ demo, matterId, waterfall, className }: Props) {
  const [loaded, setLoaded] = useState<{ id: string; data: EoWaterfall | null; error: string } | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const buttonRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  useEffect(() => {
    if (demo || waterfall || !matterId) return;
    let active = true;
    setLoaded(null);
    void (async () => {
      try {
        const r = await fetch(`/api/matters/${encodeURIComponent(matterId)}/eo-waterfall`, { cache: "no-store" });
        const j = await r.json().catch(() => ({}));
        if (!active) return;
        if (!r.ok) setLoaded({ id: matterId, data: null, error: j.error || "The E&O waterfall could not be loaded." });
        else setLoaded({ id: matterId, data: j.waterfall, error: "" });
      } catch { if (active) setLoaded({ id: matterId, data: null, error: "The E&O waterfall could not be loaded." }); }
    })();
    return () => { active = false; };
  }, [demo, matterId, waterfall]);

  useEffect(() => { setSelectedId(null); }, [matterId, demo]);

  const data: EoWaterfall | null = demo ? illustrativeEoWaterfall : waterfall ?? (loaded && loaded.id === matterId ? loaded.data : null);
  const illustrative = data?.source === "illustrative";
  const bars = useMemo(() => data ? buildBars(data.steps) : [], [data]);
  const known = bars.map(b => b.top).filter(n => n > 0);
  const max = Math.max(STEP, Math.ceil((Math.max(0, ...known) * 1.08) / STEP) * STEP);
  const ticks = Array.from({ length: max / STEP + 1 }, (_, i) => i * STEP);
  const selected = bars.find(b => b.id === selectedId) || null;
  const total = bars.find(b => b.id === "total")?.amount ?? null;
  const residual = bars.find(b => b.id === "flex-risk")?.amount ?? null;

  const close = () => { const id = selectedId; setSelectedId(null); if (id) buttonRefs.current[id]?.focus(); };
  useEffect(() => {
    if (!selectedId) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  const onBarKey = (e: React.KeyboardEvent, index: number) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    const next = bars[(index + (e.key === "ArrowRight" ? 1 : bars.length - 1)) % bars.length];
    buttonRefs.current[next.id]?.focus();
  };
  const pct = (n: number) => `${(n / max) * 100}%`;
  const signed = (b: EoStep) => b.amount === null ? NOT_DETERMINABLE : `${b.kind === "reduction" ? "−" : ""}${money(b.amount)}`;

  const header = <div className="page-title">
    <div>
      <div className="eyebrow">{illustrative ? "ILLUSTRATIVE DATA." : "MATTER SOURCE RECORDS"}</div>
      <h2 id="eo-waterfall-title">E&amp;O inventory waterfall</h2>
      <p>{illustrative
        ? "Steps from total excess and obsolete inventory to the residual amount that remains supplier risk. Select a bar to view the governing clause reference."
        : "Derived from this matter's persisted economics run and contract terms. Figures without a source record are not estimated."}</p>
    </div>
    {data && <div className="eo-summary"><span>Residual Flex risk</span><strong>{residual === null ? "Not determinable" : money(residual)}</strong><small>{residual !== null && total ? `${Math.round((residual / total) * 100)}% of total E&O` : "From sources"}</small></div>}
  </div>;

  let body: React.ReactNode;
  if (!demo && !matterId && !waterfall) body = <p className="eo-hint">Select a persistent matter to view its E&amp;O waterfall.</p>;
  else if (!data && loaded?.error) body = <div className="notice">{loaded.error}</div>;
  else if (!data) body = <p className="eo-hint" role="status">Loading matter source records…</p>;
  else body = <>
    <div className="notice"><strong>{illustrative ? "Not for reliance." : "Validate before relying."}</strong> {illustrative
      ? "Amounts and clause references are invented for this prototype. Do not rely on them until a lawyer validates the source agreement and interpretation."
      : "Do not rely on these figures until a lawyer validates the source agreement, the economics inputs and the interpretation."}</div>
    {data.basis && <p className="eo-basis">Basis: economics run {data.basis.economicsRunId.slice(0, 8)}{data.basis.agreementVersion ? ` · ${data.basis.agreementVersion}` : " · Legacy unbound run"} · {data.basis.reviewStatus}{data.basis.authoritative ? " · Authoritative" : ""}{data.basis.formulaVersion ? ` · ${data.basis.formulaVersion}` : ""}</p>}
    {data.warnings.length > 0 && <ul className="eo-warnings">{data.warnings.map(w => <li key={w}>{w}</li>)}</ul>}
    <div className={`eo-chart${known.length ? "" : " eo-empty"}`} role="group" aria-label={`E&O inventory waterfall, ${illustrative ? "illustrative" : "matter"} amounts in US dollars`}>
      <div className="eo-axis" aria-hidden="true">{ticks.slice().reverse().map(t => <span key={t}>{tickLabel(t)}</span>)}</div>
      <div className="eo-plot">
        <div className="eo-grid" aria-hidden="true">{ticks.map(t => <div key={t} style={{ bottom: pct(t) }} />)}</div>
        {bars.map((bar, i) => {
          const isSel = bar.id === selectedId;
          return <div className="eo-col" key={bar.id}>
            <div className="eo-track">
              {i > 0 && !bar.placeholder && bars[i - 1].top > 0 && <div className="eo-connector" aria-hidden="true" style={{ bottom: pct(bar.top) }} />}
              <button
                ref={el => { buttonRefs.current[bar.id] = el; }}
                type="button"
                className={`eo-bar eo-${bar.kind}${bar.placeholder ? " eo-unknown" : ""}${isSel ? " selected" : ""}`}
                style={bar.placeholder ? { bottom: pct(bar.bottom) } : { bottom: pct(bar.bottom), height: pct(bar.top - bar.bottom) }}
                aria-pressed={isSel}
                aria-controls="eo-waterfall-detail"
                aria-label={`${bar.label}: ${signed(bar)}. ${isSel ? "Selected." : "Show clause detail."}`}
                onClick={() => setSelectedId(isSel ? null : bar.id)}
                onKeyDown={e => onBarKey(e, i)}
              >
                <span className={`eo-bar-value${bar.placeholder ? " eo-nd" : ""}`}>{bar.placeholder ? NOT_DETERMINABLE : signed(bar)}</span>
              </button>
            </div>
            <div className="eo-label">{bar.label}</div>
          </div>;
        })}
      </div>
    </div>
    <div id="eo-waterfall-detail" aria-live="polite">
      {selected ? <div className="eo-detail" role="region" aria-label={`${selected.label} clause detail`}>
        <div>
          <div className="eyebrow">{illustrative ? "SOURCE CLAUSE · ILLUSTRATIVE" : "SOURCE CLAUSE"}</div>
          <h3>{selected.label} <span>{signed(selected)}</span></h3>
          <p>{selected.clauseRef
            ? <><strong>{selected.clauseRef.label}.</strong> {!illustrative && <span className="eo-status">{selected.clauseRef.source === "term" ? "Contract term" : "Finding"} · {selected.clauseRef.clauseFamily} · {selected.clauseRef.reviewStatus}</span>} </>
            : <><strong>No source clause located.</strong> </>}
            {selected.explanation}</p>
        </div>
        <button type="button" className="secondary" onClick={close}>Close detail</button>
      </div> : <p className="eo-hint">{illustrative ? "Illustrative scenario, not tied to a matter." : data.basis ? "Amounts come from the selected economics run." : "No economics run is available for this matter."} Use Tab and the arrow keys to move between bars, and Enter to open a clause detail.</p>}
    </div>
  </>;

  return <section className={`panel eo-panel${className ? ` ${className}` : ""}`} aria-labelledby="eo-waterfall-title">{header}{body}</section>;
}
