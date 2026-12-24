<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { ElMessage } from 'element-plus';
import { Search } from '@element-plus/icons-vue';
import AppLoading from '../components/AppLoading.vue';
import PartCard from '../components/PartCard.vue';
import SearchFilters from '../components/SearchFilters.vue';
import { api } from '../api';
import { loadMeta, metaState } from '../stores/meta';
import { useCompare } from '../stores/compare';
import type {
  CategoryNode,
  FilterCriterion,
  FilterDrafts,
  FilterSpec,
  FootprintRef,
  PartSummary,
  SearchRequest,
  SearchResponse,
} from '../types';

type SortKey = 'name' | 'stock_desc' | 'stock_asc' | 'updated_desc';

const PAGE_SIZE = 12;
const router = useRouter();
const route = useRoute();
const compare = useCompare();

const categories = ref<CategoryNode[]>([]);
const footprints = ref<FootprintRef[]>([]);
const selectedCategoryId = ref<number | null>(null);
const selectedFootprintId = ref<number | null>(null);
const inStockOnly = ref(false);
const filterSpecs = ref<FilterSpec[]>([]);
const drafts = ref<FilterDrafts>({});
const filtersLoading = ref(false);

const searchInput = ref('');
const sort = ref<SortKey>('name');
const page = ref(1);
const total = ref(0);
const items = ref<PartSummary[]>([]);
const lastResponse = ref<SearchResponse | null>(null);
const loading = ref(false);
const error = ref('');
const initError = ref('');
const initializing = ref(true);
const drawerOpen = ref(false);

const noInventory = computed(() => {
  const meta = metaState.data;
  return !!meta && !meta.demo_mode && meta.counts.parts === 0;
});

function firstQuery(value: unknown): string {
  if (typeof value === 'string') return value;
  if (Array.isArray(value) && typeof value[0] === 'string') return value[0];
  return '';
}

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : '请求失败，请稍后重试';
}

function categoryExists(categoryId: number): boolean {
  for (const root of categories.value) {
    if (root.id === categoryId) return true;
    for (const child of root.children) if (child.id === categoryId) return true;
  }
  return false;
}

function loadFilterValues(): void {
  drafts.value = {};
}

async function loadFilters(): Promise<void> {
  if (selectedCategoryId.value === null) {
    filterSpecs.value = [];
    loadFilterValues();
    return;
  }
  filtersLoading.value = true;
  try {
    const response = await api.getFilters(selectedCategoryId.value);
    filterSpecs.value = response.parameters;
    loadFilterValues();
  } catch (err) {
    filterSpecs.value = [];
    loadFilterValues();
    throw err;
  } finally {
    filtersLoading.value = false;
  }
}

function buildCriteria(): FilterCriterion[] {
  const result: FilterCriterion[] = [];
  for (const spec of filterSpecs.value) {
    const draft = drafts.value[spec.name];
    if (!draft) continue;
    if (spec.type === 'range') {
      const criterion: FilterCriterion = { name: spec.name };
      if (draft.min !== undefined) criterion.min = draft.min;
      if (draft.max !== undefined) criterion.max = draft.max;
      if (criterion.min !== undefined || criterion.max !== undefined) result.push(criterion);
    } else if (spec.type === 'enum') {
      if (draft.values?.length) result.push({ name: spec.name, values: draft.values });
    } else if (draft.text?.trim()) {
      result.push({ name: spec.name, text: draft.text.trim() });
    }
  }
  return result;
}

function syncQuery(): void {
  const query: Record<string, string> = {};
  if (searchInput.value.trim()) query.q = searchInput.value.trim();
  if (selectedCategoryId.value !== null) query.category = String(selectedCategoryId.value);
  if (selectedFootprintId.value !== null) query.footprint = String(selectedFootprintId.value);
  if (inStockOnly.value) query.stock = '1';
  router.replace({ path: '/search', query }).catch(() => undefined);
}

async function runSearch(resetPage = false): Promise<void> {
  if (resetPage) page.value = 1;
  loading.value = true;
  error.value = '';
  try {
    const body: SearchRequest = {
      q: searchInput.value.trim(),
      category_id: selectedCategoryId.value,
      footprint_id: selectedFootprintId.value,
      in_stock_only: inStockOnly.value,
      filters: buildCriteria(),
      page: page.value,
      page_size: PAGE_SIZE,
      sort: sort.value,
    };
    const response = await api.searchParts(body);
    const maxPage = Math.max(1, Math.ceil(response.total / PAGE_SIZE));
    if (page.value > maxPage) {
      page.value = maxPage;
      await runSearch(false);
      return;
    }
    items.value = response.items;
    total.value = response.total;
    lastResponse.value = response;
  } catch (err) {
    error.value = errorMessage(err);
    items.value = [];
    total.value = 0;
    lastResponse.value = null;
  } finally {
    loading.value = false;
  }
}

async function loadInitial(): Promise<void> {
  initializing.value = true;
  initError.value = '';
  try {
    const [categoryData, footprintData] = await Promise.all([
      api.getCategories(),
      api.getFootprints(),
      loadMeta().catch(() => null),
    ]);
    categories.value = categoryData;
    footprints.value = footprintData;

    const initialQuery = firstQuery(route.query.q);
    if (initialQuery) searchInput.value = initialQuery;
    const initialCategory = Number(firstQuery(route.query.category));
    if (Number.isFinite(initialCategory) && initialCategory > 0 && categoryExists(initialCategory)) {
      selectedCategoryId.value = initialCategory;
    }
    const initialFootprint = Number(firstQuery(route.query.footprint));
    if (Number.isFinite(initialFootprint) && initialFootprint > 0) {
      selectedFootprintId.value = initialFootprint;
    }
    inStockOnly.value = firstQuery(route.query.stock) === '1';

    if (selectedCategoryId.value !== null) await loadFilters();
    await runSearch(true);
  } catch (err) {
    initError.value = errorMessage(err);
  } finally {
    initializing.value = false;
  }
}

async function handleCategoryChange(categoryId: number | null): Promise<void> {
  selectedCategoryId.value = categoryId;
  loadFilterValues();
  try {
    await loadFilters();
  } catch (err) {
    error.value = errorMessage(err);
    items.value = [];
    total.value = 0;
    return;
  }
  page.value = 1;
  syncQuery();
  await runSearch(true);
}

function handleFootprintChange(footprintId: number | null): void {
  selectedFootprintId.value = footprintId;
  page.value = 1;
  syncQuery();
  void runSearch(true);
}

function handleStockChange(value: boolean): void {
  inStockOnly.value = value;
  page.value = 1;
  syncQuery();
  void runSearch(true);
}

function handleDraftsChange(value: FilterDrafts): void {
  drafts.value = value;
}

function submitSearch(): void {
  syncQuery();
  void runSearch(true);
}

function applyFilters(): void {
  drawerOpen.value = false;
  syncQuery();
  void runSearch(true);
}

function resetFilters(): void {
  selectedCategoryId.value = null;
  selectedFootprintId.value = null;
  inStockOnly.value = false;
  filterSpecs.value = [];
  loadFilterValues();
  page.value = 1;
  syncQuery();
  void runSearch(true);
}

function handleSortChange(value: SortKey): void {
  sort.value = value;
  page.value = 1;
  void runSearch(true);
}

function handlePageChange(nextPage: number): void {
  page.value = nextPage;
  void runSearch(false);
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function showLoginHint(): void {
  ElMessage.info('如果浏览器没有弹出登录框，请刷新页面后再试。');
}

onMounted(loadInitial);
</script>

<template>
  <div v-if="initializing" class="page-state">
    <AppLoading label="正在读取分类与器件数据…" />
  </div>

  <div v-else-if="initError" class="page-state page-state--error">
    <span class="eyebrow">CONNECTION</span>
    <h1>查询页初始化失败</h1>
    <p>{{ initError }}</p>
    <el-button type="primary" @click="loadInitial">重试</el-button>
    <button type="button" class="text-button" @click="showLoginHint">登录提示</button>
  </div>

  <div v-else class="container search-page">
    <div class="page-heading">
      <div>
        <span class="eyebrow">PARTS</span>
        <h1>器件查询</h1>
        <p class="muted">按型号、分类、封装和参数筛选实验室库存。</p>
      </div>
      <router-link to="/compare" class="text-link compare-link">
        对比列表
        <span v-if="compare.count.value" class="nav-badge">{{ compare.count.value }}</span>
      </router-link>
    </div>

    <form class="search-bar" @submit.prevent="submitSearch">
      <el-input
        v-model="searchInput"
        size="large"
        clearable
        placeholder="输入型号、名称或关键词，例如 LM358 / 10kΩ / LDO"
        aria-label="搜索器件"
      >
        <template #prefix><el-icon><Search /></el-icon></template>
      </el-input>
      <el-button type="primary" size="large" native-type="submit">搜索</el-button>
      <el-button class="mobile-filter-button" size="large" @click="drawerOpen = true">筛选</el-button>
    </form>

    <div class="search-layout">
      <aside class="search-sidebar">
        <SearchFilters
          :categories="categories"
          :footprints="footprints"
          :filters-specs="filterSpecs"
          :category-id="selectedCategoryId"
          :footprint-id="selectedFootprintId"
          :in-stock-only="inStockOnly"
          :drafts="drafts"
          :loading-filters="filtersLoading"
          @update:categoryId="handleCategoryChange"
          @update:footprintId="handleFootprintChange"
          @update:inStockOnly="handleStockChange"
          @update:drafts="handleDraftsChange"
          @apply="applyFilters"
          @reset="resetFilters"
        />
      </aside>

      <section class="search-results">
        <div class="results-toolbar">
          <span class="muted">共 <strong>{{ total }}</strong> 个结果</span>
          <div class="results-toolbar__right">
            <span class="muted small" title="混合库存按已计数部分排序">排序（已计数部分优先）</span>
            <el-select v-model="sort" size="small" class="sort-select" @change="handleSortChange">
              <el-option label="名称" value="name" />
              <el-option label="库存从高到低（免计数靠后）" value="stock_desc" />
              <el-option label="库存从低到高（免计数靠后）" value="stock_asc" />
              <el-option label="最近更新" value="updated_desc" />
            </el-select>
          </div>
        </div>

        <div v-if="lastResponse?.stale" class="inline-banner inline-banner--warn">
          Part-DB 暂时不可用，当前显示的是上次读取的缓存结果。
        </div>

        <div v-if="loading" class="results-state">
          <AppLoading compact label="正在从 Part-DB 读取器件…" />
        </div>

        <div v-else-if="error" class="results-state results-state--error">
          <h3>这次查询没有完成</h3>
          <p>{{ error }}</p>
          <el-button type="primary" plain @click="runSearch(false)">重试</el-button>
        </div>

        <div v-else-if="!items.length" class="results-state empty-state">
          <span class="eyebrow">EMPTY</span>
          <h3>{{ noInventory ? 'Part-DB 里还没有器件数据' : '没有匹配的器件' }}</h3>
          <p v-if="noInventory">管理员先把器件录入 Part-DB 后，这里会自动出现。也可以先看看演示模式下的页面。</p>
          <p v-else>试试减少筛选条件，或者换一个型号 / 分类关键词。</p>
          <div class="empty-actions">
            <el-button v-if="!noInventory" @click="resetFilters">清除筛选条件</el-button>
            <a
              v-if="metaState.data?.partdb_public_url"
              class="pill-link"
              :href="metaState.data.partdb_public_url"
              target="_blank"
              rel="noopener noreferrer"
            >前往 Part-DB</a>
          </div>
        </div>

        <template v-else>
          <div class="part-list">
            <PartCard v-for="part in items" :key="part.id" :part="part" />
          </div>
          <div v-if="total > PAGE_SIZE" class="pagination-row">
            <el-pagination
              background
              layout="prev, pager, next"
              :total="total"
              :page-size="PAGE_SIZE"
              :current-page="page"
              @current-change="handlePageChange"
            />
          </div>
        </template>
      </section>
    </div>

    <el-drawer v-model="drawerOpen" title="筛选" direction="ltr" size="88%" class="filter-drawer">
      <SearchFilters
        :categories="categories"
        :footprints="footprints"
        :filters-specs="filterSpecs"
        :category-id="selectedCategoryId"
        :footprint-id="selectedFootprintId"
        :in-stock-only="inStockOnly"
        :drafts="drafts"
        :loading-filters="filtersLoading"
        @update:categoryId="handleCategoryChange"
        @update:footprintId="handleFootprintChange"
        @update:inStockOnly="handleStockChange"
        @update:drafts="handleDraftsChange"
        @apply="applyFilters"
        @reset="resetFilters"
      />
    </el-drawer>
  </div>
</template>
