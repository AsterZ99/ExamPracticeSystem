<template>
  <div class="supplement-submit">
    <el-divider />
    <div class="supplement-header">
      <span class="supplement-title">知识补充</span>
      <el-tooltip content="提交本题相关知识点的补充说明，管理员审批后更新解析" placement="top">
        <el-button text type="primary" size="small" @click="showForm = !showForm">
          {{ showForm ? '收起' : '补充知识' }}
        </el-button>
      </el-tooltip>
    </div>
    <div v-if="showForm" class="supplement-form">
      <el-input
        v-model="content"
        type="textarea"
        :rows="3"
        placeholder="输入知识点补充内容..."
        :disabled="submitting"
      />
      <div class="supplement-form-actions">
        <el-button type="primary" size="small" @click="submit" :loading="submitting" :disabled="!content.trim()">提交</el-button>
      </div>
    </div>
    <div v-if="submitted" class="supplement-success">
      <el-alert type="success" :closable="false" show-icon>已提交，等待管理员审批</el-alert>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import http from '../services/http'

const props = defineProps<{ questionId: number }>()

const content = ref('')
const submitting = ref(false)
const showForm = ref(false)
const submitted = ref(false)

async function submit() {
  if (!content.value.trim()) return
  submitting.value = true
  try {
    await http.post(`/questions/${props.questionId}/supplements`, { content: content.value.trim() })
    content.value = ''
    showForm.value = false
    submitted.value = true
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.supplement-submit { margin-top: 16px; }
.supplement-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.supplement-title { font-size: 14px; font-weight: 600; color: #303133; }
.supplement-form { margin-bottom: 8px; }
.supplement-form-actions { display: flex; justify-content: flex-end; margin-top: 8px; }
.supplement-success { margin-top: 8px; }
</style>
