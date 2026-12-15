<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import EvidenceLinks from './EvidenceLinks.vue'
import { get, post, useHealth, useLoader } from '../api/client'
import type { AIExplanation, ExplainMaterial, ExplainSentence } from '../api/types'

const materialKindNames: Record<string, string> = {
  attributes: '方剂属性',
  composition: '配伍组成',
  pattern: '关联证候',
  source: '古籍出处',
}

// Requested only by an explicit click: every generation is a billed model call.
const props = defineProps<{ entityId: string }>()
const panelEl = ref<HTMLElement | null>(null)
const materialsOnly = ref(false)
const { data, error, loading, load } = useLoader(signal => materialsOnly.value
  ? get<AIExplanation>(`/entities/${encodeURIComponent(props.entityId)}/explanation-materials`, {}, { signal })
  :
  post<AIExplanation>('/ai/explain', { entity_id: props.entityId }, { signal }))
const health = useHealth()
onMounted(() => void health.load())

const requested = ref(false)
function showMaterials() {
  if (loading.value) return
  if (data.value?.status === 'ok') {
    // Successful explanations already carry the verified materials.
    opened.value = null
    materialsOnly.value = !materialsOnly.value
  } else if (!data.value) {
    generate(true)
  }
}
function generate(offline = false) {
  if (loading.value || (!offline && !health.modelReady.value)) return
  materialsOnly.value = offline
  opened.value = null
  requested.value = !offline
  void load()
}

const materialFor = (sentence: ExplainSentence, index: number): ExplainMaterial | undefined =>
  data.value?.materials.find(m => m.ref === sentence.refs[index])

const evidenceFor = (sentence: ExplainSentence, index: number): string[] =>
  materialFor(sentence, index)?.evidence_ids ?? []

// One open multi-evidence popover at a time; single-evidence refs navigate directly.
const opened = ref<{ sec: number; sent: number; refIdx: number } | null>(null)

const isOpened = (sec: number, sent: number, refIdx: number) =>
  opened.value?.sec === sec && opened.value?.sent === sent && opened.value?.refIdx === refIdx

function toggle(sec: number, sent: number, refIdx: number) {
  if (isOpened(sec, sent, refIdx)) {
    opened.value = null
  } else {
    opened.value = { sec, sent, refIdx }
  }
}

function sentencePopover(sec: number, sent: number, sentence: ExplainSentence) {
  if (!opened.value || opened.value.sec !== sec || opened.value.sent !== sent) return null
  const r = opened.value.refIdx
  const mat = materialFor(sentence, r)
  const ids = mat?.evidence_ids ?? []
  if (ids.length <= 1) return null
  return { r, mat, ids }
}

function handleDocumentPointer(event: MouseEvent) {
  if (!opened.value || !panelEl.value) return
  const target = event.target as Node | null
  if (target && !panelEl.value.contains(target)) {
    opened.value = null
  }
}

function handleKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && opened.value) {
    opened.value = null
  }
}

watch(opened, val => {
  if (val) {
    document.addEventListener('mousedown', handleDocumentPointer)
    document.addEventListener('keydown', handleKeydown)
  } else {
    document.removeEventListener('mousedown', handleDocumentPointer)
    document.removeEventListener('keydown', handleKeydown)
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('mousedown', handleDocumentPointer)
  document.removeEventListener('keydown', handleKeydown)
})
</script>

<template>
  <section ref="panelEl" class="panel detail-section explain-panel" aria-labelledby="ai-explain-heading">
    <div class="explain-header">
      <div class="explain-title-group">
        <h2 id="ai-explain-heading">AI 循证释义</h2>
        <p class="explain-subtitle">
          生成时会将本页资料发给模型，最多尝试两次，按量计费。直接查阅材料免费。
        </p>
      </div>

      <button
        type="button"
        class="ghost-button generate-btn"
        :disabled="loading || !health.modelReady.value"
        @click="generate()"
      >
        {{ loading && !materialsOnly ? '生成中…' : requested ? '重新生成' : '生成释义' }}
      </button>
    </div>

    <p v-if="!health.modelReady.value" class="notice-text model-warn" role="status">
      模型尚未就绪，仍可查阅原始材料及对应证据。
    </p>

    <button class="text-button" type="button" :disabled="loading || data?.status === 'explanation_unavailable'" @click="showMaterials">
      {{ data?.status === 'ok' && materialsOnly ? '返回已生成释义' : data?.status === 'explanation_unavailable' ? '已显示原始材料' : '查看原始材料' }}
    </button>
    <span v-if="health.modelReady.value" class="provider">{{ health.modelService.value?.model }} · {{ requested ? '逐句校验引用' : '按需生成' }}</span>
    <p v-if="loading && materialsOnly" class="muted" role="status">正在读取原始材料…</p>
    <div v-if="loading && !materialsOnly" class="skeleton-stage" role="status" aria-live="polite" aria-busy="true">
      <p class="skeleton-note">
        <span class="loading-dot" aria-hidden="true"></span>
        <span>正在核对剂量与证据引用（约需 15–20 秒）…</span>
      </p>
      <div class="skeleton-sheet" aria-hidden="true">
        <div class="sk-heading"></div>
        <div class="sk-line sk-w92"></div>
        <div class="sk-line sk-w84"></div>
        <div class="sk-heading sk-mt"></div>
        <div class="sk-line sk-w88"></div>
        <div class="sk-line sk-w68"></div>
      </div>
    </div>

    <div v-if="error && error.status !== 409 && !loading" class="error" role="alert">
      <p>{{ error.message }}</p>
      <button type="button" class="ghost-button" @click="generate(materialsOnly)">重试</button>
    </div>

    <template v-if="data && !loading">
      <div v-if="materialsOnly || data.status === 'explanation_unavailable'">
        <p v-if="data.attempts && data.status === 'explanation_unavailable'" class="error" role="alert">
        未能生成通过校验的解释{{ data.failure?.length ? '：' : '。' }}
        <template v-if="data.failure?.length">{{ data.failure.join('；') }}</template>
      </p>
      <ol class="originals">
        <li v-for="material in data.materials" :key="material.ref">
          <strong>{{ material.ref }} · {{ materialKindNames[material.kind] }}</strong>
          <p>{{ material.text }}</p>
          <EvidenceLinks :ids="material.evidence_ids" />
        </li>
      </ol>
      </div>

      <template v-else>
        <div class="explain-content">
          <section v-for="(section, secIdx) in data.sections" :key="section.heading" class="explain-block">
            <h3 class="section-rubric">{{ section.heading }}</h3>
            <div
              v-for="(sentence, s) in section.sentences"
              :key="s"
              :class="['sentence-row', { 'has-open-popover': Boolean(sentencePopover(secIdx, s, sentence)) }]"
            >
              <p class="explain-line">
                <span>{{ sentence.text }}</span>
                <template v-for="(ref, r) in sentence.refs" :key="ref">
                  <RouterLink
                    v-if="evidenceFor(sentence, r).length === 1"
                    class="ref-badge"
                    :title="`查看引用 [${r + 1}] 的原始证据`"
                    :to="`/evidence/${encodeURIComponent(evidenceFor(sentence, r)[0])}`"
                  >[{{ r + 1 }}]</RouterLink>
                  <button
                    v-else
                    type="button"
                    :class="['ref-badge', 'ref-badge-multi', { 'is-open': isOpened(secIdx, s, r) }]"
                    :aria-expanded="isOpened(secIdx, s, r)"
                    :aria-controls="`cite-tray-${secIdx}-${s}`"
                    :aria-label="`引用 ${r + 1}，包含 ${evidenceFor(sentence, r).length} 条证据`"
                    @click="toggle(secIdx, s, r)"
                  >[{{ r + 1 }}]</button>
                </template>
              </p>

              <div
                v-if="sentencePopover(secIdx, s, sentence)"
                :id="`cite-tray-${secIdx}-${s}`"
                class="ref-popover"
                role="region"
                :aria-label="`引用 [${(sentencePopover(secIdx, s, sentence)?.r ?? 0) + 1}] 溯源证据`"
              >
                <div class="popover-head">
                  <div class="popover-meta">
                    <span class="popover-ref-num">[{{ (sentencePopover(secIdx, s, sentence)?.r ?? 0) + 1 }}]</span>
                    <span v-if="sentencePopover(secIdx, s, sentence)?.mat" class="popover-kind">
                      {{ materialKindNames[sentencePopover(secIdx, s, sentence)!.mat!.kind] || '证据材料' }}
                    </span>
                    <span class="popover-count">
                      {{ sentencePopover(secIdx, s, sentence)?.ids.length }} 条证据
                    </span>
                  </div>
                  <button
                    type="button"
                    class="popover-close"
                    aria-label="关闭引用详情"
                    @click="opened = null"
                  >×</button>
                </div>

                <p v-if="sentencePopover(secIdx, s, sentence)?.mat?.text" class="popover-excerpt">
                  {{ sentencePopover(secIdx, s, sentence)!.mat!.text }}
                </p>

                <div class="popover-links">
                  <RouterLink
                    v-for="(id, idx) in sentencePopover(secIdx, s, sentence)?.ids ?? []"
                    :key="id"
                    class="text-link evidence-link"
                    :to="`/evidence/${encodeURIComponent(id)}`"
                  >
                    证据 {{ idx + 1 }}
                  </RouterLink>
                </div>
              </div>
            </div>
          </section>

          <section v-if="data.insufficient.length" class="insufficient-box">
            <h3>资料未覆盖的方面</h3>
            <ul>
              <li v-for="note in data.insufficient" :key="note">{{ note }}</li>
            </ul>
          </section>
        </div>
      </template>

      <div v-if="data.attempts" class="explain-footer">
        <p class="explain-disclaimer">内容依据本页所列资料生成，仅供学习参考，不构成用药建议。</p>
        <span v-if="data.materials?.length" class="material-stat">
          依据 {{ data.materials.length }} 项本页材料
        </span>
      </div>
    </template>
  </section>
</template>

<style scoped>
@media (prefers-reduced-motion:no-preference) {
  .originals,.explain-content,.ref-popover { animation:surface-in 200ms var(--qh-ease-out); }
  @keyframes surface-in { from { opacity:.2; transform:translateY(5px); } }
}
.provider { color:var(--qh-ink-muted); margin-left:14px; font-size:12px; }
.explain-panel { background:linear-gradient(115deg,#edf4eb,#fffefa 75%); }
.explain-header .generate-btn { background:var(--qh-primary); color:var(--qh-surface); border:0; }
.explain-header .generate-btn:hover { background:var(--qh-primary-hover); }

.originals { padding: 0; list-style: none; }
.originals li { padding: 14px 0; border-top: 1px solid var(--qh-border); overflow-wrap: anywhere; }
.originals strong { color: var(--qh-primary); }
.originals p { margin: 6px 0; }
.explain-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--qh-space-3) var(--qh-space-5);
}

.explain-title-group {
  min-width: 0;
  flex: 1 1 240px;
}

.explain-subtitle {
  margin: var(--qh-space-1) 0 0;
  font-size: var(--qh-text-sm);
  color: var(--qh-ink-muted);
  line-height: var(--qh-leading-normal);
}

.generate-btn {
  flex-shrink: 0;
}

.model-warn {
  margin: var(--qh-space-3) 0 0;
}

.skeleton-stage {
  margin-top: var(--qh-space-4);
  padding-top: var(--qh-space-4);
  border-top: 1px solid var(--qh-border-subtle);
}

.skeleton-note {
  display: inline-flex;
  align-items: center;
  gap: var(--qh-space-2);
  margin: 0 0 var(--qh-space-3);
  font-size: var(--qh-text-sm);
  color: var(--qh-ink-secondary);
}

.loading-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background-color: var(--qh-primary);
  flex-shrink: 0;
  animation: qh-pulse 1.4s ease-in-out infinite;
}

.skeleton-sheet {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.sk-heading,
.sk-line {
  position: relative;
  overflow: hidden;
  border-radius: var(--qh-radius-sm);
  background-color: var(--qh-bg-subtle);
}

.sk-heading {
  width: 120px;
  height: 15px;
}

.sk-heading.sk-mt {
  margin-top: 6px;
  width: 104px;
}

.sk-line {
  height: 13px;
}

.sk-w92 { width: 92%; }
.sk-w88 { width: 88%; }
.sk-w84 { width: 84%; }
.sk-w68 { width: 68%; }

.sk-heading::after,
.sk-line::after {
  content: "";
  position: absolute;
  inset: 0;
  background: linear-gradient(
    90deg,
    transparent 0%,
    rgba(255, 254, 250, 0.72) 50%,
    transparent 100%
  );
  transform: translateX(-100%);
  animation: qh-shimmer 1.8s var(--qh-ease-out) infinite;
}

@keyframes qh-shimmer {
  100% {
    transform: translateX(100%);
  }
}

@keyframes qh-pulse {
  0%, 100% {
    opacity: 0.4;
  }
  50% {
    opacity: 1;
  }
}

.explain-content {
  margin-top: var(--qh-space-4);
  padding-top: var(--qh-space-4);
  border-top: 1px solid var(--qh-border-subtle);
}

.explain-block + .explain-block {
  margin-top: var(--qh-space-4);
  padding-top: var(--qh-space-4);
  border-top: 1px solid var(--qh-border-subtle);
}

.section-rubric {
  margin: 0 0 var(--qh-space-2);
  font-family: var(--qh-font-serif);
  font-size: var(--qh-text-base);
  font-weight: 600;
  color: var(--qh-primary);
}

.sentence-row {
  position: relative;
}

.sentence-row.has-open-popover {
  z-index: 25;
}

.explain-line {
  margin: 6px 0;
  line-height: var(--qh-leading-relaxed);
  color: var(--qh-ink);
}

.ref-badge-multi.is-open {
  border-color: var(--qh-primary);
  background-color: var(--qh-primary);
  color: var(--qh-ink-on-primary);
}

.ref-popover {
  position: absolute;
  top: calc(100% + 4px);
  right: 0;
  z-index: 30;
  width: min(380px, 100%);
  max-width: 100%;
  padding: var(--qh-space-3) var(--qh-space-4);
  border-radius: var(--qh-radius-md);
  background-color: var(--qh-surface-raised);
  border: 1px solid var(--qh-border-strong);
  box-shadow: var(--qh-shadow-float);
}

.popover-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--qh-space-2);
  margin-bottom: var(--qh-space-2);
}

.popover-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.popover-ref-num {
  font-family: var(--qh-font-mono);
  font-size: var(--qh-text-xs);
  font-weight: 600;
  color: var(--qh-primary);
}

.popover-kind {
  font-size: var(--qh-text-xs);
  font-weight: 500;
  color: var(--qh-ink-secondary);
}

.popover-count {
  font-size: var(--qh-text-xs);
  font-variant-numeric: tabular-nums;
  color: var(--qh-ink-muted);
}

.popover-close {
  display: inline-grid;
  place-items: center;
  width: 24px;
  height: 24px;
  border: 0;
  border-radius: 50%;
  background-color: var(--qh-bg-subtle);
  color: var(--qh-ink-secondary);
  font-size: var(--qh-text-base);
  line-height: 1;
  flex-shrink: 0;
}

.popover-close:hover {
  background-color: var(--qh-primary-soft);
  color: var(--qh-primary);
}

.popover-excerpt {
  margin: 0 0 var(--qh-space-2);
  padding: 6px 10px;
  border-left: 2px solid var(--qh-border-strong);
  font-family: var(--qh-font-serif);
  font-size: var(--qh-text-xs);
  line-height: var(--qh-leading-normal);
  color: var(--qh-ink-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.popover-links {
  display: flex;
  flex-wrap: wrap;
  gap: var(--qh-space-3);
}

.evidence-link {
  font-size: var(--qh-text-xs);
}

.insufficient-box {
  margin-top: var(--qh-space-4);
  padding-top: var(--qh-space-3);
  border-top: 1px solid var(--qh-border-subtle);
}

.insufficient-box h3 {
  margin: 0 0 6px;
  font-size: var(--qh-text-sm);
  color: var(--qh-amber);
}

.insufficient-box ul {
  margin: 0;
  padding-left: 18px;
  font-size: var(--qh-text-sm);
  color: var(--qh-ink-secondary);
}

.explain-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px var(--qh-space-4);
  margin-top: var(--qh-space-4);
  padding-top: var(--qh-space-3);
  border-top: 1px solid var(--qh-border-subtle);
}

.explain-disclaimer {
  margin: 0;
  font-size: var(--qh-text-xs);
  color: var(--qh-ink-muted);
  line-height: var(--qh-leading-normal);
}

.material-stat {
  font-size: var(--qh-text-xs);
  font-variant-numeric: tabular-nums;
  color: var(--qh-ink-muted);
}

@media (max-width: 720px) {
  .generate-btn {
    width: 100%;
    min-height: 40px;
  }

  .ref-popover {
    left: 0;
    right: 0;
    width: 100%;
  }
}
</style>
