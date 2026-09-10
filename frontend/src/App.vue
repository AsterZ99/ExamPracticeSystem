<template>
  <div id="app">
    <el-container v-if="store.token">
      <el-header>
        <div class="header-inner">
          <el-menu mode="horizontal" router class="nav-menu">
            <el-menu-item index="/">首页</el-menu-item>
            <el-menu-item index="/exams">考试模式</el-menu-item>
            <el-menu-item index="/practice">练习模式</el-menu-item>
            <el-menu-item index="/browse">背题模式</el-menu-item>
            <el-menu-item index="/dashboard">个人看板</el-menu-item>
            <el-menu-item index="/wrongs">错题本</el-menu-item>
            <el-menu-item index="/rankings">排行榜</el-menu-item>
            <el-menu-item index="/analysis">学情分析</el-menu-item>
            <el-menu-item index="/changelog">更新日志</el-menu-item>
            <el-menu-item index="/feedback">需求反馈</el-menu-item>
              <el-sub-menu index="/admin" v-if="store.user?.role === 'admin'">
                <template #title>后台管理</template>
                <el-menu-item index="/admin/dashboard">数据看板</el-menu-item>
                <el-menu-item index="/admin/health">系统健康</el-menu-item>
                <el-menu-item index="/admin/supplements">
                  <span>知识审批</span>
                  <el-badge
                    :value="pendingSupplementCount"
                    :hidden="pendingSupplementCount === 0"
                    :max="99"
                    class="pending-supplement-badge"
                  />
                </el-menu-item>
                <el-menu-item index="/admin/announcements">系统公告</el-menu-item>
                <el-menu-item index="/admin/feedback">
                  <span>反馈处理</span>
                  <el-badge :value="pendingFeedbackCount" :hidden="pendingFeedbackCount === 0" :max="99" class="pending-supplement-badge" />
                </el-menu-item>
                <el-menu-item index="/admin">题库管理</el-menu-item>
                <el-menu-item index="/admin/users">用户管理</el-menu-item>
              </el-sub-menu>
          </el-menu>
          <div class="theme-switcher">
            <el-segmented :model-value="themeStore.theme" :options="themeOptions" @change="themeStore.setTheme" />
          </div>
          <NotificationCenter v-if="store.user" />
          <div class="user-info">
            <el-dropdown trigger="click">
              <span class="user-dropdown">
                <el-avatar :size="28">{{ store.user?.username?.charAt(0).toUpperCase() }}</el-avatar>
                <span class="username">{{ store.user?.username }}</span>
              </span>
              <template #dropdown>
                <el-dropdown-item @click="showPassword = true">修改密码</el-dropdown-item>
                <el-dropdown-item @click="handleLogout">退出登录</el-dropdown-item>
              </template>
            </el-dropdown>
          </div>
        </div>
      </el-header>
      <el-main>
        <router-view />
      </el-main>
    </el-container>
    <router-view v-else />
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
import { useRouter } from 'vue-router'
import { useUserStore } from './store/user'
import { useThemeStore } from './store/theme'
import type { Theme } from './store/theme'
import http from './services/http'
import { ElMessage } from 'element-plus'
import NotificationCenter from './components/NotificationCenter.vue'

const store = useUserStore()
const themeStore = useThemeStore()
const router = useRouter()

const themeOptions: { label: string; value: Theme }[] = [
  { label: '白天', value: 'light' },
  { label: '黑夜', value: 'dark' },
  { label: '护眼', value: 'eyecare' },
]

const showPassword = ref(false)
const pwLoading = ref(false)
const pwForm = reactive({ oldPassword: '', newPassword: '' })
const mustChangePassword = computed(() => store.user?.must_change_password === true)
const pendingSupplementCount = ref(0)
const pendingFeedbackCount = ref(0)
let pendingSupplementTimer: number | undefined

async function refreshPendingSupplementCount() {
  if (store.user?.role !== 'admin') {
    pendingSupplementCount.value = 0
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

watch(() => store.user?.role, (role) => {
  if (pendingSupplementTimer !== undefined) {
    window.clearInterval(pendingSupplementTimer)
    pendingSupplementTimer = undefined
  }
  if (role === 'admin') {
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
    await http.put('/users/me/password', {
      old_password: pwForm.oldPassword,
      new_password: pwForm.newPassword,
    })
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
  if (store.token) {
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
</script>

<style>
@import 'element-plus/theme-chalk/dark/css-vars.css';

.header-inner { display: flex; align-items: center; justify-content: space-between; height: 100%; }
.nav-menu { flex: 1; border-bottom: none !important; }
.theme-switcher { flex-shrink: 0; margin: 0 12px; }
.user-info { flex-shrink: 0; margin-left: 4px; }
.pending-supplement-badge { margin-left: 8px; }
.user-dropdown { display: flex; align-items: center; gap: 8px; cursor: pointer; }
.username { font-size: 14px; color: var(--el-text-color-primary); }

/* dark mode text readability fixes */
.theme-dark .el-menu-item { --el-menu-text-color: #cfd3dc; }
.theme-dark .el-menu-item.is-active { --el-menu-active-color: #409eff; }
.theme-dark .el-table th.el-table__cell { color: #cfd3dc; }
.theme-dark .el-checkbox__label, .theme-dark .el-radio__label { color: var(--el-text-color-regular); }
.theme-dark .el-table .cell { color: var(--el-text-color-regular); }
.theme-dark .el-tag { --el-tag-text-color: #fff; }
.theme-dark .el-tag.el-tag--success { --el-tag-text-color: #fff; }
.theme-dark .el-tag.el-tag--danger { --el-tag-text-color: #fff; }
.theme-dark .el-tag.el-tag--warning { --el-tag-text-color: #fff; }
.theme-dark .el-tag.el-tag--info { --el-tag-text-color: #fff; }
.theme-dark .el-alert__title { color: inherit; }
.theme-dark .el-alert__description { color: inherit; }
.theme-dark .el-divider__text { background-color: var(--el-card-bg-color, var(--el-bg-color-overlay)); }

/* eyecare theme */
.theme-eyecare {
  --el-bg-color: #d4e6d8;
  --el-bg-color-overlay: #d4e6d8;
  --el-bg-color-page: #c7edcc;
  --el-color-white: #d4e6d8;
  --el-text-color-primary: #2d4a2d;
  --el-text-color-regular: #3a5a3a;
  --el-text-color-secondary: #4a6a4a;
  --el-text-color-placeholder: #6a8a6a;
  --el-border-color: #a8c9ab;
  --el-border-color-light: #b8d4bb;
  --el-border-color-lighter: #c8dfcb;
  --el-border-color-extra-light: #d8eadb;
  --el-fill-color: #d4e6d8;
  --el-fill-color-light: #dbeedf;
  --el-fill-color-lighter: #e2f0e5;
  --el-fill-color-blank: #d4e6d8;
  --el-fill-color-dark: #c0d6c4;
  --el-mask-color: rgba(18, 40, 18, 0.5);
}
html.theme-eyecare, html.theme-eyecare body, .theme-eyecare #app { background: #c7edcc; }
.theme-eyecare .el-card { --el-card-bg-color: #d4e6d8; }
.theme-eyecare .el-table { --el-table-bg-color: #d4e6d8; --el-table-tr-bg-color: #d4e6d8; --el-table-header-bg-color: #c0d6c4; --el-table-row-hover-bg-color: #c0d6c4; }
.theme-eyecare .el-menu { --el-menu-bg-color: #c7edcc; --el-menu-hover-bg-color: #b8dabb; }
.theme-eyecare .el-menu-item { color: #2d4a2d; }
.theme-eyecare .el-dialog { --el-dialog-bg-color: #d4e6d8; }
.theme-eyecare .el-header { background: #c7edcc !important; }
.theme-eyecare .el-main { background: #c7edcc; }
.theme-eyecare .el-checkbox__label, .theme-eyecare .el-radio__label { color: var(--el-text-color-regular); }
.theme-eyecare .el-input__wrapper,
.theme-eyecare .el-textarea__inner { background: #dbeedf; box-shadow: 0 0 0 1px var(--el-border-color) inset; }
.theme-eyecare .el-input__wrapper.is-focus,
.theme-eyecare .el-textarea__inner:focus { box-shadow: 0 0 0 1px var(--el-color-primary) inset; }
.theme-eyecare .el-select-dropdown,
.theme-eyecare .el-popper,
.theme-eyecare .el-dropdown-menu { --el-bg-color-overlay: #d4e6d8; background: #d4e6d8; }
.theme-eyecare .el-pagination { --el-pagination-bg-color: #d4e6d8; }
.theme-eyecare .el-pagination button:disabled { background: #d4e6d8; }
.theme-eyecare .el-alert { --el-alert-bg-color: #d4e6d8; }
.theme-eyecare .el-progress-bar__outer { background: #b8d4bb; }
.theme-eyecare .el-skeleton__item { background: #c0d6c4; }
.theme-eyecare .el-empty__description p { color: var(--el-text-color-secondary); }
.theme-eyecare .el-tabs__item { color: var(--el-text-color-secondary); }
.theme-eyecare .el-tabs__item.is-active { color: var(--el-color-primary); }
.theme-eyecare .el-collapse-item__header { color: var(--el-text-color-primary); background: #d4e6d8; }
.theme-eyecare .el-collapse-item__wrap { background: #d4e6d8; }
.theme-eyecare .el-drawer { --el-drawer-bg-color: #d4e6d8; }
.theme-eyecare .el-message-box { --el-messagebox-bg-color: #d4e6d8; }
.theme-eyecare .el-message { --el-message-bg-color: #d4e6d8; }
.theme-eyecare .el-notification { --el-notification-bg-color: #d4e6d8; }
.theme-eyecare .el-breadcrumb__inner { color: var(--el-text-color-regular); }

.theme-eyecare .el-tooltip__popper,
.theme-eyecare .el-popper.is-dark,
.theme-eyecare .el-popper.is-light { background: #c0d4c3 !important; --el-popper-bg-color: #c0d4c3; }
.theme-eyecare .el-tooltip__popper,
.theme-eyecare .el-popper.is-dark,
.theme-eyecare .el-popper.is-light,
.theme-eyecare .el-tooltip__popper .el-tooltip__content { color: #2d4a2d !important; }
.theme-eyecare .el-tooltip__popper .el-tooltip__arrow::before,
.theme-eyecare .el-popper .el-popper__arrow::before { background: #c0d4c3 !important; }

/* md-editor-v3 transparent background for all themes */
.md-editor, .md-editor-toolbar, .md-editor-content, .md-preview { background: transparent !important; }
.md-editor-toolbar { border-bottom-color: var(--el-border-color-light) !important; }
.md-preview { color: var(--el-text-color-primary); }
</style>
