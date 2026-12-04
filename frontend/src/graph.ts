// spec §6.4: canvas state for /graph/:id. Pure functions so the merge rules can be tested without a browser.
import type { GraphNode, GraphPage, RelationEdge, RelationPage, RelationSummary } from './api/types'

export const CANVAS_LIMITS = { nodes: 100, edges: 200 }

export interface Expansion { shown: number; total: number; truncated: boolean }

export interface Canvas {
  nodes: Map<string, GraphNode>
  edges: Map<string, RelationEdge>
  expanded: Map<string, Expansion>
}

export function emptyCanvas(): Canvas {
  return { nodes: new Map(), edges: new Map(), expanded: new Map() }
}

export type Merge =
  | { ok: true; canvas: Canvas; addedNodes: number; addedEdges: number }
  | { ok: false; nodes: number; edges: number }

// Merge by ID; when the result would pass a canvas limit nothing is merged, so the canvas never shows half a hop.
export function mergeElements(canvas: Canvas, nodes: GraphNode[], edges: RelationEdge[]): Merge {
  const newNodes = nodes.filter((n, i) => !canvas.nodes.has(n.id) && nodes.findIndex(m => m.id === n.id) === i)
  const newEdges = edges.filter((e, i) => !canvas.edges.has(e.id) && edges.findIndex(f => f.id === e.id) === i)
  const total = { nodes: canvas.nodes.size + newNodes.length, edges: canvas.edges.size + newEdges.length }
  if (total.nodes > CANVAS_LIMITS.nodes || total.edges > CANVAS_LIMITS.edges) return { ok: false, ...total }
  const next: Canvas = { nodes: new Map(canvas.nodes), edges: new Map(canvas.edges), expanded: new Map(canvas.expanded) }
  newNodes.forEach(n => next.nodes.set(n.id, n))
  // A node first added by a path query has no category or usage; a hop that returns it fills them in.
  nodes.forEach(n => { if (n.usage != null && next.nodes.get(n.id)?.usage == null) next.nodes.set(n.id, n) })
  newEdges.forEach(e => next.edges.set(e.id, e))
  return { ok: true, canvas: next, addedNodes: newNodes.length, addedEdges: newEdges.length }
}

// The true number of edges the request could have returned: all relations, or only the filtered ones.
export function relationTotal(counts: RelationSummary[], relations: string[]): number {
  return counts.filter(c => !relations.length || relations.includes(c.relation)).reduce((sum, c) => sum + c.count, 0)
}

export function mergeHop(canvas: Canvas, page: GraphPage): Merge {
  const merged = mergeElements(canvas, page.nodes, page.edges)
  if (merged.ok) {
    merged.canvas.expanded.set(page.center, {
      shown: page.edges.length, total: relationTotal(page.relation_counts, page.relations), truncated: page.truncated,
    })
  }
  return merged
}

export function mergePaths(canvas: Canvas, page: RelationPage): Merge {
  return mergeElements(canvas, Object.values(page.nodes), Object.values(page.edges))
}

export function expansionText(e: Expansion): string {
  const n = (x: number) => x.toLocaleString('zh-CN')
  return e.truncated ? `共 ${n(e.total)} 条关系，仅显示 ${n(e.shown)} 条` : `共 ${n(e.total)} 条关系，已全部显示`
}

let cachedRootStyle: CSSStyleDeclaration | null = null

export function cssVar(name: string, fallback: string): string {
  if (typeof document === 'undefined' || typeof getComputedStyle === 'undefined') return fallback
  if (!cachedRootStyle) cachedRootStyle = getComputedStyle(document.documentElement)
  const value = cachedRootStyle.getPropertyValue(name).trim()
  return value || fallback
}

function relationStyleEntry(token: string, fallback: string, dash: number[]) {
  return {
    get color() { return cssVar(token, fallback) },
    dash,
  }
}

function typeStyleEntry(token: string, fallback: string, shape: string) {
  return {
    get color() { return cssVar(token, fallback) },
    shape,
  }
}

// Relation types differ by mineral-ink hue (--qh-rel-*) and by stroke dash pattern; the legend repeats both with text.
export const relationStyles: Record<string, { readonly color: string; dash: number[] }> = {
  CONTAINS: relationStyleEntry('--qh-rel-contains', '#1B5E4F', []),
  ASSOCIATED_WITH_PATTERN: relationStyleEntry('--qh-rel-associated_with_pattern', '#A8412B', [10, 5]),
  CITED_IN: relationStyleEntry('--qh-rel-cited_in', '#58438E', [3, 4]),
  HAS_HERBAL_PIECE: relationStyleEntry('--qh-rel-has_herbal_piece', '#426F25', [14, 4, 3, 4]),
  ASSOCIATED_WITH_TERM: relationStyleEntry('--qh-rel-associated_with_term', '#826314', [6, 5]),
  MAPPED_TO_ICD11: relationStyleEntry('--qh-rel-mapped_to_icd11', '#913258', [16, 4, 3, 4, 3, 4]),
  HAS_MEDICINAL_PROPERTY: relationStyleEntry('--qh-rel-has_medicinal_property', '#235B82', [4, 3, 10, 3]),
}

// Nine entity types resolved from :root --qh-kind-<type>-node tokens with SSR/test fallbacks.
export const typeStyles: Record<string, { readonly color: string; shape: string }> = {
  herb: typeStyleEntry('--qh-kind-herb-node', '#246B49', 'ellipse'),
  formula: typeStyleEntry('--qh-kind-formula-node', '#8A5021', 'round-rectangle'),
  pattern: typeStyleEntry('--qh-kind-pattern-node', '#A33E2A', 'diamond'),
  text: typeStyleEntry('--qh-kind-text-node', '#5A4791', 'rectangle'),
  tcm_term: typeStyleEntry('--qh-kind-tcm_term-node', '#836617', 'hexagon'),
  patent_medicine: typeStyleEntry('--qh-kind-patent_medicine-node', '#23618E', 'barrel'),
  herbal_piece: typeStyleEntry('--qh-kind-herbal_piece-node', '#477529', 'round-triangle'),
  icd11_code: typeStyleEntry('--qh-kind-icd11_code-node', '#94345B', 'tag'),
  medicinal_property: typeStyleEntry('--qh-kind-medicinal_property-node', '#4B5C56', 'octagon'),
}

// The text list keeps the order edges joined the canvas: hop by hop, each hop in the API's order (spec §6.2).
export function edgeRows(canvas: Canvas) {
  return [...canvas.edges.values()]
    .map(edge => ({ edge, source: canvas.nodes.get(edge.source_id), target: canvas.nodes.get(edge.target_id) }))
}

// What the usage count means for each type: every type receives edges from exactly one kind of source.
const usagePhrases: Partial<Record<string, (n: string) => string>> = {
  herb: n => `收录于 ${n} 首方剂`,
  herbal_piece: n => `用于 ${n} 种中成药`,
  pattern: n => `关联 ${n} 首方剂`,
  text: n => `被 ${n} 个方剂或中药引用`,
  tcm_term: n => `关联 ${n} 种中成药`,
  icd11_code: n => `${n} 种中成药映射到该编码`,
  medicinal_property: n => `${n} 种饮片具有该药性`,
}

export function usageText(node: GraphNode): string {
  const phrase = usagePhrases[node.type]
  return phrase && node.usage != null ? phrase(node.usage.toLocaleString('zh-CN')) : ''
}
