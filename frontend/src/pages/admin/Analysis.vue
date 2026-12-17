<template>
  <div class="analysis-page">
    <div class="page-header">
      <h1>学情分析</h1>
      <el-select v-model="bankFilter" clearable placeholder="选择题库" style="width:240px" @change="fetchData">
        <el-option v-for="b in banks" :key="b.id" :label="b.name" :value="b.id" />
      </el-select>
    </div>

    <template v-if="bankFilter">
      <!-- Summary cards -->
      <el-row :gutter="16" style="margin-bottom:20px">
        <el-col :span="5"><el-card shadow="never"><div class="stat-card"><span class="num">{{ dash.exam_attempts }}</span><label>考试次数</label></div></el-card></el-col>
        <el-col :span="5"><el-card shadow="never"><div class="stat-card"><span class="num">{{ dash.practice_items }}</span><label>练习答题数</label></div></el-card></el-col>
        <el-col :span="5"><el-card shadow="never"><div class="stat-card"><span class="num">{{ dash.total_users_active }}</span><label>活跃用户数</label></div></el-card></el-col>
        <el-col :span="5"><el-card shadow="never"><div class="stat-card"><span class="num">{{ dash.total_questions_attempted }}</span><label>答题总数</label></div></el-card></el-col>
        <el-col :span="4"><el-card shadow="never"><div class="stat-card"><span class="num" :class="rateColor(dash.overall_correct_rate)">{{ (dash.overall_correct_rate * 100).toFixed(1) }}%</span><label>整体正确率</label></div></el-card></el-col>
      </el-row>

      <!-- Bank structure analysis -->
      <el-card shadow="never" style="margin-bottom:20px">
        <template #header>
          <span class="card-title"><el-icon :size="16"><PieChart /></el-icon>题库结构分析</span>
        </template>
        <el-row :gutter="24">
          <el-col :span="8">
            <h4 style="margin:0 0 8px">各类题型数目</h4>
            <el-table :data="structTypeRows" border stripe size="small" v-if="structTypeRows.length" empty-text="暂无数据">
              <el-table-column prop="label" label="题型" />
              <el-table-column prop="count" label="题数" width="70" />
              <el-table-column prop="pct" label="占比" width="80" />
            </el-table>
          </el-col>
          <el-col :span="8">
            <h4 style="margin:0 0 8px">单选题选项分布</h4>
            <el-table :data="structSingleRows" border stripe size="small" v-if="structSingleRows.length" empty-text="无单选题">
              <el-table-column prop="option" label="选项" width="60" />
              <el-table-column prop="count" label="题数" width="70" />
              <el-table-column prop="pct" label="占单选" width="80" />
            </el-table>
          </el-col>
          <el-col :span="4">
            <h4 style="margin:0 0 8px">判断题分布</h4>
            <el-table :data="structJudgeRows" border stripe size="small" v-if="structJudgeRows.length" empty-text="无判断题">
              <el-table-column prop="label" label="答案" width="60" />
              <el-table-column prop="count" label="题数" width="70" />
              <el-table-column prop="pct" label="占比" width="80" />
            </el-table>
          </el-col>
          <el-col :span="4">
            <h4 style="margin:0 0 8px">多选题全选</h4>
            <div v-if="struct.multiple_total > 0" class="multi-stat">
              <div class="multi-num">{{ struct.multiple_all_select }} / {{ struct.multiple_total }}</div>
              <div class="multi-pct">{{ struct.multiple_all_select_percentage }}%</div>
            </div>
            <el-empty v-else description="无多选题" :image-size="60" />
          </el-col>
        </el-row>
      </el-card>

      <!-- Type accuracy -->
      <el-card shadow="never" style="margin-bottom:20px">
        <template #header>
          <span class="card-title"><el-icon :size="16"><Histogram /></el-icon>各题型正确率</span>
        </template>
        <div v-if="dash.type_accuracy?.length" class="type-list">
          <div v-for="t in dash.type_accuracy" :key="t.type" class="type-row">
            <span class="type-label">{{ t.label }}</span>
            <span class="type-stat">{{ t.correct }}/{{ t.total }}</span>
            <el-progress
              :percentage="+(t.correct_rate * 100).toFixed(1)"
              :color="rateColor(t.correct_rate)"
              :stroke-width="20"
              style="flex:1; min-width:120px"
            />
          </div>
        </div>
        <el-empty v-else description="暂无数据" />
      </el-card>

      <!-- Worst questions -->
      <el-card shadow="never" style="margin-bottom:20px">
        <template #header>
          <span class="card-title"><el-icon :size="16" color="var(--el-color-danger)"><Warning /></el-icon>难题排行榜（正确率最低）</span>
        </template>
        <el-table :data="dash.worst_questions" border stripe v-loading="loading" empty-text="暂无数据（至少需要 3 次答题记录）">
          <el-table-column label="#" type="index" width="50" />
          <el-table-column prop="content" label="题干" min-width="300" show-overflow-tooltip />
          <el-table-column label="题型" width="80">
            <template #default="{ row }">{{ typeLabel(row.type) }}</template>
          </el-table-column>
          <el-table-column label="正确率" width="120">
            <template #default="{ row }">
              <el-progress :percentage="+(row.correct_rate * 100).toFixed(1)" :color="rateColor(row.correct_rate)" />
            </template>
          </el-table-column>
          <el-table-column prop="total_attempts" label="答题次数" width="90" />
          <el-table-column prop="wrong_count" label="错题次数" width="90" />
          <el-table-column prop="unique_users_wrong" label="错题用户数" width="100" />
          <el-table-column label="操作" width="110" fixed="right">
            <template #default="{ row }">
              <el-button type="primary" link size="small" @click="viewQuestion(row)">查看错题</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-card>

      <!-- High-frequency wrongs -->
      <el-card shadow="never" style="margin-bottom:20px">
        <template #header>
          <span class="card-title"><el-icon :size="16" color="var(--el-color-warning)"><Collection /></el-icon>高频错题（错误次数最多）</span>
        </template>
        <el-table :data="dash.most_wrong_questions" border stripe v-loading="loading" empty-text="暂无数据">
          <el-table-column label="#" type="index" width="50" />
          <el-table-column prop="content" label="题干" min-width="300" show-overflow-tooltip />
          <el-table-column label="题型" width="80">
            <template #default="{ row }">{{ typeLabel(row.type) }}</template>
          </el-table-column>
          <el-table-column prop="wrong_count" label="错误次数" width="100">
            <template #default="{ row }">
              <el-tag :type="row.wrong_count > 20 ? 'danger' : row.wrong_count > 10 ? 'warning' : 'info'">{{ row.wrong_count }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="unique_users_wrong" label="错题用户数" width="100" />
          <el-table-column prop="total_attempts" label="答题次数" width="90" />
          <el-table-column label="正确率" width="120">
            <template #default="{ row }">
              <el-progress :percentage="+(row.correct_rate * 100).toFixed(1)" :color="rateColor(row.correct_rate)" />
            </template>
          </el-table-column>
          <el-table-column label="操作" width="110" fixed="right">
            <template #default="{ row }">
              <el-button type="primary" link size="small" @click="viewQuestion(row)">查看错题</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-card>

      <!-- Generate bank (admin only) -->
      <el-card v-if="store.user?.role === 'admin'" shadow="never" style="margin-bottom:20px">
        <template #header>
          <span class="card-title"><el-icon :size="16"><MagicStick /></el-icon>生成易错题题库</span>
        </template>
        <el-form :model="genForm" inline>
          <el-form-item label="题库名称（留空自动命名）">
            <el-input v-model="genForm.name" placeholder="留空则自动命名为「原题库名+易错题集」" />
          </el-form-item>
          <el-form-item label="来源题库">
            <el-select v-model="genForm.sourceBankId" clearable placeholder="全部题库" style="width:160px">
              <el-option v-for="b in banks" :key="b.id" :label="b.name" :value="b.id" />
            </el-select>
          </el-form-item>
          <el-form-item label="正确率阈值">
            <el-slider v-model="genForm.threshold" :min="0" :max="1" :step="0.05" show-input style="width:200px" />
          </el-form-item>
          <el-form-item label="按题型阈值（可选覆盖）">
            <el-space wrap>
              <span v-for="item in typeThresholdFields" :key="item.type" class="type-threshold">
                <span>{{ item.label }}</span>
                <el-input-number v-model="genForm.thresholds[item.type]" :min="0" :max="1" :step="0.05" size="small" style="width:100px" />
              </span>
            </el-space>
          </el-form-item>
          <el-form-item label="最多题数">
            <el-input-number v-model="genForm.maxQuestions" :min="1" :max="500" />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" @click="generateBank" :loading="generating">生成题库</el-button>
          </el-form-item>
        </el-form>
        <div v-if="genForm.threshold" style="font-size:12px;color:var(--el-text-color-secondary)">
          将选择正确率 ≤ {{ (genForm.threshold * 100).toFixed(0) }}% 的题目（至少 3 次答题记录）
        </div>
      </el-card>
    </template>

    <el-empty v-else description="请先选择题库" />

    <QuestionReviewDialog
      v-model="reviewVisible"
      :question="reviewQuestion"
      :stats="reviewStats"
      :loading="reviewLoading"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted, onUnmounted } from 'vue'
import { Collection, Histogram, MagicStick, PieChart, Warning } from '@element-plus/icons-vue'
import { useUserStore } from '../../store/user'
import http from '../../services/http'
import type { AnalysisDashboard, AnalysisQuestion, Question, QuestionBank } from '../../types'
import { ElMessage } from 'element-plus'
import QuestionReviewDialog from '../../components/QuestionReviewDialog.vue'
import { preferredBankId } from '../../utils/banks'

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

const store = useUserStore()
const loading = ref(false)
let fetchController: AbortController | null = null
let reviewController: AbortController | null = null
const lifecycleController = new AbortController()
let fetchTimer: ReturnType<typeof setTimeout> | null = null
let inFlightKey: string | null = null
let inFlightPromise: Promise<void> | null = null
const generating = ref(false)
const reviewVisible = ref(false)
const reviewLoading = ref(false)
const reviewQuestion = ref<Question | null>(null)
const reviewStats = ref<AnalysisQuestion | null>(null)
const banks = ref<QuestionBank[]>([])
const bankFilter = ref<number | null>(null)
const dash = ref<AnalysisDashboard>({
  exam_attempts: 0,
  practice_items: 0,
  total_users_active: 0,
  total_questions_attempted: 0,
  overall_correct_rate: 0,
  type_accuracy: [],
  worst_questions: [],
  most_wrong_questions: [],
})

const genForm = reactive({
  name: '',
  sourceBankId: null as number | null,
  threshold: 0.4,
  thresholds: { single: 0.4, multiple: 0.4, judge: 0.4, fill: 0.4, essay: 0.4 } as Record<string, number>,
  maxQuestions: 50,
})
const typeThresholdFields = [
  { type: 'single', label: '单选' },
  { type: 'multiple', label: '多选' },
  { type: 'judge', label: '判断' },
  { type: 'fill', label: '填空' },
  { type: 'essay', label: '简答' },
]

interface BankSummary {
  type_counts: Record<string, number>
  type_percentages: Record<string, number>
  single_option_counts: Record<string, number>
  single_option_percentages: Record<string, number>
  judge_counts: Record<string, number>
  judge_percentages: Record<string, number>
  multiple_total: number
  multiple_all_select: number
  multiple_all_select_percentage: number
}

const struct = ref<BankSummary>({
  type_counts: {},
  type_percentages: {},
  single_option_counts: {},
  single_option_percentages: {},
  judge_counts: {},
  judge_percentages: {},
  multiple_total: 0,
  multiple_all_select: 0,
  multiple_all_select_percentage: 0,
})

const typeOrder: Record<string, string> = {
  single: '单选题', multiple: '多选题', judge: '判断题', fill: '填空题', essay: '简答题',
}

const structTypeRows = computed(() =>
  Object.entries(struct.value.type_counts)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([t, c]) => ({ label: typeOrder[t] || t, count: c, pct: struct.value.type_percentages[t] + '%' }))
)

const structSingleRows = computed(() => {
  if (!struct.value.type_counts.single) return []
  return ['A', 'B', 'C', 'D']
    .filter((k) => struct.value.single_option_counts[k] !== undefined)
    .map((k) => ({ option: k, count: struct.value.single_option_counts[k], pct: struct.value.single_option_percentages[k] + '%' }))
})

const structJudgeRows = computed(() => {
  if (!struct.value.type_counts.judge) return []
  return ['正确', '错误']
    .filter((k) => struct.value.judge_counts[k] !== undefined)
    .map((k) => ({ label: k, count: struct.value.judge_counts[k], pct: struct.value.judge_percentages[k] + '%' }))
})

function rateColor(rate: number): string {
  return rate >= 0.6 ? 'var(--el-color-success)' : rate >= 0.3 ? 'var(--el-color-warning)' : 'var(--el-color-danger)'
}

async function viewQuestion(row: AnalysisQuestion) {
  reviewStats.value = row
  reviewQuestion.value = null
  reviewVisible.value = true
  reviewLoading.value = true
  reviewController?.abort()
  const controller = new AbortController()
  reviewController = controller
  try {
    const res = await http.get<Question>(`/questions/${row.question_id}`, { signal: reviewController.signal })
    reviewQuestion.value = res.data
  } catch (error) {
    if (!controller.signal.aborted) throw error
  } finally {
    if (!controller.signal.aborted) reviewLoading.value = false
  }
}

function scheduleFetch() {
  if (fetchTimer) clearTimeout(fetchTimer)
  fetchTimer = setTimeout(() => { void runFetchData() }, 300)
}

function fetchData() {
  scheduleFetch()
}

async function runFetchData() {
  const key = String(bankFilter.value ?? '')
  if (inFlightPromise && inFlightKey === key) return inFlightPromise
  fetchController?.abort()
  const controller = new AbortController()
  fetchController = controller
  inFlightKey = key
  loading.value = true
  const promise = (async () => {
    const params = { bank_id: bankFilter.value ?? undefined }
    const [dashRes, structRes] = await Promise.all([
      http.get('/analysis/dashboard', { params, signal: controller.signal }),
      http.get('/analysis/bank-summary', { params, signal: controller.signal }),
    ])
    if (controller.signal.aborted) return
    dash.value = dashRes.data
    struct.value = structRes.data
  })()
  inFlightPromise = promise
  try {
    await promise
  } catch (error) {
    if (!controller.signal.aborted) throw error
  } finally {
    if (inFlightPromise === promise) {
      inFlightPromise = null
      inFlightKey = null
    }
    if (!controller.signal.aborted) loading.value = false
  }
}

async function generateBank() {
  generating.value = true
  try {
    await http.post('/analysis/generate-bank', null, {
      params: {
        name: genForm.name || undefined,
        source_bank_id: genForm.sourceBankId || undefined,
        threshold: genForm.threshold,
        thresholds: JSON.stringify(genForm.thresholds),
        max_questions: genForm.maxQuestions,
      },
    })
    ElMessage.success('易错题题库已生成')
  } catch {
    // 错误由 http.ts 拦截器统一显示
  } finally {
    generating.value = false
  }
}

onMounted(async () => {
  try {
    const bankRes = await http.get<QuestionBank[]>('/banks', { signal: lifecycleController.signal })
    if (lifecycleController.signal.aborted) return
    banks.value = bankRes.data
    const defaultBankId = preferredBankId(banks.value)
    bankFilter.value = defaultBankId
    genForm.sourceBankId = defaultBankId
    await runFetchData()
  } catch (error) {
    if (!lifecycleController.signal.aborted) throw error
  }
})

onUnmounted(() => {
  if (fetchTimer) clearTimeout(fetchTimer)
  fetchController?.abort()
  reviewController?.abort()
  lifecycleController.abort()
})
</script>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h1 { font-size: 20px; margin: 0; }
.card-title { display: inline-flex; align-items: center; gap: 6px; }
.stat-card { text-align: center; padding: 8px 0; }
.analysis-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.stat-card .num { font-size: 28px; font-weight: bold; display: block; }
.stat-card label { font-size: 13px; color: var(--el-text-color-secondary); margin-top: 4px; display: block; }
.type-list { display: flex; flex-direction: column; gap: 14px; }
.type-row { display: flex; align-items: center; gap: 12px; }
.type-label { width: 70px; font-weight: 600; font-size: 14px; flex-shrink: 0; }
.type-stat { width: 80px; font-size: 13px; color: var(--el-text-color-secondary); text-align: right; flex-shrink: 0; }
.multi-stat { text-align: center; padding-top: 16px; }
.multi-num { font-size: 28px; font-weight: bold; color: var(--el-color-primary); }
.multi-pct { font-size: 14px; color: var(--el-text-color-secondary); margin-top: 4px; }
</style>
