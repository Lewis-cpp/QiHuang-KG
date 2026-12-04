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
                font-family="Noto Serif CJK SC, Source Han Serif SC, Songti SC, STSong, Georgia, serif"
                font-size="24.5"
                font-weight="700"
              >岐</text>
            </svg>
          </span>
          <span class="brand-title">岐黄知图</span>
        </RouterLink>

        <nav aria-label="页面导航">
          <RouterLink to="/" :class="{ active: route.path === '/' }">检索</RouterLink>
          <RouterLink to="/ai" active-class="active">AI 条件查询</RouterLink>
          <RouterLink to="/datasets" active-class="active">数据来源</RouterLink>
          <RouterLink to="/stats" active-class="active">数据统计</RouterLink>
        </nav>

        <span class="header-meta">v0.3 · 双源循证</span>
      </div>
    </header>

    <div class="shell shell-main">
      <div v-if="snapshotChanged" class="banner" role="alert">
        <span>数据已更新到新批次，请刷新。</span>
        <button type="button" class="ghost-button" @click="reloadBatch">刷新</button>
      </div>
      <main>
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
