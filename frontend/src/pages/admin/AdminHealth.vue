<template>
  <div class="admin-health-page">
    <div class="page-header"><h1>系统健康</h1></div>

    <el-row :gutter="16" style="margin-bottom:20px">
      <el-col :span="6">
        <el-card>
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
        <el-card>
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
        <el-card>
          <div class="status-card">
            <div>
              <div class="status-label">后端版本</div>
              <div class="status-value">{{ data?.backend?.version || '-' }}</div>
            </div>
          </div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card>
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
        <el-card>
          <template #header>🖥 系统资源</template>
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
        <el-card style="margin-bottom:16px">
          <template #header>🔌 数据库连接</template>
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
          </div>
        </el-card>
        <el-card>
          <template #header>📦 后端信息</template>
          <div class="db-info">
            <div class="db-row"><span class="db-label">版本</span><span class="db-value">{{ data?.backend?.version }}</span></div>
            <div class="db-row"><span class="db-label">Python 版本</span><span class="db-value">{{ data?.backend?.python_version }}</span></div>
            <div class="db-row"><span class="db-label">平台</span><span class="db-value">{{ data?.backend?.platform }}</span></div>
            <div class="db-row"><span class="db-label">主机名</span><span class="db-value">{{ data?.backend?.hostname }}</span></div>
            <div class="db-row"><span class="db-label">启动时间</span><span class="db-value">{{ data?.backend?.startup_time }}</span></div>
          </div>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import http from '../../services/http'

interface HealthData {
  status: string
  database: { status: string; ping_ms: number | null }
  backend: { version: string; python_version: string; platform: string; hostname: string; uptime_seconds: number; startup_time: string }
  system: { cpu: { percent: number; cores: number; physical_cores: number }; memory: { total: number; available: number; percent: number; used: number }; disk: { total: number; free: number; percent: number; used: number } }
}

const data = ref<HealthData | null>(null)

const health = computed(() => data.value?.status ?? 'unknown')
const dbStatus = computed(() => data.value?.database?.status ?? 'unknown')

const metrics = computed(() => {
  const sys = data.value?.system
  if (!sys) return []
  return [
    { label: 'CPU 使用率', percent: sys.cpu.percent, usage: sys.cpu.percent + '%', color: sys.cpu.percent > 80 ? '#f56c6c' : sys.cpu.percent > 50 ? '#e6a23c' : '#67c23a' },
    { label: '内存使用率', percent: sys.memory.percent, usage: fmtBytes(sys.memory.used) + ' / ' + fmtBytes(sys.memory.total), color: sys.memory.percent > 80 ? '#f56c6c' : sys.memory.percent > 50 ? '#e6a23c' : '#67c23a' },
    { label: '磁盘使用率', percent: sys.disk.percent, usage: fmtBytes(sys.disk.used) + ' / ' + fmtBytes(sys.disk.total), color: sys.disk.percent > 80 ? '#f56c6c' : sys.disk.percent > 50 ? '#e6a23c' : '#67c23a' },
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

onMounted(fetchData)
</script>

<style scoped>
.page-header h1 { font-size: 20px; }
.status-card { display: flex; align-items: center; gap: 12px; }
.status-dot { width: 14px; height: 14px; border-radius: 50%; flex-shrink: 0; }
.status-dot.green { background: #67c23a; box-shadow: 0 0 6px rgba(103,194,58,.4); }
.status-dot.red { background: #f56c6c; box-shadow: 0 0 6px rgba(245,108,108,.4); }
.status-label { font-size: 12px; color: #909399; }
.status-value { font-size: 16px; font-weight: 600; margin-top: 2px; }
.metric { margin-bottom: 16px; }
.metric-header { display: flex; justify-content: space-between; font-size: 13px; color: #606266; margin-bottom: 4px; }
.db-info { display: flex; flex-direction: column; gap: 10px; }
.db-row { display: flex; justify-content: space-between; align-items: center; font-size: 14px; }
.admin-health-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.db-label { color: #909399; }
.db-value { font-weight: 500; }
</style>
