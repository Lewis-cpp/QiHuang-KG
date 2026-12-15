<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { get, useLoader } from '../api/client'
import type { RelationPage } from '../api/types'
import { label, number, roleNames, typeNames } from '../labels'
import Pager from './Pager.vue'
import StateView from './StateView.vue'

// spec §6.3: the two-hop template is answered by Neo4j; the wording stays the fixed note from the API.
const LIMIT = 20
const props = defineProps<{ herbId: string; herbLabel?: string; busy: boolean }>()
const emit = defineEmits<{ show: [page: RelationPage] }>()
const offset = ref(0)
const grouped = ref(false)
const groups = computed(() => {
  const map = new Map<string, string[]>()
  for (const { node_ids: ids } of data.value?.paths ?? []) {
    const list = map.get(ids[2]) ?? []
    list.push(ids[1])
    map.set(ids[2], list)
  }
  return [...map.entries()]
})
const { data, error, loading, load } = useLoader(signal =>
  get<RelationPage>(
    '/graph/paths',
    { template: 'herb_patterns_via_formula', entity_id: props.herbId, limit: LIMIT, offset: offset.value },
    { signal },
  ))
onMounted(load)
watch(offset, load)
watch(() => props.herbId, () => {
  if (offset.value !== 0) offset.value = 0
  else void load()
})

const entityLink = (id: string) => `/entity/${encodeURIComponent(id)}`
const sourceHerbName = computed(() =>
  props.herbLabel || data.value?.nodes[props.herbId]?.label || '当前中药',
)

function edgeRole(page: RelationPage, edgeId: string | undefined): string | null {
  if (!edgeId) return null
  const role = page.edges[edgeId]?.properties?.role
  return typeof role === 'string' && role ? role : null
}
</script>

<template>
  <section class="panel detail-section two-hop-panel" aria-labelledby="paths-heading">
    <div class="section-heading">
      <h2 id="paths-heading">
        经方剂关联的证候 <span v-if="data" class="path-count">{{ number(data.total) }} 条路径，涉及 {{ number(data.pattern_count ?? 0) }} 个证候</span>
      </h2>
      <button
        v-if="data && data.paths.length"
        type="button"
        class="ghost-button"
        :disabled="busy || loading"
        @click="emit('show', data)"
      >
        在图中显示本页 {{ data.paths.length }} 条路径
      </button>
    </div>

    <StateView
      :loading="loading"
      :error="error"
      :empty="data?.total === 0"
      empty-text="来源数据中没有经方剂关联到证候的路径。"
      @retry="load"
    >
      <template v-if="data">
        <p class="note-lead paths-lead">
          起点中药：<strong>{{ sourceHerbName }}</strong>（中药 → 方剂 → 证候）。{{ data.note }}；这里仅列出数据中的关联，不表示该药治疗该证候。
        </p>

        <button type="button" class="text-button" :aria-pressed="grouped" @click="grouped = !grouped">{{ grouped ? '逐条显示路径' : '本页按证候归组' }}</button>
        <dl v-if="grouped" class="by-pattern">
          <div v-for="[pattern, formulas] in groups" :key="pattern">
            <dt><RouterLink class="text-link" :to="entityLink(pattern)">{{ data.nodes[pattern].label }}</RouterLink></dt>
            <dd><RouterLink v-for="formula in formulas" :key="formula" class="chip" :to="entityLink(formula)">{{ data.nodes[formula].label }}</RouterLink></dd>
          </div>
        </dl>
        <ol v-else class="path-rows" :start="data.offset + 1">
          <li v-for="(path, idx) in data.paths" :key="path.edge_ids.join()" class="path-row">
            <span class="path-index" aria-hidden="true">{{ data.offset + idx + 1 }}</span>

            <div class="path-chain">
              <span class="sr-only">{{ sourceHerbName }}</span>

              <span
                v-for="(id, hopIdx) in path.node_ids.slice(1)"
                :key="`${id}-${hopIdx}`"
                class="path-hop"
              >
                <span class="path-connector" aria-hidden="true">
                  <template v-if="hopIdx === 0">
                    <span class="path-verb">收录于</span>
                    <span
                      v-if="edgeRole(data, path.edge_ids[0])"
                      class="role-pill path-role"
                      :data-role="edgeRole(data, path.edge_ids[0])!"
                    >{{ label(roleNames, edgeRole(data, path.edge_ids[0])) }}</span>
                    <span class="path-arrow">→</span>
                  </template>
                  <template v-else>
                    <span class="path-arrow">→</span>
                    <span class="path-verb">关联证候</span>
                    <span class="path-arrow">→</span>
                  </template>
                </span>
                <span class="sr-only">{{ hopIdx === 0 ? '被以下方剂包含：' : '该方剂关联证候：' }}</span>

                <span class="path-stop">
                  <RouterLink class="text-link path-entity-link" :to="entityLink(id)">
                    {{ data.nodes[id]?.label ?? id }}
                  </RouterLink>
                  <span
                    v-if="data.nodes[id]?.type"
                    class="kind-badge"
                    :data-kind="data.nodes[id].type"
                  >{{ label(typeNames, data.nodes[id].type) }}</span>
                </span>
              </span>
            </div>
          </li>
        </ol>

        <Pager
          :total="data.total"
          :limit="data.limit"
          :offset="data.offset"
          :disabled="loading"
          @change="offset = $event"
        />
      </template>
    </StateView>
  </section>
</template>

<style scoped>
.path-count { font: 500 14px var(--qh-font-sans); color:var(--qh-ink-muted); }
.by-pattern div, .by-pattern dd { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin:0; }
.by-pattern div { padding:14px 0; border-top:1px solid var(--qh-border); }
.by-pattern dt { min-width:140px; font-weight:600; }
.paths-lead {
  margin-bottom: var(--qh-space-4);
}

.paths-lead strong {
  font-family: var(--qh-font-serif);
  color: var(--qh-ink);
}

.path-rows {
  list-style: none;
  padding: 0;
  margin: 0;
  border-top: 1px solid var(--qh-border);
}

.path-row {
  display: flex;
  align-items: baseline;
  gap: var(--qh-space-3);
  padding: 10px 0;
  border-bottom: 1px solid var(--qh-border-subtle);
  min-width: 0;
}

.path-index {
  min-width: 26px;
  font-size: var(--qh-text-xs);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  color: var(--qh-ink-muted);
  text-align: right;
  flex-shrink: 0;
}

.path-chain {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-4);
  min-width: 0;
  flex: 1;
}

.path-hop {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px var(--qh-space-2);
  min-width: 0;
}

.path-connector {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--qh-text-xs);
  color: var(--qh-ink-muted);
  white-space: nowrap;
}

.path-role {
  padding: 1px 6px;
}

.path-arrow {
  color: var(--qh-primary);
  font-weight: 600;
}

.path-stop {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
}

.path-entity-link {
  font-family: var(--qh-font-serif);
  font-size: var(--qh-text-base);
  font-weight: 600;
  color: var(--qh-ink);
  border-bottom-color: rgba(27, 36, 32, 0.22);
}

.path-entity-link:hover {
  color: var(--qh-primary);
  border-bottom-color: var(--qh-primary);
}

@media (max-width: 720px) {
  .path-row {
    gap: var(--qh-space-2);
  }

  .path-index {
    min-width: 20px;
  }

  .path-chain {
    gap: var(--qh-space-1) var(--qh-space-3);
  }
}
</style>
