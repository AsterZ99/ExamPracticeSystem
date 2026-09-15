import { describe, expect, it } from 'vitest'
import {
  CELL_MIN_WIDTH,
  ROW_HEIGHT,
  buildNavigatorRows,
  columnCountFor,
  filterItems,
  groupItemsByType,
  mountedCellCount,
  rowIndexOfIndex,
  scrollTopForRow,
  showsTypeBadge,
  virtualWindow,
  type NavigatorItem,
} from './questionNavigator'

function makeItems(count: number, type = 'single'): NavigatorItem[] {
  return Array.from({ length: count }, (_, index) => ({
    id: index + 1,
    index,
    type,
    state: 'unanswered' as const,
  }))
}

describe('navigator column model', () => {
  it('fits at least one column even at an unusable width', () => {
    expect(columnCountFor(0)).toBe(1)
    expect(columnCountFor(CELL_MIN_WIDTH)).toBe(1)
  })

  it('derives the column count from the viewport width', () => {
    expect(columnCountFor(320)).toBe(5)
    expect(columnCountFor(375)).toBe(6)
    expect(columnCountFor(1200)).toBeGreaterThan(columnCountFor(375))
  })
})

describe('navigator filtering', () => {
  const items: NavigatorItem[] = [
    { id: 1, index: 0, type: 'single', state: 'answered' },
    { id: 2, index: 1, type: 'single', state: 'unanswered' },
    { id: 3, index: 2, type: 'multiple', state: 'answered', marked: true },
  ]

  it('keeps every item for the all filter', () => {
    expect(filterItems(items, 'all')).toHaveLength(3)
  })

  it('keeps marked items only', () => {
    expect(filterItems(items, 'marked').map((item) => item.index)).toEqual([2])
  })

  it('treats a missing state as unanswered', () => {
    const withoutState: NavigatorItem[] = [{ id: 9, index: 8, type: 'single' }]
    expect(filterItems(withoutState, 'unanswered')).toHaveLength(1)
  })
})

describe('navigator type grouping', () => {
  it('orders known types canonically and unknown types last', () => {
    const mixed: NavigatorItem[] = [
      { id: 1, index: 0, type: 'essay' },
      { id: 2, index: 1, type: 'custom' },
      { id: 3, index: 2, type: 'judge' },
      { id: 4, index: 3, type: 'single' },
    ]

    const groups = groupItemsByType(mixed, 6)

    expect(groups.map((group) => group.key)).toEqual(['single', 'judge', 'essay', 'custom'])
    expect(groups.map((group) => group.count)).toEqual([1, 1, 1, 1])
  })

  it('keeps every question reachable across groups', () => {
    const mixed: NavigatorItem[] = [
      ...makeItems(1200, 'single'),
      ...makeItems(30, 'multiple').map((item) => ({ ...item, id: `m${item.id}`, index: item.index + 1200 })),
    ]

    const groups = groupItemsByType(mixed, 6)
    const total = groups.reduce((sum, group) => sum + group.count, 0)

    expect(total).toBe(1230)
  })
})

describe('navigator virtual window', () => {
  const rows = buildNavigatorRows(makeItems(10000), { columns: columnCountFor(375) })

  it('bounds the mounted DOM cells for a 10000-question navigator', () => {
    const window = virtualWindow(rows.length, 0, 360)
    const mounted = mountedCellCount(window, rows)

    expect(mounted).toBeGreaterThan(0)
    expect(mounted).toBeLessThanOrEqual(window.visibleCount * columnCountFor(375))
    expect(mounted).toBeLessThan(120)
  })

  it('stays bounded when scrolled to the last question', () => {
    const window = virtualWindow(rows.length, ROW_HEIGHT * (rows.length - 1), 360)
    const mounted = mountedCellCount(window, rows)

    expect(window.startRow).toBeGreaterThan(0)
    expect(mounted).toBeLessThan(120)
  })

  it('reports a scrollable height covering every row', () => {
    const window = virtualWindow(rows.length, 0, 360)

    expect(window.totalHeight).toBe(rows.length * ROW_HEIGHT)
    expect(window.offsetY).toBe(0)
  })

  it('keeps the type group headers in the virtual row list', () => {
    expect(rows.filter((row) => row.kind === 'header')).toHaveLength(1)
  })

  it('groups four question types without collapsing the row list', () => {
    const mixed = [
      ...makeItems(900, 'single'),
      ...makeItems(900, 'multiple').map((item) => ({ ...item, index: item.index + 900 })),
      ...makeItems(900, 'judge').map((item) => ({ ...item, index: item.index + 1800 })),
      ...makeItems(900, 'fill').map((item) => ({ ...item, index: item.index + 2700 })),
    ]

    const mixedRows = buildNavigatorRows(mixed, { columns: 6 })

    expect(mixedRows.filter((row) => row.kind === 'header')).toHaveLength(4)
    expect(virtualWindow(mixedRows.length, 0, 360).visibleCount).toBeLessThan(mixedRows.length)
  })
})

describe('navigator scroll target', () => {
  const rows = buildNavigatorRows(makeItems(10000), { columns: 6 })

  it('finds the row that holds a deep question index', () => {
    const row = rowIndexOfIndex(rows, 9999)

    expect(row).toBeGreaterThan(1000)
    expect(rows[row]).toMatchObject({ kind: 'items' })
  })

  it('returns -1 for a filtered-out question', () => {
    expect(rowIndexOfIndex(rows, -1)).toBe(-1)
  })

  it('does not scroll when the row is already visible', () => {
    expect(scrollTopForRow(2, 0, 360)).toBeNull()
  })

  it('scrolls up when the row sits above the viewport', () => {
    expect(scrollTopForRow(2, 500, 360)).toBe(2 * ROW_HEIGHT)
  })

  it('scrolls down just enough to reveal the row', () => {
    expect(scrollTopForRow(20, 0, 360)).toBe(21 * ROW_HEIGHT - 360)
  })
})

describe('navigator type badges', () => {
  it('hides the badge once the number needs four digits', () => {
    expect(showsTypeBadge(998, true)).toBe(true)
    expect(showsTypeBadge(999, true)).toBe(false)
    expect(showsTypeBadge(9999, true)).toBe(false)
  })

  it('respects the caller disabling badges entirely', () => {
    expect(showsTypeBadge(0, false)).toBe(false)
  })
})
