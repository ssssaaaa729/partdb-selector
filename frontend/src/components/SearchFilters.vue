<script setup lang="ts">
import { computed } from 'vue';
import CategoryTree from './CategoryTree.vue';
import DynamicFilters from './DynamicFilters.vue';
import type { CategoryNode, FilterDrafts, FilterSpec, FootprintRef } from '../types';

const props = defineProps<{
  categories: CategoryNode[];
  footprints: FootprintRef[];
  filtersSpecs: FilterSpec[];
  categoryId: number | null;
  footprintId: number | null;
  inStockOnly: boolean;
  drafts: FilterDrafts;
  loadingFilters?: boolean;
}>();

const emit = defineEmits<{
  (event: 'update:categoryId', value: number | null): void;
  (event: 'update:footprintId', value: number | null): void;
  (event: 'update:inStockOnly', value: boolean): void;
  (event: 'update:drafts', value: FilterDrafts): void;
  (event: 'apply'): void;
  (event: 'reset'): void;
}>();

const leafFootprints = computed(() => {
  const groupIds = new Set<number>();
  for (const footprint of props.footprints) {
    if (footprint.parent_id !== null) groupIds.add(footprint.parent_id);
  }
  return props.footprints.filter((footprint) => !groupIds.has(footprint.id));
});

function onFootprintChange(value: number | string | null | undefined): void {
  if (value === null || value === undefined || value === '') {
    emit('update:footprintId', null);
    return;
  }
  const parsed = Number(value);
  emit('update:footprintId', Number.isFinite(parsed) ? parsed : null);
}
</script>

<template>
  <div class="filter-panel">
    <div class="filter-panel__head">
      <h2>筛选</h2>
      <button type="button" class="text-button" @click="emit('reset')">重置</button>
    </div>

    <section class="filter-section">
      <h3>器件分类</h3>
      <CategoryTree
        :categories="categories"
        :selected-id="categoryId"
        @select="emit('update:categoryId', $event)"
      />
    </section>

    <section class="filter-section">
      <h3>封装</h3>
      <el-select
        :model-value="footprintId ?? undefined"
        class="full-width"
        clearable
        filterable
        placeholder="全部封装"
        @update:model-value="onFootprintChange($event)"
      >
        <el-option
          v-for="footprint in leafFootprints"
          :key="footprint.id"
          :label="footprint.name"
          :value="footprint.id"
        />
      </el-select>
    </section>

    <section class="filter-section">
      <div class="switch-row">
        <div>
          <h3>只看有数量库存／免计数库存</h3>
          <p class="muted small">保留已知数量大于 0 或有免计数记录的器件</p>
        </div>
        <el-switch
          :model-value="inStockOnly"
          @update:model-value="emit('update:inStockOnly', $event)"
        />
      </div>
    </section>

    <section class="filter-section">
      <h3>参数条件 <span v-if="loadingFilters" class="muted small">读取中…</span></h3>
      <p v-if="categoryId === null" class="muted small">选择具体类别后显示该类别可用的参数条件。</p>
      <DynamicFilters
        v-else
        :filters="filtersSpecs"
        :model-value="drafts"
        @update:model-value="emit('update:drafts', $event)"
      />
    </section>

    <div class="filter-actions">
      <el-button type="primary" size="large" class="full-width" @click="emit('apply')">应用筛选</el-button>
    </div>
  </div>
</template>
