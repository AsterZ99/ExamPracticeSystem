<template>
  <div>
    <h1>个人看板</h1>
    <el-row :gutter="20">
      <el-col :span="8">
        <el-card>
          <h2>{{ data.total_attempts }}</h2>
          <p>总练习次数</p>
        </el-card>
      </el-col>
      <el-col :span="8">
        <el-card>
          <h2>{{ data.accuracy }}%</h2>
          <p>正确率</p>
        </el-card>
      </el-col>
      <el-col :span="8">
        <el-card>
          <h2>{{ data.wrong_count }}</h2>
          <p>错题数</p>
        </el-card>
      </el-col>
    </el-row>
    <el-card style="margin-top:20px">
      <template #header>最近成绩</template>
      <el-table :data="data.score_history" border stripe v-if="data.score_history.length">
        <el-table-column prop="exam_id" label="组卷ID" width="100" />
        <el-table-column prop="score" label="得分" width="100" />
        <el-table-column prop="time" label="时间" />
      </el-table>
      <el-empty v-else description="暂无练习记录" />
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { reactive, onMounted } from 'vue'
import { useUserStore } from '../store/user'
import http from '../services/http'

const store = useUserStore()
const data = reactive({
  total_attempts: 0,
  accuracy: 0,
  wrong_count: 0,
  score_history: [] as { exam_id: number; score: number; time: string }[],
})

onMounted(async () => {
  if (!store.user) return
  const res = await http.get(`/users/${store.user.id}/dashboard`)
  Object.assign(data, res.data)
})
</script>
