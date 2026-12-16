<template>
  <div class="admin-supplements-page">
    <h1>知识补充审批</h1>

    <el-tabs v-model="activeTab">
      <el-tab-pane :label="pendingTabLabel" name="pending">
        <el-table :data="pendingItems" border stripe v-loading="loading" empty-text="暂无待审批的知识补充">
          <el-table-column prop="id" label="编号" width="60" />
          <el-table-column prop="question_id" label="题目ID" width="80" />
          <el-table-column prop="username" label="用户" width="100" />
          <el-table-column prop="content" label="内容" min-width="300" show-overflow-tooltip />
          <el-table-column prop="created_at" label="提交时间" width="160">
            <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="300">
            <template #default="{ row }">
              <el-button size="small" @click="viewQuestion(row.question_id)">查看原题</el-button>
              <el-button size="small" @click="viewSupplement(row)">查看补充</el-button>
              <el-button size="small" type="success" @click="approve(row.id)" :loading="loadingAction === row.id">采纳</el-button>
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
          <el-table-column label="操作" width="100">
            <template #default="{ row }">
              <el-button size="small" @click="viewQuestion(row.question_id)">查看原题</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
      <el-tab-pane label="已驳回" name="rejected">
        <el-table :data="rejectedItems" border stripe empty-text="暂无已驳回的知识补充">
          <el-table-column prop="id" label="编号" width="60" />
          <el-table-column prop="question_id" label="题目ID" width="80" />
          <el-table-column prop="username" label="用户" width="100" />
          <el-table-column prop="content" label="内容" min-width="300" show-overflow-tooltip />
          <el-table-column label="操作" width="100">
            <template #default="{ row }">
              <el-button size="small" @click="viewQuestion(row.question_id)">查看原题</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="supplementDialog" title="知识补充内容" width="700px">
      <div v-if="viewSupplementItem" class="supplement-review">
        <div class="sr-field"><label>提交用户</label><div>{{ viewSupplementItem.username }}</div></div>
        <div class="sr-field"><label>当前解析（只读）</label>
          <MdPreview :modelValue="currentExplanation"  />
        </div>
        <div class="sr-field"><label>补充内容（可编辑）</label>
          <MdEditor v-model="supplementEditContent"  :style="{ minHeight: '200px' }" />
        </div>
      </div>
      <template #footer>
        <el-button @click="supplementDialog = false">取消</el-button>
        <el-button type="primary" @click="confirmApproveFromDialog" :loading="supplementApproving">采纳并更新解析</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="questionDialog" title="原题内容" width="700px">
      <div v-if="questionLoading" style="text-align:center;padding:20px">加载中...</div>
      <div v-else-if="questionDetail" class="question-preview">
        <div class="qp-field"><label>题目内容</label><div>{{ questionDetail.content }}</div></div>
        <div class="qp-field"><label>题型</label><div>{{ typeLabel(questionDetail.type) }}</div></div>
        <div v-if="optionsList" class="qp-field"><label>选项</label>
          <div v-for="(opt, idx) in optionsList" :key="idx">{{ letterLabel(idx) }}. {{ opt }}</div>
        </div>
        <div class="qp-field"><label>正确答案</label><div v-for="(line, index) in formatAnswerLines(questionDetail.answer, optionsList, questionDetail.type)" :key="index">{{ line }}</div></div>
        <div class="qp-field"><label>当前解析</label>
          <AiOriginTag :origin="questionDetail.explanation_origin" />
          <MdPreview :modelValue="questionDetail.explanation || ''"  />
        </div>
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import http from '../../services/http'
import { ElMessage, ElMessageBox } from 'element-plus'
import { formatBeijingDateTime } from '../../utils/time'
import { formatAnswerLines } from '../../utils/answers'
import { MdEditor, MdPreview } from 'md-editor-v3'
import AiOriginTag from '../../components/AiOriginTag.vue'
import 'md-editor-v3/lib/style.css'

interface Supplement {
  id: number
  question_id: number
  user_id: number
  username: string
  content: string
  status: string
  review_comment: string | null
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
const pendingTabLabel = computed(() => pendingItems.value.length ? `待审批 (${pendingItems.value.length})` : '待审批')

const supplementDialog = ref(false)
const supplementApproving = ref(false)
const viewSupplementItem = ref<Supplement | null>(null)
const supplementEditContent = ref('')
const currentExplanation = ref('')

const questionDialog = ref(false)
const questionLoading = ref(false)
const questionDetail = ref<any>(null)

const optionsList = computed(() => {
  if (!questionDetail.value?.options) return null
  if (Array.isArray(questionDetail.value.options)) return questionDetail.value.options
  try {
    const parsed = JSON.parse(questionDetail.value.options)
    return Array.isArray(parsed) ? parsed : null
  } catch { return null }
})

const typeLabels: Record<string, string> = { single: '单选题', multiple: '多选题', judge: '判断题', fill: '填空题', essay: '简答题' }
function typeLabel(t: string) { return typeLabels[t] || t }

function letterLabel(idx: string | number) { return String.fromCharCode(65 + Number(idx)) }

async function viewQuestion(qid: number) {
  questionLoading.value = true
  questionDialog.value = true
  try {
    const res = await http.get(`/questions/${qid}`)
    questionDetail.value = res.data
  } catch {
    questionDetail.value = null
  } finally {
    questionLoading.value = false
  }
}

function viewSupplement(row: Supplement) {
  viewSupplementItem.value = row
  supplementEditContent.value = row.content
  currentExplanation.value = ''
  supplementDialog.value = true
  http.get(`/questions/${row.question_id}`).then(res => {
    currentExplanation.value = res.data.explanation || ''
  }).catch(() => {
    currentExplanation.value = ''
  })
}

async function confirmApproveFromDialog() {
  if (!viewSupplementItem.value) return
  supplementApproving.value = true
  try {
    await http.patch(`/supplements/${viewSupplementItem.value.id}`, {
      status: 'approved',
      content: supplementEditContent.value,
    })
    ElMessage.success('已采纳并更新解析')
    supplementDialog.value = false
    await fetchAll()
  } finally {
    supplementApproving.value = false
  }
}

const formatTime = formatBeijingDateTime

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
  let reviewComment = ''
  try {
    const result = await ElMessageBox.prompt('请输入驳回意见，帮助用户修改后重新提交。', '驳回知识补充', {
      inputType: 'textarea',
      inputPlaceholder: '例如：请补充资料来源或修正答案依据（可选）',
      confirmButtonText: '确认驳回',
      cancelButtonText: '取消',
    })
    reviewComment = result.value.trim()
  } catch {
    return
  }
  loadingAction.value = id
  try {
    await http.patch(`/supplements/${id}`, { status: 'rejected', review_comment: reviewComment || null })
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
.qp-field { margin-bottom: 12px; }
.qp-field label { font-weight: 600; display: block; margin-bottom: 4px; font-size: 13px; color: var(--el-text-color-secondary); }
.qp-field > div { font-size: 14px; color: var(--el-text-color-primary); line-height: 1.6; }
.sr-field { margin-bottom: 12px; }
.sr-field label { font-weight: 600; display: block; margin-bottom: 4px; font-size: 13px; color: var(--el-text-color-secondary); }
</style>
