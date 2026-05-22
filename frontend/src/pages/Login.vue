<template>
  <el-row justify="center" align="middle" class="login-page">
    <el-card style="width: 400px">
      <template #header><h2>{{ isRegister ? '注册' : '登录' }}</h2></template>
      <el-form :model="form" label-width="80px">
        <el-form-item label="用户名">
          <el-input v-model="form.username" />
        </el-form-item>
        <el-form-item label="密码">
          <el-input v-model="form.password" type="password" show-password />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" @click="handleSubmit" :loading="loading" style="width:100%">
            {{ isRegister ? '注册' : '登录' }}
          </el-button>
        </el-form-item>
        <el-form-item>
          <el-button @click="isRegister = !isRegister" text>
            {{ isRegister ? '已有账号？去登录' : '没有账号？去注册' }}
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>
  </el-row>
</template>

<script setup lang="ts">
import { ref, reactive } from 'vue'
import { useRouter } from 'vue-router'
import { useUserStore } from '../store/user'
import { ElMessage } from 'element-plus'

const router = useRouter()
const store = useUserStore()
const loading = ref(false)
const isRegister = ref(false)
const form = reactive({ username: '', password: '' })

async function handleSubmit() {
  loading.value = true
  try {
    if (isRegister.value) {
      await store.register(form.username, form.password)
      ElMessage.success('注册成功，请登录')
      isRegister.value = false
    } else {
      await store.login(form.username, form.password)
      router.push('/')
    }
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page { height: 100vh; }
</style>
