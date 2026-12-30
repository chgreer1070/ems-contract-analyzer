export type WithheldDetermination = {
  determination: string;
  reasonCode: string | null;
  reason: string | null;
  blockedBy: string[];
  citations: Array<{
    quote: string;
    originalFilename: string;
    section: string | null;
    sourceDocumentId: string | null;
    start: number | null;
    end: number | null;
    locationNote: string | null;
  }>;
};

const LABELS: Record<string, string> = {
  firm_period_duration: "Firm Period",
  forecast_reduction_flexibility: "Forecast flexibility",
  eo_inventory_valuation: "E&O inventory value",
  standard_materials_window: "Standard-materials window",
  unit_price: "Unit price",
};

const label = (name: string) => LABELS[name] ?? name;

/** Why each contract term was withheld: its reason code and the clause behind it. Not an approval. */
export function WithheldDeterminations({ items }: { items: WithheldDetermination[] }) {
  if (items.length === 0) return null;
  return (
    <div data-testid="forecast-scenario-withheld-terms" style={{ marginTop: 10, fontSize: 13 }}>
      <strong>Contract terms withheld</strong>
      {items.map((item) => (
        <div key={item.determination} data-testid={`forecast-scenario-withheld-${item.determination}`} style={{ marginTop: 6 }}>
          <div>
            {label(item.determination)}
            {item.reasonCode ? (
              <>
                {" · "}
                <code data-testid="forecast-scenario-reason-code">{item.reasonCode}</code>
              </>
            ) : null}
          </div>
          {item.reason ? <div>{item.reason}</div> : null}
          {item.blockedBy.length > 0 ? <div>{`Depends on: ${item.blockedBy.map(label).join(", ")}`}</div> : null}
          {item.citations.map((citation, index) => (
            <blockquote key={index} data-testid="forecast-scenario-withheld-quote" style={{ marginTop: 6 }}>
              {citation.quote}
              <footer>
                {citation.originalFilename}
                {citation.section ? ` · Section ${citation.section}` : ""}
                {citation.start !== null && citation.end !== null ? ` · characters ${citation.start}–${citation.end}` : ""}
                {citation.locationNote ? ` · ${citation.locationNote}` : ""}
              </footer>
            </blockquote>
          ))}
        </div>
      ))}
    </div>
  );
}
