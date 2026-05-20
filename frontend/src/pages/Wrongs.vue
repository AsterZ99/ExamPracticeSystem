<template>
  <div>
    <h1>错题本</h1>
    <el-table :data="questions" border stripe v-if="questions.length">
      <el-table-column prop="id" label="ID" width="80" />
      <el-table-column prop="content" label="题干" min-width="300" show-overflow-tooltip />
      <el-table-column prop="type" label="题型" width="100" />
      <el-table-column prop="answer" label="正确答案" width="200" show-overflow-tooltip />
      <el-table-column label="操作" width="120">
        <template #default="{ row }">
          <el-button @click="remove(row.id)" type="danger" size="small">移除</el-button>
        </template>
      </el-table-column>
    </el-table>
    <el-empty v-else description="暂无错题，继续加油！" />
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useUserStore } from '../store/user'
import http from '../services/http'
import type { Question } from '../types'
import { ElMessage } from 'element-plus'

const store = useUserStore()
const questions = ref<Question[]>([])

onMounted(async () => {
  if (!store.user) return
  const res = await http.get(`/users/${store.user.id}/wrongs`)
  questions.value = res.data
})

async function remove(questionId: number) {
  if (!store.user) return
  await http.delete(`/users/${store.user.id}/wrongs/${questionId}`)
  questions.value = questions.value.filter((q) => q.id !== questionId)
  ElMessage.success('已移除')
}
</script>
