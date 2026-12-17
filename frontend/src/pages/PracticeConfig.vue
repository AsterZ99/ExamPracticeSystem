<template>
  <div class="config-container">
    <h1>自由练习</h1>
    <el-card class="config-card" shadow="never">
      <el-form label-width="100px" class="config-form">
        <el-form-item label="选择题库">
          <el-select v-model="bankId" placeholder="请选择题库" style="width:300px" @change="onBankChange">
            <el-option v-for="b in banks" :key="b.id" :label="b.name" :value="b.id" />
          </el-select>
        </el-form-item>

        <el-form-item label="题目数量">
          <div class="count-row">
            <!-- maxCount 可能为 0（未选题库或题库无题）：:max 必须兜底为 1，否则
                 min(1) > max(0) 会让 Element Plus 抛错、整个页面渲染失败。 -->
            <el-slider
              v-model="count"
              :min="1"
              :max="Math.max(1, maxCount)"
              :disabled="maxCount === 0"
            />
            <span v-if="maxCount === 0" class="count-label">该题库暂无符合条件的题目</span>
            <span v-else class="count-label">{{ count }} 题（题库共 {{ maxCount }} 题）</span>
          </div>
        </el-form-item>

        <el-form-item label="题型选择" class="span-2">
          <el-checkbox-group v-model="selectedTypes">
            <el-checkbox v-for="t in allTypes" :key="t.value" :label="t.value" :value="t.value">
              {{ t.label }}
            </el-checkbox>
          </el-checkbox-group>
        </el-form-item>

        <el-form-item label="练习顺序" class="span-2">
          <el-radio-group v-model="order">
            <el-radio value="sequential">顺序练习（按题型选择出题）</el-radio>
            <el-radio value="random">乱序练习（所有题型混合随机出题）</el-radio>
          </el-radio-group>
        </el-form-item>

        <el-form-item label="打乱选项顺序" class="span-2">
          <el-checkbox v-model="shuffleOptions">随机打乱单选题/多选题的选项顺序</el-checkbox>
        </el-form-item>

        <el-divider class="span-2" content-position="left">专项过滤（可选）</el-divider>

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
        <el-button type="primary" size="large" @click="start" :disabled="!canStart">
          开始练习
        </el-button>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted } from 'vue'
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
const selectedTypes = ref<string[]>(allTypes.map(t => t.value))
const order = ref<'sequential' | 'random'>('sequential')
const shuffleOptions = ref(false)
const count = ref(10)
const maxCount = ref(0)
const singleAnswer = ref<string[]>([])
const excludeAllCorrect = ref(false)
const judgeAnswer = ref('')

// maxCount 为 0 时不允许开始：否则会创建一个没有题目的空会话。
const canStart = computed(() =>
  Boolean(bankId.value && selectedTypes.value.length > 0 && count.value > 0 && maxCount.value > 0),
)
const starting = ref(false)

function filterParams(): Record<string, string> {
  const p: Record<string, string> = {}
  if (singleAnswer.value.length > 0) p.single_answer = singleAnswer.value.join(',')
  if (excludeAllCorrect.value) p.exclude_all_correct_multi = 'true'
  if (judgeAnswer.value) p.judge_answer = judgeAnswer.value
  if (shuffleOptions.value) p.shuffle_options = 'true'
  return p
}

onMounted(async () => {
  const res = await http.get('/banks')
  banks.value = res.data
  const defaultBankId = preferredBankId(banks.value)
  if (defaultBankId !== null) {
    bankId.value = defaultBankId
    await updateCount()
  }
})

async function onBankChange() {
  await updateCount()
}

async function updateCount() {
  if (!bankId.value) return
  const params: Record<string, string | number | boolean> = { bank_id: bankId.value, limit: 1 }
  if (selectedTypes.value.length > 0) params.types = selectedTypes.value.join(',')
  Object.assign(params, filterParams())
  const res = await http.get('/questions', { params })
  const total = parseInt(String(res.headers['x-total-count'] || res.headers['x-total'] || '0'), 10)
  maxCount.value = total
  count.value = Math.max(total, 1)
}

watch([selectedTypes, singleAnswer, excludeAllCorrect, judgeAnswer], () => { updateCount() })

async function start() {
  if (!canStart.value || starting.value) return
  starting.value = true
  try {
    const res = await http.post<{ practice_session_id: number }>('/practice-sessions', {
      mode: 'practice',
      bank_id: bankId.value,
      types: selectedTypes.value,
      order: order.value,
      limit: count.value,
      single_answer: singleAnswer.value,
      exclude_all_correct_multi: excludeAllCorrect.value,
      judge_answer: judgeAnswer.value || null,
      shuffle_options: shuffleOptions.value,
    })
    await router.push({ name: 'PracticeSession', query: { session_id: String(res.data.practice_session_id) } })
  } finally {
    starting.value = false
  }
}
</script>

<style scoped>
.config-container { max-width: min(960px, calc(100% - 32px)); margin: 0 auto; }
.config-card { padding: 20px; }
/* 页面空间利用：基础设置与专项过滤两列排布，避免窄单列把页面拉长、出现无谓的页面滚动条。 */
.config-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: 24px; align-items: start; }
.config-form :deep(.el-form-item) { margin-bottom: 18px; }
.config-form .span-2 { grid-column: 1 / -1; }
.count-row { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; min-width: 0; }
.count-row :deep(.el-slider) { flex: 1 1 200px; min-width: 160px; }
.count-label { font-size: 14px; color: var(--el-text-color-regular); min-width: 0; overflow-wrap: anywhere; }
.actions { text-align: center; margin-top: 24px; }
</style>
