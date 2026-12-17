/**
 * EmptyState 统一空状态组件验收：
 * - props：icon / title / description / actionText / compact；
 * - 事件：点击默认操作按钮触发 action；
 * - 无 actionText 时不渲染操作区；
 * - 样式只用 Element Plus 变量（不硬编码色值，暗色/护眼自动继承）。
 */

import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { Box } from '@element-plus/icons-vue'
import { markRaw } from 'vue'
import { describe, expect, it } from 'vitest'
import EmptyState from './EmptyState.vue'

function mountEmptyState(props: Record<string, unknown> = {}) {
  return mount(EmptyState, {
    props: { title: '暂无数据', ...props },
    global: { plugins: [ElementPlus] },
  })
}

describe('EmptyState 统一空状态', () => {
  it('渲染标题与说明', () => {
    const wrapper = mountEmptyState({ title: '暂无错题', description: '继续加油！' })

    expect(wrapper.find('.empty-state__title').text()).toBe('暂无错题')
    expect(wrapper.find('.empty-state__description').text()).toBe('继续加油！')
    expect(wrapper.attributes('data-testid')).toBe('empty-state')
  })

  it('支持图标组件与字符串图标', () => {
    const componentIcon = mountEmptyState({ icon: markRaw(Box) })
    expect(componentIcon.find('.empty-state__icon .el-icon svg').exists()).toBe(true)

    // 字符串图标按全局注册的组件名解析（如 app.use 注册的图标库）。
    const stringIcon = mount(EmptyState, {
      props: { title: '暂无数据', icon: 'Box' },
      global: { plugins: [ElementPlus], components: { Box } },
    })
    expect(stringIcon.find('.empty-state__icon .el-icon svg').exists()).toBe(true)
  })

  it('actionText 渲染按钮，点击触发 action 事件', async () => {
    const wrapper = mountEmptyState({ actionText: '创建试卷' })

    const button = wrapper.find('.empty-state__action button')
    expect(button.exists()).toBe(true)
    expect(button.text()).toBe('创建试卷')
    await button.trigger('click')
    expect(wrapper.emitted('action')).toHaveLength(1)
  })

  it('未设置 actionText 时不渲染操作区', () => {
    const wrapper = mountEmptyState()
    expect(wrapper.find('.empty-state__action').exists()).toBe(false)
    expect(wrapper.find('.empty-state__icon').exists()).toBe(true)
  })

  it('compact 模式附加紧凑类名', () => {
    const wrapper = mountEmptyState({ compact: true })
    expect(wrapper.classes()).toContain('empty-state--compact')
  })

  it('图标插槽可完全自定义图标区域', () => {
    const wrapper = mount(EmptyState, {
      props: { title: '暂无数据' },
      slots: { icon: '<span class="custom-icon">★</span>' },
      global: { plugins: [ElementPlus] },
    })
    expect(wrapper.find('.empty-state__icon .custom-icon').exists()).toBe(true)
  })
})
