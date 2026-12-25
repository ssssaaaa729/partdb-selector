import type {
  CategoryNode,
  FilterCriterion,
  FiltersResponse,
  FootprintRef,
  MetaResponse,
  PartDetail,
  PartStock,
  SearchRequest,
  SearchResponse,
  StockHistoryItem,
  StockMovementCommand,
  StockMovementResult,
} from './types';

const API_BASE = (import.meta.env.VITE_API_BASE || '/api').replace(/\/+$/, '');

export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {});
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  let response: Response;
  try {
    response = await fetch(API_BASE + path, {
      ...init,
      headers,
      credentials: 'same-origin',
    });
  } catch {
    throw new ApiError('查询站暂时连不上服务，请稍后重试。', 0);
  }
  if (!response.ok) {
    let message = response.status === 401
      ? '需要实验室访问凭证：请刷新页面，在浏览器弹出的登录框里输入分配的账号和口令。'
      : `请求失败（${response.status}）`;
    let code: string | undefined;
    try {
      const payload = await response.json();
      const detail = payload?.detail;
      if (typeof detail === 'string') {
        message = detail;
      } else if (detail && typeof detail === 'object') {
        if (typeof detail.message === 'string') message = detail.message;
        if (typeof detail.code === 'string') code = detail.code;
      }
    } catch {
      // Keep the coarse, safe message.
    }
    throw new ApiError(message, response.status, code);
  }
  return (await response.json()) as T;
}

export const api = {
  getMeta(): Promise<MetaResponse> {
    return request('/meta');
  },
  getCategories(): Promise<CategoryNode[]> {
    return request('/categories');
  },
  getFootprints(): Promise<FootprintRef[]> {
    return request('/footprints');
  },
  getFilters(categoryId: number): Promise<FiltersResponse> {
    return request(`/filters?category_id=${encodeURIComponent(categoryId)}`);
  },
  searchParts(body: SearchRequest, stock: 'live' | 'preview' | 'refresh' = 'live', signal?: AbortSignal): Promise<SearchResponse> {
    return request(stock === 'live' ? '/parts/search' : `/parts/search?stock=${stock}`, {
      method: 'POST',
      body: JSON.stringify(body),
      signal,
    });
  },
  async submitStockMovement(partId: number, command: StockMovementCommand): Promise<StockMovementResult> {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      return await request<StockMovementResult>(`/parts/${partId}/stock-movements`, {
        method: 'POST',
        headers: { 'X-Selector-Stock-Command': '1' },
        signal: controller.signal,
        body: JSON.stringify(command),
      });
    } finally { clearTimeout(timeout); }
  },
  getStockOperation(operationId: string, signal?: AbortSignal): Promise<StockMovementResult> {
    return request(`/stock-operations/${encodeURIComponent(operationId)}`, { cache: 'no-store', signal });
  },
  getPendingStockOperations(partId: number, signal?: AbortSignal): Promise<StockMovementResult[]> {
    return request(`/parts/${partId}/stock-operations`, { cache: 'no-store', signal });
  },
  getStockHistory(limit = 200): Promise<StockHistoryItem[]> {
    return request(`/stock-history?limit=${encodeURIComponent(limit)}`, { cache: 'no-store' });
  },
  getPartStock(partId: number): Promise<PartStock> {
    return request(`/parts/${partId}/stock`);
  },
  getPart(partId: number): Promise<PartDetail> {
    return request(`/parts/${partId}`);
  },
};

export type { FilterCriterion };
