/**
 * 复制文本，兼容内网 HTTP（非安全上下文）。
 *
 * `navigator.clipboard` 只在安全上下文（HTTPS 或 localhost）存在；内网常见
 * `http://<局域网IP>:4074` 下它是 undefined，直接调用会抛异常并让「复制」永远失败。
 * 这里依次降级：Clipboard API → 隐藏 textarea + `document.execCommand('copy')`。
 * 全部失败返回 false，调用方应提示并自动全选明文。
 */
export async function copyText(text: string): Promise<boolean> {
  if (typeof navigator !== 'undefined' && window.isSecureContext && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      // 权限被拒或浏览器策略拦截：继续走降级路径。
    }
  }
  return legacyCopy(text)
}

function legacyCopy(text: string): boolean {
  if (typeof document === 'undefined') return false
  const textarea = document.createElement('textarea')
  textarea.value = text
  textarea.setAttribute('readonly', '')
  textarea.style.position = 'fixed'
  textarea.style.top = '-9999px'
  textarea.style.opacity = '0'
  document.body.appendChild(textarea)
  try {
    textarea.focus()
    textarea.select()
    textarea.setSelectionRange(0, textarea.value.length)
    return document.execCommand('copy')
  } catch {
    return false
  } finally {
    document.body.removeChild(textarea)
  }
}
