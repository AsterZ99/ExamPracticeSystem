<template>
  <div class="rankings-page">
    <h1>排行榜</h1>
    <div class="rankings-grid">
      <el-card v-for="card in cards" :key="card.type" class="rank-card" :header="card.label" :data-type="card.type">
        <div v-if="card.loading" class="card-loading">加载中...</div>
        <div v-else-if="card.data.length === 0" class="card-empty">暂无数据</div>
        <div v-else class="card-body">
          <div v-for="item in card.data" :key="item.rank" class="rank-row" :class="topRankClass(item.rank)">
            <span class="rank-badge">{{ rankBadge(item.rank) }}</span>
            <span class="rank-username">{{ item.username }}</span>
            <span class="rank-value"><strong>{{ item.value }}{{ item.suffix }}</strong></span>
          </div>
        </div>
      </el-card>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import http from '../services/http'
import type { Ranking } from '../types'

interface RankCard {
  type: string
  label: string
  data: Ranking[]
  loading: boolean
}

const cards = ref<RankCard[]>([
  { type: 'total_score', label: '总分排行榜', data: [], loading: true },
  { type: 'avg_score', label: '平均分排行榜', data: [], loading: true },
  { type: 'accuracy', label: '正确率排行榜', data: [], loading: true },
  { type: 'supplements', label: '贡献榜', data: [], loading: true },
  { type: 'attempts', label: '练习题数排行榜', data: [], loading: true },
])

function rankBadge(rank: number) {
  if (rank === 1) return '#1'
  if (rank === 2) return '#2'
  if (rank === 3) return '#3'
  return `#${rank}`
}

function topRankClass(rank: number) {
  if (rank <= 3) return 'top-rank'
  return ''
}

async function fetchAll() {
  const promises = cards.value.map(async (card) => {
    try {
      const res = await http.get('/pk/rankings', { params: { type: card.type } })
      card.data = res.data
    } finally {
      card.loading = false
    }
  })
  await Promise.all(promises)
}

onMounted(fetchAll)
</script>

<style scoped>
.rankings-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.rankings-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 20px; }
.rank-card { border-top: 4px solid #e6b422; }
.rank-card:deep(.el-card__header) { font-size: 16px; font-weight: bold; padding: 12px 20px; background: var(--el-fill-color-lighter); }
.rank-card:deep(.el-card__body) { padding: 0 20px 12px; }
.card-loading, .card-empty { color: var(--el-text-color-placeholder); text-align: center; padding: 20px; }
.rank-row { display: flex; align-items: center; padding: 8px 12px; margin: 0 -12px; border-radius: 6px; gap: 8px; }
.rank-row:not(:last-child) { border-bottom: 1px solid var(--el-border-color-light); margin-bottom: 0; }
.rank-row:last-child { border-bottom: none; }
.rank-badge { width: 32px; text-align: center; flex-shrink: 0; font-weight: bold; color: var(--el-text-color-secondary); }
.rank-row:nth-child(1) { background: linear-gradient(90deg, rgba(230, 180, 34, 0.12), transparent); }
.rank-row:nth-child(1) .rank-badge { color: #e6b422; font-size: 16px; }
.rank-row:nth-child(2) { background: linear-gradient(90deg, rgba(136, 136, 136, 0.1), transparent); }
.rank-row:nth-child(2) .rank-badge { color: #888; font-size: 15px; }
.rank-row:nth-child(3) { background: linear-gradient(90deg, rgba(205, 127, 50, 0.12), transparent); }
.rank-row:nth-child(3) .rank-badge { color: #cd7f32; font-size: 15px; }
.rank-username { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--el-text-color-primary); }
.rank-value { flex-shrink: 0; font-size: 15px; color: var(--el-color-primary); }

.rank-card[data-type="avg_score"] { border-top-color: var(--el-color-primary); }
.rank-card[data-type="accuracy"] { border-top-color: var(--el-color-success); }
.rank-card[data-type="supplements"] { border-top-color: #9b59b6; }
.rank-card[data-type="attempts"] { border-top-color: #00bcd4; }
</style>
