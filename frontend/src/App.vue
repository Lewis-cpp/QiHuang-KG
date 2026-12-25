<script setup lang="ts">
import { useRoute } from 'vue-router'
import { forgetBuild, snapshotChanged } from './api/client'

const route = useRoute()
// spec §2.3: never refresh on our own; the reader decides when to leave the old batch.
function reloadBatch() {
  forgetBuild()
  snapshotChanged.value = false
  location.reload()
}
</script>

<template>
  <div class="app-frame">
    <header class="site-header">
      <div class="shell header-inner">
        <RouterLink class="brand" to="/">
          <span class="seal" aria-hidden="true">
            <svg viewBox="0 0 48 48" fill="none" xmlns="http://www.w3.org/2000/svg">
              <rect x="1.5" y="1.5" width="45" height="45" rx="7.5" fill="var(--qh-seal, #B83B2B)" />
              <rect
                x="5.5"
                y="5.5"
                width="37"
                height="37"
                rx="4.5"
                stroke="#FFFEFA"
                stroke-width="1.4"
                stroke-opacity="0.88"
              />
              <text
                x="24"
                y="32.5"
                text-anchor="middle"
                fill="#FFFEFA"
                font-family="KaiTi, STKaiti, Noto Serif CJK SC, Source Han Serif SC, Songti SC, STSong, Georgia, serif"
                font-size="28"
                font-weight="700"
              >岐</text>
            </svg>
          </span>
          <span class="brand-title">岐黄知图</span>
        </RouterLink>

        <nav aria-label="页面导航">
          <RouterLink to="/" :class="{ active: route.path === '/' || route.path.startsWith('/entity/') || route.path.startsWith('/evidence/') }">
            <svg viewBox="0 0 24 24"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg>知识检索
          </RouterLink>
          <RouterLink to="/graph/bencaodian%3Aformula%3Asi_jun_zi_tang" :class="{ active: route.path.startsWith('/graph/') }">
            <svg viewBox="0 0 24 24"><circle cx="12" cy="5" r="3"/><circle cx="5" cy="18" r="3"/><circle cx="19" cy="18" r="3"/><path d="m10 8-4 7m8-7 4 7M8 18h8"/></svg>关系图谱
          </RouterLink>
          <RouterLink to="/ai" active-class="active">
            <svg viewBox="0 0 24 24"><path d="M10 3c0 6 3 9 9 9-6 0-9 3-9 9 0-6-3-9-9-9 6 0 9-3 9-9ZM19 2v6m-3-3h6"/></svg>AI 条件查询
          </RouterLink>
          <RouterLink to="/notes" active-class="active">
            <svg viewBox="0 0 24 24"><path d="M4 5h16v14H4zM8 9h8M8 13h6"/></svg>学习笔记
          </RouterLink>
          <RouterLink to="/datasets" active-class="active">
            <svg viewBox="0 0 24 24"><path d="M12 6Q8 3 2 5v15q6-2 10 1 4-3 10-1V5q-6-2-10 1v15"/></svg>数据来源
          </RouterLink>
          <RouterLink to="/stats" active-class="active">
            <svg viewBox="0 0 24 24"><path d="M3 21h18M5 17v-6m7 6V3m7 14V8"/></svg>数据统计
          </RouterLink>
        </nav>

        <span class="header-meta">中医药知识库</span>
      </div>
    </header>

    <div class="shell shell-main">
      <div v-if="snapshotChanged" class="banner" role="alert">
        <span>数据已更新到新批次，请刷新。</span>
        <button type="button" class="ghost-button" @click="reloadBatch">刷新</button>
      </div>
      <main :key="route.path" class="page-arrive">
        <RouterView :key="route.path" />
      </main>
    </div>

    <footer class="site-footer">
      <div class="shell footer-inner">
        <span class="colophon-brand">
          <strong>岐黄知图</strong>
          <span aria-hidden="true">·</span>
          <span>中医药多源知识图谱检索与证据溯源</span>
        </span>
        <span class="colophon-meta">仅供学术与学习参考，不构成医疗或用药建议</span>
      </div>
    </footer>
  </div>
</template>
