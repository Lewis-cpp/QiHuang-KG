import type { DatasetId, Direction, EntityType, EvidenceKind, RelationType, ReviewStatus } from './api/types'

export const typeNames: Record<string, string> = {
  herb: '中药', formula: '经典方剂', pattern: '证候', text: '古籍', tcm_term: '中医术语',
  patent_medicine: '中成药', herbal_piece: '中药饮片', icd11_code: 'ICD-11 编码', medicinal_property: '药性',
} satisfies Record<EntityType, string>

export const datasetNames: Record<string, string> = {
  bencaodian: '本草典', 'tcm-mkg': 'TCM-MKG',
} satisfies Record<DatasetId, string>

export const reviewNames: Record<string, string> = {
  editor_reviewed: '编辑已审核', draft: '草稿', needs_review: '待审核', unknown: '未审核',
} satisfies Record<ReviewStatus, string>

export const categoryNames: Record<string, string> = {
  Viridiplantae: '植物来源',
  Metazoa: '动物来源',
  Fungi: '真菌来源',
  Algae: '藻类来源',
  Mineral: '矿物来源',
  'root of Membranous Milkvetch': '膜荚黄芪根',
  'Medicinal flavor': '五味',
  'Meridian tropism': '归经',
  'Therapeutic nature': '四气',
}

export const evidenceKinds: Record<string, string> = {
  curated: '整理数据',
  bibliographic: '书目',
  source_quote: '原文引用',
  auto_extracted: '自动抽取',
  rule_inferred: '规则推导',
} satisfies Record<EvidenceKind, string>

export const roleNames: Record<string, string> = { jun: '君', chen: '臣', zuo: '佐', shi: '使' }

export const serviceStates: Record<string, string> = {
  ready: '连接正常', verified: '调用已验证', not_configured: '尚未配置', not_verified: '等待验证',
  unavailable: '暂不可用', blocked: '验证未通过',
}

export const projectionNames: Record<string, string> = { sample: '样例投影', full: '全量投影', not_ready: '未就绪' }

// spec §5.6: section order, short names, and directional titles for each relation (single source of truth).
export const relationSections: { relation: RelationType; name: string; out: string; in: string }[] = [
  { relation: 'CONTAINS', name: '包含', out: '组成', in: '收录该药的方剂' },
  { relation: 'ASSOCIATED_WITH_PATTERN', name: '关联证候', out: '关联证候', in: '关联该证候的方剂' },
  { relation: 'CITED_IN', name: '出处', out: '出处古籍', in: '引用该书的条目' },
  { relation: 'HAS_HERBAL_PIECE', name: '含饮片', out: '饮片组成', in: '含该饮片的中成药' },
  { relation: 'ASSOCIATED_WITH_TERM', name: '关联术语', out: '关联术语', in: '关联该术语的中成药' },
  { relation: 'MAPPED_TO_ICD11', name: '映射 ICD-11', out: 'ICD-11 编码', in: '映射到该编码的中成药' },
  { relation: 'HAS_MEDICINAL_PROPERTY', name: '具有药性', out: '药性', in: '具有该药性的饮片' },
]

export const relationNames: Record<string, string> = Object.fromEntries(
  relationSections.map(s => [s.relation, s.name]),
)

export const edgePropertyNames: Record<string, string> = {
  role: '君臣佐使',
  position: '组成位置',
  dosage_raw: '剂量原文',
  Dosage_ratio: '剂量比例原文',
}

export function sectionTitle(relation: string, direction: Direction): string {
  const section = relationSections.find(s => s.relation === relation)
  return section ? section[direction] : `${relation}（${direction === 'out' ? '出边' : '入边'}）`
}

export const label = (map: Record<string, string>, value: string | null | undefined) =>
  value == null ? '' : map[value] ?? value

export const formatCategory = (value: string | null | undefined) =>
  value == null || value === '' ? '' : categoryNames[value] ?? value

export function formatPosition(position: unknown, positionSource?: unknown): string {
  return positionSource === 'target_id_order' || typeof position !== 'number' ? '—' : String(position + 1)
}

export function formatEdgeProperty(key: string, value: unknown): string {
  if (key === 'role') return label(roleNames, String(value))
  if (key === 'position') return formatPosition(value)
  return String(value)
}

export const number = (n: number | undefined | null) => n == null ? '—' : n.toLocaleString('zh-CN')

export function setTitle(name: string) {
  document.title = `${name} · 岐黄知图`
}

// After async content replaces a placeholder heading, focus falls back to <body>; move it to the new heading.
export function refocusHeading() {
  setTimeout(() => {
    const active = document.activeElement
    if (!active || active === document.body) document.querySelector<HTMLElement>('main h1')?.focus({ preventScroll: true })
  })
}
