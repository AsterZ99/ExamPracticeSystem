<template>
  <div id="app">
    <el-container v-if="store.token">
      <el-header>
        <el-menu mode="horizontal" router>
          <el-menu-item index="/">首页</el-menu-item>
          <el-menu-item index="/exams">组卷练习</el-menu-item>
          <el-menu-item index="/dashboard">个人看板</el-menu-item>
          <el-menu-item index="/wrongs">错题本</el-menu-item>
          <el-menu-item index="/rankings">排行榜</el-menu-item>
          <el-menu-item index="/admin" v-if="store.user?.role === 'admin'">后台管理</el-menu-item>
          <el-menu-item style="margin-left:auto" @click="handleLogout">退出 ({{ store.user?.username }})</el-menu-item>
        </el-menu>
      </el-header>
      <el-main>
        <router-view />
      </el-main>
    </el-container>
    <router-view v-else />
  </div>
</template>

<script setup lang="ts">
import { onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useUserStore } from './store/user'

const store = useUserStore()
const router = useRouter()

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
