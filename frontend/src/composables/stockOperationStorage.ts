import type { StockMovementCommand } from '../types';

export interface SavedStockOperation extends StockMovementCommand { part_id: number }
const prefix = 'selector.stock-operation.v1.';

export function validOperation(value: unknown): value is SavedStockOperation {
  if (!value || typeof value !== 'object') return false;
  const item = value as SavedStockOperation;
  return /^[A-Za-z0-9_-]{16,80}$/.test(item.operation_id)
    && Number.isSafeInteger(item.part_id) && item.part_id > 0
    && Number.isSafeInteger(item.record_id) && item.record_id > 0
    && Number.isSafeInteger(item.quantity) && item.quantity > 0
    && ['take', 'return'].includes(item.direction);
}

// One key per operation prevents different tabs from overwriting a shared array.
// Only command identity is stored, never an inventory balance or credentials.
export function rememberOperation(item: SavedStockOperation): boolean {
  try {
    const value: SavedStockOperation = { operation_id: item.operation_id, part_id: item.part_id,
      record_id: item.record_id, direction: item.direction, quantity: item.quantity };
    localStorage.setItem(prefix + item.operation_id, JSON.stringify(value));
    return true;
  } catch { return false; }
}

export function forgetOperation(id: string): void {
  try { localStorage.removeItem(prefix + id); } catch { /* Server protection remains authoritative. */ }
}

export function savedOperations(partId: number): SavedStockOperation[] {
  const items: SavedStockOperation[] = [];
  try {
    for (let index = 0; index < localStorage.length; index++) {
      const key = localStorage.key(index);
      if (!key?.startsWith(prefix)) continue;
      try {
        const item: unknown = JSON.parse(localStorage.getItem(key) || 'null');
        if (validOperation(item) && item.part_id === partId && key === prefix + item.operation_id) items.push(item);
      } catch { /* Do not turn malformed local data into commands. */ }
    }
  } catch { /* Server discovery still restores record protection. */ }
  return items;
}

export function sameOperation(left: SavedStockOperation, right: SavedStockOperation): boolean {
  return left.operation_id === right.operation_id && left.part_id === right.part_id
    && left.record_id === right.record_id && left.direction === right.direction && left.quantity === right.quantity;
}
