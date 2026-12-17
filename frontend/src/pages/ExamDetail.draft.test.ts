/**
 * Component tests for the draft restore boundaries of ``ExamDetail.vue``
 * (AUD7-04 / FutureImprovements Q32).
 *
 * AUD6-04 showed why wiring tests matter: the normalisation existed as a pure
 * helper but only the on-screen question went through it, so a legacy
 * ``"A,C"`` draft displayed as answered in the navigator while every checkbox
 * stayed empty.  These tests mount the real page and pin the whole boundary:
 * whatever enters the reactive answers map - from sessionStorage, from the
 * server session payload, or through the conflict dialog - is normalised
 * against the question list that is actually rendered, the navigator agrees
 * with it, and the first PUT carries the normalised payload.
 *
 * The heavy collaborators (router, user store, HTTP client, element-plus
 * message boxes, md-editor-v3) are module mocks; everything the assertions
 * touch - the answers state, the navigator DOM, sessionStorage and the PUT
 * body - is real.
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

// md-editor-v3 is only ever rendered after submission; the module itself just
// needs to resolve for the import graph.
vi.mock('md-editor-v3', () => ({
  MdEditor: { name: 'MdEditor', render: () => null },
  MdPreview: { name: 'MdPreview', render: () => null },
}))

import ExamDetail from './ExamDetail.vue'

const single = { id: 1, type: 'single', content: '单选', options: ['A', 'B'], answer: 'A', explanation: null, tags: [], bank_id: null, score: 2 }
const multiple = { id: 2, type: 'multiple', content: '多选', options: ['A', 'B', 'C'], answer: 'A,C', explanation: null, tags: [], bank_id: null, score: 3 }
const judge = { id: 3, type: 'judge', content: '判断', options: ['正确', '错误'], answer: '正确', explanation: null, tags: [], bank_id: null, score: 1 }
const paper = [single, multiple, judge]

const SERVER_REVISION = 2

function sessionResponse(draftAnswers: Record<string, string | string[]>) {
  return {
    data: {
      session_id: 77,
      expires_at: new Date(Date.now() + 30 * 60 * 1000).toISOString(),
      questions: paper,
      revision: SERVER_REVISION,
      draft_answers: draftAnswers,
      marked_question_ids: [],
    },
  }
}

function localDraft(overrides: Record<string, unknown>) {
  return JSON.stringify({
    userId: 9,
    examId: 1,
    sessionId: 77,
    expiresAt: new Date(Date.now() + 30 * 60 * 1000).toISOString(),
    questions: paper,
    answers: {},
    markedQuestionIds: [],
    revision: SERVER_REVISION,
    ...overrides,
  })
}

async function mountPage() {
  const wrapper = mount(ExamDetail, { global: { plugins: [ElementPlus] } })
  await flushPromises()
  await flushPromises()
  return wrapper
}

const storedDraft = (): Record<string, unknown> =>
  JSON.parse(sessionStorage.getItem('exam-draft:1') || '{}')

beforeEach(() => {
  sessionStorage.clear()
  vi.clearAllMocks()
  httpMock.get.mockResolvedValue({ data: { id: 1, name: 'AUD7-04 考试', duration_minutes: 30, sections: [] } })
})

afterEach(() => {
  sessionStorage.clear()
})

describe('ExamDetail draft restore boundaries (AUD7-04)', () => {
  it('normalises a dirty local draft on restore and PUTs the normalised payload', async () => {
    sessionStorage.setItem('exam-draft:1', localDraft({
      revision: SERVER_REVISION,
      dirty: true,
      answers: { '1': 'Z', '2': 'C,A', '3': '正确', '99': 'A' },
    }))
    httpMock.post.mockResolvedValue(sessionResponse({ '2': 'A,C' }))
    httpMock.put.mockResolvedValue({ data: { revision: 3 } })

    const wrapper = await mountPage()

    // The PUT fired by the mount flow carries the normalised map: option
    // order restored, the stale single-choice value and the removed
    // question's key gone.
    expect(httpMock.put).toHaveBeenCalledTimes(1)
    const [url, body] = httpMock.put.mock.calls[0]
    expect(url).toBe('/exams/1/sessions/77/draft')
    expect(body.answers).toEqual({ '2': ['A', 'C'], '3': '正确' })
    expect(body.expected_revision).toBe(SERVER_REVISION)

    // The navigator agrees with the stored state, not with the legacy draft.
    const states = wrapper.findAll('.navigator-cell').map((cell) =>
      ['state-answered', 'state-unanswered'].find((cls) => cell.classes().includes(cls)),
    )
    expect(states).toEqual(['state-unanswered', 'state-answered', 'state-answered'])
    expect(wrapper.text()).toContain('已答 2 / 3 题')

    // The persisted draft is the normalised state, so a reload cannot
    // reintroduce the legacy payload.
    expect(storedDraft().answers).toEqual({ '2': ['A', 'C'], '3': '正确' })

    wrapper.unmount()
  })

  it('normalises a server-only draft on first load without dirtying the draft', async () => {
    httpMock.post.mockResolvedValue(sessionResponse({ '1': 'Z', '2': 'A,C', '99': 'x' }))

    const wrapper = await mountPage()

    // A clean restore stays synced: nothing to PUT.
    expect(httpMock.put).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('已答 1 / 3 题')
    expect(wrapper.findAll('.navigator-cell.state-answered')).toHaveLength(1)
    expect(wrapper.findAll('.navigator-cell.state-unanswered')).toHaveLength(2)
    expect(storedDraft().answers).toEqual({ '2': ['A', 'C'] })

    wrapper.unmount()
  })

  it('normalises the server answers accepted through the conflict dialog', async () => {
    // An unsynced local edit older than the server revision opens the
    // conflict choice instead of applying silently.
    sessionStorage.setItem('exam-draft:1', localDraft({
      revision: 1,
      dirty: true,
      answers: { '2': ['B'] },
    }))
    httpMock.post.mockResolvedValue(sessionResponse({ '1': 'A,B', '2': 'A,C' }))
    // Another tab keeps winning: the mount-time PUT is rejected with the
    // conflict context again, which keeps the banner on screen for the user
    // (and for this test) to make the explicit choice.
    httpMock.put.mockRejectedValue({
      response: {
        status: 409,
        data: { detail: { code: 'DRAFT_CONFLICT', context: {
          server_revision: SERVER_REVISION,
          server_answers: { '1': 'A,B', '2': 'A,C' },
          server_marked_question_ids: [],
        } } },
      },
    })

    const wrapper = await mountPage()
    expect(wrapper.text()).toContain('草稿冲突：请选择保留哪个版本')
    expect(wrapper.text()).toContain('另一个标签页保存了更新的草稿。')
    expect(wrapper.text()).toContain('使用服务器草稿')

    const useServer = wrapper.findAll('button').find((node) => node.text() === '使用服务器草稿')
    expect(useServer).toBeDefined()
    await useServer!.trigger('click')
    await flushPromises()

    // The server map lands in state exactly as normalised: the legacy
    // multi-style single choice keeps its first valid option, the multiple
    // choice becomes the option-ordered set - and the local draft is
    // overwritten with it.
    expect(storedDraft().answers).toEqual({ '1': 'A', '2': ['A', 'C'] })
    expect(wrapper.text()).toContain('已答 2 / 3 题')
    expect(wrapper.findAll('.navigator-cell.state-answered')).toHaveLength(2)
    expect(wrapper.text()).not.toContain('使用服务器草稿')

    wrapper.unmount()
  })
})
