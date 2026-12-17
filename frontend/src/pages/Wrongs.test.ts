/**
 * 错题重练按题库筛选：确认「重练错题」请求确实把当前页面上选中的题库 id
 * 带给后端；未选题库时不带该参数（保持返回全部待复习错题）。
 *
 * 对应后端 `POST /users/{id}/wrongs/retry` 的 `bank_id: int | None = Query(None)`。
 */

import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { nextTick } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const httpMock = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), delete: vi.fn() }))
vi.mock('../services/http', () => ({ default: httpMock }))

const storeMock = vi.hoisted(() => ({
  user: { id: 7, username: 'u', role: 'user', create_time: '' },
}))
vi.mock('../store/user', () => ({ useUserStore: () => storeMock }))

vi.mock('md-editor-v3', () => ({
  MdPreview: { name: 'MdPreview', template: '<div />' },
}))

import Wrongs from './Wrongs.vue'

interface FakeBank {
  id: number
  name: string
  is_default?: boolean
}

function stubApis(banks: FakeBank[]) {
  httpMock.get.mockImplementation((url: string) => {
    if (url === '/banks') return Promise.resolve({ data: banks })
    return Promise.resolve({
      data: [
        {
          id: 101,
          type: 'single',
          content: '题干',
          options: ['A', 'B'],
          answer: 'A',
          tags: [],
          bank_id: banks[0]?.id ?? null,
          wrong_count: 1,
          last_attempt: null,
          streak: 0,
          mastered: false,
        },
      ],
    })
  })
  httpMock.post.mockResolvedValue({ data: [] })
}

function mountPage() {
  return mount(Wrongs, { global: { plugins: [ElementPlus] } })
}

function findRetryButton(wrapper: ReturnType<typeof mountPage>) {
  return wrapper.findAll('button').find((btn) => btn.text().includes('重练错题'))
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('Wrongs 重练按题库筛选', () => {
  it('已选题库时，重练请求携带 bank_id', async () => {
    stubApis([{ id: 2, name: '题库2', is_default: true }])
    const wrapper = mountPage()
    await flushPromises()

    const retryButton = findRetryButton(wrapper)
    expect(retryButton).toBeTruthy()
    await retryButton!.trigger('click')
    await flushPromises()

    expect(httpMock.post).toHaveBeenCalledWith('/users/7/wrongs/retry?bank_id=2')
    wrapper.unmount()
  })

  it('没有题库（未选题库）时，重练请求不带 bank_id', async () => {
    stubApis([])
    const wrapper = mountPage()
    await flushPromises()

    const retryButton = findRetryButton(wrapper)
    expect(retryButton).toBeTruthy()
    await retryButton!.trigger('click')
    await flushPromises()

    expect(httpMock.post).toHaveBeenCalledWith('/users/7/wrongs/retry')
    wrapper.unmount()
  })

  it('清空题库筛选（v-model 变为 undefined）后重练，不带 bank_id=undefined', async () => {
    stubApis([{ id: 2, name: '题库2', is_default: true }])
    const wrapper = mountPage()
    await flushPromises()

    // 模拟 el-select 清空：Element Plus 2.x 清除时把 modelValue 置为 undefined
    const select = wrapper.findComponent({ name: 'ElSelect' })
    select.vm.$emit('update:modelValue', undefined)
    select.vm.$emit('change', undefined)
    await nextTick()
    await flushPromises()

    const retryButton = findRetryButton(wrapper)
    await retryButton!.trigger('click')
    await flushPromises()

    expect(httpMock.post).toHaveBeenCalledWith('/users/7/wrongs/retry')
    expect(httpMock.post).not.toHaveBeenCalledWith('/users/7/wrongs/retry?bank_id=undefined')
    wrapper.unmount()
  })
})
