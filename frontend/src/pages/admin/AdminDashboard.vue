<template>
  <div class="admin-dashboard-page">
    <div class="page-header"><h1>管理员数据看板</h1></div>

    <el-row :gutter="16" style="margin-bottom:20px">
      <el-col :span="12">
        <el-card shadow="never">
          <template #header>
            <span class="card-title"><el-icon :size="16"><User /></el-icon>用户活跃排行</span>
          </template>
          <el-table :data="data.user_activity" border stripe v-loading="loading" size="small" empty-text="暂无数据">
            <el-table-column label="#" type="index" width="50" />
            <el-table-column prop="username" label="用户名" min-width="100" />
            <el-table-column prop="attempt_count" label="答题题数" width="100" sortable />
            <el-table-column prop="total_score" label="总分" width="100" sortable />
          </el-table>
        </el-card>
      </el-col>
      <el-col :span="12">
        <el-card shadow="never">
          <template #header>
            <span class="card-title"><el-icon :size="16"><Collection /></el-icon>题库使用统计</span>
          </template>
          <el-table :data="data.bank_usage" border stripe v-loading="loading" size="small" empty-text="暂无数据">
            <el-table-column prop="bank_name" label="题库名称" min-width="140" />
            <el-table-column prop="attempt_count" label="答题题数" width="100" sortable />
          </el-table>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16" style="margin-bottom:20px">
      <el-col :span="24">
        <el-card shadow="never">
          <template #header>
            <span class="card-title"><el-icon :size="16"><Clock /></el-icon>最近提交记录</span>
          </template>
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
import { Clock, Collection, User } from '@element-plus/icons-vue'
import http from '../../services/http'
import { formatBeijingDateTime } from '../../utils/time'

interface AdminDashboard {
  user_activity: { user_id: number; username: string; attempt_count: number; total_score: number }[]
  bank_usage: { bank_id: number; bank_name: string; attempt_count: number }[]
  recent_submissions: { attempt_id: number; user_id: number; username: string; exam_id: number; score: number; timestamp: string | null }[]
}

const loading = ref(false)
const data = ref<AdminDashboard>({
  user_activity: [],
  bank_usage: [],
  recent_submissions: [],
})

const formatTime = formatBeijingDateTime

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
.admin-dashboard-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.card-title { display: inline-flex; align-items: center; gap: 6px; }
</style>
