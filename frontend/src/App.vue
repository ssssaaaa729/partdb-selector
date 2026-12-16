<script setup lang="ts">
import { computed, onMounted, onUnmounted } from 'vue';
import AppHeader from './components/AppHeader.vue';
import { loadMeta, metaState, startMetaPolling, stopMetaPolling } from './stores/meta';

const sourceLoadedLabel = computed(() => {
  const value = metaState.data?.source_loaded_at;
  return value ? new Date(value).toLocaleString('zh-CN') : '';
});

onMounted(() => {
  loadMeta().catch(() => {
    // Views render their own retry/error states. The header remains usable.
  });
  startMetaPolling();
});

onUnmounted(stopMetaPolling);
</script>

<template>
  <div class="app-shell">
    <AppHeader />
    <div v-if="metaState.data?.demo_mode" class="global-banner global-banner--demo">
      <span class="global-banner__badge">演示数据</span>
      <span>当前使用本地演示数据，不代表实验室真实库存；接入 Part-DB 后自动切换为真实数据。</span>
    </div>
    <div v-else-if="metaState.data && !metaState.data.available" class="global-banner global-banner--unavailable" role="status">
      <span class="global-banner__badge">暂不可用</span>
      <span>目录数据尚未加载成功，Selector 正在后台重试；请稍后重试当前页面。</span>
    </div>
    <div v-else-if="metaState.data?.stale" class="global-banner global-banner--stale" role="status">
      <span class="global-banner__badge">旧数据</span>
      <span>
        <template v-if="metaState.data.refreshing">目录正在后台更新，当前仍显示上次成功读取的数据。</template>
        <template v-else>目录数据已过期，当前仍显示上次成功读取的数据。</template>
        <template v-if="sourceLoadedLabel">最后更新：{{ sourceLoadedLabel }}。</template>
      </span>
    </div>
    <div v-else-if="metaState.data?.refreshing" class="global-banner" role="status">
      <span class="global-banner__badge">更新中</span>
      <span>正在后台更新目录数据。</span>
    </div>
    <main class="app-main">
      <router-view />
    </main>
    <footer class="app-footer">
      <div class="container app-footer__inner">
        <div class="app-footer__brand">
          <strong>元器件查询与选型</strong>
          <span class="muted"> · 只读查询站</span>
        </div>
        <p class="muted">
          数据源为实验室 Part-DB；库存取用与归还仍在原系统完成。
          <a
            v-if="metaState.data?.partdb_public_url"
            :href="metaState.data.partdb_public_url"
            target="_blank"
            rel="noopener noreferrer"
          >打开 Part-DB</a>
        </p>
      </div>
    </footer>
  </div>
</template>
