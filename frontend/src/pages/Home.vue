<template>
  <div>
    <h1>考试练习系统</h1>
    <el-row :gutter="20">
      <el-col :span="6" v-for="item in menu" :key="item.path">
        <el-card :body-style="{ padding: '20px', textAlign: 'center' }" @click="$router.push(item.path)" style="cursor:pointer">
          <h3>{{ item.label }}</h3>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
const menu = [
  { path: '/exams', label: '组卷练习' },
  { path: '/practice', label: '自由练习' },
  { path: '/dashboard', label: '个人看板' },
  { path: '/wrongs', label: '错题本' },
  { path: '/rankings', label: '排行榜' },
]
</script>
