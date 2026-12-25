<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router';
import { ElMessage } from 'element-plus';
import { Search } from '@element-plus/icons-vue';
import AppLoading from '../components/AppLoading.vue';
import PartCard from '../components/PartCard.vue';
import SearchFilters from '../components/SearchFilters.vue';
import { api } from '../api';
import { metaState } from '../stores/meta';
import { useCompare } from '../stores/compare';
import { cachedSearch, readSearchQuery, saveSearch, searchKey, searchQuery } from '../stores/search';
import type { SearchState, SortKey } from '../stores/search';
import { acknowledgeParts, partsToRefresh, rememberStock, retainConfirmedStock, stockEpoch } from '../stores/stockSync';
import type { CategoryNode, FilterCriterion, FilterDrafts, FilterSpec, FootprintRef,
  PartSummary, SearchRequest, SearchResponse } from '../types';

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
const pageSize = ref(12);
const total = ref(0);
const items = ref<PartSummary[]>([]);
const lastResponse = ref<SearchResponse | null>(null);
const loading = ref(false);
const error = ref('');
const initError = ref('');
const initializing = ref(true);
const drawerOpen = ref(false);
let active = true;
let requestSequence = 0;
let filterSequence = 0;
let navigationSequence = 0;
let resultKey = '';
let refreshController: AbortController | undefined;
const refreshingStock = ref(false);
let syncedQueryKey = '';
let metadataReady = false;
let loadedFilterCategory: number | null | undefined;

const noInventory = computed(() => {
  const meta = metaState.data;
  return !!meta?.available && !meta.demo_mode && meta.counts.parts === 0;
});
function state(): SearchState {
  return { q: searchInput.value, category: selectedCategoryId.value, footprint: selectedFootprintId.value,
    stock: inStockOnly.value, drafts: drafts.value, sort: sort.value, page: page.value, pageSize: pageSize.value };
}
function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : '请求失败，请稍后重试';
}
function categoryExists(id: number): boolean {
  const contains = (nodes: CategoryNode[]): boolean => nodes.some((node) => node.id === id || contains(node.children));
  return contains(categories.value);
}
function loadFilterValues(): void { drafts.value = {}; }
async function loadFilters(): Promise<boolean> {
  const sequence = ++filterSequence;
  const category = selectedCategoryId.value;
  filterSpecs.value = [];
  if (category === null) { filtersLoading.value = false; loadedFilterCategory = null; return true; }
  filtersLoading.value = true;
  try {
    const response = await api.getFilters(category);
    if (!active || sequence !== filterSequence) return false;
    filterSpecs.value = response.parameters;
    loadedFilterCategory = category;
    return true;
  } catch (err) {
    if (!active || sequence !== filterSequence) return false;
    throw err;
  } finally {
    if (active && sequence === filterSequence) filtersLoading.value = false;
  }
}
function buildCriteria(values = drafts.value): FilterCriterion[] {
  const result: FilterCriterion[] = [];
  for (const spec of filterSpecs.value) {
    const draft = values[spec.name];
    if (!draft) continue;
    if (spec.type === 'range') {
      const criterion: FilterCriterion = { name: spec.name };
      if (draft.min !== undefined) criterion.min = draft.min;
      if (draft.max !== undefined) criterion.max = draft.max;
      if (criterion.min !== undefined || criterion.max !== undefined) result.push(criterion);
    } else if (spec.type === 'enum') {
      if (draft.values?.length) result.push({ name: spec.name, values: draft.values });
    } else if (draft.text?.trim()) result.push({ name: spec.name, text: draft.text.trim() });
  }
  return result;
}
function syncQuery(value = state()): void {
  syncedQueryKey = searchKey(value);
  void router.replace({ path: '/search', query: searchQuery(value) }).catch(() => undefined);
}
function saveCurrent(top = window.scrollY): void {
  if (lastResponse.value && resultKey) saveSearch(resultKey, { ...lastResponse.value,
    items: retainConfirmedStock(items.value, lastResponse.value.stock_revision) }, top);
}
function showCached(key: string): void {
  const cached = cachedSearch(key);
  if (!cached) return;
  resultKey = key;
  items.value = retainConfirmedStock(cached.response.items, cached.response.stock_revision);
  total.value = cached.response.total;
  lastResponse.value = { ...cached.response, items: items.value, stale: true };
}
async function runSearch(resetPage = false): Promise<void> {
  if (resetPage) page.value = 1;
  const request = ++requestSequence;
  const current = () => active && request === requestSequence;
  refreshController?.abort();
  const controller = new AbortController();
  refreshController = controller;
  const requested = state();
  const key = searchKey(requested);
  syncQuery(requested);
  loading.value = true;
  refreshingStock.value = false;
  error.value = '';
  if (resultKey !== key) {
    saveCurrent();
    resultKey = '';
    items.value = [];
    total.value = 0;
    lastResponse.value = null;
    showCached(key);
  } else if (lastResponse.value) {
    items.value = retainConfirmedStock(items.value, lastResponse.value.stock_revision);
    lastResponse.value = { ...lastResponse.value, items: items.value, stale: true };
  }
  const refreshIds = partsToRefresh();
  let stockFailed = false;
  const render = (response: SearchResponse, final = true) => {
    const stale = response.stale || stockFailed;
    items.value = stale ? retainConfirmedStock(response.items, response.stock_revision) : response.items;
    total.value = response.total;
    lastResponse.value = { ...response, items: items.value, stale };
    const completed = { ...requested, page: response.page, pageSize: response.page_size };
    resultKey = final ? searchKey(completed) : key;
    if (final) {
      page.value = response.page;
      pageSize.value = response.page_size;
      if (!stale) acknowledgeParts(refreshIds);
      syncQuery(completed);
      saveCurrent();
    }
  };
  const isCurrentResponse = (epoch: number) => {
    if (!current()) return false;
    // A detail or movement observation could have arrived mid-request.
    if (epoch !== stockEpoch()) { void runSearch(false); return false; }
    return true;
  };
  try {
    if ((filtersLoading.value || loadedFilterCategory !== requested.category) && !await loadFilters()) return;
    if (!current()) return;
    const body: SearchRequest = {
      q: requested.q.trim(), category_id: requested.category, footprint_id: requested.footprint,
      in_stock_only: requested.stock, filters: buildCriteria(requested.drafts), page: requested.page,
      page_size: requested.pageSize, sort: requested.sort,
    };
    let epoch = stockEpoch();
    let response = await api.searchParts(body, 'preview');
    if (!isCurrentResponse(epoch)) return;
    // Compatibility with a previous backend during an image switch. The current
    // backend uses its shared observations, not a second browser stock fetch.
    if (response.stock_refresh_needed === undefined && refreshIds.length) {
      await Promise.all(refreshIds.map(async (id) => {
        try {
          const stock = await api.getPartStock(id);
          if (!current()) return;
          rememberStock(stock);
          if (stock.stock_stale) stockFailed = true;
        } catch { stockFailed = true; }
      }));
      if (!current()) return;
      epoch = stockEpoch();
      response = await api.searchParts(body);
      if (!isCurrentResponse(epoch)) return;
    }
    refreshingStock.value = response.stock_refresh_needed === true;
    render(response, !refreshingStock.value);
    loading.value = false;
    if (!refreshingStock.value) return;
    // The server coalesces callers and waits at most a few seconds per request.
    // A finite continuation handles long sweeps without permanent polling.
    const deadline = Date.now() + 120_000;
    while (current() && response.stock_refresh_needed && Date.now() < deadline) {
      epoch = stockEpoch();
      response = await api.searchParts(body, 'refresh', controller.signal);
      if (!isCurrentResponse(epoch)) return;
      render(response, !response.stock_refresh_needed);
      if (response.stock_refresh_needed) await new Promise(resolve => setTimeout(resolve, 250));
    }
    if (current() && response.stock_refresh_needed) {
      error.value = '库存仍在更新，已保留当前结果。';
      if (lastResponse.value) lastResponse.value = { ...lastResponse.value, stale: true };
    }
  } catch (err) {
    if (!current()) return;
    error.value = errorMessage(err);
    if (lastResponse.value) {
      items.value = retainConfirmedStock(items.value, lastResponse.value.stock_revision);
      lastResponse.value = { ...lastResponse.value, items: items.value, stale: true };
    }
  } finally {
    if (current()) {
      loading.value = false;
      refreshingStock.value = false;
    }
  }
}
async function restoreRoute(restoreScroll = false): Promise<void> {
  const navigation = ++navigationSequence;
  requestSequence++;
  const initial = readSearchQuery(route.query);
  searchInput.value = initial.q;
  selectedCategoryId.value = initial.category !== null && categoryExists(initial.category) ? initial.category : null;
  selectedFootprintId.value = initial.footprint;
  inStockOnly.value = initial.stock;
  sort.value = initial.sort;
  page.value = initial.page;
  pageSize.value = initial.pageSize;
  drafts.value = initial.drafts;
  const key = searchKey(state());
  const cached = cachedSearch(key);
  if (cached) showCached(key);
  // Render controls and any cached cards while the initial search is in flight.
  initializing.value = false;
  const search = runSearch(false);
  const request = requestSequence;
  await nextTick();
  if (active && navigation === navigationSequence && request === requestSequence) {
    window.scrollTo({ top: restoreScroll ? cached?.scrollTop ?? 0 : 0 });
  }
  await search;
}
async function loadInitial(): Promise<void> {
  initializing.value = true;
  initError.value = '';
  error.value = '';
  // Metadata can fail too: retain the previous result before making any requests.
  const initial = readSearchQuery(route.query);
  const cached = cachedSearch(searchKey(initial));
  if (cached) {
    searchInput.value = initial.q;
    selectedCategoryId.value = initial.category;
    selectedFootprintId.value = initial.footprint;
    inStockOnly.value = initial.stock;
    drafts.value = initial.drafts;
    sort.value = initial.sort;
    page.value = initial.page;
    pageSize.value = initial.pageSize;
    showCached(searchKey(initial));
  }
  try {
    const [categoryData, footprintData] = await Promise.all([
      api.getCategories(), api.getFootprints(),
    ]);
    if (!active) return;
    categories.value = categoryData;
    footprints.value = footprintData;
    metadataReady = true;
    await restoreRoute(true);
  } catch (err) {
    if (active) {
      if (lastResponse.value) error.value = errorMessage(err);
      else initError.value = errorMessage(err);
    }
  } finally {
    if (active && initializing.value) {
      initializing.value = false;
      if (cached) {
        await nextTick();
        if (active) window.scrollTo({ top: cached.scrollTop });
      }
    }
  }
}
async function handleCategoryChange(categoryId: number | null): Promise<void> {
  navigationSequence++;
  requestSequence++;
  selectedCategoryId.value = categoryId;
  loadFilterValues();
  try {
    if (!await loadFilters()) return;
    await runSearch(true);
  } catch (err) { error.value = errorMessage(err); loading.value = false; }
}
function handleFootprintChange(value: number | null): void {
  selectedFootprintId.value = value;
  void runSearch(true);
}
function handleStockChange(value: boolean): void { inStockOnly.value = value; void runSearch(true); }
function handleDraftsChange(value: FilterDrafts): void { drafts.value = value; }
function submitSearch(): void { void runSearch(true); }
function applyFilters(): void { drawerOpen.value = false; void runSearch(true); }
function resetFilters(): void {
  navigationSequence++;
  filterSequence++;
  selectedCategoryId.value = null;
  selectedFootprintId.value = null;
  inStockOnly.value = false;
  filterSpecs.value = [];
  filtersLoading.value = false;
  loadedFilterCategory = null;
  loadFilterValues();
  void runSearch(true);
}
function handleSortChange(value: SortKey): void { sort.value = value; void runSearch(true); }
function handlePageChange(value: number): void {
  page.value = value;
  void runSearch(false);
  window.scrollTo({ top: 0, behavior: 'smooth' });
}
function handlePageSizeChange(value: number): void { pageSize.value = value; void runSearch(true); }
function retrySearch(): void {
  if (!metadataReady) void loadInitial();
  else void runSearch(false);
}
function showLoginHint(): void { ElMessage.info('如果浏览器没有弹出登录框，请刷新页面后再试。'); }
watch(() => route.query, () => {
  const key = searchKey(readSearchQuery(route.query));
  if (metadataReady && route.name === 'search' && key !== syncedQueryKey && key !== searchKey(state())) {
    saveCurrent();
    void restoreRoute(false);
  }
});
onBeforeRouteLeave(() => { saveCurrent(); requestSequence++; filterSequence++; navigationSequence++; refreshController?.abort(); });
onBeforeUnmount(() => { active = false; requestSequence++; filterSequence++; navigationSequence++; refreshController?.abort(); });
onMounted(loadInitial);
</script>

<template>
  <div v-if="initializing && !lastResponse" class="page-state">
    <AppLoading label="正在读取分类与封装…" />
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

    <form class="search-bar" :inert="initializing || undefined" @submit.prevent="submitSearch">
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
      <aside class="search-sidebar" :inert="initializing || undefined">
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
          <span class="muted"><template v-if="lastResponse">共 <strong>{{ total }}</strong> 个结果</template></span>
          <div class="results-toolbar__right" :inert="initializing || undefined">
            <span class="muted small" title="混合库存按已计数部分排序">排序（已计数部分优先）</span>
            <el-select v-model="sort" size="small" class="sort-select" @change="handleSortChange">
              <el-option label="名称" value="name" />
              <el-option label="库存从高到低（免计数靠后）" value="stock_desc" />
              <el-option label="库存从低到高（免计数靠后）" value="stock_asc" />
              <el-option label="最近更新" value="updated_desc" />
            </el-select>
          </div>
        </div>

        <div v-if="lastResponse?.stale || (error && lastResponse)" class="inline-banner" role="status">
          库存最后更新：{{ lastResponse?.source_loaded_at ? new Date(lastResponse.source_loaded_at).toLocaleString('zh-CN') : '暂无记录' }}
        </div>
        <p v-if="refreshingStock" class="muted" role="status">显示缓存结果，正在后台更新库存…</p>
        <p v-else-if="(loading || initializing) && lastResponse" class="muted" role="status">正在同步库存与搜索结果…</p>
        <p v-else-if="error && lastResponse" class="muted" role="status">
          {{ error }} <button type="button" class="text-button" @click="retrySearch">重试</button>
        </p>

        <div v-if="loading && !lastResponse" class="results-state">
          <AppLoading compact label="正在从 Part-DB 读取器件…" />
        </div>

        <div v-else-if="error && !lastResponse" class="results-state results-state--error">
          <h3>这次查询没有完成</h3>
          <p>{{ error }}</p>
          <el-button type="primary" plain @click="retrySearch">重试</el-button>
        </div>

        <div v-else-if="!items.length && refreshingStock" class="results-state">
          <p>缓存中暂无符合条件的器件，正在核对库存。</p>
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
          <div v-if="total > 0" class="pagination-row" :inert="initializing || undefined">
            <el-pagination
              background
              layout="sizes, prev, pager, next"
              :page-sizes="[12, 24, 48]"
              :total="total"
              :page-size="lastResponse?.page_size ?? pageSize"
              :current-page="lastResponse?.page ?? page"
              @current-change="handlePageChange"
              @size-change="handlePageSizeChange"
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
