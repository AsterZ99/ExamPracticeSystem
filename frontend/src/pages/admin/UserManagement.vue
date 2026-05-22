<template>
  <div>
    <div class="page-header">
      <h1>用户管理</h1>
      <el-button type="primary" @click="openCreate">新建用户</el-button>
    </div>

    <el-table :data="users" border stripe v-loading="loading">
      <el-table-column prop="id" label="ID" width="60" />
      <el-table-column prop="username" label="用户名" min-width="160" />
      <el-table-column prop="role" label="角色" width="100">
        <template #default="{ row }">
          <el-tag :type="row.role === 'admin' ? 'danger' : 'info'">{{ row.role }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="create_time" label="注册时间" min-width="180" />
      <el-table-column label="操作" width="220">
        <template #default="{ row }">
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
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import http from '../../services/http'
import { useUserStore } from '../../store/user'
import type { User } from '../../types'
import { ElMessage, ElMessageBox } from 'element-plus'

const store = useUserStore()
const currentUserId = computed(() => store.user?.id)

const users = ref<User[]>([])
const loading = ref(false)
const dialogVisible = ref(false)
const saving = ref(false)
const form = ref({ username: '', password: '', role: 'user' })

async function fetchUsers() {
  loading.value = true
  try {
    const res = await http.get('/users')
    users.value = res.data
  } finally {
    loading.value = false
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

onMounted(fetchUsers)
</script>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
</style>
