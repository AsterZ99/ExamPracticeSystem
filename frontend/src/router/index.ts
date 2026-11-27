import { createRouter, createWebHistory } from 'vue-router'

declare module 'vue-router' {
  interface RouteMeta {
    requiresAuth?: boolean
    requiresAdmin?: boolean
    title?: string
  }
}
import { useUserStore } from '../store/user'

const router = createRouter({
  history: createWebHistory(),
  // 路由切换必须重置滚动位置：否则从长页面切到短页面时会停在下方空白区，
  // 表现为「点击后白屏、刷新才可见」（vue-router 默认不改变滚动位置）。
  // 浏览器前进/后退则恢复原位置。
  scrollBehavior(_to, _from, savedPosition) {
    return savedPosition ?? { top: 0 }
  },
  routes: [
    { path: '/login', name: 'Login', component: () => import('../pages/Login.vue'), meta: { title: '登录' } },
    { path: '/', name: 'Home', component: () => import('../pages/Home.vue'), meta: { requiresAuth: true, title: '首页' } },
    { path: '/practice', name: 'PracticeConfig', component: () => import('../pages/PracticeConfig.vue'), meta: { requiresAuth: true, title: '练习模式' } },
    { path: '/practice/session', name: 'PracticeSession', component: () => import('../pages/PracticeSession.vue'), meta: { requiresAuth: true, title: '练习中' } },
    { path: '/exams', name: 'Exams', component: () => import('../pages/ExamList.vue'), meta: { requiresAuth: true, title: '考试模式' } },
    { path: '/browse', name: 'BrowseConfig', component: () => import('../pages/BrowseConfig.vue'), meta: { requiresAuth: true, title: '背题模式' } },
    { path: '/browse/session', name: 'BrowseSession', component: () => import('../pages/BrowseSession.vue'), meta: { requiresAuth: true, title: '背题中' } },
    { path: '/exams/:id', name: 'ExamDetail', component: () => import('../pages/ExamDetail.vue'), meta: { requiresAuth: true, title: '答题' } },
    { path: '/exams/:id/rankings', name: 'ExamRankings', component: () => import('../pages/Rankings.vue'), meta: { requiresAuth: true, title: '排行榜' } },
    { path: '/attempts/:id', name: 'AttemptDetail', component: () => import('../pages/AttemptDetail.vue'), meta: { requiresAuth: true, title: '答题详情' } },
    { path: '/dashboard', name: 'Dashboard', component: () => import('../pages/Dashboard.vue'), meta: { requiresAuth: true, title: '个人看板' } },
    { path: '/wrongs', name: 'Wrongs', component: () => import('../pages/Wrongs.vue'), meta: { requiresAuth: true, title: '错题本' } },
    { path: '/rankings', name: 'Rankings', component: () => import('../pages/Rankings.vue'), meta: { requiresAuth: true, title: '排行榜' } },
    {
      path: '/admin',
      name: 'AdminBanks',
      component: () => import('../pages/admin/BankList.vue'),
      meta: { requiresAuth: true, requiresAdmin: true, title: '题库管理' },
    },
    {
      path: '/admin/banks/:bankId/questions',
      name: 'AdminQuestions',
      component: () => import('../pages/admin/Questions.vue'),
      meta: { requiresAuth: true, requiresAdmin: true, title: '题目管理' },
    },
    {
      path: '/admin/users',
      name: 'AdminUsers',
      component: () => import('../pages/admin/UserManagement.vue'),
      meta: { requiresAuth: true, requiresAdmin: true, title: '用户管理' },
    },
    {
      path: '/admin/dashboard',
      name: 'AdminDashboard',
      component: () => import('../pages/admin/AdminDashboard.vue'),
      meta: { requiresAuth: true, requiresAdmin: true, title: '数据看板' },
    },
    {
      path: '/admin/health',
      name: 'AdminHealth',
      component: () => import('../pages/admin/AdminHealth.vue'),
      meta: { requiresAuth: true, requiresAdmin: true, title: '系统健康' },
    },
    {
      path: '/admin/database',
      name: 'AdminDatabase',
      component: () => import('../pages/admin/AdminDatabase.vue'),
      meta: { requiresAuth: true, requiresAdmin: true, title: '数据库维护' },
    },
    {
      path: '/admin/supplements',
      name: 'AdminSupplements',
      component: () => import('../pages/admin/AdminSupplements.vue'),
      meta: { requiresAuth: true, requiresAdmin: true, title: '知识审批' },
    },
    {
      path: '/admin/announcements',
      name: 'AdminAnnouncements',
      component: () => import('../pages/admin/AdminAnnouncements.vue'),
      meta: { requiresAuth: true, requiresAdmin: true, title: '系统公告' },
    },
    {
      path: '/admin/source-library',
      name: 'AdminSourceLibrary',
      component: () => import('../pages/admin/AdminSourceLibrary.vue'),
      meta: { requiresAuth: true, requiresAdmin: true, title: 'AI 资料库' },
    },
    {
      path: '/admin/mcp-access',
      name: 'AdminMcpAccess',
      component: () => import('../pages/admin/AdminMcpAccess.vue'),
      meta: { requiresAuth: true, requiresAdmin: true, title: 'MCP 访问' },
    },
    {
      path: '/admin/ai-review',
      name: 'AdminAiReview',
      component: () => import('../pages/admin/AdminAiReview.vue'),
      meta: { requiresAuth: true, requiresAdmin: true, title: 'AI 审核候选' },
    },
    { path: '/analysis', name: 'Analysis', component: () => import('../pages/admin/Analysis.vue'), meta: { requiresAuth: true, title: '学情分析' } },
    { path: '/changelog', name: 'Changelog', component: () => import('../pages/Changelog.vue'), meta: { requiresAuth: true, title: '更新日志' } },
    { path: '/feedback', name: 'Feedback', component: () => import('../pages/Feedback.vue'), meta: { requiresAuth: true, title: '需求与反馈' } },
    { path: '/admin/feedback', name: 'AdminFeedback', component: () => import('../pages/Feedback.vue'), meta: { requiresAuth: true, requiresAdmin: true, title: '反馈处理' } },
  ],
})

router.beforeEach(async (to) => {
  const store = useUserStore()
  if (to.meta.requiresAuth && !store.token) {
    return '/login'
  }
  // All authenticated pages may depend on user.id/role (dashboard, wrongs,
  // and admin pages alike), so hydrate the store before mounting the page.
  if (to.meta.requiresAuth && !store.user) {
    await store.fetchMe()
  }
  if (to.meta.requiresAuth && store.user?.must_change_password && to.path !== '/') {
    return '/'
  }
  if (to.meta.requiresAdmin && store.user?.role !== 'admin') {
    return '/'
  }
})

router.afterEach((to) => {
  const title = to.meta.title
  document.title = title ? `考试练习系统 - ${title}` : '考试练习系统'
})

export default router
