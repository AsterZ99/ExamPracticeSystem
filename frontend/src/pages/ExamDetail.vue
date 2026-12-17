<template>
  <div class="exam-layout">
    <el-card shadow="never" class="top-bar">
      <div class="top-bar-inner">
        <span class="exam-title">{{ exam.name }}</span>
        <el-tag v-if="exam.visibility" :type="visibilityTagType(exam.visibility)" size="small" effect="plain" class="visibility-tag">
          {{ visibilityLabel(exam.visibility) }}
        </el-tag>
        <span v-if="!submitted" class="exam-timer" :class="timerLevel">
          {{ formatTime(remaining) }}
        </span>
        <span v-if="submitted" class="exam-score">
          得分: {{ result?.score }} / {{ result?.total }}
        </span>
        <span class="exam-progress">
          <span class="exam-progress-full">已答 {{ answeredCount }} / {{ questions.length }} 题</span>
          <span class="exam-progress-compact" aria-hidden="true">{{ answeredCount }}/{{ questions.length }}</span>
        </span>
        <el-button v-if="!submitted" class="top-bar-action" type="primary" size="small" @click="submit" :loading="submitting">提交答案</el-button>
        <el-tag v-if="!submitted && draftSyncStatus !== 'synced'" class="draft-sync-tag" size="small" effect="plain" :type="draftStatusTagType">
          {{ draftStatusLabel }}
        </el-tag>
        <template v-if="submitted">
          <el-button v-if="isAdmin" class="top-bar-action" size="small" type="success" @click="exportResults">导出成绩 CSV</el-button>
          <el-button class="top-bar-action" size="small" @click="$router.push('/exams')">返回考试列表</el-button>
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
      <el-alert
        v-if="!submitted && draftSyncStatus === 'conflict'"
        class="draft-conflict-alert"
        type="warning"
        :closable="false"
        title="草稿冲突：请选择保留哪个版本"
      >
        <template #default>
          <div class="draft-conflict-actions">
            <span>另一个标签页保存了更新的草稿。</span>
            <el-button size="small" @click="acceptServerDraft">使用服务器草稿</el-button>
            <el-button size="small" type="warning" @click="keepLocalDraft">保留本地并重试</el-button>
          </div>
        </template>
      </el-alert>
      <el-card class="nav-panel" shadow="never">
        <template #header>题目导航</template>
        <div class="nav-tools" v-if="!submitted">
          <el-button size="small" text @click="nextMarked" :disabled="markedCount === 0">下一道标记题</el-button>
        </div>
        <QuestionNavigator
          :items="navigatorItems"
          :current-index="currentIndex"
          :group-by-type="true"
          :filter="navFilter"
          @select="goTo"
          @filter-change="navFilter = $event"
        />
      </el-card>

      <el-card class="question-panel" shadow="never">
        <template #header>
          <div class="q-header">
            <span>第 {{ currentIndex + 1 }} / {{ questions.length }} 题</span>
            <el-tag :type="tagType(question.type)" size="small">{{ typeLabel(question.type) }}</el-tag>
            <el-tag size="small" v-if="question.score">{{ question.score }}分</el-tag>
            <el-tag v-if="submitted" :type="!hasAnswered(question) ? 'info' : (detail?.correct ? 'success' : 'danger')" size="small">
              {{ !hasAnswered(question) ? '未作答' : (detail?.correct ? '正确' : '错误') }}
            </el-tag>
            <el-button v-if="!submitted" size="small" text :type="isMarked(question.id) ? 'warning' : 'default'" @click="toggleMarked(question.id)">
              {{ isMarked(question.id) ? '取消待查' : '标记待查' }}
            </el-button>
          </div>
        </template>

        <p class="q-content">{{ question.content }}</p>

        <el-radio-group v-if="question.type === 'single'" :model-value="getAnswer(question.id)" class="options-group" :disabled="submitted" @update:model-value="setAnswer(question.id, $event)">
          <el-radio v-for="(opt, j) in question.options" :key="j" :label="opt" class="option-item" :class="{ 'correct-option': submitted && opt === question.answer, 'wrong-option': submitted && getAnswer(question.id) === opt && opt !== question.answer }" border>
            {{ String.fromCharCode(65 + j) }}. {{ opt }}
          </el-radio>
        </el-radio-group>

        <el-checkbox-group v-else-if="question.type === 'multiple'" :model-value="getArrAnswer(question.id)" class="options-group" :disabled="submitted" @update:model-value="setArrAnswer(question.id, $event)">
          <el-checkbox v-for="(opt, j) in question.options" :key="j" :label="opt" class="option-item" :class="{ 'correct-option': submitted && isCorrectMultipleOption(question, opt), 'wrong-option': submitted && wrongPickedOptions.includes(opt) }" border>
            {{ String.fromCharCode(65 + j) }}. {{ opt }}
          </el-checkbox>
        </el-checkbox-group>
        <div v-if="!submitted && question.type === 'multiple'" style="margin-top:8px">
          <el-button size="small" @click="selectAllMultiple(question)" :disabled="allOptionsSelected">全选</el-button>
          <el-button size="small" @click="clearMultiple(question)" :disabled="!multipleSelectionPresent">清除</el-button>
        </div>
        <div v-if="submitted && question.type === 'multiple'" class="answer-review">
          <strong>正确答案：</strong>
          <div v-for="(line, index) in formatAnswerLines(question.answer, question.options, question.type)" :key="index">{{ line }}</div>
        </div>

        <el-radio-group v-else-if="question.type === 'judge'" :model-value="getAnswer(question.id)" class="options-group" :disabled="submitted" @update:model-value="setAnswer(question.id, $event)">
          <el-radio label="正确" class="option-item" :class="{ 'correct-option': submitted && isJudgeTrue(question.answer), 'wrong-option': submitted && isJudgeTrue(getAnswer(question.id)) && !isJudgeTrue(question.answer) }" border>正确</el-radio>
          <el-radio label="错误" class="option-item" :class="{ 'correct-option': submitted && normalizeJudge(question.answer) === '错误', 'wrong-option': submitted && normalizeJudge(getAnswer(question.id)) === '错误' && normalizeJudge(question.answer) !== '错误' }" border>错误</el-radio>
        </el-radio-group>

        <div v-else-if="question.type === 'fill' || question.type === 'essay'">
          <el-input :model-value="getAnswer(question.id)" type="textarea" :rows="question.type === 'essay' ? 5 : 3" placeholder="请输入答案" :disabled="submitted" @update:model-value="setAnswer(question.id, $event)" />
          <div v-if="submitted" style="margin-top:8px">
            <p><strong>你的答案：</strong>{{ getAnswer(question.id) || '（未作答）' }}</p>
            <p><strong>正确答案：</strong>{{ question.answer }}</p>
          </div>
        </div>

        <div v-if="submitted && question.explanation" class="explanation-box">
          <div class="explanation-title">
            解析<AiOriginTag :origin="question.explanation_origin" />
          </div>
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
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import http from '../services/http'
import { useUserStore } from '../store/user'
import type { Exam, ExamQuestion, Question } from '../types'
import { ElMessage, ElMessageBox } from 'element-plus'
import SupplementSubmit from '../components/SupplementSubmit.vue'
import QuestionNavigator from '../components/QuestionNavigator.vue'
import type { NavigatorFilter, NavigatorItem } from '../utils/questionNavigator'
import { MdPreview } from 'md-editor-v3'
import AiOriginTag from '../components/AiOriginTag.vue'
import { formatAnswerLines, isJudgeTrue, normalizeJudge } from '../utils/answers'
import {
  acceptServerDraftState,
  cloneAnswers,
  conflictFromContext,
  draftStatusLabel as formatDraftStatusLabel,
  draftStatusTagType as formatDraftStatusTagType,
  draftSubmitGate,
  isAnswered as isAnswerValue,
  isMarked as isQuestionMarked,
  keepLocalDraftState,
  nextMarkedIndex,
  normalizeAnswersState,
  resolveDraftRestore,
  resolveSyncAccepted,
  toggleMarked as toggleMarkedIds,
} from '../utils/examDraft'
import type { DraftConflict, DraftSyncStatus } from '../utils/examDraft'
import {
  clearOptions,
  hasSelection,
  isCorrectOption,
  isEveryOptionSelected,
  selectionForQuestion,
  selectAllOptions,
  selectedWrongOptions,
} from '../utils/multipleChoice'
import 'md-editor-v3/lib/style.css'

interface Detail {
  question_id: number
  correct: boolean
  user_answer: string
  correct_answer: string
  score: number
  explanation: string | null
  explanation_origin: string | null
}

interface ExamDraft {
  userId: number
  examId: number
  sessionId: number
  expiresAt: string
  questions: ExamQuestion[]
  answers: Record<string, string | string[]>
  markedQuestionIds: number[]
  revision: number
  dirty?: boolean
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
const markedQuestionIds = ref<number[]>([])
const draftRevision = ref(0)
const draftDirty = ref(false)
const draftSyncStatus = ref<DraftSyncStatus>('synced')
const draftConflict = ref<DraftConflict | null>(null)
const navFilter = ref<NavigatorFilter>('all')
let timer: ReturnType<typeof setInterval> | null = null
let draftSyncTimer: ReturnType<typeof setTimeout> | null = null
let draftSyncInFlight = false
let draftSyncQueued = false
let draftSyncPromise: Promise<boolean> | null = null

const typeLabels: Record<string, string> = { single: '单选题', multiple: '多选题', judge: '判断题', fill: '填空题', essay: '简答题' }

const question = computed<ExamQuestion>(() => questions.value[currentIndex.value] ?? { id: 0, type: '', content: '', options: [], answer: '', score: 0, tags: [], bank_id: null })

const detail = computed(() => result.value?.details.find((d) => d.question_id === question.value.id))

const answeredCount = computed(() => questions.value.filter((q) => isAnswered(q.id)).length)
const markedCount = computed(() => markedQuestionIds.value.length)
const unansweredCount = computed(() => questions.value.length - answeredCount.value)
const draftStatusLabel = computed(() => formatDraftStatusLabel(draftSyncStatus.value))
const draftStatusTagType = computed(() => formatDraftStatusTagType(draftSyncStatus.value))
const TIMER_WARNING_SECONDS = 300
const TIMER_DANGER_SECONDS = 60
const timerLevel = computed<'warning' | 'danger' | ''>(() => {
  if (remaining.value <= TIMER_DANGER_SECONDS) return 'danger'
  if (remaining.value <= TIMER_WARNING_SECONDS) return 'warning'
  return ''
})

const allQuestionIds = computed(() => questions.value.map((q) => q.id))

// Multiple-choice presentation state, delegated to the pure module so the set
// arithmetic is unit tested instead of living in the template (AUD5-07).
const multipleSelection = computed(() => getArrAnswer(question.value.id))
const allOptionsSelected = computed(() =>
  isEveryOptionSelected(question.value.options, multipleSelection.value),
)
const multipleSelectionPresent = computed(() => hasSelection(multipleSelection.value))
const wrongPickedOptions = computed(() =>
  selectedWrongOptions(question.value, multipleSelection.value),
)
const resultDetailMap = computed(() => new Map((result.value?.details || []).map((entry) => [entry.question_id, entry])))
const questionIndexMap = computed(() => new Map(questions.value.map((item, index) => [item.id, index])))
const navigatorItems = ref<NavigatorItem[]>([])

function rebuildNavigatorItems() {
  navigatorItems.value = questions.value.map((item, index) => {
    const resultDetail = resultDetailMap.value.get(item.id)
    return {
      id: item.id,
      index,
      type: item.type,
      state: submitted.value && resultDetail
        ? (isAnswered(item.id) ? (resultDetail.correct ? 'correct' : 'wrong') : 'unanswered')
        : (isAnswered(item.id) ? 'answered' : 'unanswered'),
      marked: isMarked(item.id),
    }
  })
}

function refreshNavigatorItem(qid: number) {
  const index = questionIndexMap.value.get(qid)
  if (index === undefined || !navigatorItems.value[index]) return
  const item = navigatorItems.value[index]
  const resultDetail = resultDetailMap.value.get(qid)
  navigatorItems.value[index] = {
    ...item,
    state: submitted.value && resultDetail
      ? (isAnswered(qid) ? (resultDetail.correct ? 'correct' : 'wrong') : 'unanswered')
      : (isAnswered(qid) ? 'answered' : 'unanswered'),
    marked: isMarked(qid),
  }
}

function isAnswered(qid: number): boolean {
  return isAnswerValue(answers.value[String(qid)])
}

function hasAnswered(target: ExamQuestion): boolean {
  if (target.type === 'multiple') return getArrAnswer(target.id).length > 0
  const value = getAnswer(target.id)
  return !!(value && String(value).trim())
}

function getAnswer(qid: number): string {
  const a = answers.value[String(qid)]
  return Array.isArray(a) ? '' : (a ?? '')
}

function setAnswer(qid: number, val: string) {
  answers.value[String(qid)] = val
  refreshNavigatorItem(qid)
  markDraftDirty()
}

function getArrAnswer(qid: number): string[] {
  // Only ever called for the question on screen, so the normalisation can be
  // keyed to that question's own options: a draft restored from the server or
  // from an old local storage entry can carry a legacy string ("A,C", "A，C"
  // or a JSON array), duplicates, or options that no longer exist.  Without
  // this, such a draft showed as "answered" in the navigator while no checkbox
  // was ticked, and the submitted payload disagreed with what the user saw
  // (AUD6-04).
  return selectionForQuestion(question.value, answers.value[String(qid)])
}

function setArrAnswer(qid: number, val: string[]) {
  answers.value[String(qid)] = val
  refreshNavigatorItem(qid)
  markDraftDirty()
}

function selectAllMultiple(q: Question) {
  if (submitted.value) return
  answers.value[String(q.id)] = selectAllOptions(q.options)
  refreshNavigatorItem(q.id)
  markDraftDirty()
}

function clearMultiple(q: Question) {
  if (submitted.value) return
  answers.value[String(q.id)] = clearOptions()
  refreshNavigatorItem(q.id)
  markDraftDirty()
}

function isMarked(qid: number): boolean {
  return isQuestionMarked(markedQuestionIds.value, qid)
}

function toggleMarked(qid: number) {
  if (submitted.value) return
  markedQuestionIds.value = toggleMarkedIds(markedQuestionIds.value, qid)
  refreshNavigatorItem(qid)
  markDraftDirty()
}

function draftStorageKey(): string {
  return `exam-draft:${examId.value}`
}

function clearDraft() {
  sessionStorage.removeItem(draftStorageKey())
}

interface DraftResponse {
  session_id: number
  exam_id: number
  status: string
  revision: number
  draft_answers: Record<string, string | string[]>
  marked_question_ids: number[]
  draft_updated_at: string | null
}

type DraftErrorResponse = {
  status?: number
  data?: { detail?: unknown }
}

function persistLocalDraft() {
  if (sessionId.value === null || questions.value.length === 0 || !userStore.user) return
  const draft: ExamDraft = {
    userId: userStore.user.id,
    examId: examId.value,
    sessionId: sessionId.value,
    expiresAt: expiresAt.value,
    questions: questions.value,
    answers: cloneAnswers(answers.value),
    markedQuestionIds: [...markedQuestionIds.value],
    revision: draftRevision.value,
    dirty: draftDirty.value,
  }
  sessionStorage.setItem(draftStorageKey(), JSON.stringify(draft))
}

function markDraftDirty() {
  draftDirty.value = true
  if (draftSyncStatus.value !== 'conflict') draftSyncStatus.value = 'pending'
  persistLocalDraft()
  scheduleServerDraftSync()
}

function scheduleServerDraftSync(delay = 500) {
  if (submitted.value || sessionId.value === null || !draftDirty.value) return
  if (draftSyncTimer) clearTimeout(draftSyncTimer)
  draftSyncTimer = setTimeout(() => { void syncServerDraft() }, delay)
}

function parseDraftConflict(error: unknown): DraftErrorResponse | null {
  const response = (error as { response?: DraftErrorResponse })?.response
  if (response?.status !== 409) return null
  return response
}

function syncServerDraft(): Promise<boolean> {
  if (submitted.value || sessionId.value === null || !draftDirty.value) return Promise.resolve(true)
  if (draftSyncInFlight) {
    draftSyncQueued = true
    return draftSyncPromise ?? Promise.resolve(false)
  }

  const syncSessionId = sessionId.value
  const payloadAnswers = cloneAnswers(answers.value)
  const payloadMarked = [...markedQuestionIds.value]
  const expectedRevision = draftRevision.value
  draftSyncInFlight = true
  draftSyncStatus.value = 'syncing'
  const promise = (async () => {
    let accepted = false
    try {
      const response = await http.put<DraftResponse>(`/exams/${examId.value}/sessions/${syncSessionId}/draft`, {
        answers: payloadAnswers,
        marked_question_ids: payloadMarked,
        expected_revision: expectedRevision,
      })
      draftRevision.value = Number(response.data.revision)
      accepted = true
      // Edits made while the PUT was in flight leave the server payload stale,
      // so the draft stays dirty and a follow-up sync is queued.
      const outcome = resolveSyncAccepted(
        { answers: answers.value, markedQuestionIds: markedQuestionIds.value },
        { answers: payloadAnswers, markedQuestionIds: payloadMarked },
      )
      draftDirty.value = outcome.dirty
      draftSyncStatus.value = outcome.status
      if (outcome.dirty) draftSyncQueued = true
      persistLocalDraft()
    } catch (error: unknown) {
      const response = parseDraftConflict(error)
      const detail = response?.data?.detail
      if (detail && typeof detail === 'object' && 'code' in detail && (detail as { code?: unknown }).code === 'DRAFT_CONFLICT') {
        const conflict = conflictFromContext((detail as { context?: unknown }).context)
        if (conflict) {
          draftConflict.value = conflict
          draftSyncStatus.value = 'conflict'
          draftDirty.value = true
          persistLocalDraft()
          return false
        }
      }
      draftSyncStatus.value = 'error'
      draftDirty.value = true
      persistLocalDraft()
      console.warn('exam draft sync failed', error)
    } finally {
      draftSyncInFlight = false
      draftSyncPromise = null
      if (draftSyncQueued) {
        draftSyncQueued = false
        if (draftDirty.value && draftSyncStatus.value !== 'conflict') scheduleServerDraftSync(0)
      }
    }
    return accepted
  })()
  draftSyncPromise = promise
  return promise
}

function acceptServerDraft() {
  const conflict = draftConflict.value
  if (!conflict) return
  const serverState = acceptServerDraftState(conflict)
  // AUD7-04: the accepted server map is normalised too, so a legacy server
  // draft ("A,C", a stale option, a removed question's key) can never
  // re-enter the reactive state through the conflict path.
  answers.value = normalizeAnswersState(questions.value, serverState.answers)
  markedQuestionIds.value = serverState.markedQuestionIds
  draftRevision.value = serverState.revision
  draftConflict.value = null
  draftDirty.value = false
  draftSyncStatus.value = 'synced'
  rebuildNavigatorItems()
  persistLocalDraft()
}

function keepLocalDraft() {
  const conflict = draftConflict.value
  if (!conflict) return
  // Adopt the server revision so the next PUT is accepted instead of
  // conflicting again, while the local edits stay in place.
  const kept = keepLocalDraftState(conflict)
  draftRevision.value = kept.revision
  draftConflict.value = null
  draftDirty.value = kept.dirty
  draftSyncStatus.value = kept.status
  persistLocalDraft()
  scheduleServerDraftSync(0)
}

async function flushDraftSync(): Promise<boolean> {
  for (let attempt = 0; attempt < 3 && draftDirty.value; attempt += 1) {
    const synced = await syncServerDraft()
    if (draftSyncStatus.value === 'conflict') return false
    if (synced && !draftDirty.value) return true
  }
  return !draftDirty.value && draftSyncStatus.value !== 'conflict'
}

/**
 * Envelope validation stays in the page because it is storage-specific: a
 * draft belonging to another exam, user or session - or one that has expired -
 * must never be applied.  The revision decision itself lives in
 * ``utils/examDraft.ts`` so it is unit testable.
 */
function readLocalDraft(): ExamDraft | null {
  const raw = sessionStorage.getItem(draftStorageKey())
  if (!raw) return null
  try {
    const draft = JSON.parse(raw) as ExamDraft
    const expiry = Date.parse(draft.expiresAt)
    if (
      draft.examId !== examId.value
      || draft.userId !== userStore.user?.id
      || draft.sessionId !== sessionId.value
      || !draft.questions?.length
      || Number.isNaN(expiry)
      || expiry <= Date.now()
    ) {
      clearDraft()
      return null
    }
    return draft
  } catch {
    clearDraft()
    return null
  }
}

function restoreDraft(serverRevision: number, serverAnswers: Record<string, string | string[]>, serverMarked: number[]): boolean {
  const local = readLocalDraft()
  const decision = resolveDraftRestore({ serverRevision, serverAnswers, serverMarked, local })
  // AUD7-04: the restored map is normalised against the question list that
  // will actually be shown - the locally stored one when the local draft
  // wins, the loaded one otherwise.  Legacy "A,C" drafts, values for options
  // that no longer exist and keys of removed questions collapse here, so the
  // navigator state, the checkboxes and every later payload agree from the
  // first render instead of only at display time.
  const activeQuestions = decision.useLocal && local ? local.questions : questions.value
  answers.value = normalizeAnswersState(activeQuestions, decision.answers)
  markedQuestionIds.value = decision.markedQuestionIds
  draftRevision.value = decision.revision
  draftDirty.value = decision.dirty
  draftSyncStatus.value = decision.status
  draftConflict.value = decision.conflict
  if (decision.clearLocal) clearDraft()
  if (decision.useLocal && local) questions.value = local.questions
  return decision.useLocal
}

function isCorrectMultipleOption(q: Question, option: string): boolean {
  return isCorrectOption(q, option)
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
  if (i >= 0 && i < questions.value.length) {
    currentIndex.value = i
    if (!submitted.value) void syncServerDraft()
  }
}

function prev() { goTo(currentIndex.value - 1) }
function next() { goTo(currentIndex.value + 1) }

function nextMarked() {
  const index = nextMarkedIndex(markedQuestionIds.value, allQuestionIds.value, currentIndex.value)
  if (index !== null) goTo(index)
}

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

function onVisibilityChange() {
  if (document.visibilityState === 'hidden' && !submitted.value) {
    persistLocalDraft()
    void syncServerDraft()
  }
}

function onOnline() {
  if (submitted.value || !draftDirty.value) return
  if (draftSyncStatus.value !== 'conflict') draftSyncStatus.value = 'pending'
  scheduleServerDraftSync(0)
}

onMounted(() => {
  document.addEventListener('keydown', onKeydown)
  document.addEventListener('visibilitychange', onVisibilityChange)
  window.addEventListener('online', onOnline)
})

onMounted(async () => {
  try {
    const examRes = await http.get(`/exams/${examId.value}`)
    exam.value = examRes.data
    const sessionRes = await http.post(`/exams/${examId.value}/start`)
    sessionId.value = sessionRes.data.session_id
    expiresAt.value = sessionRes.data.expires_at
    questions.value = sessionRes.data.questions
    draftRevision.value = Number.isInteger(sessionRes.data.revision) ? sessionRes.data.revision : 0
    const serverAnswers = (sessionRes.data.draft_answers || {}) as Record<string, string | string[]>
    const serverMarked = Array.isArray(sessionRes.data.marked_question_ids)
      ? sessionRes.data.marked_question_ids.map((id: unknown) => Number(id)).filter(Number.isInteger)
      : []
    const restored = restoreDraft(draftRevision.value, serverAnswers, serverMarked)
    rebuildNavigatorItems()
    persistLocalDraft()
    if (restored && draftDirty.value) void syncServerDraft()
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
  document.removeEventListener('visibilitychange', onVisibilityChange)
  window.removeEventListener('online', onOnline)
  if (!submitted.value && draftDirty.value) {
    persistLocalDraft()
    void syncServerDraft()
  }
  clearTimer()
  if (draftSyncTimer) {
    clearTimeout(draftSyncTimer)
    draftSyncTimer = null
  }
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
    // A submit must observe the latest server revision first.  Conflicts are
    // surfaced to the user and block submission until explicitly resolved;
    // transient network failures remain recoverable through the submit body.
    const synced = await flushDraftSync()
    const gate = draftSubmitGate({ status: draftSyncStatus.value, dirty: draftDirty.value, flushed: synced })
    if (gate === 'conflict') {
      ElMessage.warning('草稿版本冲突，请先选择保留服务器或本地答案')
      return
    }
    if (gate === 'unsynced') {
      ElMessage.warning('草稿暂未同步，将继续尝试提交当前答案')
    }
    persistLocalDraft()
    const res = await http.post(`/exams/${examId.value}/submit`, {
      answers: cloneAnswers(answers.value),
      question_ids: allQuestionIds.value,
      session_id: sessionId.value,
      expected_revision: draftRevision.value,
    })
    const submission = res.data as { score: number; total: number; details: Detail[] }
    result.value = submission
    const detailByQuestion = new Map<number, Detail>(
      submission.details.map((item) => [item.question_id, item]),
    )
    questions.value = questions.value.map((item) => {
      const submittedDetail = detailByQuestion.get(item.id)
      return submittedDetail
        ? {
            ...item,
            answer: submittedDetail.correct_answer,
            explanation: submittedDetail.explanation,
            explanation_origin: submittedDetail.explanation_origin,
          }
        : item
    })
    submitted.value = true
    navFilter.value = 'all'
    rebuildNavigatorItems()
    clearDraft()
    clearTimer()
  } catch (error: unknown) {
    const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response
    if (response?.status === 401) {
      ElMessage.warning('登录状态已失效，答案已暂存；请重新登录后继续交卷')
      await router.push({ path: '/login', query: { redirect: route.fullPath } })
    } else if (response?.status === 409 && response.data?.detail && typeof response.data.detail === 'object' && (response.data.detail as { code?: unknown }).code === 'SESSION_EXPIRED') {
      clearDraft()
      ElMessage.error('考试已超时，无法继续交卷')
    } else if (response?.status === 409 && response.data?.detail && typeof response.data.detail === 'object' && (response.data.detail as { code?: unknown }).code === 'DRAFT_CONFLICT') {
      const conflict = conflictFromContext((response.data.detail as { context?: unknown }).context)
      if (conflict) {
        draftConflict.value = conflict
        draftSyncStatus.value = 'conflict'
        draftDirty.value = true
        persistLocalDraft()
      }
      ElMessage.warning('草稿版本冲突，请先选择保留服务器或本地答案')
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
    await ElMessageBox.confirm(
      `确定提交答案吗？未答 ${unansweredCount.value} 题，待查 ${markedCount.value} 题。`,
      '提交确认',
    )
  } catch { return }
  await doSubmit()
}
</script>

<style scoped>
.exam-layout { max-width: 1400px; margin: 0 auto; padding: 0 16px; display: flex; flex-direction: column; gap: 12px; }
.top-bar { border-radius: var(--el-border-radius-base); }
.top-bar-inner { display: flex; align-items: center; gap: 20px; }
.exam-title { font-size: 16px; font-weight: 600; flex: 1; }
.visibility-tag { flex-shrink: 0; }
.exam-timer { font-size: 18px; font-weight: bold; color: var(--el-color-primary); font-variant-numeric: tabular-nums; white-space: nowrap; }
.exam-timer.warning { color: var(--el-color-warning); animation: pulse 2.2s ease-in-out infinite; }
.exam-timer.danger { color: var(--el-color-danger); animation: danger-pulse 1.1s ease-in-out infinite; text-shadow: 0 0 8px var(--el-color-danger-light-5); }
.exam-score { font-size: 18px; font-weight: bold; color: var(--el-color-success); }
.exam-progress { color: var(--el-text-color-secondary); font-size: 13px; font-variant-numeric: tabular-nums; }
.exam-progress-compact { display: none; }
.draft-conflict-alert { width: 100%; flex: 1 0 100%; }
.draft-conflict-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.75; } }
@keyframes danger-pulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.6; transform: scale(1.04); } }
@media (prefers-reduced-motion: reduce) {
  .exam-timer.warning, .exam-timer.danger { animation: none; }
}
.loading-wrap { padding: 40px 0; }
.exam-body { display: flex; gap: 16px; align-items: flex-start; flex-wrap: wrap; }
.nav-panel { width: clamp(220px, 28vw, 420px); flex-shrink: 0; max-height: calc(100vh - 160px); overflow-y: auto; position: sticky; top: 12px; }
.nav-tools { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin: -4px 0 10px; flex-wrap: wrap; }
.q-num { font-weight: 700; font-size: 14px; }
.legend { display: flex; gap: 12px; font-size: 12px; color: var(--el-text-color-secondary); }
.dot { display: inline-block; width: 10px; height: 10px; border-radius: var(--el-border-radius-small); margin-right: 4px; vertical-align: middle; }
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
.option-item :deep(.el-radio), .option-item :deep(.el-checkbox) { white-space: normal; height: auto; align-items: flex-start; }
.option-item :deep(.el-radio__label), .option-item :deep(.el-checkbox__label) { white-space: normal; word-break: break-word; }
.option-item.correct-option { background: var(--el-color-success-light-9); border-color: var(--el-color-success); }
.option-item.wrong-option { background: var(--el-color-danger-light-9); border-color: var(--el-color-danger); }
.nav-buttons { display: flex; justify-content: space-between; margin-top: 24px; }
.answer-review { margin-top: 12px; padding: 10px 12px; border-radius: 6px; background: var(--el-fill-color-light); color: var(--el-text-color-regular); line-height: 1.7; }
.explanation-box { margin-top: 16px; padding: 12px 16px; background: var(--el-color-warning-light-9); border-left: 4px solid var(--el-color-warning); border-radius: var(--el-border-radius-base); }
.explanation-title { font-weight: 600; font-size: 14px; color: var(--el-color-warning); margin-bottom: 6px; }
.explanation-content { margin-top: 6px; }
.supplement-wrapper { margin-top: 8px; }
@media (max-width: 767px) {
  .top-bar-inner { flex-wrap: wrap; gap: 8px 12px; }
  .exam-title { flex: 1 1 100%; font-size: var(--el-font-size-medium); line-height: 1.4; }
  .exam-timer, .exam-score { order: 1; }
  .exam-progress { order: 2; flex: 1 1 auto; }
  .top-bar-action { order: 3; }
  .top-bar-inner::after { content: ''; order: 9; flex: 0 0 100%; height: 0; }
  .visibility-tag { order: 10; }
  .draft-sync-tag { order: 11; }
  .exam-progress-full { display: none; }
  .exam-progress-compact { display: inline; }
  .exam-body { flex-direction: column; }
  .nav-panel { width: 100%; max-height: none; position: static; }
  .question-panel { width: 100%; box-sizing: border-box; }
}
</style>
