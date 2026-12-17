<template>
  <div class="dashboard-page">
    <h1>个人看板</h1>

    <div class="stat-row">
      <el-card shadow="never">
        <div class="stat-value">{{ data.global.practice_questions }}</div>
        <div class="stat-label">练习题数</div>
      </el-card>
      <el-card shadow="never">
        <div class="stat-value">{{ data.global.total_attempts }}</div>
        <div class="stat-label">考试次数</div>
      </el-card>
      <el-card shadow="never">
        <div class="stat-value">{{ data.global.accuracy }}%</div>
        <div class="stat-label">正确率</div>
      </el-card>
      <el-card shadow="never">
        <div class="stat-value">{{ data.global.wrong_count }}</div>
        <div class="stat-label">错题数</div>
      </el-card>
      <el-card shadow="never">
        <div class="stat-value">{{ data.global.avg_score }}</div>
        <div class="stat-label">平均分</div>
      </el-card>
      <el-card shadow="never">
        <div class="stat-value">{{ data.global.highest_score }}</div>
        <div class="stat-label">最高分</div>
      </el-card>
    </div>

    <div class="bank-select-row">
      <span class="filter-label">按题库查看：</span>
      <el-select v-model="selectedBankId" placeholder="选择题库" clearable style="width: 220px" @change="onBankChange">
        <el-option v-for="bank in data.banks" :key="bank.bank_id" :label="bank.bank_name" :value="bank.bank_id" />
      </el-select>
    </div>

    <template v-if="currentBank">
      <div class="stat-row">
        <el-card shadow="never">
          <div class="stat-value">{{ currentBank.practice_questions }}</div>
          <div class="stat-label">练习题数</div>
        </el-card>
        <el-card shadow="never">
          <div class="stat-value">{{ currentBank.total_attempts }}</div>
          <div class="stat-label">考试次数</div>
        </el-card>
        <el-card shadow="never">
          <div class="stat-value">{{ currentBank.accuracy }}%</div>
          <div class="stat-label">正确率</div>
        </el-card>
        <el-card shadow="never">
          <div class="stat-value">{{ currentBank.wrong_count }}</div>
          <div class="stat-label">错题数</div>
        </el-card>
        <el-card shadow="never">
          <div class="stat-value">{{ currentBank.avg_score }}</div>
          <div class="stat-label">平均分</div>
        </el-card>
        <el-card shadow="never">
          <div class="stat-value">{{ currentBank.highest_score }}</div>
          <div class="stat-label">最高分</div>
        </el-card>
      </div>

      <el-row :gutter="20">
        <el-col :span="12">
          <el-card shadow="never">
            <template #header>{{ currentBank.bank_name }} — 各题型正确率</template>
            <div v-for="item in typeStatsArray" :key="item.type" class="type-stat-row">
              <span class="type-label">{{ typeLabel(item.type) }}</span>
              <el-progress :percentage="item.accuracy" :color="item.accuracy >= 60 ? 'var(--success)' : item.accuracy >= 30 ? 'var(--warning)' : 'var(--danger)'" />
              <span class="type-count">{{ item.correct }}/{{ item.total }}</span>
            </div>
            <el-empty v-if="!typeStatsArray.length" description="暂无数据" />
          </el-card>
        </el-col>
        <el-col :span="12">
          <el-card shadow="never">
            <template #header>{{ currentBank.bank_name }} — 最近成绩</template>
            <el-table :data="currentBank.score_history" border stripe size="small" v-if="currentBank.score_history.length" @row-click="goAttempt">
              <el-table-column prop="exam_id" label="组卷ID" width="80" />
              <el-table-column label="得分" width="100">
                <template #default="{ row }">
                  <el-tag :type="row.score >= 80 ? 'success' : row.score >= 60 ? 'warning' : 'danger'" effect="dark">
                    {{ row.score }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="time" label="时间" min-width="180">
                <template #default="{ row }">{{ formatBeijingDateTime(row.time) }}</template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="暂无练习记录" />
          </el-card>
        </el-col>
      </el-row>
    </template>
    <el-empty v-if="!currentBank && data.banks.length" description="请在下方选择题库查看详细数据" />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useUserStore } from '../store/user'
import http from '../services/http'
import type { QuestionBank } from '../types'
import { preferredBankId } from '../utils/banks'
import { formatBeijingDateTime } from '../utils/time'

const store = useUserStore()
const router = useRouter()

interface BankStats {
  bank_id: number
  bank_name: string
  practice_questions: number
  total_attempts: number
  wrong_count: number
  accuracy: number
  avg_score: number
  highest_score: number
  total_score: number
  type_stats: Record<string, { correct: number; total: number }>
  score_history: { attempt_id: number; exam_id: number; score: number; time: string }[]
}

interface DashboardData {
  practice_questions: number
  global: Omit<BankStats, 'bank_id' | 'bank_name'>
  banks: BankStats[]
}

const data = ref<DashboardData>({
  practice_questions: 0,
  global: { practice_questions: 0, total_attempts: 0, wrong_count: 0, accuracy: 0, avg_score: 0, highest_score: 0, total_score: 0, type_stats: {}, score_history: [] },
  banks: [],
})
const selectedBankId = ref<number | null>(null)

const currentBank = computed(() => {
  if (selectedBankId.value === null) return null
  return data.value.banks.find((b) => b.bank_id === selectedBankId.value) || null
})

const typeLabels: Record<string, string> = {
  single: '单选题', multiple: '多选题', judge: '判断题', fill: '填空题', essay: '简答题',
}

function typeLabel(t: string): string {
  return typeLabels[t] || t
}

const typeStatsArray = computed(() => {
  const bank = currentBank.value
  if (!bank) return []
  return Object.entries(bank.type_stats)
    .map(([type, st]) => ({
      type,
      correct: st.correct,
      total: st.total,
      accuracy: st.total > 0 ? Math.round((st.correct / st.total) * 100) : 0,
    }))
    .filter((s) => s.total > 0)
})

function goAttempt(row: { attempt_id?: number }) {
  if (row.attempt_id) {
    router.push(`/attempts/${row.attempt_id}`)
  }
}

function onBankChange() {
}

onMounted(async () => {
  if (!store.user) return
  const [dashboardRes, bankRes] = await Promise.all([
    http.get(`/users/${store.user.id}/dashboard`),
    http.get<QuestionBank[]>('/banks'),
  ])
  data.value = dashboardRes.data as DashboardData
  selectedBankId.value = preferredBankId(bankRes.data)
})
</script>

<style scoped>
.dashboard-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.stat-row { margin-bottom: 20px; display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 16px; }
.bank-select-row { margin-bottom: 20px; display: flex; align-items: center; gap: 8px; }
.filter-label { font-size: 14px; color: var(--el-text-color-secondary); white-space: nowrap; }
.stat-value { font-size: 28px; font-weight: 700; color: var(--primary); text-align: center; }
.stat-label { font-size: 13px; color: var(--text-secondary); text-align: center; margin-top: 4px; }
.type-stat-row { display: flex; align-items: center; margin-bottom: 12px; gap: 12px; }
.type-label { width: 60px; flex-shrink: 0; font-size: 13px; color: var(--text-regular); }
.type-count { flex-shrink: 0; font-size: 12px; color: var(--text-secondary); }
</style>
