<template>
  <div class="home-page">
    <div class="hero">
      <h1 class="hero-title">考试练习系统</h1>
      <p class="hero-subtitle">局域网在线练习平台 · 多题库支持 · 智能组卷 · 实时排行</p>
    </div>

    <div class="nav-row">
      <el-card shadow="hover" :body-style="{ padding: '24px 12px', textAlign: 'center' }" v-for="item in menu" :key="item.path" @click="$router.push(item.path)" class="nav-card">
        <div class="nav-icon">{{ item.icon }}</div>
        <div class="nav-label">{{ item.label }}</div>
      </el-card>
    </div>

    <div class="stats-row">
      <div class="stat-card" v-for="s in statCards" :key="s.label">
        <div class="stat-icon" :style="{ background: s.color + '18', color: s.color }">{{ s.icon }}</div>
        <div class="stat-body">
          <div class="stat-value">{{ s.value }}</div>
          <div class="stat-label">{{ s.label }}</div>
        </div>
      </div>
    </div>

    <el-row :gutter="20" class="section-row">
      <el-col :span="12" class="section-col">
        <el-card class="section-card">
          <template #header><span class="section-title">🖥 系统资源</span></template>
          <div class="metric" v-for="m in systemMetrics" :key="m.label">
            <div class="metric-header">
              <span>{{ m.label }}</span>
              <span>{{ m.usage }}</span>
            </div>
            <el-progress :percentage="m.percent" :color="m.color" :stroke-width="16" :format="() => ''" />
          </div>
          <el-divider />
          <div class="info-grid">
            <div class="info-item" v-for="i in systemInfo" :key="i.label">
              <span class="info-label">{{ i.label }}</span>
              <span class="info-value">{{ i.value }}</span>
            </div>
          </div>
        </el-card>
      </el-col>
      <el-col :span="12" class="section-col">
        <el-card class="section-card">
          <template #header><span class="section-title">⚙ 技术栈</span></template>
          <div class="stack-section" v-for="section in techStack" :key="section.title">
            <h4 class="stack-category">{{ section.title }}</h4>
            <div class="stack-items">
              <span class="stack-badge" v-for="item in section.items" :key="item.name">
                <span class="badge-name">{{ item.name }}</span>
                <span class="badge-value">{{ item.value }}</span>
              </span>
            </div>
          </div>
        </el-card>
      </el-col>
    </el-row>

      <el-card class="desc-card">
      <template #header>
        <div class="desc-header">
          <span class="section-title">📋 关于系统</span>
          <el-button type="primary" plain size="small" @click="showArchitecture = true">查看系统架构</el-button>
        </div>
      </template>
      <p>本系统为局域网考试练习平台，支持多用户同时在线使用。系统采用前后端分离架构，前端基于 Vue 3 + Element Plus 构建，后端使用 FastAPI + SQLAlchemy，数据库采用 PostgreSQL 16，通过 Docker Compose 一键部署。</p>
      <p>核心功能包括：多题库管理、智能组卷（按题型/题数/分值配置）、限时练习、自动批改、错题本、个人看板、全局/组卷排行榜、考试/练习/背题模式等。</p>
    </el-card>

    <el-dialog
      v-model="showArchitecture"
      title="系统架构图"
      width="min(1400px, 96vw)"
      top="4vh"
      destroy-on-close
      class="architecture-dialog"
    >
      <iframe
        :key="architectureSrc"
        :src="architectureSrc"
        title="考试练习系统架构图"
        class="architecture-frame"
      />
      <template #footer>
        <el-button @click="showArchitecture = false">关闭</el-button>
        <el-button type="primary" tag="a" :href="architectureSrc" target="_blank" rel="noopener noreferrer">
          在新窗口打开
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import http from '../services/http'
import { useThemeStore } from '../store/theme'
const menu = [
  { path: '/exams', label: '考试模式', icon: '📋' },
  { path: '/practice', label: '练习模式', icon: '✏️' },
  { path: '/browse', label: '背题模式', icon: '👁️' },
  { path: '/dashboard', label: '个人看板', icon: '📊' },
  { path: '/wrongs', label: '错题本', icon: '❌' },
  { path: '/rankings', label: '排行榜', icon: '🏆' },
  { path: '/analysis', label: '学情分析', icon: '📈' },
]

interface AboutData {
  build_time: string
  system: {
    platform: string
    python_version: string
    hostname: string
    uptime_seconds: number
    cpu: { percent: number; cores: number; physical_cores: number }
    memory: { total: number; available: number; percent: number; used: number }
    disk: { total: number; free: number; percent: number; used: number }
  }
  stats: {
    users: number
    question_banks: number
    questions: number
    exams: number
    attempts: number
    practice_questions: number
  }
  tech_stack: Record<string, Record<string, string>>
}

const data = ref<AboutData | null>(null)
const themeStore = useThemeStore()
const showArchitecture = ref(false)
let timer: ReturnType<typeof setInterval> | null = null

const architectureSrc = computed(() => {
  // Archify supports light/dark embeds.  Eyecare uses the light diagram so
  // its text remains readable while the surrounding dialog follows the app
  // theme.
  const diagramTheme = themeStore.theme === 'dark' ? 'dark' : 'light'
  return `/architecture-diagram.html?embed=1&theme=${diagramTheme}`
})

function fmtBytes(bytes: number): string {
  if (bytes === 0) return '0 B'
  const k = 1024
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB']
  const i = Math.floor(Math.log(bytes) / Math.log(k))
  return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i]
}

function fmtUptime(seconds: number): string {
  const d = Math.floor(seconds / 86400)
  const h = Math.floor((seconds % 86400) / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = seconds % 60
  const parts: string[] = []
  if (d) parts.push(d + '天')
  if (h) parts.push(h + '时')
  if (m) parts.push(m + '分')
  parts.push(s + '秒')
  return parts.join(' ')
}

const statCards = computed(() => {
  if (!data.value) return []
  const s = data.value.stats
  return [
    { icon: '👥', value: s.users, label: '用户总数', color: '#409eff' },
    { icon: '📚', value: s.question_banks, label: '题库数量', color: '#67c23a' },
    { icon: '📝', value: s.questions, label: '题目总数', color: '#e6a23c' },
    { icon: '📋', value: s.exams, label: '组卷总数', color: '#9b59b6' },
    { icon: '🏆', value: s.attempts, label: '考试次数', color: '#f56c6c' },
    { icon: '📖', value: s.practice_questions, label: '练习题数', color: '#2ecc71' },
  ]
})

const systemMetrics = computed(() => {
  const sys = data.value?.system
  if (!sys) return []
  return [
    { label: 'CPU 使用率', percent: sys.cpu.percent, usage: sys.cpu.percent + '%', color: sys.cpu.percent > 80 ? '#f56c6c' : sys.cpu.percent > 50 ? '#e6a23c' : '#67c23a' },
    { label: '内存使用率', percent: sys.memory.percent, usage: fmtBytes(sys.memory.used) + ' / ' + fmtBytes(sys.memory.total), color: sys.memory.percent > 80 ? '#f56c6c' : sys.memory.percent > 50 ? '#e6a23c' : '#67c23a' },
    { label: '磁盘使用率', percent: sys.disk.percent, usage: fmtBytes(sys.disk.used) + ' / ' + fmtBytes(sys.disk.total), color: sys.disk.percent > 80 ? '#f56c6c' : sys.disk.percent > 50 ? '#e6a23c' : '#67c23a' },
  ]
})

const systemInfo = computed(() => {
  const sys = data.value?.system
  if (!sys) return []
  return [
    { label: '操作系统', value: sys.platform },
    { label: 'Python 版本', value: sys.python_version },
    { label: '主机名', value: sys.hostname },
    { label: 'CPU 核心', value: `${sys.cpu.physical_cores} 物理 / ${sys.cpu.cores} 逻辑` },
    { label: '系统运行时间', value: fmtUptime(sys.uptime_seconds) },
    { label: '系统构建时间', value: data.value?.build_time || 'unknown' },
  ]
})

const techStack = computed(() => {
  if (!data.value) return []
  const ts = data.value.tech_stack
  return [
    { title: '后端', items: Object.entries(ts.backend).map(([k, v]) => ({ name: k, value: v })) },
    { title: '前端', items: Object.entries(ts.frontend).map(([k, v]) => ({ name: k, value: v })) },
    { title: '基础设施', items: Object.entries(ts.infra).map(([k, v]) => ({ name: k, value: v })) },
  ]
})

async function fetchData() {
  const res = await http.get('/about')
  data.value = res.data
}

onMounted(() => {
  fetchData()
  timer = setInterval(fetchData, 30000)
})

onUnmounted(() => {
  if (timer) clearInterval(timer)
})
</script>

<style scoped>
.home-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }

.hero { text-align: center; padding: 32px 0 28px; }
.hero-title { font-size: 32px; font-weight: 700; margin: 0 0 8px; background: linear-gradient(135deg, #409eff, #9b59b6); -webkit-background-clip: text; -webkit-text-fill-color: transparent; background-clip: text; }
.hero-subtitle { font-size: 14px; color: var(--el-text-color-secondary); margin: 0; }

.nav-row { margin-bottom: 24px; display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 16px; }
.nav-card { cursor: pointer; transition: transform .15s; }
.nav-card:hover { transform: translateY(-3px); }
.nav-icon { font-size: 28px; margin-bottom: 8px; }
.nav-label { font-size: 14px; font-weight: 600; color: var(--el-text-color-primary); }

.stats-row { display: flex; gap: 16px; margin-bottom: 20px; flex-wrap: wrap; }
.stat-card { flex: 1; min-width: 140px; display: flex; align-items: center; gap: 14px; background: var(--el-bg-color); border: 1px solid var(--el-border-color-light); border-radius: 8px; padding: 18px 20px; box-shadow: 0 1px 4px rgba(0,0,0,.04); }
.stat-icon { width: 44px; height: 44px; border-radius: 10px; display: flex; align-items: center; justify-content: center; font-size: 20px; flex-shrink: 0; }
.stat-body { min-width: 0; }
.stat-value { font-size: 24px; font-weight: 700; line-height: 1.2; color: var(--el-text-color-primary); }
.stat-label { font-size: 12px; color: var(--el-text-color-secondary); margin-top: 2px; }

.section-row { display: flex; align-items: stretch; }
.section-col { display: flex; }
.section-card { margin-bottom: 20px; flex: 1; }
.section-title { font-weight: 600; font-size: 16px; color: var(--el-text-color-primary); }

.metric { margin-bottom: 16px; }
.metric-header { display: flex; justify-content: space-between; font-size: 13px; color: var(--el-text-color-regular); margin-bottom: 4px; }

.info-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.info-item { display: flex; justify-content: space-between; padding: 6px 0; font-size: 13px; border-bottom: 1px solid var(--el-border-color-extra-light); }
.info-label { color: var(--el-text-color-secondary); }
.info-value { font-weight: 500; color: var(--el-text-color-primary); }

.stack-section { margin-bottom: 20px; }
.stack-section:last-child { margin-bottom: 0; }
.stack-category { font-size: 14px; font-weight: 600; color: var(--el-text-color-regular); margin: 0 0 10px; }
.stack-items { display: flex; flex-wrap: wrap; gap: 8px; }
.stack-badge { display: flex; align-items: center; gap: 6px; background: var(--el-fill-color-lighter); border: 1px solid var(--el-border-color-light); border-radius: 20px; padding: 4px 14px; font-size: 13px; }
.badge-name { color: var(--el-text-color-secondary); text-transform: capitalize; }
.badge-value { font-weight: 600; color: var(--el-text-color-primary); }

.desc-card { margin-bottom: 20px; }
.desc-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.desc-card p { font-size: 14px; line-height: 1.8; color: var(--el-text-color-regular); margin: 0 0 8px; }
.desc-card p:last-child { margin-bottom: 0; }
.architecture-frame { display: block; width: 100%; height: min(68vh, 780px); border: 1px solid var(--el-border-color-light); border-radius: 6px; background: var(--el-bg-color-page); }
</style>

<style>
.architecture-dialog .el-dialog__body { padding-top: 0; }
@media (max-width: 700px) {
  .architecture-dialog .el-dialog { width: 96vw !important; }
  .architecture-frame { height: 62vh; }
}
</style>
