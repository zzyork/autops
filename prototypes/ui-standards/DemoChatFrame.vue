<script setup lang="ts">
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { ElButton, ElMessageBox } from 'element-plus'
import DemoComposer from './DemoComposer.vue'
import ChatSessionList from '@/components/ChatSessionList.vue'
import ChatArchiveDialog from '@/components/ChatArchiveDialog.vue'
import ChatMessageItem from '@/components/ChatMessageItem.vue'
import type { ArchivedSession, SessionSummary, SessionUpdate } from '@/types/ai'

export type Layout = 'inline' | 'side' | 'top'
const props = defineProps<{ title: string; active: boolean; layout: Layout }>()
const emit = defineEmits<{ navigate: [session: 'current' | 'history'] }>()
const list = useTemplateRef('list')
const archiveOpen = shallowRef(false)
const date = '2026-12-16T08:00:00Z'
function session(id: string, title: string): SessionSummary {
  return { id, title, connection_id: 1, created_at: date, updated_at: date, pinned_at: null, archived_at: null }
}
const rows = ref([session('current', props.title), session('history', '上周的主机负载分析')])
const selected = shallowRef('current')
const current = computed(() => rows.value.find(row => row.id === selected.value))
const ordinary = computed(() => rows.value.filter(row => !row.archived_at).sort((a, b) => Number(!!b.pinned_at) - Number(!!a.pinned_at)))
const archived = computed(() => rows.value.filter((row): row is ArchivedSession => !!row.archived_at))
const draft = shallowRef('')
const notes = ref<Record<string, string[]>>({ history: ['上周的负载升高是什么原因？'] })
function select(id: string): void {
  if (id === selected.value) return
  selected.value = id
  draft.value = ''
  emit('navigate', id === 'current' ? 'current' : 'history')
}
async function change(id: string, update: SessionUpdate): Promise<boolean> {
  const row = rows.value.find(item => item.id === id)
  if (!row || (id === 'current' && props.active)) return false
  if (update.title !== undefined) row.title = update.title
  if (update.pinned !== undefined) row.pinned_at = update.pinned ? date : null
  if (update.archived !== undefined) {
    row.archived_at = update.archived ? date : null
    row.pinned_at = null
    if (update.archived && selected.value === id) select('')
  }
  return true
}
async function remove(row: SessionSummary): Promise<void> {
  if (row.id === 'current' && props.active) return
  const action = await ElMessageBox.confirm('确定删除此示例会话？', '删除会话', {
    confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning',
  }).catch(reason => {
    if (reason === 'cancel' || reason === 'close') return reason
    throw reason
  })
  if (action !== 'confirm') return
  rows.value = rows.value.filter(item => item.id !== row.id)
  if (selected.value === row.id) select('')
}
let serial = 0
function send(): void {
  const text = draft.value.trim()
  if (!text) return
  if (!selected.value) {
    selected.value = 'local-' + ++serial
    rows.value.unshift(session(selected.value, text.slice(0, 24)))
    notes.value[selected.value] = []
  }
  notes.value[selected.value].push(text)
  draft.value = ''
}
</script>

<template>
  <div class="ai-workspace" :class="'layout-' + layout">
    <ChatSessionList ref="list" :sessions="ordinary" :selected-id="selected || null" :loading="false" :failed="false"
      :busy="false" :is-generating="id => id === 'current' && active" archive-block="" :delete-blocked="false"
      :change="change" :remove="remove" @select="select" @create="select('')" @archive="archiveOpen = true" />
    <ChatArchiveDialog v-model="archiveOpen" :sessions="archived" :busy="false" :restore="id => change(id, { archived: false })"
      :remove="remove" @view="select" @restored="list?.focusSession($event)" @dismiss="list?.focusArchive()" />
    <aside v-if="selected === 'current'" id="demo-task" aria-label="当前任务" />
    <section class="ai-chat" aria-label="对话内容">
      <div class="ai-pane-heading">
        <h1>{{ current?.title ?? '新对话' }}</h1>
        <template v-if="current?.archived_at">
          <span class="ui-text-muted">已归档 · 只读</span>
          <ElButton type="primary" @click="change(selected, { archived: false })">取消归档</ElButton>
        </template>
      </div>
      <slot v-if="selected === 'current'" :archived="!!current?.archived_at" />
      <template v-else>
        <div class="ai-conversation" role="log" aria-label="对话消息" tabindex="0">
          <div class="ai-conversation-content">
            <p v-if="!selected" class="ai-placeholder">开始对话</p>
            <template v-for="(message, index) in notes[selected]" :key="index">
              <ChatMessageItem :message="{ id: 'user-' + index, role: 'user', content: message }" actions-disabled />
              <ChatMessageItem :message="{ id: 'answer-' + index, role: 'assistant', content: selected === 'history' && index === 0
                ? '上周五的负载高峰与批处理时间重叠，现有记录尚不能确认两者的因果关系。'
                : '已记录示例消息。请在顶部原型菜单选择要演示的调查场景。' }" actions-disabled retryable />
            </template>
          </div>
        </div>
        <DemoComposer v-if="!current?.archived_at" v-model="draft" @send="send" />
      </template>
    </section>
  </div>
</template>

<style scoped>
#demo-task { display: none; }
.layout-side:has(#demo-task:not(:empty)) {
  grid-template-columns: 220px minmax(0, 1fr) clamp(280px, 23vw, 360px);
}
.layout-side:has(#demo-task:not(:empty)) .ai-chat { grid-area: 1 / 2; }
.layout-side:not(:has(#demo-task:not(:empty))) { grid-template-columns: minmax(0, 1fr) 260px; }
.layout-side:not(:has(#demo-task:not(:empty))) .ai-chat { grid-area: 1 / 1; }
.layout-side #demo-task:not(:empty) {
  display: grid;
  grid-area: 1 / 3;
  align-content: start;
  gap: var(--ui-space-4);
  overflow: auto;
  padding: var(--ui-panel-padding);
  border: 1px solid var(--ui-border);
  border-radius: var(--ui-panel-radius);
  background: var(--ui-surface);
}
.layout-top {
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows: auto minmax(0, 1fr);
}
.layout-top:has(#demo-task:not(:empty)) { grid-template-rows: auto auto minmax(0, 1fr); }
.layout-top :deep(.ai-sessions) { flex-direction: row; align-items: center; gap: var(--ui-space-4); }
.layout-top :deep(.ai-sessions .ai-pane-heading) { margin: 0; padding: 0; min-height: var(--ui-control-height); gap: var(--ui-space-4); }
.layout-top :deep(.ai-session-scroll) { min-width: 0; overflow-x: auto; }
.layout-top :deep(.ai-session-scroll > div) { display: flex; gap: var(--ui-space-2); }
.layout-top :deep(.ai-session-row) { flex: none; max-width: 260px; }
.layout-top :deep(.ai-session-library) { margin: 0; padding: 0; border: 0; }
.layout-top #demo-task:not(:empty) {
  display: flex;
  align-items: start;
  gap: var(--ui-space-4);
  max-height: 30dvh;
  overflow: auto;
  background: var(--ui-ai-soft);
  border-radius: var(--ui-panel-radius);
  padding: var(--ui-space-3) var(--ui-panel-padding);
}
.layout-top #demo-task :deep(> *) { flex: 1; min-width: 0; }
</style>
