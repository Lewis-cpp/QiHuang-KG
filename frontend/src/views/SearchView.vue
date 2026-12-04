<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter, type LocationQuery } from 'vue-router'
import { get, useLoader } from '../api/client'
import type { EntityPage } from '../api/types'
import { datasetNames, label, number, setTitle, typeNames } from '../labels'
import EntityHitItem from '../components/EntityHitItem.vue'
import Pager from '../components/Pager.vue'
import StateView from '../components/StateView.vue'

const LIMIT = 20
const MAX_PAGE = Math.floor(10000 / LIMIT) + 1
const examples = ['四君子汤', '甘草', '猪苓汤']
const browseKinds = ['formula', 'herb', 'pattern', 'text', 'patent_medicine', 'herbal_piece'] as const
const route = useRoute()
const router = useRouter()

// The URL is the search state, so back/forward and refresh restore the same results (spec §5.5).
const one = (value: LocationQuery[string]) => (Array.isArray(value) ? value[0] : value) ?? ''
const criteria = computed(() => {
  const page = Math.min(MAX_PAGE, Math.max(1, Number.parseInt(one(route.query.page), 10) || 1))
  return {
    q: one(route.query.q).slice(0, 100),
    type: typeNames[one(route.query.type)] ? one(route.query.type) : '',
    dataset: datasetNames[one(route.query.dataset)] ? one(route.query.dataset) : '',
    page,
  }
})
const idle = computed(() => !criteria.value.q.trim() && !criteria.value.type)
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
  if (state.type) query.type = state.type
  if (state.dataset) query.dataset = state.dataset
  if (page > 1) query.page = String(page)
  void (replace ? router.replace : router.push)({ path: '/', query })
}
const apply = () => navigate(form.value)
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
  <header v-if="idle" class="page-header page-header--borderless search-lead">
    <div class="page-header__main">
      <div>
        <h1 tabindex="-1">检索</h1>
        <p class="page-header__sub">
          检索本草典与 TCM-MKG 收录的方剂、中药、中成药、饮片及术语，支持正名与来源别名，逐项关联原始证据。
        </p>
      </div>
    </div>
  </header>
  <h1 v-else class="sr-only" tabindex="-1">检索结果</h1>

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
          placeholder="输入方剂、中药、饮片或术语名称…"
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
        <option v-for="(name, value) in typeNames" :key="value" :value="value">{{ name }}</option>
      </select>

      <label class="sr-only" for="dataset">数据来源</label>
      <select id="dataset" v-model="form.dataset" class="filter-select" name="dataset" @change="apply()">
        <option value="">全部来源</option>
        <option v-for="(name, value) in datasetNames" :key="value" :value="value">{{ name }}</option>
      </select>

      <button type="submit" class="primary-button search-submit" :disabled="loading">
        {{ loading ? '检索中…' : '检索' }}
      </button>
    </form>

    <div v-if="idle" class="starter-zone">
      <div class="starter-row">
        <span class="starter-label">示例：</span>
        <RouterLink
          v-for="example in examples"
          :key="example"
          class="chip"
          :to="{ path: '/', query: { q: example } }"
        >{{ example }}</RouterLink>
      </div>
      <div class="starter-row">
        <span class="starter-label">按类目浏览：</span>
        <RouterLink
          v-for="kind in browseKinds"
          :key="kind"
          class="chip"
          :to="{ path: '/', query: { type: kind } }"
        >{{ label(typeNames, kind) }}</RouterLink>
      </div>
    </div>

    <div v-else class="results-zone">
      <StateView
        :loading="loading"
        :error="error"
        :empty="data?.total === 0"
        empty-text="没有找到匹配记录，试试换个关键词，或放宽类型与来源筛选。"
        @retry="load"
      >
        <template v-if="data">
          <div class="results-bar">
            <p class="results-count">找到 <strong>{{ number(data.total) }}</strong> 条记录</p>
            <RouterLink class="text-button" to="/">清空筛选</RouterLink>
          </div>

          <ul class="results">
            <EntityHitItem v-for="item in data.items" :key="item.id" :item="item" />
          </ul>

          <Pager
            :total="data.total"
            :limit="LIMIT"
            :offset="(criteria.page - 1) * LIMIT"
            :disabled="loading"
            @change="navigate(criteria, $event / LIMIT + 1)"
          />
        </template>
      </StateView>
    </div>
  </section>
</template>

<style scoped>
.search-lead {
  padding-top: var(--qh-space-6);
  padding-bottom: var(--qh-space-3);
  margin-bottom: var(--qh-space-3);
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
  .search-lead {
    padding-top: var(--qh-space-4);
  }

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
</style>
