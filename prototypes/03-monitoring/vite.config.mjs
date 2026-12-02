import { fileURLToPath } from 'node:url'
import vue from '../../frontend/node_modules/@vitejs/plugin-vue/dist/index.mjs'

export default {
  root: fileURLToPath(new URL('.', import.meta.url)),
  plugins: [vue()],
  resolve: { alias: {
    vue: fileURLToPath(new URL('../../frontend/node_modules/vue/dist/vue.esm-bundler.js', import.meta.url)),
    'element-plus': fileURLToPath(new URL('../../frontend/node_modules/element-plus', import.meta.url)),
  } },
  server: { host: '127.0.0.1', port: 5183, strictPort: true },
  build: { outDir: 'dist' },
}
