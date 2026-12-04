<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { get, useLoader } from '../api/client'
import type { EvidencePage, EvidencePreview } from '../api/types'
import { evidenceKinds, label, number } from '../labels'
import Pager from './Pager.vue'
import StateView from './StateView.vue'

// Page 1 comes with the entity detail (evidence_preview); later pages use the paginated endpoint.
const LIMIT = 20
const INITIAL_PREVIEW_COUNT = 6
const props = defineProps<{ entityId: string; total: number; preview: EvidencePreview[] }>()
const offset = ref(0)
const expandPreview = ref(false)

const { data, error, loading, load, cancel } = useLoader(signal => get<EvidencePage>(
  `/entities/${encodeURIComponent(props.entityId)}/evidence`, { limit: LIMIT, offset: offset.value }, { signal }))

watch(() => props.entityId, () => {
  offset.value = 0
  expandPreview.value = false
  cancel()
})

watch(offset, value => value === 0 ? cancel() : load())

const pageItems = computed(() => offset.value === 0 ? props.preview : data.value?.items ?? [])
const visibleItems = computed(() =>
  offset.value === 0 && !expandPreview.value
    ? pageItems.value.slice(0, INITIAL_PREVIEW_COUNT)
    : pageItems.value,
)
const hiddenPreviewCount = computed(() =>
  offset.value === 0 && !expandPreview.value
    ? Math.max(0, pageItems.value.length - INITIAL_PREVIEW_COUNT)
    : 0,
)
</script>

<template>
  <section class="panel detail-section evidence-panel" aria-labelledby="evidence-heading">
    <div class="section-heading">
      <h2 id="evidence-heading" class="anchor-heading">证据 <span class="count">{{ number(total) }}</span></h2>
      <button
        v-if="offset === 0 && pageItems.length > INITIAL_PREVIEW_COUNT"
        type="button"
        class="text-button"
        :aria-expanded="expandPreview"
        @click="expandPreview = !expandPreview"
      >{{ expandPreview ? '收起部分预载项' : `展开本页全部（${number(pageItems.length)}）` }}</button>
    </div>

    <StateView
      :loading="offset > 0 && loading"
      :error="offset > 0 ? error : null"
      :empty="total === 0"
      empty-text="该实体没有单独的证据记录。"
      @retry="load"
    >
      <ul class="evidence-items ev-list">
        <li v-for="item in visibleItems" :key="item.id" class="ev-row">
          <div class="ev-row-head">
            <RouterLink
              class="text-link ev-kind-link"
              :to="`/evidence/${encodeURIComponent(item.id)}`"
            >{{ label(evidenceKinds, item.kind) }}</RouterLink>
            <code class="ev-field-code" translate="no">{{ item.field_path || '整条记录' }}</code>
          </div>
          <blockquote v-if="item.excerpt" class="ev-excerpt">{{ item.excerpt }}</blockquote>
        </li>
      </ul>

      <p v-if="hiddenPreviewCount > 0" class="ev-more-row">
        <button type="button" class="text-button" @click="expandPreview = true">
          继续展开其余 {{ number(hiddenPreviewCount) }} 条证据
        </button>
      </p>

      <Pager :total="total" :limit="LIMIT" :offset="offset" :disabled="loading" @change="offset = $event" />
    </StateView>
  </section>
</template>

<style scoped>
.anchor-heading {
  scroll-margin-top: 84px;
}

.ev-list > .ev-row {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: var(--qh-space-2);
  padding: var(--qh-space-3) 0;
}

.ev-list > .ev-row:first-child {
  padding-top: 2px;
}

.ev-row-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--qh-space-1) var(--qh-space-3);
  min-width: 0;
}

.ev-kind-link {
  font-size: var(--qh-text-sm);
  font-weight: 600;
}

.ev-field-code {
  font-family: var(--qh-font-mono);
  font-size: var(--qh-text-xs);
  color: var(--qh-ink-muted);
  background-color: var(--qh-bg-subtle);
  border-radius: var(--qh-radius-sm);
  padding: 1px 6px;
  overflow-wrap: anywhere;
}

.ev-excerpt {
  margin: 0;
  padding-left: var(--qh-space-3);
  border-left: 2px solid var(--qh-border-strong);
  font-family: var(--qh-font-serif);
  font-size: var(--qh-text-base);
  line-height: var(--qh-leading-relaxed);
  color: var(--qh-ink-secondary);
  white-space: pre-line;
}

.ev-more-row {
  margin: var(--qh-space-3) 0 0;
}
</style>
