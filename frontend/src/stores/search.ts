import type { FilterDrafts, SearchResponse } from '../types';

export type SortKey = 'name' | 'stock_desc' | 'stock_asc' | 'updated_desc';
export interface SearchState {
  q: string;
  category: number | null;
  footprint: number | null;
  stock: boolean;
  drafts: FilterDrafts;
  sort: SortKey;
  page: number;
  pageSize: number;
}

type Query = Record<string, unknown>;
function first(value: unknown): string {
  if (typeof value === 'string') return value;
  return Array.isArray(value) && typeof value[0] === 'string' ? value[0] : '';
}
function positive(value: unknown, fallback: number): number {
  const parsed = Number(first(value));
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : fallback;
}
function readDrafts(value: unknown): FilterDrafts {
  try {
    const parsed: unknown = JSON.parse(first(value) || '{}');
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const result: FilterDrafts = Object.create(null);
    for (const [name, raw] of Object.entries(parsed)) {
      if (!raw || typeof raw !== 'object' || Array.isArray(raw)) continue;
      const draft = raw as Record<string, unknown>;
      // Rebuild whitelisted fields instead of accepting arbitrary URL objects.
      result[name] = {
        ...(typeof draft.min === 'number' && Number.isFinite(draft.min) ? { min: draft.min } : {}),
        ...(typeof draft.max === 'number' && Number.isFinite(draft.max) ? { max: draft.max } : {}),
        text: typeof draft.text === 'string' ? draft.text : '',
        values: Array.isArray(draft.values) && draft.values.every((v) => typeof v === 'string')
          ? draft.values as string[] : [],
      };
    }
    return result;
  } catch { return {}; }
}
export function readSearchQuery(query: Query): SearchState {
  const sort = first(query.sort);
  return { q: first(query.q), category: positive(query.category, 0) || null,
    footprint: positive(query.footprint, 0) || null, stock: first(query.stock) === '1',
    drafts: readDrafts(query.filters),
    sort: ['name', 'stock_desc', 'stock_asc', 'updated_desc'].includes(sort) ? sort as SortKey : 'name',
    page: positive(query.page, 1), pageSize: Math.min(positive(query.page_size, 12), 100) };
}
export function searchQuery(state: SearchState): Record<string, string> {
  const query: Record<string, string> = {};
  if (state.q.trim()) query.q = state.q.trim();
  if (state.category !== null) query.category = String(state.category);
  if (state.footprint !== null) query.footprint = String(state.footprint);
  if (state.stock) query.stock = '1';
  // Canonical URL keys must not depend on object insertion order or empty UI drafts.
  const filters: Record<string, unknown> = Object.create(null);
  for (const name of Object.keys(state.drafts).sort()) {
    const draft = state.drafts[name];
    const value = {
      ...(draft.min !== undefined ? { min: draft.min } : {}),
      ...(draft.max !== undefined ? { max: draft.max } : {}),
      ...(draft.values?.length ? { values: [...draft.values].sort() } : {}),
      ...(draft.text ? { text: draft.text } : {}),
    };
    if (Object.keys(value).length) filters[name] = value;
  }
  if (Object.keys(filters).length) query.filters = JSON.stringify(filters);
  if (state.sort !== 'name') query.sort = state.sort;
  if (state.page !== 1) query.page = String(state.page);
  if (state.pageSize !== 12) query.page_size = String(state.pageSize);
  return query;
}
export function searchKey(state: SearchState): string { return JSON.stringify(searchQuery(state)); }

interface CachedSearch { response: SearchResponse; scrollTop: number; }
const cache = new Map<string, CachedSearch>();
export function cachedSearch(key: string): CachedSearch | undefined { return cache.get(key); }
export function saveSearch(key: string, response: SearchResponse, scrollTop: number): void {
  cache.delete(key);
  cache.set(key, { response, scrollTop });
  if (cache.size > 12) cache.delete(cache.keys().next().value!);
}
