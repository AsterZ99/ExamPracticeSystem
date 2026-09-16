/**
 * Pure multiple-choice selection logic for the exam page (AUD5-07).
 *
 * The "select all" / "clear" buttons and the option-level correctness highlight
 * used to be inline in ``ExamDetail.vue``, so they could only be exercised by
 * driving a whole page in a browser - and the browser suites do not cover the
 * select-all path.  The backend grades a multiple-choice answer as a set, so a
 * frontend that sends the wrong set is indistinguishable from a wrong answer.
 * Keeping the set arithmetic here makes it unit testable.
 *
 * Nothing in this module touches Vue, the DOM, storage or the network.
 */

export type MultipleAnswer = string | string[] | null | undefined

/**
 * Parse a stored multiple-choice answer into its option set.
 *
 * Historical rows may carry a JSON array, a comma separated string, or the
 * full-width comma that Chinese input methods produce.
 */
export function normalizeMultipleAnswer(answer: MultipleAnswer): string[] {
  if (Array.isArray(answer)) {
    return answer.map((item) => String(item).trim()).filter(Boolean)
  }
  if (answer === null || answer === undefined) return []
  const text = String(answer).trim()
  if (!text) return []
  try {
    const parsed: unknown = JSON.parse(text)
    if (Array.isArray(parsed)) {
      return parsed.map((item) => String(item).trim()).filter(Boolean)
    }
  } catch {
    // Plain comma-separated answers are also supported.
  }
  return text.split(/[，,]/).map((item) => item.trim()).filter(Boolean)
}

/** Every option label of a question, as a fresh array. */
export function optionLabels(options: readonly string[] | null | undefined): string[] {
  return [...(options ?? [])]
}

/** The selection after "select all". */
export function selectAllOptions(options: readonly string[] | null | undefined): string[] {
  return optionLabels(options)
}

/** The selection after "clear". */
export function clearOptions(): string[] {
  return []
}

/**
 * The user's selection for one question, normalised against that question's
 * own options.
 *
 * A draft restored from the server or from old local storage can carry a
 * legacy string, duplicates, or options that no longer exist.  Filtering to
 * the question's current options - in the order the UI renders them - is what
 * keeps the checkboxes, the navigator's answered state and the HTTP payload in
 * agreement (AUD6-04): without it a ``"A,C"`` draft rendered as "answered" in
 * the navigator while no checkbox was ticked.
 */
export function selectionForQuestion(
  question: { options?: readonly string[] | null } | null | undefined,
  answer: MultipleAnswer,
): string[] {
  const labels = [...(question?.options ?? [])]
  if (labels.length === 0) return []
  const chosen = new Set(normalizeMultipleAnswer(answer))
  return labels.filter((label) => chosen.has(label))
}

/**
 * Whether "select all" has nothing left to add.
 *
 * This is a **set** comparison against the question's own options, not a length
 * comparison: a selection of the same length that contains a duplicate or an
 * option that no longer exists must not disable the button (AUD6-04).
 *
 * A question with no options reports itself as fully selected, which keeps the
 * button disabled exactly as the page did before this logic was extracted
 * (``0 === 0`` counted as "nothing left to add").  Extracting shared logic must
 * not quietly change behaviour.
 */
export function isEveryOptionSelected(
  options: readonly string[] | null | undefined,
  selected: readonly string[] | null | undefined,
): boolean {
  const chosen = new Set(selected ?? [])
  return (options ?? []).every((label) => chosen.has(label))
}

/** Whether "clear" has anything to remove. */
export function hasSelection(selected: readonly string[] | null | undefined): boolean {
  return (selected ?? []).length > 0
}

/** The correct option set of a question, tolerant of legacy answer formats. */
export function correctOptions(question: { answer?: MultipleAnswer } | null | undefined): string[] {
  return normalizeMultipleAnswer(question?.answer)
}

/**
 * Whether one option is part of the correct set.
 *
 * Only used to colour the review view after submission; grading always happens
 * on the server.
 */
export function isCorrectOption(
  question: { answer?: MultipleAnswer } | null | undefined,
  option: string,
): boolean {
  return correctOptions(question).includes(option)
}

/**
 * Options the user picked that are *not* correct - the set the review view
 * marks in red.
 */
export function selectedWrongOptions(
  question: { answer?: MultipleAnswer } | null | undefined,
  selected: readonly string[] | null | undefined,
): string[] {
  const correct = new Set(correctOptions(question))
  return [...(selected ?? [])].filter((option) => !correct.has(option))
}
