/**
 * 背题页的会话生命周期：**离开即释放**，不留下活跃会话占配额。
 *
 * 缺陷背景：`PRACTICE_SESSION_MAX_ACTIVE`（默认 3）按用户统计所有 active 会话且
 * **不分模式**，而前端各入口每次都新建会话、从不调用已存在的
 * `DELETE /practice-sessions/{id}`——进 3 次背题/练习后，练习模式也会一起 409，
 * 且没有任何回收入口，只能等 2 小时 TTL。这里钉住三件事：
 *   1. 卸载时释放会话；
 *   2. 带失效 session_id 进入时退回新建，而不是显示"题目加载失败"；
 *   3. 带有效 session_id 进入时不重复创建。
 */

import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const httpMock = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  delete: vi.fn(),
}))

vi.mock('../services/http', () => ({ default: httpMock }))

const routeQuery = vi.hoisted(() => ({ value: {} as Record<string, string> }))
vi.mock('vue-router', () => ({ useRoute: () => ({ query: routeQuery.value }) }))

import BrowseSession from './BrowseSession.vue'

const SESSION_ID = 42

function summaryBody(ids: number[] = [6, 7, 8]) {
  return {
    data: {
      total: ids.length,
      page_size: 50,
      question_ids: ids,
      question_types: ids.map(() => 'single'),
    },
  }
}

function mountPage() {
  return mount(BrowseSession, {
    global: {
      plugins: [ElementPlus],
      stubs: {
        // 解析正文由 MdPreview 渲染，stub 必须把 modelValue 渲染出来，否则内容断言无从谈起。
        MdPreview: { props: ['modelValue'], template: '<div class="md-preview">{{ modelValue }}</div>' },
        SupplementSubmit: true,
        QuestionNavigator: true,
      },
    },
  })
}

beforeEach(() => {
  vi.clearAllMocks()
  routeQuery.value = {}
  httpMock.post.mockResolvedValue({ data: { practice_session_id: SESSION_ID } })
  httpMock.delete.mockResolvedValue({ status: 204 })
  httpMock.get.mockImplementation((url: string) => {
    if (url.includes('/items')) return Promise.resolve({ data: { items: [] } })
    if (url.startsWith('/practice-sessions/')) return Promise.resolve(summaryBody())
    return Promise.resolve({ data: {} })
  })
})

describe('BrowseSession 会话生命周期（不再泄漏活跃会话）', () => {
  it('离开页面时释放会话', async () => {
    const wrapper = mountPage()
    await flushPromises()
    expect(httpMock.post).toHaveBeenCalledTimes(1)

    wrapper.unmount()
    await flushPromises()

    expect(httpMock.delete).toHaveBeenCalledWith(`/practice-sessions/${SESSION_ID}`)
  })

  it('带失效 session_id 进入时退回新建，而不是报错', async () => {
    routeQuery.value = { session_id: '99' }
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/practice-sessions/99') return Promise.reject(new Error('410 gone'))
      if (url.includes('/items')) return Promise.resolve({ data: { items: [] } })
      if (url.startsWith('/practice-sessions/')) return Promise.resolve(summaryBody())
      return Promise.resolve({ data: {} })
    })

    const wrapper = mountPage()
    await flushPromises()

    expect(httpMock.post).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).not.toContain('题目加载失败')
    wrapper.unmount()
  })

  it('带有效 session_id 进入时不重复创建', async () => {
    routeQuery.value = { session_id: '7' }
    const wrapper = mountPage()
    await flushPromises()

    expect(httpMock.post).not.toHaveBeenCalled()
    wrapper.unmount()
    await flushPromises()
    expect(httpMock.delete).toHaveBeenCalledWith('/practice-sessions/7')
  })

  it('接口返回 explanation_origin=ai 时解析旁显示 [AI生成]', async () => {
    httpMock.get.mockImplementation((url: string) => {
      if (url.includes('/items')) {
        return Promise.resolve({
          data: {
            items: [
              {
                index: 0,
                id: 6,
                type: 'single',
                content: '题干',
                options: ['A', 'B'],
                answer: 'A',
                explanation: 'AI 写的解析',
                explanation_origin: 'ai',
                tags: [],
                bank_id: 2,
              },
            ],
          },
        })
      }
      if (url.startsWith('/practice-sessions/')) return Promise.resolve(summaryBody([6]))
      return Promise.resolve({ data: {} })
    })

    const wrapper = mountPage()
    await flushPromises()

    expect(wrapper.text()).toContain('AI 写的解析')
    expect(wrapper.text()).toContain('[AI生成]')
    wrapper.unmount()
  })
})
