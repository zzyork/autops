import { fileURLToPath } from 'node:url'
import vue from '../../frontend/node_modules/@vitejs/plugin-vue/dist/index.mjs'

export default {
  root: fileURLToPath(new URL('.', import.meta.url)),
  base: './',
  plugins: [vue()],
  resolve: { alias: {
    '@': fileURLToPath(new URL('../../frontend/src', import.meta.url)),
    vue: fileURLToPath(new URL('../../frontend/node_modules/vue/dist/vue.esm-bundler.js', import.meta.url)),
    'vue-router': fileURLToPath(new URL('../../frontend/node_modules/vue-router/dist/vue-router.mjs', import.meta.url)),
    'element-plus': fileURLToPath(new URL('../../frontend/node_modules/element-plus', import.meta.url)),
  } },
  server: { host: '127.0.0.1', port: 5184, strictPort: true },
  build: { outDir: 'dist', rollupOptions: { input: {
    rules: fileURLToPath(new URL('index.html', import.meta.url)),
    controlCenter: fileURLToPath(new URL('control-center.html', import.meta.url)),
    agentChat: fileURLToPath(new URL('agent-chat.html', import.meta.url)),
  } } },
}
