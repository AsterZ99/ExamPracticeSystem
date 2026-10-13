/**
 * Q124 组件验收：管理端题目列表必须能直接看到答案与解析。
 *
 * 背景缺陷：题目列表只有「编号/题干/题型/操作」四列——既无答案列也无解析列，
 * 想确认某题有没有解析必须点「编辑」进表单，容易被误判成「没有解析」。
 * 这里 mount 真实页面（mock HTTP），钉住两件事：
 *   - 列表直接渲染解析文本；没有解析的题显示「无解析」标签；
 *   - 「查看」打开只读弹窗，逐项标注正确答案并展示解析。
 */

import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const httpMock = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  delete: vi.fn(),
}))

vi.mock('../../services/http', () => ({ default: httpMock }))
vi.mock('vue-router', () => ({ useRoute: () => ({ params: { bankId: '2' } }) }))

import Questions from './Questions.vue'

const withExplanation = {
  id: 2,
  type: 'multiple',
  content: '以下哪些是哺乳动物？',
  options: ['鲸鱼', '海龟', '海豚', '企鹅'],
  answer: '["鲸鱼", "海豚"]',
  explanation: '鲸鱼与海豚均为哺乳动物。',
  tags: ['生物'],
  bank_id: 2,
}

const withoutExplanation = {
  id: 6,
  type: 'single',
  content: '中华人民共和国的首都是哪里？',
  options: ['北京', '上海', '广州', '深圳'],
  answer: '北京',
  explanation: null,
  tags: ['地理'],
  bank_id: 2,
}

function mountPage() {
  return mount(Questions, {
    global: {
      plugins: [ElementPlus],
      stubs: {
        MdEditor: true,
        // 只读解析用 MdPreview 渲染；桩成纯文本，断言不依赖 markdown 渲染细节。
        MdPreview: { props: ['modelValue'], template: '<div class="md-preview">{{ modelValue }}</div>' },
      },
    },
  })
}

beforeEach(() => {
  vi.clearAllMocks()
  httpMock.get.mockImplementation((url: string) => {
    if (url === '/questions') {
      return Promise.resolve({
        data: [withExplanation, withoutExplanation],
        headers: { 'x-total-count': '2' },
      })
    }
    if (url === '/banks/2') return Promise.resolve({ data: { id: 2, name: '测试题库' } })
    return Promise.resolve({ data: [] })
  })
})

describe('Questions 列表直接显示答案与解析（Q124）', () => {
  it('列表渲染解析文本，无解析的题显示「无解析」标签', async () => {
    const wrapper = mountPage()
    await flushPromises()

    const text = wrapper.text()
    expect(text).toContain('鲸鱼与海豚均为哺乳动物。')
    expect(text).toContain('无解析')
    // 没有解析的题不显示占位文本以外的解析内容
    expect(text).not.toContain('该题暂无解析')
    wrapper.unmount()
  })

  it('答案列按口径展示：多选逐项带字母前缀，单选原样', async () => {
    const wrapper = mountPage()
    await flushPromises()

    const text = wrapper.text()
    expect(text).toContain('A. 鲸鱼')
    expect(text).toContain('C. 海豚')
    expect(text).toContain('北京')
    wrapper.unmount()
  })

  it('「查看」打开只读弹窗：标注正确答案并展示解析', async () => {
    const wrapper = mountPage()
    await flushPromises()

    const viewButtons = wrapper.findAll('button').filter((b) => b.text() === '查看')
    expect(viewButtons.length).toBe(2)
    await viewButtons[0]!.trigger('click')
    await flushPromises()

    const text = wrapper.text()
    expect(text).toContain('正确答案')
    expect(text).toContain('鲸鱼与海豚均为哺乳动物。')
    // 多选的正确答案标在两处（鲸鱼、海豚）
    const correctTags = wrapper.findAll('.el-tag').filter((t) => t.text() === '正确')
    expect(correctTags.length).toBe(2)
    wrapper.unmount()
  })

  it('无解析的题在查看弹窗里给出明确提示', async () => {
    const wrapper = mountPage()
    await flushPromises()

    const viewButtons = wrapper.findAll('button').filter((b) => b.text() === '查看')
    await viewButtons[1]!.trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('该题暂无解析')
    wrapper.unmount()
  })
})


describe('Questions 列表显示解析来源标记（[AI生成]）', () => {
  const aiQuestion = {
    id: 11,
    type: 'single',
    content: 'AI 生成解析的题',
    options: ['A', 'B'],
    answer: 'A',
    explanation: '由 AI 生成的解析',
    explanation_origin: 'ai',
    tags: [],
    bank_id: 2,
  }

  const humanQuestion = {
    id: 12,
    type: 'single',
    content: '人工解析的题',
    options: ['A', 'B'],
    answer: 'A',
    explanation: '管理员手写的解析',
    explanation_origin: 'human',
    tags: [],
    bank_id: 2,
  }

  function mountWith(questions: unknown[]) {
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/questions') {
        return Promise.resolve({ data: questions, headers: { 'x-total-count': String(questions.length) } })
      }
      if (url === '/banks/2') return Promise.resolve({ data: { id: 2, name: '测试题库' } })
      return Promise.resolve({ data: [] })
    })
    return mount(Questions, {
      global: {
        plugins: [ElementPlus],
        stubs: {
          MdEditor: true,
          MdPreview: { props: ['modelValue'], template: '<div class="md-preview">{{ modelValue }}</div>' },
        },
      },
    })
  }

  it('AI 生成的解析带 [AI生成] 标记，人工解析不带', async () => {
    const wrapper = mountWith([aiQuestion, humanQuestion])
    await flushPromises()

    const tags = wrapper.findAll('.el-tag').filter((t) => t.text() === '[AI生成]')
    expect(tags.length).toBe(1)
    expect(wrapper.text()).toContain('由 AI 生成的解析')
    expect(wrapper.text()).toContain('管理员手写的解析')
    wrapper.unmount()
  })

  it('查看弹窗里也带标记', async () => {
    const wrapper = mountWith([aiQuestion])
    await flushPromises()

    const viewButton = wrapper.findAll('button').find((b) => b.text() === '查看')
    await viewButton!.trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('[AI生成]')
    wrapper.unmount()
  })
})
