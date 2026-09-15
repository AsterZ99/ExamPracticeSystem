/**
 * Pure row model for the shared question navigator.
 *
 * The navigator used to compute filtering, type grouping, row chunking and the
 * virtual window inline inside a large SFC, so none of it could be exercised
 * without a browser.  These helpers are extracted unchanged from
 * `components/QuestionNavigator.vue` so the behaviour that matters for large
 * question sets - grouping, the mounted-row cap and the scroll target - is
 * covered by unit tests (`Review4ConstructionPlan.md` §9.1).
 */

export type NavigatorFilter = 'all' | 'unanswered' | 'marked'

export interface NavigatorItem {
  id: number | string
  index: number
  type?: string
  state?: string
  marked?: boolean
}

export type NavigatorRow =
  | { kind: 'header'; key: string; label: string; count: number }
  | { kind: 'items'; key: string; items: NavigatorItem[] }

export const CELL_MIN_WIDTH = 48
export const ROW_HEIGHT = 38
export const OVERSCAN_ROWS = 4

export const TYPE_ORDER = ['single', 'multiple', 'judge', 'fill', 'essay']

export const TYPE_LABELS: Record<string, string> = {
  single: '单选题',
  multiple: '多选题',
  judge: '判断题',
  fill: '填空题',
  essay: '简答题',
}

export const TYPE_SHORT_LABELS: Record<string, string> = {
  single: '单',
  multiple: '多',
  judge: '判',
  fill: '填',
  essay: '简',
}

/** Apply the navigator's answer/mark filter. */
export function filterItems(items: NavigatorItem[], filter: NavigatorFilter): NavigatorItem[] {
  if (filter === 'marked') return items.filter((item) => item.marked === true)
  if (filter === 'unanswered') return items.filter((item) => item.state === 'unanswered' || !item.state)
  return items
}

/** How many cells fit on one navigator row at the given viewport width. */
export function columnCountFor(viewportWidth: number): number {
  const usable = Math.max(viewportWidth - 16, CELL_MIN_WIDTH)
  return Math.max(1, Math.floor((usable + 4) / (CELL_MIN_WIDTH + 4)))
}

/** Chunk a flat item list into viewport-width rows. */
export function chunkRows(items: NavigatorItem[], columns: number): NavigatorItem[][] {
  const width = Math.max(1, columns)
  const rows: NavigatorItem[][] = []
  for (let index = 0; index < items.length; index += width) {
    rows.push(items.slice(index, index + width))
  }
  return rows
}

export interface NavigatorGroup {
  key: string
  label: string
  count: number
  rows: NavigatorItem[][]
}

/**
 * Group items by question type, keeping the canonical type order first and any
 * unknown types afterwards in first-seen order.
 */
export function groupItemsByType(items: NavigatorItem[], columns: number, groupByType = true): NavigatorGroup[] {
  if (!groupByType) {
    return [{ key: 'all', label: '', count: items.length, rows: chunkRows(items, columns) }]
  }
  const grouped = new Map<string, NavigatorItem[]>()
  for (const item of items) {
    const key = item.type || 'other'
    const bucket = grouped.get(key)
    if (bucket) bucket.push(item)
    else grouped.set(key, [item])
  }
  const orderedKeys = [...TYPE_ORDER, ...[...grouped.keys()].filter((key) => !TYPE_ORDER.includes(key))]
  return orderedKeys
    .filter((key) => grouped.has(key))
    .map((key) => {
      const groupItems = grouped.get(key) ?? []
      return {
        key,
        label: TYPE_LABELS[key] ?? key,
        count: groupItems.length,
        rows: chunkRows(groupItems, columns),
      }
    })
}

/** Flatten groups into the single row list the virtual window scrolls over. */
export function buildNavigatorRows(
  items: NavigatorItem[],
  options: { columns: number; groupByType?: boolean },
): NavigatorRow[] {
  const groupByType = options.groupByType ?? true
  if (!groupByType) {
    return chunkRows(items, options.columns).map((rowItems, index) => ({
      kind: 'items' as const,
      key: `all-${index}`,
      items: rowItems,
    }))
  }
  const rows: NavigatorRow[] = []
  for (const group of groupItemsByType(items, options.columns, true)) {
    if (group.label) {
      rows.push({ kind: 'header', key: `${group.key}-header`, label: group.label, count: group.count })
    }
    group.rows.forEach((rowItems, index) => {
      rows.push({ kind: 'items', key: `${group.key}-${index}`, items: rowItems })
    })
  }
  return rows
}

export interface VirtualWindow {
  startRow: number
  visibleCount: number
  offsetY: number
  totalHeight: number
}

/**
 * Compute the mounted slice of rows.  The DOM cell count stays bounded by the
 * viewport height no matter how many question rows exist, which is what keeps
 * a 10000-question navigator responsive.
 */
export function virtualWindow(
  rowCount: number,
  scrollTop: number,
  viewportHeight: number,
): VirtualWindow {
  const startRow = Math.max(0, Math.floor(scrollTop / ROW_HEIGHT) - OVERSCAN_ROWS)
  const visibleCount = Math.ceil(Math.max(viewportHeight, ROW_HEIGHT) / ROW_HEIGHT) + OVERSCAN_ROWS * 2
  return {
    startRow,
    visibleCount,
    offsetY: startRow * ROW_HEIGHT,
    totalHeight: rowCount * ROW_HEIGHT,
  }
}

/** Index of the row containing `index`, or -1 when it is filtered out. */
export function rowIndexOfIndex(rows: NavigatorRow[], index: number): number {
  return rows.findIndex(
    (candidate) => candidate.kind === 'items' && candidate.items.some((item) => item.index === index),
  )
}

/** Scroll position that brings a row fully into view (null = already visible). */
export function scrollTopForRow(
  rowIndex: number,
  scrollTop: number,
  clientHeight: number,
): number | null {
  if (rowIndex < 0) return null
  const top = rowIndex * ROW_HEIGHT
  const bottom = top + ROW_HEIGHT
  if (top < scrollTop) return top
  if (bottom > scrollTop + clientHeight) return bottom - clientHeight
  return null
}

/** Total cell count a virtualised navigator is allowed to mount. */
export function mountedCellCount(window: VirtualWindow, rows: NavigatorRow[]): number {
  return rows
    .slice(window.startRow, window.startRow + window.visibleCount)
    .reduce((total, row) => total + (row.kind === 'items' ? row.items.length : 0), 0)
}

/**
 * Whether a cell shows its type badge.  From question 1000 on the four- or
 * five-digit number needs the full cell width, so the badge is dropped instead
 * of squeezing the number or colliding with the marked corner.
 */
export function showsTypeBadge(cellIndex: number, showTypeBadge: boolean): boolean {
  return showTypeBadge && cellIndex + 1 < 1000
}
