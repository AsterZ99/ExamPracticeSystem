<template>
  <div class="empty-state" :class="{ 'empty-state--compact': compact }" data-testid="empty-state">
    <div class="empty-state__icon" aria-hidden="true">
      <slot name="icon">
        <el-icon v-if="icon" :size="iconSize">
          <component :is="icon" />
        </el-icon>
      </slot>
    </div>
    <div class="empty-state__title">{{ title }}</div>
    <p v-if="description" class="empty-state__description">{{ description }}</p>
    <div v-if="actionText || $slots.action" class="empty-state__action">
      <slot name="action">
        <el-button type="primary" plain size="small" @click="emit('action')">{{ actionText }}</el-button>
      </slot>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, type Component } from 'vue'

/**
 * 统一空状态组件：图标 + 标题 + 说明 + 可选操作。
 *
 * - 配色全部走 Element Plus CSS 变量（`--el-text-color-*` / `--el-fill-color-*` /
 *   `--el-border-color-*`），因此暗色与护眼主题自动跟随，不写死任何色值。
 * - `icon` 接受图标组件（推荐，如 `@element-plus/icons-vue` 的 `Box`）或字符串；
 *   字符串按全局注册的组件名解析，因此用字符串时需先在应用里全局注册该图标。
 *   也可用 `#icon` 插槽完全自定义。
 */
const props = withDefaults(defineProps<{
  /** 图标：Element Plus 图标组件或图标名字符串；留空则只显示标题/说明。 */
  icon?: Component | string
  /** 标题（必填）。 */
  title: string
  /** 说明文案。 */
  description?: string
  /** 操作按钮文案；设置后显示按钮并触发 `action`。 */
  actionText?: string
  /** 紧凑模式：用于弹窗/侧栏等小空间。 */
  compact?: boolean
}>(), {
  icon: undefined,
  description: '',
  actionText: '',
  compact: false,
})

const emit = defineEmits<{
  /** 点击默认操作按钮时触发。 */
  (e: 'action'): void
}>()

const iconSize = computed(() => (props.compact ? 28 : 40))
</script>

<style scoped>
.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 40px 16px;
  text-align: center;
}

.empty-state--compact {
  padding: 20px 12px;
  gap: 6px;
}

.empty-state__icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 72px;
  height: 72px;
  margin-bottom: 4px;
  border-radius: 50%;
  background: var(--el-fill-color-light);
  color: var(--el-text-color-placeholder);
}

.empty-state--compact .empty-state__icon {
  width: 48px;
  height: 48px;
}

.empty-state__title {
  font-size: 15px;
  font-weight: 600;
  color: var(--el-text-color-primary);
  line-height: 1.5;
}

.empty-state--compact .empty-state__title {
  font-size: 14px;
}

.empty-state__description {
  max-width: 420px;
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: var(--el-text-color-secondary);
}

.empty-state__action {
  margin-top: 8px;
}
</style>
