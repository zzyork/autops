<script setup lang="ts">
import { computed, onUnmounted, ref, useSlots, watch } from 'vue'
import { ElTag } from 'element-plus'
import ChatMessageActionButton from '@/components/ChatMessageActionButton.vue'
import ChatMarkdownContent from '@/components/ChatMarkdownContent.vue'
import ChatReasoningPanel from '@/components/ChatReasoningPanel.vue'
import type { ChatMessage } from '@/types/ai'

const props = defineProps<{
  message: Pick<ChatMessage, 'role' | 'content' | 'attachments'> & Partial<Pick<ChatMessage, 'id' | 'status' | 'task_result'>>
  resultConfirmed?: boolean
  accepted?: boolean
  actionsDisabled?: boolean
  readOnly?: boolean
  retryable?: boolean
  editing?: boolean
  responseProgress?: string
  reasoningContent?: string
  reasoningStreaming?: boolean
}>()
const emit = defineEmits<{ edit: []; retry: []; branch: [] }>()
const slots = useSlots()
const messageStatus = computed(() => {
  const { status, task_result: result } = props.message
  if (!status || status === 'completed' || props.accepted || result === 'accepted') return ''
  if (result === 'cancelled') return '已取消'
  if (result === 'interrupted' || status === 'interrupted') return '已中断'
  if (result === 'has_results') return '已取得检查结果，答复未完成'
  if (result === 'failed') return '任务未完成'
  return props.resultConfirmed ? '发送失败' : '发送状态待确认'
})
const editAction = ref<InstanceType<typeof ChatMessageActionButton> | null>(null)
const copyState = ref<'idle' | 'copying' | 'copied' | 'failed' | 'unavailable'>('idle')
const copyFeedback = computed(() => {
  if (copyState.value === 'copied') return '已复制'
  if (copyState.value === 'failed') return '复制失败，请检查浏览器剪贴板权限。'
  if (copyState.value === 'unavailable') return '当前环境不支持剪贴板复制，请使用 HTTPS 或 localhost。'
  return ''
})
let active = true
onUnmounted(() => { active = false })

watch(() => props.editing, (editing, wasEditing) => {
  if (!editing && wasEditing) editAction.value?.focus()
}, { flush: 'post' })

watch(() => props.message.content, () => { copyState.value = 'idle' })

// 条件插槽不是响应式属性，渲染时读取当前是否有下载卡片。
function isDownloadNotice(): boolean {
  if (!slots.downloads || props.message.role !== 'assistant') return false
  const text = props.message.content.trim()
  return text === '巡检报告' || /^本次会话的巡检记录已准备好下载，你可以?在下方下载原始巡检报告。$/.test(text)
}

async function copy(): Promise<void> {
  if (copyState.value === 'copying') return
  if (!navigator.clipboard?.writeText) {
    copyState.value = 'unavailable'
    return
  }
  copyState.value = 'copying'
  const content = props.message.content
  try {
    await navigator.clipboard.writeText(content)
    if (active && props.message.content === content) copyState.value = 'copied'
  } catch {
    if (active && props.message.content === content) copyState.value = 'failed'
  }
}
</script>

<template>
  <div class="ai-message" :class="[`ai-message-${message.role}`, { 'ai-message-editing': editing }]">
    <span class="ai-message-role">
      {{ message.role === 'user' ? '你' : '助手' }}
      <ElTag
        v-if="messageStatus"
        type="info"
        size="small"
        class="ui-execution-status"
        :data-execution-state="message.task_result || message.status === 'interrupted' || resultConfirmed ? 'incomplete' : undefined"
      >
        {{ messageStatus }}
      </ElTag>
    </span>
    <ul v-if="message.attachments?.length" class="ai-sent-files" aria-label="消息附件">
      <li v-for="(file, index) in message.attachments" :key="index">{{ file.name }} · {{ Math.ceil(file.size / 1024).toLocaleString() }} KiB</li>
    </ul>
    <slot v-if="editing" name="editor" />
    <template v-else>
      <ChatReasoningPanel v-if="message.role === 'assistant'"
        :progress="responseProgress" :reasoning="reasoningContent" :streaming="reasoningStreaming" />
      <ChatMarkdownContent v-if="message.role === 'assistant' && message.content && !isDownloadNotice()" class="ai-message-content" :content="message.content" />
      <p v-else-if="message.role === 'user'" class="ai-message-content ai-message-text">{{ message.content }}</p>
      <slot name="downloads" />
    </template>
    <div v-if="message.id && !editing && (!readOnly || !isDownloadNotice())" class="ai-message-actions" role="group" aria-label="消息操作">
      <ChatMessageActionButton v-if="!isDownloadNotice()" label="复制" :disabled="copyState === 'copying'" @click="copy">
        <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M15 6V4a1 1 0 0 0-1-1H4a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h2" /></svg>
      </ChatMessageActionButton>
      <ChatMessageActionButton v-if="!readOnly && message.role === 'user'" ref="editAction" label="编辑" :disabled="actionsDisabled" @click="emit('edit')">
        <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="m15 5 4 4M4 20l5-1L21 7a2.8 2.8 0 0 0-4-4L5 15l-1 5Z" /></svg>
      </ChatMessageActionButton>
      <ChatMessageActionButton v-if="!readOnly && retryable" label="重试" :disabled="actionsDisabled" @click="emit('retry')">
        <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M20 7v5h-5M4 17v-5h5M6.1 6.1A8 8 0 0 1 20 12M4 12a8 8 0 0 0 13.9 5.9" /></svg>
      </ChatMessageActionButton>
      <ChatMessageActionButton v-if="!readOnly" label="分支对话" :disabled="actionsDisabled" @click="emit('branch')">
        <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="6" cy="5" r="2" /><circle cx="6" cy="19" r="2" /><circle cx="18" cy="5" r="2" /><path d="M6 7v10M18 7a6 6 0 0 1-6 6H6" /></svg>
      </ChatMessageActionButton>
    </div>
    <p v-if="copyFeedback && !editing && !isDownloadNotice()" class="ai-message-action-feedback" :class="{ 'ai-message-action-error': copyState !== 'copied' }" role="status">{{ copyFeedback }}</p>
  </div>
</template>
