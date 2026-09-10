<template>
  <div class="exam-list-page">
    <div class="page-header">
      <h1>组卷列表</h1>
      <div class="header-actions">
        <el-button v-if="isAdmin" type="warning" @click="openCreate(true)">创建官方试卷</el-button>
        <el-button type="primary" @click="openCreate(false)">创建个人试卷</el-button>
      </div>
    </div>

    <el-divider content-position="left">官方试卷</el-divider>
    <el-table :data="officialExams" border stripe style="margin-bottom:24px">
      <el-table-column prop="id" label="编号" width="60" />
      <el-table-column prop="name" label="名称" min-width="160" />
      <el-table-column label="题库" width="120">
        <template #default="{ row }">{{ bankName(row.bank_id) }}</template>
      </el-table-column>
      <el-table-column label="组卷配置" width="100">
        <template #default="{ row }">
          <el-button size="small" @click="showDetail(row)">查看详情</el-button>
        </template>
      </el-table-column>
      <el-table-column label="创建时间">
        <template #default="{ row }">{{ formatTime(row.create_time) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="320">
        <template #default="{ row }">
          <el-button @click="$router.push(`/exams/${row.id}`)" type="primary" size="small">开始练习</el-button>
          <el-button v-if="isAdmin" type="success" size="small" @click="showRankings(row)">成绩</el-button>
          <el-button v-if="canEditExam(row) && row.sections?.length" @click="openEdit(row)" size="small" type="success">编辑组卷</el-button>
          <el-button v-if="isAdmin" @click="openRename(row)" size="small" type="warning">重命名</el-button>
          <el-button v-if="isAdmin" @click="handleDelete(row)" size="small" type="danger">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <template v-if="sharedExams.length">
      <el-divider content-position="left">共享试卷</el-divider>
      <el-table :data="sharedExams" border stripe style="margin-bottom:24px">
        <el-table-column prop="id" label="编号" width="60" />
        <el-table-column prop="name" label="名称" min-width="160" />
        <el-table-column label="题库" width="120">
          <template #default="{ row }">{{ bankName(row.bank_id) }}</template>
        </el-table-column>
        <el-table-column label="组卷配置" width="100">
          <template #default="{ row }">
            <el-button size="small" @click="showDetail(row)">查看详情</el-button>
          </template>
        </el-table-column>
        <el-table-column label="创建者" width="100">
          <template #default="{ row }">{{ row.creator_name || '-' }}</template>
        </el-table-column>
      <el-table-column label="创建时间">
        <template #default="{ row }">{{ formatTime(row.create_time) }}</template>
      </el-table-column>
        <el-table-column label="操作" width="260">
          <template #default="{ row }">
            <el-button @click="$router.push(`/exams/${row.id}`)" type="primary" size="small">开始练习</el-button>
            <el-button v-if="canEditExam(row) && row.sections?.length" @click="openEdit(row)" size="small" type="success">编辑组卷</el-button>
            <el-button v-if="isAdmin" @click="openRename(row)" size="small" type="warning">重命名</el-button>
            <el-button v-if="isAdmin" @click="handleDelete(row)" size="small" type="danger">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </template>

    <el-divider content-position="left">我的组卷</el-divider>
    <el-table :data="personalExams" border stripe>
      <el-table-column prop="id" label="编号" width="60" />
      <el-table-column prop="name" label="名称" min-width="160" />
      <el-table-column label="题库" width="120">
        <template #default="{ row }">{{ bankName(row.bank_id) }}</template>
      </el-table-column>
      <el-table-column label="组卷配置" width="100">
        <template #default="{ row }">
          <el-button size="small" @click="showDetail(row)">查看详情</el-button>
        </template>
      </el-table-column>
      <el-table-column label="可见性" width="180">
        <template #default="{ row }">
          <el-tag :type="visibilityTagType(row.visibility)" size="small" effect="plain">
            {{ visibilityLabel(row.visibility) }}
          </el-tag>
          <el-button v-if="isAdmin && row.visibility !== 'official'" @click="changeVisibility(row, 'official')" size="small" type="warning" style="margin-left:4px">设为官方</el-button>
        </template>
      </el-table-column>
      <el-table-column label="创建时间">
        <template #default="{ row }">{{ formatTime(row.create_time) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="360">
        <template #default="{ row }">
          <el-button @click="$router.push(`/exams/${row.id}`)" type="primary" size="small">开始练习</el-button>
          <el-button v-if="row.visibility === 'private'" @click="changeVisibility(row, 'shared')" size="small" type="success">分享</el-button>
          <el-button v-if="row.visibility === 'shared'" @click="changeVisibility(row, 'private')" size="small" type="info">取消分享</el-button>
          <el-button v-if="canEditExam(row) && row.sections?.length" @click="openEdit(row)" size="small" type="success">编辑组卷</el-button>
          <el-button @click="openRename(row)" size="small" type="warning">重命名</el-button>
          <el-button @click="handleDelete(row)" size="small" type="danger">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-empty v-if="!officialExams.length && !personalExams.length && !sharedExams.length" description="暂无组卷" />

    <el-dialog v-model="showCreate" :title="examDialogTitle" width="520px">
      <el-form :model="form" label-width="100px">
        <el-form-item label="所属题库">
          <el-select v-model="form.bank_id" placeholder="请选择题库" style="width:300px" :disabled="Boolean(editingExam)">
            <el-option v-for="b in banks" :key="b.id" :label="b.name" :value="b.id" />
          </el-select>
          <div v-if="editingExam" class="form-hint">编辑时不允许更换题库，避免改变历史试卷含义。</div>
        </el-form-item>
        <el-form-item label="试卷名称">
          <el-input v-model="form.name" placeholder="输入试卷名称" />
        </el-form-item>
        <el-form-item label="考试时长（分）">
          <el-input-number v-model="form.durationMinutes" :min="1" :max="180" />
        </el-form-item>
        <el-form-item label="组卷方式">
          <el-radio-group v-model="form.mode">
            <el-radio-button value="manual">手动设置题数</el-radio-button>
            <el-radio-button value="auto">自动组卷</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="打乱选项顺序">
          <el-checkbox v-model="form.shuffleOptions">答题时随机打乱单选题/多选题的选项顺序</el-checkbox>
        </el-form-item>

        <el-divider content-position="left">{{ form.mode === 'auto' ? '自动组卷配置' : '题型配置' }}</el-divider>
        <el-alert
          v-if="form.mode === 'auto'"
          title="勾选题型并设置每题分值，系统会根据题库库存自动计算题数，确保试卷总分为100分。"
          type="info"
          :closable="false"
          show-icon
          style="margin-bottom:14px"
        />

        <div v-for="sec in form.sections" :key="sec.type" class="section-row">
          <span class="section-label">
            <el-checkbox v-if="form.mode === 'auto'" v-model="sec.enabled">{{ typeLabel(sec.type) }}</el-checkbox>
            <template v-else>{{ typeLabel(sec.type) }}</template>
            <span class="bank-hint">（题库 {{ bankStats[sec.type] ?? '-' }} 题）</span>
          </span>
          <span v-if="form.mode === 'manual'" class="section-fields">
            <el-input-number
              v-model="sec.count"
              :min="0"
              :max="999"
              size="small"
              style="width:100px"
              :class="{ 'over-limit-input': bankStats[sec.type] !== undefined && sec.count > bankStats[sec.type] }"
            />
            <span class="sep">题 × </span>
            <el-input-number v-model="sec.score" :min="1" :max="999" size="small" style="width:100px" />
            <span class="sep">分/题 = {{ sec.count * sec.score }}分</span>
            <span v-if="bankStats[sec.type] !== undefined && sec.count > bankStats[sec.type]" class="over-limit-warning">
              超限，题库仅 {{ bankStats[sec.type] }} 题
            </span>
          </span>
          <span v-else class="section-fields">
            <span class="sep">每题</span>
            <el-input-number v-model="sec.score" :disabled="!sec.enabled" :min="1" :max="100" size="small" style="width:100px" />
            <span class="sep">分，题数由系统计算</span>
          </span>
        </div>

        <el-divider />
        <div class="total-row">
          <strong v-if="form.mode === 'auto'">目标总分：100 分</strong>
          <template v-else>
            <strong>总分：{{ totalScore }} 分</strong>
            <span v-if="totalScore !== 100" class="total-warning">（必须等于100分）</span>
          </template>
        </div>
      </el-form>

      <template #footer>
        <el-button @click="showCreate = false">取消</el-button>
        <el-button type="primary" @click="saveExam" :disabled="!canCreate" :loading="creating">{{ editingExam ? '保存配置' : '创建' }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showDetailVisible" title="组卷详情" width="480px">
      <template v-if="detailExam">
        <div class="detail-info">
          <span class="detail-label">试卷名称</span>
          <span class="detail-value">{{ detailExam.name }}</span>
        </div>
        <div class="detail-info">
          <span class="detail-label">所属题库</span>
          <span class="detail-value">{{ bankName(detailExam.bank_id) }}</span>
        </div>
        <div class="detail-info">
          <span class="detail-label">考试时长</span>
          <span class="detail-value">{{ detailExam.duration_minutes || 30 }} 分钟</span>
        </div>
        <div class="detail-info">
          <span class="detail-label">组卷方式</span>
          <span class="detail-value">{{ detailExam.auto_compose ? '自动组卷（创建时按库存计算题数）' : '手动组卷' }}</span>
        </div>
        <el-divider />
        <div v-for="s in detailExam.sections" :key="s.id" class="detail-section-row">
          <span class="detail-section-type">{{ typeLabel(s.question_type) }}</span>
          <span class="detail-section-formula">{{ s.question_count }} 题 × {{ s.score_per_question }} 分/题</span>
          <span class="detail-section-total">= {{ s.question_count * s.score_per_question }} 分</span>
        </div>
        <div v-if="!detailExam.sections?.length" class="detail-section-row" style="justify-content:center;color:var(--el-text-color-secondary)">
          固定题库（无题型配置）
        </div>
        <el-divider />
        <div class="detail-total">
          <span>总分：{{ detailTotal }} 分</span>
          <span>{{ detailExam.duration_minutes || 30 }} 分钟</span>
        </div>
      </template>
    </el-dialog>

    <el-dialog v-model="showRename" title="重命名试卷" width="400px">
      <el-form @submit.prevent="doRename">
        <el-form-item label="试卷名称">
          <el-input v-model="renameForm.name" autofocus @keyup.enter="doRename" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showRename = false">取消</el-button>
        <el-button type="primary" @click="doRename" :loading="renaming">确认</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showRankingsVisible" :title="`成绩情况 - ${rankingsExam?.name || ''}`" width="600px">
      <template v-if="rankingsExam">
        <div v-if="rankings.length > 0" class="rankings-summary">
          参与人数 <strong>{{ rankings.length }}</strong> 人 · 平均分 <strong>{{ rankingsAvgScore }}</strong> 分
        </div>
        <el-table :data="rankings" border stripe v-loading="rankingsLoading" style="width:100%">
          <el-table-column prop="rank" label="排名" width="70" />
          <el-table-column prop="username" label="用户名" />
          <el-table-column prop="score" label="分数" width="90" />
          <el-table-column label="提交时间">
            <template #default="{ row }">{{ formatTime(row.time) }}</template>
          </el-table-column>
        </el-table>
        <el-empty v-if="!rankingsLoading && rankings.length === 0" description="暂无成绩记录" />
      </template>
      <template #footer>
        <template v-if="rankingsExam">
          <el-button type="warning" @click="exportResults(rankingsExam.id)">导出成绩</el-button>
        </template>
        <el-button @click="showRankingsVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue'
import http from '../services/http'
import { useUserStore } from '../store/user'
import type { Exam, QuestionBank } from '../types'
import { ElMessage, ElMessageBox } from 'element-plus'
import { preferredBankId } from '../utils/banks'
import { formatBeijingDateTime } from '../utils/time'

const userStore = useUserStore()
const isAdmin = computed(() => userStore.user?.role === 'admin')

const exams = ref<Exam[]>([])
const banks = ref<QuestionBank[]>([])
const showCreate = ref(false)
const creating = ref(false)
const createMode = ref<'official' | 'personal'>('personal')
const editingExam = ref<Exam | null>(null)

const typeLabels: Record<string, string> = {
  single: '单选题', multiple: '多选题', judge: '判断题', fill: '填空题', essay: '简答题',
}

const visibilityLabels: Record<string, string> = {
  official: '官方', shared: '共享', private: '私有',
}

const visibilityTagTypes: Record<string, string> = {
  official: 'warning', shared: 'success', private: 'info',
}

const types = ['single', 'multiple', 'judge', 'fill', 'essay']

interface SectionDraft {
  type: string
  enabled: boolean
  count: number
  score: number
}

// --- Feature A: Bank stats for question count protection ---
const bankStats = ref<Record<string, number>>({})
const statsLoading = ref(false)

async function loadBankStats(bankId: number) {
  statsLoading.value = true
  bankStats.value = {}
  try {
    const results = await Promise.all(
      types.map(async (t) => {
        try {
          const res = await http.get('/questions', { params: { bank_id: bankId, types: t, limit: 1 } })
          const total = parseInt(res.headers['x-total-count'] as string, 10)
          if (!isNaN(total)) return { type: t, total }
        } catch {
          // silent — http interceptor already shows error
        }
        return null
      }),
    )
    const stats: Record<string, number> = {}
    for (const r of results) {
      if (r) stats[r.type] = r.total
    }
    bankStats.value = stats
  } finally {
    statsLoading.value = false
  }
}

// --- Feature B: Rankings dialog ---
interface RankingsItem {
  rank: number
  user_id: number
  username: string
  score: number
  time: string
}

const showRankingsVisible = ref(false)
const rankingsExam = ref<Exam | null>(null)
const rankings = ref<RankingsItem[]>([])
const rankingsLoading = ref(false)

const rankingsAvgScore = computed(() => {
  if (rankings.value.length === 0) return '0.0'
  const sum = rankings.value.reduce((acc, r) => acc + r.score, 0)
  return (sum / rankings.value.length).toFixed(1)
})

async function showRankings(exam: Exam) {
  rankingsExam.value = exam
  showRankingsVisible.value = true
  rankingsLoading.value = true
  rankings.value = []
  try {
    const res = await http.get(`/exams/${exam.id}/rankings`)
    rankings.value = res.data as RankingsItem[]
  } catch {
    // http interceptor handles error display
  } finally {
    rankingsLoading.value = false
  }
}

const officialExams = computed(() => exams.value.filter((e) => e.visibility === 'official'))
const sharedExams = computed(() => exams.value.filter((e) => e.visibility === 'shared' && e.creator_id !== userStore.user?.id))
const personalExams = computed(() => exams.value.filter((e) => e.creator_id === userStore.user?.id))

const canEditExam = (exam: Exam): boolean => isAdmin.value || exam.creator_id === userStore.user?.id

const examDialogTitle = computed(() => {
  if (editingExam.value) return `编辑组卷配置 - ${editingExam.value.name}`
  return createMode.value === 'official' ? '创建官方试卷' : '创建个人试卷'
})

const form = ref({
  name: '',
  durationMinutes: 30,
  shuffleOptions: false,
  bank_id: null as number | null,
  mode: 'manual' as 'manual' | 'auto',
  sections: types.map((t): SectionDraft => ({ type: t, enabled: false, count: 0, score: 2 })),
})

const totalScore = computed(() => form.value.sections.reduce((s, sec) => s + sec.count * sec.score, 0))

const canCreate = computed(() => {
  if (!form.value.bank_id) return false
  if (!form.value.name.trim()) return false
  if (form.value.mode === 'auto') {
    return !statsLoading.value && form.value.sections.some((s) => s.enabled)
  }
  if (totalScore.value !== 100) return false
  // Block if any section exceeds available bank questions
  for (const sec of form.value.sections) {
    const available = bankStats.value[sec.type]
    if (available !== undefined && sec.count > available) return false
  }
  return form.value.sections.some((s) => s.count > 0)
})

// Load bank stats when bank_id changes
watch(() => form.value.bank_id, (newBankId) => {
  if (newBankId) {
    loadBankStats(newBankId)
  } else {
    bankStats.value = {}
  }
})

const formatTime = formatBeijingDateTime

function typeLabel(t: string): string {
  return typeLabels[t] || t
}

function visibilityLabel(v: string): string {
  return visibilityLabels[v] || v
}

function visibilityTagType(v: string): string {
  return visibilityTagTypes[v] || 'info'
}

function bankName(id: number | null): string {
  if (!id) return '-'
  return banks.value.find((b) => b.id === id)?.name || '-'
}

function openCreate(official: boolean) {
  editingExam.value = null
  createMode.value = official ? 'official' : 'personal'
  form.value.name = ''
  form.value.durationMinutes = 30
  form.value.shuffleOptions = false
  form.value.bank_id = preferredBankId(banks.value)
  form.value.mode = 'manual'
  form.value.sections = types.map((t): SectionDraft => ({ type: t, enabled: false, count: 0, score: 2 }))
  showCreate.value = true
  // Load bank stats for the default bank
  if (form.value.bank_id) {
    loadBankStats(form.value.bank_id)
  }
}

function openEdit(exam: Exam) {
  if (!canEditExam(exam) || !exam.sections?.length) return
  editingExam.value = exam
  form.value.name = exam.name
  form.value.durationMinutes = exam.duration_minutes || 30
  form.value.shuffleOptions = exam.shuffle_options
  form.value.bank_id = exam.bank_id
  form.value.mode = exam.auto_compose ? 'auto' : 'manual'
  const sectionMap = new Map(exam.sections.map((section) => [section.question_type, section]))
  form.value.sections = types.map((type): SectionDraft => {
    const section = sectionMap.get(type)
    return {
      type,
      enabled: Boolean(section),
      count: section?.question_count ?? 0,
      score: section?.score_per_question ?? 2,
    }
  })
  showCreate.value = true
  if (form.value.bank_id) void loadBankStats(form.value.bank_id)
}

async function changeVisibility(exam: Exam, target: string) {
  try {
    await http.patch(`/exams/${exam.id}/visibility`, { visibility: target })
    ElMessage.success(`可见性已更新为「${visibilityLabel(target)}」`)
    const res = await http.get('/exams')
    exams.value = res.data
  } catch {
    // http.ts already shows error
  }
}

onMounted(async () => {
  const [examRes, bankRes] = await Promise.all([
    http.get('/exams'),
    http.get('/banks'),
  ])
  exams.value = examRes.data
  banks.value = bankRes.data
})

async function exportResults(examId: number) {
  const res = await http.get(`/exams/${examId}/export`, { responseType: 'blob' })
  const url = URL.createObjectURL(new Blob([res.data]))
  const a = document.createElement('a')
  a.href = url
  a.download = `exam_${examId}_results.csv`
  a.click()
  URL.revokeObjectURL(url)
}

async function saveExam() {
  creating.value = true
  try {
    const activeSections = form.value.sections.filter((s) => form.value.mode === 'auto' ? s.enabled : s.count > 0)
    const sections = activeSections.map((s) => form.value.mode === 'auto'
      ? { question_type: s.type, score_per_question: s.score }
      : { question_type: s.type, question_count: s.count, score_per_question: s.score })

    const payload = {
      name: form.value.name,
      duration_minutes: form.value.durationMinutes,
      sections,
      auto_compose: form.value.mode === 'auto',
      shuffle_options: form.value.shuffleOptions,
    }
    if (editingExam.value) {
      await http.put(`/exams/${editingExam.value.id}`, payload)
      ElMessage.success('组卷配置已更新')
    } else {
      await http.post('/exams', {
        ...payload,
        bank_id: form.value.bank_id,
        visibility: createMode.value === 'official' ? 'official' : 'private',
      })
      ElMessage.success(createMode.value === 'official' ? '官方试卷创建成功' : '个人试卷创建成功')
    }
    showCreate.value = false
    editingExam.value = null
    const res = await http.get('/exams')
    exams.value = res.data
  } finally {
    creating.value = false
  }
}

const showDetailVisible = ref(false)
const detailExam = ref<Exam | null>(null)

const detailTotal = computed(() => {
  if (!detailExam.value?.sections) return 0
  return detailExam.value.sections.reduce((s, sec) => s + sec.question_count * sec.score_per_question, 0)
})

function showDetail(exam: Exam) {
  detailExam.value = exam
  showDetailVisible.value = true
}

const showRename = ref(false)
const renaming = ref(false)
const renameForm = ref({ id: 0, name: '' })

function openRename(exam: Exam) {
  renameForm.value = { id: exam.id, name: exam.name }
  showRename.value = true
}

async function doRename() {
  if (!renameForm.value.name.trim()) return
  renaming.value = true
  try {
    await http.put(`/exams/${renameForm.value.id}`, { name: renameForm.value.name.trim() })
    ElMessage.success('重命名成功')
    showRename.value = false
    const res = await http.get('/exams')
    exams.value = res.data
  } finally {
    renaming.value = false
  }
}

async function handleDelete(exam: Exam) {
  try {
    await ElMessageBox.confirm(`确定删除试卷「${exam.name}」吗？关联的答题记录也将一并删除。`, '提示')
  } catch { return }
  await http.delete(`/exams/${exam.id}`)
  exams.value = exams.value.filter((e) => e.id !== exam.id)
  ElMessage.success('已删除')
}
</script>

<style scoped>
.exam-list-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.header-actions { display: flex; gap: 8px; }
.section-tag { display: inline-block; margin-right: 8px; font-size: 12px; color: var(--el-text-color-regular); }
.section-row { display: flex; align-items: center; margin-bottom: 12px; }
.section-label { width: 80px; font-weight: 500; flex-shrink: 0; }
.section-label :deep(.el-checkbox) { margin-right: 0; }
.section-fields { display: flex; align-items: center; gap: 4px; }
.sep { margin: 0 4px; color: var(--el-text-color-secondary); font-size: 13px; }
.total-row { text-align: right; font-size: 15px; }
.total-warning { color: var(--el-color-warning); font-size: 13px; }
.detail-info { display: flex; gap: 16px; margin-bottom: 8px; font-size: 14px; }
.detail-label { color: var(--el-text-color-secondary); min-width: 80px; flex-shrink: 0; }
.detail-value { font-weight: 500; color: var(--el-text-color-primary); }
.detail-section-row { display: flex; align-items: center; gap: 12px; padding: 6px 0; font-size: 14px; }
.detail-section-type { width: 80px; font-weight: 600; color: var(--el-color-primary); flex-shrink: 0; }
.detail-section-formula { color: var(--el-text-color-regular); }
.detail-section-total { margin-left: auto; font-weight: 600; color: var(--el-text-color-primary); }
.detail-total { display: flex; justify-content: space-between; font-size: 16px; font-weight: 700; color: var(--el-color-primary); }
.form-hint { margin-top: 4px; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.5; }
.bank-hint { font-size: 12px; color: var(--el-text-color-secondary); font-weight: 400; margin-left: 4px; }
.over-limit-input :deep(.el-input__wrapper) { box-shadow: 0 0 0 1px var(--el-color-danger) inset; }
.over-limit-warning { color: var(--el-color-danger); font-size: 12px; margin-left: 8px; white-space: nowrap; }
.rankings-summary { margin-bottom: 16px; font-size: 14px; color: var(--el-text-color-regular); }
</style>
