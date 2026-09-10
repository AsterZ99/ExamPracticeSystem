const BEIJING_TIME_ZONE = 'Asia/Shanghai'

function parseDate(value: string | Date | null | undefined): Date | null {
  if (!value) return null
  const date = value instanceof Date ? value : new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

function beijingParts(value: string | Date | null | undefined): Record<string, string> | null {
  const date = parseDate(value)
  if (!date) return null
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: BEIJING_TIME_ZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(date)
  return Object.fromEntries(parts.filter((part) => part.type !== 'literal').map((part) => [part.type, part.value]))
}

/** Format an API timestamp as YYYY-MM-DD HH:mm:ss in Beijing time. */
export function formatBeijingDateTime(value: string | Date | null | undefined): string {
  if (!value) return '-'
  const parts = beijingParts(value)
  if (!parts) return typeof value === 'string' ? value : '-'
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}:${parts.second}`
}

/** Format an API timestamp as MM-DD HH:mm in Beijing time for compact feeds. */
export function formatBeijingShortTime(value: string | Date | null | undefined): string {
  if (!value) return '-'
  const parts = beijingParts(value)
  if (!parts) return typeof value === 'string' ? value : '-'
  return `${parts.month}-${parts.day} ${parts.hour}:${parts.minute}`
}
