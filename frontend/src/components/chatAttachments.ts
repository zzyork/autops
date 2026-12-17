import { ElMessage } from 'element-plus'
import { computed, shallowReactive, shallowRef, type Ref } from 'vue'

export const attachmentTypes = {
  document: '.txt,.log,.md,.json,.csv,.yaml,.yml,.conf',
  image: '.jpg,.jpeg,.png,.webp',
}

interface DraftAttachment {
  name: string
  size: number
  kind: keyof typeof attachmentTypes
  data: string
}

function readData(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve((reader.result as string).split(',')[1]!)
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })
}

function warn(message: string) {
  ElMessage({ message, type: 'warning', placement: 'top', offset: 16, grouping: true })
}

export function useChatAttachments(session: Ref<string | null>) {
  const drafts = shallowReactive(new Map<string | null, DraftAttachment[]>())
  const attachments = computed(() => drafts.get(session.value) ?? [])
  const reading = shallowRef(false)
  const picker = shallowRef<HTMLInputElement>()
  let owner: string | null
  let kind: keyof typeof attachmentTypes

  function choose(category: keyof typeof attachmentTypes) {
    if (!picker.value || reading.value) return
    owner = session.value
    kind = category
    picker.value.accept = attachmentTypes[category]
    picker.value.click()
  }

  async function addFiles(event: Event) {
    const target = event.target as HTMLInputElement
    const files = Array.from(target.files ?? [])
    target.value = ''
    if (owner !== session.value || !files.length || reading.value) return
    const next = [...attachments.value]
    let total = next.reduce((sum, file) => sum + file.size, 0)
    let textSize = next.filter(file => file.kind === 'document').reduce((sum, file) => sum + file.size, 0)
    reading.value = true
    try {
      for (const file of files) {
        const extension = file.name.slice(file.name.lastIndexOf('.')).toLowerCase()
        if (!attachmentTypes[kind].split(',').includes(extension) || file.name.length > 255 || !file.size) {
          warn('请选择非空的受支持文件，文件名最多 255 个字符。')
          return
        }
        if (file.size > 8 * 1024 * 1024 || (kind === 'document' && file.size > 48 * 1024)) {
          warn('单张图片最多 8 MiB，单个文本文件最多 48 KiB。')
          return
        }
        const data = await readData(file)
        if (next.some(item => item.name === file.name && item.data === data)) continue
        if (next.length >= 6) {
          warn('每条消息最多添加 6 个附件。')
          return
        }
        total += file.size
        if (kind === 'document') textSize += file.size
        if (total > 8 * 1024 * 1024 || textSize > 48 * 1024) {
          warn('附件合计最多 8 MiB，其中文本文件合计最多 48 KiB。')
          return
        }
        if (kind === 'document') {
          const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
          if (!text.trim() || text.includes('\0')) {
            warn('请选择包含有效内容的 UTF-8 文本文件。')
            return
          }
        } else {
          const bitmap = await createImageBitmap(file)
          bitmap.close()
        }
        next.push({ name: file.name, size: file.size, kind, data })
      }
      if (owner === session.value) drafts.set(owner, next)
    } catch {
      warn(kind === 'document' ? '无法读取文件，请选择 UTF-8 文本文件。' : '无法读取图片，请选择有效的 JPG、PNG 或 WebP 图片。')
    } finally {
      reading.value = false
    }
  }

  function removeFile(index: number) {
    const remaining = attachments.value.filter((_, position) => position !== index)
    if (remaining.length) drafts.set(session.value, remaining)
    else drafts.delete(session.value)
  }

  function bindNewSession(id: string) {
    const draft = drafts.get(null)
    if (draft) {
      drafts.set(id, draft)
      drafts.delete(null)
    }
  }

  return { attachments, reading, picker, choose, addFiles, removeFile, bindNewSession,
    clearFiles: (id: string | null) => drafts.delete(id) }
}
