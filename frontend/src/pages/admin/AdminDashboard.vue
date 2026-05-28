<template>
  <div class="admin-dashboard-page">
    <div class="page-header"><h1>管理员数据看板</h1></div>

    <el-row :gutter="16" style="margin-bottom:20px">
      <el-col :span="12">
        <el-card>
          <template #header>👥 用户活跃排行</template>
          <el-table :data="data.user_activity" border stripe v-loading="loading" size="small" empty-text="暂无数据">
            <el-table-column label="#" type="index" width="50" />
            <el-table-column prop="username" label="用户名" min-width="100" />
            <el-table-column prop="attempt_count" label="练习次数" width="100" sortable />
            <el-table-column prop="total_score" label="总分" width="100" sortable />
          </el-table>
        </el-card>
      </el-col>
      <el-col :span="12">
        <el-card>
          <template #header>📚 题库使用统计</template>
          <el-table :data="data.bank_usage" border stripe v-loading="loading" size="small" empty-text="暂无数据">
            <el-table-column prop="bank_name" label="题库名称" min-width="140" />
            <el-table-column prop="attempt_count" label="练习次数" width="100" sortable />
          </el-table>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16" style="margin-bottom:20px">
      <el-col :span="12">
        <el-card>
          <template #header>📊 各题型正确率</template>
          <div v-if="data.type_accuracy.length" class="type-list">
            <div v-for="t in data.type_accuracy" :key="t.type" class="type-row">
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
      </el-col>
      <el-col :span="12">
        <el-card>
          <template #header>🕐 最近提交记录</template>
          <el-table :data="data.recent_submissions" border stripe v-loading="loading" size="small" empty-text="暂无提交" max-height="300">
            <el-table-column prop="username" label="用户" width="80" />
            <el-table-column prop="attempt_id" label="编号" width="60" />
            <el-table-column prop="exam_id" label="试卷编号" width="70" />
            <el-table-column prop="score" label="得分" width="70" sortable />
            <el-table-column prop="timestamp" label="时间" min-width="140">
              <template #default="{ row }">{{ formatTime(row.timestamp) }}</template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import http from '../../services/http'

interface AdminDashboard {
  user_activity: { user_id: number; username: string; attempt_count: number; total_score: number }[]
  bank_usage: { bank_id: number; bank_name: string; attempt_count: number }[]
  type_accuracy: { type: string; label: string; total: number; correct: number; correct_rate: number }[]
  recent_submissions: { attempt_id: number; user_id: number; username: string; exam_id: number; score: number; timestamp: string | null }[]
}

const loading = ref(false)
const data = ref<AdminDashboard>({
  user_activity: [],
  bank_usage: [],
  type_accuracy: [],
  recent_submissions: [],
})

function rateColor(rate: number): string {
  return rate >= 0.6 ? '#67c23a' : rate >= 0.3 ? '#e6a23c' : '#f56c6c'
}

function formatTime(ts: string | null): string {
  if (!ts) return '-'
  return ts.replace('T', ' ').substring(0, 19)
}

async function fetchData() {
  loading.value = true
  try {
    const res = await http.get('/analysis/admin-dashboard')
    data.value = res.data
  } finally {
    loading.value = false
  }
}

onMounted(fetchData)
</script>

<style scoped>
.page-header h1 { font-size: 20px; }
.type-list { display: flex; flex-direction: column; gap: 14px; }
.type-row { display: flex; align-items: center; gap: 12px; }
.admin-dashboard-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.type-label { width: 70px; font-weight: 600; font-size: 14px; flex-shrink: 0; }
.type-stat { width: 80px; font-size: 13px; color: #909399; text-align: right; flex-shrink: 0; }
</style>
