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
        <el-col :span="5"><el-card><div class="stat-card"><span class="num">{{ dash.exam_attempts }}</span><label>考试次数</label></div></el-card></el-col>
        <el-col :span="5"><el-card><div class="stat-card"><span class="num">{{ dash.practice_questions }}</span><label>练习题数</label></div></el-card></el-col>
        <el-col :span="5"><el-card><div class="stat-card"><span class="num">{{ dash.total_users_active }}</span><label>活跃用户数</label></div></el-card></el-col>
        <el-col :span="5"><el-card><div class="stat-card"><span class="num">{{ dash.total_questions_attempted }}</span><label>被答题数</label></div></el-card></el-col>
        <el-col :span="4"><el-card><div class="stat-card"><span class="num" :class="rateColor(dash.overall_correct_rate)">{{ (dash.overall_correct_rate * 100).toFixed(1) }}%</span><label>整体正确率</label></div></el-card></el-col>
      </el-row>

      <!-- Bank structure analysis -->
      <el-card style="margin-bottom:20px">
        <template #header>📋 题库结构分析</template>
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
      <el-card style="margin-bottom:20px">
        <template #header>📊 各题型正确率</template>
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
      <el-card style="margin-bottom:20px">
        <template #header>🔴 难题排行榜（正确率最低）</template>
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
        </el-table>
      </el-card>

      <!-- High-frequency wrongs -->
      <el-card style="margin-bottom:20px">
        <template #header>🟡 高频错题（错误次数最多）</template>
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
        </el-table>
      </el-card>

      <!-- Generate bank (admin only) -->
      <el-card v-if="store.user?.role === 'admin'" style="margin-bottom:20px">
        <template #header>⚙️ 生成易错题题库</template>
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
          <el-form-item label="最多题数">
            <el-input-number v-model="genForm.maxQuestions" :min="1" :max="500" />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" @click="generateBank" :loading="generating">生成题库</el-button>
          </el-form-item>
        </el-form>
        <div v-if="genForm.threshold" style="font-size:12px;color:#909399">
          将选择正确率 ≤ {{ (genForm.threshold * 100).toFixed(0) }}% 的题目（至少 3 次答题记录）
        </div>
      </el-card>
    </template>

    <el-empty v-else description="请先选择题库" />

    <!-- Bank structure analysis -->
    <el-card style="margin-bottom:20px">
      <template #header>📋 题库结构分析</template>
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
          <el-empty v-else description="无多选题" />
        </el-col>
      </el-row>
    </el-card>

    <!-- Worst questions -->
    <el-card style="margin-bottom:20px">
      <template #header>🔴 难题排行榜（正确率最低）</template>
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
      </el-table>
    </el-card>

    <!-- High-frequency wrongs -->
    <el-card style="margin-bottom:20px">
      <template #header>🟡 高频错题（错误次数最多）</template>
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
      </el-table>
    </el-card>

    <!-- Generate bank (admin only) -->
    <el-card v-if="store.user?.role === 'admin'">
      <template #header>⚙️ 生成易错题题库</template>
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
        <el-form-item label="最多题数">
          <el-input-number v-model="genForm.maxQuestions" :min="1" :max="500" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" @click="generateBank" :loading="generating">生成题库</el-button>
        </el-form-item>
      </el-form>
      <div v-if="genForm.threshold" style="font-size:12px;color:#909399">
        将选择正确率 ≤ {{ (genForm.threshold * 100).toFixed(0) }}% 的题目（至少 3 次答题记录）
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted } from 'vue'
import { useUserStore } from '../../store/user'
import http from '../../services/http'
import type { AnalysisDashboard, QuestionBank } from '../../types'
import { ElMessage } from 'element-plus'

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
const generating = ref(false)
const banks = ref<QuestionBank[]>([])
const bankFilter = ref<number | null>(null)
const dash = ref<AnalysisDashboard>({
  exam_attempts: 0,
  practice_questions: 0,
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
  maxQuestions: 50,
})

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

const structSingleRows = computed(() =>
  ['A', 'B', 'C', 'D']
    .filter((k) => struct.value.single_option_counts[k] !== undefined)
    .map((k) => ({ option: k, count: struct.value.single_option_counts[k], pct: struct.value.single_option_percentages[k] + '%' }))
)

const structJudgeRows = computed(() =>
  ['正确', '错误']
    .filter((k) => struct.value.judge_counts[k] !== undefined)
    .map((k) => ({ label: k, count: struct.value.judge_counts[k], pct: struct.value.judge_percentages[k] + '%' }))
)

function rateColor(rate: number): string {
  return rate >= 0.6 ? '#67c23a' : rate >= 0.3 ? '#e6a23c' : '#f56c6c'
}

async function fetchData() {
  loading.value = true
  try {
    const params = { bank_id: bankFilter.value }
    const [dashRes, bankRes, structRes] = await Promise.all([
      http.get('/analysis/dashboard', { params }),
      http.get('/banks'),
      http.get('/analysis/bank-summary', { params }),
    ])
    dash.value = dashRes.data
    banks.value = bankRes.data
    struct.value = structRes.data
  } finally {
    loading.value = false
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
        max_questions: genForm.maxQuestions,
      },
    })
    ElMessage.success('易错题题库已生成')
  } catch (e: unknown) {
    ElMessage.error('生成失败')
  } finally {
    generating.value = false
  }
}

onMounted(fetchData)
</script>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h1 { font-size: 20px; margin: 0; }
.stat-card { text-align: center; padding: 8px 0; }
.analysis-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.stat-card .num { font-size: 28px; font-weight: bold; display: block; }
.stat-card label { font-size: 13px; color: #909399; margin-top: 4px; display: block; }
.type-list { display: flex; flex-direction: column; gap: 14px; }
.type-row { display: flex; align-items: center; gap: 12px; }
.type-label { width: 70px; font-weight: 600; font-size: 14px; flex-shrink: 0; }
.type-stat { width: 80px; font-size: 13px; color: #909399; text-align: right; flex-shrink: 0; }
.multi-stat { text-align: center; padding-top: 16px; }
.multi-num { font-size: 28px; font-weight: bold; color: #409eff; }
.multi-pct { font-size: 14px; color: #909399; margin-top: 4px; }
</style>