<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import { ArrowLeft, Check, Document, Location, Plus } from '@element-plus/icons-vue';
import AppLoading from '../components/AppLoading.vue';
import StockRecordActions from '../components/StockRecordActions.vue';
import { api } from '../api';
import type { PartDetail, PartStock, StockMovementResult } from '../types';
import { useStockOperationRecovery } from '../composables/useStockOperationRecovery';
import { useCompare } from '../stores/compare';
import { rememberStock } from '../stores/stockSync';

const props = defineProps<{ id: string }>();
const compare = useCompare();
const detail = ref<PartDetail | null>(null);
const loading = ref(true);
const error = ref('');
const stockRefreshing = ref(false);
let stockGeneration = 0;
let stockCommandsInFlight = 0;
let deferredRecoveryResults: StockMovementResult[] = [];
function commandStarted(): void { stockGeneration++; stockCommandsInFlight++; stockRefreshing.value = false; }
function commandSettled(): void { stockGeneration++; stockCommandsInFlight = Math.max(0, stockCommandsInFlight - 1); }
function unconfirmedBalance(recordId: number): void {
  if (!detail.value) return;
  const mask = (item: PartStock['locations'][number]) => item.record_id === recordId && item.stock_state === 'known'
    ? { ...item, amount: null, stock_state: 'invalid' as const } : item;
  detail.value = { ...detail.value, stock: null, stock_state: 'unavailable', stock_stale: true,
    stock_error: '操作已确认成功，库存余额尚未核实，请勿重复提交',
    locations: detail.value.locations.map(mask), stock_by_location: detail.value.stock_by_location.map(mask) };
  rememberStock(detail.value);
}
let retryCurrentStock = () => {};
const stockRequestError = ref('');
const stockFields = ['stock', 'stock_source', 'stock_state', 'has_unknown_stock', 'locations',
  'stock_by_location', 'location_notes', 'stock_source_loaded_at', 'stock_stale',
  'stock_revision', 'stock_error', 'stock_write_enabled', 'stock_write_reason', 'pending_record_ids'] as const;

function applyStock(stock: PartStock): void {
  if (!detail.value || stock.id !== detail.value.id) return;
  if (BigInt(stock.stock_revision) < BigInt(detail.value.stock_revision)) return;
  const next = { ...detail.value };
  for (const field of stockFields) (next as Record<string, unknown>)[field] = stock[field];
  detail.value = next;
  rememberStock(stock);
  stockRequestError.value = '';
}

function recoveredResult(result: StockMovementResult): void {
  if (!detail.value) { deferredRecoveryResults.push(result); return; }
  stockGeneration++; // Discard reads issued before this result was established.
  stockRefreshing.value = false;
  if (result.stock) applyStock(result.stock);
  else if (detail.value && result.status !== 'pending') {
    detail.value = { ...detail.value,
      pending_record_ids: detail.value.pending_record_ids.filter(id => id !== result.record_id) };
  }
  if (result.status === 'succeeded' && (!result.stock || result.stock.stock_stale)) {
    unconfirmedBalance(result.record_id);
  }
}
const recovery = useStockOperationRecovery(() => Number(props.id), recoveredResult,
  () => { stockGeneration++; }, () => { stockGeneration++; stockRefreshing.value = false; });
function discoverPending(recordId: number): void {
  if (detail.value && !detail.value.pending_record_ids.includes(recordId)) {
    detail.value = { ...detail.value, pending_record_ids: [...detail.value.pending_record_ids, recordId] };
  }
  recovery.retry();
}
const { entries: recoveryEntries, checking: recoveryChecking, notice: recoveryNotice,
  paused: recoveryPaused, pendingRecordIds: recoveryPendingRecords } = recovery;

const inCompare = computed(() => !!detail.value && compare.has(detail.value.id));
const stockText = computed(() => {
  if (!detail.value) return '—';
  const state = detail.value.stock_state;
  if (state === 'unknown') return '免计数取用';
  if (state === 'unavailable') return '库存不可确认';
  const value = Number(detail.value.stock);
  const amount = Number.isFinite(value) ? (Number.isInteger(value) ? String(value) : value.toFixed(2)) : '—';
  return state === 'mixed' ? `已计数 ${amount} 个，另有免计数库存` : amount;
});
const stockSourceText = computed(() => {
  if (detail.value?.has_unknown_stock) return '免计数库存实物以现场为准；无需登记数量';
  if (detail.value?.stock_state === 'unavailable') return '库存字段缺失或解析失败，未按 0 处理';
  return detail.value?.stock_source === 'lots' ? '来自 Part-DB 库存记录' : '来自 Part-DB 总库存';
});

const extraLocationNotes = computed(() => {
  if (!detail.value) return [] as string[];
  const lotLocations = new Set(detail.value.stock_by_location.map((item) => item.location));
  return detail.value.location_notes.filter((note) => !lotLocations.has(note));
});

watch(() => props.id, (id, _previous, onCleanup) => {
  stockGeneration++;
  stockCommandsInFlight = 0;
  deferredRecoveryResults = [];
  let active = true;
  let sequence = 0;
  let timer: ReturnType<typeof setInterval> | undefined;
  detail.value = null;
  loading.value = true;
  error.value = '';
  stockRequestError.value = '';
  stockRefreshing.value = false;
  const numericId = Number(id);

  async function refreshStock(force = false): Promise<void> {
    if (!active || !detail.value || stockCommandsInFlight > 0 || (document.hidden && !force)) return;
    const generation = stockGeneration;
    const request = ++sequence;
    stockRefreshing.value = true;
    try {
      const stock = await api.getPartStock(numericId);
      if (active && request === sequence && generation === stockGeneration) applyStock(stock);
    } catch (err) {
      if (active && request === sequence && generation === stockGeneration && detail.value) {
        detail.value = { ...detail.value, stock_stale: true };
        stockRequestError.value = err instanceof Error ? err.message : '库存读取失败';
      }
    } finally {
      if (active && request === sequence && generation === stockGeneration) stockRefreshing.value = false;
    }
  }

  function visible(): void {
    if (document.hidden) {
      sequence++;
      stockRefreshing.value = false;
      if (timer) clearInterval(timer);
      timer = undefined;
    } else {
      void refreshStock();
      if (!timer) timer = setInterval(() => void refreshStock(), 30_000);
    }
  }

  async function load(): Promise<void> {
    if (!Number.isSafeInteger(numericId) || numericId < 0) {
      error.value = '无效的器件编号';
      loading.value = false;
      return;
    }
    try {
      const part = await api.getPart(numericId);
      if (!active) return;
      detail.value = part;
      rememberStock(part);
      const recovered = deferredRecoveryResults;
      deferredRecoveryResults = [];
      for (const result of recovered) recoveredResult(result);
      document.addEventListener('visibilitychange', visible);
      if (!document.hidden) {
        void refreshStock();
        timer = setInterval(() => void refreshStock(), 30_000);
      }
    } catch (err) {
      if (active) error.value = err instanceof Error ? err.message : '读取器件详情失败';
    } finally {
      if (active) loading.value = false;
    }
  }

  retryCurrentStock = () => void refreshStock(true);
  onCleanup(() => {
    active = false;
    retryCurrentStock = () => {};
    sequence++;
    if (timer) clearInterval(timer);
    document.removeEventListener('visibilitychange', visible);
  });
  void load();
}, { immediate: true });

function toggleCompare(): void {
  if (!detail.value) return;
  const result = compare.toggle(detail.value);
  if (!result.ok) ElMessage.warning(result.reason || '对比列表已满');
}

</script>

<template>
  <section v-if="recoveryEntries.length || recoveryNotice" class="container stock-operation-recovery" aria-label="本次库存操作结果">
    <h2>库存操作核实</h2>
    <p role="status">{{ recoveryPaused || (recoveryChecking ? '正在查询可信操作结果…' : '页面可见且联网时每 10 秒核实；不会重新发送数量变更') }}</p>
    <p v-if="recoveryNotice" role="status">{{ recoveryNotice }}</p>
    <article v-for="entry in recoveryEntries" :key="entry.command.operation_id" :data-operation-status="entry.status">
      <p><strong>记录 #{{ entry.command.record_id }} · {{ entry.command.direction === 'take' ? '领用' : '归还' }} {{ entry.command.quantity }} 个</strong></p>
      <p role="status">{{ entry.message }}</p>
      <p class="muted small">操作标识：<code>{{ entry.command.operation_id }}</code><span v-if="entry.checkedAt">；最近核实：{{ entry.checkedAt }}</span></p>
    </article>
    <el-button size="small" :disabled="recoveryChecking || !!recoveryPaused" @click="recovery.retry">继续核实操作结果（不重新提交）</el-button>
    <p class="muted small">持续待确认时请保留操作标识联系维护者；不保证自动恢复，不要清除保护或再次加减试探。该保护不锁住 Part-DB 管理端。</p>
  </section>
  <div v-if="loading" class="page-state">
    <AppLoading label="正在读取器件详情…" />
  </div>

  <div v-else-if="error || !detail" class="page-state page-state--error">
    <span class="eyebrow">NOT FOUND</span>
    <h1>没有找到这个器件</h1>
    <p>{{ error || '该器件可能已被删除，或 Part-DB 暂不可用。' }}</p>
    <router-link to="/search" class="pill-link">返回器件查询</router-link>
  </div>

  <div v-else class="container detail-page">
    <div class="detail-topbar">
      <router-link to="/search" class="back-link"><el-icon><ArrowLeft /></el-icon> 返回器件列表</router-link>
      <div class="detail-topbar__actions">
        <button type="button" class="compare-toggle" :class="{ 'is-active': inCompare }" @click="toggleCompare">
          <el-icon>
            <Check v-if="inCompare" />
            <Plus v-else />
          </el-icon>
          {{ inCompare ? '已加入对比' : '加入对比' }}
        </button>
        <a
          v-if="detail.partdb_url"
          class="pill-link pill-link--plain"
          :href="detail.partdb_url"
          target="_blank"
          rel="noopener noreferrer"
        >在 Part-DB 打开</a>
      </div>
    </div>

    <header class="detail-header">
      <div class="detail-header__main">
        <span class="eyebrow">{{ detail.category?.full_path || '未分类' }}</span>
        <h1>{{ detail.name }}</h1>
        <p class="detail-header__sub">
          <span v-if="detail.mpn">厂商型号 <b>{{ detail.mpn }}</b></span>
          <span v-if="detail.manufacturer"> · {{ detail.manufacturer }}</span>
        </p>
        <p v-if="detail.description" class="detail-desc">{{ detail.description }}</p>
        <div class="detail-tags">
          <span v-if="detail.category" class="detail-tag">{{ detail.category.name }}</span>
          <span v-if="detail.footprint" class="detail-tag">{{ detail.footprint.name }}</span>
          <span v-if="detail.manufacturer" class="detail-tag">{{ detail.manufacturer }}</span>
          <span v-for="link in detail.datasheet_links" :key="link.url" class="detail-tag detail-tag--doc">
            <el-icon><Document /></el-icon>{{ link.label }}
          </span>
        </div>
      </div>
      <div class="detail-stock-card">
        <span class="stock-card__label">库存数量</span>
        <strong class="stock-card__number" :class="{ 'stock-card__number--zero': detail.stock_state === 'known' && detail.stock === 0 }">{{ stockText }}</strong>
        <span class="stock-card__hint">{{ stockSourceText }}</span>
        <span v-if="stockRefreshing" class="stock-card__hint" role="status">正在检查库存…</span>
        <div v-if="detail.stock_stale || stockRequestError" class="stock-stale" role="status">
          库存可能过期<span v-if="detail.stock_source_loaded_at">；上次成功读取：{{ new Date(detail.stock_source_loaded_at).toLocaleString() }}</span>
          <span v-if="stockRequestError || detail.stock_error">；{{ stockRequestError || detail.stock_error }}</span>
          <button type="button" :disabled="stockRefreshing" @click="retryCurrentStock">重试</button>
        </div>
        <span v-else-if="detail.stock_source_loaded_at" class="stock-card__hint">读取于 {{ new Date(detail.stock_source_loaded_at).toLocaleString() }}</span>
      </div>
    </header>

    <div class="detail-grid">
      <section class="detail-card">
        <div class="detail-card__head">
          <div>
            <span class="eyebrow">PARAMETERS</span>
            <h2>参数</h2>
          </div>
          <span class="muted small">共 {{ detail.parameters.length }} 项</span>
        </div>
        <div v-if="detail.parameters.length" class="param-table-wrap">
          <table class="param-table">
            <thead>
              <tr>
                <th>参数</th>
                <th>符号</th>
                <th>数值</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="param in detail.parameters" :key="param.id ?? param.name">
                <td>
                  <span class="param-name">{{ param.name }}</span>
                  <span v-if="param.group" class="param-group">{{ param.group }}</span>
                </td>
                <td class="param-symbol">{{ param.symbol || '—' }}</td>
                <td class="param-value">{{ param.display || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else class="muted">暂未录入参数。</p>
      </section>

      <aside class="detail-side">
        <section class="detail-card">
          <div class="detail-card__head">
            <div>
              <span class="eyebrow">STOCK</span>
              <h2>存放位置</h2>
            </div>
            <el-icon class="detail-card__icon"><Location /></el-icon>
          </div>
          <ul v-if="detail.stock_by_location.length" class="stock-location-list">
            <li v-for="(location, index) in detail.stock_by_location" :key="location.record_id ?? `unidentified-${index}`">
              <span class="stock-location-name">{{ location.location }}</span>
              <span class="stock-location-amount">
                {{ location.stock_state === 'unknown' ? '免计数取用' : location.stock_state === 'missing' ? '数量缺失' : location.stock_state === 'invalid' ? '数量解析失败' : location.amount }}
                <small v-if="location.origin === 'note'">（备注位置，非库存记录）</small>
                <small v-else-if="location.record_id !== null">（记录 #{{ location.record_id }}）</small>
                <small v-else>（记录 ID 不可用）</small>
              </span>
              <StockRecordActions v-if="location.record_id !== null && location.origin === 'lots'"
                :part="detail" :record-id="location.record_id"
                :recovering="recoveryPendingRecords.includes(location.record_id)"
                :recovery-entry="recoveryEntries.slice().reverse().find(entry => entry.command.record_id === location.record_id)"
                @started="commandStarted" @settled="commandSettled"
                @registered="recovery.register" @result="recovery.accept"
                @abandoned="recovery.abandon" @discover="discoverPending" />
            </li>
          </ul>
          <p v-else class="muted">未获取到库存记录。</p>
          <div v-if="extraLocationNotes.length" class="location-note">
            <span class="muted small">备注位置</span>
            <p v-for="note in extraLocationNotes" :key="note">{{ note }}</p>
          </div>
        </section>

        <section class="detail-card">
          <span class="eyebrow">DATASHEET</span>
          <h2>资料</h2>
          <div v-if="detail.datasheet_links.length" class="doc-links">
            <a
              v-for="link in detail.datasheet_links"
              :key="link.url"
              class="doc-link"
              :href="link.url"
              target="_blank"
              rel="noopener noreferrer"
            ><el-icon><Document /></el-icon>{{ link.label }}</a>
          </div>
          <p v-else class="muted">备注中暂未录入数据手册链接。</p>
          <a
            v-if="detail.manufacturer_url"
            class="doc-link doc-link--secondary"
            :href="detail.manufacturer_url"
            target="_blank"
            rel="noopener noreferrer"
          >厂商页面 ↗</a>
        </section>

        <section class="detail-card detail-card--plain">
          <dl class="detail-facts">
            <div><dt>器件编号</dt><dd>#{{ detail.id }}</dd></div>
            <div v-if="detail.footprint"><dt>封装</dt><dd>{{ detail.footprint.full_path }}</dd></div>
            <div v-if="detail.updated_at"><dt>最后更新</dt><dd>{{ detail.updated_at.slice(0, 10) }}</dd></div>
            <div><dt>Part-DB</dt><dd><a v-if="detail.partdb_url" :href="detail.partdb_url" target="_blank" rel="noopener noreferrer">查看原记录</a><span v-else>—</span></dd></div>
          </dl>
        </section>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.stock-operation-recovery { margin: 1rem auto; padding: 1rem; border: 1px solid #bd8e37; border-radius: .75rem; background: #fffbef; overflow-wrap: anywhere; }
.stock-operation-recovery h2 { font-size: 1.1rem; }
.stock-operation-recovery article { border-top: 1px solid #e9d9b7; padding: .5rem 0; }
</style>
