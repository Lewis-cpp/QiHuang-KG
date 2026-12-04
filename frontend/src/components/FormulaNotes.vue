<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { get, useLoader } from '../api/client'
import type { FormulaNotes, NoteSource } from '../api/types'
import { precautionStatuses } from '../fieldLabels'
import EvidenceLinks from './EvidenceLinks.vue'
import StateView from './StateView.vue'

// Source text copied from the formula's linked patterns and herbs; the formula record has neither field itself.
const props = withDefaults(
  defineProps<{ entityId: string; includeEnglish?: boolean }>(),
  { includeEnglish: false },
)
const { data, error, loading, load } = useLoader(signal =>
  get<FormulaNotes>(`/entities/${encodeURIComponent(props.entityId)}/formula-notes`, {}, { signal }))
onMounted(load)

type Bilingual = { zh?: string; en?: string }
const zh = (value: unknown) => (value as Bilingual | undefined)?.zh ?? ''
const en = (value: unknown) => (value as Bilingual | undefined)?.en ?? ''
const symptoms = (value: unknown) => ((value ?? []) as Bilingual[]).map(s => s.zh).filter(Boolean).join('；')
const symptomsEn = (value: unknown) => ((value ?? []) as Bilingual[]).map(s => s.en).filter(Boolean).join('; ')

const TEXT_FIELDS: [string, string][] = [['contraindications', '禁忌'], ['safety_notes', '安全提示']]
const GROUP_FIELDS: [string, string][] = [['pregnancy', '孕期'], ['lactation', '哺乳期'], ['pediatric', '儿童']]

// Dosage notes mostly say how to decoct; only those with safety wording count as a precaution.
// Phrases, not single characters: "解毒", "无毒" and "清热解毒大剂量" must not match, while "仅供外用" and "宜减量" must.
const SAFETY_WORDING = /有毒|小毒|大毒|毒性|中毒|十八反|十九畏|禁用|禁服|严禁|忌用|忌服|尤忌|孕妇|妊娠|慎用|慎服|过量|超量|不宜过大|用量过大|剂量不可过大|严格控制|严格炮制|不宜久服|不可长期|不宜生食|仅供外用|减量/

interface Row { label: string; text: string; secondary?: string; statusTag?: string }
function herbRows(herb: NoteSource): Row[] {
  const f = herb.fields
  const rows: Row[] = []
  for (const [key, label] of TEXT_FIELDS) {
    if (typeof f[`${key}_zh`] === 'string') {
      const sec = f[`${key}_en`]
      rows.push({ label, text: f[`${key}_zh`] as string, secondary: typeof sec === 'string' && sec ? sec : undefined })
    }
  }
  const dosage = f.dosage_range as { notes?: unknown } | undefined
  if (typeof dosage?.notes === 'string' && SAFETY_WORDING.test(dosage.notes)) rows.push({ label: '用量备注', text: dosage.notes })
  for (const [key, label] of GROUP_FIELDS) {
    const group = f[key] as { category?: string; note_zh?: string; note_en?: string } | undefined
    // `no_data` means the source has nothing to say, which is not the same as safe; such rows are left out.
    if (!group || !group.category || group.category === 'no_data') continue
    const status = precautionStatuses[group.category] ?? group.category
    rows.push({
      label,
      text: group.note_zh ? `${status}：${group.note_zh}` : status,
      secondary: typeof group.note_en === 'string' && group.note_en ? group.note_en : undefined,
      statusTag: group.category,
    })
  }
  return rows
}

const herbs = computed(() => (data.value?.herbs ?? []).map(herb => ({ herb, rows: herbRows(herb) })))
const withNotes = computed(() => herbs.value.filter(h => h.rows.length))
const withoutNotes = computed(() => herbs.value.filter(h => !h.rows.length).map(h => h.herb.label))

const hasEnglish = computed(() => {
  if (withNotes.value.some(h => h.rows.some(r => Boolean(r.secondary)))) return true
  return (data.value?.patterns ?? []).some(p =>
    Boolean(symptomsEn(p.fields.cardinal_symptoms) || symptomsEn(p.fields.secondary_symptoms) || en(p.fields.tongue) || en(p.fields.pulse)),
  )
})

const entityLink = (id: string) => `/entity/${encodeURIComponent(id)}`

// The 说明 row lives in EntityView's attribute list (id attr-description_zh).
function showDescription() {
  const target = document.getElementById('attr-description_zh')
  if (!target) return
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  target.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'center' })
  // Focusable only for this jump, so clicking other labels never focuses them.
  target.setAttribute('tabindex', '-1')
  target.addEventListener('blur', () => target.removeAttribute('tabindex'), { once: true })
  target.focus({ preventScroll: true })
}

defineExpose({ hasEnglish })
</script>

<template>
  <section class="panel detail-section syndrome-panel" aria-labelledby="symptom-heading">
    <div class="section-heading">
      <h2 id="symptom-heading" class="anchor-heading">
        适用证候及症状<span v-if="data?.patterns.length" class="count">{{ data.patterns.length }}</span>
      </h2>
    </div>
    <p v-if="data?.patterns.length" class="note-lead">摘自与本方关联的证候条目原文。</p>
    <StateView :loading="loading" :error="error" @retry="load">
      <div v-if="data?.patterns.length === 0" class="empty-guide">
        <p>来源未给本方关联结构化证候条目。</p>
        <p class="empty-action">
          主治与适用范围可参阅上方属性中的“说明”。
          <button type="button" class="text-button jump-desc-btn" @click="showDescription">查看“说明”</button>
        </p>
      </div>
      <div v-else-if="data?.patterns.length" class="syndrome-list">
        <article v-for="p in data.patterns" :key="p.id" class="syndrome-item">
          <header class="syndrome-head">
            <RouterLink class="text-link syndrome-link" :to="entityLink(p.id)">{{ p.label }}</RouterLink>
            <small class="note-evidence"><EvidenceLinks :ids="p.evidence_ids" /></small>
          </header>
          <dl class="kv-dl kv-dl--compact">
            <div>
              <dt>主症</dt>
              <dd>
                <span>{{ symptoms(p.fields.cardinal_symptoms) || '—' }}</span>
                <small v-if="includeEnglish && symptomsEn(p.fields.cardinal_symptoms)" class="secondary">{{ symptomsEn(p.fields.cardinal_symptoms) }}</small>
              </dd>
            </div>
            <div v-if="symptoms(p.fields.secondary_symptoms)">
              <dt>次症</dt>
              <dd>
                <span>{{ symptoms(p.fields.secondary_symptoms) }}</span>
                <small v-if="includeEnglish && symptomsEn(p.fields.secondary_symptoms)" class="secondary">{{ symptomsEn(p.fields.secondary_symptoms) }}</small>
              </dd>
            </div>
            <div v-if="zh(p.fields.tongue)">
              <dt>舌象</dt>
              <dd>
                <span>{{ zh(p.fields.tongue) }}</span>
                <small v-if="includeEnglish && en(p.fields.tongue)" class="secondary">{{ en(p.fields.tongue) }}</small>
              </dd>
            </div>
            <div v-if="zh(p.fields.pulse)">
              <dt>脉象</dt>
              <dd>
                <span>{{ zh(p.fields.pulse) }}</span>
                <small v-if="includeEnglish && en(p.fields.pulse)" class="secondary">{{ en(p.fields.pulse) }}</small>
              </dd>
            </div>
          </dl>
        </article>
      </div>
    </StateView>
  </section>

  <section class="panel detail-section notice safety-panel" aria-labelledby="herb-safety-heading">
    <div class="section-heading">
      <h2 id="herb-safety-heading" class="anchor-heading">
        组成药物的注意事项<span v-if="withNotes.length" class="count">{{ withNotes.length }}</span>
      </h2>
    </div>
    <p class="notice-text">
      摘自各组成药物条目原文，非本方整体禁忌；仅供学术参考，不构成用药建议。
    </p>
    <StateView
      :loading="loading"
      :error="error"
      :empty="data != null && withNotes.length === 0"
      empty-text="来源中组成药物均无注意事项记载。"
      @retry="load"
    >
      <div v-if="withNotes.length" class="safety-herb-list">
        <article v-for="{ herb, rows } in withNotes" :key="herb.id" class="safety-herb-item">
          <header class="safety-herb-head">
            <RouterLink class="text-link safety-herb-link" :to="entityLink(herb.id)">{{ herb.label }}</RouterLink>
          </header>
          <dl class="kv-dl kv-dl--compact">
            <div v-for="row in rows" :key="row.label">
              <dt :class="{ 'is-strict': row.statusTag === 'contraindicated' || row.label === '禁忌' }">{{ row.label }}</dt>
              <dd>
                <span class="attr-text">{{ row.text }}</span>
                <small v-if="includeEnglish && row.secondary" class="secondary">{{ row.secondary }}</small>
              </dd>
            </div>
          </dl>
        </article>
      </div>
      <p v-if="withoutNotes.length" class="footnote unrecorded-note">
        未见注意事项记载：{{ withoutNotes.join('、') }}（不代表无禁忌）。
      </p>
    </StateView>
  </section>
</template>

<style scoped>
.anchor-heading {
  scroll-margin-top: 84px;
}

.empty-guide {
  font-size: var(--qh-text-sm);
  color: var(--qh-ink-secondary);
}

.empty-guide p {
  margin: 0;
}

.empty-guide .empty-action {
  margin-top: var(--qh-space-2);
}

.jump-desc-btn {
  margin-left: var(--qh-space-1);
  font-weight: 600;
}

.syndrome-list,
.safety-herb-list {
  display: flex;
  flex-direction: column;
  gap: var(--qh-space-4);
}

.syndrome-item + .syndrome-item {
  padding-top: var(--qh-space-4);
  border-top: 1px solid var(--qh-border);
}

.safety-herb-item + .safety-herb-item {
  padding-top: var(--qh-space-4);
  border-top: 1px solid var(--qh-warn-border);
}

.syndrome-head,
.safety-herb-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--qh-space-2) var(--qh-space-3);
  margin-bottom: var(--qh-space-2);
}

.syndrome-link,
.safety-herb-link {
  font-family: var(--qh-font-serif);
  font-size: var(--qh-text-base);
  font-weight: 600;
  color: var(--qh-ink);
}

.note-evidence {
  font-family: var(--qh-font-sans);
  font-size: var(--qh-text-xs);
}

.is-strict {
  color: var(--qh-seal);
  font-weight: 600;
}

.unrecorded-note {
  padding-top: var(--qh-space-3);
  border-top: 1px solid var(--qh-warn-border);
}
</style>
