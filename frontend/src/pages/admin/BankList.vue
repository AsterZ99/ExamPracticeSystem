<template>
  <div class="bank-list-page">
    <h1>题库管理</h1>
    <el-button type="primary" style="margin-bottom:12px" @click="openCreate">新建题库</el-button>

    <el-table :data="banks" border stripe v-loading="loading">
      <el-table-column prop="id" label="编号" width="60" />
      <el-table-column prop="name" label="题库名称" min-width="200" />
      <el-table-column prop="description" label="描述" min-width="300" show-overflow-tooltip />
      <el-table-column label="操作" width="240">
        <template #default="{ row }">
          <el-button type="primary" size="small" @click="$router.push(`/admin/banks/${row.id}/questions`)">管理题目</el-button>
          <el-button size="small" @click="openEdit(row)">编辑</el-button>
          <el-button size="small" type="danger" @click="remove(row.id)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dialogVisible" :title="editingId ? '编辑题库' : '新建题库'" width="400px">
      <el-form :model="form" label-width="80px">
        <el-form-item label="名称">
          <el-input v-model="form.name" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="form.description" type="textarea" :rows="2" />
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
import { ref, onMounted } from 'vue'
import http from '../../services/http'
import type { QuestionBank } from '../../types'
import { ElMessage } from 'element-plus'

const banks = ref<QuestionBank[]>([])
const loading = ref(false)
const dialogVisible = ref(false)
const editingId = ref<number | null>(null)
const saving = ref(false)
const form = ref({ name: '', description: '' })

async function fetchBanks() {
  loading.value = true
  try {
    const res = await http.get('/banks')
    banks.value = res.data
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editingId.value = null
  form.value = { name: '', description: '' }
  dialogVisible.value = true
}

function openEdit(row: QuestionBank) {
  editingId.value = row.id
  form.value = { name: row.name, description: row.description }
  dialogVisible.value = true
}

async function save() {
  saving.value = true
  try {
    if (editingId.value) {
      await http.put(`/banks/${editingId.value}`, form.value)
    } else {
      await http.post('/banks', form.value)
    }
    dialogVisible.value = false
    ElMessage.success('已保存')
    fetchBanks()
  } finally {
    saving.value = false
  }
}

async function remove(id: number) {
  await http.delete(`/banks/${id}`)
  ElMessage.success('已删除')
  fetchBanks()
}

onMounted(fetchBanks)
</script>

<style scoped>
.bank-list-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
</style>
