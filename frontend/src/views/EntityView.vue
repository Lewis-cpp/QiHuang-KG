<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { get, useLoader } from '../api/client'
import type { EntityDetail } from '../api/types'
import { medicinalPropertyLabels } from '../fieldLabels'
import { attributeSections } from '../attributes'
import {
  formatCategory,
  label,
  number,
  refocusHeading,
  relationSections,
  reviewNames,
  sectionTitle,
  setTitle,
  typeNames,
} from '../labels'
import AttributeValue from '../components/AttributeValue.vue'
import AIExplanation from '../components/AIExplanation.vue'
import CopyText from '../components/CopyText.vue'
import EvidenceSection from '../components/EvidenceSection.vue'
import FormulaNotes from '../components/FormulaNotes.vue'
import RelationSection from '../components/RelationSection.vue'
import StateView from '../components/StateView.vue'

const ALIAS_PREVIEW = 20
const props = defineProps<{ id: string }>()
const { data, error, loading, load } = useLoader(signal =>
  get<EntityDetail>(`/entities/${encodeURIComponent(props.id)}`, {}, { signal }),
)
onMounted(load)
watch(() => props.id, () => {
  allAliases.value = false
  void load()
})
setTitle('实体详情')

const allAliases = ref(false)
const showEnglish = ref(false)
const formulaNotesRef = ref<InstanceType<typeof FormulaNotes> | null>(null)

const aliases = computed(() => {
  const list = data.value?.aliases ?? []
  return allAliases.value ? list : list.slice(0, ALIAS_PREVIEW)
})

const sections = computed(() =>
  data.value
    ? attributeSections(data.value.type, data.value.attributes, {
        includeEnglish: showEnglish.value,
        dedupeAliases: data.value.aliases.length > 0,
      })
    : null,
)

const hasAnyEnglish = computed(() =>
  Boolean(sections.value?.hasEnglish || formulaNotesRef.value?.hasEnglish),
)

const categoryLabel = computed(() => formatCategory(data.value?.category))

const order = (relation: string) => {
  const index = relationSections.findIndex(s => s.relation === relation)
  return index < 0 ? relationSections.length : index
}
const relations = computed(() => (data.value?.relation_summary ?? [])
  .filter(r => r.count > 0)
  .sort((a, b) => order(a.relation) - order(b.relation) || (a.direction === 'out' ? -1 : 1) - (b.direction === 'out' ? -1 : 1)))

const totalRelationEdges = computed(() => relations.value.reduce((sum, r) => sum + r.count, 0))
const hasSameNameSection = computed(() =>
  Boolean(data.value && (data.value.type === 'herbal_piece' || data.value.same_name_entities.length > 0)),
)

interface TocChild { id: string; label: string; count: number }
interface TocItem { id: string; label: string; count?: number; children?: TocChild[] }

// Matches exact DOM section order: core clinical attributes first, secondary lexical/cross-ref next, then notes, relations & evidence.
const tocItems = computed<TocItem[]>(() => {
  const entity = data.value
  const sec = sections.value
  if (!entity || !sec) return []
  const items: TocItem[] = []
  items.push({ id: 'attr-heading', label: '属性' })
  if (entity.aliases.length > 0) {
    items.push({ id: 'alias-heading', label: '别名', count: entity.aliases.length })
  }
  if (hasSameNameSection.value) {
    items.push({ id: 'same-name-heading', label: '同名条目', count: entity.same_name_entities.length || undefined })
  }
  if (entity.type === 'formula') {
    items.push({ id: 'symptom-heading', label: '适用证候及症状' })
    items.push({ id: 'herb-safety-heading', label: '组成药物注意事项' })
    items.push({ id: 'ai-explain-heading', label: 'AI 解释' })
  }
  if (sec.safety.length > 0) {
    items.push({ id: 'safety-heading', label: '来源中的注意事项', count: sec.safety.length })
  }
  if (relations.value.length > 0) {
    items.push({
      id: 'relations-heading',
      label: '关系',
      count: totalRelationEdges.value,
      children: relations.value.map(r => ({
        id: `rel-${r.relation}-${r.direction}`,
        label: sectionTitle(r.relation, r.direction),
        count: r.count,
      })),
    })
  }
  items.push({ id: 'evidence-heading', label: '证据', count: entity.evidence_total })
  return items
})

const activeSectionId = ref<string>('attr-heading')
let observer: IntersectionObserver | null = null

function disconnectObserver() {
  if (observer) {
    observer.disconnect()
    observer = null
  }
}

function setupObserver() {
  disconnectObserver()
  if (typeof IntersectionObserver === 'undefined') return
  const ids = tocItems.value.map(item => item.id)
  if (!ids.length) return
  activeSectionId.value = ids[0]
  observer = new IntersectionObserver(
    entries => {
      const visible = entries.filter(e => e.isIntersecting)
      if (visible.length > 0) {
        activeSectionId.value = visible[0].target.id
      }
    },
    { rootMargin: '-80px 0px -68% 0px', threshold: 0 },
  )
  for (const id of ids) {
    const el = document.getElementById(id)
    if (el) observer.observe(el)
  }
}

onBeforeUnmount(disconnectObserver)

watch(data, entity => {
  if (!entity) {
    disconnectObserver()
    return
  }
  allAliases.value = false
  setTitle(entity.label)
  refocusHeading()
  void nextTick(() => {
    setTimeout(setupObserver, 120)
  })
})

function jumpTo(targetId: string, parentId?: string) {
  const el = document.getElementById(targetId)
  if (!el) return
  activeSectionId.value = parentId ?? targetId
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  el.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' })
  el.setAttribute('tabindex', '-1')
  el.addEventListener('blur', () => el.removeAttribute('tabindex'), { once: true })
  el.focus({ preventScroll: true })
}
</script>

<template>
  <h1 v-if="!data" class="page-title" tabindex="-1">实体详情</h1>
  <StateView :loading="loading" :error="error" invalid-is-not-found not-found-text="未找到该实体，链接可能已失效。" @retry="load">
    <template v-if="data && sections">
      <header class="page-header entity-page-header folio" :data-plate="['text', 'tcm_term', 'icd11_code'].includes(data.type) ? 'study' : 'pharmacy'">
        <span class="folio-kicker">条目 · 知识档案</span>
        <div class="page-header__main">
          <h1 tabindex="-1">
            {{ data.type === 'medicinal_property' && medicinalPropertyLabels[data.label] ? medicinalPropertyLabels[data.label] + ' · ' : '' }}{{ data.label }}<span class="tag"  :data-kind="data.type">{{ label(typeNames, data.type) }}</span>
          </h1>

          <div class="page-header__actions">
            <button
              v-if="hasAnyEnglish"
              type="button"
              class="ghost-button"
              :class="{ 'is-active': showEnglish }"
              :aria-pressed="showEnglish"
              @click="showEnglish = !showEnglish"
            >
              {{ showEnglish ? '隐藏英文对照' : '显示英文对照' }}
            </button>

            <RouterLink
              class="ghost-button"
              :to="{ path: '/notes', query: { entity_id: data.id } }"
            >
              <span>记学习笔记</span>
            </RouterLink>

            <RouterLink
              v-if="relations.length"
              class="primary-button"
              :to="`/graph/${encodeURIComponent(data.id)}`"
            >
              <svg class="cta-icon" width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                <circle cx="4" cy="8" r="2" stroke="currentColor" stroke-width="1.5" />
                <circle cx="12" cy="4" r="2" stroke="currentColor" stroke-width="1.5" />
                <circle cx="12" cy="12" r="2" stroke="currentColor" stroke-width="1.5" />
                <path d="M5.8 7.1L10.2 4.9M5.8 8.9L10.2 11.1" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" />
              </svg>
              <span>在关系图谱中查看</span>
            </RouterLink>
          </div>
        </div>

        <div class="page-header__meta entity-meta-bar">
          <span class="meta-primary">{{ data.dataset.title }}</span>
          <template v-if="categoryLabel">
            <span class="meta-sep" aria-hidden="true">·</span>
            <span>{{ categoryLabel }}</span>
          </template>
          <span class="meta-sep" aria-hidden="true">·</span>
          <span :class="{ 'is-reviewed': data.review_status === 'editor_reviewed' }">
            {{ label(reviewNames, data.review_status) || '未审核' }}
          </span>
          <template v-if="totalRelationEdges > 0">
            <span class="meta-sep" aria-hidden="true">·</span>
            <span class="meta-num">关联关系 {{ number(totalRelationEdges) }}</span>
          </template>
          <span class="meta-sep" aria-hidden="true">·</span>
          <span class="meta-num">溯源证据 {{ number(data.evidence_total) }}</span>
          <span class="meta-sep" aria-hidden="true">·</span>
          <span class="entity-id-inline">
            <span class="entity-id-label">ID</span>
            <CopyText :text="data.id" label="实体 ID" />
          </span>
        </div>
      </header>

      <div class="monograph-layout" :class="{ 'has-toc': tocItems.length > 1 }">
        <div class="monograph-main">
          <!-- 1. Primary Clinical & Bibliographic Attributes -->
          <section class="panel detail-section attr-panel" aria-labelledby="attr-heading">
            <div class="section-heading">
              <h2 id="attr-heading" class="anchor-heading">属性</h2>
            </div>

            <dl v-if="sections.main.length" class="kv-dl">
              <div v-for="row in sections.main" :key="row.key">
                <dt :id="`attr-${row.key}`" class="anchor-dt">{{ row.label }}</dt>
                <dd>
                  <AttributeValue :value="row.value" :field="row.key" :include-english="showEnglish" />
                  <small v-if="typeof row.secondary === 'string'" class="secondary">{{ row.secondary }}</small>
                </dd>
              </div>
            </dl>

            <p
              v-else-if="!sections.collapsed.length && !sections.other.length"
              class="muted attr-empty-note"
            >
              当前无已配置的中文主属性记载。
              <button
                v-if="sections.hasEnglish && !showEnglish"
                type="button"
                class="text-button"
                @click="showEnglish = true"
              >显示英文对照</button>
            </p>

            <details v-for="row in sections.collapsed" :key="row.key" class="fold monograph-fold">
              <summary>{{ row.label }}</summary>
              <div class="fold-body">
                <AttributeValue :value="row.value" :field="row.key" :include-english="showEnglish" />
              </div>
            </details>

            <details v-if="sections.other.length" class="fold monograph-fold">
              <summary>其他属性（{{ sections.other.length }}）</summary>
              <dl class="kv-dl fold-body">
                <div v-for="row in sections.other" :key="row.key">
                  <dt>{{ row.label }}</dt>
                  <dd>
                    <AttributeValue :value="row.value" :field="row.key" :include-english="showEnglish" />
                    <small v-if="typeof row.secondary === 'string'" class="secondary">{{ row.secondary }}</small>
                  </dd>
                </div>
              </dl>
            </details>

            <p v-if="sections.missingLabels.length" class="footnote missing-summary">
              来源未记载项：{{ sections.missingLabels.join('、') }}
            </p>
          </section>

          <!-- 2. Secondary Lexical Aliases & Cross-Dataset Reference -->
          <section
            v-if="data.aliases.length"
            class="panel panel--subtle detail-section alias-panel"
            aria-labelledby="alias-heading"
          >
            <div class="section-heading alias-head">
              <h2 id="alias-heading" class="anchor-heading">别名<span class="count">{{ number(data.aliases.length) }}</span></h2>
              <button
                v-if="data.aliases.length > ALIAS_PREVIEW"
                type="button"
                class="text-button alias-toggle"
                :aria-expanded="allAliases"
                @click="allAliases = !allAliases"
              >{{ allAliases ? '收起' : `展开全部（${number(data.aliases.length)}）` }}</button>
            </div>
            <ul class="alias-list">
              <li v-for="alias in aliases" :key="`${alias.name}|${alias.source_record_id}|${alias.field_path}`">{{ alias.name }}</li>
            </ul>
          </section>

          <section
            v-if="hasSameNameSection"
            class="panel panel--subtle detail-section cross-ref-panel"
            aria-labelledby="same-name-heading"
          >
            <div class="section-heading cross-ref-head">
              <h2 id="same-name-heading" class="anchor-heading">同名条目</h2>
            </div>
            <p v-if="data.same_name_entities.length" class="cross-ref-links">
              <span>{{ data.type === 'herb' ? '另一来源中有同名饮片：' : '本草典中有同名药材，含功效、主治与安全信息：' }}</span>
              <span v-for="item in data.same_name_entities" :key="item.id" class="cross-entity-item">
                <RouterLink class="text-link" :to="`/entity/${encodeURIComponent(item.id)}`">{{ item.label }}</RouterLink>
                <span class="kind-badge" :data-kind="item.type">{{ label(typeNames, item.type) }}</span>
              </span>
            </p>
            <p v-else class="muted cross-ref-empty">
              该来源只提供名称、同义词与分类，不含功效和主治；本草典中没有可唯一对应的同名药材。
            </p>
          </section>

          <!-- 3. Formula Syndrome & Constituent Herb Safety Notes -->
          <FormulaNotes
            v-if="data.type === 'formula'"
            ref="formulaNotesRef"
            :entity-id="data.id"
            :include-english="showEnglish"
          />

          <AIExplanation v-if="data.type === 'formula'" :entity-id="data.id" />

          <!-- 4. Entity Source Safety Callout -->
          <section
            v-if="sections.safety.length"
            class="panel detail-section notice entity-safety-panel"
            aria-labelledby="safety-heading"
          >
            <div class="section-heading">
              <h2 id="safety-heading" class="anchor-heading">来源中的注意事项</h2>
            </div>
            <p class="notice-text">以下为来源原文，仅供学术参考，不构成用药建议。</p>
            <dl class="kv-dl">
              <div v-for="row in sections.safety" :key="row.key">
                <dt>{{ row.label }}</dt>
                <dd>
                  <AttributeValue v-if="!row.missing" :value="row.value" :field="row.key" :include-english="showEnglish" />
                  <small v-if="typeof row.secondary === 'string'" class="secondary">{{ row.secondary }}</small>
                </dd>
              </div>
            </dl>
          </section>

          <!-- 5. Knowledge Graph Relations -->
          <section v-if="relations.length" class="panel detail-section relations-panel" aria-labelledby="relations-heading">
            <h2 id="relations-heading" class="anchor-heading">关系<span class="count">{{ number(totalRelationEdges) }}</span></h2>
            <RelationSection
              v-for="r in relations"
              :key="`${r.relation}-${r.direction}`"
              :entity-id="data.id"
              :relation="r.relation"
              :direction="r.direction"
              :count="r.count"
              :include-english="showEnglish"
            />
          </section>

          <!-- 6. Evidence Provenance -->
          <EvidenceSection :entity-id="data.id" :total="data.evidence_total" :preview="data.evidence_preview" />
        </div>

        <aside v-if="tocItems.length > 1" class="monograph-toc" aria-label="本页章节导览">
          <nav class="toc-card">
            <p class="toc-title">本页目录</p>
            <ul class="toc-list">
              <li v-for="item in tocItems" :key="item.id" class="toc-entry">
                <button
                  type="button"
                  class="toc-btn"
                  :class="{ 'is-active': activeSectionId === item.id }"
                  @click="jumpTo(item.id)"
                >
                  <span class="toc-label">{{ item.label }}</span>
                  <span v-if="item.count != null" class="toc-count">{{ number(item.count) }}</span>
                </button>
                <ul
                  v-if="item.children?.length && (activeSectionId === item.id || item.children.length <= 4)"
                  class="toc-sublist"
                >
                  <li v-for="sub in item.children" :key="sub.id">
                    <button
                      type="button"
                      class="toc-subbtn"
                      @click="jumpTo(sub.id, item.id)"
                    >
                      <span class="toc-sublabel">{{ sub.label }}</span>
                      <span class="toc-count">{{ number(sub.count) }}</span>
                    </button>
                  </li>
                </ul>
              </li>
            </ul>
          </nav>
        </aside>
      </div>
    </template>
  </StateView>
</template>

<style scoped>
.anchor-heading,
.anchor-dt {
  scroll-margin-top: 84px;
}

.cta-icon {
  flex-shrink: 0;
}

.entity-meta-bar {
  row-gap: var(--qh-space-1);
  column-gap: var(--qh-space-2);
}

.meta-primary {
  font-weight: 500;
  color: var(--qh-ink-secondary);
}

.meta-sep {
  color: var(--qh-border-strong);
}

.meta-num {
  font-variant-numeric: tabular-nums;
}

.is-reviewed {
  color: var(--qh-ok);
  font-weight: 500;
}

.entity-id-inline {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  max-width: 100%;
}

.entity-id-label {
  font-size: var(--qh-text-xs);
  color: var(--qh-ink-muted);
}

/* ==========================================================================
   2-Column Editorial Layout + Calm Sticky TOC Rail
   ========================================================================== */
.monograph-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--qh-space-5);
  align-items: start;
  min-width: 0;
}

.monograph-layout.has-toc {
  grid-template-columns: minmax(0, 1fr) 216px;
}

.monograph-main {
  min-width: 0;
}

.monograph-toc {
  position: sticky;
  top: 84px;
  min-width: 0;
}

.toc-card {
  padding-left: var(--qh-space-3);
  border-left: 1px solid var(--qh-border);
}

.toc-title {
  margin: 0 0 var(--qh-space-2);
  padding: 0 var(--qh-space-2);
  font-family: var(--qh-font-sans);
  font-size: var(--qh-text-xs);
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--qh-ink-muted);
}

.toc-list,
.toc-sublist {
  list-style: none;
  margin: 0;
  padding: 0;
}

.toc-entry + .toc-entry {
  margin-top: 2px;
}

.toc-btn,
.toc-subbtn {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--qh-space-2);
  background: transparent;
  border: 0;
  border-radius: var(--qh-radius-sm);
  padding: 5px var(--qh-space-2);
  text-align: left;
  font-family: var(--qh-font-sans);
  font-size: var(--qh-text-sm);
  color: var(--qh-ink-secondary);
  touch-action: manipulation;
  transition: var(--qh-transition);
}

.toc-btn:hover,
.toc-subbtn:hover {
  background-color: var(--qh-bg-subtle);
  color: var(--qh-primary);
}

.toc-btn.is-active {
  background-color: var(--qh-primary-soft);
  color: var(--qh-primary);
  font-weight: 600;
}

.toc-sublist {
  margin: 2px 0 var(--qh-space-1) var(--qh-space-3);
}

.toc-subbtn {
  padding: 3px var(--qh-space-2);
  font-size: var(--qh-text-xs);
  color: var(--qh-ink-muted);
}

.toc-label,
.toc-sublabel {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.toc-count {
  font-size: var(--qh-text-xs);
  font-variant-numeric: tabular-nums;
  color: var(--qh-ink-muted);
  flex-shrink: 0;
}

/* ==========================================================================
   Attributes, Folds & Secondary Panels
   ========================================================================== */
.attr-empty-note {
  margin: 0;
}

.monograph-fold {
  padding-top: var(--qh-space-3);
  border-top: 1px solid var(--qh-border-subtle);
}

.fold-body {
  margin-top: var(--qh-space-3);
}

.missing-summary {
  padding-top: var(--qh-space-3);
  border-top: 1px solid var(--qh-border-subtle);
}

.alias-head,
.cross-ref-head {
  margin-bottom: var(--qh-space-3);
}

.alias-panel .alias-list {
  margin: 0;
}

.alias-panel .alias-list li {
  background-color: var(--qh-surface);
  border: 1px solid var(--qh-border-subtle);
}

.alias-toggle {
  font-variant-numeric: tabular-nums;
}

.cross-ref-links {
  margin: 0;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--qh-space-2) var(--qh-space-3);
  font-size: var(--qh-text-sm);
  color: var(--qh-ink-secondary);
}

.cross-entity-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.cross-ref-empty {
  margin: 0;
}

@media (max-width: 960px) {
  .monograph-layout,
  .monograph-layout.has-toc {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--qh-space-4);
  }

  .monograph-toc {
    position: static;
    order: -1;
  }

  .toc-card {
    padding: 0 0 var(--qh-space-3);
    border-left: 0;
    border-bottom: 1px solid var(--qh-border-subtle);
  }

  .toc-title {
    padding: 0;
  }

  .toc-list {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .toc-entry + .toc-entry {
    margin-top: 0;
  }

  .toc-btn {
    width: auto;
    border: 1px solid var(--qh-border);
    border-radius: var(--qh-radius-pill);
    padding: 4px 11px;
    font-size: var(--qh-text-xs);
    background-color: var(--qh-surface);
  }

  .toc-btn.is-active {
    border-color: var(--qh-primary);
    background-color: var(--qh-primary-soft);
    color: var(--qh-primary);
  }

  .toc-sublist {
    display: none;
  }
}

@media (max-width: 720px) {
  .page-header__actions {
    width: 100%;
  }

  .page-header__actions .primary-button,
  .page-header__actions .ghost-button {
    flex: 1 1 auto;
  }
}

.attr-panel { background:linear-gradient(to right,#f7f4e9 0,#f7f4e9 4px,var(--qh-surface) 4px); }
.attr-panel .kv-dl > div { padding:13px 10px; border-color:#ebe9de; }
.attr-panel .kv-dl > div:hover { background:#f5f7f0; }
.attr-panel .kv-dl dt { font-size:14px; font-weight:500; color:#526759; }
.attr-panel .kv-dl dd { line-height:1.85; }
@media (min-width:961px) {
  .monograph-layout.has-toc { grid-template-columns:minmax(0,1fr) 238px; }
  .monograph-toc { top:90px; max-height:calc(100vh - 106px); overflow:auto; }
  .toc-card { border:1px solid #e1dfd1; border-radius:14px; background:#fffdf6; padding:16px 14px; }
  .toc-title { padding:0 10px 12px; border-bottom:1px solid #e2ddcd; color:#214739; font: bold 20px KaiTi,var(--qh-font-serif); }
  .toc-btn { font-size:14px; }
  .toc-btn.is-active { color:#fdfbf0; background:#1b5345; }
}
</style>
