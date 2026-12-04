<script setup lang="ts">
import { computed } from 'vue'
import { isEmpty, objectRows } from '../attributes'
import { lookupValueLabel, routeNames, sourceTextNames, subKeyLabels } from '../fieldLabels'

// Renders source values as plain text only (never v-html); deep nesting falls back to JSON.
const props = withDefaults(
  defineProps<{ value: unknown; field?: string; depth?: number; includeEnglish?: boolean }>(),
  { depth: 0, includeEnglish: false },
)

const isScalar = (v: unknown): v is string | number | boolean => ['string', 'number', 'boolean'].includes(typeof v)

const PROP_FIELDS = new Set(['nature', 'flavors', 'organ_systems', 'meridians', 'channels', 'meridian_tropism'])

function text(v: string | number | boolean): string {
  if (typeof v === 'boolean') return v ? '是' : '否'
  if (v === 'no_data') return '来源无数据'
  if (typeof v === 'string') {
    if (props.field === 'Routes_of_administration' && routeNames[v]) return `${routeNames[v]}（${v}）`
    const mapped = lookupValueLabel(props.field, v)
    if (mapped) return mapped
  }
  return String(v)
}

type PropTone = 'warm' | 'cold' | 'neutral' | 'flavor' | 'meridian'

function detectPropTone(raw: string | number | boolean, display: string, field: string): PropTone {
  const s = String(raw).trim().toLowerCase().replace(/[\s-]+/g, '_')
  if (field === 'nature' || /寒|热|温|凉|^平$/.test(display)) {
    if (['warm', 'slightly_warm', 'hot', 'very_hot'].includes(s) || /温|热/.test(display)) return 'warm'
    if (['cold', 'slightly_cold', 'very_cold', 'cool', 'slightly_cool'].includes(s) || /寒|凉/.test(display)) return 'cold'
    if (s === 'neutral' || display === '平') return 'neutral'
  }
  if (field === 'flavors') return 'flavor'
  return 'meridian'
}

const view = computed(() => {
  const v = props.value
  const field = props.field ?? ''
  const includeEnglish = props.includeEnglish

  // 1. Classical formula rhyme (方歌)
  if (field === 'rhyme' && v != null && props.depth <= 1) {
    if (typeof v === 'string' && v.trim()) {
      return { kind: 'rhyme' as const, verse: v.trim(), gloss: '', attribution: '', rows: [] }
    }
    if (typeof v === 'object' && !Array.isArray(v)) {
      const obj = v as Record<string, unknown>
      const verse = typeof obj.text_zh === 'string' ? obj.text_zh : typeof obj.zh === 'string' ? obj.zh : typeof obj.text === 'string' ? obj.text : ''
      if (verse) {
        const gloss = includeEnglish
          ? (typeof obj.gloss_en === 'string' ? obj.gloss_en : typeof obj.en === 'string' ? obj.en : '')
          : ''
        const rawAttr = typeof obj.attribution === 'string' ? obj.attribution : ''
        const attribution = sourceTextNames[rawAttr] ?? lookupValueLabel('source', rawAttr) ?? rawAttr
        const rest = Object.fromEntries(Object.entries(obj).filter(([k]) => !['text_zh', 'zh', 'text', 'gloss_en', 'en', 'attribution'].includes(k)))
        return { kind: 'rhyme' as const, verse, gloss, attribution, rows: objectRows(rest, subKeyLabels, { includeEnglish }) }
      }
    }
  }

  // 2. TCM Properties: 四气 / 五味 / 归经 / 相关脏腑
  if (PROP_FIELDS.has(field) && props.depth === 0) {
    if (isScalar(v) && v !== 'no_data' && String(v).trim() !== '') {
      const parts = typeof v === 'string' && /[、,，;；]/.test(v)
        ? v.split(/[、,，;；]/).map(s => s.trim()).filter(Boolean)
        : [v]
      const pills = parts.map(item => {
        const display = text(item)
        return { raw: String(item), text: display, tone: detectPropTone(item, display, field) }
      })
      return { kind: 'props' as const, pills }
    }
    if (Array.isArray(v)) {
      const items = v.filter(item => !isEmpty(item))
      if (items.length && items.every(isScalar)) {
        const pills = items.map(item => {
          const display = text(item)
          return { raw: String(item), text: display, tone: detectPropTone(item, display, field) }
        })
        return { kind: 'props' as const, pills }
      }
    }
  }

  // 3. Scalars
  if (isScalar(v)) return { kind: 'scalar' as const, text: text(v) }
  if (props.depth > 4 || v == null) return { kind: 'json' as const }

  // 4. Arrays
  if (Array.isArray(v)) {
    const items = v.filter(item => !isEmpty(item))
    if (items.every(isScalar)) return { kind: 'scalar' as const, text: items.map(text).join('、') }
    return { kind: 'list' as const, items }
  }

  // 5. Objects
  if (typeof v === 'object') {
    const object = v as Record<string, unknown>

    // Classical reference entry: { text_key, classification, passage }
    if (field === 'classical_references' && typeof object.passage === 'string') {
      const rawSource = typeof object.text_key === 'string' ? object.text_key : typeof object.source === 'string' ? object.source : ''
      const mappedSource = rawSource ? (sourceTextNames[rawSource] ?? lookupValueLabel('text_key', rawSource)) : undefined
      const sourceText = mappedSource ? `《${mappedSource}》` : rawSource
      const isRawKey = Boolean(rawSource && !mappedSource && /^[a-z0-9_.-]+$/i.test(rawSource))
      const grade = typeof object.classification === 'string' ? object.classification : ''
      const rest = Object.fromEntries(Object.entries(object).filter(([k]) => !['passage', 'text_key', 'source', 'classification'].includes(k)))
      return {
        kind: 'classical-ref' as const,
        passage: object.passage,
        sourceText,
        isRawKey,
        grade,
        rows: objectRows(rest, subKeyLabels, { includeEnglish }),
      }
    }

    // Classical text passage entry: { title_zh, chapter, text, translation_zh, ... }
    if (field === 'passages' && typeof object.text === 'string') {
      const titleZh = typeof object.title_zh === 'string' ? object.title_zh : typeof object.title === 'string' ? object.title : ''
      const titleEn = includeEnglish && typeof object.title_en === 'string' ? object.title_en : ''
      const chapter = typeof object.chapter === 'string' ? object.chapter : ''
      const transZh = typeof object.translation_zh === 'string' ? object.translation_zh : ''
      const transEn = includeEnglish && typeof object.translation_en === 'string' ? object.translation_en : ''
      const rest = Object.fromEntries(
        Object.entries(object).filter(([k]) => !['title_zh', 'title', 'title_en', 'chapter', 'text', 'translation_zh', 'translation_en'].includes(k)),
      )
      return {
        kind: 'passage' as const,
        titleZh,
        titleEn,
        chapter,
        passage: object.text,
        transZh,
        transEn,
        rows: objectRows(rest, subKeyLabels, { includeEnglish }),
      }
    }

    // Pharmacopoeia dosage range: { min, max, unit, notes }
    if (field === 'dosage_range' && (typeof object.min === 'number' || typeof object.max === 'number')) {
      const min = typeof object.min === 'number' ? object.min : null
      const max = typeof object.max === 'number' ? object.max : null
      const unit = typeof object.unit === 'string' ? object.unit : ''
      const rangeStr = min != null && max != null
        ? (min === max ? `${min} ${unit}`.trim() : `${min}–${max} ${unit}`.trim())
        : `${min ?? max} ${unit}`.trim()
      const notes = typeof object.notes === 'string' ? object.notes : ''
      const rest = Object.fromEntries(Object.entries(object).filter(([k]) => !['min', 'max', 'unit', 'notes'].includes(k)))
      return { kind: 'dosage' as const, rangeStr, notes, rows: objectRows(rest, subKeyLabels, { includeEnglish }) }
    }

    // Bilingual object: { zh, en, ... }
    if (typeof object.zh === 'string') {
      const rest = Object.fromEntries(Object.entries(object).filter(([k]) => k !== 'zh' && k !== 'en'))
      return {
        kind: 'bilingual' as const,
        zh: object.zh,
        en: includeEnglish && typeof object.en === 'string' ? object.en : '',
        rows: objectRows(rest, subKeyLabels, { includeEnglish }),
      }
    }

    return { kind: 'object' as const, rows: objectRows(object, subKeyLabels, { includeEnglish }) }
  }

  return { kind: 'json' as const }
})
</script>

<template>
  <span v-if="view.kind === 'props'" class="prop-group">
    <span
      v-for="(pill, i) in view.pills"
      :key="`${pill.raw}-${i}`"
      class="prop-pill"
      :data-tone="pill.tone"
    >{{ pill.text }}</span>
  </span>

  <blockquote v-else-if="view.kind === 'rhyme'" class="classical-quote rhyme-block">
    <p class="rhyme-verse">{{ view.verse }}</p>
    <small v-if="view.gloss" class="secondary rhyme-gloss">{{ view.gloss }}</small>
    <footer v-if="view.attribution" class="quote-meta">— {{ view.attribution }}</footer>
    <dl v-if="view.rows.length" class="attr-dl quote-extra">
      <template v-for="row in view.rows" :key="row.key">
        <dt>{{ row.label }}</dt>
        <dd><AttributeValue :value="row.value" :field="row.key" :depth="depth + 1" :include-english="includeEnglish" /></dd>
      </template>
    </dl>
  </blockquote>

  <div v-else-if="view.kind === 'classical-ref'" class="classical-ref-entry">
    <div v-if="view.sourceText || view.grade" class="classical-ref-meta">
      <code v-if="view.sourceText && view.isRawKey" class="ref-source-code" translate="no">{{ view.sourceText }}</code>
      <strong v-else-if="view.sourceText" class="ref-source-title">{{ view.sourceText }}</strong>
      <span v-if="view.grade" class="ref-grade-note">{{ view.grade }}</span>
    </div>
    <blockquote class="classical-quote ref-quote">{{ view.passage }}</blockquote>
    <dl v-if="view.rows.length" class="attr-dl quote-extra">
      <template v-for="row in view.rows" :key="row.key">
        <dt>{{ row.label }}</dt>
        <dd>
          <AttributeValue :value="row.value" :field="row.key" :depth="depth + 1" :include-english="includeEnglish" />
          <small v-if="typeof row.secondary === 'string'" class="secondary">{{ row.secondary }}</small>
        </dd>
      </template>
    </dl>
  </div>

  <article v-else-if="view.kind === 'passage'" class="passage-entry">
    <header v-if="view.titleZh || view.chapter" class="passage-head">
      <strong v-if="view.titleZh" class="passage-title">{{ view.titleZh }}</strong>
      <span v-if="view.chapter" class="passage-chapter">{{ view.chapter }}</span>
      <small v-if="view.titleEn" class="secondary passage-title-en">{{ view.titleEn }}</small>
    </header>
    <blockquote class="classical-quote ref-quote">{{ view.passage }}</blockquote>
    <div v-if="view.transZh || view.transEn" class="passage-trans">
      <p v-if="view.transZh" class="trans-zh"><span class="trans-label">白话解：</span>{{ view.transZh }}</p>
      <small v-if="view.transEn" class="secondary">{{ view.transEn }}</small>
    </div>
    <dl v-if="view.rows.length" class="attr-dl quote-extra">
      <template v-for="row in view.rows" :key="row.key">
        <dt>{{ row.label }}</dt>
        <dd>
          <AttributeValue :value="row.value" :field="row.key" :depth="depth + 1" :include-english="includeEnglish" />
          <small v-if="typeof row.secondary === 'string'" class="secondary">{{ row.secondary }}</small>
        </dd>
      </template>
    </dl>
  </article>

  <div v-else-if="view.kind === 'dosage'" class="dosage-row">
    <strong class="dosage-range">{{ view.rangeStr }}</strong>
    <span v-if="view.notes" class="dosage-notes">{{ view.notes }}</span>
    <dl v-if="view.rows.length" class="attr-dl quote-extra">
      <template v-for="row in view.rows" :key="row.key">
        <dt>{{ row.label }}</dt>
        <dd><AttributeValue :value="row.value" :field="row.key" :depth="depth + 1" :include-english="includeEnglish" /></dd>
      </template>
    </dl>
  </div>

  <span v-else-if="view.kind === 'scalar'" class="attr-text">{{ view.text }}</span>

  <ul v-else-if="view.kind === 'list'" class="attr-list" :class="{ 'attr-list-entries': field === 'classical_references' || field === 'passages' }">
    <li v-for="(item, i) in view.items" :key="i">
      <AttributeValue :value="item" :field="field" :depth="depth + 1" :include-english="includeEnglish" />
    </li>
  </ul>

  <span v-else-if="view.kind === 'bilingual'" class="attr-bilingual">
    <span class="attr-text">{{ view.zh }}</span>
    <small v-if="view.en" class="secondary">{{ view.en }}</small>
    <small v-for="row in view.rows" :key="row.key" class="attr-extra">
      <span class="extra-label">{{ subKeyLabels[row.key] ?? row.label }}：</span><AttributeValue :value="row.value" :field="row.key" :depth="depth + 1" :include-english="includeEnglish" />
    </small>
  </span>

  <dl v-else-if="view.kind === 'object'" class="attr-dl">
    <template v-for="row in view.rows" :key="row.key">
      <dt>{{ row.label }}</dt>
      <dd>
        <AttributeValue :value="row.value" :field="row.key" :depth="depth + 1" :include-english="includeEnglish" />
        <small v-if="typeof row.secondary === 'string'" class="secondary">{{ row.secondary }}</small>
      </dd>
    </template>
  </dl>

  <pre v-else class="attr-json" translate="no">{{ JSON.stringify(value, null, 2) }}</pre>
</template>

<style scoped>
.rhyme-block {
  margin: 0;
}

.rhyme-verse {
  margin: 0;
  font-family: var(--qh-font-serif);
  font-size: var(--qh-text-lg);
  font-weight: 500;
  line-height: var(--qh-leading-relaxed);
  letter-spacing: 0.04em;
  color: var(--qh-ink);
  white-space: pre-line;
}

.rhyme-gloss {
  margin-top: var(--qh-space-2);
  font-family: var(--qh-font-sans);
}

.quote-meta {
  margin-top: var(--qh-space-2);
  font-family: var(--qh-font-sans);
  font-size: var(--qh-text-xs);
  color: var(--qh-ink-muted);
}

.quote-extra {
  margin-top: var(--qh-space-2);
}

.attr-list-entries {
  list-style: none;
  padding-left: 0;
  display: flex;
  flex-direction: column;
  gap: var(--qh-space-4);
}

.attr-list-entries > li + li {
  margin-top: 0;
  padding-top: var(--qh-space-3);
  border-top: 1px solid var(--qh-border-subtle);
}

.classical-ref-entry,
.passage-entry {
  display: flex;
  flex-direction: column;
  gap: var(--qh-space-2);
  min-width: 0;
}

.classical-ref-meta,
.passage-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--qh-space-2);
}

.ref-source-title,
.passage-title {
  font-family: var(--qh-font-serif);
  font-size: var(--qh-text-base);
  font-weight: 600;
  color: var(--qh-ink);
}

.ref-source-code {
  font-size: var(--qh-text-xs);
  color: var(--qh-ink-secondary);
  background-color: var(--qh-bg-subtle);
  padding: 1px 6px;
  border-radius: var(--qh-radius-sm);
}

.ref-grade-note,
.passage-chapter {
  font-size: var(--qh-text-xs);
  color: var(--qh-ink-muted);
}

.ref-quote {
  margin: 0;
  font-size: var(--qh-text-base);
  white-space: pre-line;
}

.passage-title-en {
  flex-basis: 100%;
  margin-top: 0;
}

.passage-trans {
  padding-left: var(--qh-space-3);
  border-left: 2px solid var(--qh-border);
}

.trans-zh {
  margin: 0;
  font-size: var(--qh-text-sm);
  line-height: var(--qh-leading-normal);
  color: var(--qh-ink-secondary);
}

.trans-label {
  font-weight: 600;
  color: var(--qh-ink);
}

.dosage-row {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--qh-space-1) var(--qh-space-3);
  min-width: 0;
}

.dosage-range {
  font-family: var(--qh-font-mono);
  font-size: var(--qh-text-base);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--qh-primary);
  white-space: nowrap;
}

.dosage-notes {
  font-size: var(--qh-text-sm);
  line-height: var(--qh-leading-normal);
  color: var(--qh-ink-secondary);
  min-width: 0;
}

.attr-bilingual {
  display: block;
  min-width: 0;
}

.extra-label {
  color: var(--qh-ink-secondary);
  font-weight: 500;
}
</style>
