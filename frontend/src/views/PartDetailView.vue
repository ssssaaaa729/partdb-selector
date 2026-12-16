<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import { ArrowLeft, Check, Document, Location, Plus } from '@element-plus/icons-vue';
import AppLoading from '../components/AppLoading.vue';
import { api } from '../api';
import type { PartDetail } from '../types';
import { useCompare } from '../stores/compare';

const props = defineProps<{ id: string }>();
const compare = useCompare();
const detail = ref<PartDetail | null>(null);
const loading = ref(true);
const error = ref('');

const inCompare = computed(() => !!detail.value && compare.has(detail.value.id));
const stockText = computed(() => {
  if (!detail.value) return '—';
  if (detail.value.stock_source === 'unknown') return '—';
  const value = Number(detail.value.stock);
  if (!Number.isFinite(value)) return '—';
  return Number.isInteger(value) ? String(value) : value.toFixed(2);
});
const stockSourceText = computed(() => {
  switch (detail.value?.stock_source) {
    case 'parameter':
      return '来自器件参数「现存数量」';
    case 'lots':
      return '来自 Part-DB 各库位合计';
    case 'partdb_total':
      return '来自 Part-DB 库存数量';
    default:
      return '库存信息未录入';
  }
});
const extraLocationNotes = computed(() => {
  if (!detail.value) return [] as string[];
  const lotLocations = new Set(detail.value.stock_by_location.map((item) => item.location));
  return detail.value.location_notes.filter((note) => !lotLocations.has(note));
});

async function load(): Promise<void> {
  loading.value = true;
  error.value = '';
  const numericId = Number(props.id);
  if (!Number.isFinite(numericId)) {
    error.value = '无效的器件编号';
    loading.value = false;
    return;
  }
  try {
    detail.value = await api.getPart(numericId);
  } catch (err) {
    error.value = err instanceof Error ? err.message : '读取器件详情失败';
    detail.value = null;
  } finally {
    loading.value = false;
  }
}

function toggleCompare(): void {
  if (!detail.value) return;
  const result = compare.toggle(detail.value);
  if (!result.ok) ElMessage.warning(result.reason || '对比列表已满');
}

watch(() => props.id, load, { immediate: true });
</script>

<template>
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
        <strong class="stock-card__number" :class="{ 'stock-card__number--zero': detail.stock <= 0 }">{{ stockText }}</strong>
        <span class="stock-card__hint">{{ stockSourceText }}</span>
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
            <li v-for="(location, index) in detail.stock_by_location" :key="index">
              <span class="stock-location-name">{{ location.location }}</span>
              <span class="stock-location-amount">
                {{ location.instock_unknown ? '数量未知' : (location.amount === null ? '—' : location.amount) }}
                <small v-if="location.origin === 'note'">（备注）</small>
              </span>
            </li>
          </ul>
          <p v-else class="muted">位置信息未录入。</p>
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
