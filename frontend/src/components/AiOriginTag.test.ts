/**
 * 解析来源标签：[AI生成] 只在 origin === 'ai' 时出现。
 *
 * 语义要求：人工填写的解析、以及 043 迁移之前的历史题目（origin 为 NULL）
 * 都不应显示标记——宁可没有标记，也不能猜一个来源。
 */

import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { describe, expect, it } from 'vitest'

import AiOriginTag from './AiOriginTag.vue'

function render(origin: string | null | undefined) {
  return mount(AiOriginTag, {
    props: { origin },
    global: { plugins: [ElementPlus] },
  })
}

describe('AiOriginTag', () => {
  it('AI 生成的解析渲染 [AI生成]', () => {
    expect(render('ai').text()).toContain('[AI生成]')
  })

  it('人工解析不渲染标记', () => {
    expect(render('human').text()).toBe('')
  })

  it('历史数据（无来源）不渲染标记', () => {
    expect(render(null).text()).toBe('')
    expect(render(undefined).text()).toBe('')
  })
})
