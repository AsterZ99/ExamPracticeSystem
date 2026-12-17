<template>
  <div v-if="loading" class="loading-container">
    <el-skeleton :rows="5" animated />
  </div>

  <div v-else-if="loadError" class="state-container">
    <el-result icon="error" title="题目加载失败" :sub-title="loadError">
      <template #extra><el-button type="primary" @click="$router.push('/practice')">返回配置</el-button></template>
    </el-result>
  </div>

  <div v-else-if="finished" class="summary-container">
    <el-result :icon="questions.length ? 'success' : 'info'" :title="questions.length ? '练习完成' : '暂无符合条件的题目'">
      <template #extra>
        <div class="summary-stats">
          <div class="summary-stat">
            <span class="num">{{ correctCount }}</span>
            <span class="lbl">正确</span>
          </div>
          <div class="summary-stat">
            <span class="num">{{ questions.length - correctCount }}</span>
            <span class="lbl">错误</span>
          </div>
          <div class="summary-stat">
            <span class="num">{{ practicePercent }}%</span>
            <span class="lbl">正确率</span>
          </div>
        </div>
        <el-button type="primary" @click="$router.push('/practice')">继续练习</el-button>
        <el-button @click="$router.push('/')">返回首页</el-button>
      </template>
    </el-result>
  </div>

  <div v-else class="practice-layout">
    <!-- 与考试页的题目导航保持一致：卡片容器（自带内边距）+ 内部超出时滚动。 -->
    <el-card class="practice-sidebar" shadow="never">
      <template #header>题目列表</template>
      <QuestionNavigator
        :items="navigatorItems"
        :current-index="currentIndex"
        :group-by-type="true"
        @select="goTo"
      />
    </el-card>

    <div class="practice-main">
      <div class="top-bar">
        <div class="progress-info">
          <span class="q-position">第 {{ currentIndex + 1 }}/{{ questions.length }} 题</span>
          <el-tag>{{ typeLabel(currentQuestion.type) }}</el-tag>
          <el-button size="small" :type="markedIds.has(currentIndex) ? 'warning' : 'default'" @click="toggleMark">
            {{ markedIds.has(currentIndex) ? '取消待查' : '标记待查' }}
          </el-button>
        </div>
        <div class="score-info">
          <span>正确: {{ correctCount }}</span>
          <el-progress :percentage="overallPercent" :stroke-width="12" style="width:160px" />
        </div>
      </div>

      <el-card class="question-card" shadow="never">
        <div class="question-content">{{ currentQuestion.content }}</div>

        <div v-if="currentQuestion.type === 'single'" class="options">
          <div
            v-for="(opt, i) in currentQuestion.options"
            :key="i"
            class="option-item"
            :class="optionClass(opt)"
              @click="answerSingle(opt)"
          >
            <el-radio :value="opt" :disabled="answered || savingAnswer" :model-value="currentUserAnswer === opt" class="option-radio">
              {{ String.fromCharCode(65 + i) }}. {{ opt }}
            </el-radio>
          </div>
        </div>

        <div v-if="currentQuestion.type === 'multiple'" class="options">
          <div
            v-for="(opt, i) in currentQuestion.options"
            :key="i"
            class="option-item"
            :class="optionClass(opt)"
              @click="toggleMultiple(opt)"
          >
            <el-checkbox
              :model-value="multiSelected.has(opt)"
              :disabled="answered || savingAnswer"
              class="option-checkbox"
            >
              {{ String.fromCharCode(65 + i) }}. {{ opt }}
            </el-checkbox>
          </div>
          <div v-if="!answered" class="multi-actions">
            <el-button size="small" @click="selectAllMultiple">全选</el-button>
            <el-button size="small" @click="clearMultiple" :disabled="multiSelected.size === 0">清除</el-button>
            <el-button type="primary" size="small" @click="answerMultiple" :disabled="multiSelected.size === 0 || savingAnswer">确认选择</el-button>
          </div>
        </div>

        <div v-if="currentQuestion.type === 'judge'" class="options">
          <div
            class="option-item"
            :class="optionClass('对')"
            @click="answerJudge('对')"
          >
            <el-radio :value="'对'" :disabled="answered" :model-value="currentUserAnswer === '对'" class="option-radio">对</el-radio>
          </div>
          <div
            class="option-item"
            :class="optionClass('错')"
            @click="answerJudge('错')"
          >
            <el-radio :value="'错'" :disabled="answered" :model-value="currentUserAnswer === '错'" class="option-radio">错</el-radio>
          </div>
        </div>

        <div v-if="currentQuestion.type === 'fill'" class="fill-area">
          <el-input
            v-model="fillAnswer"
            :disabled="answered || savingAnswer"
            placeholder="输入答案"
            @keyup.enter="answerFill"
          />
            <el-button v-if="!answered" type="primary" size="small" class="fill-btn" @click="answerFill" :disabled="savingAnswer">确认</el-button>
        </div>

        <div v-if="currentQuestion.type === 'essay'" class="fill-area">
          <el-input
            v-model="essayAnswer"
            :disabled="answered || savingAnswer"
            type="textarea"
            :rows="4"
            placeholder="输入答案"
          />
            <el-button v-if="!answered" type="primary" size="small" class="fill-btn" @click="answerEssay" :disabled="savingAnswer">确认</el-button>
        </div>

        <div v-if="answered" class="feedback" :class="lastCorrect ? 'correct' : 'wrong'">
          <div class="feedback-icon">
            <el-icon :size="24"><CircleCheck v-if="lastCorrect" /><CircleClose v-else /></el-icon>
          </div>
          <div class="feedback-text">
            <strong>{{ lastCorrect ? '正确!' : '错误!' }}</strong>
            <span v-if="!lastCorrect">正确答案:</span>
            <span v-if="!lastCorrect" v-for="(line, index) in formatAnswerLines(currentQuestion.answer, currentQuestion.options, currentQuestion.type)" :key="index" class="answer-line">{{ line }}</span>
          </div>
        </div>

        <div v-if="answered && currentQuestion.explanation" class="explanation-box">
          <div class="explanation-title">
            解析<AiOriginTag :origin="currentQuestion.explanation_origin" />
          </div>
          <div class="explanation-content"><MdPreview :modelValue="currentQuestion.explanation" /></div>
        </div>

        <div v-if="answered" class="supplement-wrapper">
          <SupplementSubmit :question-id="currentQuestion.id" />
        </div>
      </el-card>

      <div class="bottom-bar">
        <el-button @click="$router.push('/practice')">返回配置</el-button>
        <div class="nav-buttons">
          <el-button v-if="currentIndex > 0" @click="goTo(currentIndex - 1)">上一题</el-button>
          <el-button v-if="currentIndex < questions.length - 1" type="primary" @click="goTo(currentIndex + 1)" :disabled="!answered">下一题</el-button>
          <el-button v-else type="success" @click="finish" :disabled="!answered">完成</el-button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import http from '../services/http'
import type { Question } from '../types'
import { ElMessage } from 'element-plus'
import { CircleCheck, CircleClose } from '@element-plus/icons-vue'
import SupplementSubmit from '../components/SupplementSubmit.vue'
import QuestionNavigator from '../components/QuestionNavigator.vue'
import type { NavigatorItem } from '../utils/questionNavigator'
import { MdPreview } from 'md-editor-v3'
import AiOriginTag from '../components/AiOriginTag.vue'
import { formatAnswerLines } from '../utils/answers'
import 'md-editor-v3/lib/style.css'

const route = useRoute()

const questions = ref<Question[]>([])
const loading = ref(true)
const pageLoading = ref(false)
const currentIndex = ref(0)
const finished = ref(false)

const answered = ref(false)
const lastCorrect = ref(false)
const multiSelected = ref(new Set<string>())
const fillAnswer = ref('')
const essayAnswer = ref('')

type UserAnswer = string | string[]

interface AnswerState {
  correct: boolean
  userAnswer: UserAnswer
}
const answerStates = ref<Record<number, AnswerState>>({})
const markedIds = ref<Set<number>>(new Set())
const loadError = ref('')
const savingAnswer = ref(false)
const eventIds = ref<Record<number, string>>({})
const sessionId = ref<number | null>(null)
const pageSize = ref(50)
const totalCount = ref(0)
const loadedPages = new Set<number>()
const pageRequests = new Map<number, Promise<void>>()
let navigationToken = 0

const typeLabels: Record<string, string> = {
  single: '单选题', multiple: '多选题', judge: '判断题', fill: '填空题', essay: '简答题',
}

function typeLabel(t: string): string {
  return typeLabels[t] || t
}

const currentQuestion = computed(() => questions.value[currentIndex.value] ?? {
  id: 0, type: '', content: '', options: [], answer: '', explanation: null, tags: [], bank_id: null,
})
const navigatorItems = ref<NavigatorItem[]>([])

function rebuildNavigatorItems() {
  navigatorItems.value = questions.value.map((question, index) => ({
    id: question.id || index,
    index,
    type: question.type,
    state: answerStates.value[index] ? (answerStates.value[index].correct ? 'correct' : 'wrong') : 'unanswered',
    marked: markedIds.value.has(index),
  }))
}

function toggleMark() {
  const index = currentIndex.value
  if (markedIds.value.has(index)) {
    markedIds.value.delete(index)
  } else {
    markedIds.value.add(index)
  }
  // 触发 Set 的响应式更新
  markedIds.value = new Set(markedIds.value)
  const item = navigatorItems.value[index]
  if (item) navigatorItems.value[index] = { ...item, marked: markedIds.value.has(index) }
}

function refreshNavigatorItem(index: number) {
  const item = navigatorItems.value[index]
  if (!item) return
  const state = answerStates.value[index]
  navigatorItems.value[index] = { ...item, state: state ? (state.correct ? 'correct' : 'wrong') : 'unanswered', marked: markedIds.value.has(index) }
}

const correctCount = computed(() => {
  return Object.values(answerStates.value).filter((s) => s.correct).length
})

const overallPercent = computed(() => {
  const answered_count = Object.keys(answerStates.value).length
  if (answered_count === 0) return 0
  return Math.round((correctCount.value / answered_count) * 100)
})

const practicePercent = computed(() => {
  if (questions.value.length === 0) return 0
  return Math.round((correctCount.value / questions.value.length) * 100)
})

const currentUserAnswer = computed(() => {
  const state = answerStates.value[currentIndex.value]
  return state ? state.userAnswer : ''
})

function normalizeMultipleAnswer(answer: UserAnswer): string[] {
  if (Array.isArray(answer)) {
    return answer.map((item) => item.trim()).filter(Boolean)
  }
  try {
    const parsed: unknown = JSON.parse(answer)
    if (Array.isArray(parsed)) {
      return parsed.map((item) => String(item).trim()).filter(Boolean)
    }
  } catch {
    // Plain comma-separated answers are retained for legacy question data.
  }
  return answer.split(/[，,]/).map((item) => item.trim()).filter(Boolean)
}

function normalizedMultipleSet(answer: UserAnswer): Set<string> {
  return new Set(normalizeMultipleAnswer(answer).map((item) => item.toUpperCase()))
}


function optionClass(opt: string): Record<string, boolean> {
  if (!answered.value) return {}
  const q = currentQuestion.value
  if (q.type === 'judge') {
    const userAnswer = currentUserAnswer.value
    const userJudgeAnswer = Array.isArray(userAnswer) ? '' : normalizeJudgeAnswer(userAnswer)
    return {
      'correct-option': normalizeJudgeAnswer(q.answer) === normalizeJudgeAnswer(opt),
      'wrong-option': normalizeJudgeAnswer(q.answer) !== normalizeJudgeAnswer(opt) && userJudgeAnswer === normalizeJudgeAnswer(opt),
    }
  }
  const correctList = q.type === 'multiple' ? normalizedMultipleSet(q.answer) : new Set([q.answer.toUpperCase()])
  const isCorrect = correctList.has(opt.toUpperCase())
  const isSelected = q.type === 'multiple'
    ? normalizedMultipleSet(currentUserAnswer.value).has(opt.toUpperCase())
    : !Array.isArray(currentUserAnswer.value) && currentUserAnswer.value.toUpperCase() === opt.toUpperCase()
  return {
    'correct-option': isCorrect,
    'wrong-option': !isCorrect && isSelected,
  }
}

function normalizeJudgeAnswer(val: string): string {
  const map: Record<string, string> = { '正确': '正确', '对': '正确', '√': '正确', 'T': '正确', 't': '正确', '错误': '错误', '错': '错误', '×': '错误', 'F': '错误', 'f': '错误' }
  return map[val.trim()] || val.trim()
}

function goTo(index: number) {
  if (savingAnswer.value || index < 0 || index >= questions.value.length) return
  const token = ++navigationToken
  currentIndex.value = index
  restoreQuestion(index)
  void ensurePage(index, token)
}

function onKeydown(e: KeyboardEvent) {
  if (loading.value || finished.value) return
  const tag = (e.target as HTMLElement)?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || (e.target as HTMLElement)?.isContentEditable) return
  if (e.key === 'ArrowLeft' && currentIndex.value > 0) {
    e.preventDefault()
    goTo(currentIndex.value - 1)
  } else if (e.key === 'ArrowRight' && currentIndex.value < questions.value.length - 1 && answered.value) {
    e.preventDefault()
    goTo(currentIndex.value + 1)
  }
}

function restoreQuestion(index: number) {
  const state = answerStates.value[index]
  if (state) {
    answered.value = true
    lastCorrect.value = state.correct
    const q = questions.value[index]
    if (!q) return
    if (q.type === 'multiple') {
      multiSelected.value = new Set(normalizeMultipleAnswer(state.userAnswer))
    } else if (q.type === 'fill') {
      fillAnswer.value = Array.isArray(state.userAnswer) ? '' : state.userAnswer
    } else if (q.type === 'essay') {
      essayAnswer.value = Array.isArray(state.userAnswer) ? '' : state.userAnswer
    }
  } else {
    answered.value = false
    lastCorrect.value = false
    multiSelected.value = new Set()
    fillAnswer.value = ''
    essayAnswer.value = ''
  }
}

async function submitAnswer(q: Question, userAnswer: UserAnswer): Promise<{ correct: boolean; answer: string; explanation: string | null; explanation_origin: string | null } | null> {
  if (!sessionId.value) return null
  const eventId = eventIds.value[q.id] ?? `practice-session-${sessionId.value}-${q.id}`
  eventIds.value[q.id] = eventId
  try {
    const res = await http.post<{ correct: boolean; answer: string; explanation: string | null; explanation_origin: string | null }>(`/practice-sessions/${sessionId.value}/answers`, {
      question_id: q.id,
      user_answer: userAnswer,
      event_id: eventId,
    })
    return res.data
  } catch {
    ElMessage.error('练习记录保存失败，请稍后重试')
    return null
  }
}

async function recordAnswer(userAnswer: UserAnswer) {
  if (savingAnswer.value) return
  const answerIndex = currentIndex.value
  const q = questions.value[answerIndex]
  if (!q) return
  savingAnswer.value = true
  try {
    const result = await submitAnswer(q, userAnswer)
    if (!result) return
    q.answer = result.answer
    q.explanation = result.explanation
    q.explanation_origin = result.explanation_origin
    const correct = result.correct
    answerStates.value[answerIndex] = { correct, userAnswer }
    refreshNavigatorItem(answerIndex)
    lastCorrect.value = correct
    answered.value = true
  } finally {
    savingAnswer.value = false
  }
}

async function answerSingle(opt: string) {
  if (answered.value || savingAnswer.value) return
  await recordAnswer(opt)
}

async function answerJudge(val: string) {
  if (answered.value || savingAnswer.value) return
  await recordAnswer(val)
}

function selectAllMultiple() {
  if (answered.value || savingAnswer.value || !currentQuestion.value) return
  const all = currentQuestion.value.options || []
  multiSelected.value = new Set(all)
}

function clearMultiple() {
  if (answered.value || savingAnswer.value) return
  multiSelected.value = new Set()
}

function toggleMultiple(opt: string) {
  if (answered.value || savingAnswer.value) return
  if (multiSelected.value.has(opt)) {
    multiSelected.value.delete(opt)
  } else {
    multiSelected.value.add(opt)
  }
}

async function answerMultiple() {
  if (answered.value || savingAnswer.value) return
  const answer = Array.from(multiSelected.value)
  await recordAnswer(answer)
}

async function answerFill() {
  if (answered.value || savingAnswer.value || !fillAnswer.value.trim()) return
  await recordAnswer(fillAnswer.value.trim())
}

async function answerEssay() {
  if (answered.value || savingAnswer.value || !essayAnswer.value.trim()) return
  await recordAnswer(essayAnswer.value.trim())
}

function finish() {
  finished.value = true
}

async function fetchPage(page: number): Promise<void> {
  const totalPages = Math.ceil(totalCount.value / pageSize.value)
  if (!sessionId.value || page < 0 || page >= totalPages || loadedPages.has(page)) return
  const existing = pageRequests.get(page)
  if (existing) return existing
  const request = http.get<{ offset: number; limit: number; total: number; items: Array<Question & { index: number; answer: string | null; explanation: string | null; user_answer?: UserAnswer; correct?: boolean | null }> }>(`/practice-sessions/${sessionId.value}/items`, {
    params: { offset: page * pageSize.value, limit: pageSize.value },
  }).then((res) => {
    for (const item of res.data.items) {
      const index = item.index
      const existingQuestion = questions.value[index]
      questions.value[index] = {
        id: item.id,
        type: item.type,
        content: item.content,
        options: item.options,
        answer: item.answer ?? existingQuestion?.answer ?? '',
        explanation: item.explanation ?? existingQuestion?.explanation ?? null,
        explanation_origin: item.explanation_origin ?? existingQuestion?.explanation_origin ?? null,
        tags: item.tags || [],
        bank_id: item.bank_id,
      }
      if (item.correct !== null && item.correct !== undefined && item.user_answer !== undefined) {
        answerStates.value[index] = { correct: item.correct, userAnswer: item.user_answer }
      }
    }
    loadedPages.add(page)
    rebuildNavigatorItems()
  }).finally(() => {
    pageRequests.delete(page)
  })
  pageRequests.set(page, request)
  return request
}

async function ensurePage(index: number, token: number): Promise<void> {
  const page = Math.floor(index / pageSize.value)
  pageLoading.value = !loadedPages.has(page)
  try {
    await fetchPage(page)
    // Prefetch is deliberately fire-and-forget; it must never replace the
    // current question after a rapid navigation.
    void fetchPage(page - 1).catch(() => undefined)
    void fetchPage(page + 1).catch(() => undefined)
    if (token === navigationToken) restoreQuestion(index)
  } catch {
    if (token === navigationToken) ElMessage.error('题目分页加载失败，请稍后重试')
  } finally {
    if (token === navigationToken) pageLoading.value = false
  }
}

/** 会话请求体：首次创建与「旧会话已失效」时退回新建都要用同一份配置。 */
function sessionBody(): Record<string, unknown> {
  return {
    mode: 'practice',
    types: route.query.types ? String(route.query.types).split(',').filter(Boolean) : [],
    order: route.query.order || 'sequential',
    limit: Number(route.query.limit) || 50,
    bank_id: route.query.bank_id ? Number(route.query.bank_id) : null,
    single_answer: route.query.single_answer ? String(route.query.single_answer).split(',') : [],
    exclude_all_correct_multi: route.query.exclude_all_correct_multi === 'true',
    judge_answer: route.query.judge_answer || null,
    shuffle_options: route.query.shuffle_options === 'true',
  }
}

async function initialiseSession() {
  let id = Number(route.query.session_id)
  if (!Number.isInteger(id) || id <= 0) {
    const created = await http.post<{ practice_session_id: number }>('/practice-sessions', sessionBody())
    id = created.data.practice_session_id
  }
  sessionId.value = id
  let summary
  try {
    summary = await http.get<{ total: number; page_size: number; question_ids: number[]; question_types: string[]; answered_question_ids?: number[]; correct_question_ids?: number[] }>(`/practice-sessions/${id}`)
  } catch {
    // 会话可能已被释放（上次离开时 DELETE）或 TTL 到期——退回新建，而不是报错。
    const created = await http.post<{ practice_session_id: number }>('/practice-sessions', sessionBody())
    id = created.data.practice_session_id
    sessionId.value = id
    summary = await http.get<{ total: number; page_size: number; question_ids: number[]; question_types: string[]; answered_question_ids?: number[]; correct_question_ids?: number[] }>(`/practice-sessions/${id}`)
  }
  pageSize.value = summary.data.page_size || 50
  totalCount.value = summary.data.total ?? summary.data.question_ids.length
  questions.value = summary.data.question_ids.map((questionId, index) => ({
    id: questionId,
    type: summary.data.question_types[index] || '',
    content: '', options: [], answer: '', explanation: null, tags: [], bank_id: null,
  }))
  const answered = new Set(summary.data.answered_question_ids || [])
  const correct = new Set(summary.data.correct_question_ids || [])
  for (let index = 0; index < questions.value.length; index += 1) {
    const questionId = questions.value[index].id
    if (answered.has(questionId)) answerStates.value[index] = { correct: correct.has(questionId), userAnswer: '' }
  }
  rebuildNavigatorItems()
  await ensurePage(0, ++navigationToken)
  if (questions.value.length === 0) finished.value = true
}

onMounted(() => document.addEventListener('keydown', onKeydown))
/**
 * 释放本页会话：`PRACTICE_SESSION_MAX_ACTIVE` 按用户跨模式计数，而本页是会话终端
 * （没有续做入口），不释放会让后续练习/背题全部 409 且只能等 2 小时 TTL。
 * 删除会话不影响练习记录：`practice_attempts` 与 `practice_sessions` 没有外键。
 */
let sessionReleased = false
async function releaseSession() {
  const id = sessionId.value
  if (!id || sessionReleased) return
  sessionReleased = true
  try {
    await http.delete(`/practice-sessions/${id}`)
  } catch {
    /* 释放失败不应影响离开：最长由 2 小时 TTL 兜底 */
  }
}

onUnmounted(() => {
  document.removeEventListener('keydown', onKeydown)
  void releaseSession()
})

onMounted(async () => {
  try {
    await initialiseSession()
  } catch {
    loadError.value = '题目加载失败，请返回配置页重试'
    ElMessage.error(loadError.value)
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.loading-container { max-width: min(700px, calc(100% - 32px)); margin: 40px auto; padding: 20px; }
.summary-container { max-width: min(500px, calc(100% - 32px)); margin: 60px auto; }
.summary-stats { display: flex; justify-content: center; gap: 40px; margin-bottom: 24px; }
.summary-stat { text-align: center; }
.summary-stat .num { display: block; font-size: 32px; font-weight: 700; color: var(--el-color-primary); }
.summary-stat .lbl { font-size: 14px; color: var(--el-text-color-secondary); }

.practice-layout { box-sizing: border-box; overflow-anchor: none; width: 100%; max-width: 1400px; margin: 0 auto; padding: 0 16px; display: flex; gap: 12px; align-items: flex-start; }
/* 与考试页 `.nav-panel` 同口径：宽度、最大高度、内部滚动方式都一致。 */
.practice-sidebar { width: clamp(220px, 28vw, 420px); flex-shrink: 0; max-height: calc(100vh - 160px); overflow-y: auto; position: sticky; top: 12px; }
.practice-main { flex: 1; min-width: 0; }


.top-bar { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.progress-info { display: flex; align-items: center; gap: 12px; }
.q-position { font-size: 16px; font-weight: 600; }
.score-info { display: flex; align-items: center; gap: 12px; font-size: 14px; color: var(--el-text-color-regular); }

.question-card { margin-bottom: 16px; }
.question-content { font-size: 16px; line-height: 1.6; margin-bottom: 20px; white-space: pre-wrap; word-break: break-word; }

.options { display: flex; flex-direction: column; gap: 8px; }
.option-item { border: 1px solid var(--el-border-color); border-radius: 6px; padding: 10px 16px; cursor: pointer; transition: all 0.15s; word-break: break-word; white-space: pre-wrap; }
.option-item :deep(.el-radio), .option-item :deep(.el-checkbox) { white-space: normal; height: auto; align-items: flex-start; }
.option-item :deep(.el-radio__label), .option-item :deep(.el-checkbox__label) { white-space: normal; word-break: break-word; }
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
.feedback-icon { display: flex; align-items: center; }
.feedback-text { font-size: 14px; }
.feedback-text span { display: block; margin-top: 2px; color: var(--el-text-color-secondary); }

.bottom-bar { display: flex; align-items: center; justify-content: space-between; margin-top: 8px; }
.nav-buttons { display: flex; gap: 8px; }
.explanation-box { margin-top: 16px; padding: 12px 16px; background: var(--el-color-warning-light-9); border-left: 4px solid var(--el-color-warning); border-radius: 4px; }
.explanation-title { font-weight: 600; font-size: 14px; color: var(--el-color-warning); margin-bottom: 6px; }
.explanation-content { margin-top: 6px; }
.supplement-wrapper { margin-top: 8px; }
@media (max-width: 767px) {
  .top-bar { flex-wrap: wrap; gap: 8px 12px; }
  .progress-info { flex-wrap: wrap; gap: 8px; }
  .score-info { flex-wrap: wrap; gap: 8px; }
  .practice-layout { flex-direction: column; }
  .practice-sidebar { width: 100%; max-height: none; position: static; }
  .practice-main { width: 100%; }
}
</style>
