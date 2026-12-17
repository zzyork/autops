import { createApp } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
import App from '../../frontend/src/App.vue'
import '../../frontend/src/styles/main.css'
import '../../frontend/src/styles/ui.css'
import '../../frontend/src/styles/ai.css'
import AgentChat from './AgentChat.vue'

// Only the prototype route is mounted. Other console links stay inside the demo.
const router = createRouter({
  history: createMemoryHistory(),
  routes: [
    { path: '/ai/chat', name: 'ai-chat', meta: { title: 'AI 对话' }, component: AgentChat },
    { path: '/:pathMatch(.*)*', redirect: '/ai/chat' },
  ],
})
const app = createApp(App).use(ElementPlus, { locale: zhCn }).use(router)
router.isReady().then(() => app.mount('#app'))
