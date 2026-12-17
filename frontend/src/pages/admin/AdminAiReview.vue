<template>
  <div class="ai-review-page">
    <el-card shadow="never" class="toolbar-card">
      <template #header>
        <div class="card-header">
          <span>AI 审核候选</span>
          <div class="toolbar">
            <!-- Q108：题库筛选独立于运行选择，未选中 run 也能用（跨运行视图）。 -->
            <el-input-number
              v-model="bankFilter"
              :controls="false"
              placeholder="题库 ID（跨运行）"
              style="width: 170px"
              :min="1"
              @change="onBankFilterChange"
            />
            <el-button @click="loadRuns">刷新</el-button>
          </div>
        </div>
      </template>

      <el-table
        :data="runs"
        v-loading="runsLoading"
        highlight-current-row
        empty-text="还没有审计运行"
        @current-change="selectRun"
      >
        <el-table-column prop="run_id" label="运行 ID" width="110" />
        <el-table-column prop="bank_id" label="题库 ID" width="110" />
        <el-table-column label="运行状态" width="120">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'running' ? 'primary' : 'info'">
              {{ row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="source_status" label="资料状态" width="120" />
        <el-table-column label="待审候选" width="110">
          <template #default="{ row }">
            <el-badge :value="row.pending_count" type="warning">
              <span>{{ row.pending_count }}</span>
            </el-badge>
          </template>
        </el-table-column>
        <el-table-column prop="snapshot_question_count" label="快照题数" width="110" />
        <el-table-column label="创建时间">
          <template #default="{ row }">
            {{ row.created_at ? formatBeijingDateTime(row.created_at) : '—' }}
          </template>
        </el-table-column>
      </el-table>
      <el-pagination
        class="table-pagination"
        layout="total, prev, pager, next"
        :total="runsTotal"
        :page-size="runsPageSize"
        :current-page="runsPage"
        @current-change="onRunsPageChange"
      />
    </el-card>

    <!-- Q108：题库视图（bankFilter）与运行视图都可达——未选 run 时按题库跨运行查。 -->
    <el-card shadow="never" v-if="activeRun || bankFilter" class="proposals-card">
      <template #header>
        <div class="card-header">
          <span>{{ proposalsTitle }}</span>
          <div class="toolbar">
            <el-select v-model="statusFilter" style="width: 130px" @change="onFilterChange">
              <el-option label="待审" value="pending" />
              <el-option label="已接受" value="accepted" />
              <el-option label="已驳回" value="rejected" />
              <el-option label="冲突" value="conflict" />
              <el-option label="全部" value="all" />
            </el-select>
            <el-select v-model="kindFilter" style="width: 150px" clearable placeholder="类型筛选" @change="onFilterChange">
              <el-option v-for="(label, key) in KIND_LABELS" :key="key" :label="label" :value="key" />
            </el-select>
            <el-select v-model="riskFilter" style="width: 150px" clearable placeholder="风险筛选" @change="onFilterChange">
              <el-option v-for="(label, key) in RISK_LABELS" :key="key" :label="label" :value="key" />
            </el-select>
            <!-- Q108：批次属于某个 run；题库视图下批次条件不适用，直接隐藏。 -->
            <el-select
              v-if="!bankFilter"
              v-model="batchFilter"
              style="width: 210px"
              clearable
              placeholder="批次筛选"
              :loading="batchesLoading"
              @change="onFilterChange"
            >
              <el-option
                v-for="b in batches"
                :key="b.batch_id"
                :label="`批次 #${b.batch_id}（待审 ${b.pending_count} / 共 ${b.item_count}）`"
                :value="b.batch_id"
              />
            </el-select>
            <el-button
              type="primary"
              :disabled="!selectedIds.length || !!bankFilter || !activeRun"
              :loading="batchLoading"
              title="逐项独立处理：成功项立即接受，失败项单独提示，互不影响"
              @click="batchAccept"
            >
              批量接受（{{ selectedIds.length }}）
            </el-button>
            <el-button
              type="danger"
              plain
              :disabled="!selectedIds.length || !!bankFilter || !activeRun"
              :loading="batchLoading"
              title="逐项独立处理：成功项立即驳回，失败项单独提示"
              @click="batchReject"
            >
              批量驳回
            </el-button>
            <el-button
              type="primary"
              plain
              :disabled="!activeRun || !!bankFilter"
              :loading="batchLoading || batchFetching"
              title="按当前筛选（批次/类型/风险）接受本次运行全部待审候选"
              @click="acceptAllPending"
            >
              接受全部待审
            </el-button>
          </div>
        </div>
      </template>

      <el-table
        :data="proposals"
        v-loading="proposalsLoading"
        empty-text="该筛选下没有候选"
        @selection-change="(rows: ProposalRow[]) => (selected = rows)"
      >
        <el-table-column type="selection" width="45" :selectable="(row: ProposalRow) => row.status === 'pending'" />
        <el-table-column prop="item_id" label="ID" width="90" />
        <el-table-column label="批次" width="90">
          <template #default="{ row }">
            {{ row.batch_id != null ? `#${row.batch_id}` : '—' }}
          </template>
        </el-table-column>
        <el-table-column prop="question_id" label="题目" width="90" />
        <el-table-column prop="kind" label="类型" width="160">
          <template #default="{ row }">
            <el-tag size="small">{{ kindLabel(row.kind) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="summary" label="摘要" min-width="180" show-overflow-tooltip />
        <el-table-column label="风险" width="150">
          <template #default="{ row }">
            <el-tag v-for="flag in row.risk_flags" :key="flag" size="small" type="danger" class="risk-tag">
              {{ riskLabel(flag) }}
            </el-tag>
            <span v-if="!row.risk_flags?.length">—</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="statusType(row.status)">{{ statusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="330" fixed="right">
          <template #default="{ row }">
            <template v-if="row.status === 'pending'">
              <el-button size="small" type="primary" @click="openDetail(row, 'accept')">接受</el-button>
              <el-button size="small" @click="openDetail(row, 'accept_edited')">编辑后接受</el-button>
              <el-button size="small" type="danger" plain @click="reject(row)">驳回</el-button>
              <el-button
                size="small"
                type="danger"
                text
                :loading="deletingId === row.item_id"
                @click="deleteRow(row)"
              >
                删除
              </el-button>
            </template>
            <el-button v-else size="small" @click="openDetail(row, 'accept')">查看</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination
        class="table-pagination"
        layout="total, prev, pager, next"
        :total="proposalsTotal"
        :page-size="proposalsPageSize"
        :current-page="proposalsPage"
        @current-change="onProposalsPageChange"
      />
    </el-card>

    <!-- 详情与决策：字段 diff + 原文定位 + 载荷编辑 -->
    <el-dialog
      v-model="detailVisible"
      :title="detailTitle"
      width="960px"
      :close-on-click-modal="false"
    >
      <div v-if="detail" v-loading="detailLoading">
        <el-descriptions :column="2" size="small" border>
          <el-descriptions-item label="候选 ID">{{ detail.item_id }}</el-descriptions-item>
          <el-descriptions-item label="题目 ID">{{ detail.question_id }}</el-descriptions-item>
          <el-descriptions-item label="类型">{{ kindLabel(detail.kind) }}</el-descriptions-item>
          <el-descriptions-item label="状态">{{ statusLabel(detail.status) }}</el-descriptions-item>
        </el-descriptions>

        <p class="summary-line">{{ detail.summary || '（无摘要）' }}</p>

        <h4>题目当前内容</h4>
        <template v-if="questionView">
          <el-descriptions :column="2" size="small" border>
            <el-descriptions-item label="题型">{{ questionView.typeLabel }}</el-descriptions-item>
            <el-descriptions-item label="标签">
              <el-tag v-for="t in questionView.tags" :key="t" size="small" class="tag-item">{{ t }}</el-tag>
              <span v-if="!questionView.tags.length">—</span>
            </el-descriptions-item>
            <el-descriptions-item label="题干" :span="2">
              <pre class="diff-pre">{{ questionView.content || '（题干为空）' }}</pre>
            </el-descriptions-item>
          </el-descriptions>
          <el-table
            v-if="questionView.options.length"
            :data="questionView.options"
            size="small"
            border
            class="option-table"
          >
            <el-table-column prop="key" label="选项" width="70" />
            <el-table-column prop="text" label="内容" min-width="200" />
            <el-table-column label="当前正确答案" width="120">
              <template #default="{ row }">
                <el-tag v-if="row.correct" size="small" type="success">正确</el-tag>
                <span v-else>—</span>
              </template>
            </el-table-column>
          </el-table>
          <el-descriptions :column="1" size="small" border class="answer-block">
            <el-descriptions-item label="当前答案">
              <pre class="diff-pre">{{ questionView.answer }}</pre>
            </el-descriptions-item>
            <el-descriptions-item label="当前解析">
              <pre class="diff-pre">{{ questionView.explanation || '（无解析）' }}</pre>
            </el-descriptions-item>
          </el-descriptions>
        </template>
        <p v-else class="missing-question">（题目已不存在或已被删除，只能看到候选载荷）</p>

        <template v-if="(detail.rule_issues || []).length">
          <h4>当前题目已有的规则问题（{{ detail.rule_issues?.length }} 项，与本候选无关）</h4>
          <el-table :data="detail.rule_issues" size="small" border class="rule-issue-table">
            <el-table-column prop="code" label="类型" width="230" />
            <el-table-column prop="field" label="字段" width="110" />
            <el-table-column prop="message" label="说明" />
          </el-table>
        </template>
        <p v-else-if="detail.question_current" class="summary-line">自动校验未发现问题。</p>

        <h4>本次候选的字段 diff（当前 → 拟改为）</h4>
        <el-table :data="diffRows" size="small" border>
          <el-table-column prop="field" label="字段" width="110" />
          <el-table-column label="当前值">
            <template #default="{ row }">
              <pre class="diff-pre">{{ row.current }}</pre>
            </template>
          </el-table-column>
          <el-table-column label="拟改为">
            <template #default="{ row }">
              <el-input
                v-if="canEditField && row.editable"
                v-model="editedPayload[row.field]"
                type="textarea"
                :rows="2"
              />
              <pre v-else class="diff-pre">{{ row.proposed }}</pre>
            </template>
          </el-table-column>
        </el-table>

        <h4>原文定位（{{ detail.citations.length }} 条引用）</h4>
        <el-table :data="detail.citations" size="small" border empty-text="该候选没有原文引用">
          <el-table-column prop="source_version_id" label="版本" width="80" />
          <el-table-column label="定位" width="180">
            <template #default="{ row }">
              <span class="locator-text">{{ locatorText(row.chunk_locator) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="原文预览（摘录已高亮）" min-width="330">
            <template #default="{ row }">
              <pre
                v-if="row.chunk_preview"
                class="chunk-preview"
                v-html="highlightExcerpt(row.chunk_preview, row.excerpt)"
              ></pre>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column label="摘录" min-width="220">
            <template #default="{ row }">
              <pre class="chunk-preview">{{ row.excerpt || '—' }}</pre>
              <el-tag
                v-if="previewMissesExcerpt(row.chunk_preview, row.excerpt)"
                size="small"
                type="warning"
              >
                摘录不在预览范围内
              </el-tag>
            </template>
          </el-table-column>
        </el-table>

        <h4>当前正式引用（{{ formalCitations.length }} 条）</h4>
        <p class="citation-note">
          正式引用随历史接受落库，与上方候选的暂存引用相互独立（Q102）。
        </p>
        <el-table
          :data="formalCitations"
          size="small"
          border
          empty-text="该题目还没有正式引用"
        >
          <el-table-column prop="source_version_id" label="版本" width="80" />
          <el-table-column label="定位" width="180">
            <template #default="{ row }">
              <span class="locator-text">{{ locatorText(row.chunk_locator) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="原文预览（摘录已高亮）" min-width="330">
            <template #default="{ row }">
              <pre
                v-if="row.chunk_preview"
                class="chunk-preview"
                v-html="highlightExcerpt(row.chunk_preview, row.excerpt)"
              ></pre>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column label="摘录" min-width="220">
            <template #default="{ row }">
              <pre class="chunk-preview">{{ row.excerpt || '—' }}</pre>
              <el-tag
                v-if="previewMissesExcerpt(row.chunk_preview, row.excerpt)"
                size="small"
                type="warning"
              >
                摘录不在预览范围内
              </el-tag>
            </template>
          </el-table-column>
        </el-table>

        <p class="decision-note">
          「接受」= 立即把候选内容写入正式题库、落正式引用并失效相关统计缓存；「驳回」= 只关闭这条
          AI 修改建议，题目内容不变。候选是 AI 提交的修改建议，尚未写入题库。
        </p>
        <el-input
          v-model="reviewComment"
          class="comment-input"
          type="textarea"
          :rows="2"
          placeholder="审核意见（可选）"
        />
      </div>
      <template #footer>
        <template v-if="editable">
          <el-button
            v-if="detailMode === 'accept'"
            type="primary"
            :loading="decideLoading"
            @click="decide('accept')"
          >
            接受候选内容
          </el-button>
          <el-button v-else type="primary" :loading="decideLoading" @click="decide('accept_edited')">
            保存编辑并接受
          </el-button>
          <el-button type="danger" plain :loading="decideLoading" @click="decide('reject')">驳回</el-button>
        </template>
        <el-button v-if="editable" type="danger" text :loading="decideLoading" @click="deleteCurrent">删除候选</el-button>
        <el-button @click="detailVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../services/http'
import { formatBeijingDateTime } from '../../utils/time'
import { parseEditedPayload } from '../../utils/proposalEdit'

interface RunRow {
  run_id: number
  bank_id: number | null
  status: string
  source_status: string
  snapshot_question_count: number
  pending_count: number
  created_at: string | null
}

interface CitationRow {
  citation_id: number
  chunk_id: number
  source_version_id: number
  ordinal: number
  excerpt: string | null
  chunk_locator: unknown
  chunk_preview: string | null
}

interface ProposalRow {
  item_id: number
  run_id: number
  batch_id: number | null
  question_id: number
  kind: string
  status: string
  summary: string | null
  risk_flags: string[]
  before_snapshot: Record<string, unknown> | null
  after_payload: Record<string, unknown> | null
  citations: CitationRow[]
}

interface BatchRow {
  batch_id: number
  run_id: number
  item_count: number
  pending_count: number
  idempotency_key: string | null
  created_at: string | null
}

interface DetailRow extends ProposalRow {
  rule_issues?: { code: string; field: string; message: string }[]
  question_current: {
    type: string
    content: string
    options: unknown
    answer: string
    explanation: string | null
    tags: string[]
    base_question_hash: string
  } | null
}

const runs = ref<RunRow[]>([])
const runsLoading = ref(false)
const runsTotal = ref(0)
const runsPage = ref(1)
const runsPageSize = 20
const activeRun = ref<RunRow | null>(null)
const proposals = ref<ProposalRow[]>([])
const proposalsLoading = ref(false)
const proposalsTotal = ref(0)
const proposalsPage = ref(1)
const proposalsPageSize = 50
const statusFilter = ref('pending')
// Q103：§11.2 要求的题库/批次/kind/风险筛选（与状态组合，服务端过滤）。
const kindFilter = ref<string | null>(null)
const riskFilter = ref<string | null>(null)
// Q103 残余补齐：批次下拉（数据源 /ai-review/batches）与题库 ID 筛选
// —— 填了题库 ID 时跨 run 查询，否则按当前 run。
const batchFilter = ref<number | null>(null)
const bankFilter = ref<number | null>(null)
const batches = ref<BatchRow[]>([])
const batchesLoading = ref(false)
const selected = ref<ProposalRow[]>([])
const selectedIds = computed(() => selected.value.map((r) => r.item_id))

const detailVisible = ref(false)
const detailLoading = ref(false)
const decideLoading = ref(false)
const deletingId = ref<number | null>(null)
const batchLoading = ref(false)
// 方案 A：接受全部的「分页拉取」阶段用独立 loading，与「提交」阶段（batchLoading）
// 分开——这样「等待用户确认」期间两者都为 false（对齐 deleteCurrent 的确认后再置 loading）。
const batchFetching = ref(false)
const detail = ref<DetailRow | null>(null)
const detailMode = ref<'accept' | 'accept_edited'>('accept')
const reviewComment = ref('')
const editedPayload = reactive<Record<string, string>>({})
const initialPayload = reactive<Record<string, string>>({})
const CONTAINER_FIELDS = new Set(['options', 'tags'])
// Q102：题目当前正式引用（与候选的暂存引用分开展示）。
const formalCitations = ref<CitationRow[]>([])

const editable = computed(
  () => !!detail.value && detail.value.status === 'pending',
)
const detailTitle = computed(() => {
  const suffix = detail.value?.item_id ? ` #${detail.value.item_id}` : ''
  return detailMode.value === 'accept_edited' ? `编辑候选${suffix} 后接受` : `审阅候选${suffix} 并决定`
})

// Q108：题库视图跨运行、运行视图限定单次运行，两种视图标题互斥。
const proposalsTitle = computed(() => {
  if (bankFilter.value) return `题库 #${bankFilter.value} 的候选（跨运行）`
  return activeRun.value ? `运行 #${activeRun.value.run_id} 的候选` : ''
})

const EDITABLE_FIELDS = ['content', 'options', 'answer', 'explanation', 'tags'] as const

// 「接受」模式：只列候选拟改字段（只读）。
// 「编辑后接受」模式：列出**全部可编辑字段**（候选没给建议时以当前题目值为初值），
// 这样人工可以直接改题并保存，而不是只能改 agent 恰好提供的字段。
const diffRows = computed(() => {
  if (!detail.value) return []
  const after = detail.value.after_payload ?? {}
  const current = (detail.value.question_current ?? null) as Record<string, unknown> | null
  const fields = detailMode.value === 'accept_edited'
    ? Array.from(new Set<string>([...EDITABLE_FIELDS, ...Object.keys(after)]))
    : Object.keys(after)
  return fields.map((field) => {
    const proposed = field in after ? after[field] : (current ? current[field] : undefined)
    return {
      field,
      current: current ? formatValue(current[field]) : '（题目已不存在）',
      proposed: formatValue(proposed),
      editable: current !== null,
    }
  })
})

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return '（空）'
  if (typeof value === 'string') return value
  return JSON.stringify(value, null, 2)
}

const QUESTION_TYPE_LABELS: Record<string, string> = {
  single: '单选题',
  multiple: '多选题',
  judge: '判断题',
  fill: '填空题',
  essay: '问答题',
}

/** 「接受」模式只读预览；只有「编辑后接受」允许改字段并提交（原先接受模式可编辑却无处提交）。 */
const canEditField = computed(() => editable.value && detailMode.value === 'accept_edited')

/** 多选答案可能是 JSON 数组字符串（如 `["鲸鱼", "海豚"]`）、也可能是逗号分隔的文本。 */
function parseAnswerList(answer: unknown): string[] {
  const raw = String(answer ?? '').trim()
  if (!raw) return []
  if (raw.startsWith('[')) {
    try {
      const parsed: unknown = JSON.parse(raw)
      if (Array.isArray(parsed)) return parsed.map((v) => String(v).trim()).filter(Boolean)
    } catch {
      /* 不是合法 JSON 就退回按分隔符解析 */
    }
  }
  return raw.split(/[,，、;；]/).map((s) => s.trim()).filter(Boolean)
}

const normToken = (value: string) => value.replace(/\s+/g, '').toLowerCase()

/** options 在库内是数组（旧口径也可能是键值对象）；统一成可渲染 + 标注正确答案的行。 */
function normalizeOptions(options: unknown, answer: unknown) {
  const correct = parseAnswerList(answer).map(normToken)
  const rows: Array<{ key: string; text: string; correct: boolean }> = []
  const push = (key: string, value: unknown) => {
    const text = String(value ?? '')
    rows.push({ key, text, correct: correct.some((c) => c === normToken(text) || c === normToken(key)) })
  }
  if (Array.isArray(options)) {
    options.forEach((value, index) => push(String.fromCharCode(65 + index), value))
  } else if (options && typeof options === 'object') {
    Object.entries(options as Record<string, unknown>).forEach(([key, value]) => push(key, value))
  }
  return rows
}

/** 题目当前内容：不受候选 after 字段范围影响，审阅时始终给全上下文。 */
const questionView = computed(() => {
  const q = detail.value?.question_current
  if (!q) return null
  const type = String(q.type ?? '')
  const isChoice = ['single', 'multiple', 'judge'].includes(type)
  const parsed = parseAnswerList(q.answer)
  return {
    typeLabel: QUESTION_TYPE_LABELS[type] ?? (type || '—'),
    content: String(q.content ?? ''),
    options: normalizeOptions(q.options, q.answer),
    answer: isChoice && parsed.length ? parsed.join('、') : String(q.answer ?? '') || '（空）',
    explanation: q.explanation ? String(q.explanation) : null,
    tags: Array.isArray(q.tags) ? q.tags.map((t) => String(t)) : [],
  }
})

/**
 * 定位可读化（Q129）：locator 的 `block`/`row`/`column` 是 0 基，`page`/`table` 是 1 基
 * （见 `backend/app/services/source_extract.py`），显示时统一换算成人类口径。
 */
function locatorText(locator: unknown): string {
  if (!locator || typeof locator !== 'object') return '（块已消失）'
  const loc = locator as { kind?: unknown; page?: unknown; spans?: unknown }
  const kind = typeof loc.kind === 'string' ? loc.kind : ''
  const spans = Array.isArray(loc.spans) ? (loc.spans as Array<Record<string, unknown>>) : []
  const nums = (values: unknown[]) => values.map(Number).filter((v) => Number.isFinite(v))
  const range = (values: number[]) => {
    const uniq = [...new Set(values)].sort((a, b) => a - b)
    if (!uniq.length) return ''
    return uniq.length === 1 ? `${uniq[0]}` : `${uniq[0]}–${uniq[uniq.length - 1]}`
  }

  // PDF 页码本身是 1 基；旧数据可能没有 kind，只带 page。
  if (kind === 'pdf_page' || (kind !== 'docx' && loc.page != null)) {
    const pages = range([...nums([loc.page]), ...nums(spans.map((s) => s.page))])
    return pages ? `PDF 第 ${pages} 页` : 'PDF'
  }

  const blocks = range(nums(spans.map((s) => s.block)).map((b) => b + 1))
  const cells = spans.filter((s) => s.kind === 'docx_table_cell').length
  const headings = spans.filter((s) => s.heading_level != null).length
  const parts: string[] = []
  if (blocks) parts.push(`第 ${blocks} 块`)
  if (cells) parts.push(`含 ${cells} 个表格单元格`)
  if (headings) parts.push(`含 ${headings} 个标题`)
  if (!parts.length) return kind ? kind.toUpperCase() : '（无定位信息）'
  return `DOCX ${parts.join('，')}`
}

function escapeHtml(text: string): string {
  return text.replace(
    /[&<>"']/g,
    (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch] as string,
  )
}

/** 在原文预览里高亮摘录（两段都先转义，再按转义后的文本定位）。 */
function highlightExcerpt(preview: string, excerpt: string | null): string {
  const safe = escapeHtml(preview)
  if (!excerpt) return safe
  const needle = escapeHtml(excerpt)
  const index = safe.indexOf(needle)
  if (index < 0) return safe
  return `${safe.slice(0, index)}<mark class="excerpt-hit">${needle}</mark>${safe.slice(index + needle.length)}`
}

/** 预览里找不到摘录（例如资料已重建）时显式提示，而不是让审阅者以为预览就是全部。 */
function previewMissesExcerpt(preview: string | null, excerpt: string | null): boolean {
  return !!preview && !!excerpt && !preview.includes(excerpt)
}

const KIND_LABELS: Record<string, string> = {
  format_fix: '格式修正',
  structural_fix: '结构修正',
  language_fix: '语言修正',
  factual_fix: '事实纠错',
  answer_fix: '答案纠错',
  generate_explanation: '生成解析',
  revise_explanation: '修订解析',
  suspected_issue: '疑似问题',
}
const kindLabel = (kind: string) => KIND_LABELS[kind] ?? kind

const RISK_LABELS: Record<string, string> = {
  insufficient_evidence: '证据不足',
  source_conflict: '资料冲突',
}
const riskLabel = (flag: string) => RISK_LABELS[flag] ?? flag

const statusLabel = (status: string) =>
  ({ pending: '待审', accepted: '已接受', rejected: '已驳回', conflict: '冲突', invalid: '无效' })[status] ?? status
const statusType = (status: string) =>
  ({ pending: 'warning', accepted: 'success', rejected: 'info', conflict: 'danger', invalid: 'info' })[status] ?? 'info'

// Q114（审计建议项）：运行列表同样按序号守卫——刷新按钮与翻页交错时，
// 晚到的旧响应不得改写当前分页（runs/runsTotal）。
let runsRequestSeq = 0

async function loadRuns() {
  const seq = ++runsRequestSeq
  runsLoading.value = true
  try {
    const res = await http.get('/ai-review/runs', {
      params: {
        limit: runsPageSize,
        offset: (runsPage.value - 1) * runsPageSize,
      },
    })
    if (seq !== runsRequestSeq) return
    runs.value = res.data.runs ?? []
    runsTotal.value = res.data.total ?? 0
  } catch {
    /* 错误提示由 http 拦截器统一处理 */
  } finally {
    if (seq === runsRequestSeq) runsLoading.value = false
  }
}

function onRunsPageChange(page: number) {
  runsPage.value = page
  void loadRuns()
}

async function selectRun(row: RunRow | null) {
  activeRun.value = row
  // Q108：运行视图与题库视图互斥——点运行行即退出跨运行筛选。
  bankFilter.value = null
  proposalsPage.value = 1
  batchFilter.value = null
  if (row) {
    await Promise.all([loadProposals(), loadBatches(row.run_id)])
  } else {
    // Q112：清空视图同样推进请求序号（loadProposals 清空分支），
    // 在途的旧候选请求晚返回时不再写列表。
    // Q114：批次请求同样失效——在途的旧批次响应不得写回。
    batches.value = []
    batchesRequestSeq += 1
    await loadProposals()
  }
}

// Q114：批次列表请求的递增序号——与 loadProposals 同一守卫原则：晚到的
// 旧运行批次响应不得改写当前批次下拉（审计复现：A 的旧批次 [5] 盖掉 B
// 的 [6]，随后选中会拼出 B 的 run_id + A 的 batch_id 查出空结果）。
let batchesRequestSeq = 0

async function loadBatches(runId: number) {
  const seq = ++batchesRequestSeq
  batchesLoading.value = true
  try {
    const res = await http.get('/ai-review/batches', { params: { run_id: runId } })
    if (seq !== batchesRequestSeq) return
    batches.value = res.data.batches ?? []
  } catch {
    /* 拦截器统一提示 */
  } finally {
    // 只有最新请求有权结束加载态；被取代的旧请求不能提前关掉。
    if (seq === batchesRequestSeq) batchesLoading.value = false
  }
}

function onFilterChange() {
  // 筛选变化回到第一页（Q103 分页语义）。
  proposalsPage.value = 1
  void loadProposals()
}

function onBankFilterChange() {
  // Q108：题库视图与批次条件互斥——批次属于某个 run，跨运行查询必须
  // 清掉批次，否则会带上旧 run 的批次条件查出空结果（第十四轮审计）。
  batchFilter.value = null
  onFilterChange()
}

// Q112：候选列表请求的递增序号——晚到的旧响应按序号丢弃，不得覆盖
// 新视图（审计复现：题库旧响应盖掉了运行视图的候选列表）。
let proposalsRequestSeq = 0

async function loadProposals() {
  // 每次调用（发请求或清空视图）都推进序号，使在途的旧请求统一失效。
  const seq = ++proposalsRequestSeq
  if (!activeRun.value && !bankFilter.value) {
    // Q108：既没选运行也没填题库时没有查询范围——清掉残留列表。
    proposals.value = []
    proposalsTotal.value = 0
    selected.value = []
    proposalsLoading.value = false
    return
  }
  proposalsLoading.value = true
  try {
    const res = await http.get('/ai-review/proposals', {
      params: {
        // Q103/Q108：填了题库 ID 就跨 run 按题库查（run/batch 不适用），
        // 否则按当前 run 与批次筛选。
        run_id: bankFilter.value ? undefined : activeRun.value?.run_id,
        bank_id: bankFilter.value || undefined,
        batch_id: bankFilter.value ? undefined : batchFilter.value || undefined,
        status: statusFilter.value,
        kind: kindFilter.value || undefined,
        risk_flag: riskFilter.value || undefined,
        limit: proposalsPageSize,
        offset: (proposalsPage.value - 1) * proposalsPageSize,
      },
    })
    if (seq !== proposalsRequestSeq) return
    proposals.value = res.data.proposals ?? []
    proposalsTotal.value = res.data.total ?? 0
    selected.value = []
  } catch {
    /* 拦截器统一提示 */
  } finally {
    // 只有最新请求有权结束加载态；被取代的旧请求不能提前关掉。
    if (seq === proposalsRequestSeq) proposalsLoading.value = false
  }
}

function onProposalsPageChange(page: number) {
  proposalsPage.value = page
  void loadProposals()
}

function openDetail(row: ProposalRow, mode: 'accept' | 'accept_edited') {
  detailMode.value = mode
  reviewComment.value = ''
  detailVisible.value = true
  detailLoading.value = true
  formalCitations.value = []
  http
    .get(`/ai-review/proposals/${row.item_id}`)
    .then((res) => {
      detail.value = res.data
      Object.keys(editedPayload).forEach((k) => delete editedPayload[k])
      Object.keys(initialPayload).forEach((k) => delete initialPayload[k])
      const after = (res.data.after_payload ?? {}) as Record<string, unknown>
      const current = (res.data.question_current ?? {}) as Record<string, unknown>
      const fields = mode === 'accept_edited'
        ? [...new Set<string>([...EDITABLE_FIELDS, ...Object.keys(after)])]
        : Object.keys(after)
      fields.forEach((field) => {
        const value = field in after ? after[field] : current[field]
        let text: string
        if (value === undefined || value === null) {
          // 容器字段（options/tags）在非选择题里为 NULL 是常态：预填空数组，
          // 否则空串会让 JSON.parse 抛错、请求都发不出去。
          text = CONTAINER_FIELDS.has(field) ? '[]' : ''
        } else if (typeof value === 'string') {
          text = value
        } else {
          text = JSON.stringify(value)
        }
        editedPayload[field] = text
        initialPayload[field] = text
      })
      // Q102：题目当前正式引用（独立于候选的暂存引用）。
      return http.get('/ai-review/citations', {
        params: { question_id: res.data.question_id },
      })
    })
    .then((res) => {
      if (res?.data?.citations) formalCitations.value = res.data.citations
    })
    .catch(() => {
      detailVisible.value = false
    })
    .finally(() => {
      detailLoading.value = false
    })
}

async function decide(decision: 'accept' | 'accept_edited' | 'reject') {
  if (!detail.value) return
  decideLoading.value = true
  try {
    const body: Record<string, unknown> = { decision, review_comment: reviewComment.value || null }
    if (decision === 'accept_edited') {
      body.edited_after = parseEdited()
      if (body.edited_after === null) return
    }
    const currentId = detail.value.item_id
    const next = proposals.value.find((row) => row.status === 'pending' && row.item_id !== currentId)
    const res = await http.post(`/ai-review/proposals/${detail.value.item_id}/decision`, body)
    if (res.data.ok) {
      ElMessage.success(`已${decision === 'reject' ? '驳回' : '接受'}候选 #${res.data.item_id}`)
    }
    detailVisible.value = false
    await refreshAll()
    // 审核完成一条后自动打开下一条待审，避免反复回列表再点开
    if (next) openDetail(next, 'accept')
  } catch (err: unknown) {
    handleApiError(err)
  } finally {
    decideLoading.value = false
  }
}

function parseEdited(): Record<string, unknown> | null {
  // Q153：只提交用户**实际改动**的字段。未改字段不提交，避免：
  // - options/tags 的 NULL 被填成 '' 后 JSON 解析失败；
  // - explanation 的 NULL 被填成 '' 造成假证据变更（要求无谓 citation）。
  const proposed = (detail.value?.after_payload ?? {}) as Record<string, unknown>
  const changed: Record<string, string> = {}
  Object.keys(editedPayload).forEach((key) => {
    // 提交集合 = agent 提案过的字段 ∪ 管理员实际改动的字段。
    // 只排除“既非提案、又未改动”的字段（它们只是为规避 NULL 而预填的），
    // 否则会把 agent 的核心修改（如改答案）静默丢弃。
    const isProposed = key in proposed
    if (isProposed || editedPayload[key] !== initialPayload[key]) {
      changed[key] = editedPayload[key]
    }
  })
  if (Object.keys(changed).length === 0) {
    ElMessage.warning('没有可提交的字段；如需原样接受请用「接受」')
    return null
  }
  const result = parseEditedPayload(changed)
  if (!result.ok) {
    ElMessage.error(`字段 ${result.field} 不是合法的 JSON`)
    return null
  }
  return result.payload
}

async function batchAccept() {
  batchLoading.value = true
  try {
    const res = await http.post(`/ai-review/runs/${activeRun.value?.run_id}/batch-decision`, {
      item_ids: selectedIds.value,
      decision: 'accept',
    })
    ElMessage.success(`批量接受完成：成功 ${res.data.accepted_count}，失败 ${res.data.failed_count}`)
    const failures = (res.data.results ?? []).filter((r: { ok: boolean }) => !r.ok)
    failures.forEach((f: { item_id: number; code: string; message: string }) => {
      ElMessage.warning(`候选 #${f.item_id}：${f.code} —— ${f.message}`)
    })
    await refreshAll()
  } catch (err: unknown) {
    handleApiError(err)
  } finally {
    batchLoading.value = false
  }
}

async function deleteRow(row: ProposalRow) {
  try {
    await ElMessageBox.confirm('确定从审核队列删除该候选？仅移除待审项，不改变题目。', '提示')
  } catch {
    return
  }
  deletingId.value = row.item_id
  try {
    await http.delete(`/ai-review/proposals/${row.item_id}`)
    ElMessage.success('已删除候选')
    if (detail.value?.item_id === row.item_id) detailVisible.value = false
    await refreshAll()
  } catch (err: unknown) {
    handleApiError(err)
  } finally {
    deletingId.value = null
  }
}

async function deleteCurrent() {
  if (!detail.value) return
  try {
    await ElMessageBox.confirm('确定从审核队列删除该候选？仅移除待审项，不改变题目。', '提示')
  } catch {
    return
  }
  decideLoading.value = true
  try {
    await http.delete(`/ai-review/proposals/${detail.value.item_id}`)
    ElMessage.success('已删除候选')
    detailVisible.value = false
    await refreshAll()
  } catch (err: unknown) {
    handleApiError(err)
  } finally {
    decideLoading.value = false
  }
}

async function acceptAllPending() {
  if (!activeRun.value) return
  // 分页拉取阶段：用 batchFetching 单独表示，确认框弹出时不处于任何 loading。
  const ids: number[] = []
  batchFetching.value = true
  try {
    let offset = 0
    const pageSize = 200
    while (true) {
      const res = await http.get('/ai-review/proposals', {
        params: {
          run_id: activeRun.value.run_id,
          batch_id: batchFilter.value || undefined,
          kind: kindFilter.value || undefined,
          risk_flag: riskFilter.value || undefined,
          status: 'pending',
          limit: pageSize,
          offset,
        },
      })
      const rows = res.data.proposals ?? []
      ids.push(...rows.map((row: { item_id: number }) => row.item_id))
      offset += rows.length
      if (!rows.length || offset >= (res.data.total ?? 0)) break
    }
  } catch (err: unknown) {
    handleApiError(err)
    return
  } finally {
    batchFetching.value = false
  }
  if (!ids.length) {
    ElMessage.info('没有待审候选')
    return
  }
  // 二次确认：本操作会把当前筛选下整个 run 的待审候选全部接受并写入正式题库，
  // 属于不可撤销的批量写入；确认前不得发出任何 batch-decision 请求。
  try {
    await ElMessageBox.confirm(
      `按当前筛选（批次/类型/风险）接受本次运行全部待审候选？` +
        `将尝试提交 ${ids.length} 条候选并立即写入正式题库、落正式引用；` +
        `带风险标记的候选会被后端拒绝，实际接受数以处理结果为准。`,
      '接受全部待审',
      { type: 'warning', confirmButtonText: '接受全部', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  // 提交阶段才进入 loading（用户确认之后）。
  batchLoading.value = true
  try {
    let accepted = 0
    let failed = 0
    for (let i = 0; i < ids.length; i += 200) {
      const res = await http.post(`/ai-review/runs/${activeRun.value.run_id}/batch-decision`, {
        item_ids: ids.slice(i, i + 200),
        decision: 'accept',
      })
      accepted += res.data.accepted_count ?? 0
      failed += res.data.failed_count ?? 0
    }
    ElMessage.success(`接受全部完成：成功 ${accepted}，失败 ${failed}`)
    await refreshAll()
  } catch (err: unknown) {
    handleApiError(err)
  } finally {
    batchLoading.value = false
  }
}

async function batchReject() {
  batchLoading.value = true
  try {
    const res = await http.post(`/ai-review/runs/${activeRun.value?.run_id}/batch-decision`, {
      item_ids: selectedIds.value,
      decision: 'reject',
    })
    ElMessage.success(`批量驳回完成：${res.data.accepted_count} 项`)
    await refreshAll()
  } catch (err: unknown) {
    handleApiError(err)
  } finally {
    batchLoading.value = false
  }
}

async function reject(row: ProposalRow) {
  try {
    const { value } = await ElMessageBox.prompt(`驳回候选 #${row.item_id}？`, '驳回', {
      inputPlaceholder: '驳回理由（可选）',
      confirmButtonText: '驳回',
      cancelButtonText: '取消',
    })
    await http.post(`/ai-review/proposals/${row.item_id}/decision`, {
      decision: 'reject',
      review_comment: value || null,
    })
    ElMessage.success(`已驳回候选 #${row.item_id}`)
    await refreshAll()
  } catch (err: unknown) {
    if ((err as { action?: string })?.action === 'cancel') return
    handleApiError(err)
  }
}

function handleApiError(err: unknown) {
  const detail = (err as { response?: { data?: { detail?: { code?: string; message?: string } } } })
    ?.response?.data?.detail
  if (detail?.code === 'QUESTION_CHANGED') {
    ElMessage.error(`冲突（409）：${detail.message ?? '题目已被修改'} —— 列表已刷新`)
    void refreshAll()
    return
  }
  if (detail?.code === 'CITATION_STALE') {
    ElMessage.error(`引用失效：${detail.message ?? '引用资料已变动'} —— 列表已刷新`)
    void refreshAll()
    return
  }
  if (detail?.code === 'CITATION_HASH_MISSING') {
    // Q107：旧候选引用没有提交时哈希，不能直接接受——引导驳回后重新提交。
    ElMessage.error(`引用缺少内容哈希：${detail.message ?? '需驳回后重新提交候选'} —— 列表已刷新`)
    void refreshAll()
    return
  }
  if (detail?.code === 'CITATION_EXCERPT_EMPTY') {
    // Q110：摘录核验未通过（空摘录），接受被拒。
    ElMessage.error(`引用摘录为空：${detail.message ?? '摘录核验未通过'} —— 列表已刷新`)
    void refreshAll()
    return
  }
  if (detail?.code === 'CITATION_EXCERPT_MISMATCH') {
    // Q110：摘录不是原文中逐字连续的一段，接受被拒。
    ElMessage.error(`摘录与原文不符：${detail.message ?? '摘录核验未通过'} —— 列表已刷新`)
    void refreshAll()
    return
  }
  if (detail?.code === 'CITATION_REQUIRED_FOR_EVIDENCE') {
    // Q115/Q116：无引用候选改动了答案/解析/选项或题干事实——引导驳回后携带匹配新内容的引用重新提交。
    ElMessage.error(`缺少同源证据：${detail.message ?? '证据字段变更需要引用'} —— 列表已刷新`)
    void refreshAll()
    return
  }
  if (detail?.code === 'BATCH_RISK_FLAG_BLOCKED') {
    ElMessage.warning(detail.message ?? '该候选带风险标记，不能批量接受')
    return
  }
  if (detail?.message) {
    ElMessage.error(detail.message)
    return
  }
  // 非结构化错误交给拦截器/默认提示。
  ElMessage.error('操作失败，请稍后重试')
}

async function refreshAll() {
  await loadRuns()
  if (activeRun.value) await loadBatches(activeRun.value.run_id)
  await loadProposals()
}

onMounted(loadRuns)
</script>

<style scoped>
.ai-review-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
}
.risk-tag {
  margin-right: 4px;
}
.summary-line {
  color: var(--el-text-color-secondary);
  margin: 12px 0 4px;
}
.option-table,
.answer-block {
  margin-top: 8px;
}
.tag-item {
  margin-right: 4px;
}
.missing-question {
  margin: 8px 0;
  font-size: 12px;
  color: var(--el-color-warning);
}
.decision-note {
  margin: 12px 0 4px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--el-text-color-secondary);
}
.locator-text {
  font-size: 12px;
  line-height: 1.6;
  word-break: break-word;
}
.chunk-preview {
  margin: 0;
  font-family: inherit;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}
.excerpt-hit {
  padding: 0 2px;
  border-radius: 2px;
  background: var(--el-color-warning-light-5);
}
.diff-pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-all;
  font-size: 12px;
}
.comment-input {
  margin-top: 12px;
}
.table-pagination {
  margin-top: 12px;
  justify-content: flex-end;
}
.citation-note {
  margin: 0 0 6px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
h4 {
  margin: 14px 0 6px;
}
</style>
