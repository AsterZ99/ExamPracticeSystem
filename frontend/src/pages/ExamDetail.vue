<template>
  <div class="exam-layout">
    <!-- Top Bar -->
    <el-card shadow="always" class="top-bar">
      <div class="top-bar-inner">
        <span class="exam-title">{{ exam.name }}</span>
        <span v-if="!submitted" class="exam-timer" :class="{ warning: remaining <= 300 }">
          {{ formatTime(remaining) }}
        </span>
        <span v-if="submitted" class="exam-score">
          得分: {{ result?.score }} / {{ result?.total }}
        </span>
        <span class="exam-progress">已答 {{ answeredCount }} / {{ questions.length }} 题</span>
      </div>
    </el-card>

    <!-- Loading -->
    <div v-if="loading" class="loading-wrap">
      <el-skeleton :rows="8" animated />
    </div>

    <!-- Exam body -->
    <div v-else class="exam-body">
      <!-- Left: Question Navigator -->
      <el-card class="nav-panel" shadow="never">
        <template #header>题目导航</template>
        <div class="question-grid">
          <div
            v-for="(q, i) in questions"
            :key="q.id"
            class="q-cell"
            :class="cellClass(q.id, i)"
            @click="goTo(i)"
          >
            <span class="q-num">{{ i + 1 }}</span>
            <span class="q-type">{{ typeLabel(q.type) }}</span>
          </div>
        </div>
        <el-divider />
        <div class="legend" v-if="!submitted">
          <span><span class="dot current-dot" /> 当前</span>
          <span><span class="dot answered-dot" /> 已答</span>
          <span><span class="dot correct-dot" /> 答对</span>
          <span><span class="dot wrong-dot" /> 答错</span>
          <span><span class="dot unanswered-dot" /> 未答</span>
        </div>
        <div class="legend" v-else>
          <span><span class="dot correct-dot" /> 正确</span>
          <span><span class="dot wrong-dot" /> 错误</span>
        </div>
      </el-card>

      <!-- Right: Question Display -->
      <el-card class="question-panel" shadow="never">
        <template #header>
          <div class="q-header">
            <span>第 {{ currentIndex + 1 }} / {{ questions.length }} 题</span>
            <el-tag :type="tagType(question.type)" size="small">{{ typeLabel(question.type) }}</el-tag>
            <el-tag size="small" v-if="question.score">{{ question.score }}分</el-tag>
            <el-tag v-if="showResultTag(question.id)" :type="isQuestionCorrect(question.id) ? 'success' : 'danger'" size="small">
              {{ isQuestionCorrect(question.id) ? '正确' : '错误' }}
            </el-tag>
          </div>
        </template>

        <p class="q-content">{{ question.content }}</p>

        <!-- Single choice -->
        <el-radio-group v-if="question.type === 'single'" :model-value="getAnswer(question.id)" class="options-group" :disabled="isLocked(question.id)" @update:model-value="onAnswer(question.id, $event)">
          <el-radio v-for="(opt, j) in question.options" :key="j" :label="opt" class="option-item" :class="optionClass(question, opt)" border>
            {{ String.fromCharCode(65 + j) }}. {{ opt }}
          </el-radio>
        </el-radio-group>

        <!-- Multiple choice -->
        <el-checkbox-group v-else-if="question.type === 'multiple'" :model-value="getArrAnswer(question.id)" class="options-group" :disabled="isLocked(question.id)" @update:model-value="onArrAnswer(question.id, $event)">
          <el-checkbox v-for="(opt, j) in question.options" :key="j" :label="opt" class="option-item" :class="mcOptionClass(question, opt)" border>
            {{ String.fromCharCode(65 + j) }}. {{ opt }}
          </el-checkbox>
        </el-checkbox-group>

        <!-- Judge -->
        <el-radio-group v-else-if="question.type === 'judge'" :model-value="getAnswer(question.id)" class="options-group" :disabled="isLocked(question.id)" @update:model-value="onAnswer(question.id, $event)">
          <el-radio label="正确" class="option-item" :class="judgeOptionClass(question, '正确')" border>正确</el-radio>
          <el-radio label="错误" class="option-item" :class="judgeOptionClass(question, '错误')" border>错误</el-radio>
        </el-radio-group>

        <!-- Fill / Essay -->
        <div v-else-if="question.type === 'fill' || question.type === 'essay'">
          <el-input :model-value="getAnswer(question.id)" type="textarea" :rows="question.type === 'essay' ? 5 : 3" placeholder="请输入答案" :disabled="submitted" @update:model-value="setAnswer(question.id, $event)" />
          <div v-if="submitted" style="margin-top:8px">
            <p><strong>你的答案：</strong>{{ getAnswer(question.id) || '（未作答）' }}</p>
            <p><strong>正确答案：</strong>{{ question.answer }}</p>
          </div>
        </div>

        <!-- Navigation buttons -->
        <div class="nav-buttons">
          <el-button @click="prev" :disabled="currentIndex === 0">上一题</el-button>
          <el-button @click="next" :disabled="currentIndex === questions.length - 1">下一题</el-button>
        </div>
      </el-card>
    </div>

    <!-- Submit bar -->
    <div v-if="!loading && !submitted" class="submit-bar">
      <el-button type="primary" size="large" @click="submit" :loading="submitting" style="width:300px">提交答案</el-button>
    </div>
    <div v-else-if="!loading" class="submit-bar">
      <el-button @click="$router.push('/exams')">返回组卷列表</el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import http from '../services/http'
import type { Exam, Question } from '../types'
import { ElMessage, ElMessageBox } from 'element-plus'

interface Detail {
  question_id: number
  correct: boolean
  user_answer: string
  correct_answer: string
  score: number
}

const route = useRoute()
const examId = computed(() => Number(route.params.id))

const exam = ref<Exam>({ id: 0, name: '', question_ids: [], duration_minutes: 30, create_time: '' })
const questions = ref<Question[]>([])
const answers = ref<Record<string, string | string[]>>({})
const checkedQuestions = ref<Record<number, boolean>>({})
const loading = ref(true)
const submitting = ref(false)
const submitted = ref(false)
const result = ref<{ score: number; total: number; details: Detail[] } | null>(null)
const currentIndex = ref(0)
const remaining = ref(0)
let timer: ReturnType<typeof setInterval> | null = null

const question = computed(() => questions.value[currentIndex.value] ?? { id: 0, type: '', content: '', options: [], answer: '', score: 0, tags: [], difficulty: 0 })

const answeredCount = computed(() => questions.value.filter((q) => checkedQuestions.value[q.id] || isAnswered(q.id)).length)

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
}

function getArrAnswer(qid: number): string[] {
  const a = answers.value[String(qid)]
  return Array.isArray(a) ? a : []
}

function setArrAnswer(qid: number, val: string[]) {
  answers.value[String(qid)] = val
}

function onAnswer(qid: number, val: string) {
  setAnswer(qid, val)
  checkedQuestions.value = { ...checkedQuestions.value, [qid]: true }
}

function onArrAnswer(qid: number, val: string[]) {
  setArrAnswer(qid, val)
  checkedQuestions.value = { ...checkedQuestions.value, [qid]: true }
}

function isLocked(qid: number): boolean {
  return submitted.value || !!checkedQuestions.value[qid]
}

function showResultTag(qid: number): boolean {
  if (submitted.value) return true
  const q = questions.value.find((x) => x.id === qid)
  if (!q || q.type === 'fill' || q.type === 'essay') return false
  return !!checkedQuestions.value[qid]
}

function frontendCorrect(qid: number): boolean {
  const q = questions.value.find((x) => x.id === qid)
  if (!q || !isAnswered(qid)) return false
  const ua = answers.value[String(qid)]
  if (q.type === 'multiple') {
    const arr = Array.isArray(ua) ? [...ua].sort() : []
    try {
      const correctArr = JSON.parse(q.answer || '[]')
      return JSON.stringify(arr) === JSON.stringify([...correctArr].sort())
    } catch { return false }
  }
  return String(ua).trim() === (q.answer || '').trim()
}

function isQuestionCorrect(qid: number): boolean {
  if (submitted.value) {
    const d = result.value?.details.find((x) => x.question_id === qid)
    if (d !== undefined) return d.correct
  }
  return frontendCorrect(qid)
}

function optionClass(q: Question, opt: string): Record<string, boolean> {
  const ua = getAnswer(q.id)
  return {
    'correct-option': isQuestionCorrect(q.id) && opt === q.answer,
    'wrong-option': !isQuestionCorrect(q.id) && ua === opt,
  }
}

function mcOptionClass(q: Question, opt: string): Record<string, boolean> {
  const ua = getArrAnswer(q.id)
  return {
    'correct-option': isQuestionCorrect(q.id) && (q.answer || '').includes(opt),
    'wrong-option': !isQuestionCorrect(q.id) && ua.includes(opt),
  }
}

function judgeOptionClass(q: Question, opt: string): Record<string, boolean> {
  const ua = getAnswer(q.id)
  return {
    'correct-option': isQuestionCorrect(q.id) && q.answer === opt,
    'wrong-option': !isQuestionCorrect(q.id) && ua === opt,
  }
}

function cellClass(qid: number, i: number): Record<string, boolean> {
  return {
    current: currentIndex.value === i,
    'answered': !submitted.value && isAnswered(qid) && !checkedQuestions.value[qid],
    'correct-cell': isQuestionCorrect(qid) && (submitted.value || !!checkedQuestions.value[qid]),
    'wrong-cell': !isQuestionCorrect(qid) && isAnswered(qid) && (submitted.value || !!checkedQuestions.value[qid]),
    'unanswered': !isAnswered(qid),
  }
}

function typeLabel(t: string): string {
  const map: Record<string, string> = { single: '单选', multiple: '多选', judge: '判断', fill: '填空', essay: '简答' }
  return map[t] || t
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

onMounted(async () => {
  const [examRes, questionsRes] = await Promise.all([
    http.get(`/exams/${examId.value}`),
    http.get(`/exams/${examId.value}/questions`),
  ])
  exam.value = examRes.data
  questions.value = questionsRes.data
  remaining.value = (exam.value.duration_minutes || 30) * 60
  loading.value = false

  timer = setInterval(() => {
    if (remaining.value > 0) {
      remaining.value--
    } else {
      clearInterval(timer!)
      ElMessage.warning('时间到，自动交卷')
      doSubmit()
    }
  }, 1000)
})

onUnmounted(() => {
  if (timer) clearInterval(timer)
})

async function doSubmit() {
  submitting.value = true
  try {
    const res = await http.post(`/exams/${examId.value}/submit`, { answers: answers.value })
    result.value = res.data
    submitted.value = true
    if (timer) clearInterval(timer)
  } finally {
    submitting.value = false
  }
}

async function submit() {
  try {
    await ElMessageBox.confirm('确定提交答案吗？', '提示')
  } catch { return }
  await doSubmit()
}
</script>

<style scoped>
.exam-layout { max-width: 1200px; margin: 0 auto; display: flex; flex-direction: column; gap: 12px; }
.top-bar { border-radius: 8px; }
.top-bar-inner { display: flex; align-items: center; gap: 20px; }
.exam-title { font-size: 16px; font-weight: 600; flex: 1; }
.exam-timer { font-size: 18px; font-weight: bold; color: #409eff; }
.exam-timer.warning { color: #e6a23c; animation: pulse 1s infinite; }
.exam-score { font-size: 18px; font-weight: bold; color: #67c23a; }
.exam-progress { color: #909399; font-size: 13px; }
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.5; } }
.loading-wrap { padding: 40px 0; }
.exam-body { display: flex; gap: 16px; align-items: flex-start; }
.nav-panel { width: 220px; flex-shrink: 0; }
.question-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; }
.q-cell { display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 6px 4px; border-radius: 6px; cursor: pointer; font-size: 12px; transition: all 0.15s; border: 2px solid transparent; }
.q-cell:hover { opacity: 0.8; }
.q-cell.unanswered { background: #f0f2f5; color: #606266; }
.q-cell.answered { background: #e1f3d8; color: #67c23a; }
.q-cell.current { border-color: #409eff; background: #ecf5ff; }
.q-cell.correct-cell { background: #e1f3d8; color: #67c23a; border-color: #67c23a; }
.q-cell.wrong-cell { background: #fef0f0; color: #f56c6c; border-color: #f56c6c; }
.q-num { font-weight: 700; font-size: 14px; }
.q-type { font-size: 10px; opacity: 0.7; }
.legend { display: flex; gap: 12px; font-size: 12px; color: #606266; }
.dot { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 4px; vertical-align: middle; }
.current-dot { background: #ecf5ff; border: 2px solid #409eff; }
.answered-dot { background: #e1f3d8; }
.unanswered-dot { background: #f0f2f5; }
.correct-dot { background: #67c23a; }
.wrong-dot { background: #f56c6c; }
.question-panel { flex: 1; }
.q-header { display: flex; align-items: center; gap: 10px; }
.q-content { font-size: 15px; line-height: 1.7; margin-bottom: 20px; white-space: pre-wrap; }
.options-group { display: flex; flex-direction: column; gap: 10px; }
.option-item { margin: 0; width: 100%; }
.option-item.correct-option { background: #e1f3d8; border-color: #67c23a; }
.option-item.wrong-option { background: #fef0f0; border-color: #f56c6c; }
.nav-buttons { display: flex; justify-content: space-between; margin-top: 24px; }
.submit-bar { display: flex; justify-content: center; padding: 12px 0; }
</style>
