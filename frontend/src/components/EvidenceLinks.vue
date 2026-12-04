<script setup lang="ts">
import { ref, useId } from 'vue'

defineProps<{ ids: string[] }>()
const open = ref(false)
const listId = useId()
</script>

<template>
  <span v-if="!ids.length" class="muted">—</span>
  <RouterLink
    v-else-if="ids.length === 1"
    class="text-link ev-single"
    :to="`/evidence/${encodeURIComponent(ids[0])}`"
  >证据</RouterLink>
  <span v-else class="evidence-links" :class="{ 'is-open': open }">
    <button
      type="button"
      class="text-button ev-toggle"
      :aria-expanded="open"
      :aria-controls="listId"
      @click="open = !open"
    >{{ ids.length }} 条证据<span class="ev-caret" aria-hidden="true">{{ open ? '▴' : '▾' }}</span></button>
    <span v-if="open" :id="listId" class="evidence-list">
      <RouterLink
        v-for="(id, i) in ids"
        :key="id"
        class="text-link ev-item-link"
        :to="`/evidence/${encodeURIComponent(id)}`"
      >证据 {{ i + 1 }}</RouterLink>
    </span>
  </span>
</template>

<style scoped>
.ev-single {
  font-size: var(--qh-text-xs);
  white-space: nowrap;
}

.evidence-links {
  display: inline-flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--qh-space-1);
  min-width: 0;
}

.ev-toggle {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 0;
  font-size: var(--qh-text-xs);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  touch-action: manipulation;
}

.ev-caret {
  font-size: var(--qh-text-xs);
  line-height: 1;
  opacity: 0.75;
}

.evidence-list {
  display: flex;
  flex-wrap: wrap;
  gap: var(--qh-space-1) var(--qh-space-2);
}

.ev-item-link {
  font-size: var(--qh-text-xs);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
</style>
