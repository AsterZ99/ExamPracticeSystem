<template>
  <div class="exam-layout">
    <el-card shadow="always" class="top-bar">
      <div class="top-bar-inner">
        <span class="exam-title">{{ exam.name }}</span>
        <el-tag v-if="exam.visibility" :type="visibilityTagType(exam.visibility)" size="small" effect="plain" class="visibility-tag">
          {{ visibilityLabel(exam.visibility) }}
        </el-tag>
        <span v-if="!submitted" class="exam-timer" :class="{ warning: remaining <= 300 }">
          {{ formatTime(remaining) }}
        </span>
        <span v-if="submitted" class="exam-score">
          得分: {{ result?.score }} / {{ result?.total }}
        </span>
        <span class="exam-progress">已答 {{ answeredCount }} / {{ questions.length }} 题</span>
        <el-button v-if="!submitted" type="primary" size="small" @click="submit" :loading="submitting">提交答案</el-button>
        <template v-if="submitted">
          <el-button v-if="isAdmin" size="small" type="success" @click="exportResults">导出成绩 CSV</el-button>
          <el-button size="small" @click="$router.push('/exams')">返回考试列表</el-button>
        </template>
      </div>
    </el-card>

    <div v-if="loading" class="loading-wrap">
      <el-skeleton :rows="8" animated />
    </div>

    <el-result v-else-if="loadError" icon="error" title="考试加载失败" :sub-title="loadError">
      <template #extra><el-button type="primary" @click="$router.push('/exams')">返回考试列表</el-button></template>
    </el-result>

    <div v-else class="exam-body">
      <el-card class="nav-panel" shadow="never">
        <template #header>题目导航</template>
        <div v-for="grp in questionGroups" :key="grp.label" class="nav-section">
          <div class="nav-section-title">{{ grp.label }}（{{ grp.questions.length }}题）</div>
          <div class="question-grid">
            <div
              v-for="item in grp.questions"
              :key="item.question.id"
              class="q-cell"
              :class="cellClass(item.question.id, item.index)"
              @click="goTo(item.index)"
            >
              <span class="q-num">{{ item.index + 1 }}</span>
            </div>
          </div>
        </div>
        <el-divider />
        <div class="legend" v-if="!submitted">
          <span><span class="dot current-dot" /> 当前</span>
          <span><span class="dot answered-dot" /> 已答</span>
          <span><span class="dot unanswered-dot" /> 未答</span>
        </div>
        <div class="legend" v-else>
          <span><span class="dot correct-dot" /> 正确</span>
          <span><span class="dot wrong-dot" /> 错误</span>
        </div>
      </el-card>

      <el-card class="question-panel" shadow="never">
        <template #header>
          <div class="q-header">
            <span>第 {{ currentIndex + 1 }} / {{ questions.length }} 题</span>
            <el-tag :type="tagType(question.type)" size="small">{{ typeLabel(question.type) }}</el-tag>
            <el-tag size="small" v-if="question.score">{{ question.score }}分</el-tag>
            <el-tag v-if="submitted" :type="detail?.correct ? 'success' : 'danger'" size="small">
              {{ detail?.correct ? '正确' : '错误' }}
            </el-tag>
          </div>
        </template>

        <p class="q-content">{{ question.content }}</p>

        <el-radio-group v-if="question.type === 'single'" :model-value="getAnswer(question.id)" class="options-group" :disabled="submitted" @update:model-value="setAnswer(question.id, $event)">
          <el-radio v-for="(opt, j) in question.options" :key="j" :label="opt" class="option-item" :class="{ 'correct-option': submitted && opt === question.answer, 'wrong-option': submitted && getAnswer(question.id) === opt && opt !== question.answer }" border>
            {{ String.fromCharCode(65 + j) }}. {{ opt }}
          </el-radio>
        </el-radio-group>

        <el-checkbox-group v-else-if="question.type === 'multiple'" :model-value="getArrAnswer(question.id)" class="options-group" :disabled="submitted" @update:model-value="setArrAnswer(question.id, $event)">
          <el-checkbox v-for="(opt, j) in question.options" :key="j" :label="opt" class="option-item" :class="{ 'correct-option': submitted && isCorrectMultipleOption(question, opt), 'wrong-option': submitted && getArrAnswer(question.id).includes(opt) && !isCorrectMultipleOption(question, opt) }" border>
            {{ String.fromCharCode(65 + j) }}. {{ opt }}
          </el-checkbox>
        </el-checkbox-group>
        <div v-if="!submitted && question.type === 'multiple'" style="margin-top:8px">
          <el-button size="small" @click="selectAllMultiple(question)" :disabled="question.options?.length === getArrAnswer(question.id).length">全选</el-button>
          <el-button size="small" @click="clearMultiple(question)" :disabled="getArrAnswer(question.id).length === 0">清除</el-button>
        </div>
        <div v-if="submitted && question.type === 'multiple'" class="answer-review">
          <strong>正确答案：</strong>
          <div v-for="(line, index) in formatAnswerLines(question.answer, question.options, question.type)" :key="index">{{ line }}</div>
        </div>

        <el-radio-group v-else-if="question.type === 'judge'" :model-value="getAnswer(question.id)" class="options-group" :disabled="submitted" @update:model-value="setAnswer(question.id, $event)">
          <el-radio label="正确" class="option-item" :class="{ 'correct-option': submitted && question.answer === '正确', 'wrong-option': submitted && getAnswer(question.id) === '正确' && question.answer !== '正确' }" border>正确</el-radio>
          <el-radio label="错误" class="option-item" :class="{ 'correct-option': submitted && question.answer === '错误', 'wrong-option': submitted && getAnswer(question.id) === '错误' && question.answer !== '错误' }" border>错误</el-radio>
        </el-radio-group>

        <div v-else-if="question.type === 'fill' || question.type === 'essay'">
          <el-input :model-value="getAnswer(question.id)" type="textarea" :rows="question.type === 'essay' ? 5 : 3" placeholder="请输入答案" :disabled="submitted" @update:model-value="setAnswer(question.id, $event)" />
          <div v-if="submitted" style="margin-top:8px">
            <p><strong>你的答案：</strong>{{ getAnswer(question.id) || '（未作答）' }}</p>
            <p><strong>正确答案：</strong>{{ question.answer }}</p>
          </div>
        </div>

        <div v-if="submitted && question.explanation" class="explanation-box">
          <div class="explanation-title">解析</div>
          <div class="explanation-content"><MdPreview :modelValue="question.explanation" /></div>
        </div>

        <div v-if="submitted" class="supplement-wrapper">
          <SupplementSubmit :question-id="question.id" />
        </div>

        <div class="nav-buttons">
          <el-button @click="prev" :disabled="currentIndex === 0">上一题</el-button>
          <el-button @click="next" :disabled="currentIndex === questions.length - 1">下一题</el-button>
        </div>
      </el-card>
    </div>

  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, unref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import http from '../services/http'
import { useUserStore } from '../store/user'
import type { Exam, ExamQuestion, Question } from '../types'
import { ElMessage, ElMessageBox } from 'element-plus'
import SupplementSubmit from '../components/SupplementSubmit.vue'
import { MdPreview } from 'md-editor-v3'
import { formatAnswerLines } from '../utils/answers'
import 'md-editor-v3/lib/style.css'

interface Detail {
  question_id: number
  correct: boolean
  user_answer: string
  correct_answer: string
  score: number
  explanation: string | null
}

interface QuestionGroup {
  label: string
  questions: { question: Question; index: number }[]
}

interface ExamDraft {
  userId: number
  examId: number
  sessionId: number
  expiresAt: string
  questions: ExamQuestion[]
  answers: Record<string, string | string[]>
}

const route = useRoute()
const router = useRouter()
const examId = computed(() => Number(route.params.id))
const userStore = useUserStore()
const isAdmin = computed(() => userStore.user?.role === 'admin')

const exam = ref<Exam>({ id: 0, name: '', duration_minutes: 30, create_time: '', sections: [], creator_id: null, creator_name: null, visibility: 'private', shuffle_options: false, auto_compose: false, bank_id: null })
const questions = ref<ExamQuestion[]>([])
const answers = ref<Record<string, string | string[]>>({})
const loading = ref(true)
const loadError = ref('')
const submitting = ref(false)
const submitted = ref(false)
const result = ref<{ score: number; total: number; details: Detail[] } | null>(null)
const currentIndex = ref(0)
const remaining = ref(0)
const sessionId = ref<number | null>(null)
const expiresAt = ref('')
let timer: ReturnType<typeof setInterval> | null = null

const typeLabels: Record<string, string> = { single: '单选题', multiple: '多选题', judge: '判断题', fill: '填空题', essay: '简答题' }

const question = computed<ExamQuestion>(() => questions.value[currentIndex.value] ?? { id: 0, type: '', content: '', options: [], answer: '', score: 0, tags: [], bank_id: null })

const detail = computed(() => result.value?.details.find((d) => d.question_id === question.value.id))

const answeredCount = computed(() => questions.value.filter((q) => isAnswered(q.id)).length)

const allQuestionIds = computed(() => questions.value.map((q) => q.id))

const questionGroups = computed(() => {
  const groups: QuestionGroup[] = []
  for (const type of ['single', 'multiple', 'judge', 'fill', 'essay']) {
    const qs = questions.value
      .map((question, index) => ({ question, index }))
      .filter((item) => item.question.type === type)
    if (qs.length > 0) {
      groups.push({ label: typeLabels[type] || type, questions: qs })
    }
  }
  return groups
})

function isAnswered(qid: number): boolean {
  const a = answers.value[String(qid)]
  if (a === undefined || a === null) return false
  if (Array.isArray(a)) return a.length > 0
  return String(a).trim() !== ''
}

function getAnswer(qid: number): string {
  const a = answers.value[String(qid)]
  return Array.isArray(a) ? '' : (a ?? '')
}

function setAnswer(qid: number, val: string) {
  answers.value[String(qid)] = val
  saveDraft()
}

function getArrAnswer(qid: number): string[] {
  const a = answers.value[String(qid)]
  return Array.isArray(a) ? a : []
}

function setArrAnswer(qid: number, val: string[]) {
  answers.value[String(qid)] = val
  saveDraft()
}

function selectAllMultiple(q: Question) {
  if (submitted.value) return
  answers.value[String(q.id)] = [...(q.options || [])]
  saveDraft()
}

function clearMultiple(q: Question) {
  if (submitted.value) return
  answers.value[String(q.id)] = []
  saveDraft()
}

function draftStorageKey(): string {
  return `exam-draft:${examId.value}`
}

function clearDraft() {
  sessionStorage.removeItem(draftStorageKey())
}

function saveDraft() {
  if (sessionId.value === null || questions.value.length === 0 || !userStore.user) return
  const draft: ExamDraft = {
    userId: userStore.user.id,
    examId: examId.value,
    sessionId: sessionId.value,
    expiresAt: expiresAt.value,
    questions: questions.value,
    answers: answers.value,
  }
  sessionStorage.setItem(draftStorageKey(), JSON.stringify(draft))
}

function restoreDraft(): boolean {
  const raw = sessionStorage.getItem(draftStorageKey())
  if (!raw) return false
  try {
    const draft = JSON.parse(raw) as ExamDraft
    const expiry = Date.parse(draft.expiresAt)
    if (
      draft.examId !== examId.value
      || draft.userId !== userStore.user?.id
      || !draft.questions?.length
      || Number.isNaN(expiry)
      || expiry <= Date.now()
    ) {
      clearDraft()
      return false
    }
    sessionId.value = draft.sessionId
    expiresAt.value = draft.expiresAt
    questions.value = draft.questions
    answers.value = draft.answers || {}
    return true
  } catch {
    clearDraft()
    return false
  }
}

function normalizeMultipleAnswer(answer: string): string[] {
  try {
    const parsed: unknown = JSON.parse(answer)
    if (Array.isArray(parsed)) {
      return parsed.map((item) => String(item).trim()).filter(Boolean)
    }
  } catch {
    // Plain comma-separated answers are also supported.
  }
  return answer.split(/[，,]/).map((item) => item.trim()).filter(Boolean)
}

function isCorrectMultipleOption(q: Question, option: string): boolean {
  return normalizeMultipleAnswer(q.answer).includes(option)
}

function cellClass(qid: number, i: number): Record<string, boolean> {
  const d = result.value?.details.find((x) => x.question_id === qid)
  const done = unref(submitted)
  return {
    current: currentIndex.value === i,
    'correct-cell': done && d?.correct === true,
    'wrong-cell': done && d?.correct === false,
    answered: !done && isAnswered(qid),
  }
}

function typeLabel(t: string): string {
  return typeLabels[t] || t
}

function visibilityLabel(v: string): string {
  return v === 'official' ? '官方' : v === 'shared' ? '共享' : '私有'
}

function visibilityTagType(v: string): 'warning' | 'success' | 'info' | '' {
  return v === 'official' ? 'warning' : v === 'shared' ? 'success' : 'info'
}

function tagType(t: string): 'primary' | 'success' | 'warning' | 'info' | 'danger' {
  const map: Record<string, 'primary' | 'success' | 'warning' | 'info' | 'danger'> = {
    single: 'primary', multiple: 'success', judge: 'warning', fill: 'info', essay: 'danger',
  }
  return map[t] || 'info'
}

function formatTime(sec: number): string {
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

function goTo(i: number) {
  if (i >= 0 && i < questions.value.length) currentIndex.value = i
}

function prev() { goTo(currentIndex.value - 1) }
function next() { goTo(currentIndex.value + 1) }

function onKeydown(e: KeyboardEvent) {
  if (loading.value) return
  if (e.key === 'ArrowLeft' && currentIndex.value > 0) {
    e.preventDefault()
    prev()
  } else if (e.key === 'ArrowRight' && currentIndex.value < questions.value.length - 1) {
    e.preventDefault()
    next()
  }
}

onMounted(() => document.addEventListener('keydown', onKeydown))

onMounted(async () => {
  try {
    const examRes = await http.get(`/exams/${examId.value}`)
    exam.value = examRes.data
    if (!restoreDraft()) {
      const sessionRes = await http.post(`/exams/${examId.value}/start`)
      sessionId.value = sessionRes.data.session_id
      expiresAt.value = sessionRes.data.expires_at
      questions.value = sessionRes.data.questions
      saveDraft()
    }
    updateRemaining()

    timer = setInterval(() => {
      updateRemaining()
      // Submit during the final displayed second so normal network latency
      // does not turn the automatic submission into an already-expired request.
      if (remaining.value <= 1 && !submitted.value && !submitting.value) {
        remaining.value = 0
        clearTimer()
        ElMessage.warning('时间到，自动交卷')
        doSubmit()
      }
    }, 250)
  } catch {
    loadError.value = '考试会话建立失败，请返回列表后重试'
  } finally {
    loading.value = false
  }
})

onUnmounted(() => {
  document.removeEventListener('keydown', onKeydown)
  clearTimer()
})

function clearTimer() {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}

function updateRemaining() {
  const expiry = Date.parse(expiresAt.value)
  if (Number.isNaN(expiry)) {
    remaining.value = (exam.value.duration_minutes || 30) * 60
    return
  }
  remaining.value = Math.max(0, Math.ceil((expiry - Date.now()) / 1000))
}

async function doSubmit() {
  if (submitted.value || submitting.value) return
  if (sessionId.value === null) {
    ElMessage.error('考试会话未建立，请返回后重试')
    return
  }
  submitting.value = true
  try {
    saveDraft()
    const res = await http.post(`/exams/${examId.value}/submit`, {
      answers: answers.value,
      question_ids: allQuestionIds.value,
      session_id: sessionId.value,
    })
    const submission = res.data as { score: number; total: number; details: Detail[] }
    result.value = submission
    const detailByQuestion = new Map<number, Detail>(
      submission.details.map((item) => [item.question_id, item]),
    )
    questions.value = questions.value.map((item) => {
      const submittedDetail = detailByQuestion.get(item.id)
      return submittedDetail
        ? { ...item, answer: submittedDetail.correct_answer, explanation: submittedDetail.explanation }
        : item
    })
    submitted.value = true
    clearDraft()
    clearTimer()
  } catch (error: unknown) {
    const response = (error as { response?: { status?: number; data?: { detail?: string } } })?.response
    if (response?.status === 401) {
      ElMessage.warning('登录状态已失效，答案已暂存；请重新登录后继续交卷')
      await router.push({ path: '/login', query: { redirect: route.fullPath } })
    } else if (response?.status === 400 && response.data?.detail === 'Exam session has expired') {
      clearDraft()
      ElMessage.error('考试已超时，无法继续交卷')
    } else {
      ElMessage.error('提交失败，请稍后重试')
    }
  } finally {
    submitting.value = false
  }
}

async function exportResults() {
  const res = await http.get(`/exams/${examId.value}/export`, { responseType: 'blob' })
  const url = URL.createObjectURL(new Blob([res.data]))
  const a = document.createElement('a')
  a.href = url
  a.download = `exam_${examId.value}_results.csv`
  a.click()
  URL.revokeObjectURL(url)
}

async function submit() {
  if (submitted.value || submitting.value) return
  try {
    await ElMessageBox.confirm('确定提交答案吗？', '提示')
  } catch { return }
  await doSubmit()
}
</script>

<style scoped>
.exam-layout { max-width: 1400px; margin: 0 auto; padding: 0 16px; display: flex; flex-direction: column; gap: 12px; }
.top-bar { border-radius: 8px; }
.top-bar-inner { display: flex; align-items: center; gap: 20px; }
.exam-title { font-size: 16px; font-weight: 600; flex: 1; }
.visibility-tag { flex-shrink: 0; }
.exam-timer { font-size: 18px; font-weight: bold; color: var(--el-color-primary); }
.exam-timer.warning { color: var(--el-color-warning); animation: pulse 1s infinite; }
.exam-score { font-size: 18px; font-weight: bold; color: var(--el-color-success); }
.exam-progress { color: var(--el-text-color-secondary); font-size: 13px; }
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.5; } }
.loading-wrap { padding: 40px 0; }
.exam-body { display: flex; gap: 16px; align-items: flex-start; }
.nav-panel { width: clamp(220px, 28vw, 420px); flex-shrink: 0; max-height: calc(100vh - 160px); overflow-y: auto; position: sticky; top: 12px; }
.nav-section { margin-bottom: 12px; }
.nav-section-title { font-size: 12px; font-weight: 600; color: var(--el-text-color-secondary); margin-bottom: 4px; padding-left: 2px; }
.question-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(44px, 1fr)); gap: 4px; }
.q-cell { display: flex; align-items: center; justify-content: center; padding: 6px 4px; border-radius: 6px; cursor: pointer; font-size: 12px; transition: all 0.15s; border: 2px solid transparent; }
.q-cell:hover { opacity: 0.8; }
.q-cell.unanswered { background: var(--el-fill-color-light); color: var(--el-text-color-regular); }
.q-cell.answered { background: var(--el-color-success-light-9); color: var(--el-color-success); }
.q-cell.current { border-color: var(--el-color-primary); background: var(--el-color-primary-light-9); }
.q-cell.correct-cell { background: var(--el-color-success-light-9); color: var(--el-color-success); border-color: var(--el-color-success); }
.q-cell.wrong-cell { background: var(--el-color-danger-light-9); color: var(--el-color-danger); border-color: var(--el-color-danger); }
.q-num { font-weight: 700; font-size: 14px; }
.legend { display: flex; gap: 12px; font-size: 12px; color: var(--el-text-color-secondary); }
.dot { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 4px; vertical-align: middle; }
.current-dot { background: var(--el-color-primary-light-9); border: 2px solid var(--el-color-primary); }
.answered-dot { background: var(--el-color-success-light-9); }
.unanswered-dot { background: var(--el-fill-color-light); }
.correct-dot { background: var(--el-color-success); }
.wrong-dot { background: var(--el-color-danger); }
.question-panel { flex: 1; }
.q-header { display: flex; align-items: center; gap: 10px; }
.q-content { font-size: 15px; line-height: 1.7; margin-bottom: 20px; white-space: pre-wrap; }
.options-group { display: flex; flex-direction: column; gap: 10px; }
.option-item { margin: 0; width: 100%; word-break: break-word; white-space: pre-wrap; }
.option-item.correct-option { background: var(--el-color-success-light-9); border-color: var(--el-color-success); }
.option-item.wrong-option { background: var(--el-color-danger-light-9); border-color: var(--el-color-danger); }
.nav-buttons { display: flex; justify-content: space-between; margin-top: 24px; }
.answer-review { margin-top: 12px; padding: 10px 12px; border-radius: 6px; background: var(--el-fill-color-light); color: var(--el-text-color-regular); line-height: 1.7; }
.explanation-box { margin-top: 16px; padding: 12px 16px; background: var(--el-color-warning-light-9); border-left: 4px solid var(--el-color-warning); border-radius: 4px; }
.explanation-title { font-weight: 600; font-size: 14px; color: var(--el-color-warning); margin-bottom: 6px; }
.explanation-content { margin-top: 6px; }
.supplement-wrapper { margin-top: 8px; }
</style>
