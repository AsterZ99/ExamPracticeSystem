<template>
  <div class="admin-announcements-page">
    <div class="page-header">
      <div>
        <h1>系统公告</h1>
        <p>发布面向所有登录用户的系统更新、维护和使用说明。</p>
      </div>
    </div>

    <el-card class="publish-card" shadow="never">
      <template #header>发布公告</template>
      <el-form label-width="90px" @submit.prevent="publish">
        <el-form-item label="标题" required>
          <el-input v-model="form.title" maxlength="200" show-word-limit placeholder="例如：系统更新说明" />
        </el-form-item>
        <el-form-item label="级别">
          <el-select v-model="form.level" style="width: 180px">
            <el-option label="普通" value="info" />
            <el-option label="成功" value="success" />
            <el-option label="提醒" value="warning" />
            <el-option label="重要" value="danger" />
          </el-select>
        </el-form-item>
        <el-form-item label="内容" required>
          <el-input v-model="form.content" type="textarea" :rows="5" maxlength="10000" show-word-limit placeholder="请输入公告内容" />
        </el-form-item>
        <el-form-item label="失效时间">
          <el-date-picker
            v-model="expiresAt"
            type="datetime"
            format="YYYY-MM-DD HH:mm:ss"
            value-format="YYYY-MM-DD HH:mm:ss"
            clearable
            placeholder="不设置则长期有效"
          />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="publishing" :disabled="!form.title.trim() || !form.content.trim()" @click="publish">
            发布公告
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card shadow="never">
      <template #header>已发布公告</template>
      <el-table :data="announcements" border stripe v-loading="loading" empty-text="暂无公告">
        <el-table-column prop="title" label="标题" min-width="180" />
        <el-table-column prop="level" label="级别" width="90">
          <template #default="{ row }">
            <el-tag :type="row.level">{{ levelLabel(row.level) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="content" label="内容" min-width="320" show-overflow-tooltip />
        <el-table-column prop="published_at" label="发布时间" width="180">
          <template #default="{ row }">{{ formatTime(row.published_at) }}</template>
        </el-table-column>
        <el-table-column prop="expires_at" label="失效时间" width="180">
          <template #default="{ row }">{{ row.expires_at ? formatTime(row.expires_at) : '长期有效' }}</template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import http from '../../services/http'
import { formatBeijingDateTime } from '../../utils/time'

interface Announcement {
  id: number
  title: string
  content: string
  level: 'info' | 'success' | 'warning' | 'danger'
  published_at: string
  expires_at: string | null
  created_by: number | null
  created_by_name: string | null
}

const announcements = ref<Announcement[]>([])
const loading = ref(false)
const publishing = ref(false)
const expiresAt = ref<string | null>(null)
const form = reactive({
  title: '',
  content: '',
  level: 'info' as Announcement['level'],
})

const levelLabels: Record<Announcement['level'], string> = {
  info: '普通',
  success: '成功',
  warning: '提醒',
  danger: '重要',
}

function levelLabel(level: Announcement['level']): string {
  return levelLabels[level] || level
}

const formatTime = formatBeijingDateTime

async function fetchAnnouncements() {
  loading.value = true
  try {
    const res = await http.get<Announcement[]>('/admin/announcements')
    announcements.value = res.data
  } finally {
    loading.value = false
  }
}

async function publish() {
  if (!form.title.trim() || !form.content.trim()) return
  publishing.value = true
  try {
    await http.post('/admin/announcements', {
      title: form.title.trim(),
      content: form.content.trim(),
      level: form.level,
      // The picker value is a Beijing wall-clock time.  Make the timezone
      // explicit so the browser's local timezone cannot shift the deadline.
      expires_at: expiresAt.value ? `${expiresAt.value}+08:00` : null,
    })
    ElMessage.success('公告已发布')
    form.title = ''
    form.content = ''
    form.level = 'info'
    expiresAt.value = null
    await fetchAnnouncements()
  } finally {
    publishing.value = false
  }
}

onMounted(fetchAnnouncements)
</script>

<style scoped>
.admin-announcements-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.page-header { margin-bottom: 16px; }
.page-header h1 { margin: 0 0 6px; }
.page-header p { margin: 0; color: var(--el-text-color-secondary); }
.publish-card { margin-bottom: 16px; }
</style>
