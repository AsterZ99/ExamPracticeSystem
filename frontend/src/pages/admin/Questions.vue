<template>
  <div class="questions-page">
    <div class="page-header">
      <h1>
        <el-button text @click="$router.push('/admin')">题库管理</el-button>
        <span> / {{ bankName }}</span>
      </h1>
    </div>

    <el-card shadow="never" style="margin-bottom:20px">
      <template #header>导入题目（到 {{ bankName }}）</template>
      <el-tabs v-model="importTab">
        <el-tab-pane label="直接导入" name="direct">
          <el-form :model="importForm" inline>
            <el-form-item label="组卷名称">
              <el-input v-model="importForm.examName" placeholder="留空仅导入题目" />
            </el-form-item>
            <el-form-item>
              <el-upload accept=".csv,.xlsx,.txt" :show-file-list="false" :before-upload="beforePreview">
                <el-button type="primary">选择文件（CSV / Excel / TXT）</el-button>
              </el-upload>
            </el-form-item>
          </el-form>
          <el-space style="margin-top:4px">
            <el-button text size="small" @click="showCsvHint = !showCsvHint">CSV/Excel 格式参考</el-button>
            <el-button text size="small" @click="showTxtHint = !showTxtHint">TXT 格式参考</el-button>
            <el-button text size="small" @click="downloadSample('csv')">下载 CSV 样例</el-button>
            <el-button text size="small" @click="downloadSample('xlsx')">下载 Excel 样例</el-button>
            <el-button text size="small" @click="downloadSample('txt')">下载 TXT 样例</el-button>
          </el-space>
          <el-collapse-transition>
            <el-alert v-if="showCsvHint" type="info" :closable="false" style="margin-top:8px">
              <template #title>CSV/Excel 必填列：type, content, answer（列名可自定义，上传后可映射）</template>
              <pre style="margin:4px 0 0;font-size:12px">type,content,options,answer,tags
single,中国的首都是？,"[""北京"",""上海"",""广州"",""深圳""]",北京,地理</pre>
              注：多选项用 JSON 数组格式；也可用 <code>option_a,option_b,option_c,option_d</code> 多列代替 <code>options</code>
            </el-alert>
          </el-collapse-transition>
          <el-collapse-transition>
            <el-alert v-if="showTxtHint" type="info" :closable="false" style="margin-top:8px">
              <template #title>TXT 格式（题目之间用空行分隔，key: value 或 key=value）</template>
              <pre style="margin:4px 0 0;font-size:12px">type: single
content: 中国的首都是？
options: ["北京","上海","广州","深圳"]
answer: 北京
tags: 地理</pre>
              必填：题型(type) / 题干(content) / 答案(answer)；支持题型：单选题(single) / 多选题(multiple) / 判断题(judge) / 填空题(fill) / 简答题(essay)
            </el-alert>
          </el-collapse-transition>
        </el-tab-pane>
        <el-tab-pane label="Word 转 CSV" name="word">
          <div v-if="!wordParsed">
            <el-form :model="wordImportForm" inline>
              <el-form-item label="题型（留空为自动解析）">
                <el-select v-model="wordImportForm.defaultType" placeholder="自动解析" clearable style="width:140px">
                  <el-option label="自动解析" value="" />
                  <el-option label="单选题" value="single" />
                  <el-option label="多选题" value="multiple" />
                  <el-option label="判断题" value="judge" />
                  <el-option label="填空题" value="fill" />
                  <el-option label="简答题" value="essay" />
                </el-select>
              </el-form-item>
              <el-form-item>
                <el-upload accept=".docx" :show-file-list="false" :before-upload="beforeWordConvert">
                  <el-button type="primary">选择 Word 文件（.docx）</el-button>
                </el-upload>
              </el-form-item>
            </el-form>
            <p style="font-size:13px;color:var(--el-text-color-secondary);margin-top:8px">
              上传 Word 文档，系统将尝试自动提取题目结构。指定题型可提高解析准确率。提取结果可在下方编辑后导出为 CSV 文件。
            </p>
          </div>
          <div v-else>
            <div style="display:flex;align-items:center;gap:12px;margin-bottom:12px">
              <el-button type="primary" @click="exportCsv">导出 CSV</el-button>
              <el-button @click="resetWordConvert">重新选择文件</el-button>
              <span style="font-size:13px;color:var(--el-text-color-secondary)">共 {{ wordRows.length }} 题</span>
              <el-tag v-if="unparsedText.length" type="warning" size="small">
                {{ unparsedText.length }} 段文本无法自动识别
              </el-tag>
            </div>
            <el-alert v-if="unparsedText.length" type="warning" :closable="false" style="margin-bottom:12px">
              <template #title>
                以下文本未能自动解析为题目，已作为备注保留。你可忽略或参照格式手动添加到表格中。
              </template>
              <pre style="margin:4px 0 0;font-size:12px;white-space:pre-wrap">{{ unparsedText.join('\n\n') }}</pre>
            </el-alert>
            <el-table :data="wordRows" border stripe max-height="500" size="small" style="margin-bottom:12px">
              <el-table-column label="#" width="40" type="index" />
              <el-table-column label="置信度" width="70">
                <template #default="{ row }">
                  <el-tag v-if="row.confidence === 'high'" size="small" type="success">高</el-tag>
                  <el-tag v-else-if="row.confidence === 'medium'" size="small" type="warning">中</el-tag>
                  <el-tag v-else size="small" type="danger">低</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="题型" width="100">
                <template #default="{ row }">
                  <el-select v-model="row.type" size="small" style="width:88px">
                    <el-option label="单选" value="single" />
                    <el-option label="多选" value="multiple" />
                    <el-option label="判断" value="judge" />
                    <el-option label="填空" value="fill" />
                    <el-option label="简答" value="essay" />
                  </el-select>
                </template>
              </el-table-column>
              <el-table-column label="题干" min-width="200">
                <template #default="{ row }">
                  <el-input v-model="row.content" type="textarea" :rows="2" size="small" />
                </template>
              </el-table-column>
              <el-table-column label="选项" width="180">
                <template #default="{ row }">
                  <el-input v-model="row.optionsText" type="textarea" :rows="2" size="small" placeholder="每行一个选项" />
                </template>
              </el-table-column>
              <el-table-column label="答案" width="140">
                <template #default="{ row }">
                  <el-input v-model="row.answer" size="small" />
                </template>
              </el-table-column>
              <el-table-column label="解析" width="140">
                <template #default="{ row }">
                  <el-input v-model="row.explanation" size="small" />
                </template>
              </el-table-column>
              <el-table-column label="操作" width="140">
                <template #default="{ $index }">
                  <el-button text size="small" @click="reparseRow($index)">重新解析</el-button>
                  <el-button text type="danger" size="small" @click="removeWordRow($index)">删除</el-button>
                </template>
              </el-table-column>
            </el-table>
            <el-button size="small" @click="addWordRow">+ 添加空行</el-button>
          </div>
        </el-tab-pane>
      </el-tabs>
    </el-card>

    <div style="display:flex;align-items:center;gap:12px;margin-bottom:12px">
      <el-button type="success" @click="openNew">新建题目</el-button>
      <el-button @click="previewDedup">去重</el-button>
      <el-input v-model="searchQuery" placeholder="搜索题干..." clearable style="width:280px" @keyup.enter="doSearch" />
      <el-button @click="doSearch">搜索</el-button>
      <span style="font-size:13px;color:var(--el-text-color-secondary)">共 {{ totalCount }} 题</span>
    </div>

    <el-dialog v-model="dedupVisible" title="题目去重" width="600px">
      <el-form :model="dedupFilter" inline style="margin-bottom:10px">
        <el-form-item label="题型">
          <el-select v-model="dedupFilter.type" clearable placeholder="全部" style="width:110px">
            <el-option label="单选题" value="single" />
            <el-option label="多选题" value="multiple" />
            <el-option label="判断题" value="judge" />
            <el-option label="填空题" value="fill" />
            <el-option label="简答题" value="essay" />
          </el-select>
        </el-form-item>
        <el-form-item label="标签">
          <el-input v-model="dedupFilter.tag" clearable placeholder="精确标签" style="width:110px" />
        </el-form-item>
        <el-form-item label="关键词">
          <el-input v-model="dedupFilter.search" clearable placeholder="题干包含" style="width:130px" />
        </el-form-item>
        <el-form-item>
          <el-button size="small" @click="previewDedup">按筛选检查</el-button>
        </el-form-item>
      </el-form>
      <template v-if="dedupLoading">
        <el-skeleton :rows="3" animated />
      </template>
      <template v-else-if="dedupGroups.length === 0">
        <el-empty description="没有发现重复题目" />
      </template>
      <template v-else>
        <p style="margin-bottom:12px;color:var(--el-text-color-regular)">发现 <strong>{{ dedupGroups.length }}</strong> 组重复题目，将保留每组第1题，删除其余 <strong>{{ dedupTotalDups }}</strong> 题。</p>
        <el-table :data="dedupGroups" border stripe max-height="400">
          <el-table-column type="expand">
            <template #default="{ row }">
              <el-table :data="row" border size="small">
                <el-table-column prop="id" label="编号" width="60" />
                <el-table-column label="题型" width="80">
                  <template #default="{ row }">{{ typeLabel(row.type) }}</template>
                </el-table-column>
                <el-table-column prop="content" label="题干" show-overflow-tooltip />
                <el-table-column label="答案" width="180">
                  <template #default="{ row }">
                    <div v-for="(line, index) in formatAnswerLines(row.answer, row.options, row.type)" :key="index">{{ line }}</div>
                  </template>
                </el-table-column>
              </el-table>
            </template>
          </el-table-column>
          <el-table-column prop="0.content" label="题干" show-overflow-tooltip />
          <el-table-column label="重复数" width="80">
            <template #default="{ row }">{{ row.length }} 题</template>
          </el-table-column>
        </el-table>
      </template>
      <template #footer>
        <el-button @click="dedupVisible = false">取消</el-button>
        <el-button v-if="dedupGroups.length > 0" type="primary" :loading="dedupExecuting" @click="executeDedup">确认去重</el-button>
      </template>
    </el-dialog>

    <el-table :data="questions" border stripe v-loading="loading">
      <el-table-column prop="id" label="编号" width="60" />
      <el-table-column prop="content" label="题干" min-width="240" show-overflow-tooltip />
      <el-table-column label="题型" width="100">
        <template #default="{ row }">{{ typeLabel(row.type) }}</template>
      </el-table-column>
      <!-- Q130：列表原先既无答案列也无解析列，不点「编辑」看不到解析。 -->
      <el-table-column label="答案" min-width="150" show-overflow-tooltip>
        <template #default="{ row }">
          <span v-for="line in answerLines(row)" :key="line" class="answer-line">{{ line }}</span>
        </template>
      </el-table-column>
      <el-table-column label="解析" min-width="200">
        <template #default="{ row }">
          <template v-if="row.explanation">
            <AiOriginTag :origin="row.explanation_origin" />
            <span class="explanation-cell">{{ row.explanation }}</span>
          </template>
          <el-tag v-else size="small" type="info">无解析</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="210">
        <template #default="{ row }">
          <el-button @click="openView(row)" size="small">查看</el-button>
          <el-button @click="openEdit(row)" size="small">编辑</el-button>
          <el-button @click="remove(row.id)" type="danger" size="small">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <div style="display:flex;justify-content:center;margin-top:16px">
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="totalCount"
        :page-sizes="[20, 50, 100]"
        layout="total, sizes, prev, pager, next"
        @current-change="fetchQuestions"
        @size-change="fetchQuestions"
      />
    </div>

    <!-- Column Mapping Dialog -->
    <el-dialog v-model="mappingVisible" title="列映射 - 将文件列对应到系统字段" width="800px" :close-on-click-modal="false">
      <div v-if="previewInfo" style="margin-bottom:12px;color:var(--el-text-color-secondary);font-size:13px">
        检测到 {{ previewInfo.total }} 条题目，{{ previewInfo.headers.length }} 列。
        请将文件列名映射到系统字段（自动匹配已预填）：
      </div>
      <div style="margin-bottom:12px">
        <span style="font-size:13px;color:var(--el-text-color-regular);margin-right:8px">跳过前</span>
        <el-input-number v-model="skipRows" :min="0" :max="20" size="small" style="width:100px" />
        <span style="font-size:13px;color:var(--el-text-color-regular);margin-left:8px">行（表头前的标题行）</span>
        <el-button size="small" @click="reloadPreview" :loading="reloading" style="margin-left:12px">重新预览</el-button>
      </div>
      <el-table :data="mappingRows" border size="small" style="margin-bottom:12px">
        <el-table-column label="文件列名" prop="source" width="160" />
        <el-table-column label="映射到" width="200">
          <template #default="{ row }">
            <el-select v-model="row.target" clearable placeholder="不导入" style="width:100%">
              <el-option label="— 不导入 —" value="" />
              <el-option label="题型 (type)" value="type" />
              <el-option label="题干 (content)" value="content" />
              <el-option label="选项JSON (options)" value="options" />
              <el-option label="答案 (answer)" value="answer" />
              <el-option label="标签 (tags)" value="tags" />
              <el-option label="选项A (option_a)" value="option_a" />
              <el-option label="选项B (option_b)" value="option_b" />
              <el-option label="选项C (option_c)" value="option_c" />
              <el-option label="选项D (option_d)" value="option_d" />
              <el-option label="选项E (option_e)" value="option_e" />
              <el-option label="解析 (explanation)" value="explanation" />
              <el-option label="来源 (source)" value="source" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="示例值" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">
            {{ getSampleValue(row.source) }}
          </template>
        </el-table-column>
      </el-table>
      <div style="font-size:12px;color:var(--el-text-color-secondary);margin-bottom:8px">
        提示：题型 (type) 和题干 (content) 为必填字段。<code>type</code> 可选值：单选题(single) / 多选题(multiple) / 判断题(judge) / 填空题(fill) / 简答题(essay)
      </div>

      <el-collapse-transition>
        <div v-if="validationResult" style="margin-bottom:12px">
          <el-alert :type="validationResult.error_count > 0 ? 'warning' : 'success'" :closable="false">
            <template #title>
              校验结果：{{ validationResult.valid_count }} 条有效，{{ validationResult.error_count }} 条有错误
            </template>
          </el-alert>
          <el-table v-if="validationResult.error_count > 0" :data="validationErrors" border size="small" style="margin-top:8px" max-height="200">
            <el-table-column label="行号" prop="row" width="60" />
            <el-table-column label="错误" prop="errors" min-width="300">
              <template #default="{ row }">
                <span v-for="e in row.errors" :key="e" style="display:block;color:var(--el-color-danger)">• {{ e }}</span>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </el-collapse-transition>

      <template #footer>
        <el-button @click="mappingVisible = false">取消</el-button>
        <el-button @click="validateMapping" :loading="validating" :disabled="!mappingHasTarget">预校验</el-button>
        <el-button type="primary" @click="confirmImport" :loading="importing" :disabled="!canImport">确认导入</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="viewVisible" title="查看题目" width="720px">
      <template v-if="viewRow">
        <el-descriptions :column="2" size="small" border>
          <el-descriptions-item label="编号">{{ viewRow.id }}</el-descriptions-item>
          <el-descriptions-item label="题型">{{ typeLabel(viewRow.type) }}</el-descriptions-item>
          <el-descriptions-item label="标签" :span="2">
            <el-tag v-for="t in viewRow.tags || []" :key="t" size="small" class="tag-item">{{ t }}</el-tag>
            <span v-if="!(viewRow.tags || []).length">—</span>
          </el-descriptions-item>
          <el-descriptions-item label="题干" :span="2">
            <pre class="view-pre">{{ viewRow.content }}</pre>
          </el-descriptions-item>
        </el-descriptions>

        <el-table v-if="viewOptions.length" :data="viewOptions" size="small" border class="view-options">
          <el-table-column prop="key" label="选项" width="70" />
          <el-table-column prop="text" label="内容" min-width="200" />
          <el-table-column label="正确答案" width="110">
            <template #default="{ row }">
              <el-tag v-if="row.correct" size="small" type="success">正确</el-tag>
              <span v-else>—</span>
            </template>
          </el-table-column>
        </el-table>

        <el-descriptions :column="1" size="small" border class="view-answer">
          <el-descriptions-item label="答案">
            <pre class="view-pre">{{ answerLines(viewRow).join('\n') }}</pre>
          </el-descriptions-item>
          <el-descriptions-item label="解析">
            <div v-if="viewRow.explanation" class="explanation-content">
              <AiOriginTag :origin="viewRow.explanation_origin" />
              <MdPreview :modelValue="viewRow.explanation" />
            </div>
            <el-tag v-else size="small" type="info">该题暂无解析</el-tag>
          </el-descriptions-item>
        </el-descriptions>
      </template>
      <template #footer>
        <el-button @click="viewVisible = false">关闭</el-button>
        <el-button type="primary" @click="viewToEdit">编辑此题</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="dialogVisible" :title="editingId ? '编辑题目' : '新建题目'" width="600px">
      <el-form :model="form" label-width="80px">
        <el-form-item label="题型">
          <el-select v-model="form.type">
            <el-option label="单选" value="single" />
            <el-option label="多选" value="multiple" />
            <el-option label="判断" value="judge" />
            <el-option label="填空" value="fill" />
            <el-option label="简答" value="essay" />
          </el-select>
        </el-form-item>
        <el-form-item label="题干">
          <el-input v-model="form.content" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item label="选项" v-if="form.type === 'single' || form.type === 'multiple'">
          <el-input v-model="form.optionsText" type="textarea" :rows="3" placeholder="每行一个选项" />
        </el-form-item>
        <el-form-item label="答案">
          <el-input v-model="form.answer" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="解析">
          <MdEditor v-model="form.explanation" :style="{ minHeight: '150px' }" />
        </el-form-item>
        <el-form-item label="标签">
          <el-input v-model="form.tagsText" placeholder="逗号分隔" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="save" :loading="saving">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import http from '../../services/http'
import type { Question } from '../../types'
import { ElMessage } from 'element-plus'
import { MdEditor, MdPreview } from 'md-editor-v3'
import 'md-editor-v3/lib/style.css'
import { answerValues, formatAnswerLines } from '../../utils/answers'
import AiOriginTag from '../../components/AiOriginTag.vue'

const route = useRoute()
const typeLabels: Record<string, string> = {
  single: '单选题',
  multiple: '多选题',
  judge: '判断题',
  fill: '填空题',
  essay: '简答题',
}
function typeLabel(t: string): string {
  return typeLabels[t] || t
}

const bankId = Number(route.params.bankId)

const questions = ref<Question[]>([])
const bankName = ref('')
const loading = ref(false)
const dialogVisible = ref(false)
const editingId = ref<number | null>(null)
const saving = ref(false)

// Q130：只读查看（列表看不到解析时容易误判成"没有解析"）。
const viewVisible = ref(false)
const viewRow = ref<Question | null>(null)

function openView(row: Question) {
  viewRow.value = row
  viewVisible.value = true
}

function viewToEdit() {
  const row = viewRow.value
  viewVisible.value = false
  if (row) openEdit(row)
}

/** 答案显示行：多选逐行（A. 鲸鱼），单选/判断/填空原样，与练习页口径一致。 */
function answerLines(row: Question | null): string[] {
  if (!row) return []
  return formatAnswerLines(row.answer, row.options, row.type)
}

/** 查看弹窗的选项行：逐项标注是否为当前正确答案。 */
const viewOptions = computed(() => {
  const row = viewRow.value
  if (!row?.options?.length) return []
  const correct = answerValues(row.answer, row.options).map((value) => value.trim())
  return row.options.map((text, index) => {
    const letter = String.fromCharCode(65 + index)
    return {
      key: letter,
      text,
      correct: correct.some(
        (value) => value === text.trim() || value.toUpperCase() === letter,
      ),
    }
  })
})

const searchQuery = ref('')
const page = ref(1)
const pageSize = ref(20)
const totalCount = ref(0)

const form = reactive({
  type: 'single',
  content: '',
  optionsText: '',
  answer: '',
  explanation: '',
  tagsText: '',
})

const importForm = reactive({ examName: '' })
const wordImportForm = reactive({ defaultType: '' })
const showCsvHint = ref(false)
const showTxtHint = ref(false)
const importTab = ref('direct')

// Word -> CSV state
interface WordRow {
  type: string
  content: string
  optionsText: string
  answer: string
  explanation: string
  tags: string
  confidence: 'high' | 'medium' | 'low'
}
const wordParsed = ref(false)
const wordLoading = ref(false)
const wordRows = ref<WordRow[]>([])
const unparsedText = ref<string[]>([])

const dedupVisible = ref(false)
const dedupLoading = ref(false)
const dedupFilter = reactive({ type: '', tag: '', search: '' })
const dedupGroups = ref<{ id: number; type: string; content: string; answer: string; options?: string[] }[][]>([])
const dedupTotalDups = computed(() => dedupGroups.value.reduce((s, g) => s + g.length - 1, 0))
const dedupExecuting = ref(false)

// Mapping state
const mappingVisible = ref(false)
const importing = ref(false)
const validating = ref(false)
const reloading = ref(false)
const skipRows = ref(0)
const currentFile = ref<File | null>(null)
const previewInfo = ref<{ headers: string[]; sample: Record<string, string>[]; total: number } | null>(null)
const MAX_UPLOAD_BYTES = 10 * 1024 * 1024

function rejectOversizedUpload(file: File): boolean {
  if (file.size <= MAX_UPLOAD_BYTES) return false
  ElMessage.error(`文件超过 10MB 限制（当前 ${(file.size / 1024 / 1024).toFixed(1)}MB）`)
  return true
}
const mappingRows = ref<{ source: string; target: string }[]>([])
const validationResult = ref<{ valid_count: number; error_count: number; errors: Record<string, string[]> } | null>(null)

const validationErrors = computed(() => {
  if (!validationResult.value) return []
  return Object.entries(validationResult.value.errors).map(([row, errs]) => ({ row, errors: errs }))
})

const mappingHasTarget = computed(() => mappingRows.value.some(r => r.target))
const canImport = computed(() => {
  if (!validationResult.value) return false
  return validationResult.value.valid_count > 0
})

const AUTO_MAP: Record<string, string> = {
  type: 'type', '题型': 'type', '题目类型': 'type',
  content: 'content', '题干': 'content', '题目': 'content', '题目内容': 'content', '问题': 'content', 'question': 'content',
  options: 'options', '选项': 'options',
  answer: 'answer', '答案': 'answer',
  tags: 'tags', '标签': 'tags', 'source': 'source', '来源': 'source',
  option_a: 'option_a', '选项A': 'option_a', '选项a': 'option_a',
  option_b: 'option_b', '选项B': 'option_b', '选项b': 'option_b',
  option_c: 'option_c', '选项C': 'option_c', '选项c': 'option_c',
  option_d: 'option_d', '选项D': 'option_d', '选项d': 'option_d',
  option_e: 'option_e', '选项E': 'option_e', '选项e': 'option_e',
  name: 'tags', '名称': 'tags',
  explanation: 'explanation', '解析': 'explanation',
}

function autoDetectTarget(source: string | null | undefined): string {
  if (!source) return ''
  const key = source.trim().toLowerCase()
  return AUTO_MAP[key] || ''
}

function getSampleValue(source: string): string {
  if (!previewInfo.value?.sample.length) return ''
  const v = previewInfo.value.sample[0][source]
  return v != null ? String(v) : ''
}

function resetForm() {
  editingId.value = null
  form.type = 'single'
  form.content = ''
  form.optionsText = ''
  form.answer = ''
  form.explanation = ''
  form.tagsText = ''
}

function doSearch() {
  page.value = 1
  fetchQuestions()
}

async function fetchQuestions() {
  loading.value = true
  try {
    const params: Record<string, string | number> = {
      bank_id: bankId,
      skip: (page.value - 1) * pageSize.value,
      limit: pageSize.value,
    }
    if (searchQuery.value.trim()) params.search = searchQuery.value.trim()
    const [qRes, bankRes] = await Promise.all([
      http.get('/questions', { params }),
      http.get(`/banks/${bankId}`),
    ])
    questions.value = qRes.data
    totalCount.value = Number(qRes.headers['x-total-count'] || 0)
    bankName.value = bankRes.data.name
  } finally {
    loading.value = false
  }
}

function readCSVHeaders(file: File): Promise<string[]> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error('FileReader error'))
    reader.onload = (e) => {
      const text = e.target?.result as string
      const firstLine = text.split('\n')[0]
      if (!firstLine.trim()) {
        resolve([])
        return
      }
      const separators = [',', '\t', ';', '|']
      let best = separators[0]
      let bestCount = 0
      for (const sep of separators) {
        const count = (firstLine.match(new RegExp(sep.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'g')) || []).length
        if (count > bestCount) { best = sep; bestCount = count }
      }
      resolve(firstLine.split(best).map(h => h.replace(/^["']|["']$/g, '').trim()))
    }
    reader.readAsText(file.slice(0, 4096))
  })
}

/* XLSX headers are returned by the server preview endpoint.  Keeping parsing
 * server-side avoids shipping the unmaintained SheetJS runtime to browsers. */
/*
function readXLSXHeaders(file: File): Promise<string[]> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = (e) => {
      try {
        const data = new Uint8Array(e.target?.result as ArrayBuffer)
        const wb = XLSX.read(data, { type: 'array' })
        const ws = wb.Sheets[wb.SheetNames[0]]
        const rows = XLSX.utils.sheet_to_json<(string | number)[]>(ws, { header: 1 }) as (string | number)[][]
        const headers = (rows[0] || []).map(h => String(h).trim()).filter(Boolean)
        resolve(headers)
      } catch {
        reject(new Error('无法解析 Excel 文件'))
      }
    }
    reader.readAsArrayBuffer(file)
  })
}
*/

function readTXTHeaders(file: File): Promise<string[]> {
  return new Promise((resolve) => {
    const reader = new FileReader()
    reader.onload = (e) => {
      const text = e.target?.result as string
      const headerSet = new Set<string>()
      const firstBlock = text.split(/\n\s*\n/)[0]
      for (const line of firstBlock.split('\n')) {
        const trimmed = line.trim()
        if (!trimmed) continue
        let key = ''
        if (trimmed.includes('=')) key = trimmed.split('=')[0].trim()
        else if (trimmed.includes(':')) key = trimmed.split(':')[0].trim()
        if (key) headerSet.add(key.toLowerCase())
      }
      resolve(Array.from(headerSet))
    }
    reader.readAsText(file.slice(0, 4096))
  })
}

async function beforePreview(file: File): Promise<boolean> {
  if (rejectOversizedUpload(file)) return false
  const ext = file.name.split('.').pop()?.toLowerCase()
  currentFile.value = file
  skipRows.value = 0

  let headers: string[] = []
  try {
    if (ext === 'csv') {
      headers = await readCSVHeaders(file)
    } else if (ext === 'txt') {
      headers = await readTXTHeaders(file)
    }
  } catch (e: unknown) {
    ElMessage.error('无法读取文件格式，请检查文件是否为有效格式')
    console.error('readHeaders error:', e)
    return false
  }

  // Fetch preview from backend for sample data + total
  const fd = new FormData()
  fd.append('file', file)
  fd.append('skip_rows', String(skipRows.value))
  try {
    const res = await http.post('/questions/import/preview', fd)
    previewInfo.value = res.data
    validationResult.value = null
    if (res.data.headers?.length) headers = res.data.headers.filter(Boolean)
  } catch (e: unknown) {
    ElMessage.error('无法读取文件格式，请检查文件是否为有效格式')
    console.error('preview error:', e)
    return false
  }

  mappingRows.value = headers.filter(Boolean).map((h: string) => ({
    source: h,
    target: autoDetectTarget(h),
  }))
  mappingVisible.value = true
  return false // prevent default upload
}

async function reloadPreview() {
  if (!currentFile.value) return
  reloading.value = true
  try {
    const fd = new FormData()
    fd.append('file', currentFile.value)
    fd.append('skip_rows', String(skipRows.value))
    const res = await http.post('/questions/import/preview', fd)
    previewInfo.value = res.data
    validationResult.value = null
    if (res.data.headers?.length) {
      mappingRows.value = res.data.headers.filter(Boolean).map((h: string) => ({
        source: h,
        target: autoDetectTarget(h),
      }))
    }
  } catch {
    ElMessage.error('重新预览失败')
  } finally {
    reloading.value = false
  }
}

async function validateMapping() {
  if (!currentFile.value) return
  validating.value = true
  try {
    const mapping: Record<string, string> = {}
    for (const row of mappingRows.value) {
      if (row.target) mapping[row.source] = row.target
    }
    const fd = new FormData()
    fd.append('file', currentFile.value)
    fd.append('skip_rows', String(skipRows.value))
    if (Object.keys(mapping).length) fd.append('column_mapping', JSON.stringify(mapping))
    const res = await http.post('/questions/import/preview', fd)
    validationResult.value = res.data.validation || null
    if (!validationResult.value) {
      ElMessage.warning('请先完成列映射')
    }
  } catch {
    ElMessage.error('预校验失败')
    validationResult.value = null
  } finally {
    validating.value = false
  }
}

async function confirmImport() {
  if (!currentFile.value || !previewInfo.value) return
  importing.value = true
  try {
    const mapping: Record<string, string> = {}
    for (const row of mappingRows.value) {
      if (row.target) mapping[row.source] = row.target
    }
    const fd = new FormData()
    fd.append('file', currentFile.value)
    fd.append('bank_id', String(bankId))
    fd.append('skip_rows', String(skipRows.value))
    if (importForm.examName) fd.append('exam_name', importForm.examName)
    if (Object.keys(mapping).length) fd.append('column_mapping', JSON.stringify(mapping))

    const res = await http.post('/questions/import', fd)
    const data = res.data
    const msg = `成功导入 ${data.imported} 条题目` + (data.skipped?.length ? `，跳过 ${data.skipped.length} 条有误行` : '')
    ElMessage.success(msg)
    mappingVisible.value = false
    importForm.examName = ''
    skipRows.value = 0
    currentFile.value = null
    previewInfo.value = null
    validationResult.value = null
    fetchQuestions()
  } catch (e: unknown) {
    ElMessage.error('导入失败')
  } finally {
    importing.value = false
  }
}

async function beforeWordConvert(file: File): Promise<boolean> {
  if (rejectOversizedUpload(file)) return false
  wordLoading.value = true
  try {
    const fd = new FormData()
    fd.append('file', file)
    if (wordImportForm.defaultType) {
      fd.append('default_type', wordImportForm.defaultType)
    }
    const res = await http.post('/questions/convert-word', fd)
    const data = res.data
    wordRows.value = (data.rows || []).map((r: Record<string, unknown>) => ({
      type: r.type || 'single',
      content: r.content || '',
      optionsText: _optionsToText(r.options),
      answer: r.answer || '',
      explanation: r.explanation || '',
      tags: r.tags || '',
      confidence: r.confidence || 'low',
    }))
    unparsedText.value = data.unparsed || []
    wordParsed.value = true
  } catch (e: unknown) {
    ElMessage.error('Word 文件解析失败')
  } finally {
    wordLoading.value = false
  }
  return false
}

function _optionsToText(options: unknown): string {
  if (!options) return ''
  if (Array.isArray(options)) return options.join('\n')
  if (typeof options === 'string') {
    try {
      const parsed = JSON.parse(options)
      if (Array.isArray(parsed)) return parsed.join('\n')
    } catch { /* ignore */ }
    return options
  }
  return String(options)
}

function addWordRow() {
  wordRows.value.push({
    type: 'single',
    content: '',
    optionsText: '',
    answer: '',
    explanation: '',
    tags: '',
    confidence: 'low',
  })
}

function removeWordRow(index: number) {
  wordRows.value.splice(index, 1)
}

function resetWordConvert() {
  wordParsed.value = false
  wordRows.value = []
  unparsedText.value = []
  wordImportForm.defaultType = ''
}

async function reparseRow(index: number) {
  const row = wordRows.value[index]
  if (!row) return
  try {
    const fd = new FormData()
    fd.append('content', row.content)
    fd.append('options_text', row.optionsText)
    fd.append('answer', row.answer)
    if (row.type) fd.append('default_type', row.type)
    const res = await http.post('/questions/reparse-single', fd)
    const data = res.data
    row.type = data.type || 'single'
    row.content = data.content || row.content
    row.optionsText = data.optionsText || row.optionsText
    row.answer = data.answer || ''
    row.confidence = data.confidence || 'low'
    ElMessage.success('重新解析完成')
  } catch {
    ElMessage.error('重新解析失败')
  }
}

function exportCsv() {
  const hasContent = wordRows.value.some(r => r.content.trim())
  if (!hasContent) {
    ElMessage.warning('没有可导出的题目')
    return
  }

  // 获取所有选项列，按列数对齐
  let maxOptions = 0
  for (const r of wordRows.value) {
    if (!r.content.trim()) continue
    const opts = r.optionsText.split('\n').map(s => s.trim()).filter(Boolean)
    if (opts.length > maxOptions) maxOptions = opts.length
  }
  if (maxOptions < 1) maxOptions = 1

  const optionHeaders: string[] = []
  for (let i = 0; i < maxOptions; i++) {
    optionHeaders.push(`选项${String.fromCharCode(65 + i)}`) // 选项A, 选项B, ...
  }

  const header = ['type', 'content', ...optionHeaders, 'answer', 'explanation', 'tags'].join(',')
  const rows = wordRows.value
    .filter(r => r.content.trim())
    .map(r => {
      const type = r.type || 'single'
      const content = _csvEscape(r.content)
      const opts = r.optionsText.split('\n').map(s => s.trim()).filter(Boolean)
      const optionCells: string[] = []
      for (let i = 0; i < maxOptions; i++) {
        optionCells.push(_csvEscape(opts[i] || ''))
      }
      const answer = _csvEscape(r.answer)
      const explanation = _csvEscape(r.explanation)
      const tags = _csvEscape(r.tags)
      return [type, content, ...optionCells, answer, explanation, tags].join(',')
    })
  const csv = '\uFEFF' + header + '\n' + rows.join('\n')
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = 'word-export.csv'
  a.click()
  URL.revokeObjectURL(a.href)
  ElMessage.success(`已导出 ${rows.length} 条题目到 word-export.csv`)
}

function _csvEscape(val: string): string {
  if (!val) return ''
  const escaped = val.replace(/"/g, '""')
  if (escaped.includes(',') || escaped.includes('"') || escaped.includes('\n')) {
    return `"${escaped}"`
  }
  return escaped
}

async function downloadSample(type: string) {
  const map: Record<string, string> = {
    csv: '/scripts/sample-questions.csv',
    xlsx: '/scripts/sample-questions.xlsx',
    txt: '/scripts/sample-questions.txt',
  }
  try {
    const res = await fetch(map[type] || map.txt)
    const blob = await res.blob()
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `sample-questions.${type}`
    a.click()
    URL.revokeObjectURL(a.href)
  } catch {
    ElMessage.error('下载失败')
  }
}

function openNew() {
  resetForm()
  dialogVisible.value = true
}

function openEdit(row: Question) {
  editingId.value = row.id
  form.type = row.type
  form.content = row.content
  form.optionsText = (row.options || []).join('\n')
  form.answer = row.answer
  form.explanation = row.explanation || ''
  form.tagsText = (row.tags || []).join(',')
  dialogVisible.value = true
}

async function save() {
  saving.value = true
  try {
    const body = {
      type: form.type,
      content: form.content,
      options: form.optionsText ? form.optionsText.split('\n').filter(Boolean) : null,
      answer: form.answer,
      explanation: form.explanation || null,
      tags: form.tagsText ? form.tagsText.split(',').map((t: string) => t.trim()).filter(Boolean) : [],
      bank_id: bankId,
    }
    if (editingId.value) {
      await http.put(`/questions/${editingId.value}`, body)
    } else {
      await http.post('/questions', body)
    }
    dialogVisible.value = false
    ElMessage.success('已保存')
    fetchQuestions()
  } catch {
    // 错误由 http.ts 拦截器统一处理，此处无需额外操作
  } finally {
    saving.value = false
  }
}

async function previewDedup() {
  dedupVisible.value = true
  dedupLoading.value = true
  dedupGroups.value = []
  try {
    const fd = new FormData()
    fd.append('bank_id', String(bankId))
    if (dedupFilter.type) fd.append('type', dedupFilter.type)
    if (dedupFilter.tag) fd.append('tag', dedupFilter.tag)
    if (dedupFilter.search) fd.append('search', dedupFilter.search)
    const res = await http.post('/questions/deduplicate', fd)
    dedupGroups.value = res.data.groups || []
  } catch {
    ElMessage.error('去重检查失败')
  } finally {
    dedupLoading.value = false
  }
}

async function executeDedup() {
  dedupExecuting.value = true
  try {
    const fd = new FormData()
    fd.append('bank_id', String(bankId))
    fd.append('confirm', 'true')
    const res = await http.post('/questions/deduplicate', fd)
    ElMessage.success(`已删除 ${res.data.deleted_count} 条重复题目`)
    dedupVisible.value = false
    fetchQuestions()
  } catch {
    ElMessage.error('去重失败')
  } finally {
    dedupExecuting.value = false
  }
}

async function remove(id: number) {
  try {
    await http.delete(`/questions/${id}`)
    ElMessage.success('已删除')
    fetchQuestions()
  } catch {
    // 错误由 http.ts 拦截器统一处理
  }
}

onMounted(fetchQuestions)
</script>

<style scoped>
.questions-page { max-width: 1400px; margin: 0 auto; padding: 0 16px; }
.page-header h1 { display: flex; align-items: center; gap: 4px; font-size: 20px; }
.answer-line { display: block; }
/* 列表里的解析：单行省略（hover 全文由单元格 tooltip 负责），标签不被压掉。 */
.explanation-cell {
  display: inline-block;
  max-width: calc(100% - 72px);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
}
.view-pre {
  margin: 0;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}
.view-options { margin-top: 8px; }
.view-answer { margin-top: 8px; }
.explanation-content { font-size: 13px; line-height: 1.6; }
.tag-item { margin-right: 4px; }
</style>
