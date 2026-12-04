<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'

const props = defineProps<{ text: string; label?: string }>()
const copied = ref(false)
let timer: ReturnType<typeof setTimeout> | undefined

onBeforeUnmount(() => {
  if (timer) clearTimeout(timer)
})

async function copy() {
  try {
    await navigator.clipboard.writeText(props.text)
    copied.value = true
    if (timer) clearTimeout(timer)
    timer = setTimeout(() => { copied.value = false }, 1600)
  } catch { /* clipboard unavailable; the text stays selectable */ }
}
</script>

<template>
  <span class="copy-text" :class="{ 'is-copied': copied }">
    <code class="copy-code" translate="no">{{ text }}</code>
    <button
      type="button"
      class="copy-btn"
      :class="{ 'is-copied': copied }"
      :aria-label="`复制${label ?? ''}`"
      @click="copy"
    >
      <svg v-if="copied" class="copy-icon" width="12" height="12" viewBox="0 0 16 16" fill="none" aria-hidden="true">
        <path d="M3 8.5L6.5 12L13 4.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
      </svg>
      <svg v-else class="copy-icon" width="12" height="12" viewBox="0 0 16 16" fill="none" aria-hidden="true">
        <rect x="5.5" y="5.5" width="8" height="8" rx="1.5" stroke="currentColor" stroke-width="1.4" />
        <path d="M3.5 10.5H3C2.45 10.5 2 10.05 2 9.5V3C2 2.45 2.45 2 3 2H9.5C10.05 2 10.5 2.45 10.5 3V3.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" />
      </svg>
      <span>{{ copied ? '已复制' : '复制' }}</span>
    </button>
    <span class="sr-only" aria-live="polite">{{ copied ? `已复制${label ?? ''}` : '' }}</span>
  </span>
</template>

<style scoped>
.copy-text {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--qh-space-1) var(--qh-space-2);
  max-width: 100%;
  min-width: 0;
}

.copy-code {
  font-family: var(--qh-font-mono);
  font-size: var(--qh-text-xs);
  line-height: 1.5;
  color: var(--qh-ink-secondary);
  background-color: var(--qh-bg-subtle);
  padding: 2px 7px;
  border-radius: var(--qh-radius-sm);
  overflow-wrap: anywhere;
  word-break: break-word;
  min-width: 0;
  max-width: 100%;
  transition: background-color var(--qh-dur) var(--qh-ease-out), color var(--qh-dur) var(--qh-ease-out);
}

.copy-text.is-copied .copy-code {
  background-color: var(--qh-ok-soft);
  color: var(--qh-ok);
}

.copy-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  border-radius: var(--qh-radius-sm);
  border: 0;
  background: transparent;
  color: var(--qh-primary);
  font-family: var(--qh-font-sans);
  font-size: var(--qh-text-xs);
  font-weight: 500;
  line-height: 1.4;
  white-space: nowrap;
  flex-shrink: 0;
  touch-action: manipulation;
  transition: var(--qh-transition);
}

.copy-btn:hover:not(:disabled) {
  background-color: var(--qh-primary-soft);
  color: var(--qh-primary-hover);
}

.copy-btn:active:not(:disabled) {
  transform: scale(0.97);
}

.copy-btn.is-copied {
  background-color: var(--qh-ok-soft);
  color: var(--qh-ok);
}

.copy-icon {
  flex-shrink: 0;
}
</style>
