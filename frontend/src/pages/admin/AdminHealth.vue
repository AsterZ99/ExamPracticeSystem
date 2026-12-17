<template>
  <div class="admin-health-page">
    <div class="page-header"><h1>系统健康</h1></div>

    <el-row :gutter="16" style="margin-bottom:20px">
      <el-col :span="6">
        <el-card shadow="never">
          <div class="status-card">
            <span class="status-dot" :class="health === 'healthy' ? 'green' : 'red'" />
            <div>
              <div class="status-label">系统状态</div>
              <div class="status-value">{{ health === 'healthy' ? '正常' : '异常' }}</div>
            </div>
          </div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <div class="status-card">
            <span class="status-dot" :class="dbStatus === 'connected' ? 'green' : 'red'" />
            <div>
              <div class="status-label">数据库</div>
              <div class="status-value">{{ dbStatus === 'connected' ? '已连接' : dbStatus === 'error' ? '连接失败' : '未连接' }}</div>
            </div>
          </div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <div class="status-card">
            <div>
              <div class="status-label">后端版本</div>
              <div class="status-value">{{ data?.backend?.version || '-' }}</div>
            </div>
          </div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <div class="status-card">
            <div>
              <div class="status-label">运行时间</div>
              <div class="status-value">{{ fmtUptime(data?.backend?.uptime_seconds || 0) }}</div>
            </div>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16" style="margin-bottom:20px">
      <el-col :span="12">
        <el-card shadow="never">
          <template #header>
            <span class="card-title"><el-icon :size="16"><Monitor /></el-icon>系统资源</span>
          </template>
          <div class="metric" v-for="m in metrics" :key="m.label">
            <div class="metric-header">
              <span>{{ m.label }}</span>
              <span>{{ m.usage }}</span>
            </div>
            <el-progress :percentage="m.percent" :color="m.color" :stroke-width="16" :format="() => ''" />
          </div>
        </el-card>
      </el-col>
      <el-col :span="12">
        <el-card shadow="never" style="margin-bottom:16px">
          <template #header>
            <span class="card-title"><el-icon :size="16"><Connection /></el-icon>数据库连接</span>
          </template>
          <div class="db-info">
            <div class="db-row">
              <span class="db-label">状态</span>
              <el-tag :type="dbStatus === 'connected' ? 'success' : 'danger'" size="small">
                {{ dbStatus === 'connected' ? '已连接' : dbStatus === 'error' ? '连接失败' : '未连接' }}
              </el-tag>
            </div>
            <div class="db-row">
              <span class="db-label">Ping 延迟</span>
              <span class="db-value">{{ data?.database?.ping_ms ?? '-' }} ms</span>
            </div>
            <div class="db-row">
              <span class="db-label">数据库时区</span>
              <span class="db-value">{{ data?.database?.timezone || '-' }}</span>
            </div>
          </div>
        </el-card>
        <el-card shadow="never">
          <template #header>
            <span class="card-title"><el-icon :size="16"><Cpu /></el-icon>后端信息</span>
          </template>
          <div class="db-info">
            <div class="db-row"><span class="db-label">版本</span><span class="db-value">{{ data?.backend?.version }}</span></div>
            <div class="db-row"><span class="db-label">Python 版本</span><span class="db-value">{{ data?.backend?.python_version }}</span></div>
            <div class="db-row"><span class="db-label">平台</span><span class="db-value">{{ data?.backend?.platform }}</span></div>
            <div class="db-row"><span class="db-label">主机名</span><span class="db-value">{{ data?.backend?.hostname }}</span></div>
            <div class="db-row"><span class="db-label">启动时间</span><span class="db-value">{{ data?.backend?.startup_time }}</span></div>
            <div class="db-row"><span class="db-label">应用时区</span><span class="db-value">{{ data?.clock?.timezone || '-' }}</span></div>
            <div class="db-row"><span class="db-label">应用当前时间</span><span class="db-value">{{ data?.clock?.now || '-' }}</span></div>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-card shadow="never" class="logs-card">
      <template #header>
        <div class="logs-header">
          <span class="card-title"><el-icon :size="16"><Document /></el-icon>后端日志</span>
          <div class="logs-actions">
            <span class="logs-count">最近 {{ logs.length }} / {{ logLimit }} 条</span>
            <el-select v-model="logLimit" size="small" style="width:100px" @change="fetchLogs">
              <el-option :value="100" label="100 条" />
              <el-option :value="200" label="200 条" />
              <el-option :value="500" label="500 条" />
              <el-option :value="1000" label="1000 条" />
            </el-select>
            <el-switch v-model="autoScroll" inline-prompt active-text="滚动" inactive-text="暂停" />
            <el-button size="small" @click="fetchLogs">刷新</el-button>
            <el-button size="small" type="primary" @click="exportLogs">导出日志</el-button>
          </div>
        </div>
      </template>
      <div ref="logViewport" class="log-viewer" :aria-busy="logsLoading">
        <div v-if="logs.length === 0" class="log-empty">暂无日志</div>
        <div v-for="(entry, index) in logs" :key="`${entry.timestamp}-${index}`" class="log-line">
          <span class="log-time">{{ entry.timestamp }}</span>
          <span class="log-level" :class="levelClass(entry.level)">{{ entry.level }}</span>
          <span class="log-name">{{ entry.logger }}</span>
          <span class="log-message">{{ entry.message }}</span>
        </div>
      </div>
      <div class="logs-hint">仅保留后端进程最近 {{ 5000 }} 条日志；页面每 3 秒刷新一次。导出内容受当前数量上限限制。</div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, nextTick, onMounted, onUnmounted } from 'vue'
import { Connection, Cpu, Document, Monitor } from '@element-plus/icons-vue'
import http from '../../services/http'

interface HealthData {
  status: string
  database: { status: string; ping_ms: number | null; timezone: string | null }
  backend: { version: string; python_version: string; platform: string; hostname: string; uptime_seconds: number; startup_time: string }
  clock: { timezone: string; now: string; utc_now: string }
  system: { cpu: { percent: number; cores: number; physical_cores: number }; memory: { total: number; available: number; percent: number; used: number }; disk: { total: number; free: number; percent: number; used: number } }
}

interface LogEntry {
  timestamp: string
  level: string
  logger: string
  message: string
}

interface LogResponse {
  items: LogEntry[]
  limit: number
}

const data = ref<HealthData | null>(null)
const logs = ref<LogEntry[]>([])
const logLimit = ref(200)
const autoScroll = ref(true)
const logsLoading = ref(false)
const logViewport = ref<HTMLElement | null>(null)
let refreshTimer: number | undefined

const health = computed(() => data.value?.status ?? 'unknown')
const dbStatus = computed(() => data.value?.database?.status ?? 'unknown')

const metrics = computed(() => {
  const sys = data.value?.system
  if (!sys) return []
  return [
    { label: 'CPU 使用率', percent: sys.cpu.percent, usage: sys.cpu.percent + '%', color: sys.cpu.percent > 80 ? 'var(--danger)' : sys.cpu.percent > 50 ? 'var(--warning)' : 'var(--success)' },
    { label: '内存使用率', percent: sys.memory.percent, usage: fmtBytes(sys.memory.used) + ' / ' + fmtBytes(sys.memory.total), color: sys.memory.percent > 80 ? 'var(--danger)' : sys.memory.percent > 50 ? 'var(--warning)' : 'var(--success)' },
    { label: '磁盘使用率', percent: sys.disk.percent, usage: fmtBytes(sys.disk.used) + ' / ' + fmtBytes(sys.disk.total), color: sys.disk.percent > 80 ? 'var(--danger)' : sys.disk.percent > 50 ? 'var(--warning)' : 'var(--success)' },
  ]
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

async function fetchData() {
  try {
    const res = await http.get('/about/health')
    data.value = res.data
  } catch {
    // http.ts shows error
  }
}

async function fetchLogs() {
  logsLoading.value = true
  try {
    const res = await http.get<LogResponse>('/about/health/logs', { params: { limit: logLimit.value } })
    logs.value = res.data.items
    await nextTick()
    if (autoScroll.value && logViewport.value) {
      logViewport.value.scrollTop = logViewport.value.scrollHeight
    }
  } finally {
    logsLoading.value = false
  }
}

async function refreshAll() {
  await Promise.allSettled([fetchData(), fetchLogs()])
}

function levelClass(level: string): string {
  return `level-${level.toLowerCase()}`
}

async function exportLogs() {
  const res = await http.get('/about/health/logs/export', {
    params: { limit: logLimit.value },
    responseType: 'blob',
  })
  const blob = res.data instanceof Blob ? res.data : new Blob([res.data], { type: 'text/plain;charset=utf-8' })
  const disposition = String(res.headers['content-disposition'] || '')
  const filename = disposition.match(/filename="?([^";]+)"?/i)?.[1] || 'backend-logs.log'
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  URL.revokeObjectURL(url)
}

onMounted(() => {
  void refreshAll()
  refreshTimer = window.setInterval(() => void refreshAll(), 3000)
})

onUnmounted(() => {
  if (refreshTimer !== undefined) window.clearInterval(refreshTimer)
})
</script>

<style scoped>
.page-header h1 { font-size: 20px; }
.card-title { display: inline-flex; align-items: center; gap: 6px; }
.status-card { display: flex; align-items: center; gap: 12px; }
.status-dot { width: 14px; height: 14px; border-radius: 50%; flex-shrink: 0; }
.status-dot.green { background: var(--success); box-shadow: 0 0 6px rgba(var(--success-rgb), 0.4); }
.status-dot.red { background: var(--danger); box-shadow: 0 0 6px rgba(var(--danger-rgb), 0.4); }
.status-label { font-size: 12px; color: var(--text-secondary); }
.status-value { font-size: 16px; font-weight: 600; margin-top: 2px; }
.metric { margin-bottom: 16px; }
.metric-header { display: flex; justify-content: space-between; font-size: 13px; color: var(--text-regular); margin-bottom: 4px; }
.db-info { display: flex; flex-direction: column; gap: 10px; }
.db-row { display: flex; justify-content: space-between; align-items: center; font-size: 14px; }
.admin-health-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.db-label { color: var(--text-secondary); }
.db-value { font-weight: 500; }
.logs-card { margin-bottom: 24px; }
.logs-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.logs-actions { display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: 8px; }
.logs-count, .logs-hint { color: var(--el-text-color-secondary); font-size: 12px; }
.log-viewer { height: 420px; overflow: auto; padding: 10px 12px; border: 1px solid var(--el-border-color); border-radius: 6px; background: var(--el-fill-color-lighter); font-family: Consolas, "SFMono-Regular", monospace; font-size: 12px; line-height: 1.6; }
.log-line { display: grid; grid-template-columns: 150px 58px 180px minmax(0, 1fr); gap: 8px; align-items: start; min-width: 680px; white-space: pre-wrap; word-break: break-word; }
.log-time, .log-name { color: var(--el-text-color-secondary); }
.log-level { font-weight: 700; }
.level-error, .level-critical { color: var(--el-color-danger); }
.level-warning { color: var(--el-color-warning); }
.level-info { color: var(--el-color-primary); }
.level-debug { color: var(--el-text-color-secondary); }
.log-message { color: var(--el-text-color-primary); }
.log-empty { padding: 40px; color: var(--el-text-color-secondary); text-align: center; }
.logs-hint { margin-top: 8px; }
@media (max-width: 760px) {
  .logs-header { align-items: flex-start; flex-direction: column; }
  .logs-actions { justify-content: flex-start; }
}
</style>
