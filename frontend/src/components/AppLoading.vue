<script setup lang="ts">
withDefaults(defineProps<{
  label?: string;
  compact?: boolean;
}>(), {
  label: '正在读取数据…',
  compact: false,
});
</script>

<template>
  <div class="app-loading" :class="{ 'app-loading--compact': compact }" role="status" aria-live="polite">
    <img src="/assets/flower-loader-v2.svg" alt="" class="app-loading__art" />
    <p class="app-loading__label">{{ label }}</p>
  </div>
</template>
