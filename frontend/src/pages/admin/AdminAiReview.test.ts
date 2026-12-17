/**
 * Q108 组件验收：题库筛选必须独立于运行选择。
 *
 * 第十四轮审计的页面缺陷：题库输入框被放在 `v-if="activeRun"` 的候选卡片
 * 里，未选 run 时无法查询；而且填入题库 ID 后请求仍会带上当前 run 选出的
 * 批次条件（bank_id=B 与 batch_id=A 的批次），组合出永远查不到结果的参数。
 * 这里 mount 真实页面，用请求参数与视图标题钉住状态机：
 *   - 未选 run 输入题库 ID → 请求带 bank_id、不带 run_id/batch_id；
 *   - 先选批次再切题库 → 批次条件被清空且不再随请求发送；
 *   - 选中运行行 → 题库筛选清空、回到运行视图。
 *
 * HTTP 客户端是模块 mock，其余（筛选控件、标题、请求参数）都是真实路径。
 */

import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus, { ElInputNumber, ElMessageBox, ElSelect, ElTable } from 'element-plus'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const httpMock = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  delete: vi.fn(),
}))

vi.mock('../../services/http', () => ({ default: httpMock }))

import AdminAiReview from './AdminAiReview.vue'

const runRow = {
  run_id: 11,
  bank_id: 1,
  status: 'running',
  source_status: 'ready',
  snapshot_question_count: 5,
  pending_count: 2,
  created_at: '2026-09-30T00:00:00Z',
}

/** 最近一次 `/ai-review/proposals` 请求的 params（没有则 undefined）。 */
function lastProposalParams(): Record<string, unknown> | undefined {
  const calls = httpMock.get.mock.calls.filter((call) => call[0] === '/ai-review/proposals')
  const last = calls[calls.length - 1]
  return (last?.[1] as { params?: Record<string, unknown> } | undefined)?.params
}

/** 经事件边界设置题库筛选（等价于用户在输入框里改值：v-model + change）。 */
async function setBankFilter(wrapper: ReturnType<typeof mountPage>, value: number) {
  const bankInput = wrapper.findComponent(ElInputNumber)
  bankInput.vm.$emit('update:modelValue', value)
  bankInput.vm.$emit('change', value)
  await flushPromises()
}

/** 经事件边界选中运行行（等价于点击表格行触发的 current-change）。 */
async function selectRunRow(wrapper: ReturnType<typeof mountPage>) {
  wrapper.findComponent(ElTable).vm.$emit('current-change', runRow)
  await flushPromises()
}

function mountPage() {
  return mount(AdminAiReview, { global: { plugins: [ElementPlus] } })
}

beforeEach(() => {
  vi.clearAllMocks()
  httpMock.get.mockImplementation((url: string) => {
    if (url === '/ai-review/runs') return Promise.resolve({ data: { runs: [], total: 0 } })
    if (url === '/ai-review/batches') return Promise.resolve({ data: { batches: [] } })
    return Promise.resolve({ data: { proposals: [], total: 0 } })
  })
})

describe('AdminAiReview 筛选状态机（Q108）', () => {
  it('未选 run 也能按题库 ID 跨运行查询：请求带 bank_id、不带 run_id/batch_id', async () => {
    const wrapper = mountPage()
    await flushPromises()
    // 未选 run、未填题库：候选卡片不存在，也没有候选请求。
    expect(wrapper.text()).not.toContain('的候选')
    expect(lastProposalParams()).toBeUndefined()

    await setBankFilter(wrapper, 7)

    expect(wrapper.text()).toContain('题库 #7 的候选（跨运行）')
    expect(lastProposalParams()).toMatchObject({ bank_id: 7 })
    expect(lastProposalParams()!.run_id).toBeUndefined()
    expect(lastProposalParams()!.batch_id).toBeUndefined()
    wrapper.unmount()
  })

  it('先选批次再切换到题库视图：批次条件被清空且不再随请求发送', async () => {
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/ai-review/runs') {
        return Promise.resolve({ data: { runs: [runRow], total: 1 } })
      }
      if (url === '/ai-review/batches') {
        return Promise.resolve({
          data: {
            batches: [
              {
                batch_id: 5, run_id: 11, item_count: 3, pending_count: 2,
                idempotency_key: 'b5', created_at: null,
              },
            ],
          },
        })
      }
      return Promise.resolve({ data: { proposals: [], total: 0 } })
    })
    const wrapper = mountPage()
    await flushPromises()

    // 选中运行行 → 运行视图。
    await selectRunRow(wrapper)
    expect(wrapper.text()).toContain('运行 #11 的候选')
    expect(lastProposalParams()).toMatchObject({ run_id: 11 })

    // 选择批次 → 请求带上批次条件（status/kind/risk/batch 依次为第 0~3 个下拉）。
    const batchSelect = wrapper.findAllComponents(ElSelect)[3]!
    batchSelect.vm.$emit('update:modelValue', 5)
    batchSelect.vm.$emit('change', 5)
    await flushPromises()
    expect(lastProposalParams()).toMatchObject({ run_id: 11, batch_id: 5 })

    // 切换到题库视图 → 批次条件被清空、请求不再带 run_id/batch_id。
    await setBankFilter(wrapper, 9)
    expect(wrapper.text()).toContain('题库 #9 的候选（跨运行）')
    expect(lastProposalParams()).toMatchObject({ bank_id: 9 })
    expect(lastProposalParams()!.run_id).toBeUndefined()
    expect(lastProposalParams()!.batch_id).toBeUndefined()
    wrapper.unmount()
  })

  it('选中运行行会清空题库筛选并回到运行视图', async () => {
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/ai-review/runs') {
        return Promise.resolve({ data: { runs: [runRow], total: 1 } })
      }
      if (url === '/ai-review/batches') return Promise.resolve({ data: { batches: [] } })
      return Promise.resolve({ data: { proposals: [], total: 0 } })
    })
    const wrapper = mountPage()
    await flushPromises()

    await setBankFilter(wrapper, 7)
    expect(wrapper.text()).toContain('题库 #7 的候选（跨运行）')

    await selectRunRow(wrapper)

    expect(wrapper.text()).toContain('运行 #11 的候选')
    expect(wrapper.text()).not.toContain('跨运行')
    expect(lastProposalParams()).toMatchObject({ run_id: 11 })
    expect(lastProposalParams()!.bank_id).toBeUndefined()
    wrapper.unmount()
  })
})

describe('AdminAiReview 乱序响应守卫（Q112）', () => {
  /** 手动解析的 deferred：由测试决定请求完成时机。 */
  function deferred<T>() {
    let resolve!: (value: T) => void
    const promise = new Promise<T>((r) => {
      resolve = r
    })
    return { promise, resolve }
  }

  const proposalRow = (id: number, summary: string) => ({
    item_id: id,
    question_id: 1,
    batch_id: null,
    kind: 'format_fix',
    summary,
    risk_flags: [],
    status: 'pending',
  })

  it('旧题库请求晚返回不覆盖已切换到的运行视图（审计复现场景）', async () => {
    const bankReq = deferred<unknown>()
    const runReq = deferred<unknown>()
    let proposalCalls = 0
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/ai-review/runs') {
        return Promise.resolve({ data: { runs: [runRow], total: 1 } })
      }
      if (url === '/ai-review/batches') return Promise.resolve({ data: { batches: [] } })
      proposalCalls += 1
      if (proposalCalls === 1) return bankReq.promise // 题库 #7：故意慢
      return runReq.promise // 运行 #11
    })
    const wrapper = mountPage()
    await flushPromises()

    // 1) 题库 #7 的请求挂起；随后切到运行视图。
    await setBankFilter(wrapper, 7)
    expect(wrapper.text()).toContain('题库 #7 的候选（跨运行）')
    wrapper.findComponent(ElTable).vm.$emit('current-change', runRow)
    await flushPromises()
    expect(wrapper.text()).toContain('运行 #11 的候选')

    // 2) 运行请求先返回：视图显示 CURRENT_RUN。
    runReq.resolve({ data: { proposals: [proposalRow(11, 'CURRENT_RUN')], total: 1 } })
    await flushPromises()
    expect(wrapper.text()).toContain('CURRENT_RUN')

    // 3) 旧题库请求晚返回：不得覆盖运行视图（当前实现按序号丢弃）。
    bankReq.resolve({ data: { proposals: [proposalRow(111, 'OLD_BANK')], total: 1 } })
    await flushPromises()
    expect(wrapper.text()).toContain('运行 #11 的候选')
    expect(wrapper.text()).toContain('CURRENT_RUN')
    expect(wrapper.text()).not.toContain('OLD_BANK')
    wrapper.unmount()
  })

  it('清空视图后晚返回的旧请求不写列表', async () => {
    const bankReq = deferred<unknown>()
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/ai-review/runs') {
        return Promise.resolve({ data: { runs: [], total: 0 } })
      }
      if (url === '/ai-review/batches') return Promise.resolve({ data: { batches: [] } })
      return bankReq.promise
    })
    const wrapper = mountPage()
    await flushPromises()

    await setBankFilter(wrapper, 7)
    expect(wrapper.text()).toContain('题库 #7 的候选（跨运行）')

    // 取消选中运行行（current-change=null）→ 视图清空并使在途请求失效。
    wrapper.findComponent(ElTable).vm.$emit('current-change', null)
    await flushPromises()
    expect(wrapper.text()).not.toContain('的候选')

    bankReq.resolve({ data: { proposals: [proposalRow(111, 'OLD_BANK')], total: 1 } })
    await flushPromises()
    expect(wrapper.text()).not.toContain('OLD_BANK')
    wrapper.unmount()
  })
})

describe('AdminAiReview 批次/运行列表乱序守卫（Q114）', () => {
  /** 手动解析的 deferred：由测试决定请求完成时机。 */
  function deferred<T>() {
    let resolve!: (value: T) => void
    const promise = new Promise<T>((r) => {
      resolve = r
    })
    return { promise, resolve }
  }

  /** 读取 <script setup> 内部状态——断言「旧响应不写回」用状态本身。 */
  function internalState(wrapper: ReturnType<typeof mountPage>) {
    const instance = wrapper.vm.$ as unknown as {
      setupState: {
        batches: Array<{ batch_id: number }>
        runs: Array<{ run_id: number }>
      }
    }
    return instance.setupState
  }

  const runRowB = { ...runRow, run_id: 12 }
  const batchRow = (id: number) => ({
    batch_id: id,
    run_id: 11,
    item_count: 3,
    pending_count: 1,
    idempotency_key: `b${id}`,
    created_at: null,
  })

  it('切到运行 B 后，A 的旧批次响应晚返回不覆盖 B 的批次列表（审计复现）', async () => {
    const batchAReq = deferred<unknown>()
    const batchBReq = deferred<unknown>()
    let batchCalls = 0
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/ai-review/runs') {
        return Promise.resolve({ data: { runs: [runRow, runRowB], total: 2 } })
      }
      if (url === '/ai-review/batches') {
        batchCalls += 1
        return batchCalls === 1 ? batchAReq.promise : batchBReq.promise
      }
      return Promise.resolve({ data: { proposals: [], total: 0 } })
    })
    const wrapper = mountPage()
    await flushPromises()

    // 1) 选中运行 A：批次请求挂起。
    wrapper.findComponent(ElTable).vm.$emit('current-change', runRow)
    await flushPromises()

    // 2) 快速切到运行 B：第二次批次请求发出（A 的仍挂起）。
    wrapper.findComponent(ElTable).vm.$emit('current-change', runRowB)
    await flushPromises()

    // 3) B 的响应先返回 → 批次列表为 B 的 [6]。
    batchBReq.resolve({ data: { batches: [batchRow(6)] } })
    await flushPromises()
    expect(internalState(wrapper).batches.map((b) => b.batch_id)).toEqual([6])

    // 4) A 的旧响应晚返回 → 按序号丢弃，不得用 [5] 覆盖 [6]。
    batchAReq.resolve({ data: { batches: [batchRow(5)] } })
    await flushPromises()
    expect(internalState(wrapper).batches.map((b) => b.batch_id)).toEqual([6])
    wrapper.unmount()
  })

  it('清空运行后晚返回的旧批次响应不写列表', async () => {
    const batchAReq = deferred<unknown>()
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/ai-review/runs') {
        return Promise.resolve({ data: { runs: [runRow], total: 1 } })
      }
      if (url === '/ai-review/batches') return batchAReq.promise
      return Promise.resolve({ data: { proposals: [], total: 0 } })
    })
    const wrapper = mountPage()
    await flushPromises()

    wrapper.findComponent(ElTable).vm.$emit('current-change', runRow)
    await flushPromises()

    // 取消选中（current-change=null）→ 清空视图并使在途批次请求失效。
    wrapper.findComponent(ElTable).vm.$emit('current-change', null)
    await flushPromises()
    expect(internalState(wrapper).batches).toEqual([])

    batchAReq.resolve({ data: { batches: [batchRow(5)] } })
    await flushPromises()
    expect(internalState(wrapper).batches).toEqual([])
    wrapper.unmount()
  })

  it('运行列表刷新交错时，旧响应晚返回不覆盖新分页（同原则覆盖）', async () => {
    const firstReq = deferred<unknown>()
    const secondReq = deferred<unknown>()
    let runCalls = 0
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/ai-review/runs') {
        runCalls += 1
        return runCalls === 1 ? firstReq.promise : secondReq.promise
      }
      if (url === '/ai-review/batches') return Promise.resolve({ data: { batches: [] } })
      return Promise.resolve({ data: { proposals: [], total: 0 } })
    })
    const wrapper = mountPage()
    await flushPromises()

    // 刷新按钮触发第二次请求（首次挂载的请求仍挂起）。
    const refresh = wrapper.findAll('button').find((b) => b.text() === '刷新')!
    await refresh.trigger('click')
    await flushPromises()

    // 新请求先返回 → 列表写 [runRowB]。
    secondReq.resolve({ data: { runs: [runRowB], total: 2 } })
    await flushPromises()
    expect(internalState(wrapper).runs.map((r) => r.run_id)).toEqual([12])

    // 旧请求（挂载时的首次）晚返回 → 丢弃，不得改写当前分页。
    firstReq.resolve({ data: { runs: [runRow, runRowB], total: 2 } })
    await flushPromises()
    expect(internalState(wrapper).runs.map((r) => r.run_id)).toEqual([12])
    wrapper.unmount()
  })
})

describe('AdminAiReview 详情弹窗：完整题目上下文与决策文案（Q127/Q128）', () => {
  const proposal = {
    item_id: 6,
    run_id: 11,
    batch_id: 6,
    question_id: 6,
    kind: 'answer_fix',
    status: 'pending',
    summary: '答案纠错：上海 → 北京',
    risk_flags: [],
    before_snapshot: null,
    after_payload: { answer: '北京' },
    citations: [],
  }

  const singleQuestion = {
    type: 'single',
    content: '中华人民共和国的首都是哪里？',
    options: ['北京', '上海', '广州', '深圳'],
    answer: '上海',
    explanation: null,
    tags: ['地理'],
    base_question_hash: 'h1',
  }

  function mockDetail(questionCurrent: unknown) {
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/ai-review/runs') return Promise.resolve({ data: { runs: [runRow], total: 1 } })
      if (url === '/ai-review/batches') return Promise.resolve({ data: { batches: [] } })
      if (url === '/ai-review/proposals') {
        return Promise.resolve({ data: { proposals: [proposal], total: 1 } })
      }
      if (url.startsWith('/ai-review/proposals/')) {
        return Promise.resolve({ data: { ...proposal, question_current: questionCurrent } })
      }
      if (url === '/ai-review/citations') return Promise.resolve({ data: { citations: [] } })
      return Promise.resolve({ data: {} })
    })
  }

  /**
   * 选中运行行并点开某条候选的详情弹窗（按按钮文案定位）。
   * 注意：`el-dialog` 未设 append-to-body，测试环境下渲染在组件树内，
   * 所以断言走 `wrapper.text()`，不是 `document.body`。
   */
  async function openDialog(wrapper: ReturnType<typeof mountPage>, label: string) {
    wrapper.findComponent(ElTable).vm.$emit('current-change', runRow)
    await flushPromises()
    const button = wrapper.findAll('button').find((b) => b.text() === label)
    expect(button, `未找到按钮：${label}`).toBeTruthy()
    await button!.trigger('click')
    await flushPromises()
  }

  it('候选只改 answer 时，弹窗仍展示题干/选项/答案/标签的完整上下文', async () => {
    mockDetail(singleQuestion)
    const wrapper = mountPage()
    await flushPromises()
    await openDialog(wrapper, '接受')

    const text = wrapper.text()
    expect(text).toContain('题目当前内容')
    expect(text).toContain('中华人民共和国的首都是哪里？')
    expect(text).toContain('单选题')
    expect(text).toContain('地理')
    expect(text).toContain('深圳')
    expect(text).toContain('当前答案')
    expect(text).toContain('本次候选的字段 diff')
    wrapper.unmount()
  })

  it('多选答案的 JSON 数组字符串被解析为逐项可读形式', async () => {
    mockDetail({
      ...singleQuestion,
      type: 'multiple',
      content: '以下哪些是哺乳动物？',
      options: ['鲸鱼', '海龟', '海豚', '企鹅'],
      answer: '["鲸鱼", "海豚"]',
      tags: ['生物'],
    })
    const wrapper = mountPage()
    await flushPromises()
    await openDialog(wrapper, '接受')

    const text = wrapper.text()
    expect(text).toContain('多选题')
    expect(text).toContain('鲸鱼、海豚')
    wrapper.unmount()
  })

  it('决策文案写明后果，且不再出现「按载荷接受」这类术语', async () => {
    mockDetail(singleQuestion)
    const wrapper = mountPage()
    await flushPromises()
    await openDialog(wrapper, '接受')

    const text = wrapper.text()
    expect(text).toContain('写入正式题库')
    expect(text).toContain('尚未写入题库')
    expect(text).toContain('接受候选内容')
    expect(text).not.toContain('按载荷接受')
    wrapper.unmount()
  })

  it('「接受」模式字段只读，「编辑后接受」模式才可编辑并可保存', async () => {
    mockDetail(singleQuestion)
    const wrapper = mountPage()
    await flushPromises()
    await openDialog(wrapper, '接受')
    // 接受模式：只有「审核意见」一个 textarea，且没有「保存编辑并接受」。
    expect(wrapper.findAll('textarea').length).toBe(1)
    expect(wrapper.text()).not.toContain('保存编辑并接受')
    wrapper.unmount()

    const wrapper2 = mountPage()
    await flushPromises()
    await openDialog(wrapper2, '编辑后接受')
    // 编辑模式：全部可编辑字段（content/options/answer/explanation/tags）+ 审核意见 = 6 个输入框
    // （Q153：即使候选没给建议字段，也能直接编辑题目并保存）。
    expect(wrapper2.findAll('textarea').length).toBe(6)
    expect(wrapper2.text()).toContain('保存编辑并接受')
    wrapper2.unmount()
  })

  it('options/tags/explanation 为 NULL 时「编辑后接受」可提交且只提交改动字段（Q153 回归）', async () => {
    mockDetail({
      type: 'single', content: '题干', options: null, answer: 'A',
      explanation: null, tags: null, base_question_hash: 'h',
    })
    httpMock.post.mockResolvedValue({ data: { ok: true, item_id: 6 } })
    const wrapper = mountPage()
    await flushPromises()
    await openDialog(wrapper, '编辑后接受')

    // 只改题干（第一个可编辑字段），options/tags/explanation 均保持 NULL、不应被提交。
    const textareas = wrapper.findAll('textarea')
    await textareas[0].setValue('新的题干')
    const save = wrapper.findAll('button').find((b) => b.text() === '保存编辑并接受')!
    expect(save, '未找到保存按钮').toBeTruthy()
    await save.trigger('click')
    await flushPromises()

    const call = httpMock.post.mock.calls.find((c) => String(c[0]).endsWith('/decision'))
    expect(call, '请求未发出（NULL 容器字段被空串 JSON.parse 卡住）').toBeTruthy()
    const body = call![1] as Record<string, unknown>
    const edited = body.edited_after as Record<string, unknown>
    expect(edited.content).toBe('新的题干')
    // agent 提案的 answer 必须保留提交（不能因“只提交改动字段”被丢弃）
    expect(edited.answer).toBe('北京')
    expect(edited.options).toBeUndefined()
    expect(edited.tags).toBeUndefined()
    expect(edited.explanation).toBeUndefined()
  })

  it('agent 提案字段与管理员改动字段都要提交（提案不被丢弃，Q153 P1 回归）', async () => {
    mockDetail({
      type: 'single', content: '题干', options: ['A', 'B'], answer: 'A',
      explanation: '原解析', tags: ['t'], base_question_hash: 'h',
    })
    httpMock.post.mockResolvedValue({ data: { ok: true, item_id: 6 } })
    const wrapper = mountPage()
    await flushPromises()
    await openDialog(wrapper, '编辑后接受')

    // 只改 explanation（字段顺序 content/options/answer/explanation/tags → 索引 3）。
    const textareas = wrapper.findAll('textarea')
    await textareas[3].setValue('管理员改的解析')
    await wrapper.findAll('button').find((b) => b.text() === '保存编辑并接受')!.trigger('click')
    await flushPromises()

    const call = httpMock.post.mock.calls.find((c) => String(c[0]).endsWith('/decision'))!
    const edited = (call[1] as Record<string, unknown>).edited_after as Record<string, unknown>
    // agent 提案的 answer 与管理员改的 explanation 都在。
    expect(edited.answer).toBe('北京')
    expect(edited.explanation).toBe('管理员改的解析')
  })

  it('题目已不存在时给出明确提示而不是空白', async () => {
    mockDetail(null)
    const wrapper = mountPage()
    await flushPromises()
    await openDialog(wrapper, '接受')

    expect(wrapper.text()).toContain('题目已不存在')
    wrapper.unmount()
  })
})


describe('AdminAiReview 原文定位可读化与预览高亮（Q129）', () => {
  const proposal = {
    item_id: 6,
    run_id: 11,
    batch_id: 6,
    question_id: 6,
    kind: 'answer_fix',
    status: 'pending',
    summary: '答案纠错',
    risk_flags: [],
    before_snapshot: null,
    after_payload: { answer: '北京' },
    citations: [],
  }

  const question = {
    type: 'single',
    content: '中华人民共和国的首都是哪里？',
    options: ['北京', '上海', '广州', '深圳'],
    answer: '上海',
    explanation: null,
    tags: ['地理'],
    base_question_hash: 'h1',
  }

  function mockWithCitations(citations: unknown[]) {
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/ai-review/runs') return Promise.resolve({ data: { runs: [runRow], total: 1 } })
      if (url === '/ai-review/batches') return Promise.resolve({ data: { batches: [] } })
      if (url === '/ai-review/proposals') {
        return Promise.resolve({ data: { proposals: [proposal], total: 1 } })
      }
      if (url.startsWith('/ai-review/proposals/')) {
        return Promise.resolve({
          data: { ...proposal, question_current: question, citations },
        })
      }
      if (url === '/ai-review/citations') return Promise.resolve({ data: { citations: [] } })
      return Promise.resolve({ data: {} })
    })
  }

  async function openDialog(wrapper: ReturnType<typeof mountPage>) {
    wrapper.findComponent(ElTable).vm.$emit('current-change', runRow)
    await flushPromises()
    const button = wrapper.findAll('button').find((b) => b.text() === '接受')
    expect(button, '未找到「接受」按钮').toBeTruthy()
    await button!.trigger('click')
    await flushPromises()
  }

  it('docx 定位渲染为可读描述，不再塞原始 JSON', async () => {
    mockWithCitations([
      {
        citation_id: 1,
        chunk_id: 5,
        source_version_id: 1,
        ordinal: 0,
        excerpt: '海龟和企鹅不是哺乳动物。',
        chunk_locator: {
          kind: 'docx',
          spans: [
            { kind: 'docx_paragraph', block: 3 },
            { kind: 'docx_paragraph', block: 4, heading_level: 2 },
            { kind: 'docx_table_cell', table: 1, row: 0, column: 0 },
          ],
        },
        chunk_preview: '生物 鲸鱼和海豚都是哺乳动物；海龟和企鹅不是哺乳动物。',
      },
    ])
    const wrapper = mountPage()
    await flushPromises()
    await openDialog(wrapper)

    const text = wrapper.text()
    // block 3/4 → +1 → 4–5；表格单元格与标题各计数一次。
    expect(text).toContain('DOCX 第 4–5 块')
    expect(text).toContain('含 1 个表格单元格')
    expect(text).toContain('含 1 个标题')
    expect(text).not.toContain('"kind"')
    wrapper.unmount()
  })

  it('pdf 定位显示页码，且兼容没有 kind 的旧 locator', async () => {
    mockWithCitations([
      {
        citation_id: 2,
        chunk_id: 9,
        source_version_id: 1,
        ordinal: 0,
        excerpt: '牛顿第二定律',
        chunk_locator: { kind: 'pdf_page', page: 2, spans: [{ kind: 'pdf_page', page: 2 }] },
        chunk_preview: '牛顿第二定律 描述了力与加速度的关系。',
      },
    ])
    const wrapper = mountPage()
    await flushPromises()
    await openDialog(wrapper)
    expect(wrapper.text()).toContain('PDF 第 2 页')
    wrapper.unmount()

    mockWithCitations([
      {
        citation_id: 3,
        chunk_id: 9,
        source_version_id: 1,
        ordinal: 0,
        excerpt: '牛顿第二定律',
        chunk_locator: { page: 1 },
        chunk_preview: '牛顿第二定律 描述了力与加速度的关系。',
      },
    ])
    const wrapper2 = mountPage()
    await flushPromises()
    await openDialog(wrapper2)
    expect(wrapper2.text()).toContain('PDF 第 1 页')
    wrapper2.unmount()
  })

  it('原文预览高亮摘录，并在预览不含摘录时显式提示', async () => {
    mockWithCitations([
      {
        citation_id: 4,
        chunk_id: 5,
        source_version_id: 1,
        ordinal: 0,
        excerpt: '海龟和企鹅不是哺乳动物。',
        chunk_locator: { kind: 'docx', spans: [{ kind: 'docx_paragraph', block: 0 }] },
        chunk_preview: '生物 鲸鱼和海豚都是哺乳动物；海龟和企鹅不是哺乳动物。',
      },
    ])
    const wrapper = mountPage()
    await flushPromises()
    await openDialog(wrapper)
    expect(wrapper.html()).toContain('<mark class="excerpt-hit">海龟和企鹅不是哺乳动物。</mark>')
    expect(wrapper.text()).not.toContain('摘录不在预览范围内')
    wrapper.unmount()

    mockWithCitations([
      {
        citation_id: 5,
        chunk_id: 5,
        source_version_id: 1,
        ordinal: 0,
        excerpt: '这段摘录不在预览窗口里。',
        chunk_locator: { kind: 'docx', spans: [{ kind: 'docx_paragraph', block: 0 }] },
        chunk_preview: '生物 鲸鱼和海豚都是哺乳动物。',
      },
    ])
    const wrapper2 = mountPage()
    await flushPromises()
    await openDialog(wrapper2)
    expect(wrapper2.text()).toContain('摘录不在预览范围内')
    wrapper2.unmount()
  })
})

describe('AdminAiReview 接受全部待审二次确认（P2）', () => {
  const pendingRow = {
    item_id: 21,
    run_id: 11,
    batch_id: 6,
    question_id: 21,
    kind: 'answer_fix',
    status: 'pending',
    summary: '答案纠错：上海 → 北京',
    risk_flags: [],
    before_snapshot: null,
    after_payload: { answer: '北京' },
    citations: [],
  }

  /** 运行/批次/候选列表都返回一条 pending 候选，供「接受全部待审」分页拉取。 */
  function mockLists() {
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/ai-review/runs') return Promise.resolve({ data: { runs: [runRow], total: 1 } })
      if (url === '/ai-review/batches') return Promise.resolve({ data: { batches: [] } })
      if (url === '/ai-review/proposals') {
        return Promise.resolve({ data: { proposals: [pendingRow], total: 1 } })
      }
      return Promise.resolve({ data: {} })
    })
  }

  /** 选中运行行，使候选卡片与「接受全部待审」按钮可用。 */
  async function mountOnRun() {
    const wrapper = mountPage()
    await flushPromises()
    wrapper.findComponent(ElTable).vm.$emit('current-change', runRow)
    await flushPromises()
    return wrapper
  }

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('点「接受全部待审」先弹确认框；取消时不发任何 batch-decision 请求', async () => {
    mockLists()
    const confirmSpy = vi.spyOn(ElMessageBox, 'confirm')
    confirmSpy.mockRejectedValue(new Error('cancel'))
    const wrapper = await mountOnRun()

    const button = wrapper.findAll('button').find((b) => b.text() === '接受全部待审')
    expect(button, '未找到「接受全部待审」按钮').toBeTruthy()
    await button!.trigger('click')
    await flushPromises()

    // 确认框必须弹出；文案区分「尝试提交 N 条」与「实际接受数以结果为准」，不自相矛盾。
    expect(confirmSpy).toHaveBeenCalledTimes(1)
    const message = String(confirmSpy.mock.calls[0]![0])
    expect(message).toContain('尝试提交 1 条')
    expect(message).toContain('正式题库')
    expect(message).toContain('批次/类型/风险')
    expect(message).toContain('实际接受数以处理结果为准')
    // 旧措辞「将接受 N 条」与「带风险标记的候选会被拒绝」自相矛盾，必须消失。
    expect(message).not.toContain('将接受')

    // 用户取消：一条写请求都不能发出。
    const batchCalls = httpMock.post.mock.calls.filter((c) =>
      String(c[0]).includes('batch-decision'),
    )
    expect(batchCalls).toHaveLength(0)
    wrapper.unmount()
  })

  it('确认框弹出期间（confirm 未 resolve）按钮不处于 loading：batchLoading/batchFetching 均为 false', async () => {
    mockLists()
    let resolveConfirm!: (value: unknown) => void
    const confirmSpy = vi.spyOn(ElMessageBox, 'confirm')
    confirmSpy.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveConfirm = resolve
        }) as never,
    )
    httpMock.post.mockResolvedValue({ data: { accepted_count: 1, failed_count: 0 } })
    const wrapper = await mountOnRun()

    await wrapper.findAll('button').find((b) => b.text() === '接受全部待审')!.trigger('click')
    await flushPromises()

    // 确认框已弹出但尚未 resolve：此时不应有任何 loading 态（对齐 deleteCurrent 的确认后再置 loading）。
    expect(confirmSpy).toHaveBeenCalledTimes(1)
    const state = (wrapper.vm.$ as unknown as {
      setupState: { batchLoading: boolean; batchFetching: boolean }
    }).setupState
    expect(state.batchLoading).toBe(false)
    expect(state.batchFetching).toBe(false)

    // 收尾：确认后正常进入提交流程（不应抛错）。
    resolveConfirm({ action: 'confirm' })
    await flushPromises()
    wrapper.unmount()
  })

  it('确认后发出 batch-decision 请求，且 decision 为 accept', async () => {
    mockLists()
    const confirmSpy = vi.spyOn(ElMessageBox, 'confirm')
    confirmSpy.mockResolvedValue({ action: 'confirm' } as never)
    httpMock.post.mockResolvedValue({ data: { accepted_count: 1, failed_count: 0 } })
    const wrapper = await mountOnRun()

    await wrapper.findComponent(ElTable).vm.$nextTick()
    await wrapper.findAll('button').find((b) => b.text() === '接受全部待审')!.trigger('click')
    await flushPromises()

    const batchCalls = httpMock.post.mock.calls.filter((c) =>
      String(c[0]).includes('batch-decision'),
    )
    expect(batchCalls.length).toBeGreaterThan(0)
    const body = batchCalls[0]![1] as Record<string, unknown>
    expect(body.decision).toBe('accept')
    expect(body.item_ids).toContain(21)
    wrapper.unmount()
  })
})

describe('AdminAiReview 删除候选按钮仅对待审候选显示（P3）', () => {
  /** 详情对象带指定 status；列表行也带同一 status，决定列表里出现「接受」还是「查看」入口。 */
  function mockDetailWithStatus(status: string) {
    const row = {
      item_id: 31,
      run_id: 11,
      batch_id: 6,
      question_id: 31,
      kind: 'answer_fix',
      status,
      summary: '答案纠错',
      risk_flags: [],
      before_snapshot: null,
      after_payload: { answer: '北京' },
      citations: [],
    }
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/ai-review/runs') return Promise.resolve({ data: { runs: [runRow], total: 1 } })
      if (url === '/ai-review/batches') return Promise.resolve({ data: { batches: [] } })
      if (url === '/ai-review/proposals') {
        return Promise.resolve({ data: { proposals: [row], total: 1 } })
      }
      if (url.startsWith('/ai-review/proposals/')) {
        return Promise.resolve({
          data: {
            ...row,
            question_current: {
              type: 'single',
              content: '中华人民共和国的首都是哪里？',
              options: ['北京', '上海'],
              answer: '上海',
              explanation: null,
              tags: [],
              base_question_hash: 'h',
            },
          },
        })
      }
      if (url === '/ai-review/citations') return Promise.resolve({ data: { citations: [] } })
      return Promise.resolve({ data: {} })
    })
  }

  async function openDialog(wrapper: ReturnType<typeof mountPage>, label: string) {
    wrapper.findComponent(ElTable).vm.$emit('current-change', runRow)
    await flushPromises()
    const button = wrapper.findAll('button').find((b) => b.text() === label)
    expect(button, `未找到按钮：${label}`).toBeTruthy()
    await button!.trigger('click')
    await flushPromises()
  }

  it('候选状态为非 pending 时不渲染「删除候选」按钮', async () => {
    mockDetailWithStatus('accepted')
    const wrapper = mountPage()
    await flushPromises()
    // 非 pending 行在列表里只给「查看」入口。
    await openDialog(wrapper, '查看')

    const text = wrapper.text()
    expect(text).toContain('已接受')
    expect(text).not.toContain('删除候选')
    expect(text).not.toContain('接受候选内容')
    expect(text).not.toContain('保存编辑并接受')
    wrapper.unmount()
  })

  it('候选状态为 pending 时渲染「删除候选」按钮', async () => {
    mockDetailWithStatus('pending')
    const wrapper = mountPage()
    await flushPromises()
    await openDialog(wrapper, '接受')

    expect(wrapper.text()).toContain('删除候选')
    wrapper.unmount()
  })
})

describe('AdminAiReview 候选列表行内删除（2026-12-18 实机反馈）', () => {
  const pendingRow = {
    item_id: 41,
    run_id: 11,
    batch_id: 6,
    question_id: 41,
    kind: 'answer_fix',
    status: 'pending',
    summary: '答案纠错',
    risk_flags: [],
    before_snapshot: null,
    after_payload: { answer: '北京' },
    citations: [],
  }

  function mockPendingRow() {
    httpMock.get.mockImplementation((url: string) => {
      if (url === '/ai-review/runs') return Promise.resolve({ data: { runs: [runRow], total: 1 } })
      if (url === '/ai-review/batches') return Promise.resolve({ data: { batches: [] } })
      if (url === '/ai-review/proposals') {
        return Promise.resolve({ data: { proposals: [pendingRow], total: 1 } })
      }
      return Promise.resolve({ data: {} })
    })
  }

  async function mountOnRun() {
    const wrapper = mountPage()
    await flushPromises()
    wrapper.findComponent(ElTable).vm.$emit('current-change', runRow)
    await flushPromises()
    return wrapper
  }

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('待审候选的列表行有「删除」按钮，确认后调用 DELETE /ai-review/proposals/{id}', async () => {
    mockPendingRow()
    const confirmSpy = vi.spyOn(ElMessageBox, 'confirm')
    confirmSpy.mockResolvedValue({ action: 'confirm' } as never)
    httpMock.delete.mockResolvedValue({ data: { ok: true } })
    const wrapper = await mountOnRun()

    const button = wrapper.findAll('button').find((b) => b.text() === '删除')
    expect(button, '候选列表行应有「删除」按钮').toBeTruthy()
    await button!.trigger('click')
    await flushPromises()

    expect(confirmSpy).toHaveBeenCalledTimes(1)
    const calls = httpMock.delete.mock.calls.filter((c) => String(c[0]).includes('/ai-review/proposals/'))
    expect(calls.length).toBeGreaterThan(0)
    expect(String(calls[0]![0])).toBe('/ai-review/proposals/41')
    wrapper.unmount()
  })

  it('取消确认时不发出任何删除请求', async () => {
    mockPendingRow()
    const confirmSpy = vi.spyOn(ElMessageBox, 'confirm')
    confirmSpy.mockRejectedValue(new Error('cancel'))
    const wrapper = await mountOnRun()

    const button = wrapper.findAll('button').find((b) => b.text() === '删除')
    await button!.trigger('click')
    await flushPromises()

    expect(httpMock.delete.mock.calls.length).toBe(0)
    wrapper.unmount()
  })
})
