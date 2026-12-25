<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { api } from '../api';
import type { StockHistoryItem } from '../types';

const items = ref<StockHistoryItem[]>([]);
const loading = ref(true);
const error = ref('');
const loadedAt = ref<Date | null>(null);

function formatTime(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN');
}

function directionLabel(item: StockHistoryItem): string {
  return item.direction === 'take' ? '取用' : '归还';
}

function statusLabel(item: StockHistoryItem): string {
  if (item.status === 'succeeded') return '成功';
  if (item.status === 'rejected') return '未执行';
  return '待确认';
}

function summary(item: StockHistoryItem): string {
  const location = item.location || '未知位置';
  const name = item.part_name || `器件 #${item.part_id}`;
  return `${directionLabel(item)}${location}位置的${name}器件${item.quantity}个`;
}

async function loadHistory(): Promise<void> {
  loading.value = true;
  error.value = '';
  try {
    items.value = await api.getStockHistory();
    loadedAt.value = new Date();
  } catch (err) {
    error.value = err instanceof Error ? err.message : '读取历史记录失败';
  } finally {
    loading.value = false;
  }
}

onMounted(loadHistory);
</script>

<template>
  <main class="container history-page">
    <div class="history-page__head">
      <div>
        <span class="eyebrow">STOCK HISTORY</span>
        <h1>历史记录</h1>
        <p class="muted">这里展示通过本站完成的取用和归还记录，包含操作标识。</p>
      </div>
      <button type="button" class="history-refresh" :disabled="loading" @click="loadHistory">
        {{ loading ? '读取中…' : '刷新' }}
      </button>
    </div>

    <div v-if="error" class="history-error" role="alert">
      {{ error }}
      <button type="button" @click="loadHistory">重试</button>
    </div>
    <div v-else-if="loading" class="history-empty">正在读取历史记录…</div>
    <div v-else-if="!items.length" class="history-empty">暂无取用或归还记录。</div>
    <div v-else class="history-list">
      <article
        v-for="item in items"
        :key="item.operation_id"
        class="history-entry"
        :data-operation-status="item.status"
      >
        <div class="history-entry__main">
          <span class="history-entry__direction" :class="`is-${item.direction}`">{{ directionLabel(item) }}</span>
          <strong>{{ summary(item) }}</strong>
          <span class="history-entry__status" :class="`is-${item.status}`">{{ statusLabel(item) }}</span>
        </div>
        <dl class="history-entry__meta">
          <div><dt>时间</dt><dd>{{ formatTime(item.updated_at) }}</dd></div>
          <div><dt>器件</dt><dd><router-link :to="{ name: 'part', params: { id: item.part_id } }">器件 #{{ item.part_id }}</router-link></dd></div>
          <div v-if="item.before_amount !== null && item.after_amount !== null">
            <dt>数量变化</dt><dd>{{ item.before_amount }} → {{ item.after_amount }}</dd>
          </div>
          <div class="history-entry__id"><dt>操作标识</dt><dd><code>{{ item.operation_id }}</code></dd></div>
        </dl>
      </article>
      <p v-if="loadedAt" class="history-page__updated muted">最后读取：{{ loadedAt.toLocaleString('zh-CN') }}</p>
    </div>
  </main>
</template>

<style scoped>
.history-page { padding-top: 28px; max-width: 980px; }
.history-page__head { display: flex; align-items: flex-end; justify-content: space-between; gap: 20px; margin-bottom: 22px; }
.history-page__head h1 { margin: 5px 0 6px; font-size: 28px; }
.history-page__head p { margin: 0; }
.history-refresh, .history-error button { padding: 8px 16px; border: 1px solid var(--app-border); border-radius: 8px; background: white; color: var(--app-primary); cursor: pointer; font-weight: 700; }
.history-refresh:disabled { cursor: wait; opacity: .6; }
.history-error { padding: 14px 16px; border-radius: 10px; background: var(--app-danger-soft); color: var(--app-danger); }
.history-empty { padding: 44px 20px; border: 1px dashed var(--app-border); border-radius: 14px; background: var(--app-surface); color: var(--app-muted); text-align: center; }
.history-list { display: grid; gap: 12px; }
.history-entry { padding: 18px 20px; border: 1px solid var(--app-border); border-radius: 14px; background: var(--app-surface); box-shadow: var(--app-shadow-soft); }
.history-entry__main { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.history-entry__main strong { flex: 1; min-width: 240px; font-size: 15px; }
.history-entry__direction, .history-entry__status { display: inline-flex; align-items: center; padding: 3px 9px; border-radius: 999px; font-size: 12px; font-weight: 750; }
.history-entry__direction.is-take { background: #fff1e8; color: #a35420; }
.history-entry__direction.is-return { background: #e8f5ee; color: #187448; }
.history-entry__status.is-succeeded { background: #e8f5ee; color: #187448; }
.history-entry__status.is-rejected { background: var(--app-danger-soft); color: var(--app-danger); }
.history-entry__status.is-pending { background: var(--app-accent-soft); color: #8a5a14; }
.history-entry__meta { display: flex; flex-wrap: wrap; gap: 8px 22px; margin: 14px 0 0; padding-top: 12px; border-top: 1px solid var(--app-border-soft); }
.history-entry__meta div { display: flex; gap: 6px; min-width: 0; }
.history-entry__meta dt { color: var(--app-muted); }
.history-entry__meta dd { margin: 0; overflow-wrap: anywhere; }
.history-entry__id { flex-basis: 100%; }
.history-entry__id code { font-size: 12px; color: #486070; }
.history-page__updated { margin: 4px 2px 0; font-size: 12px; }
@media (max-width: 640px) { .history-page__head { align-items: flex-start; flex-direction: column; } .history-entry { padding: 16px; } }
</style>
