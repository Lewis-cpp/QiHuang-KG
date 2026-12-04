<script setup lang="ts">
import { computed, onMounted, ref, shallowRef } from 'vue'
import { post, useHealth, useLoader } from '../api/client'
import type { AICondition, AIQueryResult } from '../api/types'
import { datasetNames, formatCategory, label, number, serviceStates, setTitle, typeNames } from '../labels'
import EntityHitItem from '../components/EntityHitItem.vue'
import StateView from '../components/StateView.vue'

const MAX_LENGTH = 200

const promptExamples = [
  '含甘草的补益剂',
  '出自宋代的方剂',
  '含冰片的外用中成药',
  '性寒的清热药',
  '含麻黄不含桂枝的方剂',
]

const fieldMeta: Record<string, { badge: string; negative?: boolean }> = {
  includes_herb: { badge: '包含药味' },
  excludes_herb: { badge: '排除药味', negative: true },
  associated_pattern: { badge: '关联证候' },
  source_dynasty: { badge: '出处朝代' },
  category: { badge: '功用分类' },
  herb_nature: { badge: '四气药性' },
  route: { badge: '给药途径' },
  name_contains: { badge: '名称匹配' },
}

setTitle('AI 条件查询')

// Not kept in the URL: a refresh or a shared link would otherwise repeat a billed model call.
const question = ref('')
const inputEl = ref<HTMLInputElement | null>(null)
const request = shallowRef<Record<string, unknown>>({})
const choices = ref<Record<string, string>>({})
// A resubmission sends only resolved conditions; keep showing what the original question could not run.
const carried = ref<string[]>([])
const unsupported = computed(() => [...new Set([...carried.value, ...(data.value?.unsupported ?? [])])])
const { data, error, loading, load } = useLoader(signal => post<AIQueryResult>('/ai/query', request.value, { signal }))
const health = useHealth()
onMounted(() => void health.load())

const modelStatus = computed(() => health.modelStatus.value ?? 'verified')
const modelReady = health.modelReady
const modelStateClass = computed(() => {
  if (modelReady.value) return 'verified'
  if (modelStatus.value === 'unavailable' || modelStatus.value === 'blocked') return 'unavailable'
  return ''
})
const modelStateLabel = computed(() => {
  if (!health.data.value) return '检测中'
  return label(serviceStates, modelStatus.value) || '状态未知'
})

const nearLimit = computed(() => question.value.length >= MAX_LENGTH - 20)

const key = (item: { field: string; value: string }) => `${item.field}\u0000${item.value}`
const totalGroups = computed(() => data.value?.candidates?.length ?? 0)
const chosenCount = computed(() =>
  (data.value?.candidates ?? []).filter(group => Boolean(choices.value[key(group)])).length,
)
const ready = computed(() => (data.value?.candidates ?? []).every(group => choices.value[key(group)]))

function formatConditionValue(item: AICondition): string {
  const raw = (item.label || '').trim()
  if (!raw) return item.value
  const eqIdx = raw.indexOf(' = ')
  if (eqIdx !== -1) return raw.slice(eqIdx + 3).trim()
  const colonIdx = raw.indexOf('：')
  if (colonIdx !== -1) return raw.slice(colonIdx + 1).trim()
  const asciiColonIdx = raw.indexOf(': ')
  if (asciiColonIdx !== -1) return raw.slice(asciiColonIdx + 2).trim()
  for (const prefix of ['名称包含 ', '包含 ', '不含 ']) {
    if (raw.startsWith(prefix)) return raw.slice(prefix.length).trim()
  }
  return item.value || raw
}

function submit(body: Record<string, unknown>, keep: string[] = []) {
  request.value = body
  choices.value = {}
  carried.value = keep
  void load()
}

function ask(text = question.value) {
  question.value = text
  if (text.trim()) submit({ question: text.trim() })
}

function clearQuestion() {
  question.value = ''
  inputEl.value?.focus()
}

// The chosen candidates go back as conditions; the backend checks them again and does not call the model.
function resubmit(result: AIQueryResult) {
  const conditions = result.conditions.map((item: AICondition) => ({
    field: item.field, value: item.value, entity_id: item.entity_id ?? choices.value[key(item)] ?? null,
  }))
  submit({ target_type: result.target_type, conditions }, unsupported.value)
}
</script>

<template>
  <header class="page-header">
    <div class="page-header__main">
      <div>
        <h1 tabindex="-1">AI 条件查询</h1>
        <p class="page-header__sub">
          用自然语言描述目标方剂、中药、饮片或中成药，模型将其解析为结构化条件后由数据库精确执行。
        </p>
      </div>
      <div class="page-header__meta" role="status">
        <span :class="['state', modelStateClass]">模型：{{ modelStateLabel }}</span>
      </div>
    </div>
  </header>

  <section class="panel panel--elevated detail-section composer-panel" aria-label="自然语言条件输入">
    <p v-if="!modelReady" class="notice-text model-notice" role="status">
      模型未就绪：{{ health.modelService.value?.message || '尚未完成真实调用验证' }}，仍可尝试提交。
    </p>

    <form class="composer-form" @submit.prevent="ask()">
      <label class="sr-only" for="question">问题</label>
      <div class="search-input-shell">
        <svg class="search-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
          <circle cx="8.75" cy="8.75" r="5.5" stroke="currentColor" stroke-width="1.6" />
          <line x1="12.9" y1="12.9" x2="17" y2="17" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
        </svg>
        <input
          id="question"
          ref="inputEl"
          v-model="question"
          name="question"
          type="text"
          autocomplete="off"
          :maxlength="MAX_LENGTH"
          placeholder="例如：含甘草的补益剂、出自宋代的方剂…"
        />
        <span v-if="question.length > 0" :class="['char-hint', { 'near-limit': nearLimit }]" aria-live="polite">
          {{ question.length }}/{{ MAX_LENGTH }}
        </span>
        <button
          v-if="question.length > 0 && !loading"
          type="button"
          class="clear-btn"
          aria-label="清空问题"
          @click="clearQuestion"
        >×</button>
      </div>
      <button type="submit" class="primary-button composer-submit" :disabled="loading || !question.trim()">
        {{ loading ? '查询中…' : '查询' }}
      </button>
    </form>

    <div class="prompt-row" aria-label="示例问句">
      <span class="prompt-label">示例：</span>
      <button
        v-for="example in promptExamples"
        :key="example"
        type="button"
        class="chip"
        :disabled="loading"
        @click="ask(example)"
      >{{ example }}</button>
    </div>
  </section>

  <div v-if="loading || error || data" class="query-output">
    <StateView :loading="loading" :error="error" @retry="load">
      <template v-if="data">
        <section class="panel panel--subtle detail-section conditions-panel" aria-labelledby="executed-heading">
          <div class="conditions-head">
            <div class="conditions-title-row">
              <h2 id="executed-heading" class="conditions-heading">解析条件</h2>
              <span v-if="typeNames[data.target_type]" class="kind-badge" :data-kind="data.target_type">
                {{ typeNames[data.target_type] }}
              </span>
            </div>
            <span v-if="data.conditions.length" class="muted">共 {{ data.conditions.length }} 项约束</span>
          </div>

          <ul v-if="data.conditions.length" class="condition-list" aria-label="已解析条件">
            <li
              v-for="item in data.conditions"
              :key="key(item)"
              :class="['condition-item', { 'is-negative': fieldMeta[item.field]?.negative }]"
            >
              <span class="condition-key">{{ fieldMeta[item.field]?.badge || '条件' }}：</span>
              <strong class="condition-val">{{ formatConditionValue(item) }}</strong>
              <RouterLink
                v-if="item.entity_id"
                class="text-link condition-link"
                :to="`/entity/${encodeURIComponent(item.entity_id)}`"
                :aria-label="`查看实体 ${item.value}`"
              >查看条目</RouterLink>
            </li>
          </ul>
          <p v-else class="muted empty-conditions">没有可执行的图谱条件。</p>

          <p v-if="unsupported.length" class="unsupported-line" role="status">
            未纳入检索：{{ unsupported.join('；') }}
          </p>
          <p v-if="data.coverage_note" class="footnote coverage-line">
            {{ data.coverage_note }}
          </p>
        </section>

        <form v-if="data.status === 'ambiguous'" class="panel detail-section disambig-panel" @submit.prevent="resubmit(data)">
          <div class="section-heading">
            <div>
              <h2>确认同名或别名条目</h2>
              <p class="disambig-sub muted">选定具体条目后直接按实体精确检索，无需再次调用模型。</p>
            </div>
            <span class="muted">已选 {{ chosenCount }} / {{ totalGroups }} 组</span>
          </div>

          <fieldset v-for="group in data.candidates" :key="key(group)" class="disambig-group">
            <legend class="disambig-legend">“{{ group.value }}”对应多个条目，请选择一项：</legend>
            <div class="choice-list">
              <label
                v-for="item in group.items"
                :key="item.id"
                :class="['choice-row', { 'is-selected': choices[key(group)] === item.id }]"
              >
                <input v-model="choices[key(group)]" type="radio" :name="key(group)" :value="item.id" />
                <div class="choice-main">
                  <span class="choice-title">{{ item.label }}</span>
                  <span class="tag choice-kind" :data-kind="item.type">{{ label(typeNames, item.type) }}</span>
                </div>
                <span class="choice-meta muted">
                  {{ label(datasetNames, item.dataset_id) }}<template v-if="formatCategory(item.category)"> · {{ formatCategory(item.category) }}</template>
                </span>
              </label>
            </div>
          </fieldset>

          <div class="disambig-actions">
            <button type="submit" class="primary-button" :disabled="!ready || loading">
              按所选条目查询
            </button>
            <span v-if="!ready" class="muted">请先为每组候选指定一个条目</span>
          </div>
        </form>

        <section v-if="data.suggestions" class="panel detail-section fallback-panel" aria-label="未命中词条提示">
          <div v-for="group in data.suggestions" :key="key(group)" class="suggestion-group">
            <p class="fallback-title">库中没有名为“{{ group.value }}”的条目，未执行查询。</p>
            <div v-if="group.items.length" class="suggestion-links">
              <span class="muted">相近条目：</span>
              <RouterLink
                v-for="item in group.items"
                :key="item.id"
                class="suggestion-item"
                :to="`/entity/${encodeURIComponent(item.id)}`"
              >
                <span class="text-link">{{ item.label }}</span>
                <span class="tag suggestion-tag" :data-kind="item.type">{{ label(typeNames, item.type) }}</span>
              </RouterLink>
            </div>
            <p v-else class="muted">建议检查药名或证候别名，或使用首页关键词检索。</p>
          </div>
        </section>

        <section v-if="data.status === 'unsupported'" class="panel detail-section fallback-panel">
          <p class="fallback-title">问题不在支持范围内或条件相互矛盾，未执行查询。</p>
          <p class="muted fallback-copy">
            可尝试指定明确的实体类别与配伍条件（如“含甘草的补益剂”、“性寒的清热药”），或前往
            <RouterLink class="text-link" to="/">检索</RouterLink>
            浏览全部条目。
          </p>
        </section>

        <section v-if="data.results" class="panel detail-section results-panel" aria-labelledby="ai-results-heading">
          <div class="section-heading">
            <h2 id="ai-results-heading">
              查询结果 <span class="count">{{ number(data.results.total) }}</span>
            </h2>
            <span v-if="data.results.total > data.results.items.length" class="muted">
              显示前 {{ data.results.items.length }} 条
            </span>
          </div>

          <ul v-if="data.results.items.length" class="results">
            <EntityHitItem v-for="item in data.results.items" :key="item.id" :item="item" />
          </ul>
          <p v-else class="empty">
            没有符合全部条件的记录，建议减少限定词或放宽朝代与分类条件后再试。
          </p>
        </section>
      </template>
    </StateView>
  </div>
</template>

<style scoped>
.model-notice {
  margin-bottom: var(--qh-space-3);
}

.composer-form {
  display: flex;
  align-items: stretch;
  gap: 10px;
  min-width: 0;
}

.char-hint {
  font-family: var(--qh-font-mono);
  font-size: var(--qh-text-xs);
  font-variant-numeric: tabular-nums;
  color: var(--qh-ink-muted);
  flex-shrink: 0;
}

.char-hint.near-limit {
  color: var(--qh-amber);
  font-weight: 600;
}

.clear-btn {
  display: inline-grid;
  place-items: center;
  width: 24px;
  height: 24px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background-color: var(--qh-bg-subtle);
  color: var(--qh-ink-secondary);
  font-size: var(--qh-text-base);
  line-height: 1;
  flex-shrink: 0;
}

.clear-btn:hover {
  background-color: var(--qh-primary-soft);
  color: var(--qh-primary);
}

.composer-submit {
  min-height: 46px;
  padding: 0 var(--qh-space-5);
}

.prompt-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--qh-space-2);
  margin-top: var(--qh-space-4);
  padding-top: var(--qh-space-3);
  border-top: 1px solid var(--qh-border-subtle);
}

.prompt-label {
  font-size: var(--qh-text-sm);
  color: var(--qh-ink-muted);
  margin-right: 2px;
}

.query-output {
  min-width: 0;
}

.conditions-panel {
  padding: var(--qh-space-4) var(--qh-space-5);
}

.conditions-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-3);
  margin-bottom: var(--qh-space-3);
}

.conditions-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--qh-space-2);
}

.conditions-heading {
  font-size: var(--qh-text-base);
  margin: 0;
}

.condition-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  gap: var(--qh-space-2);
}

.condition-item {
  display: inline-flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px;
  padding: 5px 12px;
  border-radius: var(--qh-radius-sm);
  background-color: var(--qh-surface);
  border: 1px solid var(--qh-border);
  font-size: var(--qh-text-sm);
  max-width: 100%;
  min-width: 0;
}

.condition-item.is-negative {
  border-color: var(--qh-seal-border);
  background-color: var(--qh-danger-bg);
}

.condition-key {
  color: var(--qh-ink-muted);
}

.condition-item.is-negative .condition-key {
  color: var(--qh-danger);
}

.condition-val {
  font-weight: 600;
  color: var(--qh-ink);
  overflow-wrap: anywhere;
}

.condition-link {
  font-size: var(--qh-text-xs);
  margin-left: 6px;
}

.empty-conditions {
  margin: 0;
}

.unsupported-line {
  margin: var(--qh-space-3) 0 0;
  font-size: var(--qh-text-sm);
  color: var(--qh-amber);
}

.coverage-line {
  margin-top: var(--qh-space-2);
}

.disambig-sub {
  margin: var(--qh-space-1) 0 0;
}

.disambig-group {
  border: 0;
  padding: 0;
  margin: var(--qh-space-4) 0;
  min-width: 0;
}

.disambig-legend {
  padding: 0;
  margin-bottom: var(--qh-space-2);
  font-size: var(--qh-text-sm);
  font-weight: 600;
  color: var(--qh-ink-secondary);
}

.choice-list {
  border-top: 1px solid var(--qh-border-subtle);
}

.choice-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-4);
  padding: 10px var(--qh-space-2);
  border-bottom: 1px solid var(--qh-border-subtle);
  cursor: pointer;
  transition: background-color var(--qh-dur) var(--qh-ease-out);
}

.choice-row:hover {
  background-color: rgba(22, 76, 67, 0.03);
}

.choice-row.is-selected {
  background-color: var(--qh-surface-tint);
}

.choice-row input[type="radio"] {
  accent-color: var(--qh-primary);
  flex-shrink: 0;
}

.choice-main {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--qh-space-2);
  flex: 1 1 200px;
  min-width: 0;
}

.choice-title {
  font-family: var(--qh-font-serif);
  font-weight: 600;
  font-size: var(--qh-text-base);
  color: var(--qh-ink);
}

.choice-kind {
  margin-left: 0;
}

.choice-meta {
  font-size: var(--qh-text-xs);
}

.disambig-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--qh-space-3);
  margin-top: var(--qh-space-4);
}

.suggestion-group + .suggestion-group {
  margin-top: var(--qh-space-4);
  padding-top: var(--qh-space-4);
  border-top: 1px solid var(--qh-border-subtle);
}

.fallback-title {
  margin: 0 0 var(--qh-space-2);
  font-weight: 600;
  color: var(--qh-ink);
}

.fallback-copy {
  margin: 0;
  line-height: var(--qh-leading-normal);
}

.suggestion-links {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-4);
}

.suggestion-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--qh-text-sm);
}

.suggestion-tag {
  margin-left: 0;
}

@media (max-width: 720px) {
  .composer-form {
    flex-direction: column;
  }

  .composer-submit {
    width: 100%;
    min-height: 42px;
  }

  .conditions-panel {
    padding: var(--qh-space-3) var(--qh-space-4);
  }
}
</style>
