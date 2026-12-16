import { reactive } from 'vue';
import { api } from '../api';
import type { MetaResponse } from '../types';

interface MetaState {
  data: MetaResponse | null;
  loading: boolean;
  error: string;
  loaded: boolean;
}

export const metaState = reactive<MetaState>({
  data: null,
  loading: false,
  error: '',
  loaded: false,
});

let inFlight: Promise<MetaResponse> | null = null;

export async function loadMeta(force = false): Promise<MetaResponse> {
  if (metaState.loaded && metaState.data && !force) return metaState.data;
  if (inFlight) return inFlight;
  metaState.loading = true;
  metaState.error = '';
  inFlight = api
    .getMeta()
    .then((data) => {
      metaState.data = data;
      metaState.loaded = true;
      return data;
    })
    .catch((error: unknown) => {
      metaState.error = error instanceof Error ? error.message : '读取站点信息失败';
      throw error;
    })
    .finally(() => {
      metaState.loading = false;
      inFlight = null;
    });
  return inFlight;
}

let pollTimer: ReturnType<typeof setInterval> | null = null;

function refreshVisibleMeta(): void {
  if (document.visibilityState === 'visible') {
    loadMeta(true).catch(() => {
      // Keep the last known status visible if a status request fails.
    });
  }
}

export function startMetaPolling(): void {
  if (pollTimer !== null) return;
  pollTimer = setInterval(refreshVisibleMeta, 15_000);
  document.addEventListener('visibilitychange', refreshVisibleMeta);
}

export function stopMetaPolling(): void {
  if (pollTimer === null) return;
  clearInterval(pollTimer);
  pollTimer = null;
  document.removeEventListener('visibilitychange', refreshVisibleMeta);
}
