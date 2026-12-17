/**
 * 首页角色分层验收：
 * - 所有用户：hero + 三个模式大入口（视觉重心）+ 个人数据统计卡 + 「关于系统」；
 *   错题本/排行榜/学情分析/个人看板保留为次级入口。
 * - 普通用户：不展示「系统资源」「技术栈」与全局统计，且不请求 /about。
 * - 管理员：额外展示管理员概览（全局统计 + 系统资源 + 技术栈）。
 * - 个人统计卡取当前登录用户 `/users/{id}/dashboard` 的 global，而不是全站计数。
 */

import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const routerMock = vi.hoisted(() => ({ push: vi.fn(() => Promise.resolve()) }))

const httpMock = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../services/http', () => ({ default: httpMock }))

const storeMock = vi.hoisted(() => ({
  user: { id: 7, username: 'tester', role: 'user', must_change_password: false, create_time: '' } as {
    id: number
    username: string
    role: string
    must_change_password: boolean
    create_time: string
  },
}))
vi.mock('../store/user', () => ({ useUserStore: () => storeMock }))

const themeMock = vi.hoisted(() => ({ theme: 'light', setTheme: vi.fn() }))
vi.mock('../store/theme', () => ({ useThemeStore: () => themeMock }))

import Home from './Home.vue'

const aboutData = {
  build_time: '2026-12-16 10:00:00',
  system: {
    platform: 'Linux-test',
    python_version: '3.12.0',
    hostname: 'test-host',
    uptime_seconds: 3661,
    cpu: { percent: 12.5, cores: 8, physical_cores: 4 },
    memory: { total: 8 * 1024 ** 3, available: 4 * 1024 ** 3, percent: 50, used: 4 * 1024 ** 3 },
    disk: { total: 100 * 1024 ** 3, free: 60 * 1024 ** 3, percent: 40, used: 40 * 1024 ** 3 },
  },
  stats: {
    users: 11,
    question_banks: 22,
    questions: 33,
    exams: 44,
    attempts: 55,
    practice_questions: 66,
  },
  tech_stack: {
    backend: { language: 'Python', framework: 'FastAPI' },
    frontend: { framework: 'Vue 3', ui: 'Element Plus' },
    infra: { database: 'PostgreSQL 16', proxy: 'Nginx' },
  },
}

const dashboardData = {
  practice_questions: 321,
  global: {
    practice_questions: 321,
    total_attempts: 12,
    wrong_count: 9,
    accuracy: 87.5,
    avg_score: 76.4,
    highest_score: 98,
    total_score: 916,
    type_stats: {},
    score_history: [],
  },
  banks: [],
}

function mountHome() {
  const routerPlugin = {
    install(app: { config: { globalProperties: Record<string, unknown> } }) {
      app.config.globalProperties.$router = routerMock
    },
  }
  return mount(Home, {
    global: {
      plugins: [ElementPlus, routerPlugin],
    },
  })
}

function stubApis() {
  httpMock.get.mockImplementation((url: string) => {
    if (url === '/about') return Promise.resolve({ data: aboutData })
    if (/^\/users\/\d+\/dashboard$/.test(url)) return Promise.resolve({ data: dashboardData })
    return Promise.resolve({ data: {} })
  })
}

function statLabels(wrapper: ReturnType<typeof mountHome>): string[] {
  return wrapper.findAll('[data-testid="personal-stat"] .stat-label').map((el) => el.text().trim())
}

beforeEach(() => {
  vi.clearAllMocks()
  storeMock.user = { id: 7, username: 'tester', role: 'user', must_change_password: false, create_time: '' }
  stubApis()
})

describe('Home 首页角色分层', () => {
  it('普通用户：首屏是 hero + 三个模式入口 + 个人统计 + 关于系统', async () => {
    const wrapper = mountHome()
    await flushPromises()

    expect(wrapper.find('.hero-title').text()).toBe('考试练习系统')
    const modes = wrapper.findAll('[data-testid="mode-entry"]')
    expect(modes.map((el) => el.find('.mode-label').text().trim())).toEqual(['考试模式', '练习模式', '背题模式'])
    expect(wrapper.find('[data-testid="about-card"]').exists()).toBe(true)

    // 个人数据来自当前用户看板，而非 /about 的全站计数。
    expect(statLabels(wrapper)).toEqual(['练习题数', '考试次数', '正确率', '错题数', '平均分', '最高分'])
    const values = wrapper.findAll('[data-testid="personal-stat"] .stat-value').map((el) => el.text().trim())
    expect(values).toEqual(['321', '12', '87.5%', '9', '76.4', '98'])
    expect(httpMock.get).toHaveBeenCalledWith('/users/7/dashboard')
    wrapper.unmount()
  })

  it('普通用户：不显示系统资源/技术栈/管理员概览，也不请求 /about', async () => {
    const wrapper = mountHome()
    await flushPromises()

    expect(wrapper.find('[data-testid="admin-overview"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('系统资源')
    expect(wrapper.text()).not.toContain('技术栈')
    expect(wrapper.text()).not.toContain('CPU 使用率')
    expect(wrapper.text()).not.toContain('用户总数')
    expect(httpMock.get).not.toHaveBeenCalledWith('/about')
    wrapper.unmount()
  })

  it('普通用户：错题本/排行榜/学情分析/个人看板保留为次级入口', async () => {
    const wrapper = mountHome()
    await flushPromises()

    const secondary = wrapper.findAll('[data-testid="secondary-entry"]').map((el) => el.find('.nav-label').text().trim())
    expect(secondary).toEqual(['个人看板', '错题本', '排行榜', '学情分析'])
    wrapper.unmount()
  })

  it('管理员：额外显示管理员概览（全局统计 + 系统资源 + 技术栈）并请求 /about', async () => {
    storeMock.user = { id: 1, username: 'admin', role: 'admin', must_change_password: false, create_time: '' }
    stubApis()
    const wrapper = mountHome()
    await flushPromises()

    const overview = wrapper.find('[data-testid="admin-overview"]')
    expect(overview.exists()).toBe(true)
    expect(overview.text()).toContain('系统资源')
    expect(overview.text()).toContain('技术栈')
    expect(overview.text()).toContain('CPU 使用率')
    expect(overview.text()).toContain('用户总数')
    expect(overview.text()).toContain('PostgreSQL 16')
    expect(httpMock.get).toHaveBeenCalledWith('/about')
    // 管理员同样看到自己的个人数据统计卡。
    expect(statLabels(wrapper)).toEqual(['练习题数', '考试次数', '正确率', '错题数', '平均分', '最高分'])
    wrapper.unmount()
  })

  it('模式入口点击跳转原路由', async () => {
    const wrapper = mountHome()
    await flushPromises()

    await wrapper.findAll('[data-testid="mode-entry"]')[1].trigger('click')
    expect(routerMock.push).toHaveBeenCalledWith('/practice')
    wrapper.unmount()
  })

  it('首次登录强制改密期间不发起数据请求', async () => {
    storeMock.user = { id: 7, username: 'tester', role: 'user', must_change_password: true, create_time: '' }
    const wrapper = mountHome()
    await flushPromises()

    expect(httpMock.get).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="personal-stat"]').exists()).toBe(false)
    wrapper.unmount()
  })
})
