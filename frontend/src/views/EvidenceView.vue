<script setup lang="ts">
import { computed, onMounted, watch } from 'vue'
import { get, useLoader } from '../api/client'
import type { EvidenceDetail } from '../api/types'
import { relationStyles } from '../graph'
import { edgePropertyNames, evidenceKinds, formatEdgeProperty, label, refocusHeading, relationNames, setTitle, typeNames } from '../labels'
import CopyText from '../components/CopyText.vue'
import StateView from '../components/StateView.vue'

const props = defineProps<{ id: string }>()
const { data, error, loading, load } = useLoader(signal =>
  get<EvidenceDetail>(`/evidence/${encodeURIComponent(props.id)}`, {}, { signal }),
)
onMounted(load)
watch(() => props.id, () => void load())
setTitle('溯源证据详情')
watch(data, evidence => { if (evidence) refocusHeading() })

const entityLink = (id: string) => `/entity/${encodeURIComponent(id)}`
const json = (value: unknown) => JSON.stringify(value, null, 2)

function brief(value: unknown): string {
  if (value === null || typeof value !== 'object') return String(value ?? '')
  const entries = Object.entries(value as Record<string, unknown>)
  const parts = entries.flatMap(([field, v]) => {
    const key = field === 'dosage' ? 'dosage_raw' : field
    if (!Object.hasOwn(edgePropertyNames, key) || v == null || typeof v === 'object') return []
    return [edgePropertyNames[key] + ' ' + formatEdgeProperty(key, v)]
  })
  if (parts.length) return parts.join(' · ').slice(0, 160)
  const rows = entries
    .filter(([, v]) => typeof v === 'string' && /[\u3400-\u9fff]/.test(v))
    .slice(0, 3).map(([, v]) => String(v))
  const raw = entries.filter(([, v]) => typeof v === 'string' || typeof v === 'number')
    .slice(0, 3).map(([k, v]) => k + ' ' + String(v))
  return (rows.length ? rows : raw).join(' · ').slice(0, 160) || '该字段为结构化记录，可展开核对各项原值。'
}

function formatLicense(statement: string): string {
  return statement
    .replace(/[；;。\s]*声明依据本地\s*_source-page\.md[。.]?/gi, '')
    .replace(/\bcc0-(\d+(?:\.\d+)?)\b/gi, 'CC0 $1')
    .replace(/\bcc-by((?:-(?:nc|sa|nd))*)-(\d+(?:\.\d+)?)\b/gi, (_, mods: string, ver: string) =>
      `CC BY${mods.toUpperCase()} ${ver}`,
    )
    .trim()
}

const hasDistinctExcerpt = computed(() => {
  const ev = data.value
  if (!ev || !ev.excerpt) return false
  if (typeof ev.raw_value === 'string') {
    return ev.excerpt.trim() !== ev.raw_value.trim()
  }
  return true
})
</script>

<template>
  <h1 v-if="!data" class="page-title" tabindex="-1">溯源证据详情</h1>
  <StateView :loading="loading" :error="error" invalid-is-not-found not-found-text="未找到该证据，链接可能已失效。" @retry="load">
    <template v-if="data">
      <header class="page-header folio" data-plate="study">
        <span class="folio-kicker">溯源 · 原始记录</span>
        <div class="page-header__main">
          <h1 tabindex="-1">
            溯源证据详情<span class="tag cert-kind-tag" :data-ev-kind="data.kind">{{ label(evidenceKinds, data.kind) }}</span>
          </h1>

          <div class="page-header__actions">
            <template v-if="data.target.kind === 'entity'">
              <RouterLink class="ghost-button" :to="entityLink(data.target.entity.id)">查看所属实体</RouterLink>
              <RouterLink class="ghost-button" :to="`/graph/${encodeURIComponent(data.target.entity.id)}`">查看图谱</RouterLink>
            </template>
            <template v-else>
              <RouterLink class="ghost-button" :to="entityLink(data.target.edge.source.id)">查看起点实体</RouterLink>
              <RouterLink class="ghost-button" :to="`/graph/${encodeURIComponent(data.target.edge.source.id)}`">查看图谱</RouterLink>
            </template>
          </div>
        </div>

        <div class="page-header__meta evidence-meta-bar">
          <span class="meta-primary">{{ data.dataset.title }}</span>
          <span class="meta-sep" aria-hidden="true">·</span>
          <span>字段定位：<code class="locator-code" translate="no">{{ data.field_path || '整条记录' }}</code></span>
          <span class="meta-sep" aria-hidden="true">·</span>
          <span class="ev-id-inline">
            <span class="ev-id-label">证据 ID</span>
            <CopyText :text="data.id" label="证据 ID" />
          </span>
        </div>
      </header>

      <!-- 1. Primary Focal Panel: Evidenced Claim + Raw Source Value -->
      <section class="panel panel--elevated detail-section claim-panel" aria-labelledby="claim-heading">
        <div class="section-heading">
          <h2 id="claim-heading">所证对象与原始值</h2>
        </div>

        <div class="subject-bar" aria-label="证据对象">
          <template v-if="data.target.kind === 'entity'">
            <span class="subject-role">归属实体</span>
            <span class="subject-stop">
              <RouterLink class="text-link triple-link" :to="entityLink(data.target.entity.id)">
                {{ data.target.entity.label }}
              </RouterLink>
              <span class="kind-badge" :data-kind="data.target.entity.type">{{ label(typeNames, data.target.entity.type) }}</span>
            </span>
          </template>

          <template v-else>
            <span class="subject-stop">
              <span class="subject-role">起点</span>
              <RouterLink class="text-link triple-link" :to="entityLink(data.target.edge.source.id)">
                {{ data.target.edge.source.label }}
              </RouterLink>
              <span class="kind-badge" :data-kind="data.target.edge.source.type">{{ label(typeNames, data.target.edge.source.type) }}</span>
            </span>

            <span
              class="triple-relation"
              :style="{ '--rel-color': relationStyles[data.target.edge.relation]?.color ?? 'var(--qh-primary)' }"
            >
              <span class="triple-arrow" aria-hidden="true">──</span>
              <span>{{ label(relationNames, data.target.edge.relation) }}</span>
              <span class="triple-arrow" aria-hidden="true">→</span>
            </span>

            <span class="subject-stop">
              <span class="subject-role">终点</span>
              <RouterLink class="text-link triple-link" :to="entityLink(data.target.edge.target.id)">
                {{ data.target.edge.target.label }}
              </RouterLink>
              <span class="kind-badge" :data-kind="data.target.edge.target.type">{{ label(typeNames, data.target.edge.target.type) }}</span>
            </span>
          </template>
        </div>

        <div v-if="hasDistinctExcerpt" class="excerpt-block">
          <p class="sub-label">摘录</p>
          <blockquote class="classical-quote raw-quote">{{ data.excerpt }}</blockquote>
        </div>

        <div class="raw-value-block">
          <p v-if="hasDistinctExcerpt" class="sub-label">原始值</p>
          <blockquote v-if="typeof data.raw_value === 'string'" class="classical-quote raw-quote">{{ data.raw_value }}</blockquote>
          <template v-else>
            <p class="sub-label">所证字段 <code>{{ data.field_path || '整条记录' }}</code></p>
            <blockquote v-if="!hasDistinctExcerpt" class="classical-quote raw-quote">{{ brief(data.raw_value) }}</blockquote>
            <details class="fold">
              <summary>查看完整字段值（JSON）</summary>
              <pre class="attr-json cert-json" translate="no">{{ json(data.raw_value) }}</pre>
            </details>
          </template>
        </div>
      </section>

      <!-- 2. Secondary Provenance & Dataset Attribution -->
      <section class="panel detail-section provenance-panel" aria-labelledby="record-heading">
        <div class="section-heading">
          <h2 id="record-heading">来源记录与数据集许可</h2>
        </div>

        <dl class="kv-dl">
          <div>
            <dt>来源文件</dt>
            <dd><code class="locator-code" translate="no">{{ data.source_record.filename }}</code></dd>
          </div>
          <div>
            <dt>记录键</dt>
            <dd><code class="locator-code" translate="no">{{ data.source_record.record_key }}</code></dd>
          </div>
          <div>
            <dt>记录定位</dt>
            <dd><code class="locator-code" translate="no">{{ data.source_record.record_locator }}</code></dd>
          </div>
          <div>
            <dt>文件 SHA-256</dt>
            <dd><CopyText :text="data.source_record.file_sha256" label="文件哈希" /></dd>
          </div>
          <div>
            <dt>数据集版本</dt>
            <dd>{{ data.dataset.version_label }}</dd>
          </div>
          <div>
            <dt>署名</dt>
            <dd>{{ data.dataset.attribution }}</dd>
          </div>
          <div>
            <dt>使用许可</dt>
            <dd>{{ formatLicense(data.dataset.license_statement) }}</dd>
          </div>
          <div>
            <dt>来源地址</dt>
            <dd>
              <a class="text-link ext-url" :href="data.dataset.source_url" target="_blank" rel="noopener noreferrer">
                {{ data.dataset.source_url }}
              </a>
            </dd>
          </div>
        </dl>

        <details class="fold raw-record-fold">
          <summary>查看完整原始记录</summary>
          <div class="fold-json-wrap">
            <p v-if="data.source_record.content_truncated" class="notice-text trunc-notice">记录超过 64 KB，已截断。</p>
            <pre class="attr-json cert-json" translate="no">{{ json(data.source_record.content) }}</pre>
          </div>
        </details>
      </section>
    </template>
  </StateView>
</template>

<style scoped>
.cert-kind-tag[data-ev-kind="source_quote"] {
  color: var(--qh-seal);
  background-color: var(--qh-seal-soft);
  border-color: var(--qh-seal-border);
}

.cert-kind-tag[data-ev-kind="bibliographic"] {
  color: var(--qh-kind-text-fg);
  background-color: var(--qh-kind-text-bg);
  border-color: var(--qh-kind-text-border);
}

.evidence-meta-bar {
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

.ev-id-inline {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  max-width: 100%;
}

.ev-id-label {
  font-size: var(--qh-text-xs);
  color: var(--qh-ink-muted);
}

.locator-code {
  font-family: var(--qh-font-mono);
  font-size: var(--qh-text-xs);
  color: var(--qh-ink-secondary);
  background-color: var(--qh-bg-subtle);
  border-radius: var(--qh-radius-sm);
  padding: 1px 6px;
  overflow-wrap: anywhere;
}

/* Single-Layer Relation Triple & Focal Raw Value */
.subject-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-4);
  padding-bottom: var(--qh-space-4);
  margin-bottom: var(--qh-space-4);
  border-bottom: 1px solid var(--qh-border-subtle);
  min-width: 0;
}

.subject-stop {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px var(--qh-space-2);
  min-width: 0;
}

.subject-role {
  font-size: var(--qh-text-xs);
  font-weight: 500;
  color: var(--qh-ink-muted);
}

.triple-link {
  font-family: var(--qh-font-serif);
  font-size: var(--qh-text-lg);
  font-weight: 600;
  color: var(--qh-ink);
  border-bottom-color: rgba(27, 36, 32, 0.22);
}

.triple-link:hover {
  color: var(--qh-primary);
  border-bottom-color: var(--qh-primary);
}

.triple-relation {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--qh-text-sm);
  font-weight: 600;
  color: var(--rel-color, var(--qh-primary));
  white-space: nowrap;
}

.triple-arrow {
  opacity: 0.75;
}

.excerpt-block + .raw-value-block {
  margin-top: var(--qh-space-4);
}

.sub-label {
  margin: 0 0 var(--qh-space-2);
  font-size: var(--qh-text-xs);
  font-weight: 600;
  color: var(--qh-ink-muted);
}

.raw-quote {
  margin: 0;
  padding: var(--qh-space-4) var(--qh-space-5);
  font-size: 1rem;
  line-height: var(--qh-leading-relaxed);
  white-space: pre-line;
}

.cert-json {
  margin: 0;
}

.raw-record-fold {
  padding-top: var(--qh-space-3);
  border-top: 1px solid var(--qh-border-subtle);
}

.fold-json-wrap {
  margin-top: var(--qh-space-3);
}

.trunc-notice {
  margin-bottom: var(--qh-space-2);
}

.ext-url {
  font-family: var(--qh-font-mono);
  font-size: var(--qh-text-sm);
  overflow-wrap: anywhere;
}

@media (max-width: 720px) {
  .page-header__actions {
    width: 100%;
  }

  .page-header__actions .ghost-button {
    flex: 1 1 auto;
  }

  .raw-quote {
    padding: var(--qh-space-3) var(--qh-space-4);
  }
}

.claim-panel { border:1px solid #d5dacd; border-left:4px solid var(--qh-primary); background:linear-gradient(125deg,#fff,#fffdf5); }
.raw-value-block .raw-quote { font: 19px/1.9 KaiTi, STKaiti, var(--qh-font-serif); color:#234739; background:#edf3ea; padding:16px 20px; border-radius:2px 12px 12px 2px; }
.raw-value-block details { margin-top:16px; }
.cert-json { border-radius:12px; font-size:13px; }
.provenance-panel { box-shadow:none; }
</style>
