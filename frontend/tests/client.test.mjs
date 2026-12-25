import assert from 'node:assert/strict'
import { after, afterEach, beforeEach, mock, test } from 'node:test'
import vue from '@vitejs/plugin-vue'
import { createServer } from 'vite'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'

const server = await createServer({
  configFile: false,
  plugins: [vue()],
  server: { middlewareMode: true, hmr: false, watch: null },
})
after(() => server.close())
const client = await server.ssrLoadModule('/src/api/client.ts')
const labels = await server.ssrLoadModule('/src/labels.ts')
const fieldLabels = await server.ssrLoadModule('/src/fieldLabels.ts')
const AttributeValue = (await server.ssrLoadModule('/src/components/AttributeValue.vue')).default
const StateView = (await server.ssrLoadModule('/src/components/StateView.vue')).default
const BUILD_A = 'a'.repeat(64)
const BUILD_B = 'b'.repeat(64)

beforeEach(() => {
  client.forgetBuild()
  client.snapshotChanged.value = false
})
afterEach(() => mock.restoreAll())

for (const first of ['/stats', '/datasets']) {
  test(`rejects the other batch when ${first} responds first`, async () => {
    const pending = new Map()
    mock.method(globalThis, 'fetch', url => new Promise(resolve => pending.set(url, resolve)))
    const requests = {
      '/stats': client.get('/stats', {}, { pinBuild: false }),
      '/datasets': client.get('/datasets'),
    }
    const second = first === '/stats' ? '/datasets' : '/stats'
    pending.get(`/api/v1${first}`)(Response.json({ build_id: BUILD_A }))
    assert.deepEqual(await requests[first], { build_id: BUILD_A })

    const rejected = assert.rejects(requests[second], { status: 409, code: 'snapshot_changed' })
    pending.get(`/api/v1${second}`)(Response.json({ build_id: BUILD_B }))
    await rejected
    assert.equal(client.storedBuild(), BUILD_A)
    assert.equal(client.snapshotChanged.value, true)
  })
}

test('accepts the same batch and omits the query parameter only for unpinned requests', async () => {
  const urls = []
  mock.method(globalThis, 'fetch', async url => {
    urls.push(url)
    return Response.json({ build_id: BUILD_A })
  })
  await client.get('/stats', {}, { pinBuild: false })
  await client.get('/datasets')
  await client.get('/stats', {}, { pinBuild: false })
  assert.deepEqual(urls, ['/api/v1/stats', `/api/v1/datasets?build_id=${BUILD_A}`, '/api/v1/stats'])
  assert.equal(client.storedBuild(), BUILD_A)
  assert.equal(client.snapshotChanged.value, false)
})

test('keeps an accepted health response without a top-level batch', async () => {
  client.rememberBuild(BUILD_A)
  const health = { status: 'unavailable', services: { database: { status: 'unavailable' } } }
  mock.method(globalThis, 'fetch', async () => Response.json(health, { status: 503 }))
  assert.deepEqual(await client.get('/health', {}, { pinBuild: false, acceptStatus: [503] }), health)
  assert.equal(client.storedBuild(), BUILD_A)
  assert.equal(client.snapshotChanged.value, false)
})

test('keeps the existing server-side snapshot error behavior', async () => {
  client.rememberBuild(BUILD_A)
  mock.method(globalThis, 'fetch', async () => Response.json({
    error: { code: 'snapshot_changed', message: '数据批次已更新，请刷新后重试' },
  }, { status: 409 }))
  await assert.rejects(client.get('/datasets'), { status: 409, code: 'snapshot_changed' })
  assert.equal(client.storedBuild(), BUILD_A)
  assert.equal(client.snapshotChanged.value, true)
})

test('repeats array parameters and skips empty arrays', async () => {
  const urls = []
  mock.method(globalThis, 'fetch', async url => {
    urls.push(url)
    return Response.json({ build_id: BUILD_A })
  })
  await client.get('/graph', { center: 'x', relation: ['CONTAINS', 'CITED_IN'] }, { pinBuild: false })
  await client.get('/graph', { center: 'x', relation: [] }, { pinBuild: false })
  assert.deepEqual(urls, ['/api/v1/graph?center=x&relation=CONTAINS&relation=CITED_IN', '/api/v1/graph?center=x'])
})

test('post sends JSON with the pinned batch in the body and keeps model error codes', async () => {
  const sent = []
  mock.method(globalThis, 'fetch', async (url, init) => {
    sent.push({ url, init })
    return sent.length === 1
      ? Response.json({ build_id: BUILD_A, status: 'ok' })
      : Response.json({ error: { code: 'model_invalid_response', message: '模型响应不符合 JSON 接口约定' } }, { status: 502 })
  })
  assert.deepEqual(await client.post('/ai/query', { question: '含甘草的补益剂' }), { build_id: BUILD_A, status: 'ok' })
  assert.deepEqual(JSON.parse(sent[0].init.body), { question: '含甘草的补益剂' })
  await assert.rejects(client.post('/ai/query', { question: 'x' }), { status: 502, code: 'model_invalid_response' })
  assert.equal(sent[1].url, '/api/v1/ai/query')
  assert.equal(sent[1].init.method, 'POST')
  assert.deepEqual(JSON.parse(sent[1].init.body), { question: 'x', build_id: BUILD_A })
})

test('put and del attach pinned build_id in body and query respectively', async () => {
  client.rememberBuild(BUILD_A)
  const sent = []
  mock.method(globalThis, 'fetch', async (url, init) => {
    sent.push({ url, init })
    return Response.json({ build_id: BUILD_A, ok: true })
  })
  await client.put('/study/notes/11111111-1111-4111-8111-111111111111', { title: 't', version: 1 })
  await client.del('/study/notes/11111111-1111-4111-8111-111111111111', { version: 2 })
  assert.equal(sent[0].init.method, 'PUT')
  assert.deepEqual(JSON.parse(sent[0].init.body), { title: 't', version: 1, build_id: BUILD_A })
  assert.equal(sent[1].init.method, 'DELETE')
  assert.equal(sent[1].url, `/api/v1/study/notes/11111111-1111-4111-8111-111111111111?version=2&build_id=${BUILD_A}`)
})

test('parameterized useLoader forwards arguments, aborts superseded calls, and ignores stale results', async () => {
  const calls = []
  const loader = client.useLoader((signal, id) => new Promise((resolve, reject) => {
    calls.push({ id, signal, resolve, reject })
  }))

  const first = loader.load('node-1')
  assert.equal(loader.loading.value, true)
  assert.equal(calls[0].id, 'node-1')
  assert.equal(calls[0].signal.aborted, false)

  const second = loader.load('node-2')
  assert.equal(calls[0].signal.aborted, true)
  assert.equal(calls[1].id, 'node-2')

  calls[0].resolve({ id: 'stale' })
  assert.equal(await first, null)
  assert.equal(loader.data.value, null)
  assert.equal(loader.loading.value, true)

  calls[1].resolve({ id: 'fresh' })
  assert.deepEqual(await second, { id: 'fresh' })
  assert.deepEqual(loader.data.value, { id: 'fresh' })
  assert.equal(loader.loading.value, false)

  const third = loader.load('node-3')
  loader.cancel()
  assert.equal(calls[2].signal.aborted, true)
  assert.equal(loader.loading.value, false)
  calls[2].reject(new Error('late error'))
  assert.equal(await third, null)
  assert.equal(loader.error.value, null)
})

test('useHealth tracks initial, verified, unverified, and network-failed model states accurately', async () => {
  let responder = () => Promise.resolve(Response.json({
    status: 'degraded',
    services: {
      database: { status: 'ready' },
      neo4j: { status: 'ready', projection: 'full' },
      model: { status: 'not_verified', message: '已配置，尚未完成真实调用验证' },
    },
  }))
  mock.method(globalThis, 'fetch', () => responder())

  const health = client.useHealth()
  assert.equal(health.modelStatus.value, null)
  assert.equal(health.modelReady.value, false)

  await health.load()
  assert.equal(health.modelStatus.value, 'not_verified')
  assert.equal(health.modelReady.value, false)
  assert.equal(health.modelService.value?.message, '已配置，尚未完成真实调用验证')

  responder = () => Promise.resolve(Response.json({
    status: 'ready',
    services: {
      database: { status: 'ready' },
      neo4j: { status: 'ready', projection: 'full' },
      model: { status: 'verified', message: '最近一次真实调用通过；健康检查不会调用模型' },
    },
  }))
  await health.load()
  assert.equal(health.modelStatus.value, 'verified')
  assert.equal(health.modelReady.value, true)

  responder = () => Promise.reject(new TypeError('Failed to fetch'))
  await health.load()
  assert.equal(health.data.value, null)
  assert.equal(health.error.value?.code, 'network_error')
  assert.equal(health.modelStatus.value, null)
  assert.equal(health.modelReady.value, false)
})

test('vocabulary SSOT derives relationNames, covers 5 evidence kinds, and formats edge claims', () => {
  assert.deepEqual(
    Object.keys(labels.relationNames),
    labels.relationSections.map(s => s.relation),
  )
  assert.deepEqual(
    Object.keys(labels.evidenceKinds).sort(),
    ['auto_extracted', 'bibliographic', 'curated', 'rule_inferred', 'source_quote'],
  )
  assert.equal(fieldLabels.valueLabels.category.contraindicated, '禁用')
  assert.equal(fieldLabels.valueLabels.category.avoid, '忌用')
  assert.equal(fieldLabels.valueLabels.category.caution, '慎用')
  assert.equal(labels.formatEdgeProperty('role', 'jun'), '君')
  assert.equal(labels.formatEdgeProperty('position', 0), '1')
  assert.equal(labels.formatPosition(0, 'target_id_order'), '—')
})

test('AttributeValue translates nested precaution categories and preserves non-precaution categories', async () => {
  const precautionHtml = await renderToString(createSSRApp({
    render: () => h(AttributeValue, {
      field: 'pregnancy',
      value: { category: 'contraindicated', note_zh: '孕妇禁用', note_en: 'Contraindicated in pregnancy' },
    }),
  }))
  assert.match(precautionHtml, /禁用/)
  assert.match(precautionHtml, /孕妇禁用/)
  assert.doesNotMatch(precautionHtml, /contraindicated/)

  const constituentHtml = await renderToString(createSSRApp({
    render: () => h(AttributeValue, {
      field: 'active_constituents',
      value: [{ name: '甘草酸', category: 'triterpenoid saponin' }],
    }),
  }))
  assert.match(constituentHtml, /triterpenoid saponin/)
})

test('StateView suppresses duplicate role="alert" on 409 snapshot errors while keeping 503 alerts', async () => {
  const renderState = props => {
    const app = createSSRApp({ render: () => h(StateView, props) })
    app.component('RouterLink', (_, { slots }) => slots.default?.())
    return renderToString(app)
  }

  const snapshotHtml = await renderState({
    loading: false,
    error: new client.ApiError(409, 'snapshot_changed', '数据批次已更新，请刷新后重试'),
  })
  assert.match(snapshotHtml, /数据已更新到新批次/)
  assert.doesNotMatch(snapshotHtml, /role="alert"/)

  const unavailableHtml = await renderState({
    loading: false,
    error: new client.ApiError(503, 'database_unavailable', '关系数据库暂时不可用'),
  })
  assert.match(unavailableHtml, /role="alert"/)
  assert.match(unavailableHtml, /重试/)
})

