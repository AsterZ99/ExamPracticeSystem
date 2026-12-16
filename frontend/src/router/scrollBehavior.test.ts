/**
 * 路由滚动行为：切换路由必须回到顶部，前进/后退恢复原位置。
 *
 * 缺陷背景：`router/index.ts` 原先没有配置 `scrollBehavior`，vue-router 默认
 * 不改变滚动位置——从长页面切到短页面时会停在下方空白区，用户看到的就是
 * 「点击后白屏、刷新才可见」。
 */

import { describe, expect, it } from 'vitest'

import router from './index'

/** 取滚动行为函数（vue-router 的类型签名较窄，这里放宽以便直接断言返回值语义）。 */
function scrollBehavior() {
  const behavior = router.options.scrollBehavior as unknown as
    | ((to: unknown, from: unknown, saved: { left: number; top: number } | null) => unknown)
    | undefined
  expect(behavior).toBeTypeOf('function')
  return behavior as (to: unknown, from: unknown, saved: { left: number; top: number } | null) => unknown
}

describe('路由滚动行为', () => {
  it('普通导航回到顶部', () => {
    expect(scrollBehavior()({}, {}, null)).toEqual({ top: 0 })
  })

  it('前进/后退恢复保存的位置', () => {
    const saved = { left: 0, top: 320 }
    expect(scrollBehavior()({}, {}, saved)).toEqual(saved)
  })
})
