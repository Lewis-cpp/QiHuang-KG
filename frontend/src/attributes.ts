import type { EntityType } from './api/types'
import { collapsedFields, englishOnlyFields, fieldLabels, hiddenFields, safetyFields, subKeyLabels } from './fieldLabels'

export interface AttributeRow {
  key: string
  label: string
  value: unknown
  secondary?: unknown
  missing: boolean
}

export interface AttributeOptions {
  /** Whether to expose `*_en` secondary text and pure-English auxiliary fields. Defaults to `false`. */
  includeEnglish?: boolean
  /** Whether to retain empty `main` fields with `missing: true`. Defaults to `false` (summarized in `missingLabels`). */
  includeMissing?: boolean
  /** Skip `Chinese_synonyms` in `main` when identical source aliases are already rendered in the entity alias list. */
  dedupeAliases?: boolean
}

export interface AttributeSections {
  main: AttributeRow[]
  safety: AttributeRow[]
  collapsed: AttributeRow[]
  other: AttributeRow[]
  /** Chinese labels of configured `main` fields that have no data in this entity. */
  missingLabels: string[]
  /** True when the entity carries any English translation or auxiliary English field that the toggle can reveal. */
  hasEnglish: boolean
}

const PIPE_SPLIT_FIELDS = new Set(['Chinese_synonyms', 'Synonyms'])
const NESTED_EN_KEYS = new Set(['en', 'gloss_en', 'title_en', 'translation_en', 'context_en', 'explanation_en'])

export const isEmpty = (value: unknown) =>
  value == null || value === '' || (Array.isArray(value) && value.length === 0)

const englishSibling = (key: string) => key.endsWith('_zh') ? `${key.slice(0, -3)}_en` : null

export function normalizeAttributeValue(key: string, value: unknown): unknown {
  if (PIPE_SPLIT_FIELDS.has(key) && typeof value === 'string' && value.includes('|')) {
    return value.split('|').map(s => s.trim()).filter(Boolean)
  }
  return value
}

function detectNestedEnglish(value: unknown, depth = 0): boolean {
  if (depth > 4 || value == null) return false
  if (Array.isArray(value)) return value.some(item => detectNestedEnglish(item, depth + 1))
  if (typeof value === 'object') {
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
      if ((NESTED_EN_KEYS.has(k) || k.endsWith('_en')) && !isEmpty(v)) return true
      if (detectNestedEnglish(v, depth + 1)) return true
    }
  }
  return false
}

// Rows for an object's own keys: `X_zh` carries `X_en` as secondary text when `includeEnglish` is enabled; empty values are dropped.
export function objectRows(
  object: Record<string, unknown>,
  labels: Record<string, string> = subKeyLabels,
  options: Pick<AttributeOptions, 'includeEnglish'> = {},
): AttributeRow[] {
  const includeEnglish = options.includeEnglish ?? false
  const rows: AttributeRow[] = []
  for (const [key, rawValue] of Object.entries(object)) {
    const value = normalizeAttributeValue(key, rawValue)
    if (isEmpty(value)) continue
    if (key.endsWith('_en') && `${key.slice(0, -3)}_zh` in object) continue
    if (!includeEnglish && (englishOnlyFields.has(key) || NESTED_EN_KEYS.has(key))) continue
    const sibling = englishSibling(key)
    const base = sibling ? key.slice(0, -3) : key
    const siblingVal = sibling ? object[sibling] : undefined
    rows.push({
      key,
      label: labels[key] ?? labels[base] ?? key,
      value,
      secondary: includeEnglish && !isEmpty(siblingVal) ? siblingVal : undefined,
      missing: false,
    })
  }
  return rows
}

export function attributeSections(
  type: EntityType | string,
  attributes: Record<string, unknown>,
  options: AttributeOptions = {},
): AttributeSections {
  const includeEnglish = options.includeEnglish ?? false
  const includeMissing = options.includeMissing ?? false
  const dedupeAliases = options.dedupeAliases ?? false

  const used = new Set(hiddenFields)
  let hasEnglish = detectNestedEnglish(attributes)

  const buildRow = (key: string, label: string): AttributeRow => {
    const sibling = englishSibling(key)
    used.add(key)
    if (sibling) used.add(sibling)
    const value = normalizeAttributeValue(key, attributes[key])
    const siblingVal = sibling ? attributes[sibling] : undefined
    if (!isEmpty(siblingVal)) hasEnglish = true
    return {
      key,
      label,
      value,
      secondary: includeEnglish && !isEmpty(siblingVal) ? siblingVal : undefined,
      missing: isEmpty(value),
    }
  }

  const main: AttributeRow[] = []
  const missingLabels: string[] = []

  for (const [key, label] of fieldLabels[type] ?? []) {
    if (dedupeAliases && key === 'Chinese_synonyms') {
      used.add(key)
      continue
    }
    if (englishOnlyFields.has(key)) {
      used.add(key)
      const val = normalizeAttributeValue(key, attributes[key])
      if (!isEmpty(val)) {
        hasEnglish = true
        if (includeEnglish) {
          main.push({ key, label, value: val, missing: false })
        }
      }
      continue
    }
    const r = buildRow(key, label)
    if (r.missing) {
      missingLabels.push(label)
      if (includeMissing) main.push(r)
    } else {
      main.push(r)
    }
  }

  const safety = safetyFields
    .filter(([key]) => !isEmpty(attributes[key]) || (includeEnglish && !isEmpty(attributes[englishSibling(key) ?? ''])))
    .map(([key, label]) => buildRow(key, label))

  // Check if any hidden safety `_en` sibling exists even when `includeEnglish` is false
  for (const [key] of safetyFields) {
    const sib = englishSibling(key)
    if (sib && !isEmpty(attributes[sib])) hasEnglish = true
  }

  const collapsed = (collapsedFields[type] ?? [])
    .filter(key => !isEmpty(attributes[key]))
    .map(key => buildRow(key, subKeyLabels[key] ?? key))

  const rest = Object.fromEntries(Object.entries(attributes).filter(([key]) => !used.has(key)))
  for (const [k, v] of Object.entries(rest)) {
    if ((englishOnlyFields.has(k) || NESTED_EN_KEYS.has(k) || k.endsWith('_en')) && !isEmpty(v)) {
      hasEnglish = true
    }
  }

  return {
    main,
    safety,
    collapsed,
    other: objectRows(rest, subKeyLabels, { includeEnglish }),
    missingLabels,
    hasEnglish,
  }
}
