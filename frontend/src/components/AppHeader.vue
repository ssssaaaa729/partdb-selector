<script setup lang="ts">
import { useCompare } from '../stores/compare';
import { metaState } from '../stores/meta';

const compare = useCompare();
</script>

<template>
  <header class="app-header">
    <div class="container app-header__inner">
      <router-link to="/" class="brand" aria-label="回到首页">
        <img src="/assets/logo-flower.png" alt="" class="brand__logo" />
        <span class="brand__text">
          <strong>元器件选型台</strong>
          <small>微电子学院实验室 · 库存查询与领用归还</small>
        </span>
      </router-link>

      <nav class="app-nav" aria-label="主导航">
        <router-link to="/" class="app-nav__link" exact-active-class="is-active">首页</router-link>
        <router-link to="/search" class="app-nav__link" active-class="is-active">器件查询</router-link>
        <router-link to="/history" class="app-nav__link" active-class="is-active">历史记录</router-link>
        <router-link to="/compare" class="app-nav__link app-nav__link--compare" active-class="is-active">
          参数对比
          <span v-if="compare.count.value" class="nav-badge">{{ compare.count.value }}</span>
        </router-link>
      </nav>

      <div class="app-header__side">
        <span v-if="metaState.data?.demo_mode" class="header-tag header-tag--warn">演示</span>
        <a
          v-if="metaState.data?.partdb_public_url"
          :href="metaState.data.partdb_public_url"
          class="partdb-link"
          target="_blank"
          rel="noopener noreferrer"
        >Part-DB 原系统</a>
      </div>
    </div>
  </header>
</template>
