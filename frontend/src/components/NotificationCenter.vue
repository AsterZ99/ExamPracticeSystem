<template>
  <el-popover
    placement="bottom-end"
    :width="390"
    trigger="click"
    popper-class="notification-popover"
    @show="loadFeed"
  >
    <template #reference>
      <span class="notification-trigger" :aria-label="unreadCount ? `通知，${unreadCount} 条未读` : '通知'">
        <el-button text class="notification-button" aria-label="通知">
          <el-icon :size="20" class="notification-icon"><Bell /></el-icon>
        </el-button>
        <span v-if="unreadCount > 0" class="notification-count" aria-hidden="true">
          {{ unreadCount > 99 ? '99+' : unreadCount }}
        </span>
      </span>
    </template>

    <div class="notification-panel">
      <div class="notification-header">
        <span>通知</span>
        <el-button
          text
          type="primary"
          size="small"
          :loading="markingAll"
          :disabled="unreadCount === 0 || markingAll"
          @click="markAllRead"
        >
          一键已读
        </el-button>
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
import { Bell } from '@element-plus/icons-vue'
import http from '../services/http'
import { formatBeijingShortTime } from '../utils/time'
import type { NotificationFeed, NotificationFeedItem } from '../types'

const router = useRouter()
const items = ref<NotificationFeedItem[]>([])
const unreadCount = ref(0)
const loading = ref(false)
const markingAll = ref(false)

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
  if (unreadCount.value === 0 || markingAll.value) return
  markingAll.value = true
  try {
    await http.post('/notifications/read-all')
    items.value = items.value.map((item) => ({ ...item, read: true }))
    unreadCount.value = 0
    await loadFeed()
  } finally {
    markingAll.value = false
  }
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

const formatTime = formatBeijingShortTime

onMounted(loadFeed)
</script>

<style scoped>
.notification-trigger { position: relative; display: inline-flex; width: 40px; height: 36px; align-items: center; justify-content: center; flex: 0 0 40px; }
.notification-button { width: 36px; height: 36px; padding: 0; }
.notification-count { position: absolute; top: -2px; right: 0; z-index: 1; min-width: 18px; max-width: 100%; height: 18px; padding: 0 4px; border: 2px solid var(--el-bg-color); border-radius: 10px; background: var(--el-color-danger); color: var(--on-accent); font-size: 11px; font-weight: 700; line-height: 14px; text-align: center; white-space: nowrap; pointer-events: none; box-sizing: border-box; }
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

<style>
.notification-popover { max-width: calc(100vw - 24px) !important; }
</style>
