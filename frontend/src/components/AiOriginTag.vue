<template>
  <!-- 解析来源标记：只有 AI 生成时才显示，人工填写/历史数据不占位。 -->
  <el-tag
    v-if="origin === 'ai'"
    size="small"
    type="warning"
    effect="plain"
    class="ai-origin-tag"
    title="该解析由 AI 生成并经人工审批写入"
  >
    [AI生成]
  </el-tag>
</template>

<script setup lang="ts">
defineProps<{ origin?: string | null }>()
</script>

<style scoped>
.ai-origin-tag {
  margin-left: 6px;
  vertical-align: middle;
}
</style>
