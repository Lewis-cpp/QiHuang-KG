import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { after, test } from 'node:test'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'
import { createServer } from 'vite'

const TEST_DIR = path.dirname(fileURLToPath(import.meta.url))
const FRONTEND_ROOT = process.env.FRONTEND_ROOT
  ? path.resolve(process.env.FRONTEND_ROOT)
  : path.resolve(TEST_DIR, '..')
const SRC_ROOT = path.join(FRONTEND_ROOT, 'src')
const TYPES_PATH = path.join(SRC_ROOT, 'api', 'types.ts')

const server = await createServer({
  root: FRONTEND_ROOT,
  configFile: false,
  server: { middlewareMode: true, hmr: false, ws: false, watch: null },
})
after(() => server.close())

const ENTITY_TYPES = new Set([
  'herb', 'formula', 'pattern', 'text', 'tcm_term',
  'patent_medicine', 'herbal_piece', 'icd11_code', 'medicinal_property',
])
const RELATION_TYPES = new Set([
  'CONTAINS', 'ASSOCIATED_WITH_PATTERN', 'CITED_IN', 'HAS_HERBAL_PIECE',
  'ASSOCIATED_WITH_TERM', 'MAPPED_TO_ICD11', 'HAS_MEDICINAL_PROPERTY',
])
const EVIDENCE_KINDS = new Set([
  'curated', 'bibliographic', 'source_quote', 'auto_extracted', 'rule_inferred',
])
const ROLE_CODES = new Set(['jun', 'chen', 'zuo', 'shi'])
const NATURE_CODES = new Set([
  'very_cold', 'cold', 'slightly_cold', 'cool', 'neutral', 'slightly_warm', 'warm', 'hot',
])
const PRECAUTION_CODES = new Set(['contraindicated', 'avoid', 'caution'])

const SHADOW_ENUM_CODES = new Set([
  ...ENTITY_TYPES,
  ...RELATION_TYPES,
  ...EVIDENCE_KINDS,
  ...ROLE_CODES,
  ...NATURE_CODES,
])

function walkFiles(dir, exts, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) walkFiles(full, exts, out)
    else if (exts.some(ext => entry.name.endsWith(ext))) out.push(full)
  }
  return out.sort()
}

function extractVueBlocks(filePath) {
  const raw = fs.readFileSync(filePath, 'utf8')
  const templates = [...raw.matchAll(/<template\b[^>]*>([\s\S]*?)<\/template>/g)].map(m => m[1])
  const scripts = [...raw.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/g)].map(m => ({
    code: m[1],
    startLine: raw.slice(0, m.index).split('\n').length,
  }))
  return { raw, templates, scripts }
}

function unionLiterals(checker, type) {
  const parts = type.isUnion() ? type.types : [type]
  return new Set(parts.filter(t => t.isStringLiteral()).map(t => t.value))
}

function isNullable(type) {
  const parts = type.isUnion() ? type.types : [type]
  return parts.some(t => (t.flags & ts.TypeFlags.Null) !== 0)
}

function stripNull(checker, type) {
  if (!type.isUnion()) return type
  const kept = type.types.filter(t => (t.flags & ts.TypeFlags.Null) === 0 && (t.flags & ts.TypeFlags.Undefined) === 0)
  return kept.length === 1 ? kept[0] : type
}

test('EA-03: api/types.ts interfaces, nullability, and literal unions match backend schemas', () => {
  const program = ts.createProgram([TYPES_PATH], {
    target: ts.ScriptTarget.ESNext,
    module: ts.ModuleKind.ESNext,
    strict: true,
    strictNullChecks: true,
    noEmit: true,
  })
  const diagnostics = ts.getPreEmitDiagnostics(program)
  assert.equal(
    diagnostics.length,
    0,
    diagnostics.map(d => ts.flattenDiagnosticMessageText(d.messageText, '\n')).join('; '),
  )

  const checker = program.getTypeChecker()
  const sourceFile = program.getSourceFile(TYPES_PATH)
  assert.ok(sourceFile, 'types.ts source file missing')
  const moduleSym = checker.getSymbolAtLocation(sourceFile)
  assert.ok(moduleSym, 'types.ts has no module symbol')
  const exportsMap = new Map(checker.getExportsOfModule(moduleSym).map(s => [s.getName(), s]))

  function inspectInterface(name) {
    const sym = exportsMap.get(name)
    assert.ok(sym, `Missing exported type/interface ${name} in api/types.ts`)
    const declared = checker.getDeclaredTypeOfSymbol(sym)
    const props = new Map()
    for (const prop of declared.getProperties()) {
      const propType = checker.getTypeOfSymbolAtLocation(prop, sourceFile)
      props.set(prop.getName(), {
        optional: (prop.flags & ts.SymbolFlags.Optional) !== 0,
        nullable: isNullable(propType),
        type: propType,
      })
    }
    return { declared, props }
  }

  // Expected exact property sets and nullable fields aligned with backend/schemas.py
  const EXPECTED_SCHEMAS = {
    Node: { keys: ['id', 'type', 'label'], nullable: [] },
    Match: { keys: ['field', 'text'], nullable: [] },
    EntityHit: { keys: ['id', 'type', 'label', 'dataset_id', 'category', 'review_status', 'match'], nullable: ['category', 'match'] },
    EntityPage: { keys: ['items', 'total', 'limit', 'offset', 'build_id'], nullable: [] },
    Alias: { keys: ['name', 'source_record_id', 'field_path'], nullable: [] },
    RelationSummary: { keys: ['relation', 'direction', 'count'], nullable: [] },
    EvidencePreview: { keys: ['id', 'kind', 'field_path', 'excerpt'], nullable: ['excerpt'] },
    EvidenceItem: { keys: ['id', 'kind', 'field_path', 'excerpt', 'source_record_id'], nullable: ['excerpt'] },
    EntityDetail: {
      keys: [
        'id', 'type', 'label', 'dataset', 'category', 'review_status', 'review_status_raw',
        'source_record_id', 'attributes', 'aliases', 'relation_summary',
        'evidence_total', 'evidence_preview', 'same_name_entities', 'build_id',
      ],
      nullable: ['category', 'review_status_raw'],
    },
    EvidencePage: { keys: ['items', 'total', 'limit', 'offset', 'build_id'], nullable: [] },
    NeighborEdge: { keys: ['id', 'relation', 'properties', 'quality_state', 'evidence_ids'], nullable: [] },
    NeighborItem: { keys: ['edge', 'neighbor'], nullable: [] },
    NeighborPage: { keys: ['entity_id', 'relation', 'direction', 'items', 'total', 'limit', 'offset', 'build_id'], nullable: [] },
    Dataset: { keys: ['id', 'title', 'version_label', 'source_url', 'license_statement', 'attribution'], nullable: [] },
    DatasetEntry: { keys: ['id', 'title', 'version_label', 'source_url', 'license_statement', 'attribution', 'counts'], nullable: [] },
    DatasetPage: { keys: ['items', 'total', 'build_id'], nullable: [] },
    SourceRecord: {
      keys: ['id', 'dataset_id', 'filename', 'record_key', 'record_locator', 'file_sha256', 'content', 'content_truncated'],
      nullable: ['content'],
    },
    EvidenceDetail: {
      keys: ['id', 'kind', 'field_path', 'excerpt', 'target', 'raw_value', 'source_record', 'dataset', 'build_id'],
      nullable: ['excerpt'],
    },
    Stats: {
      keys: ['build_id', 'entities', 'edges', 'business_records', 'evidence', 'entity_types', 'relations', 'datasets'],
      nullable: [],
    },
    Health: { keys: ['status', 'services'], nullable: [] },
    RelationEdge: { keys: ['id', 'relation', 'source_id', 'target_id', 'properties', 'quality_state', 'evidence_ids'], nullable: [] },
    RelationPage: {
      keys: ['template', 'entity_id', 'paths', 'nodes', 'edges', 'note', 'pattern_count', 'total', 'limit', 'offset', 'build_id'],
      nullable: ['note', 'pattern_count'],
    },
    GraphNode: { keys: ['id', 'type', 'label', 'category', 'usage'], nullable: ['category'] },
    GraphPage: {
      keys: ['center', 'nodes', 'edges', 'truncated', 'limits', 'relations', 'relation_counts', 'relation_counts_source', 'graph_source', 'build_id'],
      nullable: [],
    },
    FormulaNotes: { keys: ['entity_id', 'patterns', 'herbs', 'build_id'], nullable: [] },
    AICondition: { keys: ['field', 'value', 'entity_id', 'label'], nullable: ['entity_id'] },
    AIChoice: { keys: ['field', 'value', 'items'], nullable: [] },
    AIQueryResult: {
      keys: ['status', 'target_type', 'conditions', 'unsupported', 'candidates', 'suggestions', 'coverage_note', 'results', 'model', 'prompt_version', 'build_id'],
      nullable: ['candidates', 'suggestions', 'coverage_note', 'results', 'model', 'prompt_version'],
    },
    ExplainSentence: { keys: ['text', 'refs', 'citations'], nullable: [] },
    ExplainSection: { keys: ['heading', 'sentences'], nullable: [] },
    AIExplanation: {
      keys: ['status', 'entity_id', 'sections', 'insufficient', 'materials', 'failure', 'attempts', 'model', 'prompt_version', 'usage', 'build_id'],
      nullable: ['failure', 'model'],
    },
    StudyNote: {
      keys: ['id', 'entity_id', 'entity_label', 'entity_type', 'related_entity_id', 'title', 'tag', 'content', 'version', 'created_at', 'updated_at'],
      nullable: ['related_entity_id'],
    },
    StudyTagSummary: {
      keys: ['tag', 'note_count', 'last_updated_at'],
      nullable: ['last_updated_at'],
    },
    StudyNotesPage: {
      keys: ['items', 'total', 'page', 'page_size', 'tag_summary', 'build_id'],
      nullable: [],
    },
    StudySaveResult: {
      keys: ['note', 'graph_synced', 'build_id'],
      nullable: [],
    },
    StudyDeleteResult: {
      keys: ['deleted_id', 'graph_synced', 'build_id'],
      nullable: [],
    },
    StudyAuditItem: {
      keys: ['audit_id', 'note_id', 'entity_id', 'action', 'old_title', 'new_title', 'changed_at'],
      nullable: ['old_title', 'new_title'],
    },
    StudyAuditPage: {
      keys: ['items', 'build_id'],
      nullable: [],
    },
    StudyRelatedItem: {
      keys: ['note', 'relation', 'source_id'],
      nullable: [],
    },
    StudyRelatedPage: {
      keys: ['items', 'build_id'],
      nullable: [],
    },
  }

  for (const [ifaceName, spec] of Object.entries(EXPECTED_SCHEMAS)) {
    const { props } = inspectInterface(ifaceName)
    assert.deepEqual([...props.keys()].sort(), [...spec.keys].sort(), `${ifaceName} property mismatch`)
    const actualNullable = [...props.entries()].filter(([, v]) => v.nullable).map(([k]) => k).sort()
    assert.deepEqual(actualNullable, [...spec.nullable].sort(), `${ifaceName} nullable property mismatch`)
  }

  // Verify AIExplanation.usage matches backend `list[dict[str, Any] | None]` (array elements may be null).
  const aiExp = inspectInterface('AIExplanation')
  const usageProp = aiExp.props.get('usage')
  const usageArrayType = stripNull(checker, usageProp.type)
  const elemType = checker.getIndexTypeOfType(usageArrayType, ts.IndexKind.Number)
  assert.ok(elemType && isNullable(elemType), 'AIExplanation.usage element type must allow `null` (list[dict | None])')

  // Verify key literal unions
  const directionType = checker.getDeclaredTypeOfSymbol(exportsMap.get('Direction'))
  assert.deepEqual(unionLiterals(checker, directionType), new Set(['in', 'out']))
  const aiStatusType = checker.getDeclaredTypeOfSymbol(exportsMap.get('AIStatus'))
  assert.deepEqual(unionLiterals(checker, aiStatusType), new Set(['ok', 'ambiguous', 'unresolved', 'unsupported']))
  assert.deepEqual(unionLiterals(checker, aiExp.props.get('status').type), new Set(['ok', 'explanation_unavailable']))
  const graphPage = inspectInterface('GraphPage')
  assert.deepEqual(unionLiterals(checker, graphPage.props.get('graph_source').type), new Set(['neo4j']))
})

test('EA-02: frontend vocabulary modules cover all canonical domain enums', async () => {
  const labels = await server.ssrLoadModule('/src/labels.ts')
  const fieldLabels = await server.ssrLoadModule('/src/fieldLabels.ts')
  const graph = await server.ssrLoadModule('/src/graph.ts')

  assert.deepEqual(new Set(Object.keys(labels.typeNames)), ENTITY_TYPES)
  assert.deepEqual(new Set(Object.keys(fieldLabels.fieldLabels)), ENTITY_TYPES)
  assert.deepEqual(new Set(Object.keys(graph.typeStyles)), ENTITY_TYPES)

  assert.deepEqual(new Set(Object.keys(labels.relationNames)), RELATION_TYPES)
  assert.deepEqual(new Set(labels.relationSections.map(s => s.relation)), RELATION_TYPES)
  assert.deepEqual(new Set(Object.keys(graph.relationStyles)), RELATION_TYPES)

  assert.deepEqual(new Set(Object.keys(labels.evidenceKinds)), EVIDENCE_KINDS)
  assert.deepEqual(new Set(Object.keys(labels.roleNames)), ROLE_CODES)
  const natureKeys = new Set(Object.keys(fieldLabels.valueLabels.nature))
  for (const code of NATURE_CODES) {
    assert.ok(natureKeys.has(code), `fieldLabels.valueLabels.nature missing canonical code: ${code}`)
  }

  // Precaution status SSOT check (contraindicated / avoid / caution -> 禁用 / 忌用 / 慎用)
  const precautionMap =
    fieldLabels.precautionStatuses ??
    fieldLabels.valueLabels?.precautionStatuses ??
    fieldLabels.valueLabels?.status
  assert.deepEqual(
    precautionMap,
    { contraindicated: '禁用', avoid: '忌用', caution: '慎用' },
    'fieldLabels.ts must export canonical precaution status labels',
  )
})

test('EA-01/EA-02/EA-06: Vue/TS AST guards (no shadow dicts, no v-html/innerHTML, single API channel, clean layering)', () => {
  const allFiles = walkFiles(SRC_ROOT, ['.ts', '.vue'])
  const clientFile = path.join(SRC_ROOT, 'api', 'client.ts')
  const coreTsFiles = new Set([
    path.join(SRC_ROOT, 'api', 'client.ts'),
    path.join(SRC_ROOT, 'api', 'types.ts'),
    path.join(SRC_ROOT, 'labels.ts'),
    path.join(SRC_ROOT, 'fieldLabels.ts'),
    path.join(SRC_ROOT, 'attributes.ts'),
    path.join(SRC_ROOT, 'graph.ts'),
  ])

  const problems = []

  for (const filePath of allFiles) {
    const rel = path.relative(FRONTEND_ROOT, filePath)
    const isVue = filePath.endsWith('.vue')
    const isComponent = rel.startsWith('src/components/')
    const isCoreTs = coreTsFiles.has(filePath)

    const blocks = isVue
      ? extractVueBlocks(filePath)
      : { raw: fs.readFileSync(filePath, 'utf8'), templates: [], scripts: [{ code: fs.readFileSync(filePath, 'utf8'), startLine: 1 }] }

    // 1. Template XSS guard: forbid v-html
    for (const tpl of blocks.templates) {
      if (/\bv-html\b/.test(tpl)) {
        problems.push(`${rel}: forbidden v-html directive in <template>`)
      }
    }

    // 2. Parse each TS / <script> block with TypeScript AST
    for (const { code, startLine } of blocks.scripts) {
      const sf = ts.createSourceFile(rel, code, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TS)
      const lineOf = node => startLine + sf.getLineAndCharacterOfPosition(node.getStart(sf)).line

      function visit(node) {
        // Layering guards on imports
        if (ts.isImportDeclaration(node) && ts.isStringLiteral(node.moduleSpecifier)) {
          const spec = node.moduleSpecifier.text
          if (isCoreTs && (/\/views\//.test(spec) || /\/components\//.test(spec) || spec.endsWith('App.vue'))) {
            problems.push(`${rel}:${lineOf(node)}: core TS module must not import UI layer (${spec})`)
          }
          if (isComponent && /\/views\//.test(spec)) {
            problems.push(`${rel}:${lineOf(node)}: component must not import view (${spec})`)
          }
        }

        // DOM XSS property guard
        if (ts.isPropertyAccessExpression(node)) {
          const prop = node.name.text
          if (prop === 'innerHTML' || prop === 'outerHTML' || prop === 'insertAdjacentHTML') {
            problems.push(`${rel}:${lineOf(node)}: forbidden DOM HTML sink .${prop}`)
          }
        }

        // Canonical API channel & storage ownership guard (only src/api/client.ts may touch fetch / sessionStorage)
        if (filePath !== clientFile) {
          if (ts.isCallExpression(node)) {
            const callee = node.expression
            const isBareFetch =
              (ts.isIdentifier(callee) && callee.text === 'fetch') ||
              (ts.isPropertyAccessExpression(callee) &&
                ts.isIdentifier(callee.expression) &&
                (callee.expression.text === 'window' || callee.expression.text === 'globalThis') &&
                callee.name.text === 'fetch')
            if (isBareFetch) {
              problems.push(`${rel}:${lineOf(node)}: raw fetch() outside api/client.ts`)
            }
            // Enforce useHealth() composable in .vue files instead of duplicate get('/health') calls
            if (
              isVue &&
              ts.isIdentifier(callee) &&
              callee.text === 'get' &&
              node.arguments.length > 0 &&
              ts.isStringLiteral(node.arguments[0]) &&
              node.arguments[0].text === '/health'
            ) {
              problems.push(`${rel}:${lineOf(node)}: direct get('/health') in .vue; use shared useHealth() composable`)
            }
          }
          if (ts.isNewExpression(node) && ts.isIdentifier(node.expression) && node.expression.text === 'XMLHttpRequest') {
            problems.push(`${rel}:${lineOf(node)}: forbidden XMLHttpRequest outside api/client.ts`)
          }
          if (ts.isIdentifier(node) && node.text === 'sessionStorage') {
            problems.push(`${rel}:${lineOf(node)}: direct sessionStorage access outside api/client.ts`)
          }
        }

        // Shadow domain enum dictionary guard inside .vue files
        if (isVue && ts.isObjectLiteralExpression(node)) {
          const propNames = node.properties
            .filter(p => ts.isPropertyAssignment(p) || ts.isShorthandPropertyAssignment(p))
            .map(p => {
              if (!p.name) return ''
              if (ts.isIdentifier(p.name) || ts.isStringLiteral(p.name)) return p.name.text
              return ''
            })
            .filter(Boolean)
          const shadowHits = propNames.filter(k => SHADOW_ENUM_CODES.has(k))
          const precautionHits = propNames.filter(k => PRECAUTION_CODES.has(k))
          if (shadowHits.length >= 4) {
            problems.push(`${rel}:${lineOf(node)}: shadow domain vocabulary dictionary (${shadowHits.slice(0, 5).join(', ')}) — import from labels.ts / fieldLabels.ts`)
          }
          if (precautionHits.length >= 3) {
            problems.push(`${rel}:${lineOf(node)}: private precaution status dictionary (${precautionHits.join(', ')}) — import from fieldLabels.ts`)
          }
        }

        ts.forEachChild(node, visit)
      }

      visit(sf)
    }
  }

  assert.deepEqual(problems, [], `Frontend architectural contract violations:\n  - ${problems.join('\n  - ')}`)
})

test('style.css hygiene: zero dead class selectors, zero unused CSS tokens, and scoped SFC styles only', async () => {
  const stylePath = path.join(SRC_ROOT, 'style.css')
  const indexPath = path.join(FRONTEND_ROOT, 'index.html')
  const vueFiles = walkFiles(SRC_ROOT, ['.vue'])
  const tsFiles = walkFiles(SRC_ROOT, ['.ts'])
  const labels = await server.ssrLoadModule('/src/labels.ts')

  // Every <style> block inside .vue files must be `scoped`; style.css owns all global tokens and primitives.
  const vueWithUnscopedStyle = vueFiles
    .filter(f => /<style(?![^>]*\bscoped\b)[^>]*>/i.test(fs.readFileSync(f, 'utf8')))
    .map(f => path.relative(FRONTEND_ROOT, f))
  assert.deepEqual(
    vueWithUnscopedStyle,
    [],
    `Unscoped <style> blocks found in .vue files: ${vueWithUnscopedStyle.join(', ')}`,
  )

  const styleRaw = fs.readFileSync(stylePath, 'utf8')
  let css = styleRaw.replace(/\/\*[\s\S]*?\*\//g, '')
  while (/@(?:media|supports|keyframes)[^{]+\{(?:[^{}]|\{[^{}]*\})*\}/.test(css)) {
    css = css.replace(/@(?:media|supports|keyframes)[^{]+\{((?:[^{}]|\{[^{}]*\})*)\}/g, '$1')
  }

  const tokenCorpus = [
    styleRaw,
    fs.readFileSync(indexPath, 'utf8'),
    ...vueFiles.map(f => fs.readFileSync(f, 'utf8')),
    ...tsFiles.map(f => fs.readFileSync(f, 'utf8')),
  ].join('\n')
  const definedVars = new Set([...css.matchAll(/(--[a-zA-Z0-9_-]+)\s*:/g)].map(m => m[1]))
  const usedVars = new Set([
    ...[...tokenCorpus.matchAll(/var\(\s*(--[a-zA-Z0-9_-]+)/g)].map(m => m[1]),
    ...[...tokenCorpus.matchAll(/['"](--[a-zA-Z0-9_-]+)['"]/g)].map(m => m[1]),
  ])
  assert.ok(definedVars.size >= 25, 'Expected semantic CSS custom properties in :root')
  const unusedVars = [...definedVars].filter(v => !usedVars.has(v)).sort()
  assert.deepEqual(unusedVars, [], `Unused CSS custom properties in style.css: ${unusedVars.join(', ')}`)

  const cssClasses = new Set()
  for (const rule of css.matchAll(/([^{}]+)\{[^{}]*\}/g)) {
    for (const cls of rule[1].matchAll(/\.([a-zA-Z_-][a-zA-Z0-9_-]*)/g)) {
      cssClasses.add(cls[1])
    }
  }
  assert.ok(cssClasses.size >= 80, 'Expected full application class selector set in style.css')

  const templateCorpus = [indexPath, ...vueFiles].map(f => fs.readFileSync(f, 'utf8')).join('\n')
  // StatsView / AIQueryView bind `:class="['state', status]"` from serviceStates keys (ready / verified / unavailable / ...).
  const dynamicStatusClasses = new Set(Object.keys(labels.serviceStates))

  const deadClasses = [...cssClasses]
    .filter(cls => {
      if (dynamicStatusClasses.has(cls)) return false
      const escaped = cls.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
      return !new RegExp(`(?<![a-zA-Z0-9_-])${escaped}(?![a-zA-Z0-9_-])`).test(templateCorpus)
    })
    .sort()
  assert.deepEqual(deadClasses, [], `Dead CSS class selectors in style.css: ${deadClasses.join(', ')}`)
})
