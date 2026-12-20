// A slice is an indivisible USD cost basis. Split partial overlaps and recoveries
// before import. Identity and recovery evidence come from the matter reviewer.
export type InventoryReconciliation = {
  version: "inventory-slices.v1";
  ledger: string;
  grossStock: number;
  grossNcnr: number;
  overlap: number;
  recovered: number;
  net: number;
};

type Reconciliation =
  | { ok: false; error: string }
  | { ok: true; inventoryOnHand: number; ncnrExposure: number; evidence: InventoryReconciliation | null };

// Convert decimal digits rather than comparing floating-point sums.
// Below 2^45 dollars each cent has a distinct binary64 representation.
const LIMIT = 2 ** 45 * 100;
export function usdCents(value: unknown): number | null {
  if (typeof value !== "string" && typeof value !== "number") return null;
  const parts = /^(\d{1,14})(?:\.(\d{1,2}))?$/.exec(String(value));
  if (!parts) return null;
  const cents = Number(parts[1]) * 100 + Number((parts[2] || "").padEnd(2, "0"));
  return cents < LIMIT ? cents : null;
}

export function reconcileInventory(grossStock: number, grossNcnr: number, ledger: unknown): Reconciliation {
  const stockTarget = usdCents(grossStock);
  const ncnrTarget = usdCents(grossNcnr);
  if (stockTarget === null || ncnrTarget === null || stockTarget + ncnrTarget >= LIMIT) {
    return { ok: false, error: "Use nonnegative USD amounts with at most two decimals and combined inventory below 2^45 USD." };
  }
  if (ledger == null || (typeof ledger === "string" && !ledger.trim())) {
    if (!stockTarget && !ncnrTarget) return { ok: true, inventoryOnHand: 0, ncnrExposure: 0, evidence: null };
    return { ok: false, error: "Supply the inventory ledger to reconcile stock, NCNR and prior recoveries." };
  }
  if (typeof ledger !== "string" || ledger.length > 1_000_000) {
    return { ok: false, error: "Supply inventory ledger text of at most 1,000,000 characters." };
  }
  const slices = new Map<string, { cents: number; paid: boolean; stock: boolean; ncnr: boolean }>();
  const gross = { stock: 0, ncnr: 0 };
  for (const [index, line] of ledger.split(/\r?\n/).entries()) {
    if (!line.trim()) continue;
    const fields = line.split(",").map(field => field.trim());
    const [id, source, amount, status] = fields;
    const cents = usdCents(amount);
    if (fields.length !== 4 || !/^[A-Za-z0-9._:-]{1,80}$/.test(id) ||
        (source !== "stock" && source !== "ncnr") || !cents || (status !== "open" && status !== "recovered")) {
      return { ok: false, error: `Invalid inventory row ${index + 1}. Use ID,stock or ncnr,positive USD,open or recovered.` };
    }
    const key = id.toUpperCase();
    const paid = status === "recovered";
    const slice = slices.get(key) ?? { cents, paid, stock: false, ncnr: false };
    if (slice[source] || slice.cents !== cents || slice.paid !== paid) {
      return { ok: false, error: `Duplicate or conflicting inventory row ${index + 1}. Split partial overlaps into separate IDs.` };
    }
    slice[source] = true;
    slices.set(key, slice);
    gross[source] += cents;
    if (gross.stock > stockTarget || gross.ncnr > ncnrTarget) {
      return { ok: false, error: "Ledger exceeds the stated stock or NCNR total." };
    }
  }
  if (gross.stock !== stockTarget || gross.ncnr !== ncnrTarget) {
    return { ok: false, error: "Ledger must match both gross inventory and gross NCNR totals." };
  }
  let stock = 0, ncnr = 0, overlap = 0, recovered = 0;
  for (const slice of slices.values()) {
    if (slice.stock && slice.ncnr) overlap += slice.cents;
    if (slice.paid) recovered += slice.cents;
    else if (slice.stock) stock += slice.cents;
    else ncnr += slice.cents;
  }
  return {
    ok: true, inventoryOnHand: stock / 100, ncnrExposure: ncnr / 100,
    evidence: { version: "inventory-slices.v1", ledger, grossStock, grossNcnr,
      overlap: overlap / 100, recovered: recovered / 100, net: (stock + ncnr) / 100 }
  };
}
