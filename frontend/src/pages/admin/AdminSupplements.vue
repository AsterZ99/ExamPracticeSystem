<template>
  <div>
    <h1>知识补充审批</h1>

    <el-tabs v-model="activeTab">
      <el-tab-pane label="待审批" name="pending">
        <el-table :data="pendingItems" border stripe v-loading="loading" empty-text="暂无待审批的知识补充">
          <el-table-column prop="id" label="ID" width="60" />
          <el-table-column prop="question_id" label="题目ID" width="80" />
          <el-table-column prop="username" label="用户" width="100" />
          <el-table-column prop="content" label="内容" min-width="300" show-overflow-tooltip />
          <el-table-column prop="created_at" label="提交时间" width="160">
            <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="160">
            <template #default="{ row }">
              <el-button size="small" type="success" @click="approve(row.id)" :loading="loadingAction === row.id">采纳</el-button>
              <el-button size="small" type="danger" @click="reject(row.id)" :loading="loadingAction === row.id">驳回</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
      <el-tab-pane label="已采纳" name="approved">
        <el-table :data="approvedItems" border stripe empty-text="暂无已采纳的知识补充">
          <el-table-column prop="id" label="ID" width="60" />
          <el-table-column prop="question_id" label="题目ID" width="80" />
          <el-table-column prop="username" label="用户" width="100" />
          <el-table-column prop="content" label="内容" min-width="300" show-overflow-tooltip />
          <el-table-column prop="reviewed_at" label="审批时间" width="160">
            <template #default="{ row }">{{ formatTime(row.reviewed_at) }}</template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
      <el-tab-pane label="已驳回" name="rejected">
        <el-table :data="rejectedItems" border stripe empty-text="暂无已驳回的知识补充">
          <el-table-column prop="id" label="ID" width="60" />
          <el-table-column prop="question_id" label="题目ID" width="80" />
          <el-table-column prop="username" label="用户" width="100" />
          <el-table-column prop="content" label="内容" min-width="300" show-overflow-tooltip />
        </el-table>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import http from '../../services/http'
import { ElMessage } from 'element-plus'

interface Supplement {
  id: number
  question_id: number
  user_id: number
  username: string
  content: string
  status: string
  created_at: string
  reviewed_at: string | null
}

const activeTab = ref('pending')
const items = ref<Supplement[]>([])
const loading = ref(false)
const loadingAction = ref<number | null>(null)

const pendingItems = computed(() => items.value.filter(s => s.status === 'pending'))
const approvedItems = computed(() => items.value.filter(s => s.status === 'approved'))
const rejectedItems = computed(() => items.value.filter(s => s.status === 'rejected'))

function formatTime(ts: string | null): string {
  if (!ts) return '-'
  try { return new Date(ts).toLocaleString('zh-CN') } catch { return ts }
}

async function fetchAll() {
  loading.value = true
  try {
    const [pending, approved, rejected] = await Promise.all([
      http.get('/admin/supplements', { params: { status: 'pending' } }),
      http.get('/admin/supplements', { params: { status: 'approved' } }),
      http.get('/admin/supplements', { params: { status: 'rejected' } }),
    ])
    items.value = [...pending.data, ...approved.data, ...rejected.data]
  } finally {
    loading.value = false
  }
}

async function approve(id: number) {
  loadingAction.value = id
  try {
    await http.patch(`/supplements/${id}`, { status: 'approved' })
    ElMessage.success('已采纳')
    await fetchAll()
  } finally {
    loadingAction.value = null
  }
}

async function reject(id: number) {
  loadingAction.value = id
  try {
    await http.patch(`/supplements/${id}`, { status: 'rejected' })
    ElMessage.success('已驳回')
    await fetchAll()
  } finally {
    loadingAction.value = null
  }
}

onMounted(fetchAll)
</script>
