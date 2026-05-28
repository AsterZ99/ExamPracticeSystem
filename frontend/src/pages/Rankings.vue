<template>
  <div class="rankings-page">
    <h1>排行榜</h1>
    <el-tabs v-model="activeType" @tab-change="fetchRankings">
      <el-tab-pane label="总分排行榜" name="total_score" />
      <el-tab-pane label="平均分排行榜" name="avg_score" />
      <el-tab-pane label="正确率排行榜" name="accuracy" />
      <el-tab-pane label="贡献榜" name="supplements" />
      <el-tab-pane label="练习次数排行榜" name="attempts" />
    </el-tabs>
    <el-table :data="rankings" border stripe v-loading="loading">
      <el-table-column prop="rank" label="排名" width="80" align="center">
        <template #default="{ row }">
          <span :class="rankClass(row.rank)">{{ row.rank }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="username" label="用户名" />
      <el-table-column prop="value" label="数值" width="120" align="center">
        <template #default="{ row }">
          <strong>{{ row.value }}{{ row.suffix }}</strong>
        </template>
      </el-table-column>
      <el-table-column prop="detail" label="详情" min-width="160" v-if="activeType !== 'supplements'" />
    </el-table>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import http from '../services/http'
import type { Ranking } from '../types'

const activeType = ref('total_score')
const rankings = ref<Ranking[]>([])
const loading = ref(false)

function rankClass(rank: number) {
  if (rank === 1) return 'rank-1'
  if (rank === 2) return 'rank-2'
  if (rank === 3) return 'rank-3'
  return ''
}

async function fetchRankings() {
  loading.value = true
  try {
    const res = await http.get('/pk/rankings', { params: { type: activeType.value } })
    rankings.value = res.data
  } finally {
    loading.value = false
  }
}

onMounted(fetchRankings)
</script>

<style scoped>
.rankings-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.rank-1 { color: #e6b422; font-weight: bold; font-size: 1.2em; }
.rank-2 { color: #a0a0a0; font-weight: bold; font-size: 1.15em; }
.rank-3 { color: #cd7f32; font-weight: bold; font-size: 1.1em; }
</style>
