import { describe, expect, it } from 'vitest'

import { parseEditedPayload } from './proposalEdit'

describe('parseEditedPayload（Q101）', () => {
  it('容器字段（tags/options）必须 JSON 解析为数组/对象', () => {
    const result = parseEditedPayload({
      tags: '["物理", "力学"]',
      options: '{"A": "F=ma", "B": "E=mc^2"}',
    })
    expect(result.ok).toBe(true)
    if (result.ok) {
      expect(result.payload.tags).toEqual(['物理', '力学'])
      expect(result.payload.options).toEqual({ A: 'F=ma', B: 'E=mc^2' })
    }
  })

  it('字符串字段原样提交，即使内容以 { 或 [ 开头', () => {
    const result = parseEditedPayload({
      content: '{这不是JSON，是题干开头的花括号',
      answer: 'A',
    })
    expect(result.ok).toBe(true)
    if (result.ok) {
      expect(result.payload.content).toBe('{这不是JSON，是题干开头的花括号')
      expect(result.payload.answer).toBe('A')
    }
  })

  it('容器字段非法 JSON 返回失败并指明字段', () => {
    const result = parseEditedPayload({ tags: '["物理"' })
    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.field).toBe('tags')
  })

  it('空输入返回空载荷', () => {
    const result = parseEditedPayload({})
    expect(result.ok).toBe(true)
    if (result.ok) expect(Object.keys(result.payload)).toHaveLength(0)
  })

  it('混合载荷逐字段处理', () => {
    const result = parseEditedPayload({
      content: '新题干',
      explanation: '',
      tags: '[]',
      options: '{"A": "对", "B": "错"}',
    })
    expect(result.ok).toBe(true)
    if (result.ok) {
      expect(result.payload).toEqual({
        content: '新题干',
        explanation: '',
        tags: [],
        options: { A: '对', B: '错' },
      })
    }
  })
})
