import { createRouter, createWebHistory } from 'vue-router'
import { useUserStore } from '../store/user'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: 'Login', component: () => import('../pages/Login.vue') },
    { path: '/', name: 'Home', component: () => import('../pages/Home.vue'), meta: { requiresAuth: true } },
    { path: '/practice', name: 'PracticeConfig', component: () => import('../pages/PracticeConfig.vue'), meta: { requiresAuth: true } },
    { path: '/practice/session', name: 'PracticeSession', component: () => import('../pages/PracticeSession.vue'), meta: { requiresAuth: true } },
    { path: '/exams', name: 'Exams', component: () => import('../pages/ExamList.vue'), meta: { requiresAuth: true } },
    { path: '/exams/:id', name: 'ExamDetail', component: () => import('../pages/ExamDetail.vue'), meta: { requiresAuth: true } },
    { path: '/exams/:id/rankings', name: 'ExamRankings', component: () => import('../pages/Rankings.vue'), meta: { requiresAuth: true } },
    { path: '/dashboard', name: 'Dashboard', component: () => import('../pages/Dashboard.vue'), meta: { requiresAuth: true } },
    { path: '/wrongs', name: 'Wrongs', component: () => import('../pages/Wrongs.vue'), meta: { requiresAuth: true } },
    { path: '/rankings', name: 'Rankings', component: () => import('../pages/Rankings.vue'), meta: { requiresAuth: true } },
    {
      path: '/admin',
      name: 'AdminBanks',
      component: () => import('../pages/admin/BankList.vue'),
      meta: { requiresAuth: true, requiresAdmin: true },
    },
    {
      path: '/admin/banks/:bankId/questions',
      name: 'AdminQuestions',
      component: () => import('../pages/admin/Questions.vue'),
      meta: { requiresAuth: true, requiresAdmin: true },
    },
    {
      path: '/admin/users',
      name: 'AdminUsers',
      component: () => import('../pages/admin/UserManagement.vue'),
      meta: { requiresAuth: true, requiresAdmin: true },
    },
  ],
})

router.beforeEach((to) => {
  const store = useUserStore()
  if (to.meta.requiresAuth && !store.token) {
    return '/login'
  }
  if (to.meta.requiresAdmin && store.user?.role !== 'admin') {
    return '/'
  }
})

export default router
