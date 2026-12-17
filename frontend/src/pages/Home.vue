<template>
  <div class="home-page">
    <div class="hero">
      <h1 class="hero-title">考试练习系统</h1>
      <p class="hero-subtitle">局域网在线练习平台 · 多题库支持 · 智能组卷 · 实时排行</p>
    </div>

    <!-- 三个学习模式：首屏视觉重心 -->
    <section class="mode-section" aria-label="学习模式">
      <div class="mode-grid">
        <el-card
          shadow="hover"
          v-for="item in modeEntries"
          :key="item.path"
          class="mode-card"
          data-testid="mode-entry"
          @click="$router.push(item.path)"
        >
          <div class="mode-icon"><el-icon :size="36"><component :is="item.icon" /></el-icon></div>
          <div class="mode-body">
            <div class="mode-label">{{ item.label }}</div>
            <div class="mode-desc">{{ item.desc }}</div>
          </div>
        </el-card>
      </div>
    </section>

    <!-- 当前登录用户自己的数据（个人看板 global） -->
    <section v-if="showPersonal" class="personal-section" aria-label="我的数据">
      <div class="section-head">
        <span class="section-title"><el-icon :size="16"><DataAnalysis /></el-icon>我的数据</span>
        <el-button text type="primary" size="small" data-testid="personal-dashboard-link" @click="$router.push('/dashboard')">
          查看个人看板
        </el-button>
      </div>
      <div class="stats-row">
        <div class="stat-card" v-for="s in personalStatCards" :key="s.label" data-testid="personal-stat">
          <div class="stat-icon">
            <el-icon :size="20"><component :is="s.icon" /></el-icon>
          </div>
          <div class="stat-body">
            <div class="stat-value">{{ s.value }}{{ s.suffix }}</div>
            <div class="stat-label">{{ s.label }}</div>
          </div>
        </div>
      </div>
    </section>

    <!-- 次级入口：权重低于三个模式入口 -->
    <section class="secondary-section" aria-label="更多入口">
      <div class="section-head">
        <span class="section-title">更多入口</span>
      </div>
      <div class="nav-row">
        <el-card
          shadow="hover"
          :body-style="{ padding: '18px 12px', textAlign: 'center' }"
          v-for="item in secondaryEntries"
          :key="item.path"
          @click="$router.push(item.path)"
          class="nav-card"
          data-testid="secondary-entry"
        >
          <div class="nav-icon"><el-icon :size="22"><component :is="item.icon" /></el-icon></div>
          <div class="nav-label">{{ item.label }}</div>
        </el-card>
      </div>
    </section>

    <!-- 管理员专属：全局统计 + 系统资源 + 技术栈；普通用户不请求 /about -->
    <section v-if="showAdminOverview" class="admin-section" aria-label="管理员概览" data-testid="admin-overview">
      <div class="section-head">
        <span class="section-title"><el-icon :size="16"><Monitor /></el-icon>管理员概览</span>
      </div>

      <div class="stats-row">
        <div class="stat-card" v-for="s in adminStatCards" :key="s.label">
          <div class="stat-icon">
            <el-icon :size="20"><component :is="s.icon" /></el-icon>
          </div>
          <div class="stat-body">
            <div class="stat-value">{{ s.value }}</div>
            <div class="stat-label">{{ s.label }}</div>
          </div>
        </div>
      </div>

      <el-row :gutter="20" class="section-row">
        <el-col :span="12" class="section-col">
          <el-card shadow="never" class="section-card">
            <template #header><span class="section-title"><el-icon :size="16"><Monitor /></el-icon>系统资源</span></template>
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
          <el-card shadow="never" class="section-card">
            <template #header><span class="section-title"><el-icon :size="16"><Setting /></el-icon>技术栈</span></template>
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
    </section>

    <el-card shadow="never" class="desc-card" data-testid="about-card">
      <template #header>
        <div class="desc-header">
          <span class="section-title"><el-icon :size="16"><Guide /></el-icon>关于系统</span>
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
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import {
  Aim,
  Collection,
  CollectionTag,
  DataAnalysis,
  Document,
  EditPen,
  Files,
  Finished,
  Guide,
  Memo,
  Monitor,
  Notebook,
  Reading,
  Setting,
  TrendCharts,
  Trophy,
  User,
} from '@element-plus/icons-vue'
import http from '../services/http'
import { useUserStore } from '../store/user'
import { useThemeStore } from '../store/theme'

const store = useUserStore()
const themeStore = useThemeStore()

// 三个学习模式：首屏视觉重心，入口卡片明显大于次级入口。
const modeEntries = [
  { path: '/exams', label: '考试模式', desc: '限时组卷 · 自动批改 · 成绩排行', icon: Document },
  { path: '/practice', label: '练习模式', desc: '按题库刷题 · 即时解析', icon: EditPen },
  { path: '/browse', label: '背题模式', desc: '快速浏览题目与答案', icon: Reading },
]

// 错题本/排行榜/学情分析/个人看板：保留入口，视觉权重低于三个模式入口。
const secondaryEntries = [
  { path: '/dashboard', label: '个人看板', icon: DataAnalysis },
  { path: '/wrongs', label: '错题本', icon: CollectionTag },
  { path: '/rankings', label: '排行榜', icon: Trophy },
  { path: '/analysis', label: '学情分析', icon: TrendCharts },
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

interface PersonalGlobal {
  practice_questions: number
  total_attempts: number
  wrong_count: number
  accuracy: number
  avg_score: number
  highest_score: number
}

interface DashboardData {
  practice_questions: number
  global: PersonalGlobal
}

const isAdmin = computed(() => store.user?.role === 'admin')
// 首次登录强制改密期间后端拒绝业务接口（PASSWORD_CHANGE_REQUIRED），
// 此时不发起数据请求，也不展示依赖数据的区块。
const mustChangePassword = computed(() => store.user?.must_change_password === true)
const showPersonal = computed(() => Boolean(store.user?.id) && !mustChangePassword.value)
const showAdminOverview = computed(() => isAdmin.value && !mustChangePassword.value)

const personal = ref<DashboardData | null>(null)
const about = ref<AboutData | null>(null)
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

// 个人数据统计卡：当前登录用户自己的数据，来自 /users/{id}/dashboard 的 global。
// 图标配色：蓝/红/绿/橙映射语义 token；紫色/翠绿为装饰性分类色。
// 图标（图形）用 --chart-N-text 加深变体以满足 ≥3:1 图形对比度，底色仍用 --chart-N-soft。
// 数值文字用 --el-text-color-primary（本身已达 AA），不随图标分类色走。
const personalStatCards = computed(() => {
  const g = personal.value?.global
  if (!g) return []
  return [
    { icon: Notebook, value: g.practice_questions, suffix: '', label: '练习题数', color: 'var(--primary)', bg: 'var(--primary-soft)' },
    { icon: Finished, value: g.total_attempts, suffix: '', label: '考试次数', color: 'var(--danger)', bg: 'var(--danger-soft)' },
    { icon: Aim, value: g.accuracy, suffix: '%', label: '正确率', color: 'var(--success)', bg: 'var(--success-soft)' },
    { icon: CollectionTag, value: g.wrong_count, suffix: '', label: '错题数', color: 'var(--warning)', bg: 'var(--warning-soft)' },
    { icon: Memo, value: g.avg_score, suffix: '', label: '平均分', color: 'var(--chart-1-text)', bg: 'var(--chart-1-soft)' },
    { icon: Trophy, value: g.highest_score, suffix: '', label: '最高分', color: 'var(--chart-2-text)', bg: 'var(--chart-2-soft)' },
  ]
})

// 全局统计卡：仅管理员可见，来自 /about。
// 图标配色同上：紫/翠绿为装饰性分类色，图标（图形）用 --chart-N-text，底色用 --chart-N-soft。
const adminStatCards = computed(() => {
  if (!about.value) return []
  const s = about.value.stats
  return [
    { icon: User, value: s.users, label: '用户总数', color: 'var(--primary)', bg: 'var(--primary-soft)' },
    { icon: Collection, value: s.question_banks, label: '题库数量', color: 'var(--success)', bg: 'var(--success-soft)' },
    { icon: Memo, value: s.questions, label: '题目总数', color: 'var(--warning)', bg: 'var(--warning-soft)' },
    { icon: Files, value: s.exams, label: '组卷总数', color: 'var(--chart-1-text)', bg: 'var(--chart-1-soft)' },
    { icon: Finished, value: s.attempts, label: '考试次数', color: 'var(--danger)', bg: 'var(--danger-soft)' },
    { icon: Notebook, value: s.practice_questions, label: '练习题数', color: 'var(--chart-2-text)', bg: 'var(--chart-2-soft)' },
  ]
})

const systemMetrics = computed(() => {
  const sys = about.value?.system
  if (!sys) return []
  return [
    { label: 'CPU 使用率', percent: sys.cpu.percent, usage: sys.cpu.percent + '%', color: sys.cpu.percent > 80 ? 'var(--danger)' : sys.cpu.percent > 50 ? 'var(--warning)' : 'var(--success)' },
    { label: '内存使用率', percent: sys.memory.percent, usage: fmtBytes(sys.memory.used) + ' / ' + fmtBytes(sys.memory.total), color: sys.memory.percent > 80 ? 'var(--danger)' : sys.memory.percent > 50 ? 'var(--warning)' : 'var(--success)' },
    { label: '磁盘使用率', percent: sys.disk.percent, usage: fmtBytes(sys.disk.used) + ' / ' + fmtBytes(sys.disk.total), color: sys.disk.percent > 80 ? 'var(--danger)' : sys.disk.percent > 50 ? 'var(--warning)' : 'var(--success)' },
  ]
})

const systemInfo = computed(() => {
  const sys = about.value?.system
  if (!sys) return []
  return [
    { label: '操作系统', value: sys.platform },
    { label: 'Python 版本', value: sys.python_version },
    { label: '主机名', value: sys.hostname },
    { label: 'CPU 核心', value: `${sys.cpu.physical_cores} 物理 / ${sys.cpu.cores} 逻辑` },
    { label: '系统运行时间', value: fmtUptime(sys.uptime_seconds) },
    { label: '系统构建时间', value: about.value?.build_time || 'unknown' },
  ]
})

const techStack = computed(() => {
  if (!about.value) return []
  const ts = about.value.tech_stack
  return [
    { title: '后端', items: Object.entries(ts.backend).map(([k, v]) => ({ name: k, value: v })) },
    { title: '前端', items: Object.entries(ts.frontend).map(([k, v]) => ({ name: k, value: v })) },
    { title: '基础设施', items: Object.entries(ts.infra).map(([k, v]) => ({ name: k, value: v })) },
  ]
})

async function fetchPersonal() {
  const userId = store.user?.id
  if (!userId || mustChangePassword.value) return
  try {
    const res = await http.get<DashboardData>(`/users/${userId}/dashboard`)
    personal.value = res.data
  } catch {
    // The shared HTTP interceptor reports request failures; keep the last data.
  }
}

async function fetchAbout() {
  // 普通用户不请求 /about：全局计数、系统资源、技术栈仅管理员可见。
  if (!isAdmin.value || mustChangePassword.value) return
  try {
    const res = await http.get<AboutData>('/about')
    about.value = res.data
  } catch {
    // The shared HTTP interceptor reports request failures; keep the last data.
  }
}

async function refreshData() {
  await Promise.all([fetchPersonal(), fetchAbout()])
}

// 强制改密完成后 / 角色或账号切换时，补拉刚解锁的区块数据，
// 不必等 30 秒轮询；切换账号时清掉上一个账号的旧数据。
watch([() => store.user?.id, showPersonal, showAdminOverview], ([, personalVisible, adminVisible], previous) => {
  const accountChanged = previous !== undefined && previous[0] !== store.user?.id
  if (!personalVisible || accountChanged) personal.value = null
  if (!adminVisible || accountChanged) about.value = null
  if (personalVisible) void fetchPersonal()
  if (adminVisible) void fetchAbout()
})

onMounted(() => {
  void refreshData()
  timer = setInterval(() => {
    void refreshData()
  }, 30000)
})

onUnmounted(() => {
  if (timer) clearInterval(timer)
})
</script>

<style scoped>
.home-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }

.hero { position: relative; overflow: hidden; text-align: center; margin: 12px 0 28px; padding: 40px 16px 36px; border: 1px solid var(--border-color-lighter); border-radius: var(--radius-lg); background: radial-gradient(120% 160% at 50% 0%, var(--primary-soft) 0%, var(--bg-surface) 58%, var(--bg-page) 100%); }
.hero::before { content: ''; position: absolute; top: -120px; right: -80px; width: 280px; height: 280px; border-radius: 50%; background: radial-gradient(circle, var(--primary-soft-border) 0%, transparent 70%); pointer-events: none; }
.hero::after { content: ''; position: absolute; bottom: -140px; left: -60px; width: 240px; height: 240px; border-radius: 50%; background: radial-gradient(circle, var(--primary-soft-border) 0%, transparent 70%); pointer-events: none; }
.hero > * { position: relative; z-index: 1; }
/* hero 标题品牌渐变：起点 --primary，终点为品牌专属紫，已用新 token --brand-gradient-to。 */
.hero-title { font-size: 32px; font-weight: 700; margin: 0 0 8px; background: linear-gradient(135deg, var(--primary), var(--brand-gradient-to)); -webkit-background-clip: text; -webkit-text-fill-color: transparent; background-clip: text; }
.hero-subtitle { font-size: 14px; color: var(--el-text-color-secondary); margin: 0; }

.section-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 0 0 12px; }
.section-title { display: inline-flex; align-items: center; gap: 6px; font-weight: 600; font-size: 16px; color: var(--el-text-color-primary); }

/* 三个模式大入口：首屏视觉重心 */
.mode-section { margin-bottom: 28px; }
.mode-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 16px; }
.mode-card { cursor: pointer; transition: transform .15s, box-shadow .15s; }
.mode-card:hover { transform: translateY(-3px); }
.mode-card :deep(.el-card__body) { display: flex; align-items: center; gap: 16px; padding: 26px 22px; }
.mode-icon { display: flex; align-items: center; justify-content: center; flex-shrink: 0; width: 64px; height: 64px; border-radius: 14px; background: var(--el-color-primary-light-9); color: var(--el-color-primary); }
.mode-body { min-width: 0; }
.mode-label { font-size: 20px; font-weight: 700; line-height: 1.3; color: var(--el-text-color-primary); }
.mode-desc { margin-top: 6px; font-size: 13px; line-height: 1.5; color: var(--el-text-color-secondary); }

/* 个人数据统计卡 */
.personal-section { margin-bottom: 28px; }
.stats-row { display: flex; gap: 16px; margin-bottom: 20px; flex-wrap: wrap; }
.stat-card { flex: 1; min-width: 140px; display: flex; align-items: center; gap: 12px; padding: 10px 4px; }
.stat-icon { width: 40px; height: 40px; border-radius: 10px; display: flex; align-items: center; justify-content: center; flex-shrink: 0; background: var(--el-fill-color-light); color: var(--el-text-color-secondary); }
.stat-body { min-width: 0; }
.stat-value { font-size: 24px; font-weight: 700; line-height: 1.2; color: var(--el-text-color-primary); }
.stat-label { font-size: 12px; color: var(--el-text-color-secondary); margin-top: 2px; }

/* 次级入口：比模式入口更小、更轻 */
.secondary-section { margin-bottom: 28px; }
.nav-row { margin-bottom: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 12px; }
.nav-card { cursor: pointer; transition: transform .15s; }
.nav-card:hover { transform: translateY(-2px); }
.nav-card :deep(.el-card__body) { padding: 18px 12px; text-align: center; }
.nav-icon { display: flex; justify-content: center; margin-bottom: 8px; line-height: 1; color: var(--el-text-color-regular); }
.nav-label { font-size: 14px; font-weight: 600; color: var(--el-text-color-primary); }

/* 管理员专属区 */
.admin-section { margin-bottom: 28px; }
.section-row { display: flex; align-items: stretch; }
.section-col { display: flex; }
.section-card { margin-bottom: 20px; flex: 1; }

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

@media (max-width: 700px) {
  .mode-card :deep(.el-card__body) { padding: 18px 16px; gap: 12px; }
  .mode-icon { width: 52px; height: 52px; }
  .mode-label { font-size: 18px; }
}
</style>

<style>
.architecture-dialog .el-dialog__body { padding-top: 0; }
@media (max-width: 700px) {
  .architecture-dialog .el-dialog { width: 96vw !important; }
  .architecture-frame { height: 62vh; }
}
</style>
