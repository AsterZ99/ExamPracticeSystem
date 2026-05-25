<template>
  <div class="supplement-section">
    <el-divider />
    <div class="supplement-header">
      <span class="supplement-title">知识补充（{{ approved.length }}）</span>
      <el-tooltip content="提交本题相关知识点的补充说明，管理员审批后对所有人可见" placement="top">
        <el-button text type="primary" size="small" @click="showForm = !showForm">
          {{ showForm ? '收起' : '补充知识' }}
        </el-button>
      </el-tooltip>
    </div>

    <div v-if="showForm" class="supplement-form">
      <el-input
        v-model="newContent"
        type="textarea"
        :rows="3"
        placeholder="输入知识点补充内容..."
        :disabled="submitting"
      />
      <div class="supplement-form-actions">
        <el-button type="primary" size="small" @click="submit" :loading="submitting" :disabled="!newContent.trim()">提交</el-button>
      </div>
    </div>

    <div v-loading="loading" class="supplement-list">
      <div v-if="approved.length === 0 && pending.length === 0" class="supplement-empty">暂无知识补充</div>
      <div v-for="s in pending" :key="'p'+s.id" class="supplement-item pending-item">
        <div class="supplement-meta">
          <span class="supplement-author">{{ s.username }}</span>
          <el-tag size="small" type="warning">待审批</el-tag>
          <span class="supplement-time">{{ formatTime(s.created_at) }}</span>
        </div>
        <div class="supplement-content">{{ s.content }}</div>
      </div>
      <div v-for="s in approved" :key="'a'+s.id" class="supplement-item">
        <div class="supplement-meta">
          <span class="supplement-author">{{ s.username }}</span>
          <el-tag size="small" type="success">已采纳</el-tag>
          <span class="supplement-time">{{ formatTime(s.created_at) }}</span>
        </div>
        <div class="supplement-content">{{ s.content }}</div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, computed } from 'vue'
import http from '../services/http'
import { ElMessage } from 'element-plus'

const props = defineProps<{ questionId: number }>()

interface Supplement {
  id: number
  question_id: number
  user_id: number
  username: string
  content: string
  status: string
  created_at: string
}
const loading = ref(false)
const supplements = ref<Supplement[]>([])
const showForm = ref(false)
const newContent = ref('')
const submitting = ref(false)

const approved = computed(() => supplements.value.filter(s => s.status === 'approved'))
const pending = computed(() => supplements.value.filter(s => s.status === 'pending'))

function formatTime(ts: string): string {
  try {
    return new Date(ts).toLocaleString('zh-CN')
  } catch { return ts }
}

async function fetchSupplements() {
  loading.value = true
  try {
    const res = await http.get(`/questions/${props.questionId}/supplements`)
    supplements.value = res.data
  } catch { /* ignore */ }
  loading.value = false
}

async function submit() {
  if (!newContent.value.trim()) return
  submitting.value = true
  try {
    await http.post(`/questions/${props.questionId}/supplements`, { content: newContent.value.trim() })
    newContent.value = ''
    showForm.value = false
    ElMessage.success('已提交，等待管理员审批')
    await fetchSupplements()
  } finally {
    submitting.value = false
  }
}

onMounted(fetchSupplements)
</script>

<style scoped>
.supplement-section { margin-top: 16px; }
.supplement-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.supplement-title { font-size: 14px; font-weight: 600; color: #303133; }
.supplement-form { margin-bottom: 12px; }
.supplement-form-actions { display: flex; justify-content: flex-end; margin-top: 8px; }
.supplement-list { margin-bottom: 12px; }
.supplement-empty { color: #909399; font-size: 13px; padding: 12px 0; text-align: center; }
.supplement-item { padding: 10px 0; border-bottom: 1px solid #f0f0f0; }
.supplement-item:last-child { border-bottom: none; }
.supplement-item.pending-item { opacity: 0.7; }
.supplement-meta { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
.supplement-author { font-weight: 600; font-size: 13px; color: #409eff; }
.supplement-time { font-size: 12px; color: #909399; }
.supplement-content { font-size: 14px; color: #303133; line-height: 1.5; white-space: pre-wrap; }
</style>
