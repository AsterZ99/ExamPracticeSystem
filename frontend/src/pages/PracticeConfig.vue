<template>
  <div class="config-container">
    <h1>自由练习</h1>
    <el-card class="config-card">
      <el-form label-width="100px">
        <el-form-item label="题型选择">
          <el-checkbox-group v-model="selectedTypes">
            <el-checkbox v-for="t in allTypes" :key="t.value" :label="t.value" :value="t.value">
              {{ t.label }}
            </el-checkbox>
          </el-checkbox-group>
        </el-form-item>

        <el-form-item label="练习顺序">
          <el-radio-group v-model="order">
            <el-radio value="sequential">顺序练习（按题目ID）</el-radio>
            <el-radio value="random">乱序练习（随机打乱）</el-radio>
          </el-radio-group>
        </el-form-item>

        <el-form-item label="题目数量">
          <div class="count-row">
            <el-slider v-model="count" :min="1" :max="maxCount" style="width:300px" />
            <span class="count-label">{{ count }} 题（题库共 {{ maxCount }} 题）</span>
          </div>
        </el-form-item>
      </el-form>

      <div class="actions">
        <el-button type="primary" size="large" @click="start" :disabled="!canStart">
          开始练习
        </el-button>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import http from '../services/http'

const router = useRouter()

const allTypes = [
  { value: 'single', label: '单选题' },
  { value: 'multiple', label: '多选题' },
  { value: 'judge', label: '判断题' },
  { value: 'fill', label: '填空题' },
  { value: 'essay', label: '简答题' },
]

const selectedTypes = ref<string[]>(['single', 'multiple', 'judge'])
const order = ref<'sequential' | 'random'>('sequential')
const count = ref(10)
const maxCount = ref(0)

const canStart = computed(() => selectedTypes.value.length > 0 && count.value > 0)

onMounted(async () => {
  const res = await http.get('/questions', { params: { limit: 1 } })
  const total = parseInt(res.headers['x-total-count'] || res.headers['x-total'] || '0', 10)
  if (total > 0) {
    maxCount.value = total
    count.value = Math.min(count.value, total)
  } else {
    maxCount.value = 50
  }
})

function start() {
  router.push({
    name: 'PracticeSession',
    query: {
      types: selectedTypes.value.join(','),
      order: order.value,
      limit: count.value,
    },
  })
}
</script>

<style scoped>
.config-container { max-width: 600px; margin: 0 auto; }
.config-card { padding: 20px; }
.count-row { display: flex; align-items: center; gap: 16px; }
.count-label { font-size: 14px; color: #606266; white-space: nowrap; }
.actions { text-align: center; margin-top: 24px; }
</style>
