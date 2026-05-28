<template>
  <div class="config-container">
    <h1>背题模式</h1>
    <el-card class="config-card">
      <el-form label-width="100px">
        <el-form-item label="选择题库">
          <el-select v-model="bankId" placeholder="全部题库" clearable style="width:300px" @change="updateCount">
            <el-option v-for="b in banks" :key="b.id" :label="b.name" :value="b.id" />
          </el-select>
        </el-form-item>

        <el-form-item label="题型选择">
          <el-checkbox-group v-model="selectedTypes" @change="updateCount">
            <el-checkbox v-for="t in allTypes" :key="t.value" :label="t.value">{{ t.label }}</el-checkbox>
          </el-checkbox-group>
        </el-form-item>

        <el-form-item label="题目数量">
          <div class="count-row">
            <el-slider v-model="limit" :min="1" :max="maxCount" style="width:300px" />
            <span class="count-label">{{ limit }} / {{ maxCount }} 题</span>
          </div>
        </el-form-item>
      </el-form>

      <div class="actions">
        <el-button type="primary" size="large" @click="start" :disabled="selectedTypes.length === 0">
          开始背题
        </el-button>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, onMounted } from 'vue'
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
const banks = ref<{ id: number; name: string }[]>([])
const bankId = ref<number | undefined>()
const selectedTypes = ref<string[]>(['single', 'multiple', 'judge', 'fill', 'essay'])
const limit = ref(100)
const maxCount = ref(100)

onMounted(async () => {
  const res = await http.get('/banks')
  banks.value = res.data
  await updateCount()
})

async function updateCount() {
  const params: Record<string, string | number> = { limit: 1 }
  if (bankId.value) params.bank_id = bankId.value
  if (selectedTypes.value.length) params.types = selectedTypes.value.join(',')
  const res = await http.get('/questions', { params })
  const total = parseInt(String(res.headers['x-total-count'] || res.headers['x-total'] || '0'), 10)
  maxCount.value = Math.max(total, 1)
  limit.value = maxCount.value
}

watch([bankId, selectedTypes], () => { updateCount() })

function start() {
  const params: Record<string, string> = {}
  if (bankId.value) params.bank_id = String(bankId.value)
  if (selectedTypes.value.length) params.types = selectedTypes.value.join(',')
  params.limit = String(limit.value)
  router.push({ path: '/browse/session', query: params })
}
</script>

<style scoped>
.config-container { max-width: min(600px, calc(100% - 32px)); margin: 0 auto; }
.config-card { padding: 20px; }
.count-row { display: flex; align-items: center; gap: 16px; }
.count-label { font-size: 14px; color: #606266; white-space: nowrap; }
.actions { text-align: center; margin-top: 24px; }
</style>
