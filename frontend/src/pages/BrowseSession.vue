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
    <!-- 与考试页的题目导航保持一致：卡片容器（自带内边距）+ 内部超出时滚动，
         而不是 `overflow: hidden` 把内容压缩裁剪。 -->
    <el-card class="browse-sidebar" shadow="never">
      <template #header>题目列表</template>
      <QuestionNavigator
        :items="navigatorItems"
        :current-index="currentIndex"
        :group-by-type="true"
        @select="goTo"
      />
    </el-card>

    <div class="browse-main">
      <div class="top-bar">
        <span class="q-position">第 {{ currentIndex + 1 }}/{{ questions.length }} 题</span>
        <el-tag>{{ typeLabel(currentQuestion.type) }}</el-tag>
      </div>

      <el-card class="question-card" shadow="never">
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
          <div class="answer-value">
            <div v-for="(line, index) in formatAnswerLines(currentQuestion.answer, currentQuestion.options, currentQuestion.type)" :key="index">{{ line }}</div>
          </div>
        </div>

        <div v-if="currentQuestion.explanation" class="explanation-box">
          <div class="explanation-title">
            解析<AiOriginTag :origin="currentQuestion.explanation_origin" />
          </div>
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
const loadError = ref('')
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
const navigatorItems = computed<NavigatorItem[]>(() => questions.value.map((question, index) => ({
  id: question.id || index,
  index,
  type: question.type,
  state: 'unanswered',
  marked: false,
})))

function goTo(i: number) {
  if (i >= 0 && i < questions.value.length) {
    const token = ++navigationToken
    currentIndex.value = i
    void ensurePage(i, token)
  }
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
onUnmounted(() => {
  document.removeEventListener('keydown', onKeydown)
  void releaseSession()
})

async function createSession(): Promise<number> {
  const created = await http.post<{ practice_session_id: number }>('/practice-sessions', {
    mode: 'browse',
    bank_id: route.query.bank_id ? Number(route.query.bank_id) : null,
    types: route.query.types ? String(route.query.types).split(',').filter(Boolean) : [],
    order: 'sequential',
    limit: Number(route.query.limit) || 100,
    single_answer: route.query.single_answer ? String(route.query.single_answer).split(',') : [],
    exclude_all_correct_multi: route.query.exclude_all_correct_multi === 'true',
    judge_answer: route.query.judge_answer || null,
  })
  return created.data.practice_session_id
}

/**
 * 释放本页会话。
 *
 * 本页是会话终端：没有"续做"入口，离开就再也回不到这个会话，而
 * `PRACTICE_SESSION_MAX_ACTIVE` 是**按用户跨模式**计数的——不释放的话进 3 次
 * 背题/练习就会把练习模式一起堵死（且只能等 2 小时 TTL）。
 * 删除会话不影响练习记录：`practice_attempts` 与 `practice_sessions` 之间没有外键。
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

onMounted(async () => {
  try {
    let id = Number(route.query.session_id)
    if (!Number.isInteger(id) || id <= 0) id = await createSession()
    sessionId.value = id
    let summary
    try {
      summary = await http.get<{ total: number; page_size: number; question_ids: number[]; question_types: string[] }>(`/practice-sessions/${id}`)
    } catch {
      // 会话可能已被释放（上次离开时 DELETE）或 TTL 到期——退回新建，而不是报错。
      id = await createSession()
      sessionId.value = id
      summary = await http.get<{ total: number; page_size: number; question_ids: number[]; question_types: string[] }>(`/practice-sessions/${id}`)
    }
    pageSize.value = summary.data.page_size || 50
    totalCount.value = summary.data.total ?? summary.data.question_ids.length
    questions.value = summary.data.question_ids.map((questionId, index) => ({
      id: questionId,
      type: summary.data.question_types[index] || '',
      content: '', options: [], answer: '', explanation: null, tags: [], bank_id: null,
    }))
    await ensurePage(0, ++navigationToken)
  } catch {
    loadError.value = '题目加载失败，请返回配置页重试'
  } finally {
    loading.value = false
  }
})

async function fetchPage(page: number): Promise<void> {
  const totalPages = Math.ceil(totalCount.value / pageSize.value)
  if (!sessionId.value || page < 0 || page >= totalPages || loadedPages.has(page)) return
  const existing = pageRequests.get(page)
  if (existing) return existing
  const request = http.get<{ items: Array<{ index: number; id: number; type: string; content: string; options: string[] | null; answer: string | null; explanation: string | null; explanation_origin: string | null; tags: string[]; bank_id: number | null }> }>(`/practice-sessions/${sessionId.value}/items`, {
    params: { offset: page * pageSize.value, limit: pageSize.value },
  }).then((res) => {
    for (const item of res.data.items) {
      const old = questions.value[item.index]
      questions.value[item.index] = {
        id: item.id,
        type: item.type,
        content: item.content,
        options: item.options,
        answer: item.answer ?? old?.answer ?? '',
        explanation: item.explanation ?? old?.explanation ?? null,
        explanation_origin: item.explanation_origin ?? old?.explanation_origin ?? null,
        tags: item.tags || [],
        bank_id: item.bank_id,
      }
    }
    loadedPages.add(page)
  }).finally(() => pageRequests.delete(page))
  pageRequests.set(page, request)
  return request
}

async function ensurePage(index: number, token: number): Promise<void> {
  const page = Math.floor(index / pageSize.value)
  pageLoading.value = !loadedPages.has(page)
  try {
    await fetchPage(page)
    void fetchPage(page - 1).catch(() => undefined)
    void fetchPage(page + 1).catch(() => undefined)
  } catch {
    if (token === navigationToken) loadError.value = '题目分页加载失败，请稍后重试'
  } finally {
    if (token === navigationToken) pageLoading.value = false
  }
}
</script>

<style scoped>
.loading-container { max-width: min(700px, calc(100% - 32px)); margin: 40px auto; padding: 20px; }
.browse-layout { max-width: 1400px; margin: 0 auto; padding: 0 16px; display: flex; gap: 12px; align-items: flex-start; }
/* 与考试页 `.nav-panel` 同口径：宽度、最大高度、内部滚动方式都一致。 */
.browse-sidebar { width: clamp(220px, 28vw, 420px); flex-shrink: 0; max-height: calc(100vh - 160px); overflow-y: auto; position: sticky; top: 12px; }
.browse-main { flex: 1; min-width: 0; }
.top-bar { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; }
.q-position { font-size: 16px; font-weight: 600; font-variant-numeric: tabular-nums; }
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
@media (max-width: 767px) {
  .top-bar { flex-wrap: wrap; }
  .browse-layout { flex-direction: column; }
  .browse-sidebar { width: 100%; max-height: none; position: static; }
  .browse-main { width: 100%; }
}
</style>
