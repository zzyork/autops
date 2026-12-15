<script setup lang="ts">
import { computed, nextTick, shallowRef, useId, useTemplateRef } from 'vue'
import { ElDialog, ElInput, ElTooltip } from 'element-plus'
import ChatMessageActionButton from '@/components/ChatMessageActionButton.vue'
import { timeLabel } from '@/components/timeDisplay'
import type { ArchivedSession } from '@/types/ai'

const props = defineProps<{
  sessions: ArchivedSession[]
  busy: boolean
  restore: (id: string) => Promise<boolean>
  remove: (session: ArchivedSession) => Promise<void>
}>()
const open = defineModel<boolean>({ required: true })
const emit = defineEmits<{ view: [id: string]; restored: [id: string]; dismiss: [] }>()
const searchId = useId()
const dialog = useTemplateRef('dialog')
const search = useTemplateRef('search')
const query = shallowRef('')
const matches = computed(() => {
  const term = query.value.trim().toLowerCase()
  return props.sessions.filter((item) => item.title.toLowerCase().includes(term))
})
let destination: { id: string; restored: boolean } | null = null

async function choose(id: string, restore: boolean): Promise<void> {
  if (props.busy) return
  if (restore && !await props.restore(id)) {
    search.value?.focus()
    return
  }
  destination = { id, restored: restore }
  // 关闭过渡期间保持打开标记，避免原会话的待确认计划抢先弹出。
  dialog.value?.handleClose()
}

async function removeEntry(session: ArchivedSession): Promise<void> {
  await props.remove(session)
  await nextTick()
  search.value?.focus()
}

function closed(): void {
  query.value = ''
  if (!destination) return emit('dismiss')
  const { id, restored } = destination
  destination = null
  if (restored) emit('restored', id)
  else emit('view', id)
}
</script>

<template>
  <ElDialog ref="dialog" v-model="open" title="已归档会话" align-center append-to-body destroy-on-close
    :close-on-click-modal="!busy" :close-on-press-escape="!busy" :show-close="!busy"
    @opened="search?.focus()" @closed="closed">
    <div class="ui-form">
      <div class="field">
        <label :for="searchId">搜索会话名称</label>
        <ElInput :id="searchId" ref="search" v-model="query" type="search" name="search" autocomplete="off" />
      </div>
    </div>
    <div class="ai-archive-results" :aria-busy="busy">
      <p v-if="!matches.length" class="ui-text-muted" role="status">{{ query.trim() ? '没有匹配的会话' : '暂无已归档会话' }}</p>
      <div v-for="session in matches" :key="session.id" class="ai-archive-entry" role="group" :aria-label="session.title">
        <ElTooltip :content="session.title" placement="top" popper-class="ai-session-tooltip"
          :trigger="['hover', 'focus']" :trigger-keys="[]" :show-after="500" :enterable="false" :persistent="false">
          <button type="button" class="ai-session-select" :disabled="busy" @click="choose(session.id, false)">{{ session.title }}</button>
        </ElTooltip>
        <time class="ui-text-muted" :datetime="session.archived_at" title="归档时间">{{ timeLabel(session.archived_at) }}</time>
        <ChatMessageActionButton label="取消归档" :disabled="busy" @click="choose(session.id, true)">
          <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 10h10a6 6 0 0 1 0 12M10 4l-6 6 6 6" /></svg>
        </ChatMessageActionButton>
        <ChatMessageActionButton label="删除" :disabled="busy" @click="removeEntry(session)">
          <svg class="ai-message-action-icon ai-session-danger" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h18M6 6l1 15h10l1-15M9 6V3h6v3M10 10v7m4-7v7" /></svg>
        </ChatMessageActionButton>
      </div>
    </div>
  </ElDialog>
</template>
