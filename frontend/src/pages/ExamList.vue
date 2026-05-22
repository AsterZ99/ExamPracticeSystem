<template>
  <div>
    <div class="page-header">
      <h1>组卷列表</h1>
      <el-button type="primary" @click="showCreate = true">创建试卷</el-button>
    </div>

    <el-table :data="exams" border stripe>
      <el-table-column prop="id" label="ID" width="80" />
      <el-table-column prop="name" label="名称" />
      <el-table-column label="组卷配置" min-width="200">
        <template #default="{ row }">
          <span v-for="s in row.sections" :key="s.id" class="section-tag">
            {{ typeLabel(s.question_type) }}{{ s.question_count }}题({{ s.score_per_question }}分/题)
          </span>
          <span v-if="!row.sections?.length">固定题库</span>
        </template>
      </el-table-column>
      <el-table-column prop="create_time" label="创建时间" />
      <el-table-column label="操作" width="200">
        <template #default="{ row }">
          <el-button @click="$router.push(`/exams/${row.id}`)" type="primary" size="small">开始练习</el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- Create Exam Dialog -->
    <el-dialog v-model="showCreate" title="创建试卷" width="500px">
      <el-form :model="form" label-width="100px">
        <el-form-item label="试卷名称">
          <el-input v-model="form.name" placeholder="输入试卷名称" />
        </el-form-item>
        <el-form-item label="考试时长（分）">
          <el-input-number v-model="form.durationMinutes" :min="1" :max="180" />
        </el-form-item>

        <el-divider content-position="left">题型配置</el-divider>

        <div v-for="sec in form.sections" :key="sec.type" class="section-row">
          <span class="section-label">{{ typeLabel(sec.type) }}</span>
          <span class="section-fields">
            <el-input-number v-model="sec.count" :min="0" :max="999" size="small" style="width:100px" />
            <span class="sep">题 × </span>
            <el-input-number v-model="sec.score" :min="1" :max="999" size="small" style="width:100px" />
            <span class="sep">分/题 = {{ sec.count * sec.score }}分</span>
          </span>
        </div>

        <el-divider />
        <div class="total-row">
          <strong>总分：{{ totalScore }} 分</strong>
          <span v-if="totalScore !== 100" class="total-warning">（必须等于100分）</span>
        </div>
      </el-form>

      <template #footer>
        <el-button @click="showCreate = false">取消</el-button>
        <el-button type="primary" @click="createExam" :disabled="!canCreate" :loading="creating">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import http from '../services/http'
import type { Exam } from '../types'
import { ElMessage } from 'element-plus'

const exams = ref<Exam[]>([])
const showCreate = ref(false)
const creating = ref(false)

const typeLabels: Record<string, string> = {
  single: '单选题', multiple: '多选题', judge: '判断题', fill: '填空题', essay: '简答题',
}

const types = ['single', 'multiple', 'judge', 'fill', 'essay']

const form = ref({
  name: '',
  durationMinutes: 30,
  sections: types.map((t) => ({ type: t, count: 0, score: 2 })),
})

const totalScore = computed(() => form.value.sections.reduce((s, sec) => s + sec.count * sec.score, 0))

const canCreate = computed(() => {
  if (!form.value.name.trim()) return false
  if (totalScore.value !== 100) return false
  return form.value.sections.some((s) => s.count > 0)
})

function typeLabel(t: string): string {
  return typeLabels[t] || t
}

onMounted(async () => {
  const res = await http.get('/exams')
  exams.value = res.data
})

async function createExam() {
  creating.value = true
  try {
    const sections = form.value.sections
      .filter((s) => s.count > 0)
      .map((s) => ({ question_type: s.type, question_count: s.count, score_per_question: s.score }))

    await http.post('/exams', {
      name: form.value.name,
      duration_minutes: form.value.durationMinutes,
      sections,
    })
    ElMessage.success('试卷创建成功')
    showCreate.value = false
    form.value.name = ''
    form.value.durationMinutes = 30
    form.value.sections = types.map((t) => ({ type: t, count: 0, score: 2 }))
    const res = await http.get('/exams')
    exams.value = res.data
  } finally {
    creating.value = false
  }
}
</script>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.section-tag { display: inline-block; margin-right: 8px; font-size: 12px; color: #606266; }
.section-row { display: flex; align-items: center; margin-bottom: 12px; }
.section-label { width: 80px; font-weight: 500; flex-shrink: 0; }
.section-fields { display: flex; align-items: center; gap: 4px; }
.sep { margin: 0 4px; color: #909399; font-size: 13px; }
.total-row { text-align: right; font-size: 15px; }
.total-warning { color: #e6a23c; font-size: 13px; }
</style>
