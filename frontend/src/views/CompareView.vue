<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { ArrowLeft } from '@element-plus/icons-vue';
import AppLoading from '../components/AppLoading.vue';
import { api } from '../api';
import type { ParameterView, PartDetail } from '../types';
import { useCompare } from '../stores/compare';

interface CompareRow {
  name: string;
  symbol: string;
  cells: string[];
  different: boolean;
}

const compare = useCompare();
const details = ref<PartDetail[]>([]);
const loading = ref(false);
const error = ref('');

const itemIds = computed(() => compare.items.map((item) => item.id).join(','));

function isStockParameter(param: ParameterView): boolean {
  return param.name === '现存数量' || (param.symbol || '').toUpperCase() === 'QTY';
}

const rows = computed<CompareRow[]>(() => {
  const names: string[] = [];
  const seen = new Set<string>();
  for (const detail of details.value) {
    for (const param of detail.parameters) {
      if (isStockParameter(param) || seen.has(param.name)) continue;
      seen.add(param.name);
      names.push(param.name);
    }
  }
  return names.map((name) => {
    const values = details.value.map((detail) => {
      const param = detail.parameters.find((item) => item.name === name);
      return param?.display || '';
    });
    const symbol = details.value
      .flatMap((detail) => detail.parameters)
      .find((param) => param.name === name)?.symbol || '';
    const unique = new Set(values.map((value) => value || '—'));
    return { name, symbol, cells: values, different: unique.size > 1 };
  });
});

async function loadDetails(): Promise<void> {
  const ids = compare.items.map((item) => item.id);
  if (!ids.length) {
    details.value = [];
    error.value = '';
    return;
  }
  loading.value = true;
  error.value = '';
  try {
    const responses = await Promise.all(ids.map((id) => api.getPart(id)));
    // Keep results aligned with current compare items if a removal happened mid-flight.
    const byId = new Map(responses.map((detail) => [detail.id, detail]));
    details.value = compare.items
      .map((item) => byId.get(item.id))
      .filter((detail): detail is PartDetail => !!detail);
  } catch (err) {
    error.value = err instanceof Error ? err.message : '读取对比数据失败';
  } finally {
    loading.value = false;
  }
}

function removePart(id: number): void {
  compare.remove(id);
}

function clearAll(): void {
  compare.clear();
  details.value = [];
}

watch(itemIds, loadDetails, { immediate: true });
</script>

<template>
  <div class="container compare-page">
    <div class="page-heading">
      <div>
        <span class="eyebrow">COMPARE</span>
        <h1>参数对比</h1>
        <p class="muted">最多同时对比 {{ compare.max }} 个器件；不同的参数值会被标记出来。</p>
      </div>
      <router-link to="/search" class="text-link"><el-icon><ArrowLeft /></el-icon> 继续找器件</router-link>
    </div>

    <div v-if="!compare.items.length" class="results-state empty-state">
      <span class="eyebrow">EMPTY</span>
      <h3>对比列表是空的</h3>
      <p>在器件列表或详情页点击「加入对比」，把需要比较的器件放进来。</p>
      <router-link to="/search" class="pill-link">去器件查询</router-link>
    </div>

    <div v-else-if="loading" class="results-state">
      <AppLoading compact label="正在读取对比数据…" />
    </div>

    <div v-else-if="error" class="results-state results-state--error">
      <h3>对比数据读取失败</h3>
      <p>{{ error }}</p>
      <el-button type="primary" plain @click="loadDetails">重试</el-button>
    </div>

    <template v-else>
      <div v-if="details.length < 2" class="inline-banner inline-banner--info">
        再加一个器件，就能开始逐项对比。
      </div>

      <div class="compare-actions">
        <div class="compare-selected">
          <span class="muted small">已选：</span>
          <span v-for="item in compare.items" :key="item.id" class="selected-chip">
            {{ item.name }}
            <button type="button" aria-label="移除" @click="removePart(item.id)">×</button>
          </span>
        </div>
        <button type="button" class="text-button" @click="clearAll">清空对比</button>
      </div>

      <div class="compare-table-wrap">
        <table class="compare-table">
          <thead>
            <tr>
              <th class="compare-param-col">参数</th>
              <th v-for="detail in details" :key="detail.id" class="compare-part-col">
                <div class="compare-part-head">
                  <router-link :to="`/parts/${detail.id}`" class="compare-part-name">{{ detail.name }}</router-link>
                  <span class="muted small">{{ detail.mpn || detail.category?.name || '' }}</span>
                  <button type="button" class="compare-remove" @click="removePart(detail.id)">移除</button>
                </div>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr class="compare-row compare-row--basic">
              <th>类别</th>
              <td v-for="detail in details" :key="detail.id">{{ detail.category?.name || '—' }}</td>
            </tr>
            <tr class="compare-row compare-row--basic">
              <th>封装</th>
              <td v-for="detail in details" :key="detail.id">{{ detail.footprint?.name || '—' }}</td>
            </tr>
            <tr class="compare-row compare-row--basic">
              <th>库存</th>
              <td v-for="detail in details" :key="detail.id">
                <strong>{{ detail.stock_state === 'unknown' ? '免计数取用' : detail.stock_state === 'unavailable' ? '库存不可确认' : detail.stock_state === 'mixed' ? `已计数 ${detail.stock} 个，另有免计数库存` : detail.stock }}</strong>
                <small class="muted"> {{ detail.has_unknown_stock ? '实物以现场为准' : detail.stock_source === 'lots' ? 'Part-DB 库存记录' : detail.stock_source === 'partdb_total' ? 'Part-DB 总库存' : '' }}</small>
              </td>
            </tr>
            <tr class="compare-row compare-row--basic">
              <th>位置</th>
              <td v-for="detail in details" :key="detail.id">
                {{ detail.locations.map((item) => item.location).join(' / ') || '位置未录入' }}
              </td>
            </tr>
            <tr v-for="row in rows" :key="row.name" class="compare-row" :class="{ 'compare-row--diff': row.different }">
              <th>
                <span>{{ row.name }}</span>
                <span v-if="row.symbol" class="param-symbol">{{ row.symbol }}</span>
              </th>
              <td v-for="(cell, index) in row.cells" :key="index">{{ cell || '—' }}</td>
            </tr>
            <tr v-if="!rows.length" class="compare-row">
              <th>参数</th>
              <td v-for="detail in details" :key="detail.id" class="muted">暂未录入参数</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </div>
</template>
