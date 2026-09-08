<template>
  <el-popover
    placement="bottom-end"
    :width="390"
    trigger="click"
    @show="loadFeed"
  >
    <template #reference>
      <el-badge :value="unreadCount" :hidden="unreadCount === 0" :max="99" class="notification-badge">
        <el-button text class="notification-button" aria-label="通知">
          <span class="notification-icon">🔔</span>
        </el-button>
      </el-badge>
    </template>

    <div class="notification-panel">
      <div class="notification-header">
        <span>通知</span>
        <el-button text size="small" :disabled="unreadCount === 0" @click="markAllRead">全部已读</el-button>
      </div>

      <div v-if="loading" class="notification-loading">
        <el-skeleton :rows="3" animated />
      </div>
      <el-empty v-else-if="items.length === 0" description="暂无通知" :image-size="60" />
      <div v-else class="notification-list">
        <button
          v-for="item in items"
          :key="`${item.kind}-${item.id}`"
          type="button"
          class="notification-item"
          :class="{ unread: !item.read }"
          @click="openItem(item)"
        >
          <div class="notification-item-top">
            <el-tag size="small" :type="item.kind === 'announcement' ? (item.level || 'info') : 'primary'">
              {{ item.kind === 'announcement' ? '公告' : '通知' }}
            </el-tag>
            <span class="notification-time">{{ formatTime(item.created_at) }}</span>
            <span v-if="!item.read" class="unread-dot" />
          </div>
          <div class="notification-title">{{ item.title }}</div>
          <div class="notification-content">{{ item.content }}</div>
        </button>
      </div>
    </div>
  </el-popover>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import http from '../services/http'
import type { NotificationFeed, NotificationFeedItem } from '../types'

const router = useRouter()
const items = ref<NotificationFeedItem[]>([])
const unreadCount = ref(0)
const loading = ref(false)

async function loadFeed() {
  loading.value = true
  try {
    const res = await http.get<NotificationFeed>('/notifications/feed', { params: { limit: 20 } })
    items.value = res.data.items
    unreadCount.value = res.data.unread_count
  } finally {
    loading.value = false
  }
}

async function markAllRead() {
  if (unreadCount.value === 0) return
  await http.post('/notifications/read-all')
  await loadFeed()
}

async function openItem(item: NotificationFeedItem) {
  if (!item.read) {
    if (item.kind === 'announcement') {
      await http.post(`/announcements/${item.id}/read`)
    } else {
      await http.post(`/notifications/${item.id}/read`)
    }
    item.read = true
    unreadCount.value = Math.max(0, unreadCount.value - 1)
  }
  if (item.link) await router.push(item.link)
}

function formatTime(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

onMounted(loadFeed)
</script>

<style scoped>
.notification-badge { display: inline-flex; margin-right: 8px; }
.notification-button { padding: 8px; font-size: 20px; }
.notification-icon { line-height: 1; }
.notification-panel { max-height: 520px; overflow-y: auto; }
.notification-header { display: flex; align-items: center; justify-content: space-between; font-weight: 600; margin-bottom: 8px; }
.notification-loading { padding: 8px; }
.notification-list { display: flex; flex-direction: column; gap: 4px; }
.notification-item { width: 100%; padding: 9px 8px; border: 0; border-radius: 6px; background: transparent; color: var(--el-text-color-primary); text-align: left; cursor: pointer; }
.notification-item:hover { background: var(--el-fill-color-light); }
.notification-item.unread { background: var(--el-color-primary-light-9); }
.notification-item-top { display: flex; align-items: center; gap: 8px; }
.notification-time { color: var(--el-text-color-secondary); font-size: 12px; margin-left: auto; }
.unread-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--el-color-danger); flex-shrink: 0; }
.notification-title { margin-top: 6px; font-weight: 600; }
.notification-content { margin-top: 3px; color: var(--el-text-color-secondary); font-size: 13px; line-height: 1.5; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden; }
</style>
