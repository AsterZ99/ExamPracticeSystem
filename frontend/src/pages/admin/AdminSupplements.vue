<template>
  <div class="admin-supplements-page">
    <h1>知识补充审批</h1>

    <el-tabs v-model="activeTab">
      <el-tab-pane label="待审批" name="pending">
        <el-table :data="pendingItems" border stripe v-loading="loading" empty-text="暂无待审批的知识补充">
          <el-table-column prop="id" label="编号" width="60" />
          <el-table-column prop="question_id" label="题目ID" width="80" />
          <el-table-column prop="username" label="用户" width="100" />
          <el-table-column prop="content" label="内容" min-width="300" show-overflow-tooltip />
          <el-table-column prop="created_at" label="提交时间" width="160">
            <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="180">
            <template #default="{ row }">
              <el-button size="small" type="success" @click="openApprove(row)">采纳</el-button>
              <el-button size="small" type="danger" @click="reject(row.id)" :loading="loadingAction === row.id">驳回</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
      <el-tab-pane label="已采纳" name="approved">
        <el-table :data="approvedItems" border stripe empty-text="暂无已采纳的知识补充">
          <el-table-column prop="id" label="编号" width="60" />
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
          <el-table-column prop="id" label="编号" width="60" />
          <el-table-column prop="question_id" label="题目ID" width="80" />
          <el-table-column prop="username" label="用户" width="100" />
          <el-table-column prop="content" label="内容" min-width="300" show-overflow-tooltip />
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="approveDialog" title="采纳知识补充" width="700px">
      <el-form label-position="top">
        <el-form-item label="当前解析（只读）">
          <MdPreview :modelValue="currentExplanation" />
        </el-form-item>
        <el-form-item label="用户提交内容（可编辑）">
          <MdEditor v-model="approveContent" :style="{ minHeight: '200px' }" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="approveDialog = false">取消</el-button>
        <el-button type="primary" @click="confirmApprove" :loading="approving">采纳并更新解析</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import http from '../../services/http'
import { ElMessage } from 'element-plus'
import { MdEditor, MdPreview } from 'md-editor-v3'
import 'md-editor-v3/lib/style.css'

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

// Approve dialog
const approveDialog = ref(false)
const approving = ref(false)
const currentSupplement = ref<Supplement | null>(null)
const currentExplanation = ref('')
const approveContent = ref('')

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

async function openApprove(row: Supplement) {
  currentSupplement.value = row
  approveContent.value = row.content
  try {
    const res = await http.get(`/questions/${row.question_id}`)
    currentExplanation.value = res.data.explanation || ''
  } catch {
    currentExplanation.value = ''
  }
  approveDialog.value = true
}

async function confirmApprove() {
  if (!currentSupplement.value) return
  approving.value = true
  try {
    await http.patch(`/supplements/${currentSupplement.value.id}`, {
      status: 'approved',
      content: approveContent.value,
    })
    ElMessage.success('已采纳并更新解析')
    approveDialog.value = false
    await fetchAll()
  } finally {
    approving.value = false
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

<style scoped>
.admin-supplements-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
</style>
