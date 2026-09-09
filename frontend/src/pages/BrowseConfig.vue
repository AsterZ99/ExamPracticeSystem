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

        <el-divider content-position="left">专项过滤（可选）</el-divider>

        <el-form-item label="单选题答案">
          <el-checkbox-group v-model="singleAnswer">
            <el-checkbox v-for="o in answerOptions" :key="o" :label="o" :value="o" />
          </el-checkbox-group>
        </el-form-item>

        <el-form-item label="多选题">
          <el-checkbox v-model="excludeAllCorrect" label="排除全选题" />
        </el-form-item>

        <el-form-item label="判断题答案">
          <el-select v-model="judgeAnswer" clearable placeholder="不限" style="width:120px">
            <el-option label="正确" value="正确" />
            <el-option label="错误" value="错误" />
          </el-select>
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
import type { QuestionBank } from '../types'
import { preferredBankId } from '../utils/banks'

const router = useRouter()
const allTypes = [
  { value: 'single', label: '单选题' },
  { value: 'multiple', label: '多选题' },
  { value: 'judge', label: '判断题' },
  { value: 'fill', label: '填空题' },
  { value: 'essay', label: '简答题' },
]
const answerOptions = ['A', 'B', 'C', 'D', 'E', 'F']
const banks = ref<QuestionBank[]>([])
const bankId = ref<number | null>(null)
const selectedTypes = ref<string[]>(['single', 'multiple', 'judge', 'fill', 'essay'])
const limit = ref(100)
const maxCount = ref(100)
const singleAnswer = ref<string[]>([])
const excludeAllCorrect = ref(false)
const judgeAnswer = ref('')

function filterParams(): Record<string, string> {
  const p: Record<string, string> = {}
  if (singleAnswer.value.length > 0) p.single_answer = singleAnswer.value.join(',')
  if (excludeAllCorrect.value) p.exclude_all_correct_multi = 'true'
  if (judgeAnswer.value) p.judge_answer = judgeAnswer.value
  return p
}

onMounted(async () => {
  const res = await http.get('/banks')
  banks.value = res.data
  bankId.value = preferredBankId(banks.value)
  await updateCount()
})

async function updateCount() {
  const params: Record<string, string | number | boolean> = { limit: 1 }
  if (bankId.value !== null) params.bank_id = bankId.value
  if (selectedTypes.value.length) params.types = selectedTypes.value.join(',')
  Object.assign(params, filterParams())
  const res = await http.get('/questions', { params })
  const total = parseInt(String(res.headers['x-total-count'] || res.headers['x-total'] || '0'), 10)
  maxCount.value = Math.max(total, 1)
  limit.value = maxCount.value
}

watch([bankId, selectedTypes, singleAnswer, excludeAllCorrect, judgeAnswer], () => { updateCount() })

function start() {
  const params: Record<string, string> = {}
  if (bankId.value !== null) params.bank_id = String(bankId.value)
  if (selectedTypes.value.length) params.types = selectedTypes.value.join(',')
  params.limit = String(limit.value)
  Object.assign(params, filterParams() as Record<string, string>)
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
