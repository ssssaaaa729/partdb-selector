import { computed, reactive } from 'vue';
import type { PartSummary } from '../types';

export interface CompareItem {
  id: number;
  name: string;
  mpn: string;
}

const STORAGE_KEY = 'partdb-selector-compare-v1';
const MAX_COMPARE = 4;

function readStored(): CompareItem[] {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item) => item && typeof item.id === 'number' && typeof item.name === 'string')
      .slice(0, MAX_COMPARE)
      .map((item) => ({ id: item.id, name: item.name, mpn: typeof item.mpn === 'string' ? item.mpn : '' }));
  } catch {
    return [];
  }
}

const items = reactive<CompareItem[]>(readStored());
const count = computed(() => items.length);

function persist(): void {
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(items));
  } catch {
    // Compare selection is a convenience only; ignore storage failures.
  }
}

function has(id: number): boolean {
  return items.some((item) => item.id === id);
}

function add(part: Pick<PartSummary, 'id' | 'name' | 'mpn'>): { ok: boolean; reason?: string } {
  if (has(part.id)) return { ok: true };
  if (items.length >= MAX_COMPARE) return { ok: false, reason: `最多同时对比 ${MAX_COMPARE} 个器件` };
  items.push({ id: part.id, name: part.name, mpn: part.mpn || '' });
  persist();
  return { ok: true };
}

function remove(id: number): void {
  const index = items.findIndex((item) => item.id === id);
  if (index >= 0) {
    items.splice(index, 1);
    persist();
  }
}

function toggle(part: Pick<PartSummary, 'id' | 'name' | 'mpn'>): { ok: boolean; reason?: string } {
  if (has(part.id)) {
    remove(part.id);
    return { ok: true };
  }
  return add(part);
}

function clear(): void {
  items.splice(0, items.length);
  persist();
}

export function useCompare() {
  return { items, count, has, add, remove, toggle, clear, max: MAX_COMPARE };
}
