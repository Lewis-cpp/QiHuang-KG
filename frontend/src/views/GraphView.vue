<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { get, useLoader } from '../api/client'
import type { GraphPage, RelationPage } from '../api/types'
import {
  CANVAS_LIMITS,
  type Canvas,
  edgeRows,
  emptyCanvas,
  expansionText,
  type Merge,
  mergeHop,
  mergePaths,
  relationStyles,
  typeStyles,
  usageText,
} from '../graph'
import {
  edgePropertyNames,
  formatCategory,
  formatEdgeProperty,
  label,
  number,
  refocusHeading,
  relationNames,
  relationSections,
  setTitle,
  typeNames,
} from '../labels'
import EvidenceLinks from '../components/EvidenceLinks.vue'
import GraphCanvas, { type Selection } from '../components/GraphCanvas.vue'
import StateView from '../components/StateView.vue'
import TwoHopPaths from '../components/TwoHopPaths.vue'

const props = defineProps<{ id: string }>()
const route = useRoute()
const router = useRouter()

// Filter lives in the URL (?relation=A&relation=B); unknown values are dropped, an empty filter means all relations.
const RELATIONS = relationSections.map(s => s.relation)
const relations = computed(() => {
  const raw = route.query.relation
  const list = (Array.isArray(raw) ? raw : raw ? [raw] : []).filter((r): r is string => typeof r === 'string')
  return RELATIONS.filter(r => list.includes(r))
})

const { data, error, loading, load } = useLoader(signal =>
  get<GraphPage>('/graph', { center: props.id, relation: relations.value }, { signal }))
const expansion = useLoader((signal, id: string) =>
  get<GraphPage>('/graph', { center: id, relation: relations.value }, { signal }))
onMounted(load)
watch([() => props.id, relations], () => void load())
setTitle('关系图谱')

const canvas = shallowRef<Canvas>(emptyCanvas())
const selected = ref<Selection>(null)
const overlay = shallowRef<RelationPage | null>(null)
const neighborhood = shallowRef<Canvas>(emptyCanvas())
const overlayEdges = computed(() => new Set([...canvas.value.edges.keys()].filter(id => !neighborhood.value.edges.has(id))))
const limitHit = ref<{ id: string; label: string; nodes: number; edges: number } | null>(null)
const expanding = ref<string | null>(null)
const lastExpansion = ref<string | null>(null)
const canvasRef = ref<InstanceType<typeof GraphCanvas> | null>(null)
const stageRef = ref<HTMLElement | null>(null)
const overlayRef = ref<HTMLElement | null>(null)
const inspectorRef = ref<HTMLElement | null>(null)
const legendOpen = ref(false)
const isFullscreen = ref(false)

function onFullscreenChange() {
  isFullscreen.value = Boolean(document.fullscreenElement && document.fullscreenElement === stageRef.value)
  setTimeout(() => canvasRef.value?.fit(), 90)
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    if (legendOpen.value) {
      legendOpen.value = false
    } else if (isFullscreen.value && !document.fullscreenElement) {
      isFullscreen.value = false
      setTimeout(() => canvasRef.value?.fit(), 60)
    }
  }
}

onMounted(() => {
  document.addEventListener('fullscreenchange', onFullscreenChange)
  window.addEventListener('keydown', onKeydown)
})

onBeforeUnmount(() => {
  document.removeEventListener('fullscreenchange', onFullscreenChange)
  window.removeEventListener('keydown', onKeydown)
})

async function toggleFullscreen() {
  const el = stageRef.value
  if (!el) return
  try {
    if (document.fullscreenElement) {
      await document.exitFullscreen()
      return
    }
    if (el.requestFullscreen) {
      await el.requestFullscreen()
      return
    }
  } catch {
    // Fallback to CSS viewport overlay when browser blocks Fullscreen API.
  }
  isFullscreen.value = !isFullscreen.value
  setTimeout(() => canvasRef.value?.fit(), 80)
}

function scrollToInspector() {
  const reduced = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  inspectorRef.value?.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'nearest' })
}

const center = computed(() => data.value?.nodes[0] ?? null)
function reset() {
  const page = data.value
  if (!page) return
  expansion.cancel() // a pending expansion belongs to the canvas being replaced
  expansion.error.value = null
  expanding.value = null
  const merged = mergeHop(emptyCanvas(), page)
  canvas.value = merged.ok ? merged.canvas : emptyCanvas()
  overlay.value = null
  neighborhood.value = canvas.value
  selected.value = { kind: 'node', id: page.center }
  lastExpansion.value = page.center
  limitHit.value = null
}
watch(data, page => {
  if (!page) return
  reset()
  setTitle(`${page.nodes[0].label} · 关系图谱`)
  refocusHeading()
})

function apply(merge: Merge, id: string, name: string) {
  if (merge.ok) {
    canvas.value = merge.canvas
    limitHit.value = null
  } else {
    limitHit.value = { id, label: name, nodes: merge.nodes, edges: merge.edges }
  }
  return merge.ok
}

// spec §6.4: clicking a node requests its one-hop neighborhood and merges the result by ID.
async function expand(id: string) {
  selected.value = { kind: 'node', id }
  if (loading.value || canvas.value.expanded.has(id) || (expansion.loading.value && expanding.value === id)) return
  expanding.value = id
  const page = await expansion.load(id)
  if (!page) {
    if (!expansion.loading.value) expanding.value = null
    return
  }
  expanding.value = null
  const base = mergeHop(neighborhood.value, page)
  const merged = base.ok && overlay.value ? mergePaths(base.canvas, overlay.value) : base
  if (apply(merged, id, page.nodes[0].label) && base.ok) {
    neighborhood.value = base.canvas
    lastExpansion.value = id
  }
}

function showPaths(page: RelationPage) {
  if (apply(mergePaths(neighborhood.value, page), page.entity_id, page.nodes[page.entity_id]?.label ?? '')) {
    overlay.value = page
    selected.value = { kind: 'node', id: page.entity_id }
    void nextTick(() => overlayRef.value?.scrollIntoView({ block: 'start' }))
  }
}

function removeOverlay() {
  canvas.value = neighborhood.value
  overlay.value = null
  selected.value = { kind: 'node', id: props.id }
  limitHit.value = null
}

function setRelation(relation: string, on: boolean) {
  const next = RELATIONS.filter(r => (r === relation ? on : relations.value.includes(r)))
  void router.replace({ query: { ...route.query, relation: next.length ? next : undefined } })
}

function clearRelations() {
  void router.replace({ query: { ...route.query, relation: undefined } })
}

const rows = computed(() => edgeRows(canvas.value))
const selectedNode = computed(() => (selected.value?.kind === 'node' ? canvas.value.nodes.get(selected.value.id) ?? null : null))
const selectedEdge = computed(() => (selected.value?.kind === 'edge' ? canvas.value.edges.get(selected.value.id) ?? null : null))
const edgeSourceNode = computed(() => (selectedEdge.value ? canvas.value.nodes.get(selectedEdge.value.source_id) ?? null : null))
const edgeTargetNode = computed(() => (selectedEdge.value ? canvas.value.nodes.get(selectedEdge.value.target_id) ?? null : null))
const nodeName = (id: string) => canvas.value.nodes.get(id)?.label ?? id
const entityLink = (id: string) => `/entity/${encodeURIComponent(id)}`
const graphLink = (id: string) => ({ path: `/graph/${encodeURIComponent(id)}`, query: route.query })
const counts = computed(() => (data.value?.relation_counts ?? []).reduce<Record<string, number>>(
  (acc, c) => ({ ...acc, [c.relation]: (acc[c.relation] ?? 0) + c.count }), {}))
const filterOptions = computed(() => RELATIONS.filter(r => counts.value[r] || relations.value.includes(r)))
const lastText = computed(() => {
  const id = lastExpansion.value
  const exp = id ? canvas.value.expanded.get(id) : undefined
  return id && exp ? `「${nodeName(id)}」${expansionText(exp)}` : ''
})
const isNearLimit = computed(() =>
  canvas.value.nodes.size >= CANVAS_LIMITS.nodes * 0.8 || canvas.value.edges.size >= CANVAS_LIMITS.edges * 0.8,
)
const dashArray = (relation: string) => (relationStyles[relation]?.dash ?? []).join(' ')
</script>

<template>
  <h1 v-if="!data" class="page-title page-header--compact graph-title-placeholder" tabindex="-1">关系图谱</h1>
  <StateView
    :loading="loading && !data"
    :error="error"
    invalid-is-not-found
    not-found-text="未找到该实体，链接可能已失效。"
    @retry="load"
  >
    <template v-if="data && center">
      <header class="page-header page-header--compact graph-page-header" data-plate="landscape">
        <div class="graph-header-row">
          <div class="graph-title-group">
            <h1 tabindex="-1">
              {{ center.label }}<span class="tag" :data-kind="center.type">{{ label(typeNames, center.type) }}</span>
            </h1>
            <span class="graph-kicker">关系图谱</span>
          </div>
          <RouterLink class="ghost-button" :to="entityLink(center.id)">查看实体详情</RouterLink>
        </div>
      </header>

      <div class="graph-toolbar">
        <div v-if="filterOptions.length" class="filter-bar" role="group" aria-label="按关系类型筛选（不选即全部）">
          <span class="filter-label">一跳关系筛选</span>
          <label
            v-for="r in filterOptions"
            :key="r"
            class="relation-pill"
            :class="{ active: relations.includes(r), 'is-disabled': loading }"
            :style="{ '--rel-color': relationStyles[r]?.color ?? 'var(--qh-primary)' }"
          >
            <input
              type="checkbox"
              class="sr-only"
              :checked="relations.includes(r)"
              :disabled="loading"
              @change="setRelation(r, ($event.target as HTMLInputElement).checked)"
            />
            <svg class="pill-swatch" width="20" height="8" aria-hidden="true">
              <line
                x1="1"
                y1="4"
                x2="19"
                y2="4"
                :stroke="relationStyles[r]?.color ?? 'var(--qh-primary)'"
                stroke-width="2.2"
                :stroke-dasharray="dashArray(r)"
                stroke-linecap="round"
              />
            </svg>
            <span class="pill-label">{{ label(relationNames, r) }}</span>
            <span class="pill-count">{{ number(counts[r] ?? 0) }}</span>
          </label>
          <button
            v-if="relations.length"
            type="button"
            class="text-button reset-filter-btn"
            :disabled="loading"
            @click="clearRelations"
          >
            显示全部
          </button>
        </div>

        <div class="capacity-summary" aria-live="polite">
          <span class="capacity-copy" :class="{ 'is-warn': isNearLimit }">
            节点 {{ canvas.nodes.size }}/{{ CANVAS_LIMITS.nodes }} · 边 {{ canvas.edges.size }}/{{ CANVAS_LIMITS.edges }}
          </span>
          <span v-if="canvas.nodes.size > 27" class="capacity-note">悬停查看名称，放大至 150% 显示全部</span>
          <span v-if="expanding" class="capacity-note is-expanding">
            正在展开「{{ nodeName(expanding) }}」…
          </span>
          <span
            v-else-if="lastText && canvas.expanded.get(lastExpansion!)?.truncated"
            class="capacity-note is-truncated"
          >
            {{ lastText }}
          </span>
        </div>
      </div>

      <div v-if="limitHit" class="banner" role="alert">
        <span>展开「{{ limitHit.label }}」后画布将有 {{ limitHit.nodes }} 个节点、{{ limitHit.edges }} 条边，超过上限。可以清空画布，或以该节点为中心重新开始。</span>
        <span class="banner-actions">
          <button type="button" class="ghost-button" @click="reset">清空画布</button>
          <RouterLink class="ghost-button" :to="graphLink(limitHit.id)">以「{{ limitHit.label }}」为中心</RouterLink>
        </span>
      </div>
      <p v-if="expansion.error.value && expansion.error.value.status !== 409" class="error" role="alert">展开失败：{{ expansion.error.value.message }}</p>

      <div v-if="overlay" ref="overlayRef" class="path-overlay" role="status">
        <span>已叠加 {{ overlay.paths.length }} 条两跳路径，新增 {{ overlayEdges.size }} 条关系（金色虚线）。一跳筛选不影响这些路径。</span>
        <button type="button" class="ghost-button" @click="removeOverlay">移除叠加路径</button>
      </div>
      <div class="graph-layout">
        <div ref="stageRef" class="graph-stage" :class="{ 'is-fullscreen': isFullscreen }">
          <GraphCanvas
            ref="canvasRef"
            :canvas="canvas"
            :overlay-edges="overlayEdges"
            :center-id="center.id"
            :selected="selected"
            @node="expand"
            @edge="id => (selected = { kind: 'edge', id })"
          />

          <div class="stage-hud-bar">
            <div class="hud-cluster">
              <button
                type="button"
                class="hud-btn legend-toggle-btn"
                :class="{ active: legendOpen }"
                :aria-expanded="legendOpen"
                aria-controls="stage-legend-popover"
                @click="legendOpen = !legendOpen"
              >
                图例与说明
              </button>
            </div>

            <div class="hud-cluster" role="toolbar" aria-label="画布视图操作">
              <div class="hud-zoom-group">
                <button
                  type="button"
                  class="hud-btn hud-symbol"
                  aria-label="放大画布"
                  title="放大"
                  @click="canvasRef?.zoomIn()"
                >+</button>
                <span class="scale-reading" aria-label="当前缩放比例">{{ canvasRef?.zoomPercent ?? 100 }}%</span>
                <button
                  type="button"
                  class="hud-btn hud-symbol"
                  aria-label="缩小画布"
                  title="缩小"
                  @click="canvasRef?.zoomOut()"
                >−</button>
                <button
                  type="button"
                  class="hud-btn"
                  aria-label="居中适配画布"
                  title="居中适配"
                  @click="canvasRef?.fit()"
                >适配</button>
                <button
                  type="button"
                  class="hud-btn"
                  aria-label="重新排列图谱布局"
                  title="重新布局"
                  @click="canvasRef?.resetView()"
                >重排</button>
                <button
                  type="button"
                  class="hud-btn"
                  :aria-pressed="isFullscreen"
                  @click="toggleFullscreen"
                >{{ isFullscreen ? '退出全屏' : '全屏' }}</button>
              </div>
              <button type="button" class="hud-btn hud-clear" @click="reset">重置画布</button>
            </div>
          </div>

          <section
            v-if="legendOpen"
            id="stage-legend-popover"
            class="stage-legend-popover"
            aria-labelledby="stage-legend-heading"
          >
            <div class="legend-popover-head">
              <h2 id="stage-legend-heading">图谱图例与取舍说明</h2>
              <button type="button" class="legend-close-btn" aria-label="收起图例" @click="legendOpen = false">收起</button>
            </div>

            <div class="legend-group">
              <p class="legend-group-title">实体分类与节点状态</p>
              <ul class="legend-list compact-legend">
                <li v-for="(style, type) in typeStyles" :key="type">
                  <span class="swatch" :style="{ background: style.color }" aria-hidden="true"></span>
                  <span>{{ label(typeNames, String(type)) }}</span>
                </li>
                <li>
                  <span class="swatch center-swatch" aria-hidden="true"></span>
                  <span>中心节点</span>
                </li>
                <li>
                  <span class="swatch expanded-swatch" aria-hidden="true"></span>
                  <span>已展开节点</span>
                </li>
              </ul>
            </div>

            <div class="legend-group">
              <p class="legend-group-title">关系线型与设色</p>
              <ul class="legend-list compact-legend">
                <li v-for="r in RELATIONS" :key="r">
                  <svg width="32" height="10" aria-hidden="true">
                    <line
                      x1="0"
                      y1="5"
                      x2="32"
                      y2="5"
                      :stroke="relationStyles[r].color"
                      stroke-width="2.4"
                      :stroke-dasharray="dashArray(r)"
                      stroke-linecap="round"
                    />
                  </svg>
                  <span>{{ label(relationNames, r) }}</span>
                </li>
              </ul>
            </div>

            <p class="footnote legend-rule">
              邻居超上限时：关系少的类型优先完整显示；同类关系中，包含关系按君臣佐使排，其余按数据收录频次降序（不代表临床使用频率）。
            </p>
          </section>

          <div v-if="selectedNode || selectedEdge" class="mobile-selection-cue">
            <div class="cue-summary">
              <template v-if="selectedNode">
                <strong class="cue-title">{{ selectedNode.label }}</strong>
                <span class="cue-kind">{{ label(typeNames, selectedNode.type) }}</span>
              </template>
              <template v-else-if="selectedEdge">
                <strong class="cue-title">{{ label(relationNames, selectedEdge.relation) }}</strong>
                <span class="cue-kind">已选关系</span>
              </template>
            </div>
            <button type="button" class="cue-jump-btn" @click="scrollToInspector">定位详情 ↓</button>
          </div>
        </div>

        <aside ref="inspectorRef" class="panel graph-side" aria-live="polite" aria-labelledby="selection-heading">
          <div class="inspector-header">
            <h2 id="selection-heading">{{ selectedEdge ? '选中关系' : '选中节点' }}</h2>
            <span v-if="selectedNode && selectedNode.id === center.id" class="inspector-state">中心条目</span>
            <span v-else-if="selectedNode && canvas.expanded.has(selectedNode.id)" class="inspector-state">已展开</span>
          </div>

          <template v-if="selectedNode">
            <div class="inspector-node-hero">
              <p class="graph-node-title">
                {{ selectedNode.label }}<span class="tag" :data-kind="selectedNode.type">{{ label(typeNames, selectedNode.type) }}</span>
              </p>
              <p v-if="formatCategory(selectedNode.category)" class="inspector-category">
                分类：{{ formatCategory(selectedNode.category) }}
              </p>
            </div>

            <div class="inspector-notes">
              <p v-if="usageText(selectedNode)" class="graph-note usage-note">{{ usageText(selectedNode) }}</p>
              <p v-if="canvas.expanded.get(selectedNode.id)" class="graph-note">
                {{ expansionText(canvas.expanded.get(selectedNode.id)!) }}
              </p>
              <p v-else class="graph-note muted">尚未展开，点击画布节点或下方按钮展开一跳关系。</p>
            </div>

            <div class="graph-actions">
              <button
                v-if="!canvas.expanded.has(selectedNode.id)"
                type="button"
                class="primary-button inspector-primary-btn"
                :disabled="expanding === selectedNode.id"
                @click="expand(selectedNode.id)"
              >
                {{ expanding === selectedNode.id ? '正在展开…' : '展开一跳' }}
              </button>
              <RouterLink class="ghost-button" :to="entityLink(selectedNode.id)">查看详情</RouterLink>
              <RouterLink
                v-if="selectedNode.id !== center.id"
                class="ghost-button"
                :to="graphLink(selectedNode.id)"
              >以此为中心</RouterLink>
            </div>
          </template>

          <template v-else-if="selectedEdge">
            <div class="edge-triplet">
              <div class="triplet-endpoint">
                <RouterLink class="text-link triplet-link" :to="entityLink(selectedEdge.source_id)">
                  {{ nodeName(selectedEdge.source_id) }}
                </RouterLink>
                <span
                  v-if="edgeSourceNode"
                  class="kind-badge"
                  :data-kind="edgeSourceNode.type"
                >{{ label(typeNames, edgeSourceNode.type) }}</span>
              </div>

              <div class="triplet-connector" :style="{ '--rel-color': relationStyles[selectedEdge.relation]?.color ?? 'var(--qh-primary)' }">
                <svg width="24" height="8" aria-hidden="true">
                  <line
                    x1="0"
                    y1="4"
                    x2="24"
                    y2="4"
                    :stroke="relationStyles[selectedEdge.relation]?.color ?? 'var(--qh-primary)'"
                    stroke-width="2.4"
                    :stroke-dasharray="dashArray(selectedEdge.relation)"
                    stroke-linecap="round"
                  />
                </svg>
                <span>{{ label(relationNames, selectedEdge.relation) }} →</span>
              </div>

              <div class="triplet-endpoint">
                <RouterLink class="text-link triplet-link" :to="entityLink(selectedEdge.target_id)">
                  {{ nodeName(selectedEdge.target_id) }}
                </RouterLink>
                <span
                  v-if="edgeTargetNode"
                  class="kind-badge"
                  :data-kind="edgeTargetNode.type"
                >{{ label(typeNames, edgeTargetNode.type) }}</span>
              </div>
            </div>

            <dl v-if="Object.keys(selectedEdge.properties).length" class="kv-dl kv-dl--compact inspector-dl">
              <div v-for="(value, key) in selectedEdge.properties" :key="key">
                <dt>{{ edgePropertyNames[key] ?? key }}</dt>
                <dd>
                  <span
                    v-if="key === 'role'"
                    class="role-pill"
                    :data-role="String(value)"
                  >{{ formatEdgeProperty(String(key), value) }}</span>
                  <template v-else>{{ formatEdgeProperty(String(key), value) }}</template>
                </dd>
              </div>
            </dl>

            <p v-if="selectedEdge.quality_state === 'conflicting'" class="conflict block inspector-conflict">
              ⚠ 来源记载不一致：缺失字段在不同来源中取值不同，请核查证据。
            </p>

            <div class="inspector-evidence-section">
              <h3 class="graph-subhead">证据<span class="count">{{ selectedEdge.evidence_ids.length }}</span></h3>
              <ol v-if="selectedEdge.evidence_ids.length" class="graph-evidence">
                <li v-for="(id, i) in selectedEdge.evidence_ids" :key="id">
                  <RouterLink class="text-link ev-inline-link" :to="`/evidence/${encodeURIComponent(id)}`">证据 {{ i + 1 }}</RouterLink>
                </li>
              </ol>
              <p v-else class="muted">—</p>
            </div>
          </template>

          <p v-else class="muted inspector-empty">点击画布中的节点或关系边查看详情；也可展开下方关系列表使用键盘操作。</p>
        </aside>
      </div>

      <TwoHopPaths
        :busy="loading"
        v-if="center.type === 'herb'"
        :herb-id="center.id"
        :herb-label="center.label"
        @show="showPaths"
      />

      <details class="panel detail-section relation-drawer">
        <summary class="relation-drawer__summary">
          <span class="drawer-title">
            画布关系列表<span class="count">{{ number(rows.length) }}</span>
          </span>
          <span class="drawer-hint">展开表格（支持键盘操作）</span>
        </summary>

        <div class="relation-drawer__body">
          <p class="footnote graph-list-note">与画布内容同步，按加入先后排列。点击节点名称展开一跳，点击关系查看证据。</p>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">起点</th>
                  <th scope="col">关系</th>
                  <th scope="col">终点</th>
                  <th scope="col">证据</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in rows"
                  :key="row.edge.id"
                  :class="{ conflicting: row.edge.quality_state === 'conflicting', selected: selected?.id === row.edge.id }"
                >
                  <td>
                    <div class="cell-node">
                      <span
                        v-if="row.source"
                        class="cell-kind-dot"
                        :style="{ backgroundColor: typeStyles[row.source.type]?.color }"
                        aria-hidden="true"
                      ></span>
                      <button
                        type="button"
                        class="text-button node-button"
                        :aria-pressed="selected?.id === row.edge.source_id"
                        @click="expand(row.edge.source_id)"
                      >{{ row.source?.label }}</button>
                    </div>
                  </td>
                  <td>
                    <button
                      type="button"
                      class="text-button node-button relation-row-btn"
                      :aria-pressed="selected?.id === row.edge.id"
                      @click="selected = { kind: 'edge', id: row.edge.id }"
                    >
                      <span
                        class="legend-dot"
                        :style="{ background: relationStyles[row.edge.relation]?.color }"
                        aria-hidden="true"
                      ></span>{{ label(relationNames, row.edge.relation) }}<span v-if="row.edge.quality_state === 'conflicting'" class="conflict"> ⚠</span>
                    </button>
                  </td>
                  <td>
                    <div class="cell-node">
                      <span
                        v-if="row.target"
                        class="cell-kind-dot"
                        :style="{ backgroundColor: typeStyles[row.target.type]?.color }"
                        aria-hidden="true"
                      ></span>
                      <button
                        type="button"
                        class="text-button node-button"
                        :aria-pressed="selected?.id === row.edge.target_id"
                        @click="expand(row.edge.target_id)"
                      >{{ row.target?.label }}</button>
                    </div>
                  </td>
                  <td><EvidenceLinks :ids="row.edge.evidence_ids" /></td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </details>
    </template>
  </StateView>
</template>

<style scoped>
.path-overlay { scroll-margin-top:96px; display:flex; flex-wrap:wrap; gap:8px; align-items:center; justify-content:space-between; margin-bottom:14px; padding:10px 16px; background:var(--qh-surface-warm); border:1px solid var(--qh-amber-border); border-radius:10px; color:var(--qh-amber); }
/* Compact Header & Single-Row Filter Bar: Keeps 580px Canvas Fully Above 900px Fold (y < 240px) */
.graph-page-header,
.graph-title-placeholder {
  min-height: 56px;
  padding: var(--qh-space-3) 0;
  margin-bottom: var(--qh-space-3);
}

.graph-title-placeholder {
  font-size: var(--qh-text-xl);
}

.graph-header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-4);
  min-width: 0;
}

.graph-title-group {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-3);
  min-width: 0;
}

.graph-page-header h1 {
  font-size: var(--qh-text-xl);
  line-height: var(--qh-leading-tight);
}

.graph-kicker {
  font-size: var(--qh-text-sm);
  color: var(--qh-ink-muted);
}

/* Compact Toolbar: Relation Filters + Capacity Summary */
.graph-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-4);
  padding: var(--qh-space-2) var(--qh-space-4);
  margin-bottom: var(--qh-space-3);
  background-color: var(--qh-surface);
  border: 1px solid var(--qh-border);
  border-radius: var(--qh-radius-md);
  min-width: 0;
}

.filter-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.filter-label {
  font-size: var(--qh-text-xs);
  font-weight: 600;
  color: var(--qh-ink-muted);
  margin-right: 2px;
}

.relation-pill {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: var(--qh-radius-pill);
  border: 1px solid var(--qh-border);
  background-color: var(--qh-surface-raised);
  color: var(--qh-ink-secondary);
  font-size: var(--qh-text-xs);
  font-weight: 500;
  line-height: 1.35;
  cursor: pointer;
  user-select: none;
  touch-action: manipulation;
  transition: var(--qh-transition);
}

.relation-pill:hover:not(.is-disabled) {
  border-color: var(--rel-color, var(--qh-primary));
  color: var(--qh-ink);
}

.relation-pill.active {
  border-color: var(--rel-color, var(--qh-primary));
  background-color: var(--qh-primary-soft);
  color: var(--qh-ink);
  font-weight: 600;
}

.relation-pill:focus-within {
  outline: 2.5px solid var(--qh-focus-ring);
  outline-offset: 2px;
}

.relation-pill.is-disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.pill-swatch {
  flex-shrink: 0;
  display: block;
}

.pill-label {
  white-space: nowrap;
}

.pill-count {
  font-size: var(--qh-text-xs);
  font-variant-numeric: tabular-nums;
  color: var(--qh-ink-muted);
}

.relation-pill.active .pill-count {
  color: var(--qh-ink);
}

.reset-filter-btn {
  font-size: var(--qh-text-xs);
  margin-left: 2px;
}

.capacity-summary {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-3);
  font-size: var(--qh-text-xs);
  font-variant-numeric: tabular-nums;
  color: var(--qh-ink-muted);
  margin-left: auto;
}

.capacity-copy.is-warn,
.capacity-note.is-truncated,
.capacity-note.is-expanding {
  color: var(--qh-amber);
  font-weight: 500;
}

.banner-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--qh-space-2);
  flex-shrink: 0;
}

/* Main Graph Layout & Sole Elevated Stage */
.graph-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 320px;
  gap: var(--qh-space-5);
  align-items: start;
  margin-bottom: 28px;
}

.graph-stage {
  position: relative;
  background-color: var(--qh-surface);
  border: 1px solid var(--qh-border-strong);
  border-radius: var(--qh-radius-lg);
  box-shadow: var(--qh-shadow-md);
  overflow: hidden;
  min-width: 0;
}

.graph-stage:fullscreen,
.graph-stage.is-fullscreen {
  position: fixed;
  inset: 0;
  z-index: 80;
  border-radius: 0;
  border: 0;
  width: 100vw;
  height: 100dvh;
}

.graph-stage:fullscreen :deep(.graph-canvas),
.graph-stage.is-fullscreen :deep(.graph-canvas) {
  height: 100dvh;
}

/* Floating Translucent HUD Toolbar */
.stage-hud-bar {
  position: absolute;
  top: var(--qh-space-3);
  left: var(--qh-space-3);
  right: var(--qh-space-3);
  z-index: 12;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--qh-space-2);
  pointer-events: none;
}

.hud-cluster {
  pointer-events: auto;
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.hud-zoom-group {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 2px;
  padding: 2px;
  border-radius: var(--qh-radius-md);
  background-color: rgba(255, 254, 250, 0.88);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  border: 1px solid var(--qh-border-strong);
  box-shadow: var(--qh-shadow-sm);
}

.hud-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--qh-space-1);
  min-height: 28px;
  padding: 4px 10px;
  border-radius: var(--qh-radius-sm);
  border: 1px solid transparent;
  background-color: transparent;
  color: var(--qh-ink);
  font-size: var(--qh-text-xs);
  font-weight: 600;
  line-height: 1.25;
  touch-action: manipulation;
  transition: var(--qh-transition);
}

.hud-btn:hover:not(:disabled) {
  background-color: var(--qh-primary-soft);
  color: var(--qh-primary);
}

.hud-btn:active:not(:disabled) {
  background-color:var(--qh-primary-soft);
}

.hud-symbol {
  min-width: 28px;
  padding: 4px 6px;
  font-size: var(--qh-text-base);
  font-variant-numeric: tabular-nums;
}

.legend-toggle-btn,
.hud-clear {
  min-height: 32px;
  padding: 4px 12px;
  border-radius: var(--qh-radius-md);
  background-color: rgba(255, 254, 250, 0.88);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  border: 1px solid var(--qh-border-strong);
  box-shadow: var(--qh-shadow-sm);
}

.legend-toggle-btn.active {
  background-color: var(--qh-primary);
  border-color: var(--qh-primary);
  color: var(--qh-ink-on-primary);
}

.legend-toggle-btn.active:hover {
  background-color: var(--qh-primary-hover);
  color: var(--qh-ink-on-primary);
}

.hud-clear:hover:not(:disabled) {
  border-color: var(--qh-seal-border);
  background-color: var(--qh-seal-soft);
  color: var(--qh-seal);
}

/* Single Unified Stage Legend Popover */
.stage-legend-popover {
  position: absolute;
  top: 50px;
  left: var(--qh-space-3);
  z-index: 14;
  width: min(390px, calc(100% - 24px));
  max-height: calc(100% - 64px);
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 14px 16px;
  border-radius: var(--qh-radius-md);
  background-color: rgba(255, 254, 250, 0.96);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  border: 1px solid var(--qh-border-strong);
  box-shadow: var(--qh-shadow-float);
}

.legend-popover-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--qh-space-2);
  padding-bottom: var(--qh-space-2);
  border-bottom: 1px solid var(--qh-border-subtle);
}

.legend-popover-head h2 {
  font-size: var(--qh-text-base);
  margin: 0;
}

.legend-close-btn {
  background: none;
  border: 1px solid var(--qh-border);
  border-radius: var(--qh-radius-sm);
  padding: 2px 8px;
  font-size: var(--qh-text-xs);
  color: var(--qh-ink-secondary);
}

.legend-close-btn:hover {
  border-color: var(--qh-primary);
  color: var(--qh-primary);
}

.legend-group {
  margin-top: var(--qh-space-3);
}

.legend-group-title {
  margin: 0 0 6px;
  font-size: var(--qh-text-xs);
  font-weight: 600;
  color: var(--qh-ink-muted);
}

.compact-legend {
  margin: 0;
  gap: 6px 14px;
  font-size: var(--qh-text-xs);
}

.expanded-swatch {
  border: 2.5px solid var(--qh-warn-border);
  background-color: var(--qh-surface);
}

.legend-rule {
  padding-top: var(--qh-space-2);
  border-top: 1px solid var(--qh-border-subtle);
}

.mobile-selection-cue {
  display: none;
}

/* Subordinate Inspector Panel (.graph-side) */
.graph-side {
  position: sticky;
  top: 80px;
}

.inspector-header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--qh-space-2);
  padding-bottom: var(--qh-space-2);
  margin-bottom: var(--qh-space-3);
  border-bottom: 1px solid var(--qh-border-subtle);
}

.inspector-header h2 {
  margin: 0;
  font-size: var(--qh-text-base);
}

.inspector-state {
  font-size: var(--qh-text-xs);
  font-weight: 500;
  color: var(--qh-ink-muted);
}

.inspector-node-hero {
  margin-bottom: var(--qh-space-3);
}

.graph-node-title {
  font-family: var(--qh-font-serif);
  font-size: var(--qh-text-lg);
  font-weight: 700;
  line-height: 1.35;
  color: var(--qh-ink);
  margin: 0;
  overflow-wrap: anywhere;
}

.inspector-category {
  margin: var(--qh-space-1) 0 0;
  font-size: var(--qh-text-xs);
  color: var(--qh-ink-muted);
}

.inspector-notes {
  display: flex;
  flex-direction: column;
  gap: var(--qh-space-1);
  padding: var(--qh-space-3) 0;
  border-top: 1px solid var(--qh-border-subtle);
  border-bottom: 1px solid var(--qh-border-subtle);
}

.graph-note {
  margin: 0;
  font-size: var(--qh-text-sm);
  line-height: var(--qh-leading-normal);
  color: var(--qh-ink-secondary);
}

.usage-note {
  font-weight: 600;
  color: var(--qh-primary);
}

.graph-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--qh-space-2);
  margin-top: var(--qh-space-4);
}

.inspector-primary-btn {
  min-height: 36px;
  padding: 0 16px;
  font-size: var(--qh-text-sm);
}

/* Edge Triplet (Name First, Kind Badge After) */
.edge-triplet {
  display: flex;
  flex-direction: column;
  gap: var(--qh-space-2);
  padding-bottom: var(--qh-space-3);
  border-bottom: 1px solid var(--qh-border-subtle);
}

.triplet-endpoint {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
}

.triplet-link {
  font-family: var(--qh-font-serif);
  font-weight: 600;
  font-size: var(--qh-text-base);
}

.triplet-connector {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--qh-text-xs);
  font-weight: 600;
  color: var(--rel-color, var(--qh-primary));
}

.inspector-dl {
  margin-top: var(--qh-space-3);
}

.inspector-conflict {
  margin-top: var(--qh-space-3);
  padding: var(--qh-space-2) var(--qh-space-3);
  border-radius: var(--qh-radius-sm);
  background-color: var(--qh-warn-bg);
  border-left: 3px solid var(--qh-amber);
}

.inspector-evidence-section {
  margin-top: var(--qh-space-4);
  padding-top: var(--qh-space-3);
  border-top: 1px solid var(--qh-border-subtle);
}

.graph-subhead {
  font-size: var(--qh-text-sm);
  margin: 0 0 var(--qh-space-2);
}

.graph-evidence {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-3);
}

.ev-inline-link {
  font-size: var(--qh-text-sm);
  font-variant-numeric: tabular-nums;
}

.inspector-empty {
  line-height: var(--qh-leading-normal);
  margin: 0;
}

/* Collapsible Accessible Relation Table Drawer */
.relation-drawer {
  padding: 16px 24px;
}

.relation-drawer__summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-4);
  cursor: pointer;
  list-style: none;
}

.relation-drawer__summary::-webkit-details-marker {
  display: none;
}

.drawer-title {
  font-family: var(--qh-font-serif);
  font-size: var(--qh-text-lg);
  font-weight: 600;
  color: var(--qh-ink);
}

.drawer-hint {
  font-size: var(--qh-text-xs);
  font-weight: 500;
  color: var(--qh-primary);
}

.relation-drawer[open] .drawer-hint {
  display: none;
}

.relation-drawer__body {
  margin-top: var(--qh-space-3);
  padding-top: var(--qh-space-3);
  border-top: 1px solid var(--qh-border-subtle);
}

.graph-list-note {
  margin: 0 0 var(--qh-space-3);
}

.cell-node {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}

.cell-kind-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}

.relation-row-btn {
  white-space: nowrap;
}

@media (max-width: 960px) {
  .graph-layout {
    grid-template-columns: minmax(0, 1fr);
  }

  .graph-side {
    position: static;
  }

  .mobile-selection-cue {
    position: absolute;
    left: 10px;
    right: 10px;
    bottom: 10px;
    z-index: 12;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 7px 12px;
    border-radius: var(--qh-radius-md);
    background-color: rgba(255, 254, 250, 0.92);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    border: 1px solid var(--qh-border-strong);
    box-shadow: var(--qh-shadow-md);
    min-width: 0;
  }

  .cue-summary {
    display: flex;
    align-items: baseline;
    gap: 6px;
    min-width: 0;
    overflow: hidden;
  }

  .cue-title {
    font-size: var(--qh-text-sm);
    color: var(--qh-ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .cue-kind {
    font-size: var(--qh-text-xs);
    color: var(--qh-ink-muted);
    flex-shrink: 0;
  }

  .cue-jump-btn {
    flex-shrink: 0;
    background-color: var(--qh-surface-tint);
    border: 1px solid var(--qh-border-strong);
    border-radius: var(--qh-radius-pill);
    padding: 3px 10px;
    font-size: var(--qh-text-xs);
    font-weight: 600;
    color: var(--qh-primary);
    touch-action: manipulation;
  }
}

@media (max-width: 720px) {
  .graph-toolbar {
    padding: var(--qh-space-2) var(--qh-space-3);
  }

  .capacity-summary {
    margin-left: 0;
    width: 100%;
  }

  .stage-hud-bar {
    top: 8px;
    left: 8px;
    right: 8px;
    gap: 6px;
  }

  .hud-btn {
    padding: 4px 7px;
  }

  .legend-toggle-btn,
  .hud-clear {
    min-height: 30px;
    padding: 4px 9px;
  }

  .stage-legend-popover {
    top: 84px;
    left: 8px;
    width: calc(100% - 16px);
    max-height: calc(100% - 136px);
  }

  .relation-drawer {
    padding: 14px 16px;
  }
}
.graph-page-header {
  background:linear-gradient(90deg,#fffbef 12%,#fff8e5e8 36%,#fff8e536 73%),var(--painting) right 52% / cover;
  margin-top:16px; padding:16px 22px; border-radius:15px; border:1px solid #b78a5233;
}
.graph-header-row { width:100%; }
.graph-page-header h1 { font-size:clamp(22px,2.1vw,30px); overflow-wrap:anywhere; }
.graph-kicker { color:#375443; letter-spacing:.12em; }
.graph-page-header .ghost-button { background:#fffef6ec; }
.graph-toolbar { border-radius:14px; box-shadow:0 2px 6px #19391f06; }
.hud-zoom-group { border-radius:14px; background:#fffefaec; box-shadow:0 4px 14px #1f453115; }
.hud-btn { min-height:36px; border-radius:10px; font-size:13px; }
.hud-symbol { min-width:36px; font-size:19px; font-weight:500; color:#194d37; }
.scale-reading { min-width:43px; font-size:13px; text-align:center; font-variant-numeric:tabular-nums; color:var(--qh-ink-secondary); }
.graph-side { border-top:3px solid #417460; border-radius:15px; }
@media (max-width:680px) {
  .graph-page-header { padding:12px; }
  .graph-kicker { display:none; }
  .hud-btn { padding:4px 7px; }
  .hud-symbol { min-width:32px; }
  .graph-stage:not(.is-fullscreen) { display:flex; flex-direction:column; }
  .graph-stage:not(.is-fullscreen) .stage-hud-bar {
    position:static; order:-1; padding:7px; background:#f6f7f1; border-bottom:1px solid var(--qh-border);
  }
  .stage-hud-bar { gap:6px; top:6px; left:6px; right:6px; }
  .hud-cluster[role=toolbar] { display:contents; }
  .hud-zoom-group { pointer-events:auto; order:3; width:100%; justify-content:space-evenly; }
  .hud-clear { pointer-events:auto; }
  .hud-btn { min-height:38px; }
  .stage-legend-popover { top:58px; }
  .graph-stage:not(.is-fullscreen) :deep(.graph-canvas) { height:clamp(340px,48vh,445px); }
}
</style>
