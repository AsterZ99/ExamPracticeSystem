/**
 * 背题配置页题目数量滑块：题库为空时也要正常渲染并给出提示。
 *
 * 与练习页同源：`el-slider` 的 `min` 一旦大于 `max`，Element Plus 会抛错并使整个
 * 应用失去响应。背题页初始 `maxCount` 是 100 所以侥幸不崩，但取到 0 题时同样要安全。
 */

import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const httpMock = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../services/http', () => ({ default: httpMock }))

const pushMock = vi.hoisted(() => vi.fn())
vi.mock('vue-router', () => ({ useRouter: () => ({ push: pushMock }) }))

import BrowseConfig from './BrowseConfig.vue'

function mockApi(total: number) {
  httpMock.get.mockImplementation((url: string) => {
    if (url === '/banks') return Promise.resolve({ data: [{ id: 2, name: '题库2' }] })
    if (url === '/questions') return Promise.resolve({ data: [], headers: { 'x-total-count': String(total) } })
    return Promise.resolve({ data: [] })
  })
}

function mountPage() {
  return mount(BrowseConfig, { global: { plugins: [ElementPlus] } })
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('BrowseConfig 题目数量滑块', () => {
  it('题库为 0 题时正常渲染、滑块禁用、开始按钮不可用', async () => {
    mockApi(0)
    const wrapper = mountPage()
    await flushPromises()

    expect(wrapper.text()).toContain('背题模式')
    expect(wrapper.find('.el-slider__runway').classes()).toContain('is-disabled')
    expect(wrapper.text()).toContain('该题库暂无符合条件的题目')
    expect(wrapper.find('button').attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('题库有题时滑块可用', async () => {
    mockApi(5)
    const wrapper = mountPage()
    await flushPromises()

    expect(wrapper.text()).toContain('/ 5 题')
    expect(wrapper.find('.el-slider__runway').classes()).not.toContain('is-disabled')
    wrapper.unmount()
  })
})
