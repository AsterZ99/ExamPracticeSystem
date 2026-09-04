<template>
  <div v-if="loading" class="loading-container">
    <el-skeleton :rows="5" animated />
  </div>

  <div v-else-if="loadError" class="state-container">
    <el-result icon="error" title="题目加载失败" :sub-title="loadError">
      <template #extra><el-button type="primary" @click="$router.push('/browse')">返回配置</el-button></template>
    </el-result>
  </div>

  <div v-else-if="questions.length === 0" class="state-container">
    <el-empty description="没有符合条件的题目">
      <el-button type="primary" @click="$router.push('/browse')">返回配置</el-button>
    </el-empty>
  </div>

  <div v-else class="browse-layout">
    <div class="browse-sidebar">
      <div class="sidebar-header">题目列表</div>
      <div class="question-list">
        <div
          v-for="(q, i) in questions"
          :key="q.id"
          class="question-item"
          :class="{ 'item-current': i === currentIndex }"
          @click="goTo(i)"
        >
          <span class="q-num">{{ i + 1 }}</span>
          <span class="q-type-badge" :class="'badge-' + q.type">{{ typeLabel(q.type).charAt(0) }}</span>
        </div>
      </div>
    </div>

    <div class="browse-main">
      <div class="top-bar">
        <span class="q-position">第 {{ currentIndex + 1 }}/{{ questions.length }} 题</span>
        <el-tag>{{ typeLabel(currentQuestion.type) }}</el-tag>
      </div>

      <el-card class="question-card">
        <div class="question-content">{{ currentQuestion.content }}</div>

        <div v-if="currentQuestion.options" class="options">
          <div v-for="(opt, i) in currentQuestion.options" :key="i" class="option-item">
            <span class="option-label">{{ String.fromCharCode(65 + i) }}.</span>
            <span>{{ opt }}</span>
          </div>
        </div>

        <el-divider />
        <div class="answer-section">
          <div class="answer-label">正确答案：</div>
          <div class="answer-value">{{ formatAnswer(currentQuestion.answer, currentQuestion.options, currentQuestion.type) }}</div>
        </div>

        <div v-if="currentQuestion.explanation" class="explanation-box">
          <div class="explanation-title">解析</div>
          <div class="explanation-content"><MdPreview :modelValue="currentQuestion.explanation" /></div>
        </div>

        <div class="supplement-wrapper">
          <SupplementSubmit :question-id="currentQuestion.id" />
        </div>
      </el-card>

      <div class="bottom-bar">
        <el-button @click="$router.push('/browse')">返回配置</el-button>
        <div class="nav-buttons">
          <el-button v-if="currentIndex > 0" @click="goTo(currentIndex - 1)">上一题</el-button>
          <el-button v-if="currentIndex < questions.length - 1" type="primary" @click="goTo(currentIndex + 1)">下一题</el-button>
          <el-button v-else type="success" @click="$router.push('/browse')">完成</el-button>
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
import SupplementSubmit from '../components/SupplementSubmit.vue'
import { MdPreview } from 'md-editor-v3'
import 'md-editor-v3/lib/style.css'

const route = useRoute()
const questions = ref<Question[]>([])
const loading = ref(true)
const currentIndex = ref(0)
const loadError = ref('')

const typeLabels: Record<string, string> = {
  single: '单选题', multiple: '多选题', judge: '判断题', fill: '填空题', essay: '简答题',
}

function typeLabel(t: string): string {
  return typeLabels[t] || t
}

const currentQuestion = computed(() => questions.value[currentIndex.value])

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

function goTo(i: number) {
  if (i >= 0 && i < questions.value.length) currentIndex.value = i
}

function onKeydown(e: KeyboardEvent) {
  if (loading.value) return
  const tag = (e.target as HTMLElement)?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || (e.target as HTMLElement)?.isContentEditable) return
  if (e.key === 'ArrowLeft' && currentIndex.value > 0) {
    e.preventDefault()
    goTo(currentIndex.value - 1)
  } else if (e.key === 'ArrowRight' && currentIndex.value < questions.value.length - 1) {
    e.preventDefault()
    goTo(currentIndex.value + 1)
  }
}

onMounted(() => document.addEventListener('keydown', onKeydown))
onUnmounted(() => document.removeEventListener('keydown', onKeydown))

onMounted(async () => {
  try {
    const params: Record<string, string> = {}
    if (route.query.bank_id) params.bank_id = route.query.bank_id as string
    if (route.query.types) params.types = route.query.types as string
    if (route.query.limit) params.limit = route.query.limit as string
    if (route.query.single_answer) params.single_answer = route.query.single_answer as string
    if (route.query.exclude_all_correct_multi) params.exclude_all_correct_multi = route.query.exclude_all_correct_multi as string
    if (route.query.judge_answer) params.judge_answer = route.query.judge_answer as string
  const res = await http.get('/questions/practice', { params })
  questions.value = res.data
  } catch {
    loadError.value = '题目加载失败，请返回配置页重试'
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.loading-container { max-width: min(700px, calc(100% - 32px)); margin: 40px auto; padding: 20px; }
.browse-layout { max-width: 1400px; margin: 0 auto; padding: 0 16px; display: flex; gap: 20px; align-items: flex-start; }
.browse-sidebar { width: clamp(180px, 25vw, 400px); flex-shrink: 0; border: 1px solid var(--el-border-color-light); border-radius: 6px; overflow: hidden; max-height: calc(100vh - 140px); position: sticky; top: 12px; display: flex; flex-direction: column; }
.browse-main { flex: 1; min-width: 0; }
.sidebar-header { padding: 10px 14px; font-weight: 600; font-size: 14px; background: var(--el-fill-color-light); border-bottom: 1px solid var(--el-border-color-light); flex-shrink: 0; color: var(--el-text-color-primary); }
.question-list { padding: 8px; display: grid; grid-template-columns: repeat(auto-fill, minmax(52px, 1fr)); gap: 6px; overflow-y: auto; flex: 1; align-content: flex-start; }
.question-item { display: flex; align-items: center; justify-content: center; gap: 4px; padding: 4px 8px; border-radius: 4px; cursor: pointer; font-size: 13px; border: 2px solid transparent; background: var(--el-fill-color-light); color: var(--el-text-color-placeholder); }
.question-item.item-current { border-color: var(--el-color-primary); background: var(--el-color-primary-light-9); color: var(--el-color-primary); }
.q-num { font-weight: 600; min-width: 16px; text-align: center; color: inherit; }
.q-type-badge { font-size: 11px; }
.badge-single { color: #409eff; }
.badge-multiple { color: #e6a23c; }
.badge-judge { color: #67c23a; }
.badge-fill { color: #909399; }
.badge-essay { color: #9b59b6; }
.top-bar { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; }
.q-position { font-size: 16px; font-weight: 600; }
.question-card { margin-bottom: 16px; }
.question-content { font-size: 16px; line-height: 1.6; margin-bottom: 20px; white-space: pre-wrap; }
.options { display: flex; flex-direction: column; gap: 8px; padding: 0; }
.option-item { border: 1px solid var(--el-border-color); border-radius: 6px; padding: 10px 16px; background: var(--el-fill-color-light); display: flex; gap: 8px; word-break: break-word; white-space: pre-wrap; }
.option-label { font-weight: 600; color: var(--el-text-color-regular); }
.answer-section { display: flex; gap: 8px; align-items: center; margin-top: 8px; }
.answer-label { font-weight: 600; color: var(--el-color-primary); font-size: 15px; }
.answer-value { font-size: 15px; color: var(--el-color-success); font-weight: 600; }
.explanation-box { margin-top: 16px; padding: 12px 16px; background: var(--el-color-warning-light-9); border-left: 4px solid var(--el-color-warning); border-radius: 4px; }
.explanation-title { font-weight: 600; font-size: 14px; color: var(--el-color-warning); margin-bottom: 6px; }
.explanation-content { margin-top: 6px; }
.supplement-wrapper { margin-top: 8px; }
.bottom-bar { display: flex; align-items: center; justify-content: space-between; margin-top: 8px; }
.nav-buttons { display: flex; gap: 8px; }
</style>
