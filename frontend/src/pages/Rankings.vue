<template>
  <div class="rankings-page">
    <h1>排行榜</h1>

    <el-row :gutter="24">
      <el-col :span="16">
        <div class="left-header">
          <span class="section-title">按题库筛选</span>
          <el-select v-model="bankId" placeholder="全部题库" clearable style="width: 200px" @change="fetchLeft">
            <el-option v-for="b in banks" :key="b.id" :label="b.name" :value="b.id" />
          </el-select>
        </div>
        <div class="left-grid">
          <el-card v-for="card in leftCards" :key="card.type" class="rank-card" :header="card.label" :data-type="card.type">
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
      </el-col>
      <el-col :span="8">
        <div class="right-header">
          <span class="section-title">总排行榜</span>
        </div>
        <div class="right-grid">
          <el-card v-for="card in rightCards" :key="card.type" class="rank-card" :header="card.label" :data-type="card.type">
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
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import http from '../services/http'
import type { Ranking, QuestionBank } from '../types'
import { preferredBankId } from '../utils/banks'

interface RankCard {
  type: string
  label: string
  data: Ranking[]
  loading: boolean
}

const leftCards = ref<RankCard[]>([
  { type: 'total_score', label: '总分排行榜', data: [], loading: true },
  { type: 'avg_score', label: '平均分排行榜', data: [], loading: true },
  { type: 'accuracy', label: '正确率排行榜', data: [], loading: true },
  { type: 'attempts', label: '练习题数排行榜', data: [], loading: true },
])

const rightCards = ref<RankCard[]>([
  { type: 'supplements', label: '贡献榜', data: [], loading: true },
  { type: 'activity', label: '活跃度榜', data: [], loading: true },
])

const banks = ref<QuestionBank[]>([])
const bankId = ref<number | null>(null)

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

async function fetchLeft() {
  const perBankTypes = ['total_score', 'avg_score', 'accuracy', 'attempts']
  leftCards.value.forEach((c) => (c.loading = true))
  const promises = leftCards.value.map(async (card) => {
    try {
      const params: Record<string, string | number> = { type: card.type }
      if (bankId.value !== null && perBankTypes.includes(card.type)) {
        params.bank_id = bankId.value
      }
      const res = await http.get('/pk/rankings', { params })
      card.data = res.data
    } finally {
      card.loading = false
    }
  })
  await Promise.all(promises)
}

async function fetchRight() {
  rightCards.value.forEach((c) => (c.loading = true))
  const promises = rightCards.value.map(async (card) => {
    try {
      const res = await http.get('/pk/rankings', { params: { type: card.type } })
      card.data = res.data
    } finally {
      card.loading = false
    }
  })
  await Promise.all(promises)
}

onMounted(async () => {
  const bankRes = await http.get('/banks')
  banks.value = bankRes.data
  bankId.value = preferredBankId(banks.value)
  await Promise.all([fetchLeft(), fetchRight()])
})
</script>

<style scoped>
.rankings-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.section-title { font-size: 15px; font-weight: 600; color: var(--el-text-color-primary); white-space: nowrap; }
.left-header { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; }
.right-header { display: flex; align-items: center; margin-bottom: 16px; min-height: 32px; }
.left-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.right-grid { display: flex; flex-direction: column; gap: 16px; }
.rank-card { border-top: 4px solid #e6b422; }
.rank-card:deep(.el-card__header) { font-size: 15px; font-weight: bold; padding: 10px 16px; background: var(--el-fill-color-lighter); }
.rank-card:deep(.el-card__body) { padding: 0 16px 10px; }
.card-loading, .card-empty { color: var(--el-text-color-placeholder); text-align: center; padding: 16px; }
.rank-row { display: flex; align-items: center; padding: 6px 10px; margin: 0 -10px; border-radius: 6px; gap: 6px; }
.rank-row:not(:last-child) { border-bottom: 1px solid var(--el-border-color-light); margin-bottom: 0; }
.rank-row:last-child { border-bottom: none; }
.rank-badge { width: 28px; text-align: center; flex-shrink: 0; font-weight: bold; color: var(--el-text-color-secondary); }
.rank-row:nth-child(1) { background: linear-gradient(90deg, rgba(230, 180, 34, 0.12), transparent); }
.rank-row:nth-child(1) .rank-badge { color: #e6b422; font-size: 15px; }
.rank-row:nth-child(2) { background: linear-gradient(90deg, rgba(136, 136, 136, 0.1), transparent); }
.rank-row:nth-child(2) .rank-badge { color: #888; font-size: 14px; }
.rank-row:nth-child(3) { background: linear-gradient(90deg, rgba(205, 127, 50, 0.12), transparent); }
.rank-row:nth-child(3) .rank-badge { color: #cd7f32; font-size: 14px; }
.rank-username { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; color: var(--el-text-color-primary); }
.rank-value { flex-shrink: 0; font-size: 14px; color: var(--el-color-primary); }

.rank-card[data-type="avg_score"] { border-top-color: var(--el-color-primary); }
.rank-card[data-type="accuracy"] { border-top-color: var(--el-color-success); }
.rank-card[data-type="attempts"] { border-top-color: #00bcd4; }
.rank-card[data-type="supplements"] { border-top-color: #9b59b6; }
.rank-card[data-type="activity"] { border-top-color: #e67e22; }
</style>
