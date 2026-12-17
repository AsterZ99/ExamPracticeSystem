<template>
  <div class="feedback-page">
    <div class="page-header">
      <div>
        <h1>{{ isAdminRoute ? '反馈处理' : '需求与 BUG 反馈' }}</h1>
        <p>所有用户都可以浏览、补充留言和讨论，共同完善系统。</p>
      </div>
      <el-button type="primary" @click="activeTab = 'submit'">提交反馈</el-button>
    </div>

    <el-tabs v-model="activeTab">
      <el-tab-pane label="反馈墙" name="wall">
        <div class="filter-bar">
          <el-select v-model="filterType" clearable placeholder="全部类型" style="width: 140px">
            <el-option label="BUG" value="bug" />
            <el-option label="功能需求" value="feature" />
          </el-select>
          <el-select v-if="isAdminRoute" v-model="filterStatus" clearable placeholder="全部状态" style="width: 150px">
            <el-option v-for="status in statusOptions" :key="status.value" :label="status.label" :value="status.value" />
          </el-select>
          <el-button @click="loadFeedback" :loading="loading">刷新</el-button>
        </div>

        <div v-loading="loading" class="feedback-list">
          <EmptyState
            v-if="!loading && items.length === 0"
            :icon="ChatDotRound"
            title="还没有反馈"
            description="欢迎提出第一个建议，或者报告你遇到的问题。"
            action-text="提交反馈"
            data-testid="feedback-empty"
            @action="activeTab = 'submit'"
          />
          <el-card v-for="item in items" :key="item.id" class="feedback-card" shadow="never">
            <div class="feedback-card-header">
              <div class="feedback-heading">
                <el-tag :type="item.type === 'bug' ? 'danger' : 'success'" size="small">
                  {{ item.type === 'bug' ? 'BUG' : '功能需求' }}
                </el-tag>
                <h2>{{ item.title }}</h2>
              </div>
              <el-tag :type="statusTag(item.status)" effect="light">{{ statusLabel(item.status) }}</el-tag>
            </div>
            <div class="feedback-meta">
              <span>{{ item.username }}</span>
              <span>{{ formatTime(item.created_at) }}</span>
              <span v-if="item.type === 'bug'">严重程度：{{ severityLabel(item.severity) }}</span>
            </div>
            <p class="feedback-description">{{ item.description }}</p>
            <div class="feedback-footer">
              <span class="comment-count">{{ item.comment_count }} 条留言</span>
              <el-button text type="primary" @click="openDetail(item.id)">查看详情 / 留言</el-button>
            </div>
          </el-card>
        </div>
      </el-tab-pane>

      <el-tab-pane label="提交反馈" name="submit">
        <el-card class="submit-card" shadow="never">
          <template #header>提交功能需求或 BUG</template>
          <el-form label-width="105px" @submit.prevent="submitFeedback">
            <el-form-item label="反馈类型" required>
              <el-radio-group v-model="form.type">
                <el-radio value="bug">BUG 反馈</el-radio>
                <el-radio value="feature">功能需求</el-radio>
              </el-radio-group>
            </el-form-item>
            <el-form-item label="标题" required>
              <el-input v-model="form.title" maxlength="200" show-word-limit placeholder="请用一句话概括问题或需求" />
            </el-form-item>
            <el-form-item v-if="form.type === 'bug'" label="严重程度">
              <el-select v-model="form.severity" style="width: 160px">
                <el-option v-for="severity in severityOptions" :key="severity.value" :label="severity.label" :value="severity.value" />
              </el-select>
            </el-form-item>
            <el-form-item label="详细描述" required>
              <el-input v-model="form.description" type="textarea" :rows="5" maxlength="10000" show-word-limit placeholder="请描述具体情况、使用场景或期望效果" />
            </el-form-item>
            <template v-if="form.type === 'bug'">
              <el-form-item label="实际表现">
                <el-input v-model="form.actual_behavior" type="textarea" :rows="3" maxlength="5000" placeholder="实际发生了什么" />
              </el-form-item>
              <el-form-item label="复现步骤">
                <el-input v-model="form.steps_to_reproduce" type="textarea" :rows="3" maxlength="5000" placeholder="按 1、2、3 列出复现步骤" />
              </el-form-item>
              <el-form-item label="期望表现">
                <el-input v-model="form.expected_behavior" type="textarea" :rows="3" maxlength="5000" placeholder="你认为正确的表现是什么" />
              </el-form-item>
            </template>
            <el-form-item>
              <el-button type="primary" native-type="submit" :loading="submitting" :disabled="!form.title.trim() || !form.description.trim()">提交</el-button>
              <el-button @click="resetForm">清空</el-button>
            </el-form-item>
          </el-form>
        </el-card>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="detailVisible" title="反馈详情" width="min(760px, calc(100% - 24px))" destroy-on-close>
      <div v-if="detailLoading" class="dialog-loading"><el-skeleton :rows="6" animated /></div>
      <template v-else-if="detail">
        <div class="detail-header">
          <div>
            <div class="detail-title-line">
              <el-tag :type="detail.type === 'bug' ? 'danger' : 'success'">{{ detail.type === 'bug' ? 'BUG' : '功能需求' }}</el-tag>
              <h2>{{ detail.title }}</h2>
            </div>
            <div class="feedback-meta">{{ detail.username }} · {{ formatTime(detail.created_at) }}</div>
          </div>
          <el-tag :type="statusTag(detail.status)">{{ statusLabel(detail.status) }}</el-tag>
        </div>
        <el-descriptions :column="1" border class="detail-descriptions">
          <el-descriptions-item label="详细描述">{{ detail.description }}</el-descriptions-item>
          <el-descriptions-item v-if="detail.actual_behavior" label="实际表现">{{ detail.actual_behavior }}</el-descriptions-item>
          <el-descriptions-item v-if="detail.steps_to_reproduce" label="复现步骤">{{ detail.steps_to_reproduce }}</el-descriptions-item>
          <el-descriptions-item v-if="detail.expected_behavior" label="期望表现">{{ detail.expected_behavior }}</el-descriptions-item>
        </el-descriptions>

        <el-divider content-position="left">留言（{{ detail.comments.length }}）</el-divider>
        <EmptyState
          v-if="detail.comments.length === 0"
          :icon="ChatLineRound"
          title="暂无留言"
          description="还没有人参与讨论，来补充第一条信息吧。"
          compact
          data-testid="feedback-comments-empty"
        />
        <div v-else class="comment-list">
          <div v-for="comment in detail.comments" :key="comment.id" class="comment-item">
            <div class="comment-top"><strong>{{ comment.username }}</strong><span>{{ formatTime(comment.created_at) }}</span></div>
            <div class="comment-content">{{ comment.content }}</div>
          </div>
        </div>
        <el-input v-model="commentText" type="textarea" :rows="3" maxlength="5000" show-word-limit placeholder="补充信息、复现结果或讨论意见" />
        <div class="comment-actions"><el-button type="primary" size="small" :loading="commenting" :disabled="!commentText.trim()" @click="addComment">发表留言</el-button></div>

        <template v-if="isAdminRoute">
          <el-divider content-position="left">管理员处理</el-divider>
          <div class="admin-action-grid">
            <el-select v-model="adminStatus" style="width: 160px">
              <el-option v-for="status in statusOptions" :key="status.value" :label="status.label" :value="status.value" />
            </el-select>
            <el-input v-model="adminReply" type="textarea" :rows="3" maxlength="10000" placeholder="处理说明（保存后会作为管理员留言）" />
          </div>
          <div class="comment-actions"><el-button type="success" :loading="updating" @click="updateFeedback">保存处理结果</el-button></div>
        </template>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ChatDotRound, ChatLineRound } from '@element-plus/icons-vue'
import EmptyState from '../components/EmptyState.vue'
import http from '../services/http'
import { useUserStore } from '../store/user'
import type { FeedbackDetail, FeedbackItem } from '../types'
import { formatBeijingDateTime } from '../utils/time'

const route = useRoute()
const store = useUserStore()
const isAdminRoute = computed(() => route.path === '/admin/feedback' && store.user?.role === 'admin')
const activeTab = ref('wall')
const items = ref<FeedbackItem[]>([])
const loading = ref(false)
const submitting = ref(false)
const filterType = ref('')
const filterStatus = ref('')
const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<FeedbackDetail | null>(null)
const commentText = ref('')
const commenting = ref(false)
const adminStatus = ref<FeedbackItem['status']>('pending')
const adminReply = ref('')
const updating = ref(false)

const statusOptions = [
  { value: 'pending', label: '待处理' },
  { value: 'in_progress', label: '处理中' },
  { value: 'resolved', label: '已解决' },
  { value: 'rejected', label: '已驳回' },
]
const severityOptions = [
  { value: 'low', label: '低' },
  { value: 'medium', label: '中' },
  { value: 'high', label: '高' },
  { value: 'critical', label: '严重' },
]
const form = reactive({
  type: 'bug' as 'bug' | 'feature',
  title: '',
  description: '',
  expected_behavior: '',
  actual_behavior: '',
  steps_to_reproduce: '',
  severity: 'medium',
})

function statusLabel(value: FeedbackItem['status']): string {
  return statusOptions.find((item) => item.value === value)?.label || value
}

function statusTag(value: FeedbackItem['status']): 'info' | 'warning' | 'success' | 'danger' {
  return value === 'resolved' ? 'success' : value === 'rejected' ? 'danger' : value === 'in_progress' ? 'warning' : 'info'
}

function severityLabel(value: FeedbackItem['severity']): string {
  return severityOptions.find((item) => item.value === value)?.label || value
}

const formatTime = formatBeijingDateTime

async function loadFeedback() {
  loading.value = true
  try {
    const res = await http.get<FeedbackItem[]>('/feedback', {
      params: { type: filterType.value || undefined, status: isAdminRoute.value ? (filterStatus.value || undefined) : undefined },
    })
    items.value = res.data
  } finally {
    loading.value = false
  }
}

function resetForm() {
  form.type = 'bug'
  form.title = ''
  form.description = ''
  form.expected_behavior = ''
  form.actual_behavior = ''
  form.steps_to_reproduce = ''
  form.severity = 'medium'
}

async function submitFeedback() {
  if (!form.title.trim() || !form.description.trim()) return
  submitting.value = true
  try {
    await http.post('/feedback', {
      ...form,
      title: form.title.trim(),
      description: form.description.trim(),
      expected_behavior: form.expected_behavior.trim() || null,
      actual_behavior: form.actual_behavior.trim() || null,
      steps_to_reproduce: form.steps_to_reproduce.trim() || null,
    })
    ElMessage.success('反馈已提交，其他用户和管理员都可以参与讨论')
    resetForm()
    activeTab.value = 'wall'
    await loadFeedback()
  } finally {
    submitting.value = false
  }
}

async function openDetail(id: number) {
  detailVisible.value = true
  detailLoading.value = true
  commentText.value = ''
  try {
    const res = await http.get<FeedbackDetail>(`/feedback/${id}`)
    detail.value = res.data
    adminStatus.value = res.data.status
    adminReply.value = res.data.admin_reply || ''
  } finally {
    detailLoading.value = false
  }
}

async function addComment() {
  if (!detail.value || !commentText.value.trim()) return
  commenting.value = true
  try {
    const res = await http.post(`/feedback/${detail.value.id}/comments`, { content: commentText.value.trim() })
    detail.value.comments.push(res.data)
    detail.value.comment_count += 1
    commentText.value = ''
    const item = items.value.find((candidate) => candidate.id === detail.value?.id)
    if (item) item.comment_count = detail.value.comment_count
  } finally {
    commenting.value = false
  }
}

async function updateFeedback() {
  if (!detail.value) return
  updating.value = true
  try {
    const res = await http.patch<FeedbackItem>(`/feedback/${detail.value.id}`, { status: adminStatus.value, admin_reply: adminReply.value.trim() || null })
    detail.value = { ...detail.value, ...res.data }
    ElMessage.success('处理结果已保存')
    await loadFeedback()
  } finally {
    updating.value = false
  }
}

watch([filterType, filterStatus, isAdminRoute], () => void loadFeedback())
onMounted(() => void loadFeedback())
</script>

<style scoped>
.feedback-page { max-width: 1200px; margin: 0 auto; padding: 0 16px 32px; }
.page-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; margin-bottom: 16px; }
.page-header h1 { margin: 0 0 6px; }
.page-header p { margin: 0; color: var(--el-text-color-secondary); }
.filter-bar { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }
.feedback-list { min-height: 180px; }
.feedback-card { margin-bottom: 12px; }
.feedback-card-header, .feedback-footer, .detail-header, .comment-top { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.feedback-heading, .detail-title-line { display: flex; align-items: center; gap: 9px; min-width: 0; }
.feedback-heading h2, .detail-title-line h2 { margin: 0; font-size: 17px; color: var(--el-text-color-primary); overflow-wrap: anywhere; }
.feedback-meta { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 8px; color: var(--el-text-color-secondary); font-size: 13px; }
.feedback-description { margin: 14px 0; color: var(--el-text-color-regular); line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; }
.feedback-footer { border-top: 1px solid var(--el-border-color-lighter); padding-top: 9px; }
.comment-count { color: var(--el-text-color-secondary); font-size: 13px; }
.submit-card { max-width: 900px; }
.detail-descriptions { margin-top: 18px; }
.comment-list { display: flex; flex-direction: column; gap: 8px; margin-bottom: 12px; }
.comment-item { padding: 10px 12px; border-radius: 6px; background: var(--el-fill-color-light); }
.comment-top span { color: var(--el-text-color-secondary); font-size: 12px; }
.comment-content { margin-top: 6px; color: var(--el-text-color-regular); white-space: pre-wrap; line-height: 1.6; overflow-wrap: anywhere; }
.comment-actions { display: flex; justify-content: flex-end; margin-top: 10px; }
.admin-action-grid { display: grid; grid-template-columns: 170px 1fr; gap: 12px; align-items: start; }
.dialog-loading { min-height: 240px; }
@media (max-width: 640px) {
  .page-header, .feedback-card-header, .detail-header { align-items: flex-start; flex-direction: column; }
  .admin-action-grid { grid-template-columns: 1fr; }
}
</style>
