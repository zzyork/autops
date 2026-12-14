import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
import '../../frontend/src/styles/main.css'
import '../../frontend/src/styles/ui.css'
import '../../frontend/src/styles/ai.css'
import AgentChat from './AgentChat.vue'

createApp(AgentChat).use(ElementPlus, { locale: zhCn }).mount('#app')
