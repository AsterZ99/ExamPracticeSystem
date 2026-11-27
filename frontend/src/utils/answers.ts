/** Parse the answer formats used by imported and manually entered questions. */
export function answerValues(answer: string | null | undefined): string[] {
  if (!answer) return []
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
  const values = answerValues(answer)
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
