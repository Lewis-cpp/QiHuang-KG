<script setup lang="ts">
import { onMounted } from 'vue'
import { get, useLoader } from '../api/client'
import type { DatasetEntry, DatasetPage } from '../api/types'
import { number, setTitle } from '../labels'
import StateView from '../components/StateView.vue'

const volumeMeta: Record<string, { scope: string; defaultType: string }> = {
  bencaodian: {
    scope: '收录经典中药、历代方剂、中医证候与古籍文献记录。',
    defaultType: 'formula',
  },
  'tcm-mkg': {
    scope: '收录现代中成药、中药饮片、四气五味药性与 ICD-11 映射关系。',
    defaultType: 'patent_medicine',
  },
}

const { data, error, loading, load } = useLoader(signal => get<DatasetPage>('/datasets', {}, { signal }))
onMounted(load)
setTitle('数据来源')

function formatLicense(statement: string): string {
  const cleaned = statement
    .replace(/[；;。\s]*声明依据本地\s*_source-page\.md[。.]?/gi, '')
    .trim()
  const ccMatch = cleaned.match(/^cc-([a-z-]+)-(\d+(?:\.\d+)?)$/i)
  if (ccMatch) return `CC ${ccMatch[1].toUpperCase()} ${ccMatch[2]}`
  return cleaned
}

function getMeta(dataset: DatasetEntry) {
  return volumeMeta[dataset.id] ?? {
    scope: '结构化中医药实体、关系与原始出处记录。',
    defaultType: 'herb',
  }
}
</script>

<template>
  <header class="page-header">
    <div class="page-header__main">
      <div>
        <h1 tabindex="-1">数据来源</h1>
        <p class="page-header__sub">收录数据集的规模统计、原始发布地址、开放许可与署名信息。</p>
      </div>
    </div>
  </header>

  <StateView :loading="loading" :error="error" :empty="data?.total === 0" empty-text="当前批次没有登记来源。" @retry="load">
    <div v-if="data" class="datasets-grid">
      <article
        v-for="dataset in data.items"
        :key="dataset.id"
        class="panel dataset-panel"
        :aria-labelledby="`ds-${dataset.id}`"
      >
        <div class="dataset-head">
          <h2 :id="`ds-${dataset.id}`">{{ dataset.title }}</h2>
          <p class="dataset-version muted">{{ dataset.version_label }}</p>
          <p class="dataset-scope">{{ getMeta(dataset).scope }}</p>
        </div>

        <dl class="dataset-counts">
          <div class="count-item">
            <dt>实体</dt>
            <dd>{{ number(dataset.counts.entities) }}</dd>
          </div>
          <div class="count-item">
            <dt>业务关系</dt>
            <dd>{{ number(dataset.counts.edges) }}</dd>
          </div>
          <div class="count-item">
            <dt>来源记录</dt>
            <dd>{{ number(dataset.counts.source_records) }}</dd>
          </div>
        </dl>

        <dl class="kv-dl kv-dl--compact dataset-dl">
          <div>
            <dt>来源地址</dt>
            <dd>
              <a
                class="text-link external-url"
                :href="dataset.source_url"
                target="_blank"
                rel="noopener noreferrer"
              >
                <span>{{ dataset.source_url }}</span>
                <svg class="ext-icon" viewBox="0 0 14 14" aria-hidden="true">
                  <path d="M8.5 2.5h3v3M11.2 2.8 6.3 7.7M10.5 8.2v2.6a.7.7 0 0 1-.7.7H3.2a.7.7 0 0 1-.7-.7V4.2a.7.7 0 0 1 .7-.7h2.6" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round" />
                </svg>
              </a>
            </dd>
          </div>
          <div>
            <dt>开放许可</dt>
            <dd>{{ formatLicense(dataset.license_statement) }}</dd>
          </div>
          <div>
            <dt>署名</dt>
            <dd>{{ dataset.attribution }}</dd>
          </div>
        </dl>

        <div class="dataset-actions">
          <RouterLink
            class="ghost-button"
            :to="{ path: '/', query: { dataset: dataset.id, type: getMeta(dataset).defaultType } }"
          >
            浏览收录条目
          </RouterLink>
          <RouterLink class="text-link stats-link" to="/stats">
            查看统计分布
          </RouterLink>
        </div>
      </article>
    </div>
  </StateView>
</template>

<style scoped>
.datasets-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 380px), 1fr));
  gap: var(--qh-space-5);
}

.dataset-panel {
  display: flex;
  flex-direction: column;
}

.dataset-head h2 {
  font-size: 1.375rem;
  margin: 0 0 var(--qh-space-1);
}

.dataset-version {
  margin: 0;
  font-size: var(--qh-text-xs);
}

.dataset-scope {
  margin: var(--qh-space-2) 0 0;
  font-size: var(--qh-text-sm);
  color: var(--qh-ink-secondary);
  line-height: var(--qh-leading-normal);
}

.dataset-counts {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--qh-space-4);
  margin: var(--qh-space-4) 0;
  padding: var(--qh-space-3) 0;
  border-top: 1px solid var(--qh-border-subtle);
  border-bottom: 1px solid var(--qh-border-subtle);
}

.count-item {
  min-width: 0;
}

.count-item dt {
  font-size: var(--qh-text-xs);
  color: var(--qh-ink-muted);
}

.count-item dd {
  margin: 2px 0 0;
  font-family: var(--qh-font-serif);
  font-size: 1.25rem;
  line-height: 1.3;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--qh-primary);
  overflow-wrap: anywhere;
}

.dataset-dl {
  margin-bottom: var(--qh-space-4);
  flex: 1;
}

.external-url {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  max-width: 100%;
  overflow-wrap: anywhere;
}

.ext-icon {
  width: 12px;
  height: 12px;
  flex-shrink: 0;
  transform: translateY(1px);
}

.dataset-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-4);
  margin-top: auto;
  padding-top: var(--qh-space-3);
  border-top: 1px solid var(--qh-border-subtle);
}

.stats-link {
  font-size: var(--qh-text-sm);
}

@media (max-width: 720px) {
  .dataset-counts {
    gap: var(--qh-space-2);
  }

  .count-item dd {
    font-size: 1.0625rem;
  }
}
</style>
