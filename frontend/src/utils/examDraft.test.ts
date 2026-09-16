/**
 * Vitest coverage for the exam draft revision state machine and mark logic
 * (AC-REV4-22).  These cases are the specification for the decisions that used
 * to be untestable inside ``ExamDetail.vue``.
 */

import { describe, expect, it } from 'vitest'

import {
  acceptServerDraftState,
  cloneAnswers,
  conflictFromContext,
  draftStatusLabel,
  draftStatusTagType,
  draftSubmitGate,
  isAnswered,
  isMarked,
  isSameDraft,
  keepLocalDraftState,
  nextMarkedIndex,
  normalizeAnswerForQuestion,
  normalizeAnswersState,
  resolveDraftRestore,
  resolveSyncAccepted,
  toggleMarked,
} from './examDraft'

describe('marks', () => {
  it('reports membership', () => {
    expect(isMarked([2, 5], 5)).toBe(true)
    expect(isMarked([2, 5], 3)).toBe(false)
    expect(isMarked([], 1)).toBe(false)
  })

  it('appends when marking and keeps the order when unmarking', () => {
    expect(toggleMarked([], 7)).toEqual([7])
    expect(toggleMarked([1, 2], 3)).toEqual([1, 2, 3])
    expect(toggleMarked([1, 2, 3], 2)).toEqual([1, 3])
  })

  it('does not mutate the input array', () => {
    const ids = [1, 2]
    expect(toggleMarked(ids, 3)).not.toBe(ids)
    expect(ids).toEqual([1, 2])
  })

  it('toggles back to the original set', () => {
    expect(toggleMarked(toggleMarked([4], 9), 9)).toEqual([4])
  })

  it('jumps to the next marked question and wraps around', () => {
    // The search matches *question ids* and returns an *index*, so it must skip
    // unmarked neighbours instead of treating the marked list as indices.
    expect(nextMarkedIndex([12], [10, 11, 12, 13], 0)).toBe(2)
    expect(nextMarkedIndex([10], [10, 11, 12, 13], 3)).toBe(0)
    expect(nextMarkedIndex([11, 13], [10, 11, 12, 13], 1)).toBe(3)
  })

  it('ignores marked ids that are absent from the current question list', () => {
    expect(nextMarkedIndex([99], [10, 11, 12, 13], 0)).toBeNull()
  })

  it('returns null when nothing can be jumped to', () => {
    expect(nextMarkedIndex([], [10, 11], 0)).toBeNull()
    expect(nextMarkedIndex([1], [], 0)).toBeNull()
  })
})

describe('answer helpers', () => {
  it('treats empty values as unanswered', () => {
    expect(isAnswered(undefined)).toBe(false)
    expect(isAnswered(null)).toBe(false)
    expect(isAnswered('')).toBe(false)
    expect(isAnswered('   ')).toBe(false)
    expect(isAnswered([])).toBe(false)
  })

  it('treats filled values as answered', () => {
    expect(isAnswered('A')).toBe(true)
    expect(isAnswered(['A'])).toBe(true)
    expect(isAnswered(['A', 'B'])).toBe(true)
  })

  it('clones arrays so later edits cannot mutate a queued payload', () => {
    const source = { 1: 'A', 2: ['A', 'B'] }
    const copy = cloneAnswers(source)
    expect(copy).toEqual(source)
    ;(copy['2'] as string[]).push('C')
    expect(source['2']).toEqual(['A', 'B'])
  })
})

describe('draft comparison', () => {
  it('compares both answers and marks', () => {
    const base = { answers: { 1: 'A' }, markedQuestionIds: [1] }
    expect(isSameDraft(base, { answers: { 1: 'A' }, markedQuestionIds: [1] })).toBe(true)
    expect(isSameDraft(base, { answers: { 1: 'B' }, markedQuestionIds: [1] })).toBe(false)
    expect(isSameDraft(base, { answers: { 1: 'A' }, markedQuestionIds: [] })).toBe(false)
  })
})

describe('409 conflict context', () => {
  it('accepts a well formed context', () => {
    const conflict = conflictFromContext({
      server_revision: 3,
      server_answers: { 1: 'A' },
      server_marked_question_ids: [1, '2'],
    })
    expect(conflict).toEqual({
      revision: 3,
      answers: { 1: 'A' },
      markedQuestionIds: [1, 2],
    })
  })

  it('rejects malformed contexts instead of producing NaN', () => {
    expect(conflictFromContext(undefined)).toBeNull()
    expect(conflictFromContext(null)).toBeNull()
    expect(conflictFromContext('nope')).toBeNull()
    expect(conflictFromContext({ server_revision: -1, server_answers: {}, server_marked_question_ids: [] })).toBeNull()
    expect(conflictFromContext({ server_revision: 1.5, server_answers: {}, server_marked_question_ids: [] })).toBeNull()
    expect(conflictFromContext({ server_revision: 1, server_answers: 'x', server_marked_question_ids: [] })).toBeNull()
    expect(conflictFromContext({ server_revision: 1, server_answers: {}, server_marked_question_ids: {} })).toBeNull()
  })
})

describe('accepted sync outcome', () => {
  it('settles when nothing changed while the request was in flight', () => {
    const payload = { answers: { 1: 'A' }, markedQuestionIds: [1] }
    expect(resolveSyncAccepted(payload, payload)).toEqual({ dirty: false, status: 'synced' })
  })

  it('stays dirty when the user answered during the request', () => {
    expect(resolveSyncAccepted(
      { answers: { 1: 'B' }, markedQuestionIds: [1] },
      { answers: { 1: 'A' }, markedQuestionIds: [1] },
    )).toEqual({ dirty: true, status: 'pending' })
  })

  it('stays dirty when a mark changed during the request', () => {
    expect(resolveSyncAccepted(
      { answers: { 1: 'A' }, markedQuestionIds: [] },
      { answers: { 1: 'A' }, markedQuestionIds: [1] },
    )).toEqual({ dirty: true, status: 'pending' })
  })
})

describe('conflict resolution', () => {
  const conflict = { revision: 4, answers: { 1: 'A' }, markedQuestionIds: [1] }

  it('adopting the server draft becomes clean and synced', () => {
    const state = acceptServerDraftState(conflict)
    expect(state).toEqual({ answers: { 1: 'A' }, markedQuestionIds: [1], revision: 4 })
  })

  it('keeping the local draft adopts the revision so the next PUT succeeds', () => {
    expect(keepLocalDraftState(conflict)).toEqual({ revision: 4, dirty: true, status: 'pending' })
  })
})

describe('draft restore state machine', () => {
  const server = {
    serverRevision: 2,
    serverAnswers: { 1: 'A' },
    serverMarked: [1],
  }

  it('uses the server state when storage is empty', () => {
    const decision = resolveDraftRestore({ ...server, local: null })
    expect(decision).toMatchObject({
      answers: { 1: 'A' },
      markedQuestionIds: [1],
      revision: 2,
      dirty: false,
      status: 'synced',
      conflict: null,
      useLocal: false,
      clearLocal: false,
    })
  })

  it('drops stale clean storage and keeps the server state', () => {
    const decision = resolveDraftRestore({
      ...server,
      local: { revision: 1, dirty: false, answers: { 1: 'B' }, markedQuestionIds: [9] },
    })
    expect(decision.answers).toEqual({ 1: 'A' })
    expect(decision.markedQuestionIds).toEqual([1])
    expect(decision.status).toBe('synced')
    expect(decision.clearLocal).toBe(true)
    expect(decision.useLocal).toBe(false)
  })

  it('never discards an unsynchronised local edit behind a newer server revision', () => {
    const decision = resolveDraftRestore({
      ...server,
      local: { revision: 1, dirty: true, answers: { 1: 'B' }, markedQuestionIds: [9] },
    })
    expect(decision.useLocal).toBe(true)
    expect(decision.clearLocal).toBe(false)
    expect(decision.answers).toEqual({ 1: 'B' })
    expect(decision.markedQuestionIds).toEqual([9])
    expect(decision.dirty).toBe(true)
    expect(decision.status).toBe('conflict')
    expect(decision.conflict).toEqual({ revision: 2, answers: { 1: 'A' }, markedQuestionIds: [1] })
  })

  it('restores a newer local revision and re-syncs it', () => {
    const decision = resolveDraftRestore({
      ...server,
      local: { revision: 3, dirty: false, answers: { 1: 'C' }, markedQuestionIds: [7] },
    })
    expect(decision.answers).toEqual({ 1: 'C' })
    expect(decision.markedQuestionIds).toEqual([7])
    expect(decision.dirty).toBe(true)
    expect(decision.status).toBe('pending')
    expect(decision.useLocal).toBe(true)
  })

  it('falls back to the server answers when the local draft has none', () => {
    const decision = resolveDraftRestore({ ...server, local: { revision: 2, dirty: false } })
    expect(decision.answers).toEqual({ 1: 'A' })
    expect(decision.markedQuestionIds).toEqual([1])
    expect(decision.dirty).toBe(false)
    expect(decision.status).toBe('synced')
  })

  it('treats a missing revision as zero rather than NaN', () => {
    const decision = resolveDraftRestore({
      ...server,
      local: { revision: Number.NaN, dirty: true, answers: { 1: 'D' } },
    })
    expect(decision.status).toBe('conflict')
    expect(decision.answers).toEqual({ 1: 'D' })
    expect(decision.markedQuestionIds).toEqual([])
  })

  it('ignores a non-array mark list', () => {
    const decision = resolveDraftRestore({ ...server, local: { revision: 2, dirty: false, markedQuestionIds: 'x' } })
    expect(decision.markedQuestionIds).toEqual([1])
  })

  it('treats an equal revision with a clean local draft as synced', () => {
    const decision = resolveDraftRestore({
      ...server,
      local: { revision: 2, dirty: false, answers: { 1: 'A' }, markedQuestionIds: [1] },
    })
    expect(decision.dirty).toBe(false)
    expect(decision.status).toBe('synced')
    expect(decision.conflict).toBeNull()
  })
})

describe('submit gate', () => {
  it('blocks while a conflict is unresolved', () => {
    expect(draftSubmitGate({ status: 'conflict', dirty: true, flushed: true })).toBe('conflict')
  })

  it('blocks a dirty draft that could not be flushed', () => {
    expect(draftSubmitGate({ status: 'pending', dirty: true, flushed: false })).toBe('unsynced')
    expect(draftSubmitGate({ status: 'error', dirty: true, flushed: false })).toBe('unsynced')
  })

  it('allows a flushed draft', () => {
    expect(draftSubmitGate({ status: 'synced', dirty: false, flushed: true })).toBe('ready')
    expect(draftSubmitGate({ status: 'pending', dirty: true, flushed: true })).toBe('ready')
  })
})

describe('status presentation', () => {
  it('labels every state', () => {
    expect(draftStatusLabel('synced')).toBe('草稿已同步')
    expect(draftStatusLabel('pending')).toBe('草稿待同步')
    expect(draftStatusLabel('syncing')).toBe('草稿同步中')
    expect(draftStatusLabel('conflict')).toBe('草稿有冲突')
    expect(draftStatusLabel('error')).toBe('草稿同步失败')
  })

  it('tags conflicts and errors as danger', () => {
    expect(draftStatusTagType('conflict')).toBe('danger')
    expect(draftStatusTagType('error')).toBe('danger')
    expect(draftStatusTagType('synced')).toBe('success')
    expect(draftStatusTagType('pending')).toBe('warning')
    expect(draftStatusTagType('syncing')).toBe('info')
  })
})

describe('answer state normalisation (AUD7-04)', () => {
  const single = { id: 1, type: 'single', options: ['A', 'B'] }
  const multiple = { id: 2, type: 'multiple', options: ['A', 'B', 'C'] }
  const judge = { id: 3, type: 'judge', options: ['正确', '错误'] }
  const fill = { id: 4, type: 'fill', options: [] }
  const paper = [single, multiple, judge, fill]

  it('keeps an exact option match before any comma parsing', () => {
    // An option label may itself contain a comma - the raw value wins first.
    const commaOption = { id: 5, type: 'single', options: ['A,C', 'B'] }
    expect(normalizeAnswerForQuestion(commaOption, 'A,C')).toBe('A,C')
    expect(normalizeAnswerForQuestion(single, 'A')).toBe('A')
    expect(normalizeAnswerForQuestion(judge, '正确')).toBe('正确')
  })

  it('parses legacy multi-style drafts on a single choice to the first valid option', () => {
    expect(normalizeAnswerForQuestion(single, 'A,B')).toBe('A')
    expect(normalizeAnswerForQuestion(single, ['A', 'B'])).toBe('A')
    expect(normalizeAnswerForQuestion(single, 'B,Z')).toBe('B')
    expect(normalizeAnswerForQuestion(single, 'A，B')).toBe('A')
  })

  it('drops single-choice values that match no current option', () => {
    expect(normalizeAnswerForQuestion(single, 'Z')).toBeUndefined()
    expect(normalizeAnswerForQuestion(single, '')).toBeUndefined()
    expect(normalizeAnswerForQuestion(single, null)).toBeUndefined()
    expect(normalizeAnswerForQuestion(single, 'Z,W')).toBeUndefined()
  })

  it('normalises multiple-choice drafts to the option-ordered selection set', () => {
    expect(normalizeAnswerForQuestion(multiple, 'A,C')).toEqual(['A', 'C'])
    expect(normalizeAnswerForQuestion(multiple, 'C,A')).toEqual(['A', 'C'])
    expect(normalizeAnswerForQuestion(multiple, 'A，C')).toEqual(['A', 'C'])
    expect(normalizeAnswerForQuestion(multiple, '["A","C"]')).toEqual(['A', 'C'])
    expect(normalizeAnswerForQuestion(multiple, ['C', 'A', 'C'])).toEqual(['A', 'C'])
    expect(normalizeAnswerForQuestion(multiple, 'A,Z')).toEqual(['A'])
  })

  it('drops an empty multiple-choice selection instead of keeping an empty array', () => {
    expect(normalizeAnswerForQuestion(multiple, 'Z')).toBeUndefined()
    expect(normalizeAnswerForQuestion(multiple, '')).toBeUndefined()
    expect(normalizeAnswerForQuestion(multiple, [])).toBeUndefined()
  })

  it('passes values through for questions without options', () => {
    expect(normalizeAnswerForQuestion(fill, '答案')).toBe('答案')
    expect(normalizeAnswerForQuestion({ id: 6, type: 'essay' }, '内容')).toBe('内容')
    expect(normalizeAnswerForQuestion(fill, undefined)).toBeUndefined()
  })

  it('normalises a whole map and drops keys of questions not in the paper', () => {
    expect(normalizeAnswersState(paper, {
      '1': 'A',
      '2': 'A,C',
      '3': '正确',
      '4': '答案',
      '99': 'A',
    })).toEqual({ '1': 'A', '2': ['A', 'C'], '3': '正确', '4': '答案' })
  })

  it('returns an empty map for a stale paper or empty answers', () => {
    expect(normalizeAnswersState([], { '1': 'A' })).toEqual({})
    expect(normalizeAnswersState(paper, {})).toEqual({})
  })
})
