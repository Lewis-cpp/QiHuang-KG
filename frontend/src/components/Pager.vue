<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { number } from '../labels'

// Relation and evidence endpoints have a lower cap than the search catalog.
const MAX_OFFSET = 10000
const props = defineProps<{ total: number; limit: number; offset: number; maxOffset?: number; disabled?: boolean }>()
const emit = defineEmits<{ change: [offset: number] }>()

const page = computed(() => Math.floor(props.offset / props.limit) + 1)
const pages = computed(() => Math.max(1, Math.ceil(props.total / props.limit)))
const reachable = computed(() => Math.min(pages.value, Math.floor((props.maxOffset ?? MAX_OFFSET) / props.limit) + 1))
const capped = computed(() => pages.value > reachable.value && page.value >= reachable.value)
const destination = ref<number | ''>('')
watch(page, () => { destination.value = '' })
function jump() {
  const value = Number(destination.value)
  if (Number.isInteger(value) && value >= 1 && value <= reachable.value && value !== page.value) go(value)
}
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
    <form v-if="reachable > 5" class="page-jump" @submit.prevent="jump">
      <label>前往 <input v-model.number="destination" type="number" inputmode="numeric" min="1" :max="reachable"
        :disabled="disabled" required aria-label="页码" :placeholder="String(page)"> 页</label>
      <button class="ghost-button" :disabled="disabled || !destination || destination === page" type="submit">跳转</button>
    </form>
    <span v-if="capped" class="pager-note">结果过多，请细化条件</span>
  </nav>
</template>

<style scoped>
.page-jump { display:flex; align-items:center; gap:10px; font-size:14px; color:var(--qh-ink-secondary); }
.page-jump input { width:78px; padding:6px; border:1px solid var(--qh-border); border-radius:9px; text-align:center; }
.page-jump input,.page-jump button { min-height:40px; }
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
  min-height: 40px;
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
