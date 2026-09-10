<template>
  <div class="changelog-page">
    <div class="page-header">
      <div>
        <h1>更新日志</h1>
        <p>记录系统功能、体验和安全能力的持续改进。</p>
      </div>
      <el-tag type="primary" effect="plain">当前版本 {{ changelog[0]?.version }}</el-tag>
    </div>

    <el-card v-for="entry in changelog" :key="entry.version" class="change-card" shadow="never">
      <div class="change-card-header">
        <div class="change-title-wrap">
          <span class="version-badge">v{{ entry.version }}</span>
          <div>
            <h2>{{ entry.title }}</h2>
            <span class="change-date">{{ entry.date }}</span>
          </div>
        </div>
        <el-tag :type="kindTag(entry.kind)" effect="light">{{ kindLabel(entry.kind) }}</el-tag>
      </div>
      <p class="change-summary">{{ entry.summary }}</p>
      <ul class="change-list">
        <li v-for="change in entry.changes" :key="change">{{ change }}</li>
      </ul>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { changelog, type ChangeKind } from '../data/changelog'

function kindLabel(kind: ChangeKind): string {
  return kind === 'feature' ? '新功能' : kind === 'improvement' ? '优化' : '修复'
}

function kindTag(kind: ChangeKind): 'success' | 'warning' | 'danger' {
  return kind === 'feature' ? 'success' : kind === 'improvement' ? 'warning' : 'danger'
}
</script>

<style scoped>
.changelog-page { max-width: 1000px; margin: 0 auto; padding: 0 16px 32px; }
.page-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; margin-bottom: 20px; }
.page-header h1 { margin: 0 0 6px; }
.page-header p { margin: 0; color: var(--el-text-color-secondary); }
.change-card { position: relative; margin-bottom: 16px; border-left: 4px solid var(--el-color-primary); }
.change-card-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.change-title-wrap { display: flex; align-items: flex-start; gap: 12px; }
.version-badge { flex-shrink: 0; padding: 4px 8px; border-radius: 6px; background: var(--el-color-primary-light-9); color: var(--el-color-primary); font: 600 13px/1.2 ui-monospace, SFMono-Regular, Consolas, monospace; }
.change-card h2 { margin: 0 0 5px; font-size: 18px; color: var(--el-text-color-primary); }
.change-date { color: var(--el-text-color-secondary); font-size: 13px; }
.change-summary { margin: 16px 0 10px; color: var(--el-text-color-regular); line-height: 1.7; }
.change-list { margin: 0; padding-left: 20px; color: var(--el-text-color-regular); line-height: 1.9; }
@media (max-width: 600px) {
  .page-header, .change-card-header { align-items: flex-start; flex-direction: column; }
}
</style>
