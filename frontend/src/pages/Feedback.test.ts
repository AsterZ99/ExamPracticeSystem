/**
 * EmptyState 试点（二）：需求与反馈页
 * - 反馈墙为空时展示统一空状态，操作按钮切到「提交反馈」标签页；
 * - 反馈详情无留言时展示紧凑空状态。
 */

import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const httpMock = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }))
vi.mock('../services/http', () => ({ default: httpMock }))

const storeMock = vi.hoisted(() => ({
  user: { id: 7, username: 'tester', role: 'user', create_time: '' },
}))
vi.mock('../store/user', () => ({ useUserStore: () => storeMock }))

const routeMock = vi.hoisted(() => ({ path: '/feedback' }))
vi.mock('vue-router', () => ({ useRoute: () => routeMock }))

import Feedback from './Feedback.vue'

function mountPage() {
  return mount(Feedback, { global: { plugins: [ElementPlus] } })
}

beforeEach(() => {
  vi.clearAllMocks()
  routeMock.path = '/feedback'
  httpMock.get.mockResolvedValue({ data: [] })
})

describe('Feedback 空状态（EmptyState 试点）', () => {
  it('反馈墙为空时展示统一空状态，点击操作切到提交反馈', async () => {
    const wrapper = mountPage()
    await flushPromises()

    const empty = wrapper.find('[data-testid="feedback-empty"]')
    expect(empty.exists()).toBe(true)
    expect(empty.text()).toContain('还没有反馈')
    expect(empty.text()).toContain('提交反馈')

    await empty.find('.empty-state__action button').trigger('click')
    await flushPromises()
    // 切到「提交反馈」标签页后，表单出现。
    expect(wrapper.text()).toContain('提交功能需求或 BUG')
    wrapper.unmount()
  })

  it('详情无留言时展示紧凑空状态', async () => {
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/feedback') {
        return Promise.resolve({
          data: [{
            id: 1,
            type: 'bug',
            title: '示例反馈',
            description: '描述',
            status: 'pending',
            severity: 'medium',
            username: 'tester',
            created_at: '2026-12-16T00:00:00Z',
            comment_count: 0,
          }],
        })
      }
      if (url === '/feedback/1') {
        return Promise.resolve({
          data: {
            id: 1,
            type: 'bug',
            title: '示例反馈',
            description: '描述',
            status: 'pending',
            severity: 'medium',
            username: 'tester',
            created_at: '2026-12-16T00:00:00Z',
            comment_count: 0,
            comments: [],
          },
        })
      }
      return Promise.resolve({ data: [] })
    })

    const wrapper = mountPage()
    await flushPromises()

    await wrapper.findAll('button').find((btn) => btn.text().includes('查看详情'))!.trigger('click')
    await flushPromises()

    const empty = wrapper.find('[data-testid="feedback-comments-empty"]')
    expect(empty.exists()).toBe(true)
    expect(empty.classes()).toContain('empty-state--compact')
    expect(empty.text()).toContain('暂无留言')
    wrapper.unmount()
  })
})
