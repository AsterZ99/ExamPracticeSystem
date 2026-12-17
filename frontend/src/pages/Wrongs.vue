<template>
  <div class="wrongs-page">
    <h1>错题本</h1>

    <div v-if="!retrying" class="wrongs-layout">
      <div class="wrongs-actions">
        <div class="wrongs-toolbar">
          <span class="filter-label">按题库筛选：</span>
          <el-select v-model="bankId" placeholder="全部题库" clearable style="width: 200px" @change="fetchWrongs">
            <el-option v-for="b in banks" :key="b.id" :label="b.name" :value="b.id" />
          </el-select>
        </div>
        <div class="wrongs-buttons">
          <el-button type="primary" @click="startRetry" :disabled="!unmasteredCount">重练错题 ({{ unmasteredCount }})</el-button>
          <el-button type="danger" @click="clearAll" :disabled="!questions.length">清空错题</el-button>
          <el-button @click="removeMastered" :disabled="!hasMastered">一键移除已掌握</el-button>
        </div>
      </div>

      <el-table :data="paginatedQuestions" border stripe v-loading="loading">
        <el-table-column prop="id" label="编号" width="60" />
        <el-table-column prop="content" label="题干" min-width="200" show-overflow-tooltip />
        <el-table-column label="题型" width="80">
          <template #default="{ row }">{{ typeLabel(row.type) }}</template>
        </el-table-column>
        <el-table-column label="错误次数" width="90">
          <template #default="{ row }">{{ row.wrong_count }} 次</template>
        </el-table-column>
        <el-table-column label="连续答对" width="90">
          <template #default="{ row }">{{ row.streak }} / 3</template>
        </el-table-column>
        <el-table-column label="状态" width="80">
          <template #default="{ row }">
            <el-tag v-if="row.mastered" type="success" size="small">已掌握</el-tag>
            <el-tag v-else type="danger" size="small">未掌握</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="160" fixed="right">
          <template #default="{ row }">
            <el-button @click="viewWrong(row)" type="primary" plain size="small">查看错题</el-button>
            <el-button @click="remove(row.id)" type="danger" size="small">移除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination
        v-if="questions.length > pageSize"
        v-model:current-page="pageNum"
        v-model:page-size="pageSize"
        :total="questions.length"
        :page-sizes="[10, 20, 50]"
        layout="sizes, prev, pager, next"
        background
        style="margin-top:16px; justify-content:center"
      />
      <el-empty v-if="!questions.length" description="暂无错题，继续加油！" />
    </div>

    <div v-else class="retry-layout">
      <div class="retry-sidebar">
        <div class="sidebar-header">题目列表</div>
        <QuestionNavigator
          :items="retryNavigatorItems"
          :current-index="retryIndex"
          :group-by-type="true"
          @select="goToRetry"
        />
      </div>

      <div class="retry-main">
        <div class="top-bar">
          <div class="progress-info">
            <span class="q-position">第 {{ retryIndex + 1 }} / {{ retryQuestions.length }} 题</span>
            <el-tag>{{ typeLabel(currentRetryQuestion.type) }}</el-tag>
          </div>
        </div>

        <el-card class="question-card" shadow="never">
          <div class="question-content">{{ currentRetryQuestion.content }}</div>

          <div v-if="currentRetryQuestion.type === 'single'" class="options">
            <div
              v-for="(opt, j) in currentRetryQuestion.options"
              :key="j"
              class="option-item"
              :class="retryOptionClass(opt)"
              @click="answerRetrySingle(opt)"
            >
              <el-radio :value="opt" :model-value="retryAnswer === opt" class="option-radio">
                {{ String.fromCharCode(65 + j) }}. {{ opt }}
              </el-radio>
            </div>
          </div>

          <div v-if="currentRetryQuestion.type === 'multiple'" class="options">
            <div
              v-for="(opt, j) in currentRetryQuestion.options"
              :key="j"
              class="option-item"
              :class="retryOptionClass(opt)"
            >
              <el-checkbox
                :label="opt"
                :model-value="retryArrAnswer.includes(opt)"
                @change="toggleMultipleRetry(opt)"
                class="option-checkbox"
              >
                {{ String.fromCharCode(65 + j) }}. {{ opt }}
              </el-checkbox>
            </div>
            <div class="multi-actions" v-if="currentRetryQuestion.type === 'multiple'">
              <el-button type="primary" size="small" @click="confirmMultipleRetry" :disabled="!retryArrAnswer.length">确认选择</el-button>
            </div>
          </div>

          <div v-if="currentRetryQuestion.type === 'judge'" class="options">
            <div
              v-for="val in ['正确', '错误']"
              :key="val"
              class="option-item"
              :class="retryOptionClass(val)"
              @click="answerRetrySingle(val)"
            >
              <el-radio :value="val" :model-value="retryAnswer === val" class="option-radio">
                {{ val }}
              </el-radio>
            </div>
          </div>

          <div v-if="currentRetryQuestion.type === 'fill' || currentRetryQuestion.type === 'essay'" class="fill-area">
            <el-input v-model="retryAnswer" type="textarea" :rows="3" placeholder="请输入答案" />
            <el-button type="primary" size="small" class="fill-btn" @click="confirmFillRetry" :disabled="!retryAnswer.trim()">确认</el-button>
          </div>

          <div v-if="retryFeedback" class="feedback" :class="retryFeedback.correct ? 'correct' : 'wrong'">
            <span class="feedback-icon">{{ retryFeedback.correct ? '✓' : '✗' }}</span>
          <div class="feedback-text">
            <span>{{ retryFeedback.correct ? '回答正确' : '回答错误' }}</span>
            <span v-if="!retryFeedback.correct">正确答案：</span>
            <span v-if="!retryFeedback.correct" v-for="(line, index) in formatAnswerLines(currentRetryQuestion.answer, currentRetryQuestion.options, currentRetryQuestion.type)" :key="index">{{ line }}</span>
            </div>
          </div>

          <template v-if="retryFeedback">
            <div v-if="currentRetryQuestion.explanation" class="explanation-box">
              <div class="explanation-title">
                解析<AiOriginTag :origin="currentRetryQuestion.explanation_origin" />
              </div>
              <div class="explanation-content"><MdPreview :modelValue="currentRetryQuestion.explanation" /></div>
            </div>
            <div class="supplement-wrapper">
              <SupplementSubmit :key="currentRetryQuestion.id" :question-id="currentRetryQuestion.id" />
            </div>
          </template>
        </el-card>

        <div class="bottom-bar">
          <el-button @click="exitRetry">返回错题本</el-button>
          <div class="nav-buttons">
            <el-button v-if="retryIndex > 0" @click="prevRetry">上一题</el-button>
            <el-button v-if="retryIndex < retryQuestions.length - 1" type="primary" @click="nextRetry" :disabled="!retryAnswerGiven">下一题</el-button>
            <el-button v-else type="success" @click="finishRetry" :disabled="!retryAnswerGiven" :loading="submitting">完成重练</el-button>
          </div>
        </div>
      </div>
    </div>

    <QuestionReviewDialog
      v-model="reviewVisible"
      :question="selectedWrong"
      :stats="selectedWrong"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useUserStore } from '../store/user'
import http from '../services/http'
import type { Question, QuestionBank } from '../types'
import { ElMessage, ElMessageBox } from 'element-plus'
import SupplementSubmit from '../components/SupplementSubmit.vue'
import { MdPreview } from 'md-editor-v3'
import AiOriginTag from '../components/AiOriginTag.vue'
import QuestionReviewDialog from '../components/QuestionReviewDialog.vue'
import QuestionNavigator from '../components/QuestionNavigator.vue'
import type { NavigatorItem } from '../utils/questionNavigator'
import 'md-editor-v3/lib/style.css'
import { preferredBankId } from '../utils/banks'
import { formatAnswerLines } from '../utils/answers'

interface WrongQuestion extends Question {
  wrong_count: number
  last_attempt: string | null
  streak: number
  mastered: boolean
}

const store = useUserStore()
const loading = ref(false)
const questions = ref<WrongQuestion[]>([])
const banks = ref<QuestionBank[]>([])
const bankId = ref<number | null>(null)
const retrying = ref(false)
const retryQuestions = ref<Question[]>([])
const retryIndex = ref(0)
const retryAnswer = ref('')
const retryArrAnswer = ref<string[]>([])
const retryAnswers = ref<Record<string, string | string[]>>({})
const submitting = ref(false)
const retryFeedback = ref<{ correct: boolean } | null>(null)
const answeredSet = ref<Set<number>>(new Set())
const correctSet = ref<Set<number>>(new Set())
const confirmMode = ref(false)
const reviewVisible = ref(false)
const selectedWrong = ref<WrongQuestion | null>(null)

const pageNum = ref(1)
const pageSize = ref(20)
const paginatedQuestions = computed(() => {
  const start = (pageNum.value - 1) * pageSize.value
  return questions.value.slice(start, start + pageSize.value)
})

type MultipleAnswer = string | string[]

function normalizeMultipleAnswer(answer: MultipleAnswer): string[] {
  if (Array.isArray(answer)) {
    return answer.map((item) => item.trim()).filter(Boolean)
  }
  try {
    const parsed: unknown = JSON.parse(answer)
    if (Array.isArray(parsed)) {
      return parsed.map((item) => String(item).trim()).filter(Boolean)
    }
  } catch {
    // Legacy comma-separated answers remain readable during the migration.
  }
  return answer.split(/[，,]/).map((item) => item.trim()).filter(Boolean)
}

function normalizedMultipleSet(answer: MultipleAnswer): Set<string> {
  return new Set(normalizeMultipleAnswer(answer).map((item) => item.toUpperCase()))
}

const typeLabels: Record<string, string> = {
  single: '单选题',
  multiple: '多选题',
  judge: '判断题',
  fill: '填空题',
  essay: '简答题',
}
function typeLabel(t: string): string {
  return typeLabels[t] || t
}

const unmasteredCount = computed(() => questions.value.filter(q => !q.mastered).length)
const hasMastered = computed(() => questions.value.some(q => q.mastered))

const currentRetryQuestion = computed(() => retryQuestions.value[retryIndex.value] ?? { id: 0, type: '', content: '', options: [], answer: '', tags: [], bank_id: null })

const retryNavigatorItems = ref<NavigatorItem[]>([])

function rebuildRetryNavigatorItems() {
  retryNavigatorItems.value = retryQuestions.value.map((question, index) => ({
    id: question.id,
    index,
    type: question.type,
    state: answeredSet.value.has(question.id) ? (correctSet.value.has(question.id) ? 'correct' : 'wrong') : 'unanswered',
    marked: false,
  }))
}

function refreshRetryNavigatorItem(questionId: number) {
  const index = retryQuestions.value.findIndex((question) => question.id === questionId)
  const item = index >= 0 ? retryNavigatorItems.value[index] : undefined
  if (!item) return
  retryNavigatorItems.value[index] = {
    ...item,
    state: answeredSet.value.has(questionId) ? (correctSet.value.has(questionId) ? 'correct' : 'wrong') : 'unanswered',
  }
}

const retryAnswerGiven = computed(() => {
  if (!retryQuestions.value.length) return false
  const q = currentRetryQuestion.value
  if (q.type === 'multiple') return retryArrAnswer.value.length > 0
  return retryAnswer.value.trim() !== ''
})

function retryOptionClass(opt: string) {
  const q = currentRetryQuestion.value
  if (!answeredSet.value.has(q.id)) return ''
  const isCorrect = checkRetryAnswer(opt)
  const savedAnswer = retryAnswers.value[String(q.id)]
  const isSelected = savedAnswer !== undefined && (
    q.type === 'multiple'
      ? normalizedMultipleSet(savedAnswer).has(opt.trim().toUpperCase())
      : !Array.isArray(savedAnswer) && savedAnswer === opt
  )
  if (isCorrect) return 'correct-option'
  if (isSelected) return 'wrong-option'
  return ''
}

function checkRetryAnswer(opt: string): boolean {
  const q = currentRetryQuestion.value
  const correctAnswer = q.answer
  if (q.type === 'multiple') {
    return normalizedMultipleSet(correctAnswer).has(opt.trim().toUpperCase())
  }
  if (q.type === 'judge') {
    const n = (s: string) => s.replace(/[×✗xX]/g, '错').replace(/[✓✔√vV]/g, '对').trim()
    return n(opt) === n(correctAnswer)
  }
  if (q.type === 'single') return opt.trim().toUpperCase() === correctAnswer.trim().toUpperCase()
  return false
}

function answerRetrySingle(opt: string) {
  if (answeredSet.value.has(currentRetryQuestion.value.id)) return
  retryAnswer.value = opt
  saveCurrentAnswer()
  showRetryFeedback(opt)
}

function toggleMultipleRetry(opt: string) {
  if (answeredSet.value.has(currentRetryQuestion.value.id)) return
  const idx = retryArrAnswer.value.indexOf(opt)
  if (idx >= 0) retryArrAnswer.value.splice(idx, 1)
  else retryArrAnswer.value.push(opt)
}

function confirmMultipleRetry() {
  if (answeredSet.value.has(currentRetryQuestion.value.id)) return
  saveCurrentAnswer()
  const q = currentRetryQuestion.value
  const userAns = [...retryArrAnswer.value]
  const userSet = normalizedMultipleSet(userAns)
  const correctSet = normalizedMultipleSet(q.answer)
  const correct = userSet.size === correctSet.size && [...userSet].every((answer) => correctSet.has(answer))
  setRetryFeedback(correct)
}

function confirmFillRetry() {
  if (answeredSet.value.has(currentRetryQuestion.value.id)) return
  saveCurrentAnswer()
  const q = currentRetryQuestion.value
  const n = (s: string) => s.trim().toLowerCase()
  const correct = n(retryAnswer.value) === n(q.answer)
  setRetryFeedback(correct)
}

function showRetryFeedback(selected: string) {
  const q = currentRetryQuestion.value
  if (q.type === 'judge') {
    const n = (s: string) => s.replace(/[×✗xX]/g, '错').replace(/[✓✔√vV]/g, '对').trim()
    const correct = n(selected) === n(q.answer)
    setRetryFeedback(correct)
  } else {
    const correct = selected === q.answer
    setRetryFeedback(correct)
  }
}

function setRetryFeedback(correct: boolean) {
  const q = currentRetryQuestion.value
  answeredSet.value.add(q.id)
  if (correct) correctSet.value.add(q.id)
  refreshRetryNavigatorItem(q.id)
  retryFeedback.value = { correct }
}

onMounted(async () => {
  if (!store.user) return
  const bankRes = await http.get('/banks')
  banks.value = bankRes.data
  bankId.value = preferredBankId(banks.value)
  await fetchWrongs()
})

async function fetchWrongs() {
  if (!store.user) return
  loading.value = true
  try {
    const params: Record<string, string | number> = {}
    if (bankId.value !== null) params.bank_id = bankId.value
    const res = await http.get(`/users/${store.user.id}/wrongs`, { params })
    questions.value = res.data
  } finally {
    loading.value = false
  }
}

async function remove(questionId: number) {
  if (!store.user) return
  await http.delete(`/users/${store.user.id}/wrongs/${questionId}`)
  questions.value = questions.value.filter((q) => q.id !== questionId)
  ElMessage.success('已移除')
}

function viewWrong(question: WrongQuestion) {
  selectedWrong.value = question
  reviewVisible.value = true
}

async function removeMastered() {
  if (!store.user) return
  try {
    await ElMessageBox.confirm('确定一键移除所有已掌握错题吗？', '提示')
  } catch { return }
  for (const q of questions.value.filter(q => q.mastered)) {
    await http.delete(`/users/${store.user.id}/wrongs/${q.id}`)
  }
  questions.value = questions.value.filter(q => !q.mastered)
  ElMessage.success('已移除所有已掌握错题')
}

function exitRetry() {
  retrying.value = false
  fetchWrongs()
}

async function clearAll() {
  if (!store.user) return
  try {
    await ElMessageBox.confirm('确定清空所有错题吗？此操作不可恢复。', '提示')
  } catch { return }
  await http.delete(`/users/${store.user.id}/wrongs`)
  questions.value = []
  ElMessage.success('错题已清空')
}

async function startRetry() {
  if (!store.user) return
  // el-select 清空时会把 v-model 置为 undefined（而不是 null），仅用 `!== null`
  // 判断会拼出 `bank_id=undefined` 触发后端 int 解析 422。只有确实选中题库时才携带。
  const selectedBankId = bankId.value
  const retryUrl = selectedBankId !== null && selectedBankId !== undefined
    ? `/users/${store.user.id}/wrongs/retry?bank_id=${selectedBankId}`
    : `/users/${store.user.id}/wrongs/retry`
  const res = await http.post(retryUrl)
  retryQuestions.value = res.data
  retryIndex.value = 0
  retryAnswer.value = ''
  retryArrAnswer.value = []
  retryAnswers.value = {}
  retryFeedback.value = null
  answeredSet.value = new Set()
  correctSet.value = new Set()
  rebuildRetryNavigatorItems()
  confirmMode.value = false
  retrying.value = true
}

function goToRetry(i: number) {
  if (i < 0 || i >= retryQuestions.value.length) return
  saveCurrentAnswer()
  retryIndex.value = i
  loadCurrentAnswer()
  const q = retryQuestions.value[i]
  if (answeredSet.value.has(q.id)) {
    retryFeedback.value = {
      correct: correctSet.value.has(q.id)
    }
  } else {
    retryFeedback.value = null
  }
}

function prevRetry() {
  if (retryIndex.value > 0) {
    saveCurrentAnswer()
    retryIndex.value--
    loadCurrentAnswer()
    const q = currentRetryQuestion.value
    if (answeredSet.value.has(q.id)) {
      retryFeedback.value = { correct: correctSet.value.has(q.id) }
    } else {
      retryFeedback.value = null
    }
  }
}

function nextRetry() {
  if (retryIndex.value < retryQuestions.value.length - 1) {
    saveCurrentAnswer()
    retryIndex.value++
    loadCurrentAnswer()
    const q = currentRetryQuestion.value
    if (answeredSet.value.has(q.id)) {
      retryFeedback.value = { correct: correctSet.value.has(q.id) }
    } else {
      retryFeedback.value = null
    }
  }
}

function saveCurrentAnswer() {
  const q = currentRetryQuestion.value
  if (q.type === 'multiple') {
    retryAnswers.value[String(q.id)] = [...retryArrAnswer.value]
  } else {
    retryAnswers.value[String(q.id)] = retryAnswer.value
  }
}

function loadCurrentAnswer() {
  const q = currentRetryQuestion.value
  const saved = retryAnswers.value[String(q.id)]
  if (saved !== undefined) {
    if (Array.isArray(saved)) {
      retryArrAnswer.value = saved
      retryAnswer.value = ''
    } else {
      retryAnswer.value = saved as string
      retryArrAnswer.value = []
    }
  } else {
    retryAnswer.value = ''
    retryArrAnswer.value = []
  }
}

function onKeydown(e: KeyboardEvent) {
  if (!retrying.value) return
  if (e.key === 'ArrowLeft' && retryIndex.value > 0) {
    e.preventDefault()
    prevRetry()
  } else if (e.key === 'ArrowRight' && retryIndex.value < retryQuestions.value.length - 1 && retryAnswerGiven.value) {
    e.preventDefault()
    nextRetry()
  }
}

onMounted(() => document.addEventListener('keydown', onKeydown))
onUnmounted(() => document.removeEventListener('keydown', onKeydown))

async function finishRetry() {
  saveCurrentAnswer()
  if (!store.user) return
  submitting.value = true
  try {
    const body = Object.entries(retryAnswers.value).map(([qid, ans]) => ({
      question_id: Number(qid),
      // Keep multiple-choice answers structured all the way to the API.  The
      // backend still accepts legacy JSON strings from older clients.
      user_answer: Array.isArray(ans) ? ans : String(ans),
    }))
    await http.post(`/users/${store.user.id}/wrongs/retry-submit`, body)
    ElMessage.success('重练完成！已掌握的问题将自动标记')
    retrying.value = false
    await fetchWrongs()
  } catch {
    ElMessage.error('提交失败')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.wrongs-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.wrongs-layout { }
.wrongs-actions { margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; }
.wrongs-toolbar { display: flex; align-items: center; gap: 8px; }
.wrongs-buttons { display: flex; gap: 8px; flex-wrap: wrap; }
.filter-label { font-size: 14px; color: var(--el-text-color-secondary); white-space: nowrap; }

.retry-layout { display: flex; gap: 20px; align-items: flex-start; }
.retry-sidebar { width: clamp(180px, 25vw, 400px); flex-shrink: 0; border: 1px solid var(--el-border-color-light); border-radius: 6px; overflow: hidden; max-height: calc(100vh - 140px); position: sticky; top: 12px; display: flex; flex-direction: column; background: var(--el-bg-color); }
.retry-main { flex: 1; min-width: 0; }

.sidebar-header { padding: 10px 14px; font-weight: 600; font-size: 14px; background: var(--el-fill-color-light); border-bottom: 1px solid var(--el-border-color-light); flex-shrink: 0; color: var(--el-text-color-primary); }

.top-bar { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.progress-info { display: flex; align-items: center; gap: 12px; }
.q-position { font-size: 16px; font-weight: 600; }

.question-card { margin-bottom: 16px; }
.question-content { font-size: 16px; line-height: 1.6; margin-bottom: 20px; white-space: pre-wrap; }

.options { display: flex; flex-direction: column; gap: 8px; }
.option-item { border: 1px solid var(--el-border-color); border-radius: 6px; padding: 10px 16px; cursor: pointer; transition: all 0.15s; word-break: break-word; white-space: pre-wrap; }
.option-item:hover { border-color: var(--el-color-primary); background: var(--el-fill-color); }
.option-item.correct-option { border-color: var(--el-color-success); background: var(--el-color-success-light-9); }
.option-item.wrong-option { border-color: var(--el-color-danger); background: var(--el-color-danger-light-9); }
.option-radio, .option-checkbox { width: 100%; }

.multi-actions { margin-top: 8px; }

.fill-area { display: flex; gap: 8px; }
.fill-btn { flex-shrink: 0; }

.feedback { display: flex; align-items: center; gap: 12px; padding: 12px 16px; border-radius: 6px; margin-top: 16px; }
.feedback.correct { background: var(--el-color-success-light-9); color: var(--el-color-success); }
.feedback.wrong { background: var(--el-color-danger-light-9); color: var(--el-color-danger); }
.feedback-icon { font-size: 24px; font-weight: 700; }
.feedback-text { font-size: 14px; }
.feedback-text span { display: block; margin-top: 2px; color: var(--el-text-color-secondary); }

.explanation-box { margin-top: 16px; padding: 12px 16px; background: var(--el-color-warning-light-9); border-left: 4px solid var(--el-color-warning); border-radius: 4px; }
.explanation-title { font-weight: 600; font-size: 14px; color: var(--el-color-warning); margin-bottom: 6px; }
.explanation-content { margin-top: 6px; }
.supplement-wrapper { margin-top: 8px; }

.bottom-bar { display: flex; align-items: center; justify-content: space-between; margin-top: 8px; }
.nav-buttons { display: flex; gap: 8px; }
@media (max-width: 767px) {
  .retry-layout { flex-direction: column; }
  .retry-sidebar { width: 100%; max-height: none; position: static; }
  .retry-main { width: 100%; }
}
</style>
