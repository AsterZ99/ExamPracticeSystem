<template>
  <div class="user-management-page">
    <el-tabs v-model="activeTab">
      <el-tab-pane label="用户管理" name="users">
        <div class="page-header">
          <h1>用户管理</h1>
          <el-button type="primary" @click="openCreate">新建用户</el-button>
        </div>

        <el-table :data="users" border stripe v-loading="loading">
          <el-table-column prop="id" label="编号" width="60" />
          <el-table-column prop="username" label="用户名" min-width="160" />
          <el-table-column prop="role" label="角色" width="100">
            <template #default="{ row }">
              <el-tag :type="row.role === 'admin' ? 'danger' : 'info'">{{ roleLabels[row.role] || row.role }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="create_time" label="注册时间" min-width="180">
            <template #default="{ row }">{{ formatBeijingDateTime(row.create_time) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="320">
            <template #default="{ row }">
              <el-button size="small" @click="openResetPassword(row)">重置密码</el-button>
              <el-button
                size="small"
                :type="row.role === 'admin' ? 'warning' : 'success'"
                :disabled="row.id === currentUserId"
                @click="toggleRole(row)"
              >
                {{ row.role === 'admin' ? '降级为用户' : '升级为管理员' }}
              </el-button>
              <el-button
                size="small"
                type="danger"
                :disabled="row.id === currentUserId"
                @click="remove(row)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane label="重置申请" name="requests">
        <h1>密码重置申请</h1>
        <el-table :data="resetRequests" border stripe v-loading="loadingRequests" empty-text="暂无待处理的申请">
          <el-table-column prop="id" label="编号" width="60" />
          <el-table-column prop="username" label="用户名" min-width="160" />
          <el-table-column prop="status" label="状态" width="100">
            <template #default="{ row }">
              <el-tag :type="row.status === 'pending' ? 'warning' : 'success'">{{ statusLabels[row.status] || row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="created_at" label="申请时间" min-width="180">
            <template #default="{ row }">{{ formatBeijingDateTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="200">
            <template #default="{ row }">
              <el-button v-if="row.status === 'pending'" size="small" type="primary" @click="openProcessRequest(row)">处理</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="dialogVisible" title="新建用户" width="400px">
      <el-form :model="form" label-width="80px">
        <el-form-item label="用户名">
          <el-input v-model="form.username" />
        </el-form-item>
        <el-form-item label="密码">
          <el-input v-model="form.password" type="password" show-password />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="form.role">
            <el-option label="普通用户" value="user" />
            <el-option label="管理员" value="admin" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="createUser" :loading="saving">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="resetDialog" :title="resetTitle" width="400px">
      <el-form label-width="80px">
        <el-form-item label="用户名">
          <el-input :model-value="resetTarget" disabled />
        </el-form-item>
        <el-form-item label="新密码">
          <el-input v-model="resetPassword" type="password" show-password />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="resetDialog = false">取消</el-button>
        <el-button type="primary" @click="confirmReset" :loading="resetting" :disabled="!resetPassword">确认重置</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import http from '../../services/http'
import { useUserStore } from '../../store/user'
import type { User } from '../../types'
import { ElMessage, ElMessageBox } from 'element-plus'
import { formatBeijingDateTime } from '../../utils/time'

interface ResetRequest {
  id: number
  username: string
  status: string
  created_at: string
  reviewed_at: string | null
}

const roleLabels: Record<string, string> = { admin: '管理员', user: '普通用户' }
const statusLabels: Record<string, string> = { pending: '待处理', approved: '已处理', rejected: '已驳回' }

const store = useUserStore()
const currentUserId = computed(() => store.user?.id)

const activeTab = ref('users')
const users = ref<User[]>([])
const resetRequests = ref<ResetRequest[]>([])
const loading = ref(false)
const loadingRequests = ref(false)

// Create user
const dialogVisible = ref(false)
const saving = ref(false)
const form = ref({ username: '', password: '', role: 'user' })

// Reset password
const resetDialog = ref(false)
const resetting = ref(false)
const resetTarget = ref('')
const resetUserId = ref(0)
const resetPassword = ref('')
const resetTitle = ref('')
const resetRequestId = ref(0)

async function fetchUsers() {
  loading.value = true
  try {
    const res = await http.get('/users')
    users.value = res.data
  } finally {
    loading.value = false
  }
}

async function fetchRequests() {
  loadingRequests.value = true
  try {
    const res = await http.get('/users/admin/password-reset-requests')
    resetRequests.value = res.data
  } finally {
    loadingRequests.value = false
  }
}

function openCreate() {
  form.value = { username: '', password: '', role: 'user' }
  dialogVisible.value = true
}

async function createUser() {
  saving.value = true
  try {
    await http.post('/users/create', form.value)
    dialogVisible.value = false
    ElMessage.success('用户创建成功')
    fetchUsers()
  } finally {
    saving.value = false
  }
}

async function toggleRole(row: User) {
  const newRole = row.role === 'admin' ? 'user' : 'admin'
  await ElMessageBox.confirm(`确定将 ${row.username} ${row.role === 'admin' ? '降级为普通用户' : '升级为管理员'}？`)
  await http.put(`/users/${row.id}/role`, { role: newRole })
  ElMessage.success('角色已更新')
  fetchUsers()
}

async function remove(row: User) {
  await ElMessageBox.confirm(`确定删除用户 ${row.username}？此操作不可恢复。`)
  await http.delete(`/users/${row.id}`)
  ElMessage.success('用户已删除')
  fetchUsers()
}

function openResetPassword(row: User) {
  resetUserId.value = row.id
  resetTarget.value = row.username
  resetPassword.value = ''
  resetTitle.value = `重置 ${row.username} 的密码`
  resetRequestId.value = 0
  resetDialog.value = true
}

function openProcessRequest(row: ResetRequest) {
  resetUserId.value = 0
  resetTarget.value = row.username
  resetPassword.value = ''
  resetTitle.value = `处理 ${row.username} 的密码重置申请`
  resetRequestId.value = row.id
  resetDialog.value = true
}

async function confirmReset() {
  resetting.value = true
  try {
    if (resetRequestId.value) {
      await http.put(`/users/admin/password-reset-requests/${resetRequestId.value}`, {
        password: resetPassword.value,
      })
      await fetchRequests()
    } else {
      await http.put(`/users/admin/users/${resetUserId.value}/reset-password`, {
        password: resetPassword.value,
      })
    }
    ElMessage.success(`${resetTarget.value} 的密码已重置`)
    resetDialog.value = false
  } finally {
    resetting.value = false
  }
}

onMounted(() => {
  fetchUsers()
  fetchRequests()
})
</script>

<style scoped>
.user-management-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
</style>
