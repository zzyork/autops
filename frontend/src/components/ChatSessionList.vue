<script setup lang="ts">
import { computed, nextTick, shallowRef, useId, useTemplateRef, watch } from 'vue'
import { ElButton, ElDropdown, ElDropdownItem, ElDropdownMenu, ElInput } from 'element-plus'
import ChatMessageActionButton from '@/components/ChatMessageActionButton.vue'
import FieldError from '@/components/FieldError.vue'
import { focusFormFeedback } from '@/components/formFeedback'
import type { SessionSummary, SessionUpdate } from '@/types/ai'

const props = defineProps<{
  sessions: SessionSummary[]
  selectedId: string | null
  loading: boolean
  failed: boolean
  busy: boolean
  isGenerating: (id: string) => boolean
  archiveBlock: string
  deleteBlocked: boolean
  change: (id: string, change: SessionUpdate) => Promise<boolean>
  remove: (session: SessionSummary) => Promise<void>
}>()
const emit = defineEmits<{ select: [id: string]; create: []; refresh: []; archive: [] }>()
const LIMIT = 10
const listId = useId()
const nameId = useId()
const list = useTemplateRef('list')
const createButton = useTemplateRef('createButton')
const archiveButton = useTemplateRef('archiveButton')
const expandButton = useTemplateRef('expandButton')
const expanded = shallowRef(false)
const editingId = shallowRef<string | null>(null)
const draft = shallowRef('')
const error = shallowRef('')
const menuId = shallowRef<string | null>(null)
const search = useTemplateRef('search')
const query = shallowRef('')
const rows = computed(() => {
  const term = query.value.trim().toLowerCase()
  if (term) return props.sessions.filter(item => item.title.toLowerCase().includes(term))
  return expanded.value ? props.sessions : props.sessions.slice(0, LIMIT)
})
const disabled = computed(() => props.busy || props.loading || props.failed)
const pinPath = 'M8 3h8v3h-1v5l3 3v2H6v-2l3-3V6H8z M12 16v6'

watch(() => props.sessions.length, (count) => {
  if (count <= LIMIT) expanded.value = false
})

async function focusSession(id: string, reveal = true): Promise<void> {
  if (reveal) query.value = ''
  if (reveal && props.sessions.findIndex((item) => item.id === id) >= LIMIT) expanded.value = true
  await nextTick()
  const target = list.value?.querySelector<HTMLButtonElement>(`[data-session-id="${CSS.escape(id)}"]`)
    ?? list.value?.querySelector<HTMLButtonElement>('[data-session-id]') ?? createButton.value?.ref
  target?.focus()
}
defineExpose({ focusSession, focusSearch: () => search.value?.focus(), focusArchive: () => archiveButton.value?.focus() })

async function toggle(): Promise<void> {
  expanded.value = !expanded.value
  if (expanded.value) return focusSession(props.sessions[LIMIT].id)
  await nextTick()
  expandButton.value?.focus()
}

async function renameKey(event: KeyboardEvent, id: string): Promise<void> {
  if (event.isComposing || event.keyCode === 229 || !['Enter', 'Escape'].includes(event.key)) return
  event.preventDefault()
  event.stopPropagation()
  if (disabled.value) return
  if (event.key === 'Enter') {
    const title = draft.value.trim()
    if (!title || Array.from(title).length > 100) {
      error.value = '会话名称须为 1 至 100 字。'
      focusFormFeedback(list.value)
      return
    }
    if (!await props.change(id, { title })) {
      list.value?.querySelector('input')?.focus()
      return
    }
  }
  editingId.value = null
  await focusSession(id, false)
}

async function act(session: SessionSummary, command: 'pin' | 'rename' | 'archive' | 'delete'): Promise<void> {
  if (disabled.value || props.isGenerating(session.id)) return
  const { id } = session
  menuId.value = null
  if (command === 'rename') {
    editingId.value = id
    draft.value = session.title
    error.value = ''
    await nextTick()
    const input = list.value?.querySelector('input')
    input?.focus()
    input?.select()
    return
  }
  if (command === 'delete') await props.remove(session)
  if (command === 'pin') await props.change(id, { pinned: !session.pinned_at })
  if (command === 'archive') await props.change(id, { archived: true })
  await focusSession(id, false)
}
</script>

<template>
  <aside class="ai-sessions" aria-label="会话列表">
    <div class="ai-pane-heading">
      <h2>会话</h2>
      <ElButton ref="createButton" text type="primary" :disabled="busy" @click="query = ''; emit('create')">
        <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>新建对话
      </ElButton>
    </div>
    <ElInput ref="search" v-model="query" type="search" clearable name="session-search" autocomplete="off"
      placeholder="搜索会话 · Ctrl + K" aria-label="搜索会话" aria-keyshortcuts="Control+k" @keydown.esc="query = ''" />
    <div class="ai-session-scroll" :aria-busy="loading">
      <p v-if="loading && !sessions.length" class="ai-placeholder" role="status">正在读取会话…</p>
      <p v-else-if="failed" class="ui-load-retry">会话未加载。<ElButton :disabled="busy" @click="emit('refresh')">重试</ElButton></p>
      <p v-else-if="!rows.length" class="ai-placeholder" role="status">{{ query.trim() ? '没有匹配的会话' : '暂无会话' }}</p>
      <template v-else>
        <div :id="listId" ref="list">
          <div v-for="session in rows" :key="session.id" class="ai-session-row" role="group" :aria-label="session.title"
            :class="{ active: selectedId === session.id, 'menu-open': menuId === session.id }">
            <div v-if="editingId === session.id" class="ai-session-editor ui-form" @keydown="renameKey($event, session.id)">
              <ElInput :id="nameId" v-model="draft" aria-label="会话名称" required name="title" autocomplete="off" :readonly="busy"
                :aria-invalid="!!error" :aria-describedby="error ? `${nameId}-error` : undefined"
                @input="error = ''" @blur="!busy && (editingId = null)" />
              <FieldError :id="`${nameId}-error`" :message="error" />
            </div>
            <template v-else>
              <button type="button" class="ai-session-select" :data-session-id="session.id" :title="session.title" :disabled="busy"
                :aria-current="selectedId === session.id" :aria-label="session.pinned_at ? `已置顶，${session.title}` : undefined"
                @click="emit('select', session.id)">{{ session.title }}</button>
              <div class="ai-session-tools">
                <ChatMessageActionButton :label="session.pinned_at ? '取消置顶' : '置顶'" hide-tooltip
                  :disabled="disabled || isGenerating(session.id)" @click="act(session, 'pin')">
                  <svg class="ai-message-action-icon ai-session-pin" :class="{ pinned: session.pinned_at }" viewBox="0 0 24 24" aria-hidden="true"><path :d="pinPath" /></svg>
                </ChatMessageActionButton>
                <ElDropdown trigger="click" placement="bottom-end" :disabled="disabled || isGenerating(session.id)" :persistent="false"
                  @visible-change="(open: boolean) => { if (open || menuId === session.id) menuId = open ? session.id : null }"
                  @command="act(session, $event)">
                  <button type="button" class="ai-session-more" :disabled="disabled || isGenerating(session.id)" :aria-label="`更多操作：${session.title}`" title="更多操作">
                    <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true"><path stroke-width="3" d="M4 12h.1M12 12h.1M20 12h.1" /></svg>
                  </button>
                  <template #dropdown>
                    <ElDropdownMenu class="ai-session-menu">
                      <ElDropdownItem v-if="selectedId === session.id && archiveBlock" disabled>{{ archiveBlock }}</ElDropdownItem>
                      <ElDropdownItem command="pin">
                        <svg class="ai-message-action-icon ai-session-pin" viewBox="0 0 24 24" aria-hidden="true"><path :d="pinPath" /></svg>
                        {{ session.pinned_at ? '取消置顶' : '置顶' }}
                      </ElDropdownItem>
                      <ElDropdownItem command="rename">
                        <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m4 15 12-12 5 5-12 12-6 1z M13 6l5 5" /></svg>重命名
                      </ElDropdownItem>
                      <ElDropdownItem command="archive" :disabled="selectedId === session.id && !!archiveBlock">
                        <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 4h18v4H3z M5 8v12h14V8 M10 12h4" /></svg>归档
                      </ElDropdownItem>
                      <ElDropdownItem divided command="delete" :disabled="selectedId === session.id && deleteBlocked">
                        <span class="ai-session-danger"><svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h18M6 6l1 15h10l1-15M9 6V3h6v3M10 10v7m4-7v7" /></svg>删除</span>
                      </ElDropdownItem>
                    </ElDropdownMenu>
                  </template>
                </ElDropdown>
              </div>
            </template>
          </div>
        </div>
        <button v-if="!query.trim() && sessions.length > LIMIT" ref="expandButton" type="button" class="ai-session-expand" :aria-expanded="expanded"
          :aria-controls="listId" :disabled="busy" @click="toggle">{{ expanded ? '收起' : '展开显示' }}</button>
      </template>
    </div>
    <div class="ai-session-library">
      <button ref="archiveButton" type="button" class="ai-session-archive" :disabled="disabled" aria-haspopup="dialog" @click="emit('archive')">
        <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 4h18v4H3z M5 8v12h14V8 M10 12h4" /></svg>
        已归档会话
        <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
      </button>
    </div>
  </aside>
</template>
