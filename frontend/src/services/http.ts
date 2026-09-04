import axios from 'axios'
import { ElMessage } from 'element-plus'

const http = axios.create({
  baseURL: import.meta.env.VITE_API_BASE || '/api/v1',
  timeout: 15000,
})

http.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

http.interceptors.response.use(
  (res) => res,
  async (error) => {
    const status = error.response?.status
    const detail = error.response?.data?.detail
    const url = error.config?.url
    const method = error.config?.method?.toUpperCase()

    // Keep diagnostics useful without echoing request payloads, which may
    // contain login or password-change credentials.
    console.error(`[API] ${method} ${url} -> ${status}`, {
      detail,
      data: error.response?.data,
    })

    // Show user-friendly message
    if (status === 0 || !status) {
      ElMessage.error('网络连接失败，请检查服务器是否运行')
    } else if (status === 422) {
      const msgs: string[] = []
      if (Array.isArray(detail)) {
        for (const err of detail) {
          const field = err.loc?.slice(1).join('.') || ''
          const msg = err.msg || ''
          msgs.push(field ? `${field}: ${msg}` : msg)
        }
      } else if (detail) {
        msgs.push(String(detail))
      }
      ElMessage.error(msgs.length > 0 ? msgs.join('；') : '请求参数错误，请检查输入')
    } else if (status === 500) {
      ElMessage.error(detail || '服务器内部错误')
    } else if (detail) {
      ElMessage.error(String(detail))
    } else {
      ElMessage.error(`请求失败 (${status})`)
    }

    // Don't redirect if already on login page (avoid swallowing error messages)
    if (status === 401 && window.location.pathname !== '/login') {
      localStorage.removeItem('token')
      // 使用 SPA 导航避免全页刷新丢失状态；动态 import 避免循环依赖
      const router = (await import('../router')).default
      router.push('/login')
    }
    return Promise.reject(error)
  },
)

export default http
