<template>
  <div v-if="loading" class="loading-container">
    <el-skeleton :rows="5" animated />
  </div>

  <div v-else-if="finished" class="summary-container">
    <el-result icon="success" title="练习完成">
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
            <span class="num">{{ Math.round(correctCount / questions.length * 100) }}%</span>
            <span class="lbl">正确率</span>
          </div>
        </div>
        <el-button type="primary" @click="$router.push('/practice')">继续练习</el-button>
        <el-button @click="$router.push('/')">返回首页</el-button>
      </template>
    </el-result>
  </div>

  <div v-else class="practice-layout">
    <div class="practice-sidebar">
      <div class="sidebar-header">题目列表</div>
      <div class="question-list">
        <div
          v-for="(q, i) in questions"
          :key="q.id"
          class="question-item"
          :class="itemClass(i)"
          @click="goTo(i)"
        >
          <span class="q-num">{{ i + 1 }}</span>
          <span class="q-type-badge" :class="'badge-' + q.type">{{ typeLabel(q.type).charAt(0) }}</span>
        </div>
      </div>
    </div>

    <div class="practice-main">
      <div class="top-bar">
        <div class="progress-info">
          <span class="q-position">第 {{ currentIndex + 1 }}/{{ questions.length }} 题</span>
          <el-tag>{{ typeLabel(currentQuestion.type) }}</el-tag>
        </div>
        <div class="score-info">
          <span>正确: {{ correctCount }}</span>
          <el-progress :percentage="overallPercent" :stroke-width="12" style="width:160px" />
        </div>
      </div>

      <el-card class="question-card">
        <div class="question-content">{{ currentQuestion.content }}</div>

        <div v-if="currentQuestion.type === 'single'" class="options">
          <div
            v-for="(opt, i) in currentQuestion.options"
            :key="i"
            class="option-item"
            :class="optionClass(opt)"
            @click="answerSingle(opt)"
          >
            <el-radio :value="opt" :disabled="answered" :model-value="currentUserAnswer === opt" class="option-radio">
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
              :disabled="answered"
              class="option-checkbox"
            >
              {{ String.fromCharCode(65 + i) }}. {{ opt }}
            </el-checkbox>
          </div>
          <div v-if="!answered" class="multi-actions">
            <el-button type="primary" size="small" @click="answerMultiple" :disabled="multiSelected.size === 0">确认选择</el-button>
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
            :disabled="answered"
            placeholder="输入答案"
            @keyup.enter="answerFill"
          />
          <el-button v-if="!answered" type="primary" size="small" class="fill-btn" @click="answerFill">确认</el-button>
        </div>

        <div v-if="currentQuestion.type === 'essay'" class="fill-area">
          <el-input
            v-model="essayAnswer"
            :disabled="answered"
            type="textarea"
            :rows="4"
            placeholder="输入答案"
          />
          <el-button v-if="!answered" type="primary" size="small" class="fill-btn" @click="answerEssay">确认</el-button>
        </div>

        <div v-if="answered" class="feedback" :class="lastCorrect ? 'correct' : 'wrong'">
          <div class="feedback-icon">{{ lastCorrect ? '✓' : '✗' }}</div>
          <div class="feedback-text">
            <strong>{{ lastCorrect ? '正确!' : '错误!' }}</strong>
            <span v-if="!lastCorrect">正确答案: {{ formatAnswer(currentQuestion.answer, currentQuestion.options, currentQuestion.type) }}</span>
          </div>
        </div>

        <div v-if="answered && currentQuestion.explanation" class="explanation-box">
          <div class="explanation-title">解析</div>
          <div class="explanation-content">{{ currentQuestion.explanation }}</div>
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
import { useRoute, onBeforeRouteLeave } from 'vue-router'
import http from '../services/http'
import type { Question } from '../types'
import SupplementSubmit from '../components/SupplementSubmit.vue'

const route = useRoute()
const API_BASE = import.meta.env.VITE_API_BASE || '/api/v1'

const questions = ref<Question[]>([])
const loading = ref(true)
const currentIndex = ref(0)
const finished = ref(false)
const submitted = ref(false)

const answered = ref(false)
const lastCorrect = ref(false)
const multiSelected = ref(new Set<string>())
const fillAnswer = ref('')
const essayAnswer = ref('')

interface AnswerState {
  correct: boolean
  userAnswer: string
}
const answerStates = ref<Record<number, AnswerState>>({})

const typeLabels: Record<string, string> = {
  single: '单选题', multiple: '多选题', judge: '判断题', fill: '填空题', essay: '简答题',
}

function typeLabel(t: string): string {
  return typeLabels[t] || t
}

const currentQuestion = computed(() => questions.value[currentIndex.value])

const correctCount = computed(() => {
  return Object.values(answerStates.value).filter((s) => s.correct).length
})

const overallPercent = computed(() => {
  const answered_count = Object.keys(answerStates.value).length
  if (answered_count === 0) return 0
  return Math.round((correctCount.value / answered_count) * 100)
})

const currentUserAnswer = computed(() => {
  const state = answerStates.value[currentIndex.value]
  return state ? state.userAnswer : ''
})

function itemClass(index: number): Record<string, boolean> {
  const state = answerStates.value[index]
  return {
    'item-current': index === currentIndex.value,
    'item-correct': state && state.correct,
    'item-wrong': state && !state.correct,
    'item-unanswered': !state,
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

function optionClass(opt: string): Record<string, boolean> {
  if (!answered.value) return {}
  const q = currentQuestion.value
  if (q.type === 'judge') return {
    'correct-option': normalizeJudgeAnswer(q.answer) === normalizeJudgeAnswer(opt),
    'wrong-option': normalizeJudgeAnswer(q.answer) !== normalizeJudgeAnswer(opt) && normalizeJudgeAnswer(currentUserAnswer.value) === normalizeJudgeAnswer(opt),
  }
  const correctList = q.type === 'multiple' ? normalizeMultipleAnswer(q.answer) : [q.answer]
  const isCorrect = correctList.includes(opt)
  const isSelected = currentUserAnswer.value.includes(opt)
  return {
    'correct-option': isCorrect,
    'wrong-option': !isCorrect && isSelected,
  }
}

function formatAnswer(answer: string, options: string[] | null | undefined, type?: string): string {
  if (!options || !options.length || type === 'fill' || type === 'essay') return answer

  const toLabel = (val: string): string => {
    const idx = options.indexOf(val)
    if (idx >= 0) return `${String.fromCharCode(65 + idx)}. ${val}`
    if (val.length === 1 && val >= 'A' && val <= 'F') {
      const i = val.charCodeAt(0) - 65
      if (options[i]) return `${val}. ${options[i]}`
    }
    return val
  }

  try {
    const parsed: unknown = JSON.parse(answer)
    if (Array.isArray(parsed)) return parsed.map(toLabel).join('；')
  } catch {}
  return toLabel(answer)
}

function normalizeJudgeAnswer(val: string): string {
  const map: Record<string, string> = { '正确': '正确', '对': '正确', '√': '正确', 'T': '正确', 't': '正确', '错误': '错误', '错': '错误', '×': '错误', 'F': '错误', 'f': '错误' }
  return map[val.trim()] || val.trim()
}

function checkAnswer(userAnswer: string): boolean {
  const q = currentQuestion.value
  if (q.type === 'multiple') {
    const sortedUser = userAnswer.split(',').map(s => s.trim()).sort()
    const sortedCorrect = normalizeMultipleAnswer(q.answer).sort()
    return sortedUser.length === sortedCorrect.length &&
      sortedUser.every((v, i) => v === sortedCorrect[i])
  }
  if (q.type === 'judge') return normalizeJudgeAnswer(userAnswer) === normalizeJudgeAnswer(q.answer)
  return userAnswer.trim() === q.answer.trim()
}

function saveCurrentState() {
  answerStates.value[currentIndex.value] = {
    correct: lastCorrect.value,
    userAnswer: currentUserAnswer.value,
  }
}

function goTo(index: number) {
  if (answered.value) {
    saveCurrentState()
  }
  currentIndex.value = index
  restoreQuestion(index)
}

function onKeydown(e: KeyboardEvent) {
  if (loading.value || finished.value) return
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
    if (q.type === 'multiple') {
      multiSelected.value = new Set(normalizeMultipleAnswer(state.userAnswer))
    } else if (q.type === 'fill') {
      fillAnswer.value = state.userAnswer
    } else if (q.type === 'essay') {
      essayAnswer.value = state.userAnswer
    }
  } else {
    answered.value = false
    lastCorrect.value = false
    multiSelected.value = new Set()
    fillAnswer.value = ''
    essayAnswer.value = ''
  }
}

function recordAnswer(userAnswer: string) {
  const correct = checkAnswer(userAnswer)
  answerStates.value[currentIndex.value] = { correct, userAnswer }
  lastCorrect.value = correct
  answered.value = true
}

function answerSingle(opt: string) {
  if (answered.value) return
  recordAnswer(opt)
}

function answerJudge(val: string) {
  if (answered.value) return
  recordAnswer(val)
}

function toggleMultiple(opt: string) {
  if (answered.value) return
  if (multiSelected.value.has(opt)) {
    multiSelected.value.delete(opt)
  } else {
    multiSelected.value.add(opt)
  }
}

function answerMultiple() {
  if (answered.value) return
  const answer = Array.from(multiSelected.value).sort().join(',')
  recordAnswer(answer)
}

function answerFill() {
  if (answered.value || !fillAnswer.value.trim()) return
  recordAnswer(fillAnswer.value.trim())
}

function answerEssay() {
  if (answered.value || !essayAnswer.value.trim()) return
  recordAnswer(essayAnswer.value.trim())
}

function collectAnswers() {
  if (answered.value) {
    saveCurrentState()
  }
  const mistakes: { question_id: number; user_answer: string }[] = []
  const allAnswers: { question_id: number; user_answer: string; correct: boolean }[] = []
  for (let i = 0; i < questions.value.length; i++) {
    const s = answerStates.value[i]
    if (!s) continue
    allAnswers.push({ question_id: questions.value[i].id, user_answer: s.userAnswer, correct: s.correct })
    if (!s.correct) mistakes.push({ question_id: questions.value[i].id, user_answer: s.userAnswer })
  }
  return { allAnswers, mistakes }
}

async function doSubmit() {
  if (submitted.value) return
  submitted.value = true
  const { allAnswers, mistakes } = collectAnswers()
  if (allAnswers.length > 0) {
    await http.post('/analysis/record-practice-attempt', { bank_id: Number(route.query.bank_id) || null, answers: allAnswers }).catch(() => {})
  }
  if (mistakes.length > 0) {
    await http.post('/analysis/record-practice-mistakes', mistakes).catch(() => {})
  }
}

function finish() {
  doSubmit().finally(() => {
    finished.value = true
  })
}

function autoSubmitOnExit() {
  if (submitted.value || finished.value) return
  submitted.value = true
  const { allAnswers, mistakes } = collectAnswers()
  const token = localStorage.getItem('token')
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (token) headers['Authorization'] = `Bearer ${token}`
  if (allAnswers.length > 0) {
    fetch(`${API_BASE}/analysis/record-practice-attempt`, {
      method: 'POST', headers,
      body: JSON.stringify({ bank_id: Number(route.query.bank_id) || null, answers: allAnswers }),
      keepalive: true,
    }).catch(() => {})
  }
  if (mistakes.length > 0) {
    fetch(`${API_BASE}/analysis/record-practice-mistakes`, {
      method: 'POST', headers,
      body: JSON.stringify(mistakes),
      keepalive: true,
    }).catch(() => {})
  }
}

onBeforeRouteLeave(() => {
  autoSubmitOnExit()
})

function onBeforeUnload() {
  autoSubmitOnExit()
}

onMounted(() => {
  document.addEventListener('keydown', onKeydown)
  window.addEventListener('beforeunload', onBeforeUnload)
})

onUnmounted(() => {
  document.removeEventListener('keydown', onKeydown)
  window.removeEventListener('beforeunload', onBeforeUnload)
})

onMounted(async () => {
  const params: Record<string, string> = {}
  if (route.query.bank_id) params.bank_id = route.query.bank_id as string
  if (route.query.types) params.types = route.query.types as string
  if (route.query.order) params.order = route.query.order as string
  if (route.query.limit) params.limit = route.query.limit as string
  const res = await http.get('/questions/practice', { params })
  questions.value = res.data
  loading.value = false
  if (questions.value.length === 0) {
    finished.value = true
  }
})
</script>

<style scoped>
.loading-container { max-width: 700px; margin: 40px auto; padding: 20px; }
.summary-container { max-width: 500px; margin: 60px auto; }
.summary-stats { display: flex; justify-content: center; gap: 40px; margin-bottom: 24px; }
.summary-stat { text-align: center; }
.summary-stat .num { display: block; font-size: 32px; font-weight: 700; color: #409eff; }
.summary-stat .lbl { font-size: 14px; color: #909399; }

.practice-layout { display: flex; gap: 20px; align-items: flex-start; }
.practice-sidebar { width: 160px; flex-shrink: 0; border: 1px solid var(--el-border-color-light); border-radius: 6px; overflow: hidden; max-height: calc(100vh - 140px); position: sticky; top: 12px; display: flex; flex-direction: column; background: var(--el-bg-color); }
.practice-main { flex: 1; min-width: 0; }

.sidebar-header { padding: 10px 14px; font-weight: 600; font-size: 14px; background: var(--el-fill-color-light); border-bottom: 1px solid var(--el-border-color-light); flex-shrink: 0; color: var(--el-text-color-primary); }
.question-list { padding: 8px; display: flex; flex-wrap: wrap; gap: 6px; overflow-y: auto; flex: 1; align-content: flex-start; }
.question-item { display: flex; align-items: center; gap: 4px; padding: 4px 8px; border-radius: 4px; cursor: pointer; font-size: 13px; border: 2px solid transparent; transition: all 0.1s; color: var(--el-text-color-regular); }
.question-item.item-unanswered { background: var(--el-fill-color-light); color: var(--el-text-color-placeholder); }
.question-item.item-correct { background: var(--el-color-success-light-9); color: var(--el-color-success); border-color: var(--el-color-success); }
.question-item.item-wrong { background: var(--el-color-danger-light-9); color: var(--el-color-danger); border-color: var(--el-color-danger); }
.question-item.item-current { border-color: var(--el-color-primary); }
.q-num { font-weight: 600; min-width: 16px; text-align: center; color: inherit; }
.q-type-badge { font-size: 11px; opacity: 0.7; }
.badge-single { color: #409eff; }
.badge-multiple { color: #e6a23c; }
.badge-judge { color: #67c23a; }
.badge-fill { color: #909399; }
.badge-essay { color: #9b59b6; }

.top-bar { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.progress-info { display: flex; align-items: center; gap: 12px; }
.q-position { font-size: 16px; font-weight: 600; }
.score-info { display: flex; align-items: center; gap: 12px; font-size: 14px; color: #606266; }

.question-card { margin-bottom: 16px; }
.question-content { font-size: 16px; line-height: 1.6; margin-bottom: 20px; white-space: pre-wrap; }

.options { display: flex; flex-direction: column; gap: 8px; }
.option-item { border: 1px solid var(--el-border-color); border-radius: 6px; padding: 10px 16px; cursor: pointer; transition: all 0.15s; }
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

.bottom-bar { display: flex; align-items: center; justify-content: space-between; margin-top: 8px; }
.nav-buttons { display: flex; gap: 8px; }
.explanation-box { margin-top: 16px; padding: 12px 16px; background: var(--el-color-warning-light-9); border-left: 4px solid var(--el-color-warning); border-radius: 4px; }
.explanation-title { font-weight: 600; font-size: 14px; color: var(--el-color-warning); margin-bottom: 6px; }
.explanation-content { font-size: 14px; color: var(--el-text-color-regular); line-height: 1.6; white-space: pre-wrap; }
.supplement-wrapper { margin-top: 8px; }
</style>
