<script setup lang="ts">
import type { CategoryNode } from '../types';

withDefaults(defineProps<{
  categories: CategoryNode[];
  selectedId: number | null;
  showCounts?: boolean;
}>(), {
  showCounts: true,
});

defineEmits<{
  (event: 'select', id: number | null): void;
}>();
</script>

<template>
  <div class="category-tree">
    <button
      type="button"
      class="cat-item cat-item--all"
      :class="{ 'is-active': selectedId === null }"
      @click="$emit('select', null)"
    >
      <span>全部类别</span>
    </button>
    <div v-for="root in categories" :key="root.id" class="cat-group">
      <button
        type="button"
        class="cat-item cat-item--root"
        :class="{ 'is-active': selectedId === root.id }"
        @click="$emit('select', root.id)"
      >
        <span>{{ root.name }}</span>
        <span v-if="showCounts" class="cat-count">{{ root.part_count }}</span>
      </button>
      <div v-if="root.children.length" class="cat-children">
        <button
          v-for="child in root.children"
          :key="child.id"
          type="button"
          class="cat-item cat-item--leaf"
          :class="{ 'is-active': selectedId === child.id }"
          @click="$emit('select', child.id)"
        >
          <span>{{ child.name }}</span>
          <span v-if="showCounts" class="cat-count">{{ child.part_count }}</span>
        </button>
      </div>
    </div>
  </div>
</template>
