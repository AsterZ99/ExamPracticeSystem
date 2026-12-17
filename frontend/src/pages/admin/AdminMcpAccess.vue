<template>
  <div class="mcp-access-page">
    <el-alert
      v-if="featureDisabled"
      type="info"
      :closable="false"
      show-icon
      title="MCP 功能未启用"
      description="服务端返回 FEATURE_DISABLED（MCP_ENABLED=false）。已有令牌与调用审计均未删除，把开关置回 true 即可恢复。"
    />

    <template v-else>
      <el-card class="toolbar-card" shadow="never">
        <template #header>
          <div class="card-header">
            <span>MCP 访问令牌</span>
            <el-button type="primary" @click="openCreate">创建令牌</el-button>
          </div>
        </template>

        <el-table :data="tokens" v-loading="loading" empty-text="还没有令牌">
          <el-table-column label="令牌" min-width="160">
            <template #default="{ row }">
              <code class="token-prefix">{{ row.token_prefix }}…</code>
            </template>
          </el-table-column>
          <el-table-column prop="scope" label="scope" width="150" />
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row)" size="small">{{ statusText(row) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="过期时间" width="170">
            <template #default="{ row }">
              {{ row.expires_at ? formatBeijingDateTime(row.expires_at) : '永不过期' }}
            </template>
          </el-table-column>
          <el-table-column label="最后使用" width="170">
            <template #default="{ row }">
              {{ row.last_used_at ? formatBeijingDateTime(row.last_used_at) : '从未使用' }}
            </template>
          </el-table-column>
          <el-table-column label="创建时间" width="170">
            <template #default="{ row }">
              {{ formatBeijingDateTime(row.created_at) }}
            </template>
          </el-table-column>
          <el-table-column label="操作" width="150" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="isUsable(row)"
                size="small"
                type="danger"
                plain
                @click="revoke(row)"
              >
                撤销
              </el-button>
              <el-button v-else size="small" type="danger" text @click="purge(row)">
                删除
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-card>

      <el-card class="connection-card" shadow="never">
        <template #header>
          <div class="card-header">
            <span>连接方式</span>
            <el-button size="small" @click="copyConnectionJson">复制客户端配置</el-button>
          </div>
        </template>
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item label="端点">POST {{ mcpEndpoint }}</el-descriptions-item>
          <el-descriptions-item label="认证">Authorization: Bearer &lt;令牌明文&gt;</el-descriptions-item>
          <el-descriptions-item label="协议版本">2025-06-18（无状态，无 SSE / 无会话 ID；通知返回 202）</el-descriptions-item>
          <el-descriptions-item label="工具">10 个：sources:read 4 / questions:read +审核运行 / proposals:write +候选提交</el-descriptions-item>
        </el-descriptions>
        <p class="connection-hint">客户端配置示例（Claude Code / 通用 mcpServers）：</p>
        <pre class="config-block">{{ connectionConfig }}</pre>
        <p class="connection-hint">
          也可直连后端 <code>http://&lt;内网IP&gt;:8000/mcp</code>（仅排障用）。完整说明见
          <code>docs/McpClientGuide.md</code>。
        </p>
      </el-card>

      <!-- 明文只出现这一次：弹窗关掉就再也拿不回来（§5.9） -->
      <el-dialog
        v-model="plaintextVisible"
        title="令牌已创建 —— 明文仅此一次"
        width="560px"
        :close-on-click-modal="false"
      >
        <el-alert
          type="warning"
          :closable="false"
          show-icon
          title="请立即复制保存"
          description="服务端只存哈希，关闭本窗口后无法再次查看明文；忘了就撤销重发。"
        />
        <el-input
          :model-value="plaintext"
          readonly
          type="textarea"
          :rows="3"
          class="plaintext-input"
          @focus="selectPlaintext"
        />
        <template #footer>
          <el-button type="primary" @click="copyPlaintext">复制令牌</el-button>
          <el-button @click="plaintextVisible = false">我已保存，关闭</el-button>
        </template>
      </el-dialog>

      <el-dialog v-model="createVisible" title="创建 MCP 令牌" width="480px">
        <el-form label-width="90px">
          <el-form-item label="scope">
            <el-select v-model="createForm.scope" style="width: 100%">
              <el-option label="sources:read（资料检索/读取）" value="sources:read" />
              <el-option
                label="questions:read（+ 审核运行/读审核页）"
                value="questions:read"
              />
              <el-option
                label="proposals:write（+ 候选校验/提交）"
                value="proposals:write"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="有效期">
            <el-radio-group v-model="createForm.expiryMode">
              <el-radio value="default">30 天</el-radio>
              <el-radio value="forever">永不过期</el-radio>
              <el-radio value="custom">自定义</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item v-if="createForm.expiryMode === 'custom'" label="过期时间">
            <el-date-picker
              v-model="createForm.expiresAt"
              type="datetime"
              value-format="YYYY-MM-DDTHH:mm:ssZ"
              placeholder="选择过期时间"
            />
          </el-form-item>
        </el-form>
        <template #footer>
          <el-button @click="createVisible = false">取消</el-button>
          <el-button type="primary" :loading="creating" @click="submitCreate">
            创建
          </el-button>
        </template>
      </el-dialog>
    </template>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../services/http'
import { formatBeijingDateTime } from '../../utils/time'
import { copyText } from '../../utils/clipboard'

interface McpToken {
  id: number
  token_prefix: string
  scope: string
  expires_at: string | null
  revoked_at: string | null
  last_used_at: string | null
  created_at: string
}

const tokens = ref<McpToken[]>([])
const loading = ref(false)
const featureDisabled = ref(false)

const createVisible = ref(false)
const creating = ref(false)
const createForm = ref({
  scope: 'sources:read',
  expiryMode: 'default',
  expiresAt: '' as string | null,
})

const plaintextVisible = ref(false)
const plaintext = ref('')

// P4 连接信息：端点随当前访问地址（内网 IP:4074）变化，需真实展示给 Agent。
const mcpEndpoint = `${window.location.origin}/mcp`
const connectionConfig = JSON.stringify(
  {
    mcpServers: {
      exam: {
        type: 'http',
        url: mcpEndpoint,
        headers: { Authorization: 'Bearer <令牌明文>' },
      },
    },
  },
  null,
  2,
)

function selectPlaintext(event: FocusEvent): void {
  const target = event.target as HTMLTextAreaElement | null
  target?.select()
}

async function copyConnectionJson(): Promise<void> {
  if (await copyText(connectionConfig)) {
    ElMessage.success('已复制客户端配置')
  } else {
    ElMessage.warning('复制失败，请手动选中复制')
  }
}

function isFeatureDisabled(error: unknown): boolean {
  const response = (error as { response?: { status?: number; data?: { detail?: { code?: string } } } })
    ?.response
  return response?.status === 503 && response?.data?.detail?.code === 'FEATURE_DISABLED'
}

function isExpired(row: McpToken): boolean {
  return row.expires_at !== null && new Date(row.expires_at).getTime() < Date.now()
}

function isUsable(row: McpToken): boolean {
  return row.revoked_at === null && !isExpired(row)
}

function statusText(row: McpToken): string {
  if (row.revoked_at !== null) return '已撤销'
  if (isExpired(row)) return '已过期'
  return '有效'
}

function statusTagType(row: McpToken): 'success' | 'info' | 'warning' {
  if (row.revoked_at !== null) return 'info'
  if (isExpired(row)) return 'warning'
  return 'success'
}

async function loadTokens(): Promise<void> {
  loading.value = true
  try {
    const res = await http.get<McpToken[]>('/mcp-tokens')
    tokens.value = res.data
  } catch (error) {
    if (isFeatureDisabled(error)) {
      featureDisabled.value = true
      return
    }
    ElMessage.error('加载令牌列表失败')
  } finally {
    loading.value = false
  }
}

function openCreate(): void {
  createForm.value = { scope: 'sources:read', expiryMode: 'default', expiresAt: null }
  createVisible.value = true
}

async function submitCreate(): Promise<void> {
  creating.value = true
  try {
    const expiresAt =
      createForm.value.expiryMode === 'forever'
        ? null
        : createForm.value.expiryMode === 'custom'
          ? createForm.value.expiresAt || null
          : undefined
    const res = await http.post<{ token: string } & McpToken>('/mcp-tokens', {
      scope: createForm.value.scope,
      ...(expiresAt === undefined ? {} : { expires_at: expiresAt }),
    })
    createVisible.value = false
    plaintext.value = res.data.token
    plaintextVisible.value = true
    await loadTokens()
  } catch (error) {
    if (isFeatureDisabled(error)) {
      featureDisabled.value = true
      return
    }
    ElMessage.error('创建失败（scope 不合法或参数错误）')
  } finally {
    creating.value = false
  }
}

async function copyPlaintext(): Promise<void> {
  if (await copyText(plaintext.value)) {
    ElMessage.success('已复制')
    return
  }
  // 自动复制被浏览器策略拦截：聚焦输入框并全选明文，提示手动 Ctrl+C。
  const textarea = document.querySelector<HTMLTextAreaElement>('.plaintext-input textarea')
  textarea?.focus()
  textarea?.select()
  ElMessage.warning('自动复制被浏览器拦截，已全选明文，请按 Ctrl+C 复制')
}

async function purge(row: McpToken): Promise<void> {
  try {
    await ElMessageBox.confirm(
      '删除后不可恢复。该令牌已撤销/过期，调用会立即失败；审计记录会保留（可按前缀追溯）。确认删除？',
      '删除令牌',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await http.delete(`/mcp-tokens/${row.id}/purge`)
    ElMessage.success('已删除')
    await loadTokens()
  } catch (error) {
    const code = (error as { response?: { data?: { detail?: { code?: string } } } }).response
      ?.data?.detail?.code
    ElMessage.error(code === 'TOKEN_STILL_ACTIVE' ? '令牌仍有效，请先撤销再删除' : '删除失败')
  }
}

async function revoke(row: McpToken): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `撤销后使用该令牌的 Agent 会立即收到 401。令牌行会保留（可审计），但无法恢复。`,
      '撤销令牌',
      { type: 'warning', confirmButtonText: '撤销', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await http.delete(`/mcp-tokens/${row.id}`)
    ElMessage.success('已撤销')
    await loadTokens()
  } catch {
    ElMessage.error('撤销失败')
  }
}

onMounted(loadTokens)
</script>

<style scoped>
.mcp-access-page {
  max-width: 1080px;
  margin: 0 auto;
  padding: 16px;
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.token-prefix {
  font-family: monospace;
  background: var(--el-fill-color-light);
  padding: 2px 6px;
  border-radius: 4px;
}

.plaintext-input {
  margin-top: 12px;
  font-family: monospace;
}

.connection-card {
  margin-top: 16px;
}

.connection-hint {
  margin: 12px 0 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.config-block {
  margin: 0;
  padding: 12px;
  border-radius: 6px;
  background: var(--el-fill-color-light);
  font-family: monospace;
  font-size: 12px;
  overflow-x: auto;
  white-space: pre;
}
</style>
