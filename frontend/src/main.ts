import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus, { ElMessage } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
// 设计 token 层：必须在 element-plus/dist/index.css 之后（覆盖 EP 默认值），
// 也必须在 App.vue 之后，才能盖过 App.vue <style> 里 @import 的 dark/css-vars。
import App from './App.vue'
import './styles/tokens.css'
import router from './router'

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(ElementPlus, { locale: zhCn })

// 单个页面的渲染错误不应让整个应用失去响应：曾出现「配置页滑块抛错后，再点任何导航
// 都是白屏，只有刷新才恢复」。这里统一记录并提示，让应用仍可继续导航。
app.config.errorHandler = (err, _instance, info) => {
  console.error('[渲染错误]', info, err)
  ElMessage.error('页面渲染出错，请刷新重试')
}

app.mount('#app')
