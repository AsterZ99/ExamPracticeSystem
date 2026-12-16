import axios, { type InternalAxiosRequestConfig } from 'axios'
import { ElMessage } from 'element-plus'

const http = axios.create({
  baseURL: import.meta.env.VITE_API_BASE || '/api/v1',
  timeout: 15000,
})

type AuthRequestConfig = InternalAxiosRequestConfig & { _authRetry?: boolean }
let refreshPromise: Promise<string | null> | null = null

async function refreshAccessToken(): Promise<string | null> {
  const refreshToken = localStorage.getItem('refresh_token')
  if (!refreshToken) return null
  if (!refreshPromise) {
    const baseURL = String(http.defaults.baseURL || '/api/v1').replace(/\/$/, '')
    refreshPromise = axios.post<{ access_token: string; refresh_token?: string }>(
      `${baseURL}/users/refresh`,
      { refresh_token: refreshToken },
      { timeout: 15000 },
    ).then((res) => {
      localStorage.setItem('token', res.data.access_token)
      if (res.data.refresh_token) localStorage.setItem('refresh_token', res.data.refresh_token)
      return res.data.access_token
    }).catch(() => null).finally(() => {
      refreshPromise = null
    })
  }
  return refreshPromise
}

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
    // AbortController cancellations are intentional when a filter changes or
    // a statistics component unmounts; do not surface them as network errors.
    if (axios.isCancel(error) || error?.code === 'ERR_CANCELED') {
      return Promise.reject(error)
    }
    const status = error.response?.status
    const rawDetail: unknown = error.response?.data?.detail
    const detail = typeof rawDetail === 'object' && rawDetail !== null && 'message' in rawDetail
      ? String((rawDetail as { message?: unknown }).message || '')
      : rawDetail
    const errorCode = typeof rawDetail === 'object' && rawDetail !== null && 'code' in rawDetail
      ? String((rawDetail as { code?: unknown }).code || '')
      : ''
    const url = error.config?.url
    const method = error.config?.method?.toUpperCase()
    const requestConfig = error.config as AuthRequestConfig | undefined
    const isAuthEndpoint = url?.includes('/users/login') || url?.includes('/users/refresh')
    const isExamSubmit = method === 'POST' && /\/exams\/\d+\/submit$/.test(url || '')
    // 恢复后备份里的管理员账号/令牌版本可能与当前不同，轮询会 401；
    // 这里不刷新令牌、也不跳登录，交给恢复页提示“请重新登录”。
    const isRestorePoll = url?.includes('/admin/database/restore/')

    // Refresh an expired access token once. The refresh call uses bare axios
    // so it cannot recurse through this interceptor.
    if (status === 401 && !isAuthEndpoint && !isRestorePoll && !requestConfig?._authRetry) {
      const newToken = await refreshAccessToken()
      if (newToken && requestConfig) {
        requestConfig._authRetry = true
        requestConfig.headers.Authorization = `Bearer ${newToken}`
        return http.request(requestConfig)
      }
    }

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
    } else if (errorCode === 'PASSWORD_CHANGE_REQUIRED') {
      ElMessage.error('请先修改初始密码')
    } else if (detail) {
      ElMessage.error(String(detail))
    } else {
      ElMessage.error(`请求失败 (${status})`)
    }

    // Don't redirect if already on login page (avoid swallowing error messages)
    if (status === 401 && !isExamSubmit && !isRestorePoll && window.location.pathname !== '/login') {
      localStorage.removeItem('token')
      localStorage.removeItem('refresh_token')
      // 使用 SPA 导航避免全页刷新丢失状态；动态 import 避免循环依赖
      const router = (await import('../router')).default
      router.push('/login')
    }
    return Promise.reject(error)
  },
)

export default http
