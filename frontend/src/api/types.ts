// Mirrors backend/schemas.py; field names match the API exactly.

export type Direction = 'in' | 'out'

export type DatasetId = 'bencaodian' | 'tcm-mkg'

export type EntityType =
  | 'herb'
  | 'formula'
  | 'pattern'
  | 'text'
  | 'tcm_term'
  | 'patent_medicine'
  | 'herbal_piece'
  | 'icd11_code'
  | 'medicinal_property'

export type RelationType =
  | 'CONTAINS'
  | 'ASSOCIATED_WITH_PATTERN'
  | 'CITED_IN'
  | 'HAS_HERBAL_PIECE'
  | 'ASSOCIATED_WITH_TERM'
  | 'MAPPED_TO_ICD11'
  | 'HAS_MEDICINAL_PROPERTY'

export type EvidenceKind =
  | 'curated'
  | 'source_quote'
  | 'bibliographic'
  | 'auto_extracted'
  | 'rule_inferred'

export type ReviewStatus = 'editor_reviewed' | 'draft' | 'needs_review' | 'unknown'

export type QualityState = 'consistent' | 'conflicting'

export type QueryTemplate =
  | 'formula_herbs'
  | 'herb_formulas'
  | 'formula_patterns'
  | 'herb_patterns_via_formula'
  | 'patent_medicine_pieces'
  | 'piece_patent_medicines'
  | 'piece_properties'

export interface Node { id: string; type: EntityType; label: string }

export interface Match { field: 'name' | 'alias' | 'pinyin' | 'translation'; text: string }

export interface EntityHit extends Node {
  dataset_id: DatasetId
  category: string | null
  review_status: ReviewStatus
  match: Match | null
}

export interface EntityPage { items: EntityHit[]; total: number; limit: number; offset: number; build_id: string }

export interface Alias { name: string; source_record_id: string; field_path: string }

export interface RelationSummary { relation: RelationType; direction: Direction; count: number }

export interface EvidencePreview { id: string; kind: EvidenceKind; field_path: string; excerpt: string | null }

export interface EvidenceItem extends EvidencePreview { source_record_id: string }

export interface DatasetSummary { id: DatasetId; title: string }

export interface DatasetVersion extends DatasetSummary { version_label: string }

export interface EntityDetail extends Node {
  dataset: DatasetSummary
  category: string | null
  review_status: ReviewStatus
  review_status_raw: string | null
  source_record_id: string
  attributes: Record<string, unknown>
  aliases: Alias[]
  relation_summary: RelationSummary[]
  evidence_total: number
  evidence_preview: EvidencePreview[]
  same_name_entities: Node[]
  build_id: string
}

export interface EvidencePage { items: EvidenceItem[]; total: number; limit: number; offset: number; build_id: string }

export interface NeighborEdge {
  id: string
  relation: RelationType
  properties: Record<string, unknown>
  quality_state: QualityState
  evidence_ids: string[]
}

export interface NeighborItem { edge: NeighborEdge; neighbor: Node & { category: string | null } }

export interface NeighborPage {
  entity_id: string
  relation: RelationType
  direction: Direction
  items: NeighborItem[]
  total: number
  limit: number
  offset: number
  build_id: string
}

export interface Dataset extends DatasetVersion {
  source_url: string
  license_statement: string
  attribution: string
}

export interface DatasetEntry extends Dataset { counts: { entities: number; edges: number; source_records: number } }

export interface DatasetPage { items: DatasetEntry[]; total: number; build_id: string }

export interface SourceRecord {
  id: string
  dataset_id: DatasetId
  filename: string
  record_key: string
  record_locator: string
  file_sha256: string
  content: Record<string, unknown> | null
  content_truncated: boolean
}

export interface EvidenceDetail extends EvidencePreview {
  target:
    | { kind: 'entity'; entity: Node }
    | { kind: 'edge'; edge: { id: string; relation: RelationType; source: Node; target: Node } }
  raw_value: unknown
  source_record: SourceRecord
  dataset: Dataset
  build_id: string
}

export interface Stats {
  build_id: string
  entities: number
  edges: number
  business_records: number
  evidence: number
  entity_types: Record<string, number>
  relations: Record<string, number>
  datasets: DatasetVersion[]
}

export interface Service {
  status: string
  code?: string | null
  message?: string | null
  projection?: string | null
  queryable?: boolean | null
  version?: string | null
  engine?: string | null
  build_id?: string | null
  model?: string | null
  checked_at?: string | null
}

export interface Health {
  status: 'ready' | 'degraded' | 'unavailable'
  services: Record<string, Service>
}

export interface RelationEdge {
  id: string
  relation: RelationType
  source_id: string
  target_id: string
  properties: Record<string, unknown>
  quality_state: QualityState
  evidence_ids: string[]
}

export interface RelationPage {
  template: QueryTemplate
  entity_id: string
  paths: { node_ids: string[]; edge_ids: string[] }[]
  nodes: Record<string, Node>
  edges: Record<string, RelationEdge>
  note: string | null
  pattern_count: number | null
  total: number
  limit: number
  offset: number
  build_id: string
}

// usage: edges pointing at the node in the graph (spec §6.2); absent on nodes that came from a path query.
export interface GraphNode extends Node { category?: string | null; usage?: number }

export interface GraphPage {
  center: string
  nodes: GraphNode[]
  edges: RelationEdge[]
  truncated: boolean
  limits: { nodes: number; edges: number }
  relations: RelationType[]
  relation_counts: RelationSummary[]
  relation_counts_source: string
  graph_source: 'neo4j'
  build_id: string
}

export interface NoteSource { id: string; label: string; fields: Record<string, unknown> }

export interface FormulaNotes {
  entity_id: string
  patterns: (NoteSource & { evidence_ids: string[] })[]
  herbs: NoteSource[]
  build_id: string
}

export type AIStatus = 'ok' | 'ambiguous' | 'unresolved' | 'unsupported'

export interface AICondition { field: string; value: string; entity_id: string | null; label: string }

export interface AIChoice { field: string; value: string; items: EntityHit[] }

export interface AIQueryResult {
  status: AIStatus
  target_type: string
  conditions: AICondition[]
  unsupported: string[]
  candidates: AIChoice[] | null
  suggestions: AIChoice[] | null
  coverage_note: string | null
  results: { items: EntityHit[]; total: number } | null
  model: string | null
  prompt_version: string | null
  build_id: string
}

export interface ExplainMaterial { ref: string; kind: string; text: string; evidence_ids: string[] }

export interface ExplainSentence { text: string; refs: string[]; citations: string[] }

export interface ExplainSection { heading: string; sentences: ExplainSentence[] }

export interface AIExplanation {
  status: 'ok' | 'explanation_unavailable'
  entity_id: string
  sections: ExplainSection[]
  insufficient: string[]
  materials: ExplainMaterial[]
  failure: string[] | null
  attempts: number
  model: string | null
  prompt_version: string
  usage: ({ prompt_tokens?: number; completion_tokens?: number } | null)[]
  build_id: string
}

export type StudyTag = '配伍心得' | '功效记忆' | '易混鉴别' | '疑难勘误' | '其他'

export type StudyAction = 'INSERT' | 'UPDATE' | 'DELETE'

export interface StudyNote {
  id: string
  entity_id: string
  entity_label: string
  entity_type: EntityType
  related_entity_id: string | null
  title: string
  tag: StudyTag
  content: string
  version: number
  created_at: string
  updated_at: string
}

export interface StudyTagSummary {
  tag: StudyTag
  note_count: number
  last_updated_at: string | null
}

export interface StudyNotesPage {
  items: StudyNote[]
  total: number
  page: number
  page_size: number
  tag_summary: StudyTagSummary[]
  build_id: string
}

export interface StudySaveResult {
  note: StudyNote
  graph_synced: boolean
  build_id: string
}

export interface StudyDeleteResult {
  deleted_id: string
  graph_synced: boolean
  build_id: string
}

export interface StudyAuditItem {
  audit_id: number
  note_id: string
  entity_id: string
  action: StudyAction
  old_title: string | null
  new_title: string | null
  changed_at: string
}

export interface StudyAuditPage {
  items: StudyAuditItem[]
  build_id: string
}

export interface StudyRelatedItem {
  note: StudyNote
  relation: RelationType
  source_id: string
}

export interface StudyRelatedPage {
  items: StudyRelatedItem[]
  build_id: string
}
