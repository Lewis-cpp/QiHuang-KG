<script setup lang="ts">
import { setTitle } from '../labels'

setTitle('页面不存在')
</script>

<template>
  <section class="not-found-wrap">
    <article class="panel not-found-card">
      <p class="eyebrow">404</p>
      <h1 tabindex="-1">页面不存在</h1>
      <p class="not-found-copy">所访问的链接有误，或该页面路径已变更。</p>

      <div class="not-found-actions">
        <RouterLink class="primary-button" to="/">返回检索</RouterLink>
        <RouterLink class="ghost-button" to="/datasets">数据来源</RouterLink>
        <RouterLink class="ghost-button" to="/stats">数据统计</RouterLink>
      </div>
    </article>
  </section>
</template>

<style scoped>
.not-found-wrap {
  padding: var(--qh-space-7) 0 var(--qh-space-5);
  display: flex;
  justify-content: center;
}

.not-found-card {
  width: 100%;
  max-width: 520px;
  padding: var(--qh-space-6);
  text-align: center;
}

.not-found-card h1 {
  font-size: var(--qh-text-xl);
  margin: 0 0 var(--qh-space-2);
}

.not-found-copy {
  margin: 0 auto var(--qh-space-5);
  max-width: 28em;
  font-size: var(--qh-text-base);
  line-height: var(--qh-leading-normal);
  color: var(--qh-ink-secondary);
}

.not-found-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: var(--qh-space-2);
}

@media (max-width: 720px) {
  .not-found-wrap {
    padding: var(--qh-space-5) 0;
  }

  .not-found-card {
    padding: var(--qh-space-5) var(--qh-space-4);
  }
}
</style>
