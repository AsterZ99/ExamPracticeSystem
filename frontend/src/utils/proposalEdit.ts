/**
 * Q101：审核页「编辑后接受」的载荷解析。
 *
 * 载荷字段类型与后端 `_AFTER_FIELD_TYPES` 同源：
 * `content/answer/explanation` 是字符串，`options` 是对象，`tags` 是数组。
 * 容器字段必须走 JSON.parse（textarea 里编辑的是 JSON 文本），
 * 字符串字段原样提交 —— 之前只对 `{` 开头做嗅探，
 * `["物理"]` 会被当字符串送出吃 422。
 */

/** 容器（JSON）字段集合 —— 与后端 `_AFTER_FIELD_TYPES` 的 dict/list 字段一致。 */
export const AFTER_CONTAINER_FIELDS: ReadonlySet<string> = new Set(['options', 'tags'])

export type ParseEditedResult =
  | { ok: true; payload: Record<string, unknown> }
  | { ok: false; field: string }

export function parseEditedPayload(
  edited: Record<string, string>,
): ParseEditedResult {
  const payload: Record<string, unknown> = {}
  for (const [field, raw] of Object.entries(edited)) {
    if (AFTER_CONTAINER_FIELDS.has(field)) {
      try {
        payload[field] = JSON.parse(raw)
      } catch {
        return { ok: false, field }
      }
      continue
    }
    payload[field] = raw
  }
  return { ok: true, payload }
}
