<script setup lang="ts">
import { computed } from 'vue'
import { errorKind, type ApiError } from '../api/client'

const props = withDefaults(defineProps<{
  loading: boolean
  error: ApiError | null
  empty?: boolean
  emptyText?: string
  notFoundText?: string
  invalidIsNotFound?: boolean
}>(), { empty: false, emptyText: '当前条件下没有记录。', notFoundText: '未找到该记录。', invalidIsNotFound: false })
defineEmits<{ retry: [] }>()

const kind = computed(() => props.error ? errorKind(props.error, props.invalidIsNotFound) : null)
</script>

<template>
  <div class="state-view" aria-live="polite" :aria-busy="loading">
    <div v-if="loading" class="state-loading" role="status">
      <p class="loading-label">
        <span class="loading-dot" aria-hidden="true"></span>
        <span>加载中…</span>
      </p>
      <div class="skeleton-stack" aria-hidden="true">
        <div class="skeleton-row">
          <span class="sk-bar sk-title"></span>
          <span class="sk-bar sk-badge"></span>
          <span class="sk-bar sk-meta"></span>
        </div>
        <div class="skeleton-row">
          <span class="sk-bar sk-title short"></span>
          <span class="sk-bar sk-badge"></span>
          <span class="sk-bar sk-meta wide"></span>
        </div>
        <div class="skeleton-row">
          <span class="sk-bar sk-title medium"></span>
          <span class="sk-bar sk-badge"></span>
          <span class="sk-bar sk-meta"></span>
        </div>
      </div>
    </div>

    <div v-else-if="kind === 'not_found'" class="state-empty state-message">
      <svg class="state-glyph" viewBox="0 0 40 40" fill="none" aria-hidden="true">
        <rect x="7" y="5" width="26" height="30" rx="3" stroke="currentColor" stroke-width="1.5" />
        <line x1="12" y1="5" x2="12" y2="35" stroke="currentColor" stroke-width="1.2" stroke-opacity="0.45" />
        <line x1="16" y1="14" x2="28" y2="14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" />
        <line x1="16" y1="20" x2="25" y2="20" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-opacity="0.6" />
      </svg>
      <p class="state-copy">{{ notFoundText }}</p>
      <RouterLink to="/" class="ghost-button return-link">返回检索</RouterLink>
    </div>

    <div v-else-if="kind === 'unavailable'" class="error state-error" role="alert">
      <div class="error-body">
        <p>{{ error?.message }}</p>
        <button type="button" class="ghost-button" @click="$emit('retry')">重试</button>
      </div>
    </div>

    <p v-else-if="kind === 'snapshot'" class="state-message">
      数据已更新到新批次，请点击页面顶部的“刷新”。
    </p>

    <p v-else-if="kind === 'error'" class="error state-error" role="alert">
      {{ error?.message }}
    </p>

    <div v-else-if="empty" class="empty state-empty">
      <svg class="state-glyph" viewBox="0 0 40 40" fill="none" aria-hidden="true">
        <circle cx="18.5" cy="18.5" r="10.5" stroke="currentColor" stroke-width="1.5" />
        <line x1="26.2" y1="26.2" x2="33" y2="33" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
        <line x1="14.5" y1="18.5" x2="22.5" y2="18.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-opacity="0.55" />
      </svg>
      <p class="state-copy">{{ emptyText }}</p>
    </div>

    <slot v-else />
  </div>
</template>

<style scoped>
.state-view {
  min-width: 0;
}

.state-loading {
  padding: var(--qh-space-3) 0 var(--qh-space-2);
}

.loading-label {
  display: inline-flex;
  align-items: center;
  gap: var(--qh-space-2);
  margin: 0 0 var(--qh-space-3);
  font-size: var(--qh-text-sm);
  font-weight: 500;
  color: var(--qh-ink-muted);
}

.loading-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background-color: var(--qh-primary);
  animation: qh-pulse 1.2s var(--qh-ease-out) infinite alternate;
}

.skeleton-stack {
  display: flex;
  flex-direction: column;
}

.skeleton-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--qh-space-2) 10px;
  padding: var(--qh-space-3) 0;
  border-bottom: 1px solid var(--qh-border-subtle);
}

.skeleton-row:last-child {
  border-bottom: 0;
}

.sk-bar {
  display: block;
  height: 12px;
  border-radius: var(--qh-radius-sm);
  background: linear-gradient(
    90deg,
    var(--qh-bg-subtle) 0%,
    rgba(255, 254, 250, 0.85) 50%,
    var(--qh-bg-subtle) 100%
  );
  background-size: 220% 100%;
  animation: qh-shimmer 1.6s ease-in-out infinite;
}

.sk-title {
  width: 32%;
  min-width: 110px;
  height: 15px;
}

.sk-title.short {
  width: 22%;
}

.sk-title.medium {
  width: 27%;
}

.sk-badge {
  width: 52px;
  height: 15px;
}

.sk-meta {
  flex-basis: 100%;
  width: 56%;
  height: 11px;
  opacity: 0.78;
}

.sk-meta.wide {
  width: 70%;
}

@keyframes qh-pulse {
  from {
    opacity: 0.35;
    transform: scale(0.88);
  }
  to {
    opacity: 1;
    transform: scale(1);
  }
}

@keyframes qh-shimmer {
  0% {
    background-position: 100% 0;
  }
  100% {
    background-position: -100% 0;
  }
}

.state-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  gap: var(--qh-space-2);
  padding: var(--qh-space-6) var(--qh-space-4);
}

.state-glyph {
  width: 32px;
  height: 32px;
  color: var(--qh-ink-muted);
  opacity: 0.65;
}

.state-copy {
  margin: 0;
  max-width: 34em;
  font-size: var(--qh-text-sm);
  line-height: var(--qh-leading-normal);
  color: var(--qh-ink-muted);
}

.return-link {
  margin-top: var(--qh-space-1);
}

.state-error .error-body {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-4);
}

.state-error .error-body p {
  margin: 0;
  flex: 1 1 220px;
}
@media (prefers-reduced-motion:no-preference) {
  .state-loading { animation:reveal 150ms ease-out 105ms backwards; }
  @keyframes reveal { from {opacity:0;} }
}
</style>
