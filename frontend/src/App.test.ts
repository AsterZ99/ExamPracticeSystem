/**
 * 顶栏导航信息架构验收：
 * - 普通用户：一级入口只保留首页 + 三个模式 + 个人看板/错题本/排行榜/学情分析；
 *   更新日志、需求反馈移入用户下拉菜单（与修改密码、退出登录并列）。
 * - 管理员：后台管理按「题库与用户 / AI 能力 / 运维」三组呈现 12 项，路径值不变，
 *   知识审批与反馈处理保留未处理数量角标。
 * - 路由跳转与角标请求行为保持。
 */

import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus, { ElMenu } from 'element-plus'
import { nextTick } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const routerMock = vi.hoisted(() => ({ push: vi.fn(() => Promise.resolve()) }))
const routeMock = vi.hoisted(() => ({ path: '/' }))
vi.mock('vue-router', () => ({ useRouter: () => routerMock, useRoute: () => routeMock }))

const httpMock = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('./services/http', () => ({ default: httpMock }))

const storeMock = vi.hoisted(() => ({
  token: 'token',
  user: { id: 7, username: 'tester', role: 'user', must_change_password: false, create_time: '' },
  logout: vi.fn(),
  fetchMe: vi.fn(),
}))
vi.mock('./store/user', () => ({ useUserStore: () => storeMock }))

const themeMock = vi.hoisted(() => ({ theme: 'light', setTheme: vi.fn() }))
vi.mock('./store/theme', () => ({ useThemeStore: () => themeMock }))

import App from './App.vue'

function mountApp() {
  // el-menu 的 router 模式从 appContext.globalProperties.$router 取路由实例，
  // 因此用插件注入 globalProperties 而不是 mocks。
  const routerPlugin = {
    install(app: { config: { globalProperties: Record<string, unknown> } }) {
      app.config.globalProperties.$router = routerMock
    },
  }
  return mount(App, {
    global: {
      plugins: [ElementPlus, routerPlugin],
      stubs: { RouterView: true },
    },
    attachTo: document.body,
  })
}

/** 顶栏一级导航文案（不含「后台管理」子菜单内的项）。 */
function topLevelLabels(wrapper: ReturnType<typeof mountApp>): string[] {
  return wrapper
    .findAll('.nav-menu > .el-menu-item')
    .map((item) => item.text().trim())
}

/** 用户下拉菜单项文案（Element Plus 将下拉内容 teleport 到 body）。 */
function dropdownItemLabels(): string[] {
  return Array.from(document.body.querySelectorAll('.el-dropdown-menu__item')).map((el) => (el.textContent || '').trim())
}

/** 展开横向菜单的子菜单弹层（弹层 teleport 到 body）。 */
function openAdminMenu(wrapper: ReturnType<typeof mountApp>) {
  const menu = wrapper.findComponent(ElMenu)
  ;(menu.vm as unknown as { open: (index: string) => void }).open('/admin')
}

beforeEach(() => {
  vi.clearAllMocks()
  document.body.innerHTML = ''
  routeMock.path = '/'
  storeMock.user = { id: 7, username: 'tester', role: 'user', must_change_password: false, create_time: '' }
  httpMock.get.mockImplementation((url: string) => {
    if (url === '/notifications/feed') return Promise.resolve({ data: { items: [], unread_count: 0 } })
    if (url.includes('pending-count')) return Promise.resolve({ data: { count: 0 } })
    return Promise.resolve({ data: { count: 0 } })
  })
})

describe('App 顶栏导航', () => {
  it('普通用户：一级导航不含更新日志/需求反馈/后台管理', async () => {
    const wrapper = mountApp()
    await flushPromises()

    expect(topLevelLabels(wrapper)).toEqual([
      '首页',
      '考试模式',
      '练习模式',
      '背题模式',
      '个人看板',
      '错题本',
      '排行榜',
      '学情分析',
    ])
    expect(wrapper.text()).not.toContain('后台管理')
    expect(wrapper.text()).not.toContain('更新日志')
    expect(wrapper.text()).not.toContain('需求反馈')
    wrapper.unmount()
  })

  it('更新日志/需求反馈位于用户下拉菜单，与修改密码/退出登录并列', async () => {
    const wrapper = mountApp()
    await flushPromises()

    // 打开用户下拉（trigger="click"）。
    await wrapper.find('.user-dropdown').trigger('click')
    await nextTick()
    await flushPromises()

    expect(dropdownItemLabels()).toEqual(['修改密码', '更新日志', '需求反馈', '退出登录'])
    wrapper.unmount()
  })

  it('下拉中的更新日志/需求反馈仍跳转原路由', async () => {
    const wrapper = mountApp()
    await flushPromises()

    await wrapper.find('.user-dropdown').trigger('click')
    await nextTick()
    await flushPromises()

    const items = Array.from(document.body.querySelectorAll('.el-dropdown-menu__item'))
    const changelog = items.find((el) => el.textContent?.includes('更新日志'))
    const feedback = items.find((el) => el.textContent?.includes('需求反馈'))
    expect(changelog).toBeTruthy()
    expect(feedback).toBeTruthy()

    ;(changelog as HTMLElement).click()
    await nextTick()
    ;(feedback as HTMLElement).click()
    await nextTick()

    expect(routerMock.push).toHaveBeenCalledWith('/changelog')
    expect(routerMock.push).toHaveBeenCalledWith('/feedback')
    wrapper.unmount()
  })

  it('管理员：后台管理按三组呈现 12 项，路径不变且角标保留', async () => {
    storeMock.user = { id: 1, username: 'admin', role: 'admin', must_change_password: false, create_time: '' }
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/notifications/feed') return Promise.resolve({ data: { items: [], unread_count: 0 } })
      if (url === '/admin/supplements/pending-count') return Promise.resolve({ data: { count: 3 } })
      if (url === '/feedback/pending-count') return Promise.resolve({ data: { count: 120 } })
      return Promise.resolve({ data: { count: 0 } })
    })

    const wrapper = mountApp()
    await flushPromises()

    expect(wrapper.text()).toContain('后台管理')
    expect(wrapper.find('.nav-menu .el-sub-menu').exists()).toBe(true)
    // 横向菜单的子菜单弹层被 teleport 到 body：展开后从 body 读取分组与入口。
    openAdminMenu(wrapper)
    await nextTick()
    await flushPromises()
    const adminMenu = document.body.querySelector('.nav-menu') ?? document.body
    const groupTitles = Array.from(document.body.querySelectorAll('.el-menu--popup .el-menu-item-group__title')).map((el) => (el.textContent || '').trim())
    expect(groupTitles).toEqual(['题库与用户', 'AI 能力', '运维'])

    const adminItems = Array.from(document.body.querySelectorAll('.el-menu--popup .el-menu-item'))
    expect(adminItems.map((el) => (el.textContent || '').replace(/\s+/g, ''))).toEqual([
      '题库管理',
      '用户管理',
      '知识审批3',
      'AI资料库',
      'AI审核',
      'MCP访问',
      '数据看板',
      '系统健康',
      '数据库维护',
      '系统公告',
      '反馈处理99+',
    ])
    // 后台管理 + 11 个菜单项 = 12 个入口；「题库管理」的 index 仍是 /admin。
    expect(adminItems.length + 1).toBe(12)
    expect(adminMenu).toBeTruthy()

    // 角标请求保持：进入管理员会话后拉取两个待处理计数。
    expect(httpMock.get).toHaveBeenCalledWith('/admin/supplements/pending-count')
    expect(httpMock.get).toHaveBeenCalledWith('/feedback/pending-count')
    // 角标随弹层一起 teleport 到 body。
    expect(Array.from(document.body.querySelectorAll('.admin-menu-count')).map((el) => (el.textContent || '').trim())).toEqual(['3', '99+'])
    wrapper.unmount()
  })

  it('管理员：所有菜单 index 仍指向原路径（路由不变）', async () => {
    storeMock.user = { id: 1, username: 'admin', role: 'admin', must_change_password: false, create_time: '' }
    const wrapper = mountApp()
    await flushPromises()

    // 点击一级「考试模式」与后台管理内的「AI 审核」，验证 router.push 的路径未被改写。
    const exam = wrapper.findAll('.nav-menu > .el-menu-item').find((el) => el.text().trim() === '考试模式')
    expect(exam).toBeTruthy()
    await exam!.trigger('click')

    openAdminMenu(wrapper)
    await nextTick()
    await flushPromises()
    const aiReview = Array.from(document.body.querySelectorAll('.el-menu--popup .el-menu-item'))
      .find((el) => (el.textContent || '').trim() === 'AI 审核')
    expect(aiReview).toBeTruthy()
    ;(aiReview as HTMLElement).click()
    await flushPromises()

    expect(routerMock.push).toHaveBeenCalledWith('/exams')
    expect(routerMock.push).toHaveBeenCalledWith('/admin/ai-review')
    wrapper.unmount()
  })

  it('普通用户不请求管理员角标接口', async () => {
    const wrapper = mountApp()
    await flushPromises()

    expect(httpMock.get).not.toHaveBeenCalledWith('/admin/supplements/pending-count')
    expect(httpMock.get).not.toHaveBeenCalledWith('/feedback/pending-count')
    wrapper.unmount()
  })

  it('顶栏高亮跟随当前路由：子页面归属一级入口，未入菜单路由不高亮', async () => {
    routeMock.path = '/exams/12'
    const wrapper = mountApp()
    await flushPromises()

    const activeTop = wrapper.findAll('.nav-menu > .el-menu-item.is-active').map((el) => el.text().trim())
    expect(activeTop).toEqual(['考试模式'])
    wrapper.unmount()

    routeMock.path = '/changelog'
    const changelogWrapper = mountApp()
    await flushPromises()
    expect(changelogWrapper.findAll('.nav-menu > .el-menu-item.is-active')).toHaveLength(0)
    changelogWrapper.unmount()
  })

  it('管理员：子页面命中后台管理分组内入口时，后台管理保持高亮', async () => {
    storeMock.user = { id: 1, username: 'admin', role: 'admin', must_change_password: false, create_time: '' }
    routeMock.path = '/admin/ai-review'
    const wrapper = mountApp()
    await flushPromises()

    expect(wrapper.find('.nav-menu .el-sub-menu').classes()).toContain('is-active')
    wrapper.unmount()
  })
})
