/**
 * Pure draft and mark logic for the exam-taking page (AC-REV4-22).
 *
 * The revision state machine used to live inline in ``ExamDetail.vue``, where
 * it could only be exercised by driving a whole page in a browser.  Moving the
 * decisions here keeps them testable with Vitest while the page keeps owning
 * the reactive plumbing (refs, timers, HTTP, sessionStorage).
 *
 * Nothing in this module touches Vue, the DOM, storage or the network, so the
 * same inputs always produce the same outputs.
 */

import { normalizeMultipleAnswer, selectionForQuestion } from './multipleChoice'

export type DraftSyncStatus = 'synced' | 'pending' | 'syncing' | 'conflict' | 'error'

export type AnswerValue = string | string[]

export type AnswerMap = Record<string, AnswerValue>

export interface DraftConflict {
  revision: number
  answers: AnswerMap
  markedQuestionIds: number[]
}

export interface DraftPayload {
  answers: AnswerMap
  markedQuestionIds: number[]
}

/** The subset of a persisted local draft the state machine needs. */
export interface LocalDraftState {
  revision: number
  dirty?: boolean
  answers?: AnswerMap
  markedQuestionIds?: unknown
}

export interface RestoreInput {
  serverRevision: number
  serverAnswers: AnswerMap
  serverMarked: readonly number[]
  /** ``null`` when storage held nothing or the envelope was rejected. */
  local: LocalDraftState | null
}

export interface RestoreDecision {
  answers: AnswerMap
  markedQuestionIds: number[]
  revision: number
  dirty: boolean
  status: DraftSyncStatus
  conflict: DraftConflict | null
  /** The caller should adopt the locally stored question list. */
  useLocal: boolean
  /** The caller should drop the persisted draft. */
  clearLocal: boolean
}

export type SubmitGate = 'conflict' | 'unsynced' | 'ready'

const STATUS_LABELS: Record<DraftSyncStatus, string> = {
  synced: '草稿已同步',
  pending: '草稿待同步',
  syncing: '草稿同步中',
  conflict: '草稿有冲突',
  error: '草稿同步失败',
}

const STATUS_TAG_TYPES: Record<DraftSyncStatus, 'success' | 'warning' | 'danger' | 'info'> = {
  synced: 'success',
  pending: 'warning',
  syncing: 'info',
  conflict: 'danger',
  error: 'danger',
}

export function draftStatusLabel(status: DraftSyncStatus): string {
  return STATUS_LABELS[status]
}

export function draftStatusTagType(status: DraftSyncStatus): 'success' | 'warning' | 'danger' | 'info' {
  return STATUS_TAG_TYPES[status]
}

// --------------------------------------------------------------------- marks

export function isMarked(markedIds: readonly number[], qid: number): boolean {
  return markedIds.includes(qid)
}

/**
 * Toggle one question's mark.  Unmarking preserves the order of the remaining
 * ids and marking appends, so the payload the server sees is stable.
 */
export function toggleMarked(markedIds: readonly number[], qid: number): number[] {
  return isMarked(markedIds, qid)
    ? markedIds.filter((id) => id !== qid)
    : [...markedIds, qid]
}

/**
 * Index of the next marked question after ``currentIndex``, wrapping around.
 * ``null`` when nothing is marked or the list is empty.
 *
 * ``questionIds`` must be the current order, because the search is positional.
 */
export function nextMarkedIndex(
  markedIds: readonly number[],
  questionIds: readonly number[],
  currentIndex: number,
): number | null {
  if (markedIds.length === 0 || questionIds.length === 0) return null
  const marked = new Set(markedIds)
  for (let offset = 1; offset <= questionIds.length; offset += 1) {
    const index = (currentIndex + offset) % questionIds.length
    if (marked.has(questionIds[index])) return index
  }
  return null
}

// ------------------------------------------------------------------- answers

export function isAnswered(answer: AnswerValue | null | undefined): boolean {
  if (answer === undefined || answer === null) return false
  if (Array.isArray(answer)) return answer.length > 0
  return String(answer).trim() !== ''
}

/** Deep-ish copy: the server payload must not be mutated by later edits. */
export function cloneAnswers(value: AnswerMap): AnswerMap {
  return Object.fromEntries(
    Object.entries(value).map(([key, answer]) => [key, Array.isArray(answer) ? [...answer] : answer]),
  )
}

/** The subset of a question definition the answer normaliser needs. */
export interface NormalizableQuestion {
  id: number
  type?: string
  options?: readonly string[] | null
}

/**
 * Normalised draft value for one question, or ``undefined`` when nothing
 * valid remains and the key should be dropped.
 *
 * Dispositions (AUD7-04):
 * - **multiple**: any legacy format ("A,C", "A，C", a JSON array, duplicates,
 *   options that no longer exist) becomes the option-ordered selection set;
 *   an empty set drops the key, so the navigator, the checkboxes and the
 *   payload agree from the first render instead of only at display time;
 * - **option-bearing non-multiple** (single / judge): an exact match of the
 *   raw value wins first - an option label may itself contain a comma -
 *   otherwise the value is parsed as a legacy multi-style draft and the
 *   first valid option is kept; anything else drops the key;
 * - **questions without options** (fill / essay): the value passes through.
 */
export function normalizeAnswerForQuestion(
  question: NormalizableQuestion | null | undefined,
  answer: AnswerValue | null | undefined,
): AnswerValue | undefined {
  if (answer === null || answer === undefined) return undefined
  if (question?.type === 'multiple') {
    const selection = selectionForQuestion(question, answer)
    return selection.length > 0 ? selection : undefined
  }
  const labels = [...(question?.options ?? [])]
  if (labels.length === 0) return Array.isArray(answer) ? [...answer] : String(answer)
  const raw = String(answer).trim()
  if (labels.includes(raw)) return raw
  const parts = normalizeMultipleAnswer(answer)
  if (parts.length === 0) return undefined
  const valid = parts.filter((part) => labels.includes(part))
  return valid.length > 0 ? valid[0] : undefined
}

/**
 * Normalise a whole restored answers map against the question list that will
 * actually be rendered.
 *
 * Keys that do not belong to any question in the paper (a question removed
 * between sessions) are dropped.  Called at every restore boundary - the
 * page load path and the "use server draft" conflict path - so the stored
 * state itself is clean, not just its presentation (AUD7-04).
 */
export function normalizeAnswersState(
  questions: readonly NormalizableQuestion[],
  answers: Record<string, AnswerValue>,
): Record<string, AnswerValue> {
  const byId = new Map(questions.map((question) => [String(question.id), question]))
  const next: Record<string, AnswerValue> = {}
  for (const [key, value] of Object.entries(answers)) {
    const question = byId.get(key)
    if (!question) continue
    const normalized = normalizeAnswerForQuestion(question, value)
    if (normalized !== undefined) next[key] = normalized
  }
  return next
}

export function isSameDraft(left: DraftPayload, right: DraftPayload): boolean {
  return JSON.stringify(left.answers) === JSON.stringify(right.answers)
    && JSON.stringify(left.markedQuestionIds) === JSON.stringify(right.markedQuestionIds)
}

// ------------------------------------------------------- conflict transport

/**
 * Validate the ``DRAFT_CONFLICT`` context carried in a 409 body.
 *
 * Returns ``null`` for anything malformed so a bad gateway response degrades to
 * a plain sync error instead of poisoning the conflict dialog with ``NaN``.
 */
export function conflictFromContext(context: unknown): DraftConflict | null {
  if (!context || typeof context !== 'object') return null
  const value = context as {
    server_revision?: unknown
    server_answers?: unknown
    server_marked_question_ids?: unknown
  }
  const revision = Number(value.server_revision)
  const answers = value.server_answers
  const marked = value.server_marked_question_ids
  if (!Number.isInteger(revision) || revision < 0) return null
  if (!answers || typeof answers !== 'object' || Array.isArray(answers)) return null
  if (!Array.isArray(marked)) return null
  return {
    revision,
    answers: cloneAnswers(answers as AnswerMap),
    markedQuestionIds: marked.map((id) => Number(id)).filter(Number.isInteger),
  }
}

// ------------------------------------------------------- the state machine

/**
 * Outcome of an accepted PUT.
 *
 * Edits made while the request was in flight mean the payload on the server is
 * already stale, so the draft stays dirty and a follow-up sync is queued.
 */
export function resolveSyncAccepted(
  current: DraftPayload,
  payload: DraftPayload,
): { dirty: boolean; status: DraftSyncStatus } {
  return isSameDraft(current, payload)
    ? { dirty: false, status: 'synced' }
    : { dirty: true, status: 'pending' }
}

export function acceptServerDraftState(conflict: DraftConflict): {
  answers: AnswerMap
  markedQuestionIds: number[]
  revision: number
} {
  return {
    answers: cloneAnswers(conflict.answers),
    markedQuestionIds: [...conflict.markedQuestionIds],
    revision: conflict.revision,
  }
}

/**
 * Keep the local edits but adopt the server revision, so the next PUT is
 * accepted instead of conflicting again.
 */
export function keepLocalDraftState(conflict: DraftConflict): {
  revision: number
  dirty: boolean
  status: DraftSyncStatus
} {
  return { revision: conflict.revision, dirty: true, status: 'pending' }
}

/**
 * Decide what the page should do with the persisted draft on load.
 *
 * The rule is deliberately asymmetric: a **newer server revision always wins**
 * for a clean local draft (stale storage is dropped), but an unsynchronised
 * local edit must never disappear silently - it is surfaced as the same
 * explicit server/local choice the live 409 path offers.
 */
export function resolveDraftRestore(input: RestoreInput): RestoreDecision {
  const { serverRevision, serverAnswers, serverMarked, local } = input
  const serverState: RestoreDecision = {
    answers: cloneAnswers(serverAnswers),
    markedQuestionIds: [...serverMarked],
    revision: serverRevision,
    dirty: false,
    status: 'synced',
    conflict: null,
    useLocal: false,
    clearLocal: false,
  }
  if (!local) return serverState

  const localRevision = Number.isInteger(local.revision) ? local.revision : 0
  const localMarked = Array.isArray(local.markedQuestionIds) ? [...local.markedQuestionIds] : null

  if (localRevision < serverRevision) {
    if (local.dirty !== true) {
      return { ...serverState, clearLocal: true }
    }
    return {
      answers: cloneAnswers(local.answers || {}),
      markedQuestionIds: localMarked ?? [],
      revision: serverRevision,
      dirty: true,
      status: 'conflict',
      conflict: {
        revision: serverRevision,
        answers: cloneAnswers(serverAnswers),
        markedQuestionIds: [...serverMarked],
      },
      useLocal: true,
      clearLocal: false,
    }
  }

  const dirty = localRevision > serverRevision || local.dirty === true
  return {
    answers: cloneAnswers(local.answers || serverAnswers),
    markedQuestionIds: localMarked ?? [...serverMarked],
    revision: serverRevision,
    dirty,
    status: dirty ? 'pending' : 'synced',
    conflict: null,
    useLocal: true,
    clearLocal: false,
  }
}

/**
 * Whether a submit may proceed.
 *
 * An unresolved conflict always blocks; a dirty draft blocks only when the
 * flush could not confirm it reached the server.
 */
export function draftSubmitGate(state: {
  status: DraftSyncStatus
  dirty: boolean
  flushed: boolean
}): SubmitGate {
  if (state.status === 'conflict') return 'conflict'
  if (!state.flushed && state.dirty) return 'unsynced'
  return 'ready'
}
