import { describe, expect, it } from 'vitest'
import { formatBeijingDateTime, formatBeijingShortTime } from './time'

describe('Beijing time formatting', () => {
  it('renders the same instant as Beijing wall-clock time', () => {
    expect(formatBeijingDateTime('2026-01-01T00:00:00Z')).toBe('2026-01-01 08:00:00')
    expect(formatBeijingShortTime('2026-01-01T00:00:00Z')).toBe('01-01 08:00')
  })

  it('does not apply a second offset to an already Beijing timestamp', () => {
    expect(formatBeijingDateTime('2026-01-01T08:00:00+08:00')).toBe('2026-01-01 08:00:00')
  })

  it('treats a legacy naïve value as Beijing wall-clock time', () => {
    expect(formatBeijingDateTime('2026-01-01 08:00:00')).toBe('2026-01-01 08:00:00')
  })
})
