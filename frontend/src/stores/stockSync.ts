import type { PartStock, PartSummary } from '../types';

// Small in-memory bridge only: no timers, write commands or second balance ledger.
// Revisions order observations, never the amount (returns can increase stock).
const observations = new Map<number, PartStock>();
const visited = new Set<number>();
let epoch = 0;

export function rememberStock(stock: PartStock): void {
  const previous = observations.get(stock.id);
  if (previous && BigInt(stock.stock_revision) < BigInt(previous.stock_revision)) return;
  observations.set(stock.id, stock);
  epoch++;
}

export function stockEpoch(): number { return epoch; }
export function visitPart(id: number): void {
  if (Number.isSafeInteger(id) && id > 0) visited.add(id);
}
export function partsToRefresh(): number[] { return [...visited]; }
export function acknowledgeParts(ids: number[]): void {
  for (const id of ids) visited.delete(id);
}

// Used only for explicitly stale fallback cards. Server owns membership/order/total.
export function retainConfirmedStock(items: PartSummary[], revision?: string): PartSummary[] {
  const watermark = revision === undefined ? null : BigInt(revision);
  return items.map((item) => {
    const stock = observations.get(item.id);
    if (!stock || (watermark !== null && BigInt(stock.stock_revision) <= watermark)) return item;
    return { ...item, stock: stock.stock, stock_source: stock.stock_source,
      stock_state: stock.stock_state, has_unknown_stock: stock.has_unknown_stock,
      locations: stock.locations };
  });
}
