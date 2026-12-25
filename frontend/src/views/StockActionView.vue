<script setup lang="ts">
import { computed, h, onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { ElNotification } from 'element-plus';
import { api, ApiError } from '../api';
import { forgetOperation, rememberOperation } from '../composables/stockOperationStorage';
import { rememberStock } from '../stores/stockSync';
import type { PartDetail, StockMovementResult } from '../types';

const route = useRoute();
const router = useRouter();
const partId = Number(route.params.id);
const recordId = Number(route.params.recordId);
const part = ref<PartDetail | null>(null);
const loading = ref(true);
const sending = ref(false);
const loadError = ref('');
const submitError = ref('');
const direction = ref<'take' | 'return'>('take');
const input = ref('');

const record = computed(() => part.value?.stock_by_location.find(item => item.record_id === recordId));
const counted = computed(() => {
  const item = record.value;
  return !!item && item.origin === 'lots' && item.part_id === partId
    && item.stock_state === 'known' && !item.instock_unknown
    && Number.isSafeInteger(item.amount) && item.amount !== null && item.amount >= 0;
});
const quantity = computed(() => {
  if (!/^[0-9]+$/.test(input.value)) return null;
  const value = Number(input.value);
  return Number.isSafeInteger(value) && value > 0 ? value : null;
});
const formBlocked = computed(() => {
  if (loading.value || loadError.value || !part.value || !record.value) return true;
  if (record.value.stock_state === 'unknown' || !counted.value) return true;
  if (!part.value.stock_write_enabled || record.value.quantity_unit !== 'piece') return true;
  return false;
});
const validation = computed(() => {
  if (loading.value) return '正在读取库存记录…';
  if (loadError.value) return loadError.value;
  if (!part.value) return '未找到该器件';
  if (!record.value) return '未找到该库存记录';
  if (record.value.stock_state === 'unknown') return '该记录采用免计数取用，无需填写数量';
  if (!counted.value) return '该库存记录当前不可进行数量操作';
  if (!part.value.stock_write_enabled) return '当前暂未开放库存数量操作';
  if (record.value.quantity_unit !== 'piece') return '该库存记录不是按个计数，暂不支持数量操作';
  if (quantity.value === null) return '请输入大于 0 的整数';
  if (direction.value === 'take' && quantity.value > (record.value.amount ?? 0)) {
    return '取用数量不能超过当前库存数量';
  }
  return '';
});
const actionVerb = computed(() => direction.value === 'take' ? '取用' : '归还');
const showValidation = computed(() => !!validation.value && (formBlocked.value || input.value.length > 0));

async function loadPart(): Promise<void> {
  loading.value = true;
  loadError.value = '';
  try {
    const fresh = await api.getPart(partId);
    if (!Number.isSafeInteger(partId) || partId < 1 || !Number.isSafeInteger(recordId) || recordId < 1) {
      loadError.value = '库存操作地址无效';
      return;
    }
    part.value = fresh;
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : '读取器件信息失败';
  } finally {
    loading.value = false;
  }
}

function notifySuccess(result: StockMovementResult): void {
  const verb = result.direction === 'take' ? '取用' : '归还';
  const location = result.location || record.value?.location || '';
  const partName = part.value?.name || `器件#${partId}`;
  const summary = `${verb}${location}位置的${partName}器件${result.quantity}个`;
  ElNotification({
    type: 'success',
    title: '操作成功！',
    duration: 10000,
    position: 'top-right',
    showClose: true,
    customClass: 'stock-success-notification',
    message: h('div', { class: 'stock-success-message' }, [
      h('div', summary),
      h('div', { class: 'stock-success-message__hint' }, '可在历史记录查看'),
    ]),
  });
}

function notifyResult(notice: { type: 'warning' | 'error'; title: string; message: string }): void {
  ElNotification({ ...notice, duration: 10000, position: 'top-right', showClose: true });
}

async function returnToPart(): Promise<void> {
  if (window.history.state?.back) {
    router.back();
  } else {
    await router.replace({ name: 'part', params: { id: partId } });
  }
}

function sameResult(result: StockMovementResult, command: { operation_id: string; record_id: number; direction: string; quantity: number }): boolean {
  return result.operation_id === command.operation_id && result.part_id === partId
    && result.record_id === command.record_id && result.direction === command.direction
    && result.quantity === command.quantity;
}

async function submit(): Promise<void> {
  if (sending.value || validation.value || quantity.value === null) return;
  const operationId = globalThis.crypto?.randomUUID?.();
  if (!operationId) {
    submitError.value = '当前浏览器无法生成安全操作标识，请使用受支持的安全站点';
    return;
  }
  const command = {
    operation_id: operationId,
    record_id: recordId,
    direction: direction.value,
    quantity: quantity.value,
  } as const;
  if (!rememberOperation({ ...command, part_id: partId })) {
    submitError.value = '无法保存操作恢复标识，本次未发送。请允许本站本地储存后重试';
    return;
  }
  sending.value = true;
  submitError.value = '';
  try {
    const result = await api.submitStockMovement(partId, command);
    if (!sameResult(result, command)) throw new Error('操作结果无法对应本次操作');
    if (result.status === 'succeeded') {
      forgetOperation(operationId);
      // The receipt already carries an ordered observation when available.
      // The detail view reads fresh stock on return; don't race it with a second read.
      if (result.stock) rememberStock(result.stock);
      notifySuccess(result);
      await returnToPart();
      return;
    }
    if (result.status === 'rejected') {
      forgetOperation(operationId);
      notifyResult({ type: 'warning', title: '操作未执行', message: result.message });
      await loadPart();
      return;
    }
    notifyResult({ type: 'warning', title: '结果待确认', message: '可在历史记录查看' });
    await returnToPart();
  } catch (error) {
    const code = error instanceof ApiError ? error.code : undefined;
    const definitelyRejected = ['stock_write_disabled', 'stock_origin_denied', 'unauthorized',
      'invalid_part_id', 'operation_conflict'].includes(code || '')
      || (error instanceof ApiError && [401, 403, 422].includes(error.status));
    if (definitelyRejected) {
      forgetOperation(operationId);
      notifyResult({ type: 'error', title: '操作未执行', message: error instanceof Error ? error.message : '本次请求被拒绝' });
      await loadPart();
    } else {
      notifyResult({ type: 'warning', title: '结果待确认', message: '可在历史记录查看' });
      await returnToPart();
    }
  } finally {
    sending.value = false;
  }
}

onMounted(loadPart);
</script>

<template>
  <main class="container stock-action-page">
    <div class="stock-action-page__top">
      <router-link :to="{ name: 'part', params: { id: partId } }" class="back-link">← 返回器件详情</router-link>
    </div>

    <section class="stock-action-card">
      <span class="eyebrow">STOCK ACTION</span>
      <h1>取用 / 归还</h1>

      <div v-if="loading" class="stock-action-state">正在读取库存记录…</div>
      <div v-else-if="loadError" class="stock-action-state stock-action-state--error">
        {{ loadError }}
        <button type="button" @click="loadPart">重试</button>
      </div>
      <template v-else-if="part && record">
        <dl class="stock-action-facts">
          <div><dt>器件</dt><dd>{{ part.name }}（#{{ part.id }}）</dd></div>
          <div><dt>库存位置</dt><dd>{{ record.location }}</dd></div>
          <div><dt>库存记录</dt><dd>#{{ record.record_id }}</dd></div>
          <div><dt>当前库存</dt><dd>{{ record.stock_state === 'unknown' ? '免计数取用' : counted ? `${record.amount} 个` : '—' }}</dd></div>
        </dl>

        <fieldset class="stock-action-directions" :disabled="sending || formBlocked">
          <legend>操作类型</legend>
          <label :class="{ 'is-selected': direction === 'take' }">
            <input v-model="direction" type="radio" value="take">
            <span>取用</span>
          </label>
          <label :class="{ 'is-selected': direction === 'return' }">
            <input v-model="direction" type="radio" value="return">
            <span>归还</span>
          </label>
        </fieldset>

        <label class="stock-action-quantity">
          <span>{{ actionVerb }}数量</span>
          <el-input v-model="input" inputmode="numeric" aria-label="操作数量" placeholder="请输入正整数" :disabled="sending || formBlocked" />
        </label>

        <p v-if="showValidation && !loading" class="stock-action-validation" role="alert">{{ validation }}</p>
        <p v-if="submitError" class="stock-action-validation" role="alert">{{ submitError }}</p>

        <div class="stock-action-buttons">
          <button type="button" class="stock-action-button stock-action-button--secondary" :disabled="sending" @click="returnToPart()">取消</button>
          <button type="button" class="stock-action-button stock-action-button--primary" :disabled="sending || !!validation" @click="submit">
            {{ sending ? '提交中…' : '确定' }}
          </button>
        </div>
        <p v-if="part && !part.stock_write_enabled" class="stock-action-disabled-note">当前库存数量操作暂未开放。</p>
      </template>
      <div v-else class="stock-action-state">未找到该库存记录</div>
    </section>
  </main>
</template>

<style scoped>
.stock-action-page { max-width: 760px; padding-top: 28px; }
.stock-action-page__top { margin-bottom: 16px; }
.stock-action-card { padding: 30px; border: 1px solid var(--app-border); border-radius: 16px; background: var(--app-surface); box-shadow: var(--app-shadow); }
.stock-action-card h1 { margin: 5px 0 24px; font-size: 26px; }
.stock-action-facts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 20px; margin: 0 0 24px; padding: 16px; border-radius: 12px; background: var(--app-surface-soft); }
.stock-action-facts div { display: flex; gap: 8px; min-width: 0; }
.stock-action-facts dt { flex: 0 0 auto; color: var(--app-muted); }
.stock-action-facts dd { margin: 0; overflow-wrap: anywhere; font-weight: 650; }
.stock-action-directions { display: flex; align-items: center; gap: 12px; margin: 0 0 20px; padding: 0; border: 0; }
.stock-action-directions legend { margin-bottom: 8px; color: var(--app-muted); font-size: 13px; font-weight: 650; }
.stock-action-directions label { display: inline-flex; align-items: center; gap: 8px; padding: 10px 18px; border: 1px solid var(--app-border); border-radius: 10px; cursor: pointer; font-weight: 700; }
.stock-action-directions label.is-selected { border-color: var(--app-primary); background: var(--app-primary-soft); color: var(--app-primary-strong); }
.stock-action-directions input { accent-color: var(--app-primary); }
.stock-action-quantity { display: grid; gap: 8px; margin-bottom: 14px; font-weight: 700; }
.stock-action-validation { margin: 10px 0 0; color: var(--app-danger); }
.stock-action-disabled-note { margin: 12px 0 0; color: var(--app-muted); }
.stock-action-buttons { display: flex; justify-content: flex-end; gap: 10px; margin-top: 26px; }
.stock-action-button { padding: 9px 20px; border: 1px solid var(--app-border); border-radius: 9px; cursor: pointer; font-weight: 700; }
.stock-action-button:disabled { cursor: not-allowed; opacity: .55; }
.stock-action-button--primary { border-color: var(--app-primary); background: var(--app-primary); color: white; }
.stock-action-button--secondary { background: white; color: var(--app-text); }
.stock-action-state { padding: 20px 0; color: var(--app-muted); }
.stock-action-state--error { color: var(--app-danger); }
@media (max-width: 620px) { .stock-action-card { padding: 22px 18px; } .stock-action-facts { grid-template-columns: 1fr; } }
</style>
