<script setup lang="ts">
import { computed } from 'vue';
import { ElMessage } from 'element-plus';
import { ArrowRight, Check, Location, Plus } from '@element-plus/icons-vue';
import type { PartSummary } from '../types';
import { useCompare } from '../stores/compare';

const props = defineProps<{ part: PartSummary }>();
const compare = useCompare();
const inCompare = computed(() => compare.has(props.part.id));

const stockText = computed(() => {
  const stock = props.part.stock;
  if (props.part.stock_state === 'unknown') return '免计数取用';
  if (props.part.stock_state === 'unavailable') return '库存不可确认';
  const value = Number(stock);
  const amount = Number.isFinite(value) ? (Number.isInteger(value) ? String(value) : value.toFixed(2)) : '—';
  return props.part.stock_state === 'mixed' ? `已计数 ${amount} 个，另有免计数库存` : amount;
});

const stockClass = computed(() => ({
  'stock-number--zero': props.part.stock_state === 'known' && props.part.stock === 0,
}));

const stockSourceLabel = computed(() => {
  if (props.part.has_unknown_stock) return '实物以现场为准';
  if (props.part.stock_state === 'unavailable') return '读取或字段异常';
  return props.part.stock_source === 'lots' ? '来自 Part-DB 库存记录' : '来自 Part-DB 总库存';
});


const locationText = computed(() => {
  const locations = props.part.locations.map((item) => item.location).filter(Boolean);
  if (!locations.length) return '位置未录入';
  return Array.from(new Set(locations)).join(' / ');
});

function toggleCompare(): void {
  const result = compare.toggle(props.part);
  if (!result.ok) {
    ElMessage.warning(result.reason || '对比列表已满');
  }
}
</script>

<template>
  <article class="part-card">
    <div class="part-card__top">
      <div class="part-card__heading">
        <span class="eyebrow">{{ part.category?.full_path || '未分类' }}</span>
        <h3 class="part-card__title">
          <router-link :to="`/parts/${part.id}`">{{ part.name }}</router-link>
        </h3>
        <p class="part-card__sub">
          <span v-if="part.mpn">型号 <b>{{ part.mpn }}</b></span>
          <span v-if="part.manufacturer"> · {{ part.manufacturer }}</span>
        </p>
      </div>
      <button
        type="button"
        class="compare-toggle"
        :class="{ 'is-active': inCompare }"
        @click="toggleCompare"
      >
        <el-icon>
          <Check v-if="inCompare" />
          <Plus v-else />
        </el-icon>
        {{ inCompare ? '已加入对比' : '加入对比' }}
      </button>
    </div>

    <div class="part-card__body">
      <div class="part-meta">
        <div class="meta-item">
          <span class="meta-label">类别</span>
          <span>{{ part.category?.name || '—' }}</span>
        </div>
        <div class="meta-item">
          <span class="meta-label">封装</span>
          <span>{{ part.footprint?.name || '—' }}</span>
        </div>
        <div class="meta-item">
          <span class="meta-label">库存</span>
          <span class="stock-number" :class="stockClass">{{ stockText }}</span>
          <span v-if="stockSourceLabel" class="stock-source">{{ stockSourceLabel }}</span>
        </div>
      </div>

      <div v-if="part.core_parameters.length" class="part-card__params">
        <span v-for="param in part.core_parameters" :key="param.name" class="param-pill">
          <span class="param-pill__name">{{ param.name }}</span>
          <span class="param-pill__value">{{ param.display || '—' }}</span>
        </span>
      </div>

      <div class="part-card__location">
        <el-icon class="location-icon"><Location /></el-icon>
        <span class="location-label">位置</span>
        <span class="location-text">{{ locationText }}</span>
      </div>
    </div>

    <router-link :to="`/parts/${part.id}`" class="part-card__link">
      查看参数与数据手册
      <el-icon><ArrowRight /></el-icon>
    </router-link>
  </article>
</template>
