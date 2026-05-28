<template>
  <div class="rankings-page">
    <h1>排行榜</h1>
    <el-table :data="rankings" border stripe>
      <el-table-column prop="rank" label="排名" width="80" />
      <el-table-column prop="username" label="用户名" />
      <el-table-column prop="total_score" label="总分" />
      <el-table-column prop="attempts" label="练习次数" />
    </el-table>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import http from '../services/http'
import type { Ranking } from '../types'

const rankings = ref<Ranking[]>([])

onMounted(async () => {
  const res = await http.get('/pk/rankings')
  rankings.value = res.data
})
</script>

<style scoped>
.rankings-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
</style>
