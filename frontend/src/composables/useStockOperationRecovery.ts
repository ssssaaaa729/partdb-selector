import { computed, ref, watch } from 'vue';
import { api, ApiError } from '../api';
import type { StockMovementResult } from '../types';
import { forgetOperation, rememberOperation, sameOperation, savedOperations, validOperation,
  type SavedStockOperation } from './stockOperationStorage';

export interface RecoveryEntry {
  command: SavedStockOperation;
  status: StockMovementResult['status'];
  message: string;
  checkedAt: string | null;
}
const pendingMessage = '正在核实本次操作结果，请勿重复提交；当前未自动重发';

export function useStockOperationRecovery(partId: () => number, received: (result: StockMovementResult) => void) {
  const entries = ref<RecoveryEntry[]>([]);
  const checking = ref(false);
  const notice = ref('');
  const paused = ref('');
  const pendingRecordIds = computed(() => entries.value.filter(item => item.status === 'pending')
    .map(item => item.command.record_id));
  let run = () => {};

  function register(command: SavedStockOperation): void {
    if (command.part_id !== partId() || entries.value.some(item => item.command.operation_id === command.operation_id)) return;
    entries.value.push({ command, status: 'pending', message: pendingMessage, checkedAt: null });
  }
  function accept(result: StockMovementResult): void {
    const entry = entries.value.find(item => item.command.operation_id === result.operation_id);
    if (!entry || !sameOperation(entry.command, result) || !['pending', 'succeeded', 'rejected'].includes(result.status)) {
      throw new Error('操作结果与原命令不匹配，保留待确认保护');
    }
    if (entry.status !== 'pending') return; // Terminal notices cannot regress.
    entry.status = result.status;
    entry.checkedAt = new Date().toLocaleTimeString();
    entry.message = result.status === 'pending' ? pendingMessage
      : result.status === 'succeeded' && (!result.stock || result.stock.stock_stale)
        ? '操作已确认成功，库存余额尚未核实，请勿重复提交' : result.message;
    if (result.status === 'rejected' && result.confirmed_amount !== null && result.confirmed_amount !== undefined) {
      entry.message += `；本次实时校验确认可用 ${result.confirmed_amount} 个（${result.target_observed_at || '读取时间未提供'}），并非整个器件总量`;
    }
    if (result.status !== 'pending') forgetOperation(result.operation_id);
    received(result);
  }
  function abandon(id: string): void {
    // Only called for a definitive pre-send HTTP rejection, never for 404/5xx/timeouts.
    entries.value = entries.value.filter(item => item.command.operation_id !== id);
    forgetOperation(id);
  }

  watch(partId, (id, _old, onCleanup) => {
    let active = true;
    let inFlight = false;
    let resumeRequested = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let controller: AbortController | undefined;
    entries.value = [];
    checking.value = false;
    notice.value = '';
    for (const command of savedOperations(id)) register(command);

    function updatePause(): boolean {
      paused.value = document.hidden ? '页面不可见，已暂停核实；返回页面后继续'
        : navigator.onLine === false ? '当前离线，已暂停核实；重连后继续' : '';
      return !!paused.value;
    }
    async function poll(): Promise<void> {
      if (!active || inFlight || updatePause() || !Number.isSafeInteger(id) || id < 1) return;
      if (timer) clearTimeout(timer);
      inFlight = true;
      checking.value = true;
      notice.value = '';
      controller = new AbortController();
      const round = controller;
      async function read<T>(request: (signal: AbortSignal) => Promise<T>): Promise<T> {
        const child = new AbortController();
        const cancel = () => child.abort();
        round.signal.addEventListener('abort', cancel, { once: true });
        if (round.signal.aborted) child.abort();
        const timeout = setTimeout(cancel, 15000);
        try { return await request(child.signal); }
        finally { clearTimeout(timeout); round.signal.removeEventListener('abort', cancel); }
      }
      try {
        // Discovery restores other-client locks and records absent from today's lots.
        try {
          const discovered = await read(signal => api.getPendingStockOperations(id, signal));
          if (!active) return;
          for (const result of discovered) {
            if (validOperation(result) && result.part_id === id && result.status === 'pending') {
              const known = entries.value.find(item => item.command.operation_id === result.operation_id);
              if (known && (known.status !== 'pending' || !sameOperation(known.command, result))) continue;
              register(result);
              if (!rememberOperation(result)) notice.value = '浏览器无法保存恢复信息；服务端待确认保护仍有效，请保留操作标识';
            }
          }
        } catch {
          if (!active) return;
          notice.value = '待确认操作发现暂不可用；保留已有保护，不代表本次未执行';
        }
        // Bounded parallel workers, each request has its own budget. A slow
        // first operation cannot consume the timeout of every later operation.
        const pending = entries.value.filter(entry => entry.status === 'pending');
        let cursor = 0;
        async function worker(): Promise<void> {
          while (active && !round.signal.aborted) {
            const entry = pending[cursor++];
            if (!entry) return;
            try {
              const result = await read(signal => api.getStockOperation(entry.command.operation_id, signal));
              if (!active || round.signal.aborted) return;
              accept(result);
            } catch (error) {
              if (!active || round.signal.aborted) return;
              entry.message = error instanceof ApiError && error.status === 404
                ? `${pendingMessage}。服务端暂未找到此标识，不能据此确认未执行，请保留标识联系维护者`
                : `${pendingMessage}。暂时无法取得可信结果，请稍后继续核实`;
            }
          }
        }
        await Promise.all(Array.from({ length: Math.min(3, pending.length) }, () => worker()));
      } finally {
        inFlight = false;
        if (active) {
          checking.value = false;
          updatePause();
          if (!paused.value) timer = setTimeout(() => void poll(), resumeRequested ? 0 : 10000);
          resumeRequested = false;
        }
      }
    }
    function resume(): void {
      if (timer) clearTimeout(timer);
      timer = undefined;
      if (updatePause()) controller?.abort();
      else if (inFlight) resumeRequested = true;
      else void poll();
    }
    function storageChanged(): void {
      for (const command of savedOperations(id)) register(command);
      resume();
    }
    run = () => { if (inFlight) resumeRequested = true; else void poll(); };
    document.addEventListener('visibilitychange', resume);
    window.addEventListener('online', resume);
    window.addEventListener('offline', resume);
    window.addEventListener('storage', storageChanged);
    onCleanup(() => {
      active = false;
      if (timer) clearTimeout(timer);
      controller?.abort();
      document.removeEventListener('visibilitychange', resume);
      window.removeEventListener('online', resume);
      window.removeEventListener('offline', resume);
      window.removeEventListener('storage', storageChanged);
    });
    void poll();
  }, { immediate: true });

  return { entries, checking, notice, paused, pendingRecordIds, register, accept, abandon, retry: () => run() };
}
