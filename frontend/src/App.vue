<template>
  <div id="app">
    <el-container v-if="store.token">
      <el-header class="app-header">
        <div class="header-inner">
          <el-menu mode="horizontal" router :default-active="activeMenu" class="nav-menu">
            <el-menu-item index="/">首页</el-menu-item>
            <el-menu-item index="/exams">考试模式</el-menu-item>
            <el-menu-item index="/practice">练习模式</el-menu-item>
            <el-menu-item index="/browse">背题模式</el-menu-item>
            <el-menu-item index="/dashboard">个人看板</el-menu-item>
            <el-menu-item index="/wrongs">错题本</el-menu-item>
            <el-menu-item index="/rankings">排行榜</el-menu-item>
            <el-menu-item index="/analysis">学情分析</el-menu-item>
              <el-sub-menu index="/admin" v-if="store.user?.role === 'admin'">
                <template #title>后台管理</template>
                <el-menu-item-group title="题库与用户">
                  <el-menu-item index="/admin">题库管理</el-menu-item>
                  <el-menu-item index="/admin/users">用户管理</el-menu-item>
                  <el-menu-item index="/admin/supplements">
                    <span class="admin-menu-item-label">知识审批</span>
                    <span v-if="pendingSupplementCount > 0" class="admin-menu-count">
                      {{ pendingSupplementCount > 99 ? '99+' : pendingSupplementCount }}
                    </span>
                  </el-menu-item>
                </el-menu-item-group>
                <el-menu-item-group title="AI 能力">
                  <el-menu-item index="/admin/source-library">AI 资料库</el-menu-item>
                  <el-menu-item index="/admin/ai-review">AI 审核</el-menu-item>
                  <el-menu-item index="/admin/mcp-access">MCP 访问</el-menu-item>
                </el-menu-item-group>
                <el-menu-item-group title="运维">
                  <el-menu-item index="/admin/dashboard">数据看板</el-menu-item>
                  <el-menu-item index="/admin/health">系统健康</el-menu-item>
                  <el-menu-item index="/admin/database">数据库维护</el-menu-item>
                  <el-menu-item index="/admin/announcements">系统公告</el-menu-item>
                  <el-menu-item index="/admin/feedback">
                    <span class="admin-menu-item-label">反馈处理</span>
                    <span v-if="pendingFeedbackCount > 0" class="admin-menu-count">
                      {{ pendingFeedbackCount > 99 ? '99+' : pendingFeedbackCount }}
                    </span>
                  </el-menu-item>
                </el-menu-item-group>
              </el-sub-menu>
          </el-menu>
          <div class="header-tools">
            <div class="theme-switcher">
              <el-segmented size="small" :model-value="themeStore.theme" :options="themeOptions" @change="themeStore.setTheme" />
            </div>
            <div class="notification-center">
              <NotificationCenter v-if="store.user" />
            </div>
            <div class="user-info">
              <el-dropdown trigger="click">
                <span class="user-dropdown">
                  <el-avatar :size="28">{{ store.user?.username?.charAt(0).toUpperCase() }}</el-avatar>
                  <span class="username">{{ store.user?.username }}</span>
                </span>
                <template #dropdown>
                  <el-dropdown-item @click="showPassword = true">修改密码</el-dropdown-item>
                  <el-dropdown-item @click="goChangelog">更新日志</el-dropdown-item>
                  <el-dropdown-item @click="goFeedback">需求反馈</el-dropdown-item>
                  <el-dropdown-item divided @click="handleLogout">退出登录</el-dropdown-item>
                </template>
              </el-dropdown>
            </div>
          </div>
        </div>
      </el-header>
      <el-main>
        <router-view v-slot="{ Component }">
          <transition name="page-fade" mode="out-in">
            <component :is="Component" :key="route.path" />
          </transition>
        </router-view>
      </el-main>
    </el-container>
    <router-view v-else v-slot="{ Component }">
      <transition name="page-fade" mode="out-in">
        <component :is="Component" :key="route.path" />
      </transition>
    </router-view>
    <el-dialog v-model="showPassword" :title="mustChangePassword ? '首次登录请修改密码' : '修改密码'" width="400px" :close-on-click-modal="!mustChangePassword" :close-on-press-escape="!mustChangePassword" :show-close="!mustChangePassword">
      <el-alert v-if="mustChangePassword" title="为保障账号安全，请先修改初始密码。" type="warning" :closable="false" show-icon style="margin-bottom:12px" />
      <el-form :model="pwForm" label-width="100px" @submit.prevent="changePassword">
        <el-form-item label="旧密码">
          <el-input v-model="pwForm.oldPassword" type="password" show-password />
        </el-form-item>
        <el-form-item label="新密码">
          <el-input v-model="pwForm.newPassword" type="password" show-password />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button v-if="!mustChangePassword" @click="showPassword = false">取消</el-button>
        <el-button type="primary" @click="changePassword" :loading="pwLoading" :disabled="!pwForm.oldPassword || !pwForm.newPassword">确认修改</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted, onUnmounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useUserStore } from './store/user'
import { useThemeStore } from './store/theme'
import type { Theme } from './store/theme'
import http from './services/http'
import { ElMessage } from 'element-plus'
import NotificationCenter from './components/NotificationCenter.vue'

const store = useUserStore()
const themeStore = useThemeStore()
const route = useRoute()
const router = useRouter()

const themeOptions: { label: string; value: Theme }[] = [
  { label: '白天', value: 'light' },
  { label: '黑夜', value: 'dark' },
  { label: '护眼', value: 'eyecare' },
]

// 顶栏高亮跟随当前路由：直接访问/刷新页面时也能命中对应入口。
// 子页面（答题、练习会话、题库下题目等）归属到其一级入口；不在菜单里的路由不高亮。
const activeMenu = computed(() => {
  const path = route.path
  if (path === '/' || path === '/exams' || path === '/practice' || path === '/browse'
    || path === '/dashboard' || path === '/wrongs' || path === '/rankings' || path === '/analysis') {
    return path
  }
  if (path.startsWith('/exams/')) return '/exams'
  if (path.startsWith('/practice/')) return '/practice'
  if (path.startsWith('/browse/')) return '/browse'
  if (path === '/admin' || path.startsWith('/admin/banks')) return '/admin'
  if (path.startsWith('/admin/')) return path
  return ''
})

const showPassword = ref(false)
const pwLoading = ref(false)
const pwForm = reactive({ oldPassword: '', newPassword: '' })
const mustChangePassword = computed(() => store.user?.must_change_password === true)
const pendingSupplementCount = ref(0)
const pendingFeedbackCount = ref(0)
let pendingSupplementTimer: number | undefined

async function refreshPendingSupplementCount() {
  if (store.user?.role !== 'admin' || store.user?.must_change_password) {
    pendingSupplementCount.value = 0
    pendingFeedbackCount.value = 0
    return
  }
  try {
    const [supplementRes, feedbackRes] = await Promise.all([
      http.get<{ count: number }>('/admin/supplements/pending-count'),
      http.get<{ count: number }>('/feedback/pending-count'),
    ])
    pendingSupplementCount.value = supplementRes.data.count
    pendingFeedbackCount.value = feedbackRes.data.count
  } catch {
    // The shared HTTP interceptor reports request failures; keep the last count.
  }
}

watch(() => [store.user?.role, store.user?.must_change_password] as const, ([role, mustChange]) => {
  if (pendingSupplementTimer !== undefined) {
    window.clearInterval(pendingSupplementTimer)
    pendingSupplementTimer = undefined
  }
  if (role === 'admin' && !mustChange) {
    void refreshPendingSupplementCount()
    pendingSupplementTimer = window.setInterval(() => {
      void refreshPendingSupplementCount()
    }, 30000)
  } else {
    pendingSupplementCount.value = 0
    pendingFeedbackCount.value = 0
  }
}, { immediate: true })

watch(mustChangePassword, (required) => {
  if (required) showPassword.value = true
}, { immediate: true })

async function changePassword() {
  pwLoading.value = true
  try {
    const res = await http.put<{ access_token: string; refresh_token: string }>('/users/me/password', {
      old_password: pwForm.oldPassword,
      new_password: pwForm.newPassword,
    })
    store.setTokens(res.data.access_token, res.data.refresh_token)
    ElMessage.success('密码已修改')
    if (store.user) store.user.must_change_password = false
    showPassword.value = false
    pwForm.oldPassword = ''
    pwForm.newPassword = ''
  } finally {
    pwLoading.value = false
  }
}

onMounted(() => {
  // The router guard hydrates authenticated pages before mounting. Avoid a
  // second /users/me request on the initial home-page load.
  if (store.token && !store.user) {
    store.fetchMe().catch(() => {
      store.logout()
      router.push('/login')
    })
  }
})

onUnmounted(() => {
  if (pendingSupplementTimer !== undefined) window.clearInterval(pendingSupplementTimer)
})

function handleLogout() {
  store.logout()
  router.push('/login')
}

function goChangelog() {
  router.push('/changelog')
}

function goFeedback() {
  router.push('/feedback')
}
</script>

<style>
@import 'element-plus/theme-chalk/dark/css-vars.css';

.app-header { height: auto !important; min-height: 60px; padding: 0 20px; overflow: visible; position: sticky; top: 0; z-index: 10; background: var(--bg-header); border-bottom: 1px solid var(--border-color-lighter); box-shadow: var(--shadow-sm); }
/* 路由切换：轻量淡入上移（prefers-reduced-motion 下由 tokens.css 全局归零）。 */
.page-fade-enter-active, .page-fade-leave-active { transition: opacity 150ms ease, transform 150ms ease; }
.page-fade-enter-from { opacity: 0; transform: translateY(4px); }
.page-fade-leave-to { opacity: 0; }
.header-inner { display: grid; grid-template-columns: minmax(0, 1fr) auto; grid-template-areas: 'nav tools'; align-items: center; gap: 8px; min-width: 0; min-height: 60px; }
.nav-menu { grid-area: nav; min-width: 0; max-width: 100%; overflow-x: auto; overflow-y: hidden; border-bottom: none !important; white-space: nowrap; }
.nav-menu > .el-menu-item, .nav-menu > .el-sub-menu { flex-shrink: 0; }
.header-tools { grid-area: tools; display: flex; align-items: center; gap: 10px; min-width: 0; flex-shrink: 0; }
.theme-switcher { flex: 0 0 auto; }
.notification-center { display: flex; align-items: center; justify-content: center; flex: 0 0 40px; width: 40px; min-width: 40px; }
.user-info { flex: 0 1 auto; min-width: 0; margin-left: 2px; }
.el-menu-item { position: relative; }
.admin-menu-item-label { display: block; min-width: 0; padding-right: 28px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.admin-menu-count { position: absolute; top: 50%; right: 12px; z-index: 1; min-width: 18px; height: 18px; padding: 0 4px; border: 2px solid var(--el-menu-bg-color, var(--el-bg-color-overlay)); border-radius: var(--radius-pill); background: var(--el-color-danger); color: var(--on-accent); font-size: var(--fs-xs); font-weight: 700; line-height: 14px; text-align: center; transform: translateY(-50%); box-sizing: border-box; }
.user-dropdown { display: flex; align-items: center; gap: 8px; cursor: pointer; }
.username { display: block; max-width: 120px; overflow: hidden; font-size: var(--fs-sm); color: var(--el-text-color-primary); text-overflow: ellipsis; white-space: nowrap; }

@media (max-width: 1120px) {
  .app-header { padding: 8px 12px; }
  .header-inner { grid-template-columns: minmax(0, 1fr); grid-template-areas: 'tools' 'nav'; gap: 6px; }
  .header-tools { justify-content: flex-end; min-height: 36px; }
  .nav-menu { width: 100%; }
}

@media (max-width: 560px) {
  .theme-switcher .el-segmented { max-width: 150px; }
  .username { max-width: 72px; }
}

/* 管理员子菜单弹层：分组标题对齐（横向弹层 .el-menu-item 左右 10px，群组标题默认 20px 左内边距） */
.el-menu--popup .el-menu-item-group__title { padding: 7px 0 7px 10px; }
.el-menu--popup { max-height: calc(100vh - 80px); overflow-y: auto; }

/* 暗色 / 护眼的颜色、字号、圆角逐组件补丁已全部迁至 src/styles/tokens.css 的 token 层，此处不再保留主题色值。 */
</style>
