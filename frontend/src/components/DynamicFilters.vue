<script setup lang="ts">
import type { FilterDraft, FilterDrafts, FilterSpec } from '../types';

const props = defineProps<{
  filters: FilterSpec[];
  modelValue: FilterDrafts;
}>();

const emit = defineEmits<{
  (event: 'update:modelValue', value: FilterDrafts): void;
}>();

function draftFor(name: string): FilterDraft {
  return props.modelValue[name] ?? { values: [], text: '' };
}

function patchDraft(name: string, patch: Partial<FilterDraft>): void {
  const next: FilterDrafts = {
    ...props.modelValue,
    [name]: { ...draftFor(name), ...patch },
  };
  emit('update:modelValue', next);
}

function onValueChecked(name: string, values: string[]): void {
  patchDraft(name, { values });
}

function onNumberInput(name: string, key: 'min' | 'max', event: Event): void {
  const raw = (event.target as HTMLInputElement).value.trim();
  if (raw === '') {
    patchDraft(name, { [key]: undefined });
    return;
  }
  const parsed = Number(raw);
  patchDraft(name, { [key]: Number.isFinite(parsed) ? parsed : undefined });
}

function onTextInput(name: string, value: string): void {
  patchDraft(name, { text: value });
}
</script>

<template>
  <div v-if="!filters.length" class="muted small dynamic-filters-empty">该类别暂无可用的参数条件。</div>
  <div v-else class="dynamic-filters">
    <div v-for="spec in filters" :key="spec.name" class="dynamic-filter">
      <div class="dynamic-filter__label">
        <span>{{ spec.name }}</span>
        <span v-if="spec.symbol" class="param-symbol">{{ spec.symbol }}</span>
      </div>

      <template v-if="spec.type === 'range'">
        <div class="range-inputs">
          <input
            type="number"
            step="any"
            class="filter-number"
            :placeholder="spec.min !== null ? String(spec.min) : '最小'"
            :value="draftFor(spec.name).min ?? ''"
            @input="onNumberInput(spec.name, 'min', $event)"
          />
          <span class="range-sep">—</span>
          <input
            type="number"
            step="any"
            class="filter-number"
            :placeholder="spec.max !== null ? String(spec.max) : '最大'"
            :value="draftFor(spec.name).max ?? ''"
            @input="onNumberInput(spec.name, 'max', $event)"
          />
          <span v-if="spec.unit" class="range-unit">{{ spec.unit }}</span>
        </div>
      </template>

      <template v-else-if="spec.type === 'enum'">
        <div v-if="spec.options.length" class="filter-options">
          <el-checkbox-group
            :model-value="draftFor(spec.name).values"
            class="filter-checkboxes"
            @update:model-value="onValueChecked(spec.name, $event)"
          >
            <el-checkbox
              v-for="option in spec.options"
              :key="option.value"
              :value="option.value"
              class="filter-checkbox"
            >
              <span>{{ option.label }}</span>
              <span class="option-count">{{ option.count }}</span>
            </el-checkbox>
          </el-checkbox-group>
        </div>
        <div v-else class="muted small">暂无数据</div>
      </template>

      <template v-else>
        <el-input
          :model-value="draftFor(spec.name).text"
          size="small"
          clearable
          placeholder="包含关键词"
          @update:model-value="onTextInput(spec.name, $event)"
        />
      </template>
    </div>
  </div>
</template>
