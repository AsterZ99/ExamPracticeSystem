/**
 * EmptyState 试点（一）：考试模式列表页
 * - 无任何组卷时展示统一空状态，操作按钮可直接打开「创建个人试卷」弹窗；
 * - 有组卷时不展示空状态。
 */

import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const httpMock = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() }))
vi.mock('../services/http', () => ({ default: httpMock }))

const storeMock = vi.hoisted(() => ({
  user: { id: 7, username: 'tester', role: 'user', create_time: '' },
}))
vi.mock('../store/user', () => ({ useUserStore: () => storeMock }))

import ExamList from './ExamList.vue'

function mountPage() {
  return mount(ExamList, { global: { plugins: [ElementPlus] } })
}

beforeEach(() => {
  vi.clearAllMocks()
  httpMock.get.mockImplementation((url: string) => {
    if (url === '/exams') return Promise.resolve({ data: [] })
    if (url === '/banks') return Promise.resolve({ data: [{ id: 1, name: '题库1', is_default: true }] })
    return Promise.resolve({ data: [] })
  })
})

describe('ExamList 空状态（EmptyState 试点）', () => {
  it('没有任何组卷时展示统一空状态与创建入口', async () => {
    const wrapper = mountPage()
    await flushPromises()

    const empty = wrapper.find('[data-testid="exam-list-empty"]')
    expect(empty.exists()).toBe(true)
    expect(empty.text()).toContain('暂无组卷')
    expect(empty.text()).toContain('创建个人试卷')

    // 点击空状态的操作按钮：打开创建个人试卷弹窗。
    await empty.find('.empty-state__action button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('创建个人试卷')
    wrapper.unmount()
  })

  it('有组卷时不展示空状态', async () => {
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/exams') {
        return Promise.resolve({
          data: [{
            id: 1,
            name: '试卷A',
            duration_minutes: 30,
            creator_id: 7,
            creator_name: 'tester',
            visibility: 'private',
            shuffle_options: false,
            auto_compose: false,
            bank_id: 1,
            create_time: '2026-12-16T00:00:00Z',
            sections: [],
          }],
        })
      }
      if (url === '/banks') return Promise.resolve({ data: [{ id: 1, name: '题库1', is_default: true }] })
      return Promise.resolve({ data: [] })
    })

    const wrapper = mountPage()
    await flushPromises()

    expect(wrapper.find('[data-testid="exam-list-empty"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('试卷A')
    wrapper.unmount()
  })
})
