<template>
  <div>
    <div class="page-header">
      <h1>
        <el-button text @click="$router.push('/admin')">题库管理</el-button>
        <span> / {{ bankName }}</span>
      </h1>
    </div>

    <el-card style="margin-bottom:20px">
      <template #header>导入题目（到 {{ bankName }}）</template>
      <el-form :model="importForm" inline>
        <el-form-item label="组卷名称">
          <el-input v-model="importForm.examName" placeholder="留空仅导入题目" />
        </el-form-item>
        <el-form-item>
          <el-upload :http-request="handleImport" accept=".csv,.xlsx" :show-file-list="false">
            <el-button type="primary">选择 CSV / Excel 文件</el-button>
          </el-upload>
        </el-form-item>
      </el-form>
    </el-card>

    <el-button type="success" style="margin-bottom:12px" @click="openNew">新建题目</el-button>

    <el-table :data="questions" border stripe v-loading="loading">
      <el-table-column prop="id" label="ID" width="60" />
      <el-table-column prop="content" label="题干" min-width="300" show-overflow-tooltip />
      <el-table-column prop="type" label="题型" width="100" />
      <el-table-column prop="difficulty" label="难度" width="60" />
      <el-table-column label="操作" width="160">
        <template #default="{ row }">
          <el-button @click="openEdit(row)" size="small">编辑</el-button>
          <el-button @click="remove(row.id)" type="danger" size="small">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dialogVisible" :title="editingId ? '编辑题目' : '新建题目'" width="600px">
      <el-form :model="form" label-width="80px">
        <el-form-item label="题型">
          <el-select v-model="form.type">
            <el-option label="单选" value="single" />
            <el-option label="多选" value="multiple" />
            <el-option label="判断" value="judge" />
            <el-option label="填空" value="fill" />
            <el-option label="简答" value="essay" />
          </el-select>
        </el-form-item>
        <el-form-item label="题干">
          <el-input v-model="form.content" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item label="选项" v-if="form.type === 'single' || form.type === 'multiple'">
          <el-input v-model="form.optionsText" type="textarea" :rows="3" placeholder="每行一个选项" />
        </el-form-item>
        <el-form-item label="答案">
          <el-input v-model="form.answer" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="难度">
          <el-rate v-model="form.difficulty" :max="5" />
        </el-form-item>
        <el-form-item label="标签">
          <el-input v-model="form.tagsText" placeholder="逗号分隔" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="save" :loading="saving">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import http from '../../services/http'
import type { Question } from '../../types'
import { ElMessage } from 'element-plus'
import type { UploadProps } from 'element-plus'

const route = useRoute()
const bankId = Number(route.params.bankId)

const questions = ref<Question[]>([])
const bankName = ref('')
const loading = ref(false)
const dialogVisible = ref(false)
const editingId = ref<number | null>(null)
const saving = ref(false)

const form = reactive({
  type: 'single',
  content: '',
  optionsText: '',
  answer: '',
  difficulty: 1,
  tagsText: '',
})

const importForm = reactive({ examName: '' })

function resetForm() {
  editingId.value = null
  form.type = 'single'
  form.content = ''
  form.optionsText = ''
  form.answer = ''
  form.difficulty = 1
  form.tagsText = ''
}

async function fetchQuestions() {
  loading.value = true
  try {
    const [qRes, bankRes] = await Promise.all([
      http.get('/questions', { params: { bank_id: bankId } }),
      http.get(`/banks/${bankId}`),
    ])
    questions.value = qRes.data
    bankName.value = bankRes.data.name
  } finally {
    loading.value = false
  }
}

const handleImport: UploadProps['httpRequest'] = async (options) => {
  const fd = new FormData()
  fd.append('file', options.file as File)
  fd.append('bank_id', String(bankId))
  if (importForm.examName) {
    fd.append('exam_name', importForm.examName)
  }
  await http.post('/questions/import', fd)
  ElMessage.success('导入成功')
  importForm.examName = ''
  fetchQuestions()
}

function openNew() {
  resetForm()
  dialogVisible.value = true
}

function openEdit(row: Question) {
  editingId.value = row.id
  form.type = row.type
  form.content = row.content
  form.optionsText = (row.options || []).join('\n')
  form.answer = row.answer
  form.difficulty = row.difficulty
  form.tagsText = (row.tags || []).join(',')
  dialogVisible.value = true
}

async function save() {
  saving.value = true
  try {
    const body = {
      type: form.type,
      content: form.content,
      options: form.optionsText ? form.optionsText.split('\n').filter(Boolean) : null,
      answer: form.answer,
      score: 1,
      difficulty: form.difficulty,
      tags: form.tagsText ? form.tagsText.split(',').map((t: string) => t.trim()).filter(Boolean) : [],
      bank_id: bankId,
    }
    if (editingId.value) {
      await http.put(`/questions/${editingId.value}`, body)
    } else {
      await http.post('/questions', body)
    }
    dialogVisible.value = false
    ElMessage.success('已保存')
    fetchQuestions()
  } finally {
    saving.value = false
  }
}

async function remove(id: number) {
  await http.delete(`/questions/${id}`)
  ElMessage.success('已删除')
  fetchQuestions()
}

onMounted(fetchQuestions)
</script>

<style scoped>
.page-header h1 { display: flex; align-items: center; gap: 4px; font-size: 20px; }
</style>
