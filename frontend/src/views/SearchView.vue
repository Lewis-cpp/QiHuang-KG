<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter, type LocationQuery } from 'vue-router'
import { get, useLoader } from '../api/client'
import type { EntityPage, Stats } from '../api/types'
import { datasetNames, label, number, setTitle, typeNames } from '../labels'
import EntityHitItem from '../components/EntityHitItem.vue'
import Pager from '../components/Pager.vue'
import StateView from '../components/StateView.vue'

const LIMIT = 20
const MAX_OFFSET = 50000
const MAX_PAGE = Math.floor(MAX_OFFSET / LIMIT) + 1
const route = useRoute()
const router = useRouter()

// The URL is the search state, so back/forward and refresh restore the same results (spec §5.5).
const one = (value: LocationQuery[string]) => (Array.isArray(value) ? value[0] : value) ?? ''
const criteria = computed(() => {
  const page = Math.min(MAX_PAGE, Math.max(1, Number.parseInt(one(route.query.page), 10) || 1))
  const dataset = Object.hasOwn(datasetNames, one(route.query.dataset)) ? one(route.query.dataset) : ''
  return {
    q: one(route.query.q).slice(0, 100),
    type: kindsFor(dataset).includes(one(route.query.type)) ? one(route.query.type) : '',
    dataset,
    page,
  }
})
const showExamples = computed(() => !criteria.value.q.trim() && !criteria.value.type)
const idle = computed(() => showExamples.value && !criteria.value.dataset)
const examples = computed(() => criteria.value.dataset === 'tcm-mkg'
  ? ['甘草', '百部丸', '心经'] : ['四君子汤', '甘草', '猪苓汤', '人参'])
function kindsFor(dataset: string) {
  if (dataset === 'bencaodian') return ['formula', 'herb', 'pattern', 'text']
  if (dataset === 'tcm-mkg') return ['patent_medicine', 'herbal_piece', 'medicinal_property', 'tcm_term', 'icd11_code']
  return ['formula', 'herb', 'pattern', 'text', 'patent_medicine', 'herbal_piece', 'medicinal_property', 'tcm_term', 'icd11_code']
}
const browseKinds = computed(() => kindsFor(criteria.value.dataset))
const { data: stats, load: loadStats } = useLoader(signal => get<Stats>('/stats', {}, { signal }))
watch(idle, active => { if (active && !stats.value) void loadStats() }, { immediate: true })

// Single-stroke illustrations for the nine catalog sections, in directory order.
const glyphs = [
  'M6 17h36v4H6z M9 21q1 14 15 14t15-14 M17 35l-2 4h18l-2-4 M27 17 38 5q4-3 5 2l-8 10 M12 13q6-3 0-7m8 7q6-4 0-9 M16 25q2 4 6 5',
  'M8 41Q14 24 33 12 M15 31Q6 10 41 6Q40 38 15 31 M24 21l1-8m3 5 8-1 M17 28l-1-8 M18 27l11-2 M10 35Q2 32 5 21q7 3 6 9',
  'M5 22C1 7 17 3 24 15 34 1 51 14 41 28L24 42 13 32 M3 25h11l4-7 6 14 5-12 3 5h12',
  'M9 10Q9 6 13 6h25v30H13a4 4 0 0 0 0 8h26 M9 10v30m26-4v7 M15 6v30 M9 13h8M9 21h8M9 29h8 M26 11h7v17h-7z M12 40h20',
  'M14 5h20v6H14z M17 11v5Q9 19 9 25v12q0 5 6 5h18q6 0 6-5V25q0-6-8-9v-5 M9 23h30M9 36h30 M24 26v7m-4-3.5h8',
  'M5 30c0-11 24-11 24 0S5 41 5 30z M5 30v5c0 11 24 11 24 0v-5 M12 30c0-4 10-4 10 0s-10 4-10 0 M14 20Q16 3 33 7t6 19l-7 7 M23 16q3-7 10-4t1 10 M41 12q10 9-9 27',
  'M24 4q-3 9-12 18a15 15 0 1 0 24 0Q27 13 24 4 M14 29q0 8 9 10 M24 34V22m-6 6h12',
  'M24 12Q16 5 4 8v29q12-3 20 4 8-7 20-4V8q-12-3-20 4v29 M10 15l8 2m-8 5 8 2m-8 5 8 2 M30 17l8-2m-8 9 8-2m-8 9 8-2',
  'M8 6h22l10 10v26H8z M30 6v11h10 M14 15h8 M15 23v12m5-12v12m6-12v12m4-12v12m4-12v12',
]
const form = ref({ q: '', type: '', dataset: '' })

const { data, error, loading, load, cancel } = useLoader(signal => get<EntityPage>('/entities', {
  q: criteria.value.q, type: criteria.value.type, dataset: criteria.value.dataset,
  limit: LIMIT, offset: (criteria.value.page - 1) * LIMIT,
}, { signal }))

watch(criteria, value => {
  form.value = { q: value.q, type: value.type, dataset: value.dataset }
  setTitle(value.q ? `检索“${value.q}”` : '检索')
  if (idle.value) cancel()
  else void load()
}, { immediate: true })

function navigate(state: { q: string; type: string; dataset: string }, page = 1, replace = false) {
  const query: Record<string, string> = {}
  if (state.q.trim()) query.q = state.q.trim()
  if (kindsFor(state.dataset).includes(state.type)) query.type = state.type
  if (state.dataset) query.dataset = state.dataset
  if (page > 1) query.page = String(page)
  void (replace ? router.replace : router.push)({ path: '/', query })
}
const apply = () => {
  if (idle.value && !form.value.q.trim() && !form.value.type && !form.value.dataset) {
    document.getElementById('query')?.focus()
    return
  }
  navigate(form.value)
}
function clearQuery() {
  form.value.q = ''
  navigate(form.value)
}

// A page past the end (e.g. a stale link) moves to the last page that has results.
watch(data, result => {
  if (result && !result.items.length && result.total > 0 && criteria.value.page > 1) {
    navigate(criteria.value, Math.min(MAX_PAGE, Math.ceil(result.total / LIMIT)), true)
  }
})
</script>

<template>
  <header v-if="idle" class="atlas">
    <div class="atlas-copy">
      <div class="imprint" aria-hidden="true">岐 黄 知 图 <i /> 本 草 典 藏</div>
      <h1 tabindex="-1">中医药知识图谱<span aria-hidden="true">本草</span></h1>
      <p>从一味药、一首方，查到相关证候与古籍出处。</p>
      <RouterLink v-if="stats" to="/stats" class="scale" aria-label="查看全部收录统计">
        <span><b>{{ number(stats.entities) }}</b> 实体</span>
        <span><b>{{ number(stats.edges) }}</b> 关系</span>
        <span><b>{{ number(stats.evidence) }}</b> 证据</span>
      </RouterLink>
    </div>
  </header>
  <header v-else class="page-header page-header--compact folio results-heading" data-plate="study">
    <h1 tabindex="-1">检索结果</h1>
    <span v-if="criteria.type || criteria.dataset">{{ [datasetNames[criteria.dataset], typeNames[criteria.type]].filter(Boolean).join(' · ') }}</span>
  </header>

  <section
    :class="['panel', 'panel--elevated', 'search-workbench', { 'is-results': !idle }]"
    aria-label="知识检索"
  >
    <form class="search-form" role="search" @submit.prevent="apply()">
      <div class="search-input-shell query-shell">
        <svg class="search-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
          <circle cx="8.75" cy="8.75" r="5.5" stroke="currentColor" stroke-width="1.6" />
          <line x1="12.9" y1="12.9" x2="17" y2="17" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
        </svg>
        <label class="sr-only" for="query">关键词</label>
        <input
          id="query"
          v-model="form.q"
          name="q"
          type="search"
          autocomplete="off"
          maxlength="100"
          placeholder="输入名称、别名或拼音，支持繁简字"
        />
        <button
          v-if="form.q"
          type="button"
          class="clear-input"
          aria-label="清空关键词"
          @click="clearQuery"
        >×</button>
      </div>

      <label class="sr-only" for="kind">实体类型</label>
      <select id="kind" v-model="form.type" class="filter-select" name="type" @change="apply()">
        <option value="">全部类型</option>
        <option v-for="value in kindsFor(form.dataset)" :key="value" :value="value">{{ label(typeNames, value) }}</option>
      </select>

      <label class="sr-only" for="dataset">数据来源</label>
      <select id="dataset" v-model="form.dataset" class="filter-select" name="dataset" @change="apply()">
        <option value="">全部来源</option>
        <option v-for="(name, value) in datasetNames" :key="value" :value="value">{{ name }}</option>
      </select>

      <button type="submit" class="primary-button search-submit" :disabled="loading">
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg>
        {{ loading ? '检索中…' : '检索' }}
      </button>
    </form>

    <div v-if="showExamples" class="starter-zone">
      <div class="starter-row">
        <span class="starter-label">试试搜</span>
        <RouterLink
          v-for="example in examples"
          :key="example"
          class="chip"
          :to="{ path: '/', query: { q: example, dataset: criteria.dataset || undefined } }"
        >{{ example }}</RouterLink>
        <RouterLink v-if="idle" class="source-link" to="/datasets">本草典 · TCM-MKG <span aria-hidden="true">↗</span></RouterLink>
      </div>
      <div v-if="!idle" class="starter-row">
        <span class="starter-label">按类目浏览</span>
        <RouterLink
          v-for="kind in browseKinds"
          :key="kind"
          class="chip"
          :to="{ path: '/', query: { type: kind, dataset: criteria.dataset || undefined } }"
        >{{ label(typeNames, kind) }}</RouterLink>
      </div>
    </div>

    <div v-if="!idle" class="results-zone">
      <div class="results-bar">
        <p v-if="data && !error && !loading" class="results-count">找到 <strong>{{ number(data.total) }}</strong> 条记录</p>
        <RouterLink class="text-button" to="/">清空筛选</RouterLink>
      </div>
      <StateView
        :loading="loading"
        :error="error"
        :empty="data?.total === 0"
        empty-text="没有找到匹配记录，试试换个关键词，或放宽类型与来源筛选。"
        @retry="load"
      >
        <template v-if="data">
          <ul class="results">
            <EntityHitItem v-for="item in data.items" :key="item.id" :item="item" />
          </ul>

          <Pager
            :total="data.total"
            :limit="LIMIT"
            :max-offset="MAX_OFFSET"
            :offset="(criteria.page - 1) * LIMIT"
            :disabled="loading"
            @change="navigate(criteria, $event / LIMIT + 1)"
          />
        </template>
      </StateView>
    </div>
  </section>

  <section v-if="idle" class="directory" aria-labelledby="browse">
    <div class="directory-head">
      <h2 id="browse">分类浏览</h2>
      <i aria-hidden="true" />
      <RouterLink to="/stats" class="text-link">收录统计 →</RouterLink>
    </div>
    <div class="categories">
      <RouterLink v-for="(kind, index) in browseKinds" :key="kind" :to="{ path: '/', query: { type: kind } }"
        class="category" :style="{ '--pigment': 'var(--qh-kind-' + kind + '-fg)', '--wash': 'var(--qh-kind-' + kind + '-bg)' }">
        <svg viewBox="0 0 48 48" aria-hidden="true"><path :d="glyphs[index]"/></svg>
        <strong>{{ label(typeNames, kind) }}</strong>
        <span v-if="stats">{{ number(stats.entity_types[kind] ?? 0) }} 条</span>
      </RouterLink>
    </div>
    <RouterLink class="tour" to="/graph/bencaodian%3Aformula%3Asi_jun_zi_tang">
      <div>
        <span>图谱导览</span>
        <h2>从四君子汤出发</h2>
        <p>查看方剂组成，沿着药味探索相关方剂和证候。</p>
      </div>
      <svg viewBox="0 0 390 120" aria-hidden="true">
        <g fill="none" stroke="#a9c8b7" stroke-width="1.1">
          <path d="M66 31C111 31 130 60 190 60S260 31 320 31M66 90C111 90 130 60 190 60S260 90 320 90"/>
          <path stroke-dasharray="3 5" d="M0 10 66 31 10 70M0 116 66 90 35 58M389 113 320 90 377 61M390 0 320 31 362 55"/>
        </g>
        <g text-anchor="middle" fill="#fffae8" font-size="14">
          <circle cx="190" cy="60" r="42" stroke="#ddba78" fill="#194e42"/>
          <circle cx="190" cy="60" r="37" fill="#f1dab0"/>
          <text x="190" y="65" fill="#274435">四君子汤</text>
          <g v-for="(name, i) in ['人参', '白术', '茯苓', '甘草']" :key="name" :transform="'translate(' + (i % 2 ? 320 : 66) + ' ' + (i > 1 ? 90 : 31) + ')'">
            <circle r="23" stroke="#a2c6af" fill="#316956"/><text y="5">{{ name }}</text>
          </g>
        </g>
      </svg>
      <strong>进入图谱　→</strong>
    </RouterLink>
  </section>
</template>

<style scoped>
.page-header.results-heading { min-height:98px; padding:18px 3%; align-items:center; flex-direction:row; margin-bottom:16px; }
.page-header.results-heading { justify-content:flex-start; gap:18px; }
.page-header.results-heading::before { left:55%; background-size:cover; mask-image:linear-gradient(to right,transparent,#000 50%); }
.results-heading h1 { font-size:28px; }
.results-heading span { color:var(--qh-ink-secondary); font-size:14px; }
@media(max-width:680px) {
  .page-header.results-heading { flex-direction:column; align-items:flex-start; justify-content:center; gap:4px; min-height:78px; padding:10px 5%; }
  .results-heading h1 { font-size:23px; }
  .results-heading span { max-width:60%; font-size:13px; }
}


.search-workbench.is-results {
  margin-top: var(--qh-space-5);
}

.search-form {
  display: flex;
  align-items: stretch;
  gap: 10px;
}

.query-shell {
  flex: 1 1 300px;
}

/* Hide browser native search cancel X since we provide an accessible clear button */
.query-shell input::-webkit-search-cancel-button {
  -webkit-appearance: none;
  appearance: none;
}

.clear-input {
  display: inline-grid;
  place-items: center;
  flex: 0 0 24px;
  width: 24px;
  height: 24px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background-color: var(--qh-bg-subtle);
  color: var(--qh-ink-secondary);
  font-size: var(--qh-text-base);
  line-height: 1;
}

.clear-input:hover {
  background-color: var(--qh-primary-soft);
  color: var(--qh-primary);
}

.filter-select {
  flex-shrink: 0;
  min-width: 118px;
  min-height: 46px;
  padding: 6px 12px;
  border: 1px solid var(--qh-border);
  border-radius: var(--qh-radius-md);
  background-color: var(--qh-bg-subtle);
  color: var(--qh-ink-secondary);
  font-size: var(--qh-text-sm);
  cursor: pointer;
  transition: var(--qh-transition);
}

.filter-select:hover {
  border-color: var(--qh-border-strong);
  background-color: var(--qh-surface);
}

.search-submit {
  min-height: 46px;
  padding: 0 var(--qh-space-5);
  touch-action: manipulation;
}

.starter-zone {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: var(--qh-space-4);
  padding-top: var(--qh-space-4);
  border-top: 1px solid var(--qh-border-subtle);
}

.starter-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--qh-space-2);
}

.starter-label {
  font-size: var(--qh-text-sm);
  color: var(--qh-ink-muted);
  margin-right: 2px;
}

.results-zone {
  margin-top: var(--qh-space-4);
  padding-top: var(--qh-space-3);
  border-top: 1px solid var(--qh-border-subtle);
}

.results-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-4);
  padding-bottom: 10px;
  margin-bottom: var(--qh-space-1);
  border-bottom: 1px solid var(--qh-border-subtle);
}

.results-count {
  margin: 0;
  font-size: var(--qh-text-sm);
  font-variant-numeric: tabular-nums;
  color: var(--qh-ink-muted);
}

.results-count strong {
  color: var(--qh-ink);
  font-weight: 600;
}

@media (max-width: 720px) {

  .search-workbench.is-results {
    margin-top: var(--qh-space-4);
  }

  .search-form {
    flex-wrap: wrap;
  }

  .query-shell {
    flex-basis: 100%;
  }

  .filter-select {
    flex: 1 1 120px;
    min-width: 0;
  }

  .search-submit {
    flex: 1 1 100%;
    min-height: 42px;
  }
}

.atlas {
  margin-top: 24px;
  position: relative;
  min-height: clamp(318px, 30vw, 402px);
  display: flex;
  align-items: center;
  background: #faeedb url('../assets/herbal-atlas.webp') center 53% / cover no-repeat;
  border-radius: 20px;
  box-shadow: inset 0 0 0 1px #975a191f;
  isolation: isolate;
  overflow: hidden;
}
.atlas-copy { padding: 18px 0 54px 6%; color: #234b3e; }
.imprint { font: 600 14px var(--qh-font-serif); color: #875728; display:flex; align-items:center; gap:14px; letter-spacing: .12em; }
.imprint i { width:48px; height:1px; background:#b08a55; }
.atlas h1 { margin: 20px 0 13px; font: bold clamp(38px, 4.3vw, 64px)/1.14 KaiTi, STKaiti, var(--qh-font-serif); letter-spacing:.045em; color:#173e32; display:flex; align-items:center; }
.atlas h1 span { writing-mode:vertical-rl; padding: 5px 3px; margin-left:12px; color:#fff9e7; background:#a73927; border-radius:5px 4px; font:500 .28em/1.1 KaiTi, var(--qh-font-serif); letter-spacing:.08em; transform:rotate(5deg); outline:1px solid #fff4d8; outline-offset:-3px; }
.atlas p { font-size:clamp(14px,1.22vw,17px); margin:0 0 24px; color:#495747; letter-spacing:.035em; }
.scale { display:inline-flex; align-items:center; gap:20px; color:#485846; font-size:13px; }
.scale span { display:flex; align-items:baseline; gap:7px; }
.scale span + span { padding-left:20px; border-left:1px solid #99744160; }
.scale b { font: 500 clamp(20px,2vw,29px)/1.1 Georgia,serif; color:#154839; font-variant-numeric:tabular-nums; }
.scale:hover b { color:var(--qh-seal); }
.search-workbench { border-radius:16px; }
.search-workbench:not(.is-results) {
  position:relative;
  margin:-40px 4% 0;
  padding:21px 24px 18px;
  box-shadow:0 10px 24px #4431140b,0 2px 6px #44311408;
  border:1px solid #e7dece;
  background:#fffefa;
}
.search-submit { display:flex; justify-content:center; gap:8px; font-size:16px; letter-spacing:.06em; min-width:118px; }
.search-submit svg { width:19px; height:19px; stroke:currentColor; stroke-width:1.75; fill:none; }
.query-shell, .filter-select, .search-submit { min-height:52px; border-radius:10px; }
.filter-select { background-color:#f8f8f3; font-size:14px; }
.query-shell { border-color:#c0cec3; }
.query-shell input { font-size:16px; }
.starter-zone { border:0; margin-top:15px; padding:0; }
.starter-row .chip { font-size:13px; padding:4px 13px; border:1px solid transparent; background:#edf3ed; color:var(--qh-primary); }
.starter-row .chip:hover { border-color:#659884; }
.source-link { margin-left:auto; color:var(--qh-ink-muted); font:14px var(--qh-font-serif); }
.source-link span { font:16px var(--qh-font-sans); color:#8d5528; }
.directory { margin:34px 0 0; }
.directory-head { display:flex; gap:22px; align-items:center; margin-bottom:18px; }
.directory-head h2, .tour h2 { font: bold 26px KaiTi,STKaiti,var(--qh-font-serif); letter-spacing:.04em; margin:0; }
.directory-head h2 { color:#1e4438; display:flex; align-items:center; gap:10px; }
.directory-head h2::before { content:''; width:5px; height:21px; border-radius:1px; background:var(--qh-seal); }
.directory-head i { flex:1; height:1px; background:linear-gradient(90deg,#d9cfba,transparent); }
.directory-head a { font-size:14px; }
.categories { display:grid; grid-template-columns:repeat(9,minmax(0,1fr)); gap:12px; }
.category {
  display:flex;
  align-items:center;
  justify-content:center;
  flex-direction:column;
  min-height:146px;
  padding:12px 0;
  border:1px solid #e8e4d8;
  border-radius:14px;
  background:var(--qh-surface);
  color:var(--qh-ink);
  transition:var(--qh-transition);
}
.category svg { box-sizing:content-box; width:36px; height:36px; padding:10px; stroke:var(--pigment); stroke-width:1.8; stroke-linejoin:round; stroke-linecap:round; fill:none; background:var(--wash); border-radius:50%; transition:var(--qh-transition); }
.category strong { font-size:15px; line-height:1.5; margin:10px 0 2px; }
.category span { font-size:13px; color:var(--qh-ink-muted); font-variant-numeric:tabular-nums; }
.category:hover, .category:focus-visible { color:var(--pigment); border-color:var(--pigment); transform:translateY(-3px); box-shadow:0 6px 20px #2c382512; }
.category:hover svg { transform:scale(1.09); }
.tour { display:flex; margin-top:32px; border-radius:16px; padding:20px 4%; align-items:center; justify-content:space-between; gap:20px; background:radial-gradient(ellipse at 63% 55%,#366d58,transparent 58%),#133e35; color:#fffae9; }
.tour h2 { color:inherit; margin:6px 0; }
.tour p { margin:0; font-size:14px; color:#d5e7db; }
.tour span { letter-spacing:.22em; color:#e7c892; font:14px var(--qh-font-serif); }
.tour svg { width:36%; }
.tour strong { font-size:14px; white-space:nowrap; padding:11px 20px; border:1px solid #ebdebd96; border-radius:8px; }
.tour:hover strong { background:#f7e7c2; color:#133e35; }
@media (max-width:1050px) {
  .categories { gap:8px; }
  .category { min-height:126px; }
  .category strong { font-size:13px; }
  .atlas-copy { padding-left:4%; }
  .scale { gap:12px; }
  .scale span + span { padding-left:12px; }
  .search-workbench:not(.is-results) { margin-inline:2%; }
}
@media (max-width:900px) {
  .atlas { background-position:56% 50%; min-height:288px; }
  .atlas-copy { padding-bottom:40px; }
  .categories { grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; }
  .category { display:grid; grid-template-columns:auto 1fr; gap:0 12px; min-height:82px; padding:12px; }
  .category svg { grid-row:1/3; width:32px; height:32px; }
  .category strong { margin:0; font-size:15px; align-self:end; }
  .category span { align-self:start; }
  .source-link { display:none; }
  .search-workbench:not(.is-results) { padding:16px; }
  .filter-select { min-width:100px; padding:4px 6px; }
  .search-submit { min-width:92px; padding:0 10px; }
  .tour svg { display:none; }
}
@media (max-width:720px) {
  .atlas { min-height:238px; margin-top:14px; border-radius:14px; background-position:60% 50%; }
  .atlas::before { content:''; position:absolute; inset:0; background:linear-gradient(90deg,#fff1dded 0%,#fff1dd99 46%,transparent 75%); z-index:-1; }
  .atlas-copy { padding:12px 4% 32px; }
  .atlas h1 { font-size:clamp(26px,5.75vw,37px); margin:14px 0 9px; }
  .atlas p { max-width:55%; line-height:1.7; font-size:13px; margin-bottom:16px; }
  .imprint { font-size:11px; gap:6px; }
  .imprint i { width:24px; }
  .scale { font-size:11px; gap:8px; }
  .scale span { gap:4px; align-items:center; }
  .scale span + span { padding-left:8px; }
  .scale b { font-size:17px; }
  .search-workbench:not(.is-results) { margin:-19px 2% 0; padding:13px; }
  .search-form { gap:8px; }
  .query-shell, .filter-select, .search-submit { min-height:43px; }
  .query-shell input { font-size:14px; }
  .filter-select, .search-submit { min-width:0; flex:1 1 0; font-size:13px; }
  .starter-zone { margin-top:12px; }
  .starter-row { gap:5px; }
  .starter-row .chip { padding:4px 8px; font-size:12px; }
  .directory { margin-top:22px; }
  .directory-head { margin-bottom:12px; }
  .directory-head h2,.tour h2 { font-size:22px; }
  .category { display:flex; min-height:110px; gap:2px; padding:10px 0; }
  .category strong, .category span { align-self:center; font-size:13px; }
  .category svg { width:28px; height:28px; padding:8px; margin-bottom:4px; }
  .category span { font-size:12px; }
  .tour { padding:20px; margin-top:18px; flex-wrap:wrap; gap:12px; }
}
@media (max-width:500px) {
  .atlas { background-size:auto 78%; background-position: 79% 4%; background-color:#f8ebd4; }
  .atlas::before { background:linear-gradient(0deg,#faead2 25%,transparent 48%),linear-gradient(90deg,#fff0d9 4%,#fff0d9e8 36%,transparent 75%); }
  .atlas h1 { font-size:clamp(22px,6.35vw,31px); text-shadow:0 0 6px #fff3da; }
  .atlas h1 span { display:none; }
  .atlas h1 { width:fit-content; text-shadow:0 0 7px #fff3da, 0 0 3px #fff3da; }
  .atlas-copy { padding:18px 5% 31px; }
  .atlas p { margin-bottom:35px; }
  .scale { display:flex; justify-content:space-between; gap:6px; }
  .scale b { font-size:16px; }
  .scale span + span { padding-left:6px; }
  .search-workbench:not(.is-results) { margin-inline:0; }
  .search-submit { gap:4px; }
  .search-submit svg { width:15px; }
}
</style>
