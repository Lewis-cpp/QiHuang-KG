<script setup lang="ts">
import { computed, onMounted, ref, shallowRef, watch } from 'vue'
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
  excludes_herb: { badge: '来源未记录', negative: true },
  associated_pattern: { badge: '关联证候' },
  source_dynasty: { badge: '出处朝代' },
  category: { badge: '功用分类' },
  herb_nature: { badge: '四气药性' },
  route: { badge: '给药途径' },
  name_contains: { badge: '名称匹配' },
}

setTitle('AI 条件查询')

// Not kept in the URL: a refresh or a shared link would otherwise repeat a billed model call.
type Mode = 'question' | 'filters'
const mode = ref<Mode>('question')
const question = ref('')
const inputEl = ref<HTMLInputElement | null>(null)
const request = shallowRef<Record<string, unknown>>({})
const choices = ref<Record<string, string>>({})
// A resubmission sends only resolved conditions; keep showing what the original question could not run.
const carried = ref<string[]>([])
const unsupported = computed(() => [...new Set([...carried.value, ...(data.value?.unsupported ?? [])])])
const { data, error, loading, load, cancel } = useLoader(signal => post<AIQueryResult>('/ai/query', request.value, { signal }))
const health = useHealth()
onMounted(() => void health.load())

const modelStatus = computed(() => health.modelStatus.value ?? 'unknown')
const modelReady = health.modelReady
const modelStateClass = computed(() => {
  if (modelReady.value) return 'verified'
  if (modelStatus.value === 'unavailable' || modelStatus.value === 'blocked') return 'unavailable'
  return ''
})
const modelStateLabel = computed(() => {
  if (health.error.value) return '检测失败'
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
  for (const prefix of ['名称包含 ', '包含 ', '来源未记录含有 ', '不含 ']) {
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

const target = ref('formula')
const ingredients = ref({ name_contains: '', includes_herb: '', excludes_herb: '' })
const conditions = computed(() => Object.entries(ingredients.value)
  .filter(([, value]) => value.trim()).map(([field, value]) => ({ field, value: value.trim() })))

function searchLocal() {
  if (loading.value || !conditions.value.length) return
  submit({ target_type: target.value, conditions: conditions.value })
}

function resetLocal() {
  ingredients.value = { name_contains: '', includes_herb: '', excludes_herb: '' }
}

// Keep both drafts and the last result in memory only. Changing tabs never submits a request.
function snapshot() {
  return { request: request.value, data: data.value, error: error.value, choices: choices.value, carried: carried.value }
}
const saved: Record<Mode, ReturnType<typeof snapshot>> = { question: snapshot(), filters: snapshot() }
function selectMode(next: Mode) {
  if (loading.value || next === mode.value) return
  saved[mode.value] = snapshot()
  mode.value = next
  const state = saved[next]
  request.value = state.request
  data.value = state.data
  error.value = state.error
  choices.value = state.choices
  carried.value = state.carried
}

watch([question, ingredients, target], () => {
  cancel()
  data.value = null
  error.value = null
  choices.value = {}
  request.value = {}
  carried.value = []
}, { flush: 'sync', deep: true })

function ask() {
  if (modelReady.value && !loading.value && question.value.trim()) {
    submit({ question: question.value.trim() })
  }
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
  <header class="page-header folio" data-plate="pharmacy">
    <span class="folio-kicker">问方 · 条件检索</span>
    <div class="page-header__main">
      <div>
        <h1 tabindex="-1">AI 条件查询</h1>
        <p class="page-header__sub">
          用一句话查找条目，或按配伍条件检索本地库。
        </p>
      </div>
      <div class="page-header__meta" role="status">
        <span :class="['state', modelStateClass]">{{ health.modelService.value?.model || '模型' }} · {{ modelStateLabel }}</span>
      </div>
    </div>
  </header>

  <div class="panel panel--elevated detail-section composer-panel">
    <div class="query-switch" role="group" aria-label="查询方式" :class="{ filters: mode === 'filters' }">
      <button type="button" :aria-pressed="mode === 'question'" :disabled="loading" @click="selectMode('question')">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 3q0 9 9 9-9 0-9 9 0-9-9-9 9 0 9-9ZM19 2v6m-3-3h6"/></svg>自然语言
      </button>
      <button type="button" :aria-pressed="mode === 'filters'" :disabled="loading" @click="selectMode('filters')">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 7h3m6 0h11m-20 10h11m6 0h3"/><circle cx="8" cy="7" r="3"/><circle cx="16" cy="17" r="3"/></svg>配伍条件
      </button>
    </div>
    <section v-show="mode === 'question'" class="natural-query" aria-label="自然语言条件输入">
      <div class="section-heading ask-head">
        <h2 class="sr-only">自然语言检索</h2>
        <span v-if="modelReady" class="model-cost">问题会发送至模型服务并按量计费，请勿填写个人信息。</span>
        <button v-else type="button" class="text-button" :disabled="health.loading.value" @click="health.load()">重新检测</button>
      </div>
      <p v-if="!modelReady" class="notice-text model-notice" role="status">
        {{ health.loading.value ? '正在检测模型…' : '模型尚未就绪，暂时无法提交。' }}
        可试填示例，或<button class="text-button" type="button" @click="selectMode('filters')">切换到本地检索</button>。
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
            :readonly="loading"
            type="text"
            autocomplete="off"
            :maxlength="MAX_LENGTH"
            placeholder="例如，含甘草的补益剂"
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
        <button type="submit" class="primary-button composer-submit" :disabled="!modelReady || loading || !question.trim()">
          <svg v-if="!loading" aria-hidden="true" viewBox="0 0 24 24"><path d="M21 3 3 10l8 3 3 8 7-18Zm0 0L11 13"/></svg>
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
          :aria-pressed="question === example"
          @click="question = example; inputEl?.focus()"
        >{{ example }}</button>
      </div>
    </section>

    <section v-show="mode === 'filters'" class="local-query" aria-labelledby="local-title">
      <div class="section-heading">
        <h2 id="local-title" class="sr-only">配伍条件检索</h2>
        <span>直接查询本地数据库，无需模型</span>
      </div>
      <form class="local-fields" @submit.prevent="searchLocal">
        <label>查询对象
          <select v-model="target">
            <option value="formula">经典方剂</option>
            <option value="patent_medicine">中成药</option>
          </select>
        </label>
        <label>名称包含
          <input v-model="ingredients.name_contains" type="search" maxlength="40" :placeholder="target === 'formula' ? '如 四君子' : '如 百部丸'">
        </label>
        <label>含有药味
          <input v-model="ingredients.includes_herb" type="search" maxlength="40" placeholder="如 甘草">
        </label>
        <label>排除药味
          <input v-model="ingredients.excludes_herb" type="search" maxlength="40" placeholder="如 桂枝">
        </label>
        <button type="submit" class="primary-button" :disabled="loading || !conditions.length">按条件检索</button>
        <button type="button" class="text-button" :disabled="!conditions.length" @click="resetLocal">重置</button>
      </form>
      <p>每个药味栏可填一味药。排除检索会跳过成分未知的条目，结果仅表示来源中没有相关记录。</p>
    </section>

  </div>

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
.composer-panel { border-color:#d6dbcd; padding:24px 28px; box-shadow:0 6px 24px #38301708; }
.model-cost { font-size:13px; color:var(--qh-ink-muted); }
.ask-head { align-items:center; flex-wrap:wrap; }
.query-switch {
  position:relative; isolation:isolate; display:grid; grid-template-columns:1fr 1fr;
  max-width:314px; padding:4px; background:#e9eee7; border-radius:15px;
  box-shadow:inset 0 1px 3px #254a3512;
}
.query-switch::before {
  content:""; position:absolute; inset:4px auto 4px 4px; width:calc(50% - 4px); z-index:-1;
  background:#fffefa; border-radius:11px; box-shadow:0 2px 6px #163a2820,0 1px 1px #163a2812;
}
.query-switch.filters::before { transform:translateX(100%); }
.query-switch button {
  display:flex; gap:8px; align-items:center; justify-content:center;
  font-size:15px; color:#57635f; border:0; border-radius:11px; background:transparent; min-height:40px;
  transition:var(--qh-transition);
}
.query-switch button[aria-pressed=true] { color:#124d3b; font-weight:650; }
.query-switch svg, .composer-submit svg { width:18px; height:18px; fill:none; stroke:currentColor; stroke-width:1.75; stroke-linecap:round; stroke-linejoin:round; }
.composer-panel { position:relative; }
.natural-query, .local-query { padding-top:20px; }
.natural-query .section-heading, .local-query .section-heading { margin:0; min-height:0; }
@media (min-width:920px) {
  .natural-query .section-heading, .local-query .section-heading { position:absolute; top:36px; right:28px; }
}
@media (max-width:919px) {
  .natural-query .section-heading, .local-query .section-heading { margin-bottom:10px; }
  .query-switch { max-width:100%; }
  .natural-query, .local-query { padding-top:12px; }
}
@media (prefers-reduced-motion:no-preference) {
  .query-switch::before { transition:transform 300ms var(--qh-spring); }
  .natural-query .composer-form, .prompt-row, .local-fields, .local-query p { animation:switch-panel 225ms var(--qh-ease-out); }
  .local-fields, .local-query p { --offset:10px; }
  @keyframes switch-panel { from { opacity:.15; transform:translateX(var(--offset,-10px)); } }
}
.prompt-row .chip[aria-pressed=true] { background:#d4e8d9; border:1px solid #7d998a; }
.composer-form .composer-submit { gap:8px; border-radius:12px; }
.composer-form .search-input-shell { border-radius:12px; }
.composer-form .search-input-shell { min-height:54px; background:#fffefb; }
.composer-form .composer-submit { min-width:112px; }
.prompt-row .chip { background:#edf3ed; color:var(--qh-primary); border:1px solid transparent; }
.prompt-row .chip:hover { border-color:#739985; }
@media (max-width:720px) { .composer-panel { padding:16px; } .model-cost { font-size:12px; } }

.local-query span, .local-query p { color: var(--qh-ink-muted); font-size: 13px; }
.local-query p { margin: 16px 0 0; }
.local-fields { display: flex; flex-wrap: wrap; gap: 16px; align-items: flex-end; }
.local-fields label { flex: 1 1 132px; min-width: 0; font-size: 14px; color: var(--qh-ink-secondary); }
.local-fields input, .local-fields select { display: block; width: 100%; margin-top: 7px; background: var(--qh-surface); border: 1px solid var(--qh-border-strong); border-radius: 8px; padding: 8px 11px; }
.local-fields button, .local-fields input, .local-fields select { min-height: 44px; }
@media(max-width: 650px) {
  .local-fields { gap: 12px; }
  .local-fields label { flex-basis: 44%; }
  .local-fields button[type=submit] { flex: 1; }
}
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
  .composer-form .search-input-shell { flex:0 0 auto; min-height:48px; padding:0 10px; }
  .composer-form .clear-btn { width:32px; height:32px; }
  .composer-form .composer-submit { min-height:46px; }
  .prompt-row { gap:8px; }
  .prompt-row .chip { min-height:38px; }
  .char-hint:not(.near-limit) { display:none; }

  .composer-submit {
    width: 100%;
    min-height: 42px;
  }

  .conditions-panel {
    padding: var(--qh-space-3) var(--qh-space-4);
  }
}
</style>
