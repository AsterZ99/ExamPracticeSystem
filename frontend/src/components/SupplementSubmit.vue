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
      <div v-if="isEditing" class="supplement-editing-hint">正在编辑已有知识补充，提交后将重新进入审批</div>
      <div class="supplement-hint">请尽量标明原文，支持 Markdown 格式</div>
      <MdEditor v-model="content" :style="{ minHeight: '180px' }" />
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
import { ref, watch } from 'vue'
import { MdEditor } from 'md-editor-v3'
import 'md-editor-v3/lib/style.css'
import http from '../services/http'

const props = defineProps<{ questionId: number }>()

const content = ref('')
const submitting = ref(false)
const showForm = ref(false)
const submitted = ref(false)
const isEditing = ref(false)

watch(showForm, async (val) => {
  if (val) {
    submitted.value = false
    try {
      const res = await http.get(`/questions/${props.questionId}/my-supplement`)
      if (res.data && res.data.content) {
        content.value = res.data.content
        isEditing.value = true
      } else {
        isEditing.value = false
      }
    } catch {
      isEditing.value = false
    }
  }
})

watch(() => props.questionId, () => {
  content.value = ''
  showForm.value = false
  submitted.value = false
  isEditing.value = false
})

async function submit() {
  if (!content.value.trim()) return
  submitting.value = true
  try {
    await http.post(`/questions/${props.questionId}/supplements`, { content: content.value.trim() })
    content.value = ''
    showForm.value = false
    submitted.value = true
    isEditing.value = false
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.supplement-submit { margin-top: 16px; }
.supplement-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.supplement-title { font-size: 14px; font-weight: 600; color: var(--el-text-color-primary); }
.supplement-hint { font-size: 12px; color: var(--el-text-color-placeholder); margin-bottom: 6px; }
.supplement-editing-hint { font-size: 12px; color: var(--el-color-warning); margin-bottom: 4px; }
.supplement-form { margin-bottom: 8px; }
.supplement-form-actions { display: flex; justify-content: flex-end; margin-top: 8px; }
.supplement-success { margin-top: 8px; }
</style>
