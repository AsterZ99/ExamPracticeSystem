/**
 * Vitest coverage for the multiple-choice selection logic (AUD5-07).
 *
 * The audit noted that "select all" was inline page logic with no unit test, so
 * a break in it could only be caught by a browser suite that does not cover the
 * path.  These cases pin the set arithmetic that feeds the graded payload.
 */

import { describe, expect, it } from 'vitest'

import {
  clearOptions,
  correctOptions,
  hasSelection,
  isCorrectOption,
  isEveryOptionSelected,
  normalizeMultipleAnswer,
  optionLabels,
  selectAllOptions,
  selectedWrongOptions,
} from './multipleChoice'

describe('normalizeMultipleAnswer', () => {
  it('keeps a JSON array', () => {
    expect(normalizeMultipleAnswer('["A","C"]')).toEqual(['A', 'C'])
  })

  it('splits a half-width comma separated legacy answer', () => {
    expect(normalizeMultipleAnswer('A,C')).toEqual(['A', 'C'])
  })

  it('splits the full-width comma Chinese input methods produce', () => {
    expect(normalizeMultipleAnswer('A，C')).toEqual(['A', 'C'])
  })

  it('passes an array through, trimming and dropping blanks', () => {
    expect(normalizeMultipleAnswer([' A ', '', '  ', 'C'])).toEqual(['A', 'C'])
  })

  it('treats empty input as an empty set', () => {
    expect(normalizeMultipleAnswer('')).toEqual([])
    expect(normalizeMultipleAnswer('   ')).toEqual([])
    expect(normalizeMultipleAnswer(null)).toEqual([])
    expect(normalizeMultipleAnswer(undefined)).toEqual([])
    expect(normalizeMultipleAnswer([])).toEqual([])
  })
})

describe('select all and clear', () => {
  const options = ['A', 'B', 'C', 'D']

  it('selects every option in order', () => {
    expect(selectAllOptions(options)).toEqual(options)
  })

  it('returns a copy, so later edits cannot mutate the question', () => {
    const selected = selectAllOptions(options)
    selected.push('E')
    expect(options).toEqual(['A', 'B', 'C', 'D'])
  })

  it('clears to an empty set', () => {
    expect(clearOptions()).toEqual([])
  })

  it('copes with a question that has no options', () => {
    expect(selectAllOptions(null)).toEqual([])
    expect(selectAllOptions(undefined)).toEqual([])
    expect(optionLabels(null)).toEqual([])
  })
})

describe('button enablement', () => {
  it('disables select-all only once every option is selected', () => {
    const options = ['A', 'B']
    expect(isEveryOptionSelected(options, [])).toBe(false)
    expect(isEveryOptionSelected(options, ['A'])).toBe(false)
    expect(isEveryOptionSelected(options, ['A', 'B'])).toBe(true)
  })

  it('keeps an option-less question disabled, matching the original page', () => {
    // The pre-extraction condition was `options.length === selected.length`,
    // so 0 === 0 counted as "nothing left to add".  Preserved on purpose.
    expect(isEveryOptionSelected([], [])).toBe(true)
    expect(isEveryOptionSelected(null, null)).toBe(true)
  })

  it('disables clear only when nothing is selected', () => {
    expect(hasSelection([])).toBe(false)
    expect(hasSelection(null)).toBe(false)
    expect(hasSelection(['A'])).toBe(true)
  })
})

describe('review highlighting', () => {
  const question = { answer: '["A","C"]' }

  it('exposes the correct set', () => {
    expect(correctOptions(question)).toEqual(['A', 'C'])
    expect(correctOptions({ answer: 'A，C' })).toEqual(['A', 'C'])
  })

  it('marks the correct options', () => {
    expect(isCorrectOption(question, 'A')).toBe(true)
    expect(isCorrectOption(question, 'C')).toBe(true)
    expect(isCorrectOption(question, 'B')).toBe(false)
  })

  it('marks picked options that are not correct', () => {
    expect(selectedWrongOptions(question, ['A', 'B'])).toEqual(['B'])
    expect(selectedWrongOptions(question, ['A', 'C'])).toEqual([])
    expect(selectedWrongOptions(question, [])).toEqual([])
    expect(selectedWrongOptions(question, null)).toEqual([])
  })

  it('handles a question with no answer field', () => {
    expect(correctOptions({})).toEqual([])
    expect(correctOptions(null)).toEqual([])
    expect(isCorrectOption(undefined, 'A')).toBe(false)
  })
})

describe('select-all then grade', () => {
  it('marks every option correct when the key is the full set', () => {
    // The common case the button exists for: the correct answer is all options.
    const options = ['A', 'B', 'C']
    const question = { answer: '["A","B","C"]' }
    const selected = selectAllOptions(options)

    expect(selected).toEqual(['A', 'B', 'C'])
    expect(isEveryOptionSelected(options, selected)).toBe(true)
    expect(selectedWrongOptions(question, selected)).toEqual([])
  })

  it('reports the surplus options when select-all overfills a subset key', () => {
    const options = ['A', 'B', 'C']
    const question = { answer: '["A","B"]' }
    const selected = selectAllOptions(options)

    expect(selectedWrongOptions(question, selected)).toEqual(['C'])
  })
})
