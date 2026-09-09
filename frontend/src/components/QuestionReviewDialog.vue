<template>
  <el-dialog v-model="visible" :title="stats ? '错题详情' : '题目详情'" width="760px" destroy-on-close>
    <el-skeleton v-if="loading" :rows="7" animated />
    <template v-else-if="question">
      <div class="question-meta">
        <el-tag size="small">{{ typeLabel(question.type) }}</el-tag>
        <span>题目 #{{ question.id }}</span>
        <span v-if="question.tags?.length" class="question-tags">{{ question.tags.join(' · ') }}</span>
      </div>

      <div class="question-content">{{ question.content }}</div>

      <div v-if="question.options?.length" class="options">
        <div
          v-for="(option, index) in question.options"
          :key="`${question.id}-${index}`"
          class="option-item"
          :class="{ 'correct-option': isCorrectOption(option, index) }"
        >
          <span class="option-letter">{{ String.fromCharCode(65 + index) }}.</span>
          <span>{{ option }}</span>
          <el-tag v-if="isCorrectOption(option, index)" type="success" size="small">正确答案</el-tag>
        </div>
      </div>

      <el-alert
        class="answer-alert"
        type="success"
        :closable="false"
        title="参考答案"
      >
        {{ formattedAnswer }}
      </el-alert>

      <div class="explanation-section">
        <div class="section-title">解析</div>
        <MdPreview v-if="question.explanation" :modelValue="question.explanation" />
        <el-empty v-else description="暂无解析" :image-size="50" />
      </div>

      <div v-if="stats" class="wrong-stats">
        <div class="section-title">错题记录</div>
        <div class="stats-grid">
          <div v-if="stats.wrong_count !== undefined"><span>错误次数</span><strong>{{ stats.wrong_count }} 次</strong></div>
          <div v-if="stats.streak !== undefined"><span>连续答对</span><strong>{{ stats.streak }} / 3</strong></div>
          <div v-if="stats.last_attempt !== undefined"><span>最近作答</span><strong>{{ formatTime(stats.last_attempt) }}</strong></div>
          <div v-if="stats.mastered !== undefined"><span>当前状态</span><el-tag :type="stats.mastered ? 'success' : 'danger'">{{ stats.mastered ? '已掌握' : '未掌握' }}</el-tag></div>
          <div v-if="stats.total_attempts !== undefined"><span>答题次数</span><strong>{{ stats.total_attempts }} 次</strong></div>
          <div v-if="stats.correct_rate !== undefined"><span>整体正确率</span><strong>{{ (stats.correct_rate * 100).toFixed(1) }}%</strong></div>
          <div v-if="stats.unique_users_wrong !== undefined"><span>错题用户数</span><strong>{{ stats.unique_users_wrong }} 人</strong></div>
        </div>
      </div>

      <SupplementSubmit :question-id="question.id" />
    </template>
    <el-empty v-else description="题目不存在或已删除" />
  </el-dialog>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { MdPreview } from 'md-editor-v3'
import 'md-editor-v3/lib/style.css'
import type { Question } from '../types'
import SupplementSubmit from './SupplementSubmit.vue'

export interface QuestionReviewStats {
  wrong_count?: number
  last_attempt?: string | null
  streak?: number
  mastered?: boolean
  total_attempts?: number
  correct_rate?: number
  unique_users_wrong?: number
}

const props = withDefaults(defineProps<{
  modelValue: boolean
  question: Question | null
  stats?: QuestionReviewStats | null
  loading?: boolean
}>(), {
  stats: null,
  loading: false,
})

const emit = defineEmits<{ (event: 'update:modelValue', value: boolean): void }>()
const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})

const typeLabels: Record<string, string> = {
  single: '单选题',
  multiple: '多选题',
  judge: '判断题',
  fill: '填空题',
  essay: '简答题',
}

function typeLabel(type: string): string {
  return typeLabels[type] || type
}

function answerValues(): string[] {
  if (!props.question) return []
  if (props.question.type !== 'multiple') return [props.question.answer]
  try {
    const parsed = JSON.parse(props.question.answer)
    if (Array.isArray(parsed)) return parsed.map(String)
  } catch {
    // Support legacy comma-separated multiple-choice answers.
  }
  return props.question.answer.split(/[,，]/).map((value) => value.trim()).filter(Boolean)
}

function normalize(value: string): string {
  return value.trim().toUpperCase()
}

function isCorrectOption(option: string, index: number): boolean {
  const letter = String.fromCharCode(65 + index)
  return answerValues().some((answer) => normalize(answer) === normalize(option) || normalize(answer) === letter)
}

const formattedAnswer = computed(() => {
  if (!props.question) return ''
  if (props.question.type === 'judge') {
    const answer = normalize(props.question.answer)
    if (['正确', '对', '√', 'T'].includes(answer)) return '正确'
    if (['错误', '错', '×', 'F'].includes(answer)) return '错误'
  }
  const values = answerValues()
  if (props.question.type !== 'multiple' || !props.question.options?.length) return values.join('；')
  return values.map((answer) => {
    const index = props.question?.options?.findIndex((option, optionIndex) =>
      normalize(option) === normalize(answer) || String.fromCharCode(65 + optionIndex) === normalize(answer),
    ) ?? -1
    return index >= 0 ? `${String.fromCharCode(65 + index)}. ${props.question?.options?.[index]}` : answer
  }).join('；')
})

function formatTime(value: string | null | undefined): string {
  if (!value) return '-'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN')
}
</script>

<style scoped>
.question-meta { display: flex; align-items: center; gap: 10px; color: var(--el-text-color-secondary); font-size: 13px; }
.question-tags { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.question-content { margin: 16px 0; font-size: 16px; line-height: 1.8; white-space: pre-wrap; color: var(--el-text-color-primary); }
.options { display: flex; flex-direction: column; gap: 8px; margin-bottom: 14px; }
.option-item { display: flex; align-items: center; gap: 8px; padding: 10px 12px; border: 1px solid var(--el-border-color-light); border-radius: 6px; line-height: 1.5; }
.option-item.correct-option { border-color: var(--el-color-success); background: var(--el-color-success-light-9); }
.option-letter { width: 22px; font-weight: 600; }
.option-item .el-tag { margin-left: auto; }
.answer-alert { margin-bottom: 16px; }
.explanation-section, .wrong-stats { margin-top: 16px; }
.section-title { margin-bottom: 8px; font-weight: 600; color: var(--el-text-color-primary); }
.stats-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; padding: 12px; background: var(--el-fill-color-light); border-radius: 6px; }
.stats-grid > div { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
.stats-grid span { color: var(--el-text-color-secondary); font-size: 12px; }
.stats-grid strong { font-size: 14px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
@media (max-width: 640px) { .stats-grid { grid-template-columns: repeat(2, 1fr); } }
</style>
