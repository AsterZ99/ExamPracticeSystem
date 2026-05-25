<template>
  <div class="comment-section">
    <el-divider />
    <div class="comment-header">
      <span class="comment-title">题目讨论（{{ comments.length }}）</span>
    </div>

    <div v-loading="loading" class="comment-list">
      <div v-if="comments.length === 0" class="comment-empty">暂无讨论，来发表第一条评论吧</div>
      <div v-for="c in comments" :key="c.id" class="comment-item">
        <div class="comment-meta">
          <span class="comment-author">{{ c.username }}</span>
          <span class="comment-time">{{ formatTime(c.created_at) }}</span>
          <el-button v-if="c.user_id === currentUserId || isAdmin" text type="danger" size="small" @click="remove(c.id)">删除</el-button>
        </div>
        <div class="comment-content">{{ c.content }}</div>
      </div>
    </div>

    <div class="comment-input-area">
      <el-input
        v-model="newComment"
        type="textarea"
        :rows="2"
        placeholder="输入评论..."
        :disabled="submitting"
      />
      <div class="comment-input-actions">
        <el-button type="primary" size="small" @click="submit" :loading="submitting" :disabled="!newComment.trim()">发表评论</el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, computed } from 'vue'
import http from '../services/http'
import { useUserStore } from '../store/user'
import { ElMessage } from 'element-plus'

const props = defineProps<{ questionId: number }>()

interface Comment {
  id: number
  question_id: number
  user_id: number
  username: string
  content: string
  created_at: string
  updated_at: string
}

const userStore = useUserStore()
const currentUserId = computed(() => userStore.user?.id ?? 0)
const isAdmin = computed(() => userStore.user?.role === 'admin')

const comments = ref<Comment[]>([])
const loading = ref(false)
const newComment = ref('')
const submitting = ref(false)

function formatTime(ts: string): string {
  try {
    const d = new Date(ts)
    return d.toLocaleString('zh-CN')
  } catch { return ts }
}

async function fetchComments() {
  loading.value = true
  try {
    const res = await http.get(`/questions/${props.questionId}/comments`)
    comments.value = res.data
  } catch { /* ignore */ }
  loading.value = false
}

async function submit() {
  if (!newComment.value.trim()) return
  submitting.value = true
  try {
    await http.post(`/questions/${props.questionId}/comments`, { content: newComment.value.trim() })
    newComment.value = ''
    await fetchComments()
  } finally {
    submitting.value = false
  }
}

async function remove(commentId: number) {
  try {
    await http.delete(`/questions/${props.questionId}/comments/${commentId}`)
    comments.value = comments.value.filter(c => c.id !== commentId)
    ElMessage.success('已删除')
  } catch { /* ignore */ }
}

onMounted(fetchComments)
</script>

<style scoped>
.comment-section { margin-top: 16px; }
.comment-header { margin-bottom: 12px; }
.comment-title { font-size: 14px; font-weight: 600; color: #303133; }
.comment-list { margin-bottom: 12px; }
.comment-empty { color: #909399; font-size: 13px; padding: 12px 0; text-align: center; }
.comment-item { padding: 10px 0; border-bottom: 1px solid #f0f0f0; }
.comment-item:last-child { border-bottom: none; }
.comment-meta { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
.comment-author { font-weight: 600; font-size: 13px; color: #409eff; }
.comment-time { font-size: 12px; color: #909399; }
.comment-content { font-size: 14px; color: #303133; line-height: 1.5; white-space: pre-wrap; }
.comment-input-area { margin-top: 8px; }
.comment-input-actions { display: flex; justify-content: flex-end; margin-top: 8px; }
</style>
