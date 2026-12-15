<script setup lang="ts">
import { medicinalPropertyLabels } from '../fieldLabels'
import { computed } from 'vue'
import type { EntityHit } from '../api/types'
import { datasetNames, formatCategory, label, reviewNames, typeNames } from '../labels'

const props = defineProps<{ item: EntityHit }>()

const categoryText = computed(() => formatCategory(props.item.category))
const aliasMatch = computed(() =>
  props.item.match?.field === 'alias' ? props.item.match.text : '',
)
const reviewText = computed(() => {
  if (!props.item.review_status || props.item.review_status === 'unknown') return ''
  return label(reviewNames, props.item.review_status)
})
</script>

<template>
  <li class="hit-item">
    <div class="hit-main">
      <h3 class="hit-heading">
        <RouterLink class="hit-title" :to="`/entity/${encodeURIComponent(item.id)}`">{{ item.type === 'medicinal_property' && medicinalPropertyLabels[item.label] ? medicinalPropertyLabels[item.label] + ' · ' : '' }}{{ item.label }}</RouterLink>
        <span class="tag hit-kind" :data-kind="item.type">{{ label(typeNames, item.type) }}</span>
      </h3>
      <p class="hit-meta">
        <template v-if="categoryText">
          <span class="hit-category">{{ categoryText }}</span>
          <span class="meta-sep" aria-hidden="true">·</span>
        </template>
        <template v-if="item.match?.field === 'pinyin'">
          <span class="match">拼音匹配 {{ item.match.text }}</span><span class="meta-sep" aria-hidden="true">·</span>
        </template>
        <template v-if="aliasMatch">
          <span class="match">别名命中：{{ aliasMatch }}</span>
          <span class="meta-sep" aria-hidden="true">·</span>
        </template>
        <RouterLink
          class="text-link graph-jump"
          :to="`/graph/${encodeURIComponent(item.id)}`"
          :aria-label="`${item.label} 关系图谱`"
        >关系图谱</RouterLink>
      </p>
    </div>
    <span class="source hit-source">
      <span>{{ label(datasetNames, item.dataset_id) }}</span>
      <small v-if="reviewText">{{ reviewText }}</small>
    </span>
  </li>
</template>

<style scoped>
.hit-title::after { content:""; position:absolute; inset:0; border-radius:10px; }
.graph-jump { position:relative; z-index:1; padding:6px 0; }
.hit-item:focus-within { background:var(--qh-primary-soft); }
@media (prefers-reduced-motion:no-preference) {
  .hit-item:active { scale:.992; transition-duration:80ms; }
  .hit-item { animation:hit-in 230ms var(--qh-ease-out) backwards; }
  .hit-item:nth-child(2) { animation-delay:25ms; }
  .hit-item:nth-child(3) { animation-delay:45ms; }
  .hit-item:nth-child(n+4) { animation-delay:65ms; }
  @keyframes hit-in { from {opacity:.25; transform:translateY(5px);} }
}
.hit-item {
  position:relative;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--qh-space-4);
  padding: 14px var(--qh-space-2);
  margin: 0 calc(-1 * var(--qh-space-2));
  border-bottom: 1px solid var(--qh-border-subtle);
  border-radius: var(--qh-radius-sm);
  transition:var(--qh-transition);
}

.hit-item:last-child {
  border-bottom: 0;
}

.hit-item:hover {
  background-color: rgba(22, 76, 67, 0.035);
}

.hit-main {
  min-width: 0;
  flex: 1 1 auto;
}

.hit-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px var(--qh-space-2);
  margin: 0;
  font-family: var(--qh-font-serif);
  font-size: var(--qh-text-base);
  font-weight: 600;
  line-height: 1.4;
}

.hit-title {
  color: var(--qh-ink);
  overflow-wrap: anywhere;
  transition: color var(--qh-dur) var(--qh-ease-out);
}

.hit-title:hover {
  color: var(--qh-primary);
  text-decoration: underline;
  text-decoration-color: rgba(22, 76, 67, 0.4);
  text-underline-offset: 3px;
}

.hit-kind {
  margin-left: 0;
  flex-shrink: 0;
}

.hit-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--qh-space-1) 6px;
  margin: 6px 0 0;
  font-size: var(--qh-text-sm);
  line-height: 1.5;
  color: var(--qh-ink-muted);
}

.hit-category {
  color: var(--qh-ink-secondary);
  overflow-wrap: anywhere;
}

.meta-sep {
  color: var(--qh-ink-muted);
}

.graph-jump {
  font-size: var(--qh-text-sm);
}

.hit-source {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
}

@media (max-width: 720px) {
  .hit-item {
    flex-wrap: wrap;
    align-items: flex-start;
    padding: var(--qh-space-3) var(--qh-space-1);
    margin: 0 calc(-1 * var(--qh-space-1));
    gap: var(--qh-space-2) var(--qh-space-3);
  }

  .hit-source {
    flex-shrink:0;
    font-size:12px;
    margin-top:4px;
  }
}
</style>
