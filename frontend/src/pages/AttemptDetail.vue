<template>
  <div v-if="loading" class="loading-wrap">
    <el-skeleton :rows="8" animated />
  </div>

  <el-result v-else-if="loadError" icon="error" title="答题详情加载失败" :sub-title="loadError">
    <template #extra><el-button type="primary" @click="$router.push('/dashboard')">返回看板</el-button></template>
  </el-result>

  <el-result v-else-if="!detail.details.length" icon="info" title="暂无题目详情">
    <template #extra><el-button type="primary" @click="$router.push('/dashboard')">返回看板</el-button></template>
  </el-result>

  <div v-else class="exam-layout">
    <el-card shadow="always" class="top-bar">
      <div class="top-bar-inner">
        <span class="exam-title">{{ detail.exam_name }}</span>
        <span class="exam-score">得分: {{ detail.score }} / {{ detail.total }}</span>
        <span class="exam-progress">{{ currentIndex + 1 }} / {{ detail.details.length }} 题</span>
        <span class="exam-time">{{ formatTime(detail.timestamp) }}</span>
      </div>
    </el-card>

    <div class="exam-body">
      <el-card class="nav-panel" shadow="never">
        <template #header>题目导航</template>
        <div v-for="grp in questionGroups" :key="grp.label" class="nav-section">
          <div class="nav-section-title">{{ grp.label }}</div>
          <div class="question-grid">
            <div
              v-for="item in grp.details"
              :key="item.detail.question_id"
              class="q-cell"
              :class="{ current: currentIndex === item.index, 'correct-cell': item.detail.correct, 'wrong-cell': !item.detail.correct }"
              @click="goTo(item.index)"
            >
              <span class="q-num">{{ item.index + 1 }}</span>
            </div>
          </div>
        </div>
        <el-divider />
        <div class="legend">
          <span><span class="dot correct-dot" /> 正确</span>
          <span><span class="dot wrong-dot" /> 错误</span>
        </div>
      </el-card>

      <el-card class="question-panel" shadow="never">
        <template #header>
          <div class="q-header">
            <span>第 {{ currentIndex + 1 }} / {{ detail.details.length }} 题</span>
            <el-tag :type="tagType(currentQuestion.type)" size="small">{{ typeLabel(currentQuestion.type) }}</el-tag>
            <el-tag size="small">{{ currentQuestion.max_score ?? currentQuestion.score }}分</el-tag>
            <el-tag :type="currentQuestion.correct ? 'success' : 'danger'" size="small">
              {{ currentQuestion.correct ? '正确' : '错误' }}
            </el-tag>
          </div>
        </template>

        <p class="q-content">{{ currentQuestion.content }}</p>

        <el-radio-group v-if="currentQuestion.type === 'single'" :model-value="currentQuestion.user_answer" class="options-group" disabled>
          <el-radio v-for="(opt, j) in currentQuestion.options" :key="j" :label="opt" class="option-item" :class="{ 'correct-option': opt === currentQuestion.correct_answer, 'wrong-option': currentQuestion.user_answer === opt && opt !== currentQuestion.correct_answer }" border>
            {{ String.fromCharCode(65 + j) }}. {{ opt }}
          </el-radio>
        </el-radio-group>

        <el-checkbox-group v-else-if="currentQuestion.type === 'multiple'" :model-value="getArrAnswer(currentQuestion)" class="options-group" disabled>
          <el-checkbox v-for="(opt, j) in currentQuestion.options" :key="j" :label="opt" class="option-item" :class="{ 'correct-option': isCorrectMultipleOption(currentQuestion, opt), 'wrong-option': getArrAnswer(currentQuestion).includes(opt) && !isCorrectMultipleOption(currentQuestion, opt) }" border>
            {{ String.fromCharCode(65 + j) }}. {{ opt }}
          </el-checkbox>
        </el-checkbox-group>

        <el-radio-group v-else-if="currentQuestion.type === 'judge'" :model-value="currentQuestion.user_answer" class="options-group" disabled>
          <el-radio label="正确" class="option-item" :class="{ 'correct-option': currentQuestion.correct_answer === '正确', 'wrong-option': currentQuestion.user_answer === '正确' && currentQuestion.correct_answer !== '正确' }" border>正确</el-radio>
          <el-radio label="错误" class="option-item" :class="{ 'correct-option': currentQuestion.correct_answer === '错误', 'wrong-option': currentQuestion.user_answer === '错误' && currentQuestion.correct_answer !== '错误' }" border>错误</el-radio>
        </el-radio-group>

        <div v-else-if="currentQuestion.type === 'fill' || currentQuestion.type === 'essay'">
          <el-input :model-value="currentQuestion.user_answer" type="textarea" :rows="currentQuestion.type === 'essay' ? 5 : 3" disabled />
          <div style="margin-top:8px">
            <p><strong>你的答案：</strong>{{ currentQuestion.user_answer || '（未作答）' }}</p>
            <p><strong>正确答案：</strong>{{ currentQuestion.correct_answer }}</p>
          </div>
        </div>

        <div v-if="currentQuestion.explanation" class="explanation-box">
          <div class="explanation-title">解析</div>
          <div class="explanation-content"><MdPreview :modelValue="currentQuestion.explanation" /></div>
        </div>

        <div class="nav-buttons">
          <el-button @click="prev" :disabled="currentIndex === 0">上一题</el-button>
          <el-button @click="next" :disabled="currentIndex === detail.details.length - 1">下一题</el-button>
        </div>
      </el-card>
    </div>

    <div class="submit-bar">
      <el-button @click="$router.push('/dashboard')">返回看板</el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import http from '../services/http'
import type { AttemptDetail, QuestionDetail } from '../types'
import { MdPreview } from 'md-editor-v3'
import 'md-editor-v3/lib/style.css'

const route = useRoute()
const attemptId = computed(() => Number(route.params.id))

const loading = ref(true)
const detail = ref<AttemptDetail>({ attempt_id: 0, exam_id: 0, exam_name: '', user_id: 0, score: 0, total: 0, timestamp: '', details: [] })
const currentIndex = ref(0)
const loadError = ref('')

const typeLabels: Record<string, string> = { single: '单选题', multiple: '多选题', judge: '判断题', fill: '填空题', essay: '简答题' }

const currentQuestion = computed(() => detail.value.details[currentIndex.value] || null)

interface DetailGroup {
  label: string
  details: { detail: QuestionDetail; index: number }[]
}

const questionGroups = computed(() => {
  const groups: DetailGroup[] = []
  for (const type of ['single', 'multiple', 'judge', 'fill', 'essay']) {
    const ds = detail.value.details
      .map((detail, index) => ({ detail, index }))
      .filter((item) => item.detail.type === type)
    if (ds.length > 0) {
      groups.push({ label: typeLabels[type] || type, details: ds })
    }
  }
  return groups
})

function getArrAnswer(q: QuestionDetail): string[] {
  const ua = q.user_answer
  if (!ua) return []
  try {
    const p = JSON.parse(ua)
    if (Array.isArray(p)) return p.map(String)
  } catch { }
  return ua.split(/[，,]/).map((s) => s.trim()).filter(Boolean)
}

function isCorrectMultipleOption(q: QuestionDetail, opt: string): boolean {
  try {
    const correctArr: string[] = JSON.parse(q.correct_answer)
    if (Array.isArray(correctArr)) return correctArr.includes(opt)
  } catch { }
  return q.correct_answer.split(/[，,]/).map((s) => s.trim()).includes(opt)
}

function typeLabel(t: string): string {
  return typeLabels[t] || t
}

function tagType(t: string): 'primary' | 'success' | 'warning' | 'info' | 'danger' {
  const map: Record<string, 'primary' | 'success' | 'warning' | 'info' | 'danger'> = {
    single: 'primary', multiple: 'success', judge: 'warning', fill: 'info', essay: 'danger',
  }
  return map[t] || 'info'
}

function formatTime(ts: string): string {
  try {
    const d = new Date(ts)
    return d.toLocaleString('zh-CN')
  } catch {
    return ts
  }
}

function goTo(i: number) {
  if (i >= 0 && i < detail.value.details.length) currentIndex.value = i
}

function prev() { goTo(currentIndex.value - 1) }
function next() { goTo(currentIndex.value + 1) }

function onKeydown(e: KeyboardEvent) {
  if (loading.value) return
  if (e.key === 'ArrowLeft' && currentIndex.value > 0) {
    e.preventDefault()
    prev()
  } else if (e.key === 'ArrowRight' && currentIndex.value < detail.value.details.length - 1) {
    e.preventDefault()
    next()
  }
}

onMounted(() => document.addEventListener('keydown', onKeydown))
onUnmounted(() => document.removeEventListener('keydown', onKeydown))

onMounted(async () => {
  try {
    const res = await http.get(`/attempts/${attemptId.value}`)
    detail.value = res.data
  } catch {
    loadError.value = '答题详情加载失败，请稍后重试'
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.exam-layout { max-width: 1400px; margin: 0 auto; padding: 0 16px; display: flex; flex-direction: column; gap: 12px; }
.top-bar { border-radius: 8px; }
.top-bar-inner { display: flex; align-items: center; gap: 20px; }
.exam-title { font-size: 16px; font-weight: 600; flex: 1; }
.exam-score { font-size: 18px; font-weight: bold; color: var(--el-color-success); }
.exam-progress { color: var(--el-text-color-secondary); font-size: 13px; }
.exam-time { color: var(--el-text-color-secondary); font-size: 13px; }
.loading-wrap { padding: 40px 0; }
.exam-body { display: flex; gap: 16px; align-items: flex-start; }
.nav-panel { width: clamp(220px, 28vw, 420px); flex-shrink: 0; }
.nav-section { margin-bottom: 12px; }
.nav-section-title { font-size: 12px; font-weight: 600; color: var(--el-text-color-secondary); margin-bottom: 4px; padding-left: 2px; }
.question-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(44px, 1fr)); gap: 4px; }
.q-cell { display: flex; align-items: center; justify-content: center; padding: 6px 4px; border-radius: 6px; cursor: pointer; font-size: 12px; transition: all 0.15s; border: 2px solid transparent; }
.q-cell:hover { opacity: 0.8; }
.q-cell.current { border-color: var(--el-color-primary); background: var(--el-color-primary-light-9); }
.q-cell.correct-cell { background: var(--el-color-success-light-9); color: var(--el-color-success); border-color: var(--el-color-success); }
.q-cell.wrong-cell { background: var(--el-color-danger-light-9); color: var(--el-color-danger); border-color: var(--el-color-danger); }
.q-num { font-weight: 700; font-size: 14px; }
.legend { display: flex; gap: 12px; font-size: 12px; color: var(--el-text-color-secondary); }
.dot { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 4px; vertical-align: middle; }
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
.submit-bar { display: flex; justify-content: center; padding: 12px 0; }
.explanation-box { margin-top: 16px; padding: 12px 16px; background: var(--el-color-warning-light-9); border-left: 4px solid var(--el-color-warning); border-radius: 4px; }
.explanation-title { font-weight: 600; font-size: 14px; color: var(--el-color-warning); margin-bottom: 6px; }
.explanation-content { margin-top: 6px; }
</style>
