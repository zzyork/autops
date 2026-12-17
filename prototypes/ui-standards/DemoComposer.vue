<script setup lang="ts">
import { computed, useId } from 'vue'
import { ElButton, ElInput } from 'element-plus'
import FieldError from '@/components/FieldError.vue'

const input = defineModel<string>({ required: true })
const props = defineProps<{
  running?: boolean
  stopping?: boolean
  disabled?: boolean
  away?: boolean
  error?: string
  status?: string
}>()
const emit = defineEmits<{ send: []; stop: []; latest: []; input: [] }>()
const id = useId()
const stopLabel = computed(() => props.stopping ? '正在中止' : '中止当前会话的回复和后台任务')
function keydown(event: KeyboardEvent): void {
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  if (!props.disabled && input.value.trim()) emit('send')
}
</script>

<template>
  <div class="ai-composer">
    <ElButton v-if="away" class="ai-scroll-latest" @click="emit('latest')">
      <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v16m-6-6 6 6 6-6" /></svg>
      回到最新
    </ElButton>
    <ElInput :id="id" v-model="input" type="textarea" :rows="3" :maxlength="8000" show-word-limit
      :aria-invalid="!!error" :aria-describedby="error ? id + '-error' : undefined" :disabled="disabled"
      name="chat_message" autocomplete="off" aria-label="运维消息" placeholder="输入运维问题，Enter 发送"
      @input="emit('input')" @keydown="keydown" />
    <FieldError v-if="error" :id="id + '-error'" :message="error" />
    <div class="ai-composer-actions">
      <span class="ui-text-muted ui-execution-status" role="status">{{ status }}</span>
      <slot />
      <ElButton v-if="running" circle type="danger" class="ai-composer-stop" :aria-label="stopLabel" :title="stopLabel"
        :aria-disabled="stopping" @click="!stopping && emit('stop')">
        <svg class="ai-stop-icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="5" width="14" height="14" rx="1" /></svg>
      </ElButton>
      <ElButton v-if="!running || (!disabled && input.trim())" type="primary" :disabled="disabled || !input.trim()" @click="emit('send')">
        {{ running ? '提交补充' : '发送' }}
      </ElButton>
    </div>
  </div>
</template>
