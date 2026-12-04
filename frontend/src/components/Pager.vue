<script setup lang="ts">
import { computed } from 'vue'
import { number } from '../labels'

// The API caps offset at 10000 (spec §2.2), so pages past that are unreachable.
const MAX_OFFSET = 10000
const props = defineProps<{ total: number; limit: number; offset: number; disabled?: boolean }>()
const emit = defineEmits<{ change: [offset: number] }>()

const page = computed(() => Math.floor(props.offset / props.limit) + 1)
const pages = computed(() => Math.max(1, Math.ceil(props.total / props.limit)))
const reachable = computed(() => Math.min(pages.value, Math.floor(MAX_OFFSET / props.limit) + 1))
const capped = computed(() => pages.value > reachable.value && page.value >= reachable.value)
const go = (target: number) => emit('change', (target - 1) * props.limit)
</script>

<template>
  <nav v-if="total > limit" class="pager pager-bar" aria-label="分页">
    <div class="pager-controls">
      <button
        type="button"
        class="ghost-button pager-btn"
        :disabled="disabled || page <= 1"
        @click="go(page - 1)"
      >上一页</button>
      <span class="pager-status">第 {{ number(page) }} / {{ number(pages) }} 页</span>
      <button
        type="button"
        class="ghost-button pager-btn"
        :disabled="disabled || page >= reachable"
        @click="go(page + 1)"
      >下一页</button>
    </div>
    <span v-if="capped" class="pager-note">结果过多，请细化条件</span>
  </nav>
</template>

<style scoped>
.pager-bar {
  justify-content: space-between;
  gap: var(--qh-space-2) var(--qh-space-4);
  margin-top: var(--qh-space-4);
  padding-top: var(--qh-space-3);
  border-top: 1px solid var(--qh-border-subtle);
}

.pager-controls {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-3);
}

.pager-btn {
  touch-action: manipulation;
  min-height: 34px;
  padding: 5px 14px;
}

.pager-status {
  font-size: var(--qh-text-sm);
  color: var(--qh-ink-muted);
}

@media (max-width: 720px) {
  .pager-controls {
    width: 100%;
    justify-content: space-between;
  }
}
</style>
