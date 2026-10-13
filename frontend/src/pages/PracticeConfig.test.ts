/**
 * 练习配置页白屏回归：`el-slider` 的 `min` 不得大于 `max`。
 *
 * 缺陷背景：`maxCount` 初始值为 0，而滑块写死 `:min="1"` —— 首帧就是 `min(1) > max(0)`，
 * Element Plus 抛 `[Slider] min should not be greater than max.`，该组件渲染失败，
 * 进而**整个应用失去响应**（此后点击任何导航都白屏，只有刷新能恢复），
 * 而练习页本身刷新后仍然白屏（再次崩溃）。
 */

import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const httpMock = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../services/http', () => ({ default: httpMock }))

const pushMock = vi.hoisted(() => vi.fn())
vi.mock('vue-router', () => ({ useRouter: () => ({ push: pushMock }) }))

import PracticeConfig from './PracticeConfig.vue'

function mockApi(banks: unknown[], total: number) {
  httpMock.get.mockImplementation((url: string) => {
    if (url === '/banks') return Promise.resolve({ data: banks })
    if (url === '/questions') return Promise.resolve({ data: [], headers: { 'x-total-count': String(total) } })
    return Promise.resolve({ data: [] })
  })
}

function mountPage() {
  return mount(PracticeConfig, { global: { plugins: [ElementPlus] } })
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('PracticeConfig 题目数量滑块（无题时不得崩溃）', () => {
  it('无题库/无题时正常渲染，滑块禁用并给出提示', async () => {
    mockApi([], 0)
    const wrapper = mountPage()
    await flushPromises()

    expect(wrapper.text()).toContain('自由练习')
    expect(wrapper.find('.el-slider__runway').classes()).toContain('is-disabled')
    expect(wrapper.text()).toContain('该题库暂无符合条件的题目')
    wrapper.unmount()
  })

  it('题库有题时滑块可用并显示总题数', async () => {
    mockApi([{ id: 2, name: '题库2' }], 7)
    const wrapper = mountPage()
    await flushPromises()

    expect(wrapper.text()).toContain('题库共 7 题')
    expect(wrapper.find('.el-slider__runway').classes()).not.toContain('is-disabled')
    wrapper.unmount()
  })
})
