<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { del, get, post, put, storedBuild, toApiError, useLoader } from '../api/client'
import type {
  EntityDetail,
  EntityHit,
  EntityPage,
  StudyAuditPage,
  StudyDeleteResult,
  StudyNote,
  StudyNotesPage,
  StudyRelatedPage,
  StudySaveResult,
  StudyTag,
} from '../api/types'
import { label, relationNames, setTitle, typeNames } from '../labels'
import StateView from '../components/StateView.vue'

const STUDY_TAGS: StudyTag[] = ['配伍心得', '功效记忆', '易混鉴别', '疑难勘误', '其他']
const ACTION_LABELS: Record<string, string> = { INSERT: '新建', UPDATE: '编辑', DELETE: '删除' }
const PAGE_SIZE = 20

const route = useRoute()
const router = useRouter()
setTitle('学习笔记')

const filterEntityId = ref<string>('')
const filterEntityLabel = ref<string>('')
const filterTag = ref<StudyTag | ''>('')
const filterQ = ref<string>('')
const page = ref<number>(1)

// Form state
const editingId = ref<string | null>(null)
const editingVersion = ref<number>(1)
const formEntityId = ref<string>('')
const formEntityLabel = ref<string>('')
const formRelatedId = ref<string>('')
const formRelatedLabel = ref<string>('')
const formTitle = ref<string>('')
const formTag = ref<StudyTag>('配伍心得')
const formContent = ref<string>('')

// Entity search pickers (reusing GET /entities)
const mainSearchQuery = ref('')
const mainSearchHits = ref<EntityHit[]>([])
const relSearchQuery = ref('')
const relSearchHits = ref<EntityHit[]>([])

// Action feedback & modals
const submitting = ref(false)
const statusMessage = ref<string>('')
const statusTone = ref<'info' | 'warning' | 'error'>('info')
const conflictWarning = ref<string>('')
const pendingDelete = ref<StudyNote | null>(null)
const auditFilterNoteId = ref<string>('')

const notesLoader = useLoader(signal =>
  get<StudyNotesPage>('/study/notes', {
    entity_id: filterEntityId.value || undefined,
    tag: filterTag.value || undefined,
    q: filterQ.value.trim() || undefined,
    page: page.value,
    page_size: PAGE_SIZE,
  }, { signal }),
)

const auditLoader = useLoader(signal =>
  get<StudyAuditPage>('/study/audit', {
    note_id: auditFilterNoteId.value || undefined,
    limit: 20,
  }, { signal }),
)

const relatedLoader = useLoader((signal, entityId: string) =>
  get<StudyRelatedPage>('/study/related', { entity_id: entityId, limit: 20 }, { signal }),
)

const activeRelatedEntityId = computed(() => filterEntityId.value || formEntityId.value)

const fullTagSummary = computed(() => {
  const counts = new Map<string, { note_count: number; last_updated_at: string | null }>()
  for (const row of notesLoader.data.value?.tag_summary ?? []) {
    counts.set(row.tag, { note_count: row.note_count, last_updated_at: row.last_updated_at })
  }
  return STUDY_TAGS.map(tag => ({
    tag,
    note_count: counts.get(tag)?.note_count ?? 0,
    last_updated_at: counts.get(tag)?.last_updated_at ?? null,
  }))
})

const totalPages = computed(() => Math.max(1, Math.ceil((notesLoader.data.value?.total ?? 0) / PAGE_SIZE)))

function formatTime(iso: string | null): string {
  if (!iso) return '—'
  const dt = new Date(iso)
  return Number.isNaN(dt.getTime()) ? iso : dt.toLocaleString('zh-CN', { hour12: false })
}

async function ensureBuildPinned(): Promise<string | null> {
  if (storedBuild()) return storedBuild()
  try {
    const res = await get<{ build_id: string }>('/stats', {}, { pinBuild: false })
    return res.build_id
  } catch {
    return null
  }
}

async function refreshAll() {
  await Promise.all([
    notesLoader.load(),
    auditLoader.load(),
    activeRelatedEntityId.value ? relatedLoader.load(activeRelatedEntityId.value) : Promise.resolve(null),
  ])
}

async function prefillEntity(entityId: string) {
  filterEntityId.value = entityId
  formEntityId.value = entityId
  try {
    const detail = await get<EntityDetail>(`/entities/${encodeURIComponent(entityId)}`)
    filterEntityLabel.value = detail.label
    formEntityLabel.value = detail.label
  } catch {
    filterEntityLabel.value = entityId
    formEntityLabel.value = entityId
  }
}

async function searchEntities(queryText: string, target: 'main' | 'related') {
  const q = queryText.trim()
  if (!q) {
    if (target === 'main') mainSearchHits.value = []
    else relSearchHits.value = []
    return
  }
  try {
    const res = await get<EntityPage>('/entities', { q, limit: 8 })
    if (target === 'main') mainSearchHits.value = res.items
    else relSearchHits.value = res.items
  } catch {
    if (target === 'main') mainSearchHits.value = []
    else relSearchHits.value = []
  }
}

function pickMainEntity(hit: EntityHit) {
  formEntityId.value = hit.id
  formEntityLabel.value = hit.label
  mainSearchQuery.value = ''
  mainSearchHits.value = []
}

function pickRelatedEntity(hit: EntityHit) {
  formRelatedId.value = hit.id
  formRelatedLabel.value = hit.label
  relSearchQuery.value = ''
  relSearchHits.value = []
}

function resetForm() {
  editingId.value = null
  editingVersion.value = 1
  formEntityId.value = filterEntityId.value
  formEntityLabel.value = filterEntityLabel.value
  formRelatedId.value = ''
  formRelatedLabel.value = ''
  formTitle.value = ''
  formTag.value = '配伍心得'
  formContent.value = ''
  conflictWarning.value = ''
}

function startEdit(note: StudyNote) {
  editingId.value = note.id
  editingVersion.value = note.version
  formEntityId.value = note.entity_id
  formEntityLabel.value = note.entity_label
  formRelatedId.value = note.related_entity_id ?? ''
  formRelatedLabel.value = note.related_entity_id ?? ''
  formTitle.value = note.title
  formTag.value = note.tag
  formContent.value = note.content
  conflictWarning.value = ''
  statusMessage.value = ''
}

async function submitForm() {
  if (submitting.value) return
  conflictWarning.value = ''
  statusMessage.value = ''

  if (!formEntityId.value) {
    statusTone.value = 'error'
    statusMessage.value = '请先检索并选择一条主实体。'
    return
  }
  if (!formTitle.value.trim() || !formContent.value.trim()) {
    statusTone.value = 'error'
    statusMessage.value = '请填写笔记标题和正文。'
    return
  }

  submitting.value = true
  try {
    const buildId = await ensureBuildPinned()
    if (!buildId) {
      statusTone.value = 'error'
      statusMessage.value = '尚未获取到当前数据批次，请稍后重试。'
      return
    }
    const payload = {
      build_id: buildId,
      entity_id: formEntityId.value,
      related_entity_id: formRelatedId.value || null,
      title: formTitle.value.trim(),
      tag: formTag.value,
      content: formContent.value.trim(),
    }
    let result: StudySaveResult
    if (editingId.value) {
      result = await put<StudySaveResult>(
        `/study/notes/${encodeURIComponent(editingId.value)}`,
        { ...payload, version: editingVersion.value },
      )
    } else {
      result = await post<StudySaveResult>('/study/notes', payload)
    }
    if (result.graph_synced) {
      statusTone.value = 'info'
      statusMessage.value = editingId.value ? '笔记已更新并同步到图谱。' : '笔记已保存并同步到图谱。'
    } else {
      statusTone.value = 'warning'
      statusMessage.value = '笔记已保存，图谱待同步。'
    }
    resetForm()
    await refreshAll()
  } catch (err) {
    const apiErr = toApiError(err)
    if (apiErr.code === 'note_conflict') {
      conflictWarning.value = '该笔记已被其他操作更新，当前草稿已保留。请点击“重新加载列表”核对最新版本后再保存。'
      statusTone.value = 'warning'
      statusMessage.value = apiErr.message
    } else if (apiErr.code === 'note_not_found') {
      statusTone.value = 'error'
      statusMessage.value = '笔记已不存在，正在刷新列表。'
      resetForm()
      await refreshAll()
    } else {
      statusTone.value = 'error'
      statusMessage.value = apiErr.message
    }
  } finally {
    submitting.value = false
  }
}

async function confirmDelete() {
  const target = pendingDelete.value
  if (!target || submitting.value) return
  submitting.value = true
  statusMessage.value = ''
  try {
    const buildId = await ensureBuildPinned()
    if (!buildId) {
      statusTone.value = 'error'
      statusMessage.value = '尚未获取到当前数据批次，请稍后重试。'
      return
    }
    const res = await del<StudyDeleteResult>(`/study/notes/${encodeURIComponent(target.id)}`, {
      version: target.version,
      build_id: buildId,
    })
    if (editingId.value === target.id) resetForm()
    pendingDelete.value = null
    if (res.graph_synced) {
      statusTone.value = 'info'
      statusMessage.value = '笔记已删除并同步清理图谱节点，审计记录已保留标题。'
    } else {
      statusTone.value = 'warning'
      statusMessage.value = '笔记已删除，图谱待同步。'
    }
    await refreshAll()
  } catch (err) {
    const apiErr = toApiError(err)
    statusTone.value = 'error'
    statusMessage.value = apiErr.message
    if (apiErr.code === 'note_not_found' || apiErr.code === 'note_conflict') {
      pendingDelete.value = null
      await refreshAll()
    }
  } finally {
    submitting.value = false
  }
}

function clearEntityFilter() {
  filterEntityId.value = ''
  filterEntityLabel.value = ''
  page.value = 1
  void router.replace({ path: '/notes' })
  void refreshAll()
}

function applyFilters() {
  page.value = 1
  void notesLoader.load()
}

function toggleTagFilter(tag: StudyTag) {
  filterTag.value = filterTag.value === tag ? '' : tag
  page.value = 1
  void notesLoader.load()
}

function changePage(nextPage: number) {
  page.value = Math.min(totalPages.value, Math.max(1, nextPage))
  void notesLoader.load()
}

watch(activeRelatedEntityId, eid => {
  if (eid) void relatedLoader.load(eid)
  else relatedLoader.cancel()
})

watch(() => route.query.entity_id, async nextId => {
  if (typeof nextId === 'string' && nextId && nextId !== filterEntityId.value) {
    await prefillEntity(nextId)
    page.value = 1
    await refreshAll()
  }
})

onMounted(async () => {
  const qEntity = route.query.entity_id
  if (typeof qEntity === 'string' && qEntity) {
    await prefillEntity(qEntity)
  }
  await refreshAll()
})
</script>

<template>
  <section class="study-page">
    <header class="page-header folio" data-plate="study">
      <span class="folio-kicker">共享学习工作区 · 笔记与知识标注</span>
      <div class="page-header__main">
        <h1 tabindex="-1">学习笔记</h1>
      </div>
      <p class="study-lead">
        记录方剂与药材学习心得，由关系库触发器自动留存审计记录，并通过 Neo4j 一跳关系发现相邻实体的关联笔记。
      </p>
    </header>

    <div
      v-if="statusMessage"
      class="study-status"
      :class="`is-${statusTone}`"
      role="status"
      aria-live="polite"
    >
      <span>{{ statusMessage }}</span>
      <button v-if="conflictWarning" type="button" class="ghost-button" @click="refreshAll">
        重新加载列表
      </button>
    </div>

    <div class="study-grid">
      <!-- Left column: summary, filter, editor form, paginated notes -->
      <div class="study-main">
        <section class="panel" aria-labelledby="tag-summary-heading">
          <h2 id="tag-summary-heading" class="study-heading">标签统计</h2>
          <div class="tag-summary-row">
            <button
              v-for="item in fullTagSummary"
              :key="item.tag"
              type="button"
              class="tag-pill"
              :class="{ active: filterTag === item.tag }"
              :aria-pressed="filterTag === item.tag"
              @click="toggleTagFilter(item.tag)"
            >
              <span>{{ item.tag }}</span>
              <strong>{{ item.note_count }}</strong>
            </button>
          </div>
        </section>

        <section class="panel" aria-labelledby="note-form-heading">
          <div class="study-heading-row">
            <h2 id="note-form-heading" class="study-heading">
              {{ editingId ? `编辑笔记（版本 v${editingVersion}）` : '新建学习笔记' }}
            </h2>
            <button v-if="editingId" type="button" class="ghost-button" @click="resetForm">取消编辑</button>
          </div>

          <p v-if="conflictWarning" class="conflict-box" role="alert">{{ conflictWarning }}</p>

          <form class="note-form" @submit.prevent="submitForm">
            <div class="form-row">
              <label for="main-entity-search">主实体（必选）</label>
              <div class="entity-picked" v-if="formEntityId">
                <span>已选：<strong>{{ formEntityLabel || formEntityId }}</strong></span>
                <button type="button" class="ghost-button" @click="formEntityId = ''; formEntityLabel = ''">清除</button>
              </div>
              <div class="picker-bar">
                <input
                  id="main-entity-search"
                  v-model="mainSearchQuery"
                  type="search"
                  maxlength="100"
                  placeholder="输入方剂、药材或证候名称搜索…"
                  @keyup.enter.prevent="searchEntities(mainSearchQuery, 'main')"
                />
                <button type="button" class="ghost-button" @click="searchEntities(mainSearchQuery, 'main')">检索实体</button>
              </div>
              <ul v-if="mainSearchHits.length" class="picker-hits">
                <li v-for="hit in mainSearchHits" :key="hit.id">
                  <button type="button" class="hit-btn" @click="pickMainEntity(hit)">
                    <span>{{ hit.label }}</span>
                    <small>{{ label(typeNames, hit.type) }} · {{ hit.id }}</small>
                  </button>
                </li>
              </ul>
            </div>

            <div class="form-row">
              <label for="rel-entity-search">对比实体（可选，不能与主实体相同）</label>
              <div class="entity-picked" v-if="formRelatedId">
                <span>已选对比：<strong>{{ formRelatedLabel || formRelatedId }}</strong></span>
                <button type="button" class="ghost-button" @click="formRelatedId = ''; formRelatedLabel = ''">清除</button>
              </div>
              <div class="picker-bar">
                <input
                  id="rel-entity-search"
                  v-model="relSearchQuery"
                  type="search"
                  maxlength="100"
                  placeholder="可选：搜索需对比辨析的另一条目…"
                  @keyup.enter.prevent="searchEntities(relSearchQuery, 'related')"
                />
                <button type="button" class="ghost-button" @click="searchEntities(relSearchQuery, 'related')">检索对比实体</button>
              </div>
              <ul v-if="relSearchHits.length" class="picker-hits">
                <li v-for="hit in relSearchHits" :key="hit.id">
                  <button type="button" class="hit-btn" @click="pickRelatedEntity(hit)">
                    <span>{{ hit.label }}</span>
                    <small>{{ label(typeNames, hit.type) }} · {{ hit.id }}</small>
                  </button>
                </li>
              </ul>
            </div>

            <div class="form-split">
              <div class="form-row">
                <label for="note-title">标题（1–120 字）</label>
                <input id="note-title" v-model="formTitle" type="text" maxlength="120" required placeholder="例如：四君子汤君臣佐使配伍心得" />
              </div>
              <div class="form-row">
                <label for="note-tag">标签</label>
                <select id="note-tag" v-model="formTag">
                  <option v-for="t in STUDY_TAGS" :key="t" :value="t">{{ t }}</option>
                </select>
              </div>
            </div>

            <div class="form-row">
              <label for="note-content">正文（纯文本，1–10000 字）</label>
              <textarea
                id="note-content"
                v-model="formContent"
                rows="4"
                maxlength="10000"
                required
                placeholder="记录配伍要点、剂量核对或易混鉴别笔记…"
              />
            </div>

            <div class="form-actions">
              <button type="submit" class="primary-button" :disabled="submitting">
                {{ submitting ? '提交中…' : (editingId ? '保存修改' : '保存笔记') }}
              </button>
            </div>
          </form>
        </section>

        <section class="panel" aria-labelledby="note-list-heading">
          <div class="study-heading-row">
            <h2 id="note-list-heading" class="study-heading">
              笔记列表（共 {{ notesLoader.data.value?.total ?? 0 }} 条）
            </h2>
            <span v-if="filterEntityId" class="filter-chip">
              当前筛选：{{ filterEntityLabel || filterEntityId }}
              <button type="button" class="chip-clear" aria-label="清除实体筛选" @click="clearEntityFilter">×</button>
            </span>
          </div>

          <form class="filter-bar" @submit.prevent="applyFilters">
            <label class="sr-label" for="study-q">关键字筛选</label>
            <input
              id="study-q"
              v-model="filterQ"
              type="search"
              maxlength="100"
              placeholder="按标题或正文关键字筛选…"
            />
            <label class="sr-label" for="study-tag-filter">标签筛选</label>
            <select id="study-tag-filter" v-model="filterTag" @change="applyFilters">
              <option value="">全部标签</option>
              <option v-for="t in STUDY_TAGS" :key="t" :value="t">{{ t }}</option>
            </select>
            <button type="submit" class="ghost-button">筛选</button>
          </form>

          <StateView :loading="notesLoader.loading.value" :error="notesLoader.error.value" @retry="notesLoader.load">
            <template v-if="notesLoader.data.value">
              <p v-if="!notesLoader.data.value.items.length" class="empty-hint">
                暂无符合条件的学习笔记。
              </p>
              <ul v-else class="note-list">
                <li v-for="note in notesLoader.data.value.items" :key="note.id" class="note-card">
                  <div class="note-card__head">
                    <h3>{{ note.title }}</h3>
                    <span class="note-tag-badge">{{ note.tag }}</span>
                  </div>
                  <div class="note-card__meta">
                    <RouterLink :to="`/entity/${encodeURIComponent(note.entity_id)}`">
                      {{ note.entity_label }}（{{ label(typeNames, note.entity_type) }}）
                    </RouterLink>
                    <span v-if="note.related_entity_id">
                      · 对比：<RouterLink :to="`/entity/${encodeURIComponent(note.related_entity_id)}`">{{ note.related_entity_id }}</RouterLink>
                    </span>
                    <span>· v{{ note.version }} · 更新于 {{ formatTime(note.updated_at) }}</span>
                  </div>
                  <p class="note-card__body">{{ note.content }}</p>
                  <div class="note-card__actions">
                    <button type="button" class="ghost-button" @click="startEdit(note)">编辑</button>
                    <button
                      type="button"
                      class="ghost-button"
                      @click="auditFilterNoteId = auditFilterNoteId === note.id ? '' : note.id; auditLoader.load()"
                    >
                      {{ auditFilterNoteId === note.id ? '查看全部审计' : '仅看此条审计' }}
                    </button>
                    <button type="button" class="ghost-button danger-btn" @click="pendingDelete = note">删除</button>
                  </div>
                </li>
              </ul>

              <div v-if="totalPages > 1" class="pager-row">
                <button type="button" class="ghost-button" :disabled="page <= 1" @click="changePage(page - 1)">上一页</button>
                <span>第 {{ page }} / {{ totalPages }} 页</span>
                <button type="button" class="ghost-button" :disabled="page >= totalPages" @click="changePage(page + 1)">下一页</button>
              </div>
            </template>
          </StateView>
        </section>
      </div>

      <!-- Right column: one-hop related notes & audit log -->
      <aside class="study-side">
        <section class="panel" aria-labelledby="related-heading">
          <h2 id="related-heading" class="study-heading">一跳图谱关联笔记</h2>
          <p v-if="!activeRelatedEntityId" class="empty-hint">
            从实体详情页进入或在表单中选择主实体后，将通过 Neo4j 自动发现相邻实体的学习笔记。
          </p>
          <template v-else>
            <p v-if="relatedLoader.loading.value" class="empty-hint">正在查询图谱关联…</p>
            <div v-else-if="relatedLoader.error.value" class="study-status is-warning" role="alert">
              关联图谱暂不可用（{{ relatedLoader.error.value.message }}），原有笔记读写不受影响。
            </div>
            <p v-else-if="!(relatedLoader.data.value?.items.length)" class="empty-hint">
              相邻实体暂无已同步的学习笔记。
            </p>
            <ul v-else class="side-list">
              <li v-for="item in relatedLoader.data.value.items" :key="`${item.note.id}-${item.relation}-${item.source_id}`" class="side-item">
                <div class="side-item__title">
                  <strong>{{ item.note.title }}</strong>
                  <span class="note-tag-badge">{{ item.note.tag }}</span>
                </div>
                <div class="side-item__meta">
                  <RouterLink :to="`/entity/${encodeURIComponent(item.note.entity_id)}`">{{ item.note.entity_label }}</RouterLink>
                  <span>· {{ label(relationNames, item.relation) }}（{{ item.source_id === activeRelatedEntityId ? '当前 → 相邻' : '相邻 → 当前' }}）</span>
                </div>
                <p class="side-item__excerpt">{{ item.note.content }}</p>
              </li>
            </ul>
          </template>
        </section>

        <section class="panel" aria-labelledby="audit-heading">
          <div class="study-heading-row">
            <h2 id="audit-heading" class="study-heading">数据库审计记录</h2>
            <button
              v-if="auditFilterNoteId"
              type="button"
              class="ghost-button"
              @click="auditFilterNoteId = ''; auditLoader.load()"
            >
              全部
            </button>
          </div>
          <StateView :loading="auditLoader.loading.value" :error="auditLoader.error.value" @retry="auditLoader.load">
            <template v-if="auditLoader.data.value">
              <p v-if="!auditLoader.data.value.items.length" class="empty-hint">暂无审计记录。</p>
              <ul v-else class="side-list">
                <li v-for="a in auditLoader.data.value.items" :key="a.audit_id" class="side-item">
                  <div class="side-item__title">
                    <span class="audit-badge" :class="`act-${a.action.toLowerCase()}`">{{ ACTION_LABELS[a.action] || a.action }}</span>
                    <small>#{{ a.audit_id }} · {{ formatTime(a.changed_at) }}</small>
                  </div>
                  <div class="side-item__meta">
                    <span v-if="a.old_title">旧标题：{{ a.old_title }}</span>
                    <span v-if="a.old_title && a.new_title"> → </span>
                    <span v-if="a.new_title">新标题：{{ a.new_title }}</span>
                  </div>
                </li>
              </ul>
            </template>
          </StateView>
        </section>
      </aside>
    </div>

    <!-- Delete confirmation modal -->
    <div v-if="pendingDelete" class="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="delete-modal-title">
      <div class="panel modal-card">
        <h2 id="delete-modal-title" class="study-heading">确认删除学习笔记？</h2>
        <p>即将删除《{{ pendingDelete.title }}》（v{{ pendingDelete.version }}）。</p>
        <p class="empty-hint">说明：删除后正文将永久移除，但数据库审计表仍会保留本次删除事件与原标题以供核查。</p>
        <div class="form-actions">
          <button type="button" class="ghost-button" :disabled="submitting" @click="pendingDelete = null">取消</button>
          <button type="button" class="primary-button danger-solid" :disabled="submitting" @click="confirmDelete">
            {{ submitting ? '删除中…' : '确认删除' }}
          </button>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.study-page { display: flex; flex-direction: column; gap: 1.25rem; }
.study-lead { margin: 0.5rem 0 0; color: var(--qh-ink-muted, #57534e); font-size: 0.95rem; }
.study-grid { display: grid; grid-template-columns: minmax(0, 1.7fr) minmax(280px, 1fr); gap: 1.25rem; align-items: start; }
.study-main, .study-side { display: flex; flex-direction: column; gap: 1rem; }
.study-heading { margin: 0 0 0.75rem; font-size: 1.08rem; }
.study-heading-row { display: flex; align-items: center; justify-content: space-between; gap: 0.75rem; margin-bottom: 0.75rem; }
.study-heading-row .study-heading { margin-bottom: 0; }
.tag-summary-row { display: flex; flex-wrap: wrap; gap: 0.5rem; }
.tag-pill { display: inline-flex; align-items: center; gap: 0.45rem; padding: 0.4rem 0.75rem; border-radius: 999px; border: 1px solid var(--qh-border, #d6d3d1); background: var(--qh-surface, #fff); cursor: pointer; font-size: 0.88rem; }
.tag-pill.active { border-color: var(--qh-seal, #b83b2b); background: rgba(184, 59, 43, 0.08); }
.note-form { display: flex; flex-direction: column; gap: 0.85rem; }
.form-row { display: flex; flex-direction: column; gap: 0.35rem; }
.form-row label { font-size: 0.88rem; font-weight: 600; }
.form-row input, .form-row select, .form-row textarea, .filter-bar input, .filter-bar select {
  width: 100%; box-sizing: border-box; padding: 0.5rem 0.65rem; border: 1px solid var(--qh-border, #d6d3d1);
  border-radius: 6px; font: inherit; background: var(--qh-surface, #fff);
}
.form-split { display: grid; grid-template-columns: minmax(0, 1fr) 170px; gap: 0.75rem; }
.picker-bar, .filter-bar { display: flex; gap: 0.5rem; align-items: center; }
.filter-bar { margin-bottom: 0.85rem; }
.entity-picked { display: flex; align-items: center; justify-content: space-between; padding: 0.35rem 0.6rem; border-radius: 6px; background: rgba(44, 84, 66, 0.08); font-size: 0.9rem; }
.picker-hits { list-style: none; margin: 0.25rem 0 0; padding: 0; border: 1px solid var(--qh-border, #d6d3d1); border-radius: 6px; max-height: 200px; overflow-y: auto; }
.hit-btn { width: 100%; text-align: left; padding: 0.45rem 0.65rem; border: 0; border-bottom: 1px solid var(--qh-border, #e7e5e4); background: transparent; cursor: pointer; display: flex; flex-direction: column; gap: 0.1rem; }
.hit-btn:hover { background: rgba(44, 84, 66, 0.07); }
.hit-btn small { color: var(--qh-ink-muted, #57534e); font-size: 0.78rem; }
.form-actions { display: flex; justify-content: flex-end; gap: 0.5rem; }
.note-list, .side-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 0.85rem; }
.note-card, .side-item { padding: 0.85rem; border: 1px solid var(--qh-border, #e7e5e4); border-radius: 8px; display: flex; flex-direction: column; gap: 0.45rem; }
.note-card__head, .side-item__title { display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; }
.note-card__head h3 { margin: 0; font-size: 1rem; }
.note-card__meta, .side-item__meta { font-size: 0.84rem; color: var(--qh-ink-muted, #57534e); word-break: break-word; }
.note-card__body { margin: 0; white-space: pre-wrap; word-break: break-word; line-height: 1.6; }
.side-item__excerpt { margin: 0; font-size: 0.86rem; white-space: pre-wrap; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.note-card__actions { display: flex; flex-wrap: wrap; gap: 0.45rem; margin-top: 0.25rem; }
.note-tag-badge, .audit-badge { font-size: 0.78rem; padding: 0.15rem 0.5rem; border-radius: 999px; background: rgba(44, 84, 66, 0.12); color: #1f4d3a; white-space: nowrap; }
.audit-badge.act-update { background: rgba(180, 120, 24, 0.14); color: #7c4d08; }
.audit-badge.act-delete { background: rgba(184, 59, 43, 0.14); color: #96261a; }
.study-status { padding: 0.7rem 0.9rem; border-radius: 8px; display: flex; align-items: center; justify-content: space-between; gap: 0.75rem; font-size: 0.92rem; }
.study-status.is-info { background: rgba(44, 84, 66, 0.1); border: 1px solid rgba(44, 84, 66, 0.3); }
.study-status.is-warning { background: rgba(196, 132, 24, 0.12); border: 1px solid rgba(196, 132, 24, 0.35); }
.study-status.is-error, .conflict-box { background: rgba(184, 59, 43, 0.1); border: 1px solid rgba(184, 59, 43, 0.35); padding: 0.65rem 0.8rem; border-radius: 8px; margin: 0 0 0.75rem; }
.filter-chip { display: inline-flex; align-items: center; gap: 0.35rem; font-size: 0.84rem; padding: 0.2rem 0.6rem; border-radius: 999px; background: rgba(44, 84, 66, 0.1); }
.chip-clear { border: 0; background: transparent; cursor: pointer; font-weight: 700; }
.empty-hint { color: var(--qh-ink-muted, #57534e); font-size: 0.9rem; margin: 0.25rem 0; }
.pager-row { display: flex; align-items: center; justify-content: space-between; margin-top: 0.85rem; font-size: 0.9rem; }
.danger-btn { color: #a1271a; }
.danger-solid { background: #a1271a; border-color: #a1271a; }
.modal-backdrop { position: fixed; inset: 0; background: rgba(15, 20, 18, 0.45); display: grid; place-items: center; z-index: 100; padding: 1rem; }
.modal-card { max-width: 440px; width: 100%; }
.sr-label { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0, 0, 0, 0); }
@media (max-width: 900px) {
  .study-grid { grid-template-columns: 1fr; }
  .form-split { grid-template-columns: 1fr; }
}
</style>
