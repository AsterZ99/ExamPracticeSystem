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
import http from './services/http'
import { ElMessage } from 'element-plus'

const store = useUserStore()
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
.header-inner { display: flex; align-items: center; justify-content: space-between; height: 100%; }
.nav-menu { flex: 1; border-bottom: none !important; }
.user-info { flex-shrink: 0; margin-left: 16px; }
.user-dropdown { display: flex; align-items: center; gap: 8px; cursor: pointer; }
.username { font-size: 14px; color: #303133; }
</style>
