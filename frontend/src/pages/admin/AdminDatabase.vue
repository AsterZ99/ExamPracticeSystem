<template>
  <div class="admin-database-page">
    <div class="page-header">
      <h1>数据库维护</h1>
      <el-button :loading="loading" @click="refresh">刷新</el-button>
    </div>

    <el-alert
      type="warning"
      :closable="false"
      show-icon
      title="恢复会覆盖当前数据库的全部数据"
      description="恢复前系统会自动备份当前库；恢复完成后会自动升级到当前程序版本。若恢复失败，系统会尝试回退到恢复前的自动备份；回退也失败时服务保持维护模式，需要人工处理。"
      style="margin-bottom: 20px"
    />

    <el-row :gutter="16" style="margin-bottom: 20px">
      <el-col :span="6">
        <el-card shadow="never">
          <div class="stat">
            <div class="stat-label">当前库版本</div>
            <div class="stat-value">{{ status?.current_revision || '未初始化' }}</div>
          </div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <div class="stat">
            <div class="stat-label">程序目标版本</div>
            <div class="stat-value">{{ status?.head_revision || '-' }}</div>
          </div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <div class="stat">
            <div class="stat-label">升级状态</div>
            <div class="stat-value">
              <el-tag v-if="status?.needs_upgrade" type="warning">需要升级</el-tag>
              <el-tag v-else-if="status?.initialized" type="success">已是最新</el-tag>
              <el-tag v-else type="info">未初始化</el-tag>
            </div>
          </div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <div class="stat">
            <div class="stat-label">维护模式</div>
            <div class="stat-value">
              <el-tag v-if="status?.maintenance?.active" type="danger">维护中</el-tag>
              <el-tag v-else type="success">正常服务</el-tag>
            </div>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-card v-if="task" shadow="never" style="margin-bottom: 20px">
      <template #header>
        <span>恢复进度（任务 {{ task.id.slice(0, 8) }}）</span>
      </template>
      <el-progress :percentage="task.progress" :status="progressStatus" :stroke-width="18" />
      <p class="task-message">
        {{ task.message }}
        <span v-if="task.error" class="task-error">（{{ task.error }}）</span>
      </p>
      <p v-if="task.status === 'failed'" class="task-hint">
        提示：若提示已回退，可刷新后再次尝试；若提示保持维护模式，请人工检查数据库状态，必要时用命令行恢复。
      </p>
    </el-card>

    <el-card shadow="never">
      <template #header>
        <div class="card-header">
          <span>数据库备份</span>
          <span class="hint">备份目录：{{ status?.backup_dir || '-' }}（保留最近 {{ status?.backup_count ?? 0 }} 份）</span>
        </div>
      </template>
      <el-table :data="backups" v-loading="loading" stripe>
        <el-table-column prop="created_at" label="时间" width="220" />
        <el-table-column label="大小" width="110">
          <template #default="{ row }">{{ fmtBytes(row.size_bytes) }}</template>
        </el-table-column>
        <el-table-column prop="reason" label="来源" width="140" />
        <el-table-column label="版本" width="200">
          <template #default="{ row }">{{ row.from_revision || '?' }} → {{ row.to_revision || 'head' }}</template>
        </el-table-column>
        <el-table-column label="校验" width="100">
          <template #default="{ row }">
            <el-tag :type="row.valid ? 'success' : 'danger'">{{ row.valid ? '完整' : '不完整' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="140">
          <template #default="{ row }">
            <el-button
              type="danger"
              size="small"
              plain
              :disabled="!row.valid || restoring"
              @click="openRestore(row)"
            >
              恢复
            </el-button>
          </template>
        </el-table-column>
        <template #empty>暂无备份</template>
      </el-table>
    </el-card>

    <el-dialog v-model="dialogVisible" title="确认恢复数据库" width="520px">
      <el-alert
        type="error"
        :closable="false"
        show-icon
        title="此操作会覆盖当前全部数据"
        description="恢复期间系统进入维护模式，业务请求会被拒绝；恢复完成后自动升级到当前版本。"
        style="margin-bottom: 16px"
      />
      <p>将恢复备份：<strong>{{ selected?.id }}</strong></p>
      <p>备份时间：{{ selected?.created_at }}</p>
      <p>版本：{{ selected?.from_revision || '?' }} → {{ selected?.to_revision || 'head' }}</p>
      <p style="margin-top: 16px">请输入确认词 <strong>恢复</strong> 以继续：</p>
      <el-input v-model="confirmWord" placeholder="恢复" maxlength="8" />
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="danger" :disabled="confirmWord.trim() !== '恢复'" :loading="submitting" @click="submitRestore">
          确认恢复
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import http from '../../services/http'

interface MaintenanceState {
  active: boolean
  reason: string
  started_at: number | null
}

interface DatabaseStatus {
  initialized: boolean
  current_revision: string | null
  head_revision: string | null
  needs_upgrade: boolean
  maintenance: MaintenanceState
  backup_dir: string
  backup_count: number
  restore_running: boolean
}

interface BackupItem {
  id: string
  created_at: string
  size_bytes: number
  reason: string | null
  from_revision: string | null
  to_revision: string | null
  valid: boolean
}

interface RestoreTask {
  id: string
  status: 'running' | 'succeeded' | 'failed'
  phase: string
  progress: number
  message: string
  error: string | null
  backup_id: string
}

const status = ref<DatabaseStatus | null>(null)
const backups = ref<BackupItem[]>([])
const task = ref<RestoreTask | null>(null)
const loading = ref(false)
const submitting = ref(false)
const dialogVisible = ref(false)
const selected = ref<BackupItem | null>(null)
const confirmWord = ref('')

let pollTimer: number | undefined
// 恢复期间 public schema 会被重建，轮询可能短暂拿到 503/网络错误；
// 这里不立即停止，而是按次数上限继续重试，恢复完成后自然恢复。
let pollFailures = 0
const MAX_POLL_FAILURES = 300

const restoring = computed(() => task.value?.status === 'running' || status.value?.restore_running === true)
const progressStatus = computed(() => {
  if (!task.value) return undefined
  if (task.value.status === 'succeeded') return 'success'
  if (task.value.status === 'failed') return 'exception'
  return undefined
})

function fmtBytes(bytes: number): string {
  if (!bytes) return '0 B'
  const k = 1024
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const i = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(k)))
  return `${(bytes / Math.pow(k, i)).toFixed(1)} ${units[i]}`
}

async function fetchStatus() {
  const res = await http.get<DatabaseStatus>('/admin/database/status')
  status.value = res.data
}

async function fetchBackups() {
  const res = await http.get<{ backups: BackupItem[] }>('/admin/database/backups')
  backups.value = res.data.backups
}

async function refresh() {
  loading.value = true
  try {
    await Promise.all([fetchStatus(), fetchBackups()])
  } catch (error) {
    ElMessage.error('加载数据库状态失败')
  } finally {
    loading.value = false
  }
}

function openRestore(row: BackupItem) {
  selected.value = row
  confirmWord.value = ''
  dialogVisible.value = true
}

async function submitRestore() {
  if (!selected.value) return
  submitting.value = true
  try {
    const res = await http.post<RestoreTask>('/admin/database/restore', {
      backup_id: selected.value.id,
      confirm: confirmWord.value.trim(),
    })
    task.value = res.data
    dialogVisible.value = false
    startPolling()
    ElMessage.success('恢复任务已开始')
  } catch (error: unknown) {
    const detail = (error as { response?: { data?: { detail?: { message?: string } } } }).response?.data?.detail
    ElMessage.error(detail?.message || '启动恢复失败')
  } finally {
    submitting.value = false
  }
}

function startPolling() {
  stopPolling()
  pollFailures = 0
  pollTimer = window.setInterval(async () => {
    if (!task.value) return
    try {
      const res = await http.get<RestoreTask>(`/admin/database/restore/${task.value.id}`)
      task.value = res.data
      if (res.data.status !== 'running') {
        stopPolling()
        await refresh()
        if (res.data.status === 'succeeded') {
          ElMessage.success('数据库恢复完成')
        } else {
          ElMessage.error(res.data.message || '数据库恢复失败')
        }
      }
    } catch (error: unknown) {
      const status = (error as { response?: { status?: number } }).response?.status
      if (status === 401 || status === 403) {
        // 恢复后备份中的管理员账号/令牌版本可能与当前不同：恢复本身不受影响，
        // 只是当前登录态失效，提示重新登录而不是静默跳走。
        stopPolling()
        ElMessage.warning('恢复可能已完成，但登录状态已失效，请重新登录后刷新本页查看结果')
        return
      }
      pollFailures += 1
      if (pollFailures > MAX_POLL_FAILURES) {
        stopPolling()
        ElMessage.error('恢复进度轮询超时，请刷新页面查看结果')
      }
    }
  }, 2000)
}

function stopPolling() {
  if (pollTimer !== undefined) {
    window.clearInterval(pollTimer)
    pollTimer = undefined
  }
}

onMounted(async () => {
  await refresh()
  if (status.value?.restore_running) {
    const res = await http.get<{ tasks: RestoreTask[] }>('/admin/database/restore')
    const running = res.data.tasks.find((item) => item.status === 'running')
    if (running) {
      task.value = running
      startPolling()
    }
  }
})

onUnmounted(stopPolling)
</script>

<style scoped>
.admin-database-page {
  padding: 20px;
}
.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}
.page-header h1 {
  margin: 0;
  font-size: 22px;
}
.stat-label {
  font-size: 13px;
  color: var(--el-text-color-secondary);
  margin-bottom: 8px;
}
.stat-value {
  font-size: 18px;
  font-weight: 600;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.hint {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.task-message {
  margin: 12px 0 0;
}
.task-error {
  color: var(--el-color-danger);
}
.task-hint {
  margin: 8px 0 0;
  font-size: 13px;
  color: var(--el-text-color-secondary);
}
</style>