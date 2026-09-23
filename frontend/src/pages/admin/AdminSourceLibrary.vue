<template>
  <div class="source-library-page">
    <h1>AI 资料库</h1>
    <p v-if="!featureDisabled" class="page-hint">
      上传 PDF / DOCX 作为题库的外部资料。抽取在后台任务里跑，
      <strong>进度全部来自服务端的真实计数</strong>，页面不做假增长。
    </p>

    <!-- 503 + FEATURE_DISABLED 是发布侧的正常回滚态（§14.2），不是故障：
         数据都还在，把开关打开就恢复，所以这里给说明而不是报错。 -->
    <el-alert
      v-if="featureDisabled"
      type="warning"
      :closable="false"
      title="AI 资料库功能未启用"
      description="服务端返回 FEATURE_DISABLED（AI_SOURCE_ENABLED=false）。资料、版本与分块数据均未删除，把开关置回 true 即可恢复。"
    />

    <div v-if="!featureDisabled" class="toolbar">
      <el-upload
        :show-file-list="false"
        :http-request="handleUpload"
        accept=".pdf,.docx"
        :disabled="uploading"
      >
        <el-button type="primary" :loading="uploading">上传资料</el-button>
      </el-upload>

      <el-select
        v-model="statusFilter"
        placeholder="全部状态"
        clearable
        style="width: 160px"
        @change="reload"
      >
        <el-option
          v-for="option in STATUS_OPTIONS"
          :key="option.value"
          :label="option.label"
          :value="option.value"
        />
      </el-select>

      <el-button :loading="loading" @click="reload">刷新</el-button>
      <span v-if="polling" class="poll-hint">正在跟踪任务进度…</span>
    </div>

    <el-table
      :data="documents"
      border
      stripe
      v-loading="loading"
      empty-text="还没有上传任何资料"
    >
      <el-table-column prop="id" label="编号" width="70" />
      <el-table-column prop="title" label="标题" min-width="200" show-overflow-tooltip />
      <el-table-column label="当前版本" width="100">
        <template #default="{ row }">
          {{ row.current_version ? `v${row.current_version.version_number}` : '—' }}
        </template>
      </el-table-column>
      <el-table-column label="状态" width="110">
        <template #default="{ row }">
          <el-tag v-if="row.current_version" :type="statusTagType(row.current_version.status)">
            {{ statusLabel(row.current_version.status) }}
          </el-tag>
          <span v-else>—</span>
        </template>
      </el-table-column>
      <el-table-column label="版本数" width="80">
        <template #default="{ row }">{{ row.version_count }}</template>
      </el-table-column>
      <el-table-column label="规模" width="150">
        <template #default="{ row }">
          <span v-if="row.current_version">
            {{ row.current_version.page_or_block_count }} 页/块 ·
            {{ row.current_version.extracted_char_count }} 字
          </span>
          <span v-else>—</span>
        </template>
      </el-table-column>
      <el-table-column label="抽取任务" min-width="190">
        <template #default="{ row }">
          <div v-if="row.latest_job" class="job-cell">
            <el-progress
              :percentage="jobPercent(row.latest_job)"
              :status="jobProgressStatus(row.latest_job)"
              :stroke-width="10"
            />
            <span class="job-label">{{ jobLabel(row.latest_job) }}</span>
          </div>
          <span v-else class="muted">—</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="290">
        <template #default="{ row }">
          <el-button size="small" @click="openDetail(row)">详情</el-button>
          <el-button
            size="small"
            :disabled="!row.current_version"
            :loading="busyDocumentId === row.id"
            @click="reindex(row)"
          >
            {{ row.current_version?.status === 'failed' ? '重试' : '重建' }}
          </el-button>
          <el-button size="small" :disabled="uploading" @click="triggerVersionUpload(row)">
            新版本
          </el-button>
          <el-button size="small" @click="openBinding(row)">绑定题库</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-pagination
      v-if="total > pageSize"
      class="pager"
      layout="prev, pager, next, total"
      :total="total"
      :current-page="page"
      :page-size="pageSize"
      @current-change="onPageChange"
    />

    <!-- 给"新版本"用的一次性文件选择框：选中即上传到该资料 -->
    <input
      ref="versionInput"
      type="file"
      accept=".pdf,.docx"
      style="display: none"
      @change="onVersionFilePicked"
    />

    <el-drawer v-model="detailVisible" title="资料详情" size="62%">
      <div v-if="detail" v-loading="detailLoading" class="detail-body">
        <el-descriptions :column="2" border>
          <el-descriptions-item label="标题">{{ detail.title }}</el-descriptions-item>
          <el-descriptions-item label="当前版本">
            {{ detail.current_version ? `v${detail.current_version.version_number}` : '—' }}
          </el-descriptions-item>
          <el-descriptions-item label="说明" :span="2">
            {{ detail.description || '（无）' }}
          </el-descriptions-item>
        </el-descriptions>

        <h3>版本历史</h3>
        <el-table :data="detail.versions" border size="small">
          <el-table-column label="版本" width="70">
            <template #default="{ row }">v{{ row.version_number }}</template>
          </el-table-column>
          <el-table-column prop="original_filename" label="原文件名" min-width="170" show-overflow-tooltip />
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row.status)">{{ statusLabel(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="大小" width="100">
            <template #default="{ row }">{{ formatBytes(row.byte_size) }}</template>
          </el-table-column>
          <el-table-column label="校验值" width="130">
            <template #default="{ row }">
              <span class="mono">{{ row.sha256.slice(0, 12) }}…</span>
            </template>
          </el-table-column>
          <el-table-column label="创建时间" width="160">
            <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="110">
            <template #default="{ row }">
              <el-button size="small" @click="inspectVersion(row)">查看分块</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div v-if="detail.versions.some(v => v.error_code)" class="failure-box">
          <h4>失败原因</h4>
          <div v-for="version in failedVersions" :key="version.id" class="failure-line">
            <strong>v{{ version.version_number }}</strong>
            <code>{{ version.error_code }}</code>
            {{ version.error_message }}
          </div>
        </div>

        <div v-if="jobWarnings.length" class="hint-box">
          <h4>处理提示</h4>
          <div v-for="(warning, index) in jobWarnings" :key="index" class="failure-line">
            {{ warning }}
          </div>
        </div>

        <h3>题库绑定</h3>
        <el-empty v-if="detail.bindings.length === 0" description="尚未绑定到任何题库" :image-size="60" />
        <el-table v-else :data="detail.bindings" border size="small">
          <el-table-column prop="bank_id" label="题库 ID" width="90" />
          <el-table-column prop="source_version_id" label="资料版本 ID" width="120" />
          <el-table-column label="启用" width="80">
            <template #default="{ row }">{{ row.is_active ? '是' : '否' }}</template>
          </el-table-column>
          <el-table-column prop="priority" label="优先级" width="90" />
        </el-table>

        <template v-if="chunkView">
          <h3>
            文本块
            <span class="muted">
              v{{ chunkView.versionNumber }} · 共 {{ chunkView.chunks.length }} 块（最多显示 200）
            </span>
          </h3>
          <p class="page-hint">
            每块都带着可回溯的定位信息：PDF 是页码，DOCX 是段落 / 表格单元格。
          </p>
          <el-table :data="chunkView.chunks" border size="small" max-height="360">
            <el-table-column prop="ordinal" label="#" width="60" />
            <el-table-column label="定位" width="220">
              <template #default="{ row }">
                <span class="mono">{{ locatorText(row.locator) }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="char_count" label="字数" width="80" />
            <el-table-column prop="preview" label="内容摘要" min-width="260" show-overflow-tooltip />
          </el-table>
        </template>
      </div>
    </el-drawer>

    <el-dialog v-model="bindVisible" title="题库绑定" width="660px">
      <p class="page-hint">
        勾选表示该题库使用这份资料的当前版本。保存时会把该题库的绑定整体替换为下面这一组，
        未勾选的题库不受影响。
      </p>
      <el-table :data="bankRows" border size="small" v-loading="bindLoading">
        <el-table-column label="题库" min-width="200">
          <template #default="{ row }">{{ row.name }}</template>
        </el-table-column>
        <el-table-column label="绑定该版本" width="140">
          <template #default="{ row }">
            <el-switch v-model="row.bound" />
          </template>
        </el-table-column>
        <el-table-column label="优先级" width="140">
          <template #default="{ row }">
            <el-input-number v-model="row.priority" :min="0" :max="999" :disabled="!row.bound" size="small" />
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="bindVisible = false">取消</el-button>
        <el-button type="primary" :loading="bindSaving" @click="saveBinding">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import type { UploadRequestOptions } from 'element-plus'
import { ElMessage } from 'element-plus'
import http from '../../services/http'
import { formatBeijingDateTime } from '../../utils/time'

type TagType = 'primary' | 'success' | 'warning' | 'danger' | 'info'

interface SourceVersion {
  id: number
  document_id: number
  version_number: number
  original_filename: string
  sha256: string
  mime_type: string
  byte_size: number
  status: string
  extracted_char_count: number
  page_or_block_count: number
  error_code: string | null
  error_message: string | null
  created_at: string
  ready_at: string | null
}

interface AiJob {
  id: number
  job_type: string
  target_id: number
  status: string
  total_units: number
  completed_units: number
  failed_units: number
  retry_count: number
  max_retries: number
  error_code: string | null
  error_message: string | null
  /** 任务体报告的非致命提示（Q53）：抽取期发现的扫描页、表格数量，以及索引未排队的原因。 */
  warnings: string[]
  created_at: string
  started_at: string | null
  finished_at: string | null
}

interface SourceDocument {
  id: number
  title: string
  description: string | null
  current_version_id: number | null
  created_by: number | null
  created_at: string
  updated_at: string
  current_version: SourceVersion | null
  version_count: number
  latest_job: AiJob | null
}

interface SourceDocumentDetail extends SourceDocument {
  versions: SourceVersion[]
  bindings: BankBinding[]
}

interface BankBinding {
  bank_id: number
  source_version_id: number
  is_active: boolean
  priority: number
  created_at: string
}

interface SourceChunk {
  id: number
  ordinal: number
  char_count: number
  content_hash: string
  locator: Record<string, unknown>
  preview: string
}

interface UploadResult {
  document: SourceDocument
  version: SourceVersion
  reused: boolean
  job: AiJob | null
}

interface ProcessResult {
  version: SourceVersion
  job: AiJob
  /** 廉价探针数到的页/块数；正文抽取尚未发生，warnings 在 job 上。 */
  probed_page_or_block_count: number
}

interface BankRow {
  id: number
  name: string
  bound: boolean
  priority: number
}

const STATUS_OPTIONS = [
  { value: 'uploaded', label: '待处理' },
  { value: 'extracting', label: '抽取中' },
  { value: 'indexing', label: '索引中' },
  { value: 'ready', label: '已就绪' },
  { value: 'failed', label: '失败' },
  { value: 'stale', label: '待更新' },
] as const

const STATUS_LABELS: Record<string, string> = {
  uploaded: '待处理',
  extracting: '抽取中',
  indexing: '索引中',
  ready: '已就绪',
  failed: '失败',
  stale: '待更新',
  queued: '排队中',
  running: '进行中',
  succeeded: '已完成',
  partial_failed: '部分失败',
  cancelled: '已取消',
}

//: 任务还在途时的轮询间隔。只在确有在途任务时才轮询，静止时不打服务端。
const POLL_INTERVAL_MS = 2500

const documents = ref<SourceDocument[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const statusFilter = ref<string>('')
const loading = ref(false)
const uploading = ref(false)
const busyDocumentId = ref<number | null>(null)
const polling = ref(false)
//: 服务端把整块功能关掉了（503 / FEATURE_DISABLED）。这不是错误态，是发布侧的回滚态，
//: 所以用它切换成"只显示一条说明"的渲染分支，而不是走报错提示。
const featureDisabled = ref(false)

const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<SourceDocumentDetail | null>(null)

const chunkView = ref<{ versionNumber: number; chunks: SourceChunk[] } | null>(null)

const bindVisible = ref(false)
const bindLoading = ref(false)
const bindSaving = ref(false)
const bankRows = ref<BankRow[]>([])
const bindingVersionId = ref<number | null>(null)

const versionInput = ref<HTMLInputElement | null>(null)
const pendingVersionDocumentId = ref<number | null>(null)

let pollTimer: ReturnType<typeof setInterval> | null = null

const hasActiveJob = computed(() =>
  documents.value.some(
    (doc) => doc.latest_job !== null && ['queued', 'running'].includes(doc.latest_job.status),
  ),
)

const failedVersions = computed(() => detail.value?.versions.filter((v) => v.error_code) ?? [])

/** 当前版本最近一条任务上的非致命提示（Q53：抽取期信息现在落在任务行上）。 */
const jobWarnings = computed(() => detail.value?.latest_job?.warnings ?? [])

function statusLabel(status: string): string {
  return STATUS_LABELS[status] || status
}

function statusTagType(status: string): TagType {
  if (status === 'ready' || status === 'succeeded') return 'success'
  if (status === 'failed' || status === 'partial_failed') return 'danger'
  if (status === 'extracting' || status === 'indexing' || status === 'running') return 'warning'
  if (status === 'queued') return 'info'
  return 'primary'
}

function jobProgressStatus(job: AiJob): TagType {
  if (job.status === 'succeeded') return 'success'
  if (job.status === 'failed' || job.status === 'partial_failed') return 'danger'
  return 'primary'
}

/** 百分比只由真实计数算出；分母为 0 时就是 0，绝不"猜一个进度"出来。 */
function jobPercent(job: AiJob): number {
  if (job.total_units <= 0) return job.status === 'succeeded' ? 100 : 0
  return Math.min(100, Math.round((job.completed_units / job.total_units) * 100))
}

function jobLabel(job: AiJob): string {
  // 提示条数后缀：任务的 warnings 是"跑完了但有话要说"（扫描页、索引未排队…），
  // 它们不改变状态，所以只做标记，正文在详情面板的「处理提示」里。
  const hint = job.warnings?.length ? `（${job.warnings.length} 条提示）` : ''
  switch (job.status) {
    case 'queued':
      return '排队中'
    case 'running':
      return job.total_units > 0
        ? `${job.completed_units}/${job.total_units} 块`
        : '准备中（尚未确定分块数）'
    case 'succeeded':
      return `已完成 ${job.total_units} 块${hint}`
    case 'partial_failed':
      return `${job.failed_units}/${job.total_units} 块失败${hint}`
    case 'failed':
      return `失败：${job.error_message || job.error_code || '未知原因'}${hint}`
    case 'cancelled':
      return '已取消'
    default:
      return job.status
  }
}

function locatorText(locator: Record<string, unknown>): string {
  const kind = String(locator.kind ?? '')
  if (kind === 'pdf_page') return `第 ${String(locator.page ?? '?')} 页`
  const spans = Array.isArray(locator.spans) ? locator.spans : []
  const blocks = spans
    .map((span) => (span && typeof span === 'object' ? Number((span as { block?: unknown }).block) : NaN))
    .filter((value) => Number.isFinite(value))
  if (blocks.length === 0) return kind || '—'
  return `段落/单元 ${blocks[0]}${blocks.length > 1 ? `–${blocks[blocks.length - 1]}` : ''}`
}

function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / (1024 * 1024)).toFixed(1)} MB`
}

const formatTime = formatBeijingDateTime

function isFeatureDisabled(error: unknown): boolean {
  // 只认「503 + 结构化 code」这一对，不靠文案匹配。
  const response = (error as {
    response?: { status?: number; data?: { detail?: { code?: string } } }
  })?.response
  return response?.status === 503 && response?.data?.detail?.code === 'FEATURE_DISABLED'
}

async function fetchList(silent = false): Promise<void> {
  if (!silent) loading.value = true
  try {
    const res = await http.get<{ total: number; items: SourceDocument[] }>('/source-documents', {
      params: {
        page: page.value,
        page_size: pageSize.value,
        version_status: statusFilter.value || undefined,
      },
    })
    documents.value = res.data.items
    total.value = res.data.total
    featureDisabled.value = false
  } catch (error) {
    // 开关被关掉时，列表请求是第一个撞上闸门的调用。就地切成"功能未启用"分支，
    // 并停掉轮询 —— 否则每 2.5 秒就会再撞一次，日志里刷满同一条 503。
    if (isFeatureDisabled(error)) {
      featureDisabled.value = true
      documents.value = []
      total.value = 0
      stopPolling()
      return
    }
    throw error
  } finally {
    if (!silent) loading.value = false
  }
}

function stopPolling(): void {
  if (pollTimer !== null) {
    clearInterval(pollTimer)
    pollTimer = null
  }
  polling.value = false
}

/** 只在确有在途任务时起轮询；全部落定后自动停。 */
function syncPolling(): void {
  if (!hasActiveJob.value) {
    stopPolling()
    return
  }
  if (pollTimer !== null) return
  polling.value = true
  pollTimer = setInterval(() => {
    void fetchList(true).then(() => {
      syncPolling()
      if (detailVisible.value && detail.value) void refreshDetail(detail.value.id, true)
    })
  }, POLL_INTERVAL_MS)
}

async function reload(): Promise<void> {
  page.value = 1
  await refresh()
}

async function refresh(): Promise<void> {
  await fetchList()
  syncPolling()
}

function onPageChange(next: number): void {
  page.value = next
  void refresh()
}

function notifyUploadError(error: unknown, fallback: string): void {
  // http 的响应拦截器已经按结构化错误展示过服务端 message 了，
  // 这里只在"拦截器没给出提示"的情况下补一条，避免同一个错误弹两次。
  const detailValue = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (detailValue) return
  ElMessage.error(fallback)
}

async function handleUpload(options: UploadRequestOptions): Promise<void> {
  const file = options.file as File
  const form = new FormData()
  form.append('file', file)
  uploading.value = true
  try {
    const res = await http.post<UploadResult>('/source-documents', form)
    if (res.data.reused) {
      ElMessage.info('这份内容已经存在，已复用既有版本（未重复保存）')
    } else {
      ElMessage.success('上传成功，已排入抽取队列')
    }
    await refresh()
  } catch (error) {
    notifyUploadError(error, '上传失败')
  } finally {
    uploading.value = false
  }
}

function triggerVersionUpload(row: SourceDocument): void {
  pendingVersionDocumentId.value = row.id
  versionInput.value?.click()
}

async function onVersionFilePicked(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  const documentId = pendingVersionDocumentId.value
  input.value = ''
  if (!file || documentId === null) return

  const form = new FormData()
  form.append('file', file)
  uploading.value = true
  try {
    const res = await http.post<UploadResult>(`/source-documents/${documentId}/versions`, form)
    ElMessage.success(`新版本 v${res.data.version.version_number} 已上传`)
    await refresh()
  } catch (error) {
    notifyUploadError(error, '上传新版本失败')
  } finally {
    uploading.value = false
    pendingVersionDocumentId.value = null
  }
}

async function reindex(row: SourceDocument): Promise<void> {
  const version = row.current_version
  if (!version) return
  busyDocumentId.value = row.id
  try {
    const res = await http.post<ProcessResult>(`/source-document-versions/${version.id}/reindex`)
    // 请求内只做了廉价探针（Q53），所以这里能报的只有"容器里有多少页/块"；
    // 抽取期的 warnings 要等任务跑完，从任务行读。
    ElMessage.success(
      `已重新排入抽取队列（探针数到 ${res.data.probed_page_or_block_count} 页/块）`,
    )
    await refresh()
  } catch (error) {
    notifyUploadError(error, '重建失败')
  } finally {
    busyDocumentId.value = null
  }
}

async function refreshDetail(documentId: number, silent = false): Promise<void> {
  if (!silent) detailLoading.value = true
  try {
    const res = await http.get<SourceDocumentDetail>(`/source-documents/${documentId}`)
    detail.value = res.data
  } finally {
    if (!silent) detailLoading.value = false
  }
}

async function openDetail(row: SourceDocument): Promise<void> {
  detailVisible.value = true
  chunkView.value = null
  detail.value = null
  await refreshDetail(row.id)
}

async function inspectVersion(version: SourceVersion): Promise<void> {
  const res = await http.get<SourceChunk[]>(
    `/source-document-versions/${version.id}/chunks`,
    { params: { limit: 200, offset: 0 } },
  )
  chunkView.value = { versionNumber: version.version_number, chunks: res.data }
}

async function openBinding(row: SourceDocument): Promise<void> {
  const version = row.current_version
  if (!version) {
    ElMessage.warning('该资料还没有可绑定的版本')
    return
  }
  bindingVersionId.value = version.id
  bindVisible.value = true
  bindLoading.value = true
  try {
    const banks = await http.get<{ id: number; name: string }[]>('/banks')
    const rows: BankRow[] = []
    for (const bank of banks.data) {
      // PUT 是整体替换，必须先把每个题库的现状读出来，再决定怎么改。
      const existing = await http.get<BankBinding[]>(`/banks/${bank.id}/source-versions`)
      const mine = existing.data.find((item) => item.source_version_id === version.id)
      rows.push({
        id: bank.id,
        name: bank.name,
        bound: mine !== undefined,
        priority: mine?.priority ?? 0,
      })
    }
    bankRows.value = rows
  } finally {
    bindLoading.value = false
  }
}

async function saveBinding(): Promise<void> {
  const versionId = bindingVersionId.value
  if (versionId === null) return
  bindSaving.value = true
  try {
    for (const row of bankRows.value) {
      const existing = await http.get<BankBinding[]>(`/banks/${row.id}/source-versions`)
      // 保留该题库的其余绑定，只增删当前这一份。
      const kept = existing.data
        .filter((item) => item.source_version_id !== versionId)
        .map((item) => ({
          source_version_id: item.source_version_id,
          is_active: item.is_active,
          priority: item.priority,
        }))
      const entries = row.bound
        ? [...kept, { source_version_id: versionId, is_active: true, priority: row.priority }]
        : kept
      await http.put(`/banks/${row.id}/source-versions`, { entries })
    }
    ElMessage.success('绑定已保存')
    bindVisible.value = false
    if (detailVisible.value && detail.value) await refreshDetail(detail.value.id, true)
  } finally {
    bindSaving.value = false
  }
}

onMounted(refresh)
onUnmounted(stopPolling)
</script>

<style scoped>
.source-library-page { max-width: 1440px; margin: 0 auto; padding: 0 16px; }
.page-hint { color: var(--el-text-color-secondary); font-size: 13px; margin: 4px 0 16px; }
.toolbar { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; }
.poll-hint { color: var(--el-color-primary); font-size: 13px; }
.pager { margin-top: 16px; justify-content: flex-end; }
.job-cell { display: flex; flex-direction: column; gap: 4px; }
.job-label { font-size: 12px; color: var(--el-text-color-secondary); }
.muted { color: var(--el-text-color-secondary); font-size: 12px; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; }
.detail-body h3 { margin: 20px 0 8px; font-size: 15px; }
.failure-box { margin-top: 12px; padding: 10px 12px; border-radius: 4px; background: var(--el-color-danger-light-9); }
.failure-box h4 { margin: 0 0 6px; font-size: 13px; color: var(--el-color-danger); }
/* 处理提示：非致命，所以用警告色而不是危险色，别让人误以为任务失败了。 */
.hint-box { margin-top: 12px; padding: 10px 12px; border-radius: 4px; background: var(--el-color-warning-light-9); }
.hint-box h4 { margin: 0 0 6px; font-size: 13px; color: var(--el-color-warning); }
.failure-line { font-size: 13px; margin-bottom: 4px; }
.failure-line code { margin: 0 6px; }
</style>
