import type { QuestionBank } from '../types'

/** Return the administrator-selected bank, falling back to the first sorted bank. */
export function preferredBankId(banks: QuestionBank[]): number | null {
  return banks.find((bank) => bank.is_default)?.id ?? banks[0]?.id ?? null
}
