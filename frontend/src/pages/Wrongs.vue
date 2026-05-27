<template>
  <div>
    <h1>错题本</h1>

    <div v-if="!retrying" class="wrongs-layout">
      <div class="wrongs-actions">
        <el-button type="primary" @click="startRetry" :disabled="!unmasteredCount">重练错题 ({{ unmasteredCount }})</el-button>
        <el-button type="danger" @click="clearAll" :disabled="!questions.length" style="margin-left:12px">清空错题</el-button>
      </div>

      <el-table :data="displayQuestions" border stripe v-loading="loading">
        <el-table-column prop="id" label="编号" width="60" />
        <el-table-column prop="content" label="题干" min-width="200" show-overflow-tooltip />
        <el-table-column label="题型" width="80">
          <template #default="{ row }">{{ typeLabel(row.type) }}</template>
        </el-table-column>
        <el-table-column label="错误次数" width="90">
          <template #default="{ row }">{{ row.wrong_count }} 次</template>
        </el-table-column>
        <el-table-column label="连续答对" width="90">
          <template #default="{ row }">{{ row.streak }} / 3</template>
        </el-table-column>
        <el-table-column label="状态" width="80">
          <template #default="{ row }">
            <el-tag v-if="row.mastered" type="success" size="small">已掌握</el-tag>
            <el-tag v-else type="danger" size="small">未掌握</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="80">
          <template #default="{ row }">
            <el-button @click="remove(row.id)" type="danger" size="small">移除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!displayQuestions.length" description="暂无错题，继续加油！" />
    </div>

    <div v-else class="retry-layout">
      <h2>错题重练</h2>
      <p style="color:#909399">第 {{ retryIndex + 1 }} / {{ retryQuestions.length }} 题</p>

      <el-card class="retry-card">
        <p class="q-content">{{ currentRetryQuestion.content }}</p>

        <el-radio-group v-if="currentRetryQuestion.type === 'single'" v-model="retryAnswer" class="options-group">
          <el-radio v-for="(opt, j) in currentRetryQuestion.options" :key="j" :label="opt" border>{{ String.fromCharCode(65 + j) }}. {{ opt }}</el-radio>
        </el-radio-group>

        <el-checkbox-group v-else-if="currentRetryQuestion.type === 'multiple'" v-model="retryArrAnswer" class="options-group">
          <el-checkbox v-for="(opt, j) in currentRetryQuestion.options" :key="j" :label="opt" border>{{ String.fromCharCode(65 + j) }}. {{ opt }}</el-checkbox>
        </el-checkbox-group>

        <el-radio-group v-else-if="currentRetryQuestion.type === 'judge'" v-model="retryAnswer" class="options-group">
          <el-radio label="正确" border>正确</el-radio>
          <el-radio label="错误" border>错误</el-radio>
        </el-radio-group>

        <div v-else-if="currentRetryQuestion.type === 'fill' || currentRetryQuestion.type === 'essay'">
          <el-input v-model="retryAnswer" type="textarea" :rows="3" placeholder="请输入答案" />
        </div>

      </el-card>

      <div class="retry-nav">
        <el-button @click="prevRetry" :disabled="retryIndex === 0">上一题</el-button>
        <el-button v-if="retryIndex < retryQuestions.length - 1" type="primary" @click="nextRetry" :disabled="!retryAnswerGiven">下一题</el-button>
        <el-button v-else type="success" @click="finishRetry" :disabled="!retryAnswerGiven" :loading="submitting">完成重练</el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useUserStore } from '../store/user'
import http from '../services/http'
import type { Question } from '../types'
import { ElMessage, ElMessageBox } from 'element-plus'

interface WrongQuestion extends Question {
  wrong_count: number
  last_attempt: string | null
  streak: number
  mastered: boolean
}

const store = useUserStore()
const loading = ref(false)
const questions = ref<WrongQuestion[]>([])
const retrying = ref(false)
const retryQuestions = ref<Question[]>([])
const retryIndex = ref(0)
const retryAnswer = ref('')
const retryArrAnswer = ref<string[]>([])
const retryAnswers = ref<Record<string, string | string[]>>({})
const submitting = ref(false)

const displayQuestions = computed(() => questions.value)

const typeLabels: Record<string, string> = {
  single: '单选题',
  multiple: '多选题',
  judge: '判断题',
  fill: '填空题',
  essay: '简答题',
}
function typeLabel(t: string): string {
  return typeLabels[t] || t
}

const unmasteredCount = computed(() => questions.value.filter(q => !q.mastered).length)

const currentRetryQuestion = computed(() => retryQuestions.value[retryIndex.value] ?? { id: 0, type: '', content: '', options: [], answer: '', score: 0, tags: [], bank_id: null })

const retryAnswerGiven = computed(() => {
  if (!retryQuestions.value.length) return false
  const q = currentRetryQuestion.value
  if (q.type === 'multiple') return retryArrAnswer.value.length > 0
  return retryAnswer.value.trim() !== ''
})

onMounted(async () => {
  if (!store.user) return
  await fetchWrongs()
})

async function fetchWrongs() {
  if (!store.user) return
  loading.value = true
  try {
    const res = await http.get(`/users/${store.user.id}/wrongs`)
    questions.value = res.data
  } finally {
    loading.value = false
  }
}

async function remove(questionId: number) {
  if (!store.user) return
  await http.delete(`/users/${store.user.id}/wrongs/${questionId}`)
  questions.value = questions.value.filter((q) => q.id !== questionId)
  ElMessage.success('已移除')
}

async function clearAll() {
  if (!store.user) return
  try {
    await ElMessageBox.confirm('确定清空所有错题吗？此操作不可恢复。', '提示')
  } catch { return }
  await http.delete(`/users/${store.user.id}/wrongs`)
  questions.value = []
  ElMessage.success('错题已清空')
}

async function startRetry() {
  if (!store.user) return
  const res = await http.post(`/users/${store.user.id}/wrongs/retry`)
  retryQuestions.value = res.data
  retryIndex.value = 0
  retryAnswer.value = ''
  retryArrAnswer.value = []
  retryAnswers.value = {}
  retrying.value = true
}

function prevRetry() {
  if (retryIndex.value > 0) {
    saveCurrentAnswer()
    retryIndex.value--
    loadCurrentAnswer()
  }
}

function nextRetry() {
  if (retryIndex.value < retryQuestions.value.length - 1) {
    saveCurrentAnswer()
    retryIndex.value++
    loadCurrentAnswer()
  }
}

function saveCurrentAnswer() {
  const q = currentRetryQuestion.value
  if (q.type === 'multiple') {
    retryAnswers.value[String(q.id)] = [...retryArrAnswer.value]
  } else {
    retryAnswers.value[String(q.id)] = retryAnswer.value
  }
}

function loadCurrentAnswer() {
  const q = currentRetryQuestion.value
  const saved = retryAnswers.value[String(q.id)]
  if (saved !== undefined) {
    if (Array.isArray(saved)) {
      retryArrAnswer.value = saved
      retryAnswer.value = ''
    } else {
      retryAnswer.value = saved as string
      retryArrAnswer.value = []
    }
  } else {
    retryAnswer.value = ''
    retryArrAnswer.value = []
  }
}

function onKeydown(e: KeyboardEvent) {
  if (!retrying.value) return
  if (e.key === 'ArrowLeft' && retryIndex.value > 0) {
    e.preventDefault()
    prevRetry()
  } else if (e.key === 'ArrowRight' && retryIndex.value < retryQuestions.value.length - 1 && retryAnswerGiven.value) {
    e.preventDefault()
    nextRetry()
  }
}

onMounted(() => document.addEventListener('keydown', onKeydown))
onUnmounted(() => document.removeEventListener('keydown', onKeydown))

async function finishRetry() {
  saveCurrentAnswer()
  if (!store.user) return
  submitting.value = true
  try {
    const body = Object.entries(retryAnswers.value).map(([qid, ans]) => ({
      question_id: Number(qid),
      user_answer: Array.isArray(ans) ? JSON.stringify(ans) : String(ans),
    }))
    await http.post(`/users/${store.user.id}/wrongs/retry-submit`, body)
    ElMessage.success('重练完成！已掌握的问题将自动标记')
    retrying.value = false
    await fetchWrongs()
  } catch {
    ElMessage.error('提交失败')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.wrongs-layout { max-width: 1000px; }
.wrongs-actions { margin-bottom: 16px; }
.retry-layout { max-width: 700px; margin: 0 auto; }
.retry-card { margin-bottom: 16px; }
.q-content { font-size: 15px; line-height: 1.7; margin-bottom: 20px; white-space: pre-wrap; }
.options-group { display: flex; flex-direction: column; gap: 10px; }
.retry-nav { display: flex; justify-content: space-between; }
.result-correct { color: #67c23a; font-weight: 600; }
.result-wrong { color: #f56c6c; font-weight: 600; }
</style>
