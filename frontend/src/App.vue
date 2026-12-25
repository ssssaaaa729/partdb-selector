<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue';
import AppHeader from './components/AppHeader.vue';
import { loadMeta, metaState, startMetaPolling, stopMetaPolling } from './stores/meta';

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
    <main class="app-main">
      <router-view />
    </main>
    <footer class="app-footer">
      <div class="container app-footer__inner">
        <div class="app-footer__brand">
          <strong>元器件查询与选型</strong>
          <span class="muted"> · 库存查询与领用归还</span>
        </div>
        <p class="muted">
          数据源为实验室 Part-DB；库存数量以页面最后更新时间为准。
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
