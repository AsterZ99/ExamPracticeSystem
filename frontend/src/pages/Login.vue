<template>
  <el-row justify="center" align="middle" class="login-page">
    <div class="theme-switcher"><el-segmented :model-value="themeStore.theme" :options="themeOptions" @change="themeStore.setTheme" /></div>
    <el-card class="login-card" shadow="never">
      <template #header><h2>{{ isRegister ? '注册' : '登录' }}</h2></template>
      <el-alert v-if="errorMsg" type="error" :closable="true" show-icon style="margin-bottom:12px" @close="errorMsg = ''">
        {{ errorMsg }}
      </el-alert>
      <el-form :model="form" label-width="80px" @keyup.enter="handleSubmit">
        <el-form-item label="用户名">
          <el-input v-model="form.username" :disabled="resetMode" />
        </el-form-item>
        <div v-if="isRegister" class="form-hint">用户名 3-20 个字符，字母开头，可含字母、数字、下划线</div>
        <el-form-item label="密码" v-if="!resetMode">
          <el-input v-model="form.password" type="password" show-password />
        </el-form-item>
        <div v-if="isRegister" class="form-hint">密码至少 6 个字符，且不能与用户名相同</div>
        <el-form-item>
          <el-button type="primary" @click="handleSubmit" :loading="loading" style="width:100%">
            {{ resetMode ? '提交申请' : isRegister ? '注册' : '登录' }}
          </el-button>
        </el-form-item>
        <el-form-item style="justify-content: space-between">
          <el-button @click="isRegister = !isRegister; resetMode = false" text>
            {{ isRegister ? '已有账号？去登录' : '没有账号？去注册' }}
          </el-button>
          <el-button v-if="!isRegister && !resetMode" text type="primary" @click="resetMode = true">
            忘记密码
          </el-button>
        </el-form-item>
      </el-form>
      <div v-if="resetMode" style="text-align:center;margin-top:-8px">
        <el-button text @click="resetMode = false; form.password = ''">返回登录</el-button>
      </div>
      <el-alert v-if="resetDone" type="success" :closable="false" show-icon style="margin-top:12px">
        申请已提交，请联系管理员重置密码
      </el-alert>
    </el-card>
  </el-row>
</template>

<script setup lang="ts">
import { ref, reactive } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useUserStore } from '../store/user'
import { useThemeStore } from '../store/theme'
import type { Theme } from '../store/theme'
import http from '../services/http'
import { ElMessage } from 'element-plus'

const router = useRouter()
const route = useRoute()
const store = useUserStore()
const themeStore = useThemeStore()
const themeOptions: { label: string; value: Theme }[] = [
  { label: '白天', value: 'light' },
  { label: '黑夜', value: 'dark' },
  { label: '护眼', value: 'eyecare' },
]
const loading = ref(false)
const isRegister = ref(false)
const resetMode = ref(false)
const resetDone = ref(false)
const errorMsg = ref('')
const form = reactive({ username: '', password: '' })

async function handleSubmit() {
  errorMsg.value = ''
  if (resetMode.value) {
    if (!form.username.trim()) return
    loading.value = true
    try {
      await http.post('/users/forgot-password', { username: form.username.trim() })
      resetDone.value = true
    } catch (e: unknown) {
      errorMsg.value = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || '提交失败'
    } finally {
      loading.value = false
    }
    return
  }
  loading.value = true
  try {
    if (isRegister.value) {
      await store.register(form.username, form.password)
      ElMessage.success('注册成功，请登录')
      isRegister.value = false
      errorMsg.value = ''
    } else {
      await store.login(form.username, form.password)
      const redirect = typeof route.query.redirect === 'string' && route.query.redirect.startsWith('/')
        ? route.query.redirect
        : '/'
      router.push(redirect)
    }
  } catch (e: unknown) {
    const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    errorMsg.value = detail || (isRegister.value ? '注册失败' : '登录失败')
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page { height: 100vh; position: relative; }
.login-card { width: min(400px, calc(100% - 32px)); }
.form-hint { font-size: 12px; color: var(--el-text-color-placeholder); margin: -8px 0 12px 80px; line-height: 1.4; }
.theme-switcher { position: absolute; top: 16px; right: 16px; }
</style>
