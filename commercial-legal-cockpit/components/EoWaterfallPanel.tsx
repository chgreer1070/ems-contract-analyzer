"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { eoWaterfallAsOf, eoWaterfallSteps, type EoWaterfallStep } from "@/lib/fixtures/eoWaterfall";

type Bar = EoWaterfallStep & { top: number; bottom: number };

const money = (n: number) => `$${(n / 1_000_000).toFixed(1)}M`;
const tickLabel = (n: number) => `$${Math.round(n / 1_000_000)}M`;

function buildBars(steps: EoWaterfallStep[]): Bar[] {
  let running = 0;
  return steps.map(step => {
    if (step.kind === "total") { running = step.amount; return { ...step, top: step.amount, bottom: 0 }; }
    if (step.kind === "reduction") { const top = running; running -= step.amount; return { ...step, top, bottom: running }; }
    return { ...step, top: step.amount, bottom: 0 };
  });
}

export default function EoWaterfallPanel() {
  const bars = useMemo(() => buildBars(eoWaterfallSteps), []);
  const step = 5_000_000;
  const max = Math.ceil((Math.max(...bars.map(b => b.top)) * 1.08) / step) * step;
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const buttonRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const selected = bars.find(b => b.id === selectedId) || null;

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
  const ticks = Array.from({ length: max / step + 1 }, (_, i) => i * step);

  return <section className="panel eo-panel" aria-labelledby="eo-waterfall-title">
    <div className="page-title">
      <div>
        <div className="eyebrow">ILLUSTRATIVE DATA.</div>
        <h2 id="eo-waterfall-title">E&amp;O inventory waterfall</h2>
        <p>Steps from total excess and obsolete inventory to the residual amount that remains supplier risk. Select a bar to view the governing clause reference.</p>
      </div>
      <div className="eo-summary"><span>Residual Flex risk</span><strong>{money(bars[bars.length - 1].amount)}</strong><small>{Math.round((bars[bars.length - 1].amount / bars[0].amount) * 100)}% of total E&amp;O</small></div>
    </div>
    <div className="notice"><strong>Not for reliance.</strong> Amounts and clause references are invented for this prototype. Do not rely on them until a lawyer validates the source agreement and interpretation.</div>
    <div className="eo-chart" role="group" aria-label="E&amp;O inventory waterfall, illustrative amounts in US dollars">
      <div className="eo-axis" aria-hidden="true">{ticks.slice().reverse().map(t => <span key={t}>{tickLabel(t)}</span>)}</div>
      <div className="eo-plot">
        <div className="eo-grid" aria-hidden="true">{ticks.map(t => <div key={t} style={{ bottom: pct(t) }} />)}</div>
        {bars.map((bar, i) => {
          const isSel = bar.id === selectedId;
          const sign = bar.kind === "reduction" ? "−" : "";
          return <div className="eo-col" key={bar.id}>
            <div className="eo-track">
              {i > 0 && <div className="eo-connector" aria-hidden="true" style={{ bottom: pct(bar.top) }} />}
              <button
                ref={el => { buttonRefs.current[bar.id] = el; }}
                type="button"
                className={`eo-bar eo-${bar.kind}${isSel ? " selected" : ""}`}
                style={{ bottom: pct(bar.bottom), height: pct(bar.top - bar.bottom) }}
                aria-pressed={isSel}
                aria-controls="eo-waterfall-detail"
                aria-label={`${bar.label}: ${sign}${money(bar.amount)}. ${isSel ? "Selected." : "Show clause detail."}`}
                onClick={() => setSelectedId(isSel ? null : bar.id)}
                onKeyDown={e => onBarKey(e, i)}
              >
                <span className="eo-bar-value">{sign}{money(bar.amount)}</span>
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
          <div className="eyebrow">SOURCE CLAUSE · ILLUSTRATIVE</div>
          <h3>{selected.label} <span>{selected.kind === "reduction" ? "−" : ""}{money(selected.amount)}</span></h3>
          <p><strong>{selected.clauseRef}.</strong> {selected.explanation}</p>
        </div>
        <button type="button" className="secondary" onClick={close}>Close detail</button>
      </div> : <p className="eo-hint">{eoWaterfallAsOf}. Use Tab and the arrow keys to move between bars, and Enter to open a clause detail.</p>}
    </div>
  </section>;
}
