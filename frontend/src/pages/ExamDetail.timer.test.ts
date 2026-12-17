/**
 * ExamDetail countdown urgency thresholds.
 *
 * The page shows the remaining time in the top bar.  The 300s warning state
 * already existed; this pins its boundary (61..300 is warning) and the new
 * 60s danger state, so a later refactor cannot quietly flip an off-by-one or
 * drop the danger class.  The second block whitelists the reduced-motion
 * fallback and the fixed-width digits in the component stylesheet.
 */

import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const httpMock = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}))

vi.mock('../services/http', () => ({ default: httpMock }))

vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { id: '1' } }),
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock('../store/user', () => ({
  useUserStore: () => ({ user: { id: 9, role: 'user' } }),
}))

vi.mock('md-editor-v3', () => ({
  MdEditor: { name: 'MdEditor', render: () => null },
  MdPreview: { name: 'MdPreview', render: () => null },
}))

import ExamDetail from './ExamDetail.vue'
import examDetailSource from './ExamDetail.vue?raw'

const FIXED_NOW = Date.UTC(2026, 0, 1, 0, 0, 0)
const question = {
  id: 1,
  type: 'single',
  content: '倒计时边界题',
  options: ['A', 'B'],
  answer: 'A',
  explanation: null,
  tags: [],
  bank_id: null,
  score: 2,
}

let wrappers: Array<ReturnType<typeof mount>> = []
let nowSpy: ReturnType<typeof vi.spyOn>

async function mountWithSecondsLeft(secondsLeft: number) {
  httpMock.post.mockResolvedValue({
    data: {
      session_id: 77,
      expires_at: new Date(FIXED_NOW + secondsLeft * 1000).toISOString(),
      questions: [question],
      revision: 0,
      draft_answers: {},
      marked_question_ids: [],
    },
  })
  const wrapper = mount(ExamDetail, { global: { plugins: [ElementPlus] } })
  wrappers.push(wrapper)
  await flushPromises()
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  sessionStorage.clear()
  vi.clearAllMocks()
  nowSpy = vi.spyOn(Date, 'now').mockReturnValue(FIXED_NOW)
  httpMock.get.mockResolvedValue({
    data: { id: 1, name: '倒计时边界考试', duration_minutes: 30, sections: [], visibility: 'private' },
  })
})

afterEach(() => {
  wrappers.forEach((wrapper) => wrapper.unmount())
  wrappers = []
  sessionStorage.clear()
  nowSpy.mockRestore()
})

describe('ExamDetail 倒计时紧急态', () => {
  it.each([
    [301, []],
    [300, ['warning']],
    [61, ['warning']],
    [60, ['danger']],
    [1, ['danger']],
  ])('剩余 %i 秒时 timer class 为 %j', async (seconds, expected) => {
    const wrapper = await mountWithSecondsLeft(seconds)
    const timer = wrapper.find('.exam-timer')
    expect(timer.exists()).toBe(true)
    const stateClasses = timer.classes().filter((name) => name === 'warning' || name === 'danger')
    expect(stateClasses).toEqual(expected)
  })

  it('倒计时样式使用等宽数字并为 reduced-motion 提供降级', () => {
    expect(examDetailSource).toContain('font-variant-numeric: tabular-nums')
    expect(examDetailSource).toContain('@media (prefers-reduced-motion: reduce)')
    expect(examDetailSource).toContain('.exam-timer.danger')
    expect(examDetailSource).toContain('animation: none')
  })

  it('窄屏顶栏把次要信息排到倒计时/提交按钮之后', () => {
    expect(examDetailSource).toContain('@media (max-width: 767px)')
    expect(examDetailSource).toContain('.top-bar-action')
    expect(examDetailSource).toContain('.exam-progress-compact')
    expect(examDetailSource).toContain('flex-wrap: wrap')
  })
})
