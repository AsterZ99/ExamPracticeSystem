/**
 * Parse the answer formats used by imported and manually entered questions.
 *
 * `options` 传入时**整串原文优先**：单选题的答案文本本身可能含 `，`/`、`/`,`（如选项
 * 「北京，上海」），此时不能按分隔符拆开，否则背题/详情页会把「正确答案」截成前半段，
 * 正确选项匹配也会失效。只有整串不匹配任何选项时才回退到分隔解析（多选口径）。
 */
export function answerValues(
  answer: string | null | undefined,
  options?: string[] | null,
): string[] {
  if (!answer) return []
  const raw = String(answer).trim()
  if (!raw) return []
  if (options?.length) {
    const target = normalize(raw)
    if (options.some((option) => normalize(option) === target)) return [raw]
  }
  try {
    const parsed: unknown = JSON.parse(answer)
    if (Array.isArray(parsed)) {
      return parsed.map((value) => String(value).trim()).filter(Boolean)
    }
  } catch {
    // Legacy data may use comma-separated multiple-choice answers.
  }
  return answer.split(/[，,]/).map((value) => value.trim()).filter(Boolean)
}

function normalize(value: string): string {
  return value.trim().toUpperCase()
}

function formatOption(value: string, options: string[]): string {
  const normalized = normalize(value)
  const index = options.findIndex((option, optionIndex) => (
    normalize(option) === normalized || String.fromCharCode(65 + optionIndex) === normalized
  ))
  return index >= 0 ? `${String.fromCharCode(65 + index)}. ${options[index]}` : value
}

/**
 * Return display lines instead of joining multiple-choice answers into one
 * sentence. This keeps every selected option on its own line everywhere.
 */
export function formatAnswerLines(
  answer: string | null | undefined,
  options: string[] | null | undefined,
  type?: string,
): string[] {
  const values = answerValues(answer, options)
  if (!values.length) return ['']
  if (type === 'multiple' && options?.length) {
    return values.map((value) => formatOption(value, options))
  }
  if (type === 'single' && options?.length) {
    return [formatOption(values[0], options)]
  }
  return [values.join('；')]
}

const JUDGE_TRUE_VALUES = new Set(['正确', '对', '√', '✓', '✔', 'T', 'TRUE', '是', 'Y', 'YES', '1'])
const JUDGE_FALSE_VALUES = new Set(['错误', '错', '×', '✗', '✘', 'X', 'F', 'FALSE', '否', 'N', 'NO', '0'])

/**
 * Normalise a judge answer to 正确/错误 so option highlights match any synonym
 * (`对/√/T/TRUE` …). Mirrors the backend ``answers.normalize_judge``.
 */
export function normalizeJudge(value: unknown): '正确' | '错误' | null {
  if (typeof value === 'boolean') return value ? '正确' : '错误'
  if (value === null || value === undefined) return null
  const text = String(value).trim()
  if (!text) return null
  const upper = text.toUpperCase()
  if (JUDGE_TRUE_VALUES.has(upper) || JUDGE_TRUE_VALUES.has(text)) return '正确'
  if (JUDGE_FALSE_VALUES.has(upper) || JUDGE_FALSE_VALUES.has(text)) return '错误'
  return null
}

export function isJudgeTrue(value: unknown): boolean {
  return normalizeJudge(value) === '正确'
}
