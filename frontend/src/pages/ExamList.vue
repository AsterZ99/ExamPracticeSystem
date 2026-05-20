<template>
  <div>
    <h1>组卷列表</h1>
    <el-table :data="exams" border stripe>
      <el-table-column prop="id" label="ID" width="80" />
      <el-table-column prop="name" label="名称" />
      <el-table-column prop="create_time" label="创建时间" />
      <el-table-column label="操作" width="200">
        <template #default="{ row }">
          <el-button @click="$router.push(`/exams/${row.id}`)" type="primary" size="small">开始练习</el-button>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import http from '../services/http'
import type { Exam } from '../types'

const exams = ref<Exam[]>([])

onMounted(async () => {
  const res = await http.get('/exams')
  exams.value = res.data
})
</script>
