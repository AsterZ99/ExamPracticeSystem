const BEIJING_TIME_ZONE = 'Asia/Shanghai'

function parseDate(value: string | Date | null | undefined): Date | null {
  if (!value) return null
  if (value instanceof Date) {
    return Number.isNaN(value.getTime()) ? null : value
  }

  let text = value.trim()
  if (!text) return null

  // PostgreSQL/Pydantic may emit six fractional-second digits, while some
  // browsers only accept up to three in an ISO timestamp. Keep the instant
  // and discard sub-millisecond precision for display.
  text = text.replace(/(\.\d{3})\d+(?=(?:Z|[+-]\d{2}:?\d{2})?$)/i, '$1')

  // Older rows or manually started backends can serialize a naïve timestamp.
  // Treat it as Beijing wall-clock time instead of the browser's local zone.
  if (!/(Z|[+-]\d{2}:?\d{2})$/i.test(text)) {
    if (!text.includes('T')) {
      text = /\d{2}:\d{2}/.test(text) ? text.replace(' ', 'T') : `${text}T00:00:00`
    }
    text = `${text}+08:00`
  }

  const date = new Date(text)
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
