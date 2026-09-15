import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { User } from '../types'
import http from '../services/http'

export const useUserStore = defineStore('user', () => {
  const user = ref<User | null>(null)
  const token = ref(localStorage.getItem('token') || '')

  async function login(username: string, password: string) {
    const res = await http.post('/users/login', { username, password })
    token.value = res.data.access_token
    localStorage.setItem('token', res.data.access_token)
    if (res.data.refresh_token) localStorage.setItem('refresh_token', res.data.refresh_token)
    user.value = {
      id: res.data.user_id,
      username,
      role: res.data.role,
      must_change_password: res.data.must_change_password === true,
      create_time: '',
    }
  }

  async function register(username: string, password: string) {
    await http.post('/users/register', { username, password })
  }

  async function fetchMe() {
    if (!token.value) return
    const res = await http.get('/users/me')
    user.value = res.data
  }

  function setTokens(accessToken: string, refreshToken?: string) {
    token.value = accessToken
    localStorage.setItem('token', accessToken)
    if (refreshToken) localStorage.setItem('refresh_token', refreshToken)
  }

  function logout() {
    token.value = ''
    user.value = null
    localStorage.removeItem('token')
    localStorage.removeItem('refresh_token')
  }

  return { user, token, login, register, fetchMe, setTokens, logout }
})
