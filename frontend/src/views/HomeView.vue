<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';
import { ArrowRight, Search } from '@element-plus/icons-vue';
import AppLoading from '../components/AppLoading.vue';
import { api } from '../api';
import { loadMeta, metaState } from '../stores/meta';
import type { CategoryNode, MetaResponse } from '../types';

const router = useRouter();
const query = ref('');
const categories = ref<CategoryNode[]>([]);
const meta = ref<MetaResponse | null>(null);
const loading = ref(true);
const error = ref('');
const quickTerms = ['LM358', 'LDO', '电阻', '电容'];

async function load(): Promise<void> {
  loading.value = true;
  error.value = '';
  try {
    const [categoryData, metaData] = await Promise.all([api.getCategories(), loadMeta()]);
    categories.value = categoryData;
    meta.value = metaData;
  } catch (err) {
    error.value = err instanceof Error ? err.message : '读取器件目录失败';
  } finally {
    loading.value = false;
  }
}

function submitSearch(): void {
  const keyword = query.value.trim();
  router.push(keyword ? { path: '/search', query: { q: keyword } } : { path: '/search' });
}

function searchTerm(term: string): void {
  router.push({ path: '/search', query: { q: term } });
}

function openCategory(categoryId: number): void {
  router.push({ path: '/search', query: { category: String(categoryId) } });
}

function openPartdb(): void {
  const url = meta.value?.partdb_public_url || metaState.data?.partdb_public_url;
  if (url) window.open(url, '_blank', 'noopener,noreferrer');
}

onMounted(load);
</script>

<template>
  <div v-if="loading" class="page-state">
    <AppLoading label="正在整理实验室器件目录…" />
  </div>

  <div v-else-if="error" class="page-state page-state--error">
    <span class="eyebrow">CONNECTION</span>
    <h1>暂时读不到 Part-DB 的目录</h1>
    <p>{{ error }}</p>
    <el-button type="primary" @click="load">重试</el-button>
  </div>

  <div v-else class="container home">
    <section class="hero">
      <div class="hero__copy">
        <span class="eyebrow">LAB COMPONENT INDEX</span>
        <h1>找器件，从型号和参数开始</h1>
        <p class="hero__lead">
          实验室元器件的只读查询与参数化选型入口。型号、参数、库存和存放位置，统一从 Part-DB 读取。
        </p>
        <form class="hero-search" @submit.prevent="submitSearch">
          <el-input
            v-model="query"
            size="large"
            clearable
            placeholder="输入型号、名称或关键词，例如 LM358 / 10kΩ / LDO"
            aria-label="搜索器件"
          >
            <template #prefix><el-icon><Search /></el-icon></template>
          </el-input>
          <el-button type="primary" size="large" native-type="submit">查找器件</el-button>
        </form>
        <div class="hero__quick">
          <span class="muted small">试试：</span>
          <button v-for="term in quickTerms" :key="term" type="button" class="quick-chip" @click="searchTerm(term)">
            {{ term }}
          </button>
        </div>
        <div class="hero__stats">
          <span><strong>{{ meta?.counts.parts ?? '—' }}</strong> 个器件</span>
          <span><strong>{{ meta?.counts.categories ?? '—' }}</strong> 个分类</span>
          <span><strong>{{ meta?.counts.footprints ?? '—' }}</strong> 种封装</span>
        </div>
      </div>
      <div class="hero__visual" aria-hidden="true">
        <div class="hero__mark">
          <img src="/assets/logo-flower.png" alt="" />
        </div>
        <div class="hero__tag-row">
          <span>型号</span><span>参数</span><span>库存</span><span>位置</span>
        </div>
        <div class="hero__board">
          <span class="hero__board-label">Read only · Part-DB</span>
          <span class="hero__board-line"></span>
          <span class="hero__board-line hero__board-line--short"></span>
        </div>
      </div>
    </section>

    <section class="home-section">
      <div class="section-head">
        <div>
          <span class="eyebrow">CATEGORIES</span>
          <h2>按分类找器件</h2>
        </div>
        <router-link to="/search" class="text-link">全部器件 <el-icon><ArrowRight /></el-icon></router-link>
      </div>
      <div class="category-grid">
        <article v-for="root in categories" :key="root.id" class="category-card">
          <header class="category-card__head">
            <button type="button" class="category-card__title" @click="openCategory(root.id)">
              <span>{{ root.name }}</span>
              <span class="category-card__count">{{ root.part_count }} 件</span>
            </button>
          </header>
          <div class="category-card__leaves">
            <button
              v-for="child in root.children"
              :key="child.id"
              type="button"
              class="category-leaf"
              @click="openCategory(child.id)"
            >
              <span>{{ child.name }}</span>
              <span class="leaf-count">{{ child.part_count }}</span>
            </button>
            <span v-if="!root.children.length" class="muted small">该分类暂无子类入口</span>
          </div>
        </article>
      </div>
    </section>

    <section class="home-section home-section--split">
      <div class="info-card">
        <span class="eyebrow">HOW TO USE</span>
        <h2>查参数，回 Part-DB 取用</h2>
        <p>这个站只负责“找”和“选”：按型号、分类、封装、参数范围筛选器件，查数据手册和存放位置。</p>
        <ul class="check-list">
          <li>借出、归还、盘点与修改数据，请回到 Part-DB 原系统。</li>
          <li>本站使用只读令牌，所有 Part-DB 请求只在服务端发起。</li>
          <li>页面中的库存与位置来自 Part-DB，取用后请等待缓存刷新。</li>
        </ul>
        <el-button v-if="meta?.partdb_public_url" type="primary" plain @click="openPartdb">打开 Part-DB 原系统</el-button>
      </div>
      <div class="info-card info-card--soft">
        <h3>数据口径</h3>
        <dl class="fact-list">
          <div>
            <dt>库存数量</dt>
            <dd>优先读取器件参数「现存数量」；未配置时使用 Part-DB 原生库存或库位合计。</dd>
          </div>
          <div>
            <dt>存储位置</dt>
            <dd>合并 Part-DB 库位与备注中的「位置」文本，展示完整位置。</dd>
          </div>
          <div>
            <dt>数据手册</dt>
            <dd>读取备注中标注「数据手册」的链接；未录入时保留空状态。</dd>
          </div>
          <div>
            <dt>数据更新</dt>
            <dd>服务端默认缓存 60 秒；Part-DB 暂时不可用时显示上次读取结果。</dd>
          </div>
        </dl>
      </div>
    </section>
  </div>
</template>
