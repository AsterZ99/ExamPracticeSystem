<template>
  <el-card style="max-width:600px;margin:40px auto">
    <template #header><h2>背题模式</h2></template>
    <el-form label-width="100px">
      <el-form-item label="题库">
        <el-select v-model="bankId" placeholder="全部题库" clearable style="width:100%">
          <el-option v-for="b in banks" :key="b.id" :label="b.name" :value="b.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="题型">
        <el-checkbox-group v-model="selectedTypes">
          <el-checkbox label="single">单选</el-checkbox>
          <el-checkbox label="multiple">多选</el-checkbox>
          <el-checkbox label="judge">判断</el-checkbox>
          <el-checkbox label="fill">填空</el-checkbox>
          <el-checkbox label="essay">简答</el-checkbox>
        </el-checkbox-group>
      </el-form-item>
      <el-form-item label="题目数">
        <el-slider v-model="limit" :max="200" :min="1" />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" @click="start" :disabled="selectedTypes.length === 0" style="width:100%">开始背题</el-button>
      </el-form-item>
    </el-form>
  </el-card>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import http from '../services/http'

const router = useRouter()
const banks = ref<{ id: number; name: string }[]>([])
const bankId = ref<number | undefined>()
const selectedTypes = ref<string[]>(['single', 'multiple', 'judge', 'fill', 'essay'])
const limit = ref(50)

onMounted(async () => {
  const res = await http.get('/banks')
  banks.value = res.data
})

function start() {
  const params: Record<string, string> = {}
  if (bankId.value) params.bank_id = String(bankId.value)
  if (selectedTypes.value.length) params.types = selectedTypes.value.join(',')
  params.limit = String(limit.value)
  router.push({ path: '/browse/session', query: params })
}
</script>
