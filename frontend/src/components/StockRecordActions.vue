<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import { api, ApiError } from '../api';
import type { RecoveryEntry } from '../composables/useStockOperationRecovery';
import { rememberOperation, type SavedStockOperation } from '../composables/stockOperationStorage';
import type { LocationStock, PartDetail, StockMovementCommand, StockMovementResult } from '../types';

const props = defineProps<{ part: PartDetail; recordId: number; recovering?: boolean; recoveryEntry?: RecoveryEntry }>();
const emit = defineEmits<{
  registered: [command: SavedStockOperation];
  result: [result: StockMovementResult];
  abandoned: [operationId: string];
  started: [];
  settled: [];
  discover: [recordId: number];
}>();
const visible = ref(false);
const direction = ref<'take' | 'return'>('take');
const input = ref('');
const sending = ref(false);
const message = ref('');
const operationId = ref('');
let active = true;
let settleInFlight: (() => void) | undefined;
onBeforeUnmount(() => { settleInFlight?.(); active = false; });
const record = computed(() => props.part.stock_by_location.find(item => item.record_id === props.recordId));
const directionText = computed(() => direction.value === 'take' ? '领用' : '归还');
const blocked = computed(() => props.recovering || (props.part.pending_record_ids || []).includes(props.recordId));
function counted(item: LocationStock | undefined): boolean {
  return !!item && item.origin === 'lots' && item.part_id === props.part.id
    && item.stock_state === 'known' && !item.instock_unknown
    && Number.isSafeInteger(item.amount) && item.amount !== null && item.amount >= 0;
}
const hasActions = computed(() => counted(record.value) && record.value?.quantity_unit !== 'unsupported');
const quantity = computed(() => {
  // Reject decimal/exponent/sign/empty/non-numeric values, never truncate/coerce them.
  if (!/^[0-9]+$/.test(input.value)) return null;
  const value = Number(input.value);
  return Number.isSafeInteger(value) && value > 0 ? value : null;
});
const validation = computed(() => {
  if (blocked.value) return '正在核实本次操作结果，请勿重复提交；当前未自动重发';
  if (record.value?.stock_state === 'unknown') return '该记录已改为免计数取用，无需提交数量';
  if (!counted(record.value)) return '库存记录或计数模式已变化，请重新读取库存';
  if (!props.part.stock_write_enabled) return props.part.stock_write_reason || '安全写入能力尚未验证，暂不开放数量提交';
  if (record.value?.quantity_unit !== 'piece') return '该记录的按个计数单位尚未核实，暂不提交';
  if (props.part.stock_stale) return '当前库存可能过期，请先重试库存读取';
  if (quantity.value === null) return '请输入可安全表示的正整数，不接受 0、负数或小数';
  if (direction.value === 'take' && quantity.value > (record.value?.amount ?? 0)) return '申请数量超过当前可用量，请调整后重新确认';
  return '';
});

watch(() => [props.recoveryEntry?.command.operation_id, props.recoveryEntry?.status], () => {
  const entry = props.recoveryEntry;
  if (entry?.command.operation_id !== operationId.value || entry.status === 'pending') return;
  message.value = entry.message;
  if (entry.status === 'succeeded') visible.value = false;
});

function open(next: 'take' | 'return'): void {
  direction.value = next;
  input.value = '';
  message.value = '';
  operationId.value = '';
  visible.value = true;
}

async function submit(): Promise<void> {
  if (sending.value || validation.value || quantity.value === null) return;
  // Bind an immutable command before the first await. No automatic resubmission.
  const id = globalThis.crypto?.randomUUID?.();
  if (!id) { message.value = '当前浏览器无法生成安全操作标识，请使用受支持的安全站点'; return; }
  const command: StockMovementCommand = { operation_id: id, record_id: props.recordId,
    direction: direction.value, quantity: quantity.value };
  const partId = props.part.id;
  if (!rememberOperation({ ...command, part_id: partId })) {
    message.value = '无法保存操作恢复标识，本次未发送。请允许本站本地储存后重新确认';
    return;
  }
  emit('registered', { ...command, part_id: partId });
  operationId.value = id;
  sending.value = true;
  message.value = '正在提交，请勿重复点击';
  emit('started');
  let settled = false;
  function settle(): void {
    if (active && !settled) { settled = true; emit('settled'); settleInFlight = undefined; }
  }
  settleInFlight = settle;
  try {
    const result: StockMovementResult = await api.submitStockMovement(partId, command);
    if (!active) return;
    // Refuse a mismatched/unknown server result rather than reporting false success.
    if (result.operation_id !== command.operation_id || result.part_id !== partId
        || result.record_id !== command.record_id || result.quantity !== command.quantity
        || result.direction !== command.direction || !['succeeded', 'rejected', 'pending'].includes(result.status)) {
      throw new Error('操作结果无法对应本次命令');
    }
    settle();
    const known = props.recoveryEntry;
    if (known?.command.operation_id === id && known.status !== 'pending') {
      message.value = known.message;
      if (known.status === 'succeeded') visible.value = false;
      return;
    }
    emit('result', result);
    if (result.status === 'succeeded') {
      visible.value = false;
      message.value = result.stock && !result.stock.stock_stale
        ? `${directionText.value}成功` : `${directionText.value}已确认成功，库存余额尚未核实，请勿重复提交`;
      ElMessage.success(message.value);
    } else if (result.status === 'pending') {
      message.value = '正在核实本次操作结果，请勿重复提交；当前未自动重发';
    } else {
      message.value = result.confirmed_amount !== null && result.confirmed_amount !== undefined
        ? `${result.message}；本次实时校验确认可用 ${result.confirmed_amount} 个（${result.target_observed_at || '读取时间未提供'}），并非整个器件总量`
        : result.message;
      // A new click is a new explicitly confirmed command; never reuse an ID with changed input.
      operationId.value = '';
    }
  } catch (error) {
    if (!active) return;
    const known = props.recoveryEntry;
    if (known?.command.operation_id === id && known.status !== 'pending') {
      message.value = known.message;
      if (known.status === 'succeeded') visible.value = false;
      return;
    }
    const code = error instanceof ApiError ? error.code : undefined;
    const definitelyRejected = ['stock_write_disabled', 'stock_origin_denied', 'unauthorized',
      'invalid_part_id', 'operation_conflict'].includes(code || '')
      || (error instanceof ApiError && [401, 403, 422].includes(error.status));
    if (definitelyRejected) {
      message.value = error instanceof Error ? error.message : '本次请求被拒绝';
      emit('abandoned', command.operation_id);
      operationId.value = '';
    } else {
      // Disconnects, timeouts, 5xx and record_pending are not proof of non-execution.
      // This ID was not claimed; discovery recovers the other persisted command.
      if (code === 'record_pending') {
        emit('abandoned', command.operation_id);
        operationId.value = '';
        emit('discover', props.recordId);
      }
      message.value = '正在核实本次操作结果，请勿重复提交；当前未自动重发';
    }
  } finally {
    if (active) {
      sending.value = false;
      settle();
    }
  }
}
</script>

<template>
  <div class="stock-record-actions" :data-record-id="recordId">
    <div v-if="hasActions" class="stock-record-actions__buttons">
      <el-button size="small" :disabled="sending || blocked || record?.amount === 0" @click="open('take')">领用</el-button>
      <el-button size="small" :disabled="sending || blocked" @click="open('return')">归还</el-button>
    </div>
    <p v-if="blocked" class="movement-pending" role="status">正在核实本次操作结果，请勿重复提交；当前未自动重发</p>
    <p v-else-if="message && !visible" class="movement-message" role="status">{{ message }}</p>
    <el-dialog v-model="visible" :title="`${directionText}确认`" width="min(480px, 94vw)"
      :close-on-click-modal="!sending" :close-on-press-escape="!sending" :show-close="!sending" append-to-body>
      <dl class="movement-facts">
        <div><dt>器件</dt><dd>{{ part.name }}（#{{ part.id }}）</dd></div>
        <div><dt>库存位置</dt><dd>{{ record?.location || '目标记录已不可用' }}</dd></div>
        <div><dt>库存记录</dt><dd>#{{ recordId }}</dd></div>
        <div><dt>方向</dt><dd>{{ directionText }}</dd></div>
        <div><dt>当前可用</dt><dd>{{ record?.stock_state === 'unknown' ? '免计数取用' : counted(record) ? `${record?.amount} 个` : '尚未核实' }}</dd></div>
      </dl>
      <label class="movement-quantity">{{ directionText }}数量（正整数）
        <el-input v-model="input" aria-label="操作数量" inputmode="numeric" :disabled="sending || blocked" />
      </label>
      <p class="muted small">待提交：{{ directionText }} {{ input || '—' }} 个；仅影响上述记录，不跨库位、不部分执行。</p>
      <p v-if="validation && !sending" class="movement-warning" role="alert">{{ validation }}</p>
      <p v-if="message" class="movement-message" role="status">{{ message }}</p>
      <p v-if="operationId" class="muted small">操作标识：{{ operationId }}</p>
      <template #footer>
        <el-button :disabled="sending" @click="visible = false">{{ blocked ? '关闭' : '取消' }}</el-button>
        <el-button type="primary" :loading="sending" :disabled="!!validation || sending" @click="submit">确认{{ directionText }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.stock-record-actions { grid-column: 1 / -1; width: 100%; }
.stock-record-actions__buttons { display: flex; justify-content: flex-end; gap: .5rem; }
.movement-facts { margin: 0 0 1rem; }
.movement-facts > div { display: flex; gap: 1rem; margin: .5rem 0; }
.movement-facts dt { min-width: 5em; color: #64748b; }
.movement-facts dd { margin: 0; overflow-wrap: anywhere; }
.movement-quantity { display: grid; gap: .5rem; }
.movement-warning, .movement-pending { color: #9a5b00; }
.movement-message { overflow-wrap: anywhere; }
</style>
