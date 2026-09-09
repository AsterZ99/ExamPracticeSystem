<template>
  <div class="bank-list-page">
    <h1>题库管理</h1>
    <div class="toolbar">
      <el-button type="primary" @click="openCreate">新建题库</el-button>
      <el-button type="success" :loading="settingsSaving" :disabled="!banks.length" @click="saveSettings">保存顺序和默认题库</el-button>
    </div>
    <el-alert
      title="可用上移/下移调整题库在所有选择器中的默认顺序；默认题库会作为练习、背题、组卷和统计筛选的初始选择。"
      type="info"
      :closable="false"
      style="margin-bottom:12px"
    />

    <el-table :data="banks" row-key="id" border stripe v-loading="loading">
      <el-table-column prop="id" label="编号" width="60" />
      <el-table-column label="顺序" width="130">
        <template #default="{ row, $index }">
          <el-button-group>
            <el-button size="small" :disabled="$index === 0" @click="moveBank(row.id, -1)">上移</el-button>
            <el-button size="small" :disabled="$index === banks.length - 1" @click="moveBank(row.id, 1)">下移</el-button>
          </el-button-group>
        </template>
      </el-table-column>
      <el-table-column prop="name" label="题库名称" min-width="200" />
      <el-table-column label="默认题库" width="130">
        <template #default="{ row }">
          <el-tag v-if="row.id === defaultBankId" type="success">当前默认</el-tag>
          <el-button v-else link type="primary" @click="defaultBankId = row.id">设为默认</el-button>
        </template>
      </el-table-column>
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
const settingsSaving = ref(false)
const defaultBankId = ref<number | null>(null)
const dialogVisible = ref(false)
const editingId = ref<number | null>(null)
const saving = ref(false)
const form = ref({ name: '', description: '' })

async function fetchBanks() {
  loading.value = true
  try {
    const res = await http.get<QuestionBank[]>('/banks')
    banks.value = res.data
    defaultBankId.value = banks.value.find((bank) => bank.is_default)?.id ?? null
  } finally {
    loading.value = false
  }
}

function moveBank(id: number, direction: -1 | 1) {
  const index = banks.value.findIndex((bank) => bank.id === id)
  const target = index + direction
  if (index < 0 || target < 0 || target >= banks.value.length) return
  const next = [...banks.value]
  const [moved] = next.splice(index, 1)
  next.splice(target, 0, moved)
  banks.value = next
}

async function saveSettings() {
  settingsSaving.value = true
  try {
    const res = await http.put<QuestionBank[]>('/banks/settings', {
      bank_order: banks.value.map((bank) => bank.id),
      default_bank_id: defaultBankId.value,
    })
    banks.value = res.data
    defaultBankId.value = banks.value.find((bank) => bank.is_default)?.id ?? null
    ElMessage.success('题库顺序和默认题库已保存')
  } finally {
    settingsSaving.value = false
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
    await fetchBanks()
  } finally {
    saving.value = false
  }
}

async function remove(id: number) {
  await http.delete(`/banks/${id}`)
  ElMessage.success('已删除')
  await fetchBanks()
}

onMounted(fetchBanks)
</script>

<style scoped>
.bank-list-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.toolbar { display: flex; gap: 10px; margin-bottom: 12px; }
</style>
