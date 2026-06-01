<template>
  <div class="dashboard-page">
    <h1>个人看板</h1>

    <div class="stat-row">
      <el-card shadow="hover" v-for="stat in statCards" :key="stat.label">
        <div class="stat-value">{{ stat.value }}</div>
        <div class="stat-label">{{ stat.label }}</div>
      </el-card>
    </div>

    <el-row :gutter="20">
      <el-col :span="12">
        <el-card>
          <template #header>各题型正确率</template>
          <div v-for="item in typeStatsArray" :key="item.type" class="type-stat-row">
            <span class="type-label">{{ typeLabel(item.type) }}</span>
            <el-progress :percentage="item.accuracy" :color="item.accuracy >= 60 ? '#67c23a' : item.accuracy >= 30 ? '#e6a23c' : '#f56c6c'" />
            <span class="type-count">{{ item.correct }}/{{ item.total }}</span>
          </div>
          <el-empty v-if="!typeStatsArray.length" description="暂无数据" />
        </el-card>
      </el-col>
      <el-col :span="12">
        <el-card>
          <template #header>最近成绩</template>
          <el-table :data="data.score_history" border stripe size="small" v-if="data.score_history.length" @row-click="goAttempt">
            <el-table-column prop="exam_id" label="组卷ID" width="80" />
            <el-table-column label="得分" width="100">
              <template #default="{ row }">
                <el-tag :type="row.score >= 80 ? 'success' : row.score >= 60 ? 'warning' : 'danger'" effect="dark">
                  {{ row.score }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="time" label="时间" min-width="180" />
          </el-table>
          <el-empty v-else description="暂无练习记录" />
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { reactive, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useUserStore } from '../store/user'
import http from '../services/http'

const store = useUserStore()
const router = useRouter()

interface TypeStat {
  type: string
  correct: number
  total: number
  accuracy: number
}

interface ScoreHistoryItem {
  exam_id: number
  score: number
  time: string
}

const data = reactive({
  total_attempts: 0,
  total_practice_attempts: 0,
  accuracy: 0,
  wrong_count: 0,
  avg_score: 0,
  highest_score: 0,
  total_score: 0,
  type_stats: {} as Record<string, { correct: number; total: number }>,
  score_history: [] as ScoreHistoryItem[],
})

const typeLabels: Record<string, string> = {
  single: '单选题', multiple: '多选题', judge: '判断题', fill: '填空题', essay: '简答题',
}

function typeLabel(t: string): string {
  return typeLabels[t] || t
}

const statCards = computed(() => [
  { value: data.total_attempts, label: '考试次数' },
  { value: data.total_practice_attempts, label: '练习次数' },
  { value: `${data.accuracy}%`, label: '正确率' },
  { value: `${data.accuracy}%`, label: '正确率' },
  { value: data.wrong_count, label: '错题数' },
  { value: data.avg_score, label: '平均分' },
  { value: data.highest_score, label: '最高分' },
])

const typeStatsArray = computed<TypeStat[]>(() => {
  return Object.entries(data.type_stats)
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

onMounted(async () => {
  if (!store.user) return
  const res = await http.get(`/users/${store.user.id}/dashboard`)
  Object.assign(data, res.data)
})
</script>

<style scoped>
.dashboard-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.stat-row { margin-bottom: 20px; display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 16px; }
.stat-value { font-size: 28px; font-weight: 700; color: #409eff; text-align: center; }
.stat-label { font-size: 13px; color: #909399; text-align: center; margin-top: 4px; }
.type-stat-row { display: flex; align-items: center; margin-bottom: 12px; gap: 12px; }
.type-label { width: 60px; flex-shrink: 0; font-size: 13px; color: #606266; }
.type-count { flex-shrink: 0; font-size: 12px; color: #909399; }
</style>
