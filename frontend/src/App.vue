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
              <el-sub-menu index="/admin" v-if="store.user?.role === 'admin'">
                <template #title>后台管理</template>
                <el-menu-item index="/admin/dashboard">数据看板</el-menu-item>
                <el-menu-item index="/admin/health">系统健康</el-menu-item>
                <el-menu-item index="/admin/supplements">知识审批</el-menu-item>
                <el-menu-item index="/admin">题库管理</el-menu-item>
                <el-menu-item index="/admin/users">用户管理</el-menu-item>
              </el-sub-menu>
          </el-menu>
          <div class="theme-switcher">
            <el-tooltip content="亮色" placement="bottom">
              <el-button :type="themeStore.theme === 'light' ? 'primary' : 'default'" size="small" circle @click="themeStore.setTheme('light')">☀</el-button>
            </el-tooltip>
            <el-tooltip content="暗色" placement="bottom">
              <el-button :type="themeStore.theme === 'dark' ? 'primary' : 'default'" size="small" circle @click="themeStore.setTheme('dark')">🌙</el-button>
            </el-tooltip>
            <el-tooltip content="护眼" placement="bottom">
              <el-button :type="themeStore.theme === 'eyecare' ? 'primary' : 'default'" size="small" circle @click="themeStore.setTheme('eyecare')">🌿</el-button>
            </el-tooltip>
          </div>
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
    <el-dialog v-model="showPassword" title="修改密码" width="400px">
      <el-form :model="pwForm" label-width="100px" @submit.prevent="changePassword">
        <el-form-item label="旧密码">
          <el-input v-model="pwForm.oldPassword" type="password" show-password />
        </el-form-item>
        <el-form-item label="新密码">
          <el-input v-model="pwForm.newPassword" type="password" show-password />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showPassword = false">取消</el-button>
        <el-button type="primary" @click="changePassword" :loading="pwLoading" :disabled="!pwForm.oldPassword || !pwForm.newPassword">确认修改</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useUserStore } from './store/user'
import { useThemeStore } from './store/theme'
import http from './services/http'
import { ElMessage } from 'element-plus'

const store = useUserStore()
const themeStore = useThemeStore()
const router = useRouter()

const showPassword = ref(false)
const pwLoading = ref(false)
const pwForm = reactive({ oldPassword: '', newPassword: '' })

async function changePassword() {
  pwLoading.value = true
  try {
    await http.put('/users/me/password', {
      old_password: pwForm.oldPassword,
      new_password: pwForm.newPassword,
    })
    ElMessage.success('密码已修改')
    showPassword.value = false
    pwForm.oldPassword = ''
    pwForm.newPassword = ''
  } finally {
    pwLoading.value = false
  }
}

onMounted(() => {
  if (store.token) {
    store.fetchMe()
  }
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
.theme-switcher { display: flex; align-items: center; gap: 4px; margin: 0 12px; flex-shrink: 0; }
.theme-switcher .el-button { font-size: 15px; }
.user-info { flex-shrink: 0; margin-left: 4px; }
.user-dropdown { display: flex; align-items: center; gap: 8px; cursor: pointer; }
.username { font-size: 14px; color: var(--el-text-color-primary); }

.theme-eyecare {
  --el-bg-color: #d4e6d8;
  --el-bg-color-overlay: #d4e6d8;
  --el-bg-color-page: #c7edcc;
  --el-text-color-primary: #2d4a2d;
  --el-text-color-regular: #3a5a3a;
  --el-text-color-secondary: #4a6a4a;
  --el-border-color: #a8c9ab;
  --el-border-color-light: #b8d4bb;
  --el-border-color-lighter: #c8dfcb;
  --el-border-color-extra-light: #d8eadb;
  --el-fill-color: #d4e6d8;
  --el-fill-color-light: #dbeedf;
  --el-fill-color-lighter: #e2f0e5;
  --el-fill-color-blank: #d4e6d8;
  --el-fill-color-dark: #c0d6c4;
}
.theme-eyecare .el-card { --el-card-bg-color: #d4e6d8; }
.theme-eyecare .el-table { --el-table-bg-color: #d4e6d8; --el-table-tr-bg-color: #d4e6d8; --el-table-header-bg-color: #c0d6c4; }
.theme-eyecare .el-menu { --el-menu-bg-color: #c7edcc; --el-menu-hover-bg-color: #b8dabb; }
.theme-eyecare .el-dialog { --el-dialog-bg-color: #d4e6d8; }
.theme-eyecare .el-header { background: #c7edcc !important; }
.theme-eyecare .el-main { background: var(--el-bg-color-page); }
</style>
