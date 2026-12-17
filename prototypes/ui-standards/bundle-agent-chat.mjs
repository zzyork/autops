import { readFile, writeFile } from 'node:fs/promises'
import { rolldown } from '../../frontend/node_modules/rolldown/dist/index.mjs'

// 只合并对话原型，其他原型继续使用 Vite 的共享资源。
const page = 'dist/agent-chat.html'
const html = await readFile(page, 'utf8')
const entry = html.match(/<script type="module"[^>]* src="([^"]+)"[^>]*><\/script>/)
const styles = [...html.matchAll(/<link rel="stylesheet"[^>]* href="([^"]+)"[^>]*>/g)]
if (!entry || !styles.length) throw new Error('对话原型缺少脚本或样式入口')

const bundle = await rolldown({ input: 'dist/' + entry[1] })
try {
  const { output } = await bundle.generate({ format: 'iife', codeSplitting: false, minify: true })
  if (output.length !== 1 || output[0].type !== 'chunk' || output[0].imports.length) {
    throw new Error('对话原型仍有外部脚本依赖')
  }
  let result = html.replace(entry[0], '').replace(/<link rel="modulepreload"[^>]*>/g, '')
  for (const [tag, path] of styles) {
    const css = await readFile('dist/' + path, 'utf8')
    result = result.replace(tag, () => '<style>' + css + '</style>')
  }
  const script = output[0].code.replace(/<\/script/gi, '<\\/script')
  result = result.replace('</body>', () => '<script>' + script + '</script></body>')
  await writeFile(page, result)
} finally {
  await bundle.close()
}
