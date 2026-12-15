<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { get, useHealth, useLoader } from '../api/client'
import type { DatasetPage, Stats } from '../api/types'
import { label, number, projectionNames, relationNames, serviceStates, setTitle, typeNames } from '../labels'
import CopyText from '../components/CopyText.vue'
import StateView from '../components/StateView.vue'

const services: Record<string, { title: string; role: string }> = {
  database: { title: '关系主库', role: '权威实体、关系与证据存储' },
  neo4j: { title: '图数据库', role: '邻接子图与两跳路径查询' },
  model: { title: '模型服务', role: '按需条件解析与循证释义' },
}

// These endpoints take no build_id parameter; get() still checks versioned responses.
const stats = useLoader(signal => get<Stats>('/stats', {}, { signal, pinBuild: false }))
const health = useHealth()
const datasets = useLoader(signal => get<DatasetPage>('/datasets', {}, { signal }))
onMounted(() => { void stats.load(); void health.load(); void datasets.load() })
setTitle('数据统计')

const sorted = (counts: Record<string, number>) => Object.entries(counts).sort((a, b) => b[1] - a[1])
const sum = (counts: Record<string, number>) => Object.values(counts).reduce((a, b) => a + b, 0)
const maxVal = (counts: Record<string, number>) => Math.max(0, ...Object.values(counts))

const datasetMax = computed(() => {
  const items = datasets.data.value?.items ?? []
  return {
    entities: Math.max(0, ...items.map(d => d.counts.entities)),
    edges: Math.max(0, ...items.map(d => d.counts.edges)),
    source_records: Math.max(0, ...items.map(d => d.counts.source_records)),
  }
})

function barPct(count: number, max: number): string {
  if (!count || !max) return '0%'
  const pct = (count / max) * 100
  return `${Math.max(2.5, Math.min(100, Number(pct.toFixed(1))))}%`
}

function shareText(count: number, total: number): string {
  if (!total) return '0.0%'
  const pct = (count / total) * 100
  if (pct > 0 && pct < 0.1) return '<0.1%'
  return `${pct.toFixed(1)}%`
}
</script>

<template>
  <header class="page-header">
    <div class="page-header__main">
      <div>
        <h1 tabindex="-1">数据统计</h1>
        <p class="page-header__sub">查看全库收录规模与服务状态。选择实体类型，可直接浏览对应条目。</p>
      </div>
    </div>
  </header>

  <StateView :loading="stats.loading.value" :error="stats.error.value" @retry="stats.load">
    <template v-if="stats.data.value">
      <section class="stats-overview detail-section" aria-label="业务记录总量">
        <div class="overview-monument">
          <span class="monument-label">业务记录总量</span>
          <strong class="monument-figure">{{ number(stats.data.value.business_records) }}</strong>
          <p class="monument-formula">
            去重实体 {{ number(stats.data.value.entities) }} + 业务关系 {{ number(stats.data.value.edges) }}
          </p>
        </div>

        <div class="overview-kpis">
          <div class="kpi-item">
            <span class="kpi-label">去重实体</span>
            <strong class="kpi-value">{{ number(stats.data.value.entities) }}</strong>
            <small class="kpi-hint">{{ Object.keys(stats.data.value.entity_types).length }} 类中医药概念</small>
          </div>
          <div class="kpi-item">
            <span class="kpi-label">业务关系</span>
            <strong class="kpi-value">{{ number(stats.data.value.edges) }}</strong>
            <small class="kpi-hint">{{ Object.keys(stats.data.value.relations).length }} 类语义关联</small>
          </div>
          <div class="kpi-item">
            <span class="kpi-label">证据记录</span>
            <strong class="kpi-value">{{ number(stats.data.value.evidence) }}</strong>
            <small class="kpi-hint">逐条保留原始字段定位</small>
          </div>
          <div class="kpi-item">
            <span class="kpi-label">数据来源</span>
            <strong class="kpi-value">{{ datasets.data.value ? number(datasets.data.value.total) : '2' }}</strong>
            <small class="kpi-hint">本草典 · TCM-MKG</small>
          </div>
        </div>
      </section>

      <div class="stats-grid">
        <section class="panel" aria-labelledby="types-heading">
          <div class="section-heading">
            <h2 id="types-heading">按实体类型</h2>
            <span class="muted">{{ Object.keys(stats.data.value.entity_types).length }} 类</span>
          </div>
          <table class="dist-table">
            <thead>
              <tr>
                <th scope="col">类型与占比</th>
                <th scope="col" class="numeric">实体数</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="[type, count] in sorted(stats.data.value.entity_types)" :key="type">
                <td class="dist-cell">
                  <div class="dist-label-row">
                    <RouterLink class="kind-badge type-link" :data-kind="type" :to="{ path: '/', query: { type } }">
                      {{ label(typeNames, type) }} <span aria-hidden="true">↗</span>
                    </RouterLink>
                    <span class="share-pct">{{ shareText(count, sum(stats.data.value.entity_types)) }}</span>
                  </div>
                  <div class="bar-track" aria-hidden="true">
                    <div
                      class="bar-fill"
                      :style="{
                        width: barPct(count, maxVal(stats.data.value.entity_types)),
                        backgroundColor: `var(--qh-kind-${type}-node, var(--qh-primary))`,
                      }"
                    ></div>
                  </div>
                </td>
                <td class="numeric count-cell">{{ number(count) }}</td>
              </tr>
            </tbody>
            <tfoot>
              <tr>
                <th scope="row">合计</th>
                <td class="numeric">{{ number(sum(stats.data.value.entity_types)) }}</td>
              </tr>
            </tfoot>
          </table>
        </section>

        <section class="panel" aria-labelledby="relations-heading">
          <div class="section-heading">
            <h2 id="relations-heading">按关系类型</h2>
            <span class="muted">{{ Object.keys(stats.data.value.relations).length }} 类</span>
          </div>
          <table class="dist-table">
            <thead>
              <tr>
                <th scope="col">关系与占比</th>
                <th scope="col" class="numeric">关系数</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="[relation, count] in sorted(stats.data.value.relations)" :key="relation">
                <td class="dist-cell">
                  <div class="dist-label-row">
                    <span class="rel-title">{{ label(relationNames, relation) }}</span>
                    <span class="share-pct">{{ shareText(count, sum(stats.data.value.relations)) }}</span>
                  </div>
                  <div class="bar-track" aria-hidden="true">
                    <div
                      class="bar-fill rel-fill"
                      :style="{ width: barPct(count, maxVal(stats.data.value.relations)) }"
                    ></div>
                  </div>
                </td>
                <td class="numeric count-cell">{{ number(count) }}</td>
              </tr>
            </tbody>
            <tfoot>
              <tr>
                <th scope="row">合计</th>
                <td class="numeric">{{ number(sum(stats.data.value.relations)) }}</td>
              </tr>
            </tfoot>
          </table>
        </section>
      </div>
    </template>
  </StateView>

  <section class="panel detail-section" aria-labelledby="datasets-heading">
    <div class="section-heading">
      <h2 id="datasets-heading">按数据来源</h2>
      <RouterLink class="text-link dataset-jump" to="/datasets">查看来源与许可详情</RouterLink>
    </div>
    <StateView :loading="datasets.loading.value" :error="datasets.error.value" @retry="datasets.load">
      <div v-if="datasets.data.value" class="table-wrap">
        <table class="source-table">
          <thead>
            <tr>
              <th scope="col">数据来源</th>
              <th scope="col" class="numeric">实体</th>
              <th scope="col" class="numeric">业务关系</th>
              <th scope="col" class="numeric">来源记录</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="d in datasets.data.value.items" :key="d.id">
              <td class="source-name-cell">
                <RouterLink class="text-link source-title-link" to="/datasets">{{ d.title }}</RouterLink>
                <span class="source-version">{{ d.version_label }}</span>
              </td>
              <td class="numeric metric-bar-cell">
                <span class="metric-num">{{ number(d.counts.entities) }}</span>
                <span class="mini-track" aria-hidden="true">
                  <span class="mini-fill" :style="{ width: barPct(d.counts.entities, datasetMax.entities) }"></span>
                </span>
              </td>
              <td class="numeric metric-bar-cell">
                <span class="metric-num">{{ number(d.counts.edges) }}</span>
                <span class="mini-track" aria-hidden="true">
                  <span class="mini-fill" :style="{ width: barPct(d.counts.edges, datasetMax.edges) }"></span>
                </span>
              </td>
              <td class="numeric metric-bar-cell">
                <span class="metric-num">{{ number(d.counts.source_records) }}</span>
                <span class="mini-track" aria-hidden="true">
                  <span class="mini-fill mini-fill-muted" :style="{ width: barPct(d.counts.source_records, datasetMax.source_records) }"></span>
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="footnote">
        统计口径：业务记录总量为去重实体与业务关系之和；来源原始记录、证据及别名单独统计，不计入业务记录总量。
      </p>
    </StateView>
  </section>

  <section class="panel detail-section" aria-labelledby="health-heading">
    <div class="section-heading health-heading">
      <h2 id="health-heading">运行状态</h2>
      <button type="button" class="ghost-button refresh-btn" :disabled="health.loading.value" @click="health.load">
        {{ health.loading.value ? '检查中…' : '刷新' }}
      </button>
    </div>

    <StateView :loading="health.loading.value && !health.data.value" :error="health.error.value" @retry="health.load">
      <ul v-if="health.data.value" class="service-list">
        <li v-for="(meta, key) in services" :key="key" class="service-item">
          <div class="service-top">
            <span class="service-name">{{ meta.title }}</span>
            <span :class="['state', health.data.value.services[key]?.status]">
              {{ label(serviceStates, health.data.value.services[key]?.status) || '未知' }}
            </span>
          </div>
          <small v-if="key === 'neo4j'" class="muted">
            {{ meta.role }} · 图投影：{{ label(projectionNames, health.data.value.services.neo4j?.projection) || '未知' }} · {{ health.data.value.services.neo4j?.queryable ? '可查询' : '完整图谱不可查询' }}
          </small>
          <small v-else class="muted">{{ meta.role }}</small>
          <small v-if="health.data.value.services[key]?.message" class="service-msg">
            {{ health.data.value.services[key]?.message }}
          </small>
        </li>
      </ul>
      <p class="connection-note">模型连接按配置单独验证，刷新运行状态不会发起模型调用。</p>
    </StateView>

    <div v-if="stats.data.value" class="build">
      <span class="build-label">数据快照批次：</span>
      <CopyText :text="stats.data.value.build_id" label="批次 ID" />
    </div>
  </section>
</template>

<style scoped>
.stats-overview {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(0, 1.4fr);
  gap: var(--qh-space-5);
  padding: var(--qh-space-5) 28px;
  background:
    linear-gradient(100deg,#123b32f7 0%,#133d34da 22%,#24534336 47%,#122f29ad 100%),
    url("../assets/rivers.webp") center 52% / cover, #204438;
  border-radius: var(--qh-radius-lg);
  box-shadow: var(--qh-shadow-md);
  color: var(--qh-ink-on-primary);
  align-items: center;
}

.overview-monument {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.monument-label {
  font-size: var(--qh-text-sm);
  font-weight: 500;
  letter-spacing: 0.04em;
  color: rgba(248, 252, 249, 0.85);
}

.monument-figure {
  font-family: var(--qh-font-serif);
  font-size: 2.625rem;
  line-height: 1.18;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--qh-ink-on-primary);
  margin: var(--qh-space-1) 0 var(--qh-space-2);
}

.monument-formula {
  margin: 0;
  font-size: var(--qh-text-xs);
  font-variant-numeric: tabular-nums;
  color: rgba(248, 252, 249, 0.78);
}

.overview-kpis {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--qh-space-3);
}

.kpi-item {
  padding: var(--qh-space-3) var(--qh-space-4);
  border-radius: var(--qh-radius-md);
  background-color: #123d36c9;
  backdrop-filter: blur(7px);
  border: 1px solid rgba(248, 252, 249, 0.14);
  min-width: 0;
}

.kpi-label {
  display: block;
  font-size: var(--qh-text-xs);
  color: rgba(248, 252, 249, 0.78);
}

.kpi-value {
  display: block;
  font-family: var(--qh-font-serif);
  font-size: var(--qh-text-xl);
  line-height: 1.3;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--qh-ink-on-primary);
  margin: 2px 0;
}

.kpi-hint {
  display: block;
  font-size: var(--qh-text-xs);
  line-height: 1.45;
  color: rgba(248, 252, 249, 0.72);
}

.dist-table th,
.dist-table td {
  vertical-align: middle;
}

.dist-cell {
  min-width: 0;
}

.dist-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--qh-space-2);
  margin-bottom: 6px;
}

.rel-title {
  font-weight: 500;
  color: var(--qh-ink);
}

.share-pct {
  font-family: var(--qh-font-mono);
  font-size: var(--qh-text-xs);
  font-variant-numeric: tabular-nums;
  color: var(--qh-ink-muted);
  flex-shrink: 0;
}

.bar-track {
  width: 100%;
  height: 5px;
  border-radius: var(--qh-radius-pill);
  background-color: var(--qh-bg-subtle);
  overflow: hidden;
}

.bar-fill {
  height: 100%;
  border-radius: var(--qh-radius-pill);
}

.rel-fill {
  background-color: var(--qh-primary);
}

.count-cell {
  font-weight: 600;
  color: var(--qh-ink);
  white-space: nowrap;
}

.dataset-jump {
  font-size: var(--qh-text-sm);
}

.source-name-cell {
  min-width: 140px;
}

.source-title-link {
  font-family: var(--qh-font-serif);
  font-weight: 600;
}

.source-version {
  display: block;
  margin-top: 2px;
  font-size: var(--qh-text-xs);
  color: var(--qh-ink-muted);
}

.metric-bar-cell {
  min-width: 88px;
}

.metric-num {
  display: block;
  font-weight: 600;
  color: var(--qh-ink);
  margin-bottom: 5px;
}

.mini-track {
  display: block;
  width: 100%;
  max-width: 112px;
  height: 4px;
  margin-left: auto;
  border-radius: var(--qh-radius-pill);
  background-color: var(--qh-bg-subtle);
  overflow: hidden;
}

.mini-fill {
  display: block;
  height: 100%;
  border-radius: var(--qh-radius-pill);
  background-color: var(--qh-primary);
}

.mini-fill-muted {
  background-color: var(--qh-ink-muted);
  opacity: 0.65;
}

.health-heading {
  align-items: center;
}

.refresh-btn {
  padding: 5px 14px;
}

.service-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--qh-space-5);
}

.service-item {
  display: flex;
  flex-direction: column;
  gap: var(--qh-space-1);
  padding-right: var(--qh-space-4);
  border-right: 1px solid var(--qh-border-subtle);
  min-width: 0;
}

.service-item:last-child {
  padding-right: 0;
  border-right: 0;
}

.service-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px var(--qh-space-2);
}

.service-name {
  font-family: var(--qh-font-serif);
  font-weight: 600;
  font-size: var(--qh-text-base);
  color: var(--qh-ink);
}

.service-msg {
  font-size: var(--qh-text-xs);
  color: var(--qh-amber);
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.build-label {
  font-weight: 500;
  color: var(--qh-ink-secondary);
}

@media (max-width: 960px) {
  .stats-overview {
    background-image:linear-gradient(112deg,#12372ff5,#133d3499 52%,#143e3333),url("../assets/rivers.webp");
    grid-template-columns: 1fr;
    padding: var(--qh-space-5);
  }

  .service-list {
    grid-template-columns: 1fr;
    gap: 0;
  }

  .service-item {
    padding: var(--qh-space-3) 0;
    border-right: 0;
    border-bottom: 1px solid var(--qh-border-subtle);
  }

  .service-item:first-child {
    padding-top: 0;
  }

  .service-item:last-child {
    padding-bottom: 0;
    border-bottom: 0;
  }
}

@media (max-width: 720px) {
  .stats-overview {
    padding: var(--qh-space-4);
    gap: var(--qh-space-4);
  }

  .monument-figure {
    font-size: 2.125rem;
  }

  .overview-kpis {
    gap: var(--qh-space-2);
  }

  .kpi-item {
    padding: var(--qh-space-3);
  }

  .kpi-value {
    font-size: 1.25rem;
  }

  .source-table th,
  .source-table td {
    padding: var(--qh-space-2) 6px;
    font-size: var(--qh-text-sm);
  }

  .source-name-cell {
    min-width: 92px;
  }

  .metric-bar-cell {
    min-width: 64px;
  }
}
.type-link { gap:6px; min-height:30px; transition:var(--qh-transition); }
.type-link span { font-size:14px; }
.type-link:hover, .type-link:focus-visible { box-shadow:0 0 0 2px var(--qh-primary); }
tr:has(.type-link):is(:hover,:focus-within) { background:#f2f7f0; }
@media (prefers-reduced-motion:no-preference) {
  .bar-fill { transform-origin:left; animation:bar-grow 480ms var(--qh-ease-out); }
  @keyframes bar-grow { from { transform:scaleX(0); } }
  .type-link:active { scale:.96; }
}
</style>
