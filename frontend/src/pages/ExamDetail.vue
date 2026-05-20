<template>
  <div>
    <h1>{{ exam.name }}</h1>
    <div v-if="result">
      <el-result icon="success" :title="`得分: ${result.score}`" :sub-title="`共 ${questions.length} 题`">
        <template #extra>
          <el-button @click="$router.push(`/exams/${examId}/rankings`)">查看排行榜</el-button>
          <el-button @click="$router.push('/exams')">返回组卷列表</el-button>
        </template>
      </el-result>
    </div>
    <div v-else-if="loading">
      <el-skeleton :rows="6" animated />
    </div>
    <div v-else>
      <el-timeline>
        <el-timeline-item v-for="(q, i) in questions" :key="q.id" :timestamp="`${i + 1} / ${questions.length}`">
          <p><strong>{{ q.content }}</strong></p>
          <div v-if="q.type === 'single' || q.type === 'multiple'">
            <el-checkbox-group v-if="q.type === 'multiple'" v-model="answers[q.id]">
              <el-checkbox v-for="(opt, j) in q.options" :key="j" :label="opt" border />
            </el-checkbox-group>
            <el-radio-group v-else v-model="answers[q.id]">
              <el-radio v-for="(opt, j) in q.options" :key="j" :label="opt" border />
            </el-radio-group>
          </div>
          <div v-else-if="q.type === 'judge'">
            <el-radio-group v-model="answers[q.id]">
              <el-radio label="正确" border />
              <el-radio label="错误" border />
            </el-radio-group>
          </div>
          <div v-else>
            <el-input v-model="answers[q.id]" type="textarea" :rows="3" placeholder="请输入答案" />
          </div>
          <el-tag size="small" v-if="q.score"> {{ q.score }}分 </el-tag>
          <el-tag size="small" type="info" v-for="tag in q.tags" :key="tag"> {{ tag }} </el-tag>
        </el-timeline-item>
      </el-timeline>
      <el-button type="primary" size="large" @click="submit" :loading="submitting" style="width:100%">提交答案</el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, computed } from 'vue'
import { useRoute } from 'vue-router'
import http from '../services/http'
import type { Exam, Question } from '../types'

const route = useRoute()
const examId = computed(() => Number(route.params.id))
const exam = ref<Exam>({ id: 0, name: '', question_ids: [], create_time: '' })
const questions = ref<Question[]>([])
const answers = ref<Record<number, string | string[]>>({})
const loading = ref(true)
const submitting = ref(false)
const result = ref<{ score: number } | null>(null)

onMounted(async () => {
  const [examRes, questionsRes] = await Promise.all([
    http.get(`/exams/${examId.value}`),
    http.get(`/exams/${examId.value}/questions`),
  ])
  exam.value = examRes.data
  questions.value = questionsRes.data
  loading.value = false
})

async function submit() {
  submitting.value = true
  try {
    const res = await http.post(`/exams/${examId.value}/submit`, { answers: answers.value })
    result.value = { score: res.data.score }
  } finally {
    submitting.value = false
  }
}
</script>
