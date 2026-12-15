<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { get, useLoader } from '../api/client'
import type { Direction, NeighborEdge, NeighborPage } from '../api/types'
import { formatCategory, formatEdgeProperty, formatPosition, label, number, roleNames, sectionTitle, typeNames } from '../labels'
import AttributeValue from './AttributeValue.vue'
import EvidenceLinks from './EvidenceLinks.vue'
import Pager from './Pager.vue'
import StateView from './StateView.vue'

const LIMIT = 20
const props = withDefaults(
  defineProps<{
    entityId: string
    relation: string
    direction: Direction
    count: number
    includeEnglish?: boolean
  }>(),
  { includeEnglish: false },
)
const route = useRoute()
const router = useRouter()
const pageKey = `page_${props.direction}_${props.relation}`
const offset = computed(() => {
  const page = Number(route.query[pageKey])
  const max = Math.min(10000 / LIMIT + 1, Math.ceil(props.count / LIMIT))
  return Number.isInteger(page) && page >= 1 && page <= max ? (page - 1) * LIMIT : 0
})
function changePage(value: number) {
  void router.replace({ query: { ...route.query, [pageKey]: value ? String(value / LIMIT + 1) : undefined } })
}
const { data, error, loading, load } = useLoader(signal => get<NeighborPage>(
  `/entities/${encodeURIComponent(props.entityId)}/relations`,
  { relation: props.relation, direction: props.direction, limit: LIMIT, offset: offset.value }, { signal }))
onMounted(load)
watch([offset, () => props.entityId], () => void load())

const title = computed(() => sectionTitle(props.relation, props.direction))
const variant = computed(() => {
  if (props.relation === 'CONTAINS') return props.direction === 'out' ? 'composition' : 'formulas'
  if (props.relation === 'HAS_HERBAL_PIECE') return 'pieces'
  if (props.relation === 'HAS_MEDICINAL_PROPERTY' && props.direction === 'out') return 'properties'
  return 'generic'
})

// Only render a per-row type badge when a generic table actually mixes multiple entity types (e.g. CITED_IN incoming).
const hasMixedTypes = computed(() => {
  if (props.relation === 'CITED_IN' && props.direction === 'in') return true
  const types = new Set((data.value?.items ?? []).map(item => item.neighbor.type))
  return types.size > 1
})

// Keys rendered as columns or footnotes; anything else goes to the row's collapsed "边属性".
const SHOWN = new Set(['dosage_raw', 'position', 'role', 'position_source', 'missing_claim_fields', 'conflicts', 'Dosage_ratio', 'corrections'])
const extras = (edge: NeighborEdge) =>
  Object.fromEntries(Object.entries(edge.properties).filter(([k, v]) => !SHOWN.has(k) && v != null && v !== ''))
const hasExtras = (edge: NeighborEdge) => Object.keys(extras(edge)).length > 0
const conflicting = (edge: NeighborEdge) => edge.quality_state === 'conflicting'
// Curated key corrections (datasets/curated/corrections.json): one reason per edge, repeated per corrected source claim.
const correction = (edge: NeighborEdge) =>
  ((edge.properties.corrections ?? []) as { reason_zh: string }[])[0]?.reason_zh ?? null
const conflictValues = (edge: NeighborEdge) =>
  Object.entries((edge.properties.conflicts ?? {}) as Record<string, unknown[]>).map(([k, values]) => `${k}：${values.join(' / ')}`)

// A null claim on a conflicting edge means the sources disagree (spec §5.6), not that the value is missing.
function claim(edge: NeighborEdge, key: string) {
  const value = edge.properties[key]
  if (value != null && value !== '') {
    return { text: formatEdgeProperty(key, value), conflict: false, missing: false }
  }
  return conflicting(edge)
    ? { text: '⚠ 来源记载不一致', conflict: true, missing: false }
    : { text: '—', conflict: false, missing: true }
}

function roleCode(edge: NeighborEdge): string | null {
  const raw = edge.properties.role
  if (raw == null || raw === '') return null
  const key = String(raw).trim().toLowerCase()
  return key in roleNames ? key : 'other'
}

const fallbackPosition = (edge: NeighborEdge) => edge.properties.position_source === 'target_id_order'
const position = (edge: NeighborEdge) => formatPosition(edge.properties.position, edge.properties.position_source)
const anyConflict = computed(() => data.value?.items.some(i => conflicting(i.edge)) ?? false)
const anyFallback = computed(() => data.value?.items.some(i => fallbackPosition(i.edge)) ?? false)
const anyCorrection = computed(() => data.value?.items.some(i => correction(i.edge)) ?? false)
const entityLink = (id: string) => `/entity/${encodeURIComponent(id)}`
</script>

<template>
  <section class="relation-section" :aria-labelledby="`rel-${relation}-${direction}`">
    <h3 :id="`rel-${relation}-${direction}`" class="rel-heading">
      <span class="rel-title-text">{{ title }}</span>
      <span class="count">{{ number(count) }}</span>
    </h3>
    <StateView :loading="loading" :error="error" :empty="data?.items.length === 0" empty-text="该分区暂无记录。" @retry="load">
      <div v-if="data" class="table-wrap rel-table-frame">
        <table class="rel-table">
          <thead>
            <tr v-if="variant === 'composition'">
              <th scope="col" class="numeric col-pos">位置</th>
              <th scope="col">药名</th>
              <th scope="col">剂量原文</th>
              <th scope="col">君臣佐使</th>
              <th scope="col" class="col-ev">证据</th>
            </tr>
            <tr v-else-if="variant === 'formulas'">
              <th scope="col">方剂</th>
              <th scope="col">分类</th>
              <th scope="col">剂量原文</th>
              <th scope="col">该方中的角色</th>
              <th scope="col" class="col-ev">证据</th>
            </tr>
            <tr v-else-if="variant === 'pieces'">
              <th scope="col">名称</th>
              <th scope="col">剂量比例原文</th>
              <th scope="col" class="col-ev">证据</th>
            </tr>
            <tr v-else-if="variant === 'properties'">
              <th scope="col">类别</th>
              <th scope="col">药性</th>
              <th scope="col" class="col-ev">证据</th>
            </tr>
            <tr v-else>
              <th scope="col">名称</th>
              <th v-if="hasMixedTypes" scope="col">类型</th>
              <th scope="col">分类</th>
              <th scope="col" class="col-ev">证据</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="{ edge, neighbor } in data.items" :key="edge.id" :class="{ conflicting: conflicting(edge) }">
              <td v-if="variant === 'composition'" class="numeric pos-cell">{{ position(edge) }}</td>
              <td v-if="variant === 'properties'" class="cat-cell">{{ formatCategory(neighbor.category) || '—' }}</td>
              <td class="entity-cell">
                <div class="target-main">
                  <RouterLink class="text-link target-link" :to="entityLink(neighbor.id)">{{ neighbor.label }}</RouterLink>
                  <span v-if="variant === 'generic' && conflicting(edge)" class="conflict conflict-inline">⚠ 来源记载不一致</span>
                </div>
                <small v-for="line in conflictValues(edge)" :key="line" class="conflict block">⚠ {{ line }}</small>
                <small v-if="correction(edge)" class="corrected block">已更正：{{ correction(edge) }}</small>
                <details v-if="hasExtras(edge)" class="edge-extras">
                  <summary>边属性</summary>
                  <div class="edge-extras-body"><AttributeValue :value="extras(edge)" :include-english="includeEnglish" /></div>
                </details>
              </td>
              <template v-if="variant === 'composition' || variant === 'formulas'">
                <td v-if="variant === 'formulas'" class="cat-cell">{{ formatCategory(neighbor.category) || '—' }}</td>
                <td :class="{ conflict: claim(edge, 'dosage_raw').conflict }">
                  <span v-if="claim(edge, 'dosage_raw').conflict" class="conflict-inline">{{ claim(edge, 'dosage_raw').text }}</span>
                  <span v-else-if="claim(edge, 'dosage_raw').missing" class="muted">—</span>
                  <span v-else class="dosage-raw">{{ claim(edge, 'dosage_raw').text }}</span>
                </td>
                <td :class="{ conflict: claim(edge, 'role').conflict }">
                  <span
                    v-if="roleCode(edge)"
                    class="role-pill"
                    :data-role="roleCode(edge) !== 'other' ? roleCode(edge)! : undefined"
                  >{{ claim(edge, 'role').text }}</span>
                  <span v-else-if="claim(edge, 'role').conflict" class="conflict-inline">{{ claim(edge, 'role').text }}</span>
                  <span v-else class="muted">—</span>
                </td>
              </template>
              <td v-else-if="variant === 'pieces'">
                <span v-if="claim(edge, 'Dosage_ratio').conflict" class="conflict-inline">{{ claim(edge, 'Dosage_ratio').text }}</span>
                <span v-else-if="claim(edge, 'Dosage_ratio').missing" class="muted">—</span>
                <span v-else class="dosage-raw">{{ claim(edge, 'Dosage_ratio').text }}</span>
              </td>
              <template v-else-if="variant === 'generic'">
                <td v-if="hasMixedTypes">
                  <span class="kind-badge" :data-kind="neighbor.type">{{ label(typeNames, neighbor.type) }}</span>
                </td>
                <td class="cat-cell">{{ formatCategory(neighbor.category) || '—' }}</td>
              </template>
              <td class="ev-cell"><EvidenceLinks :ids="edge.evidence_ids" /></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="anyConflict || anyFallback || anyCorrection" class="rel-footnotes">
        <p v-if="anyConflict" class="footnote">⚠ 各来源对该项记载不同，未作取舍，可打开证据查看各来源原值。</p>
        <p v-if="anyFallback" class="footnote">位置为“—”的药物，排列顺序由系统补充，非来源记载。</p>
        <p v-if="anyCorrection" class="footnote">标有“已更正”的行，来源原始值和更正依据的原文都可在该行证据中查看。</p>
      </div>
      <Pager v-if="data" :total="data.total" :limit="LIMIT" :offset="offset" :disabled="loading" @change="changePage" />
    </StateView>
  </section>
</template>

<style scoped>
.relation-section {
  min-width: 0;
}

.relation-section + .relation-section {
  margin-top: var(--qh-space-5);
  padding-top: var(--qh-space-5);
  border-top: 1px solid var(--qh-border-subtle);
}

.rel-heading {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: var(--qh-space-3);
  scroll-margin-top: 84px;
}

.rel-heading .count {
  margin-left: 2px;
}

.rel-table-frame {
  border: 1px solid var(--qh-border);
  border-radius: var(--qh-radius-md);
  background-color: var(--qh-surface-raised);
  -webkit-overflow-scrolling: touch;
}

.rel-table th,
.rel-table td {
  padding: 10px 14px;
}

.rel-table tbody tr:last-child td {
  border-bottom: 0;
}

.col-pos {
  width: 60px;
  white-space: nowrap;
}

.col-ev {
  white-space: nowrap;
}

.pos-cell {
  font-family: var(--qh-font-mono);
  font-size: var(--qh-text-sm);
  color: var(--qh-ink-muted);
}

.entity-cell {
  min-width: 140px;
}

.target-main {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px var(--qh-space-2);
}

.target-link {
  font-weight: 600;
  color: var(--qh-ink);
  border-bottom-color: rgba(27, 36, 32, 0.22);
}

.target-link:hover {
  color: var(--qh-primary);
  border-bottom-color: var(--qh-primary);
}

.cat-cell {
  color: var(--qh-ink-secondary);
  font-size: var(--qh-text-sm);
}

.dosage-raw {
  font-variant-numeric: tabular-nums;
  font-weight: 500;
  color: var(--qh-ink);
}

.conflict-inline {
  font-size: var(--qh-text-xs);
  font-weight: 600;
  white-space: nowrap;
}

.edge-extras-body {
  margin-top: 6px;
  padding: var(--qh-space-2) var(--qh-space-3);
  background-color: var(--qh-bg-subtle);
  border-radius: var(--qh-radius-sm);
}

.ev-cell {
  vertical-align: top;
}

.rel-footnotes {
  margin-top: var(--qh-space-3);
}

.rel-footnotes .footnote {
  margin: 0;
}

.rel-footnotes .footnote + .footnote {
  margin-top: var(--qh-space-1);
}

@media (max-width: 720px) {
  .rel-table th,
  .rel-table td {
    padding: 9px 10px;
  }

  .entity-cell {
    min-width: 120px;
  }
}
</style>
