<script setup lang="ts">
import { computed, inject, nextTick, onMounted, onUnmounted, ref, shallowReactive, shallowRef, useId, useTemplateRef, watch } from 'vue'
import { ElButton, ElDialog, ElDropdown, ElDropdownItem, ElDropdownMenu, ElInput, ElMessage, ElMessageBox } from 'element-plus'
import { useChatAttachments } from '@/components/chatAttachments'
import ChatMessageItem from '@/components/ChatMessageItem.vue'
import ChatMessageActionButton from '@/components/ChatMessageActionButton.vue'
import ChatInvestigation from '@/components/ChatInvestigation.vue'
import { useAgentTask } from '@/components/useAgentTask'
import ChatMessageEditor from '@/components/ChatMessageEditor.vue'
import ChatProposalCard from '@/components/ChatProposalCard.vue'
import ChatOperationCard from '@/components/ChatOperationCard.vue'
import ChatTaskCard from '@/components/ChatTaskCard.vue'
import ChatInspectionDownloads from '@/components/ChatInspectionDownloads.vue'
import { useChatInspections } from '@/components/chatInspections'
import { focusFormFeedback } from '@/components/formFeedback'
import ChatSessionList from '@/components/ChatSessionList.vue'
import ChatArchiveDialog from '@/components/ChatArchiveDialog.vue'
import { workspaceVisibleKey } from '@/components/workspace'
import { createMessageBranch, createSession, decideProposal, deleteSession, getFeatureModels, getSession, getSessionActivity, listConnections, listSessions, regenerateMessage, sendMessage, stopSession, updateSession, withRegisteredOperation } from '@/api/ai'
import { RequestCancelledError, SSHConnectionFailedError } from '@/api/http'
import { showRequestError } from '@/components/feedback'
import type { ArchivedSession, ChatMessage, ChatSession, FeatureModelsConfig, ModelConnection, SessionActivity, SessionSummary, SessionUpdate } from '@/types/ai'
import '@/styles/ai.css'

// 正式路由为新提交启用持久任务，已有消息与计划按原归属展示和处理。
const props = defineProps<{ persistentTasks?: boolean }>()
const connections = ref<ModelConnection[]>([])
const connectionsLoaded = ref(false)
const connectionsLoading = ref(false)
const featureModels = ref<FeatureModelsConfig | null>(null)
const sessions = shallowRef<SessionSummary[]>([])
const sessionsLoading = shallowRef(true)
const sessionsFailed = shallowRef(false)
const managing = shallowRef(false)
const archiveOpen = shallowRef(false)
const sessionList = useTemplateRef('sessionList')
const sessionsId = useId()
const sessionsCollapsed = shallowRef(false)
const actionsOpen = shallowRef(false)
let actionsTrigger: HTMLElement | null = null
let searchAfterClose = false
const restoreButton = useTemplateRef('restoreButton')
const ordinarySessions = computed(() => sessions.value.filter((item) => item.archived_at === null).sort((a, b) => {
  if (a.pinned_at && b.pinned_at) return Date.parse(b.pinned_at) - Date.parse(a.pinned_at)
  if (a.pinned_at || b.pinned_at) return a.pinned_at ? -1 : 1
  return Date.parse(b.updated_at) - Date.parse(a.updated_at)
}))
const archivedSessions = computed(() => sessions.value
  .filter((item): item is ArchivedSession => item.archived_at !== null)
  .sort((a, b) => Date.parse(b.archived_at) - Date.parse(a.archived_at)))
const selectedId = ref<string | null>(null)
const { attachments, reading, picker, choose, addFiles, removeFile, bindNewSession, clearFiles } = useChatAttachments(selectedId)
const detail = ref<ChatSession | null>(null)
const selectedSession = computed(() => detail.value ?? sessions.value.find((item) => item.id === selectedId.value))
const archived = computed(() => !!selectedSession.value?.archived_at)
const detailLoaded = ref(false)
const detailLoading = ref(false)
const detailRefreshing = computed(() => detailLoading.value && detail.value !== null)
const input = ref('')
const inputError = ref('')
type PendingReply = {
  history: ChatSession
  content: string
  sourceId?: string
  text: string
  reasoning: string
  controller: AbortController
  registration?: Promise<string>
  stopped: boolean
}
const replies = shallowReactive(new Map<string, PendingReply>())
const reply = computed(() => selectedId.value ? replies.get(selectedId.value) : undefined)
const transientReasoningByMessage = ref(new Map<string, string>())
const foreground = ref<'create' | 'branch' | 'decision' | null>(null)
const operation = computed(() => reply.value ? 'send' : foreground.value)
const editingMessage = ref<ChatMessage | null>(null)
const showHistory = computed(() => detail.value !== null && detail.value.id === selectedId.value
  && (detailLoaded.value || detailRefreshing.value || editingMessage.value !== null))
const editDraft = ref('')
const regenerationError = ref('')
const branchNeedsRefresh = ref(false)
const decisionError = shallowRef<{ proposalId: string; message: string } | null>(null)
const decidingKind = shallowRef<'inspection' | 'operation' | null>(null)
const operationDialogId = shallowRef<string | null>(null)
const operationDialogClosing = shallowRef(false)
const operationRefreshFailed = shallowRef(false)
const autoOpenedOperations = new Set<string>()
const branchOrigin = ref<{ id: string; sourceId: string; sourceTitle: string } | null>(null)
// 离开正在重新生成的会话时，编辑草稿保留到替换成功或用户取消。
const pendingEdits = new Map<string, { message: ChatMessage; draft: string }>()
const preservedDrafts = new Map<string | null, string>()
const readingPositions = new Map<string, number>()
const visible = inject(workspaceVisibleKey, ref(true))
const pageVisible = ref(!document.hidden)
const { task, activeTask, reasoning, draftAnswer, submitting, checking, failed: taskFailed,
  failure: taskFailure, submit: submitTask, reload: reloadTask } = useAgentTask(
  () => visible.value && pageVisible.value && !archived.value ? selectedId.value : null,
  (id) => {
    if (selectedId.value !== id) return
    void loadActivity(true)
    void loadSessions()
  },
  ({ action, regenerate }) => {
    if (action === 'create' && regenerate === false) clearFiles(selectedId.value)
    if (action === 'inputs' || action === 'supplements' || (action === 'create' && regenerate === false)) {
      input.value = ''
      if (selectedId.value) preservedDrafts.delete(selectedId.value)
    }
    if (action === 'create') clearSubmittedEdit()
  },
)
// 重新生成期间只展示原问题之前的历史。新答案落库后，等详情包含该答案再切回完整历史。
const replacement = computed(() => {
  const current = task.value
  const history = detail.value
  if (!current || !history || current.session_id !== history.id || current.mode !== 'regenerate') return
  if (activeTask.value || (current.status === 'completed' && current.answer_message_id
    && !history.messages.some(message => message.id === current.answer_message_id))) return current
})
const regeneratingMessageId = computed(() => replacement.value?.trigger_message_id?.toString() ?? reply.value?.sourceId)
watch(task, (current, previous) => {
  if (!current || current.session_id !== selectedId.value) return
  // 在其他标签页结束时，快照可能先于本页的会话详情更新。
  if (current.status === 'completed' && current.answer_message_id && !previous && detailLoaded.value
    && !detail.value?.messages.some(message => message.id === current.answer_message_id)) {
    void loadActivity(true)
  }
  if (current.status !== 'failed' || !previous) return
  if (previous.agent_task_id === current.agent_task_id && previous.status === 'failed') return
  // 重答失败时原消息仍为已完成，消息行无法反映本次失败。
  const source = detail.value?.messages.find(message => message.id === current.trigger_message_id?.toString())
  if (source?.status === 'completed' || source?.attachments?.length) showRequestError()
})
const taskInput = computed(() => activeTask.value?.allowed_actions.includes('inputs') ? 'inputs'
  : activeTask.value?.allowed_actions.includes('supplement') ? 'supplements' : null)
function clearSubmittedEdit(): void {
  editingMessage.value = null
  editDraft.value = ''
}
function resumeTask() {
  if (selectedId.value) void submitTask(selectedId.value, 'resume', { resource_limits: { max_active_seconds: null, max_total_tokens: null } })
}
const activity = ref<SessionActivity | null>(null)
const activityFailed = ref(false)
const activityLoading = ref(false)
const stopPending = ref(false)
const stopRequested = ref(false)
const conversation = ref<HTMLElement | null>(null)
const conversationContent = ref<HTMLElement | null>(null)
const scrolledAway = shallowRef(false)
const expandedReportIds = new Set<string>()
const conversationId = useId()
const composer = ref<HTMLElement | null>(null)
const composerFocusId = ref<string | null>(null)
const inputId = useId()
const newChatConnection = computed(() => {
  if (!connectionsLoaded.value || !featureModels.value) return undefined
  return featureModels.value.chat_connection_id === null
    ? connections.value.find((item) => item.is_default)
    : connections.value.find((item) => item.id === featureModels.value?.chat_connection_id)
})
const newChatAvailable = computed(() => !!newChatConnection.value)
const interactionBusy = computed(() => reading.value || checking.value || !!operation.value || stopPending.value || managing.value || submitting.value)
const navigationBusy = computed(() => reading.value || submitting.value || !!foreground.value || stopPending.value || managing.value || (!!editingMessage.value && !reply.value))
const running = computed(() => !!activeTask.value || operation.value === 'send' || operation.value === 'decision' || stopPending.value || activity.value?.running === true)
const stopping = computed(() => stopPending.value || reply.value?.stopped || stopRequested.value || activity.value?.stopping === true)
const canStop = computed(() => {
  if (activeTask.value) return !checking.value && !taskFailed.value && activeTask.value.allowed_actions.includes('stop')
  return running.value && !activityFailed.value && !(activityLoading.value && task.value && !operation.value)
})
const messageResultConfirmed = ref(false)
const sendDisabled = computed(() => archived.value || taskFailed.value || interactionBusy.value || running.value || (selectedId.value
  ? !detailLoaded.value || activity.value === null || activityFailed.value
  : !connectionsLoaded.value || connectionsLoading.value || !newChatAvailable.value))
const historyActionsDisabled = computed(() => sendDisabled.value || !messageResultConfirmed.value)
const attachmentDisabled = computed(() => sendDisabled.value || !!editingMessage.value || !!taskInput.value)
const messageActionsDisabled = computed(() => historyActionsDisabled.value || editingMessage.value !== null)
const editingSourceMissing = computed(() => editingMessage.value !== null && detail.value !== null
  && !detail.value.messages.some((message) => message.id === editingMessage.value?.id))
const editRequestError = computed(() => editingSourceMissing.value
  ? '原消息已被其他操作移除，草稿已保留。请取消编辑后重新选择消息。'
  : regenerationError.value)
const messageRows = computed(() => {
  const messages = detail.value?.messages ?? []
  const index = messages.findIndex((message) => message.id === regeneratingMessageId.value)
  let displayed = index < 0 ? messages : messages.slice(0, index)
  if (index >= 0 && replacement.value) {
    displayed.push({ ...messages[index]!, content: replacement.value.goal })
  }
  // 另一页面重新生成可能移除编辑目标，仍保留草稿与取消入口。
  if (editingSourceMissing.value && editingMessage.value && !regeneratingMessageId.value) {
    displayed = [...displayed, editingMessage.value]
  }
  let retryMessage: ChatMessage | undefined
  const confirmedTasks = new Set<string>()
  const linked = new Map<string, string[]>()
  const session = detail.value
  for (const proposal of session?.proposals ?? []) {
    if (proposal.kind !== 'inspection' || proposal.status !== 'confirmed' || !proposal.task_id) continue
    confirmedTasks.add(proposal.task_id)
    const owner = session?.proposal_message_ids[proposal.id]
    if (owner) linked.set(owner, [...(linked.get(owner) ?? []), proposal.task_id])
  }
  return displayed.map((message) => {
    if (message.role === 'user') retryMessage = message
    const taskId = message.inspection_download_task_id
    const downloadTaskId = message.role === 'assistant' && message.status === 'completed'
      && taskId && confirmedTasks.has(taskId) ? taskId : null
    const results = message.role === 'assistant' && retryMessage ? linked.get(retryMessage.id) : undefined
    const retained = message.role === 'user' && message.id !== regeneratingMessageId.value && !archived.value
      ? session?.retained_inspections?.[message.id]?.filter(id => confirmedTasks.has(id)) : undefined
    return { message, retryMessage, downloadTaskId, inspectionIds: results ?? retained }
  })
})
const displayedProposals = computed(() => {
  const session = detail.value
  if (!session || operation.value === 'send') return []
  // 有正式回复的巡检随消息展示，底部只承载尚未归入消息的任务与计划。
  const inline = new Set(messageRows.value.flatMap(row => row.inspectionIds ?? []))
  const proposals = session.proposals.filter(plan => !plan.task_id || !inline.has(plan.task_id))
  if (archived.value) return proposals
  const inProgress = activeTask.value ?? replacement.value
  if (inProgress) return proposals.filter(plan => inProgress.proposal_ids.includes(plan.id))
  // 底部只展示最新回复的结果，避免历史计划继续占用当前确认入口。
  const messageId = messageRows.value.filter(({ message }) => message.role === 'assistant')
    .at(-1)?.retryMessage?.id
  if (!messageId) return []
  if (task.value?.status === 'completed' && task.value.answer_message_id === session.messages.at(-1)?.id
    && task.value.trigger_message_id?.toString() === messageId) {
    return task.value.proposal_ids.flatMap(id => proposals.filter(p => p.id === id))
  }
  return proposals.filter((proposal) => session.proposal_message_ids[proposal.id] === messageId)
})
const inspections = useChatInspections(selectedId, () => {
  const tasks = new Map<string, boolean>()
  if (!showHistory.value) return tasks
  for (const { downloadTaskId, inspectionIds } of messageRows.value) {
    for (const id of inspectionIds ?? []) tasks.set(id, true)
    if (downloadTaskId && !tasks.has(downloadTaskId)) tasks.set(downloadTaskId, false)
  }
  for (const proposal of displayedProposals.value) {
    if (proposal.kind === 'inspection' && proposal.task_id) tasks.set(proposal.task_id, true)
  }
  return tasks
})
const autoOpenOperation = computed(() => archived.value || archiveOpen.value || actionsOpen.value ? undefined : displayedProposals.value
  .filter((proposal) => proposal.kind === 'operation' && proposal.status === 'pending').at(-1))
const hasRunningOperation = computed(() => detail.value?.proposals.some((proposal) => proposal.kind === 'operation'
  && proposal.status === 'confirmed' && (proposal.execution?.status === 'queued' || proposal.execution?.status === 'running')) === true)
const archiveBlock = computed(() => {
  if (running.value || stopping.value || hasRunningOperation.value) return '任务执行中'
  if (detail.value?.proposals.some((proposal) => proposal.status === 'pending')) return '等待确认'
  if (!detailLoaded.value || !activity.value || activityFailed.value) return '会话状态未确认'
  return ''
})
const proposalBusy = computed(() => checking.value || navigationBusy.value || !detailLoaded.value || !archived.value && (
  (running.value && !activeTask.value?.allowed_actions.includes('decision')) || submitting.value || taskFailed.value
  || hasRunningOperation.value || stopping.value || !activity.value || activityFailed.value || operationRefreshFailed.value))
let active = true
let connectionSequence = 0
let sessionsController: AbortController | null = null
let detailSequence = 0
let branchController: AbortController | null = null
let decisionController: AbortController | null = null
let registration: Promise<string> | null = null
let decisionSubmitted = false
let activityController: AbortController | null = null
let stopController: AbortController | null = null
let activityTimer: ReturnType<typeof setTimeout> | undefined
let activitySequence = 0
let selectInitialSession = true
const MAX_MESSAGE_LENGTH = 8000
const ACTIVITY_POLL_MS = 1000
const SCROLL_BOTTOM_THRESHOLD = 32
let messageResultSequence = 0
let conversationResizeObserver: ResizeObserver | undefined
let conversationScrollTop = 0
let restoreConversationScroll = false

function updateConversationScroll(): void {
  const element = conversation.value
  if (!active || !visible.value || !pageVisible.value || !element?.clientHeight) return
  if (restoreConversationScroll || (selectedId.value && !detailLoaded.value && !detailRefreshing.value)) return
  const movedUp = element.scrollTop < conversationScrollTop
  const awayFromBottom = element.scrollHeight - element.clientHeight - element.scrollTop > SCROLL_BOTTOM_THRESHOLD
  conversationScrollTop = element.scrollTop
  // 程序滚动的延迟事件可能遇到新内容增长，只有实际上翻才暂停跟随。
  scrolledAway.value = awayFromBottom && (scrolledAway.value || movedUp)
}

function scrollToLatest(): void {
  restoreConversationScroll = false
  const element = conversation.value
  if (!element) return
  element.scrollTop = element.scrollHeight
  conversationScrollTop = element.scrollTop
  scrolledAway.value = false
}

function updateReportExpansion(id: string, expanded: boolean): void {
  if (expanded) {
    expandedReportIds.add(id)
    scrolledAway.value = true
  } else {
    expandedReportIds.delete(id)
  }
}

function syncConversationScroll(): void {
  const element = conversation.value
  if (!active || !visible.value || !pageVisible.value || !element?.clientHeight) return
  if (selectedId.value && !detailLoaded.value && !detailRefreshing.value) return
  if (restoreConversationScroll) {
    element.scrollTop = conversationScrollTop
    restoreConversationScroll = false
  }
  // 展开报告后保留阅读位置，避免异步内容加载将视口推到报告末尾。
  if (expandedReportIds.size) scrolledAway.value = true
  if (!scrolledAway.value) scrollToLatest()
  updateConversationScroll()
}

function returnToLatest(): void {
  scrollToLatest()
  conversation.value?.focus({ preventScroll: true })
}

function invalidateMessageResult(): void {
  messageResultSequence++
  messageResultConfirmed.value = false
}

function openOperationPlan(proposalId: string): void {
  if (!visible.value || !pageVisible.value || proposalBusy.value || operationDialogId.value || operationDialogClosing.value) return
  autoOpenedOperations.add(proposalId)
  operationDialogId.value = proposalId
}

function closeOperationPlan(): void {
  if (operationDialogId.value) operationDialogClosing.value = true
  operationDialogId.value = null
}

watch([autoOpenOperation, visible, pageVisible, proposalBusy, operationDialogId, operationDialogClosing], ([proposal, isVisible, isPageVisible, busy, openId, closing]) => {
  if (proposal && isVisible && isPageVisible && !busy && !openId && !closing && !autoOpenedOperations.has(proposal.id)) {
    for (const item of displayedProposals.value) {
      if (item.kind === 'operation' && item.status === 'pending') autoOpenedOperations.add(item.id)
    }
    openOperationPlan(proposal.id)
  }
}, { flush: 'post' })

async function refreshOperationDetail(id: string, signal: AbortSignal, isCurrent: () => boolean): Promise<void> {
  const currentDetail = detailSequence
  const canApply = () => isCurrent() && currentDetail === detailSequence && operation.value === null && !detailLoading.value
  try {
    const session = await getSession(id, signal)
    if (!canApply()) return
    detail.value = session
  } catch (error) {
    if (!canApply() || signal.aborted) return
    operationRefreshFailed.value = true
    showRequestError(error)
  }
}

const needsRefresh = computed(() => taskFailed.value || activityFailed.value || operationRefreshFailed.value
  || (regenerationError.value && !editingMessage.value))

function refreshChat(): void {
  if (taskFailed.value) reloadTask()
  if (activityFailed.value || operationRefreshFailed.value || regenerationError.value) refreshOperationResults()
}

function refreshOperationResults(): void {
  operationRefreshFailed.value = false
  void loadActivity(true)
}

async function loadActivity(reloadDetail = false): Promise<void> {
  clearTimeout(activityTimer)
  const id = selectedId.value
  if (!active || !visible.value || !pageVisible.value || !id || stopPending.value) return
  activityController?.abort()
  const controller = new AbortController()
  activityController = controller
  const current = ++activitySequence
  // failed 可能是执行中占位；确认必须来自本轮操作结束后发起的新查询。
  const messageSequence = messageResultSequence
  const canConfirmMessages = operation.value === null
  const isCurrent = () => active && visible.value && pageVisible.value && selectedId.value === id && current === activitySequence
  activityLoading.value = true
  try {
    const result = await getSessionActivity(id, controller.signal)
    if (!isCurrent()) return
    const wasRunning = activity.value?.running === true
    // 事件流和会话状态独立到达，后台已空闲时核对尚未收到终态的任务。
    if (!result.running && activeTask.value && activeTask.value.status !== 'interrupted'
      && !checking.value && !taskFailed.value && !submitting.value) {
      reloadTask()
    }
    activity.value = result
    activityFailed.value = false
    messageResultConfirmed.value = messageSequence === messageResultSequence
      && canConfirmMessages && operation.value === null && !result.running
    if (result.running) {
      if (operation.value === null && !detailLoading.value && !operationRefreshFailed.value && (hasRunningOperation.value || reloadDetail)) {
        await refreshOperationDetail(id, controller.signal, isCurrent)
      }
      if (isCurrent()) activityTimer = setTimeout(() => { void loadActivity() }, ACTIVITY_POLL_MS)
    } else if ((wasRunning || reloadDetail || hasRunningOperation.value) && operation.value !== 'send') {
      if (operationRefreshFailed.value && !reloadDetail) return
      if (await loadDetail(id) && isCurrent()) {
        if (messageSequence === messageResultSequence && canConfirmMessages && operation.value === null) {
          regenerationError.value = ''
        }
      }
    }
  } catch (error) {
    if (!isCurrent() || controller.signal.aborted) return
    activityFailed.value = true
    messageResultConfirmed.value = false
    showRequestError(error)
  } finally {
    if (isCurrent()) activityLoading.value = false
    if (activityController === controller) activityController = null
  }
}

async function stop(): Promise<void> {
  if (archived.value || !canStop.value || stopping.value || submitting.value) return
  const id = selectedId.value
  if (!id) return
  const controller = new AbortController()
  stopController = controller
  stopPending.value = true
  invalidateMessageResult()
  clearTimeout(activityTimer)
  activitySequence++
  activityController?.abort()
  activityLoading.value = false
  if (reply.value) reply.value.stopped = true
  if (decisionController) stopRequested.value = true
  const pendingRegistration = reply.value ? reply.value.registration : registration
  if (decisionController && !decisionSubmitted) decisionController.abort()
  let accepted = false
  try {
    if (pendingRegistration) {
      try {
        await pendingRegistration
      } catch (error) {
        if (active && selectedId.value === id) showRequestError(error)
      }
    }
    if (!active || selectedId.value !== id || controller.signal.aborted) return
    const result = await stopSession(id, controller.signal)
    if (!active || selectedId.value !== id || controller.signal.aborted) return
    activity.value = result
    activityFailed.value = false
    accepted = true
    if (activeTask.value) reloadTask()
  } catch (error) {
    if (active && selectedId.value === id && !controller.signal.aborted) {
      activityFailed.value = true
      showRequestError(error)
    }
  } finally {
    if (active && selectedId.value === id) {
      stopPending.value = false
      if (accepted && id) void loadActivity(true)
    }
    if (stopController === controller) stopController = null
  }
}

watch([selectedId, visible, pageVisible], ([id, isVisible, isPageVisible], [previousId]) => {
  clearTimeout(activityTimer)
  activitySequence++
  activityController?.abort()
  activityLoading.value = false
  if (id !== previousId) {
    transientReasoningByMessage.value.clear()
    const previous = previousId && replies.get(previousId)
    if (previous) previous.reasoning = ''
    expandedReportIds.clear()
    const position = id ? readingPositions.get(id) : undefined
    conversationScrollTop = position ?? 0
    restoreConversationScroll = position !== undefined
    scrolledAway.value = restoreConversationScroll
    decisionError.value = null
    operationDialogId.value = null
    operationDialogClosing.value = false
    operationRefreshFailed.value = false
    invalidateMessageResult()
    activity.value = null
    activityFailed.value = false
  }
  if (id && isVisible && isPageVisible) void loadActivity()
})

async function loadConnections(): Promise<boolean> {
  const current = ++connectionSequence
  connectionsLoaded.value = false
  connectionsLoading.value = true
  try {
    const [items, config] = await Promise.all([listConnections(), getFeatureModels()])
    if (!active || current !== connectionSequence) return false
    connections.value = items
    featureModels.value = config
    connectionsLoaded.value = true
    return true
  } catch {
    if (!active || current !== connectionSequence) return false
    featureModels.value = null
    showRequestError()
    return false
  } finally { if (active && current === connectionSequence) connectionsLoading.value = false }
}
// 后台回复可能在其他会话的管理操作期间结束，不用写入前的列表覆盖操作结果。
let refreshAfterManagement = false
watch(managing, (busy) => {
  if (!busy && refreshAfterManagement) void loadSessions()
})
async function loadSessions(): Promise<void> {
  if (managing.value) {
    refreshAfterManagement = true
    return
  }
  refreshAfterManagement = false
  sessionsController?.abort()
  const controller = new AbortController()
  sessionsController = controller
  sessionsLoading.value = true
  sessionsFailed.value = false
  try {
    const result = await listSessions(controller.signal)
    if (!active || controller.signal.aborted) return
    branchNeedsRefresh.value = false
    sessions.value = result
    const first = ordinarySessions.value[0]
    if (selectInitialSession && !selectedId.value && first) select(first.id)
    selectInitialSession = false
  } catch (error) {
    if (!active || controller.signal.aborted) return
    sessionsFailed.value = true
    showRequestError(error)
  } finally {
    if (sessionsController === controller) {
      sessionsLoading.value = false
      sessionsController = null
    }
  }
}
async function loadDetail(id: string, notify = true): Promise<boolean> {
  const current = ++detailSequence
  detailLoaded.value = false
  detailLoading.value = true
  try {
    const session = await getSession(id)
    if (!active || current !== detailSequence || selectedId.value !== id) return false
    pruneTransientReasoning(session)
    detail.value = session
    detailLoaded.value = true
    operationRefreshFailed.value = false
    return true
  } catch {
    if (active && current === detailSequence && selectedId.value === id && notify) showRequestError()
    return false
  } finally { if (active && current === detailSequence) detailLoading.value = false }
}

function pruneTransientReasoning(session: ChatSession): void {
  const assistantIds = new Set(session.messages.filter((message) => message.role === 'assistant').map((message) => message.id))
  for (const id of transientReasoningByMessage.value.keys()) {
    if (!assistantIds.has(id)) transientReasoningByMessage.value.delete(id)
  }
}

// 只读查看不消费草稿，等可写详情就绪后再恢复编辑与输入。
watch([selectedId, detailLoaded, archived], ([id, loaded, readOnly]) => {
  if (!id || !loaded || readOnly) return
  const edit = pendingEdits.get(id)
  if (edit) {
    editingMessage.value = edit.message
    editDraft.value = edit.draft
    pendingEdits.delete(id)
  }
  const draft = preservedDrafts.get(id)
  if (draft === undefined) return
  input.value = draft
  preservedDrafts.delete(id)
})

function leaveReply(): void {
  const id = selectedId.value
  if (id) {
    if (scrolledAway.value) readingPositions.set(id, conversationScrollTop)
    else readingPositions.delete(id)
  }
  if (archived.value) return
  if (input.value) preservedDrafts.set(id, input.value)
  if (id && editingMessage.value) {
    pendingEdits.set(id, { message: editingMessage.value, draft: editDraft.value })
    editingMessage.value = null
    editDraft.value = ''
  }
}

function select(id: string) {
  if (navigationBusy.value || selectedId.value === id) return
  leaveReply()
  selectedId.value = id
  input.value = ''
  inputError.value = ''
  branchNeedsRefresh.value = false
  regenerationError.value = ''
  // 生成中的服务端历史可能已含当前问题；使用发送前快照，避免与临时消息重复。
  detail.value = reply.value?.history ?? null
  if (reply.value) {
    detailSequence++
    detailLoaded.value = true
    detailLoading.value = false
  } else {
    void loadDetail(id)
  }
}
function newChat() {
  if (navigationBusy.value || !selectedId.value) return
  leaveReply()
  clearConversation()
  void loadSessions()
}
function clearConversation(): void {
  selectInitialSession = false
  detailSequence++
  transientReasoningByMessage.value.clear()
  selectedId.value = null
  detail.value = null
  detailLoaded.value = false
  detailLoading.value = false
  input.value = preservedDrafts.get(null) ?? ''
  preservedDrafts.delete(null)
  inputError.value = ''
  branchNeedsRefresh.value = false
  regenerationError.value = ''
  void loadConnections()
}

function editMessage(message: ChatMessage): void {
  if (messageActionsDisabled.value || message.role !== 'user') return
  regenerationError.value = ''
  editDraft.value = message.content
  editingMessage.value = message
}

function closeEditor(): void {
  if (interactionBusy.value) return
  if (editingSourceMissing.value) composerFocusId.value = selectedId.value
  editingMessage.value = null
  editDraft.value = ''
}

function activateBranch(session: ChatSession, source: ChatSession): void {
  transientReasoningByMessage.value.clear()
  leaveReply()
  detailSequence++
  selectedId.value = session.id
  detail.value = session
  detailLoaded.value = true
  detailLoading.value = false
  input.value = ''
  inputError.value = ''
  editingMessage.value = null
  editDraft.value = ''
  branchOrigin.value = { id: session.id, sourceId: source.id, sourceTitle: source.title }
  composerFocusId.value = session.id
  selectInitialSession = false
  void loadSessions()
}

async function fork(message: ChatMessage): Promise<void> {
  const source = detail.value
  if (!source || messageActionsDisabled.value) return
  const id = source.id
  branchNeedsRefresh.value = false
  invalidateMessageResult()
  foreground.value = 'branch'
  const controller = new AbortController()
  branchController = controller
  try {
    const session = await createMessageBranch(id, message.id, { include_message: true }, controller.signal)
    if (!active || selectedId.value !== id || controller.signal.aborted) return
    activateBranch(session, source)
  } catch (error) {
    if (active && selectedId.value === id && !controller.signal.aborted) {
      branchNeedsRefresh.value = true
      showRequestError(error)
    }
  } finally {
    if (branchController === controller) branchController = null
    if (active) {
      foreground.value = null
      void loadActivity()
    }
  }
}

let retryConfirming = false
async function retry(message: ChatMessage): Promise<void> {
  const source = detail.value
  if (!source || retryConfirming || messageActionsDisabled.value || message.role !== 'user') return
  retryConfirming = true
  try {
    await ElMessageBox.confirm('确定重新生成回答吗？成功后将替换该问题之后的对话。', '重试对话', {
      confirmButtonText: '确认重试', cancelButtonText: '取消', type: 'warning',
    })
  } catch { return }
  finally { retryConfirming = false }
  if (!active || selectedId.value !== source.id || detail.value?.updated_at !== source.updated_at || messageActionsDisabled.value) return
  await generateReply(message.content, message)
}

async function submitEdit(content: string): Promise<void> {
  const message = editingMessage.value
  if (message) await generateReply(content, message)
}
function openActions(): void {
  actionsTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : null
  actionsOpen.value = true
}

function actionsClosed(): void {
  if (searchAfterClose) void findSession()
  else actionsTrigger?.focus()
  actionsTrigger = null
  searchAfterClose = false
}

function handleInputKeydown(event: Event) {
  if (!(event instanceof KeyboardEvent)) {
    return
  }
  if (event.isComposing || event.keyCode === 229) return
  if (event.key === '/' && !input.value && !event.ctrlKey && !event.metaKey && !event.altKey) {
    event.preventDefault()
    openActions()
    return
  }
  if (event.key !== 'Enter' || event.shiftKey) return
  event.preventDefault()
  void send()
}

async function findSession(): Promise<void> {
  sessionsCollapsed.value = false
  await nextTick()
  sessionList.value?.focusSearch()
}

function searchShortcut(event: KeyboardEvent): void {
  if (!visible.value || !pageVisible.value || event.defaultPrevented || event.isComposing) return
  if (!event.ctrlKey || event.altKey || event.shiftKey || event.key.toLowerCase() !== 'k') return
  if (actionsOpen.value || archiveOpen.value || operationDialogId.value || managing.value) return
  if (event.target instanceof Element && event.target.closest('[role="dialog"], [role="alertdialog"]')) return
  event.preventDefault()
  void findSession()
}
async function send() {
  const content = input.value.trim() || (!taskInput.value && attachments.value.length ? '请分析所附资料。' : '')
  if ((sendDisabled.value && !taskInput.value) || editingMessage.value || interactionBusy.value || taskFailed.value) return
  if (!content || content.length > MAX_MESSAGE_LENGTH) {
    inputError.value = `消息须填写且不超过 ${MAX_MESSAGE_LENGTH} 字符。`
    ElMessage({ message: inputError.value, type: 'warning', placement: 'top', offset: 16, grouping: true })
    focusFormFeedback(composer.value)
    return
  }
  const id = selectedId.value
  if (taskInput.value && id) {
    const body = { content, input_id: taskInput.value === 'inputs' ? activeTask.value?.input_id : undefined }
    if (await submitTask(id, taskInput.value, body) && selectedId.value === id) input.value = ''
    return
  }
  await generateReply(content)
}

async function generateReply(content: string, sourceMessage?: ChatMessage): Promise<void> {
  if (sendDisabled.value || sourceMessage && historyActionsDisabled.value) return
  const source = sourceMessage ? detail.value : null
  if (sourceMessage && !source?.messages.some((message) => message.id === sourceMessage.id)) return
  const previousAssistantMessageIds = new Set((detail.value?.messages ?? [])
    .filter((message) => message.role === 'assistant').map((message) => message.id))
  inputError.value = ''
  branchNeedsRefresh.value = false
  regenerationError.value = ''
  restoreConversationScroll = false
  scrolledAway.value = false
  invalidateMessageResult()
  if (!selectedId.value) {
    foreground.value = 'create'
    try {
      if (!await loadConnections() || !active) return
      if (!newChatAvailable.value) {
        showRequestError()
        return
      }
      const summary = await createSession()
      if (!active) return
      bindNewSession(summary.id)
      selectedId.value = summary.id
      detail.value = { ...summary, messages: [], proposals: [], proposal_message_ids: {} }
      detailLoaded.value = true
      selectInitialSession = false
      void loadSessions()
    } catch (error) {
      showRequestError(error)
      return
    } finally {
      foreground.value = null
    }
  }
  const history = detail.value
  if (!history) return
  const id = history.id
  if (props.persistentTasks) {
    const accepted = await submitTask(id, 'create', {
      content, mode: sourceMessage ? 'regenerate' : 'send',
      attachments: sourceMessage ? undefined : attachments.value.map(({ name, data }) => ({ name, data })),
      message_id: sourceMessage ? Number(sourceMessage.id) : undefined, expected_updated_at: source?.updated_at,
    })
    if (accepted && active && selectedId.value === id) {
      if (!sourceMessage) {
        input.value = ''
        clearFiles(id)
      }
      clearSubmittedEdit()
      void loadDetail(id)
      void loadActivity()
      void loadSessions()
    }
    return
  }
  const controller = new AbortController()
  const pending = shallowReactive<PendingReply>({
    history, content, sourceId: sourceMessage?.id, controller,
    text: '', reasoning: '', stopped: false,
  })
  replies.set(id, pending)
  // 切换只改变展示目标，不能让登记失效或把回调写入新会话。
  const isCurrent = () => active && replies.get(id) === pending && !pending.stopped
  const callbacks = {
    onToken(text: string) { if (isCurrent()) pending.text += text },
    onReasoning(text: string) { if (isCurrent() && selectedId.value === id) pending.reasoning += text },
  }
  try {
    const session = await withRegisteredOperation(id, (operationId) => {
      if (!sourceMessage) {
        if (selectedId.value === id) input.value = ''
        else preservedDrafts.delete(id)
      }
      return sourceMessage && source
        ? regenerateMessage(id, sourceMessage.id, {
          content, expected_updated_at: source.updated_at, operation_id: operationId,
        }, controller.signal, callbacks)
        : sendMessage(id, content, controller.signal, callbacks, operationId)
    }, {
      signal: controller.signal, isCurrent,
      onRegister: (registration) => { pending.registration = registration },
    })
    if (!active || controller.signal.aborted) return
    pendingEdits.delete(id)
    void loadSessions()
    if (selectedId.value !== id) return
    const completedAssistant = [...session.messages].reverse().find((message) =>
      message.role === 'assistant' && !previousAssistantMessageIds.has(message.id))
    pruneTransientReasoning(session)
    if (pending.reasoning && completedAssistant) {
      transientReasoningByMessage.value.set(completedAssistant.id, pending.reasoning)
    }
    detail.value = session
    if (sourceMessage) {
      editingMessage.value = null
      editDraft.value = ''
      composerFocusId.value = id
    }
  } catch (error) {
    showRequestError(error)
    if (error instanceof RequestCancelledError || !isCurrent()) return
    if (selectedId.value !== id) {
      if (!sourceMessage) preservedDrafts.set(id, content)
      return
    }
    if (sourceMessage) regenerationError.value = '本次重新生成结果未确认，请刷新对话核对后再操作。'
    else input.value = content
    void loadDetail(id, false).then((loaded) => { if (loaded) void loadSessions() })
  } finally {
    replies.delete(id)
    if (active && selectedId.value === id) {
      invalidateMessageResult()
      if (!activityFailed.value) void loadActivity(pending.stopped)
    }
  }
}
async function decide(proposalId: string, approve: boolean) {
  const id = selectedId.value
  const proposal = detail.value?.proposals.find((item) => item.id === proposalId)
  if (activeTask.value && activeTask.value.proposal_id !== proposalId) return
  if (archived.value || !id || !proposal || proposal.status !== 'pending' || proposalBusy.value || !visible.value || !pageVisible.value) return
  decisionError.value = null
  decidingKind.value = proposal.kind
  detailSequence++
  clearTimeout(activityTimer)
  activitySequence++
  activityController?.abort()
  activityLoading.value = false
  invalidateMessageResult()
  foreground.value = 'decision'
  const controller = new AbortController()
  decisionController = controller
  decisionSubmitted = false
  try {
    const session = await decideProposal(id, proposalId, approve, {
      signal: controller.signal,
      isCurrent: () => active && selectedId.value === id && visible.value && pageVisible.value && !stopRequested.value,
      onRegister: (pending) => { registration = pending },
      onSubmit: () => { decisionSubmitted = true },
    })
    if (!active || selectedId.value !== id || controller.signal.aborted) return
    detail.value = session
    void loadSessions()
  } catch (error) {
    showRequestError(error)
    if (!(error instanceof RequestCancelledError) && active && selectedId.value === id && !controller.signal.aborted && !stopRequested.value && !stopPending.value) {
      if (error instanceof SSHConnectionFailedError) {
        decisionError.value = {
          proposalId,
          message: `本次${proposal.kind === 'operation' ? '运维任务' : '巡检'}尚未提交，请检查连接后再次确认计划。`,
        }
      } else if (proposal.kind === 'operation' && decisionSubmitted) {
        decisionError.value = { proposalId, message: '运维计划的提交结果尚未确认，远端可能已执行，不会自动重试。请刷新核对任务和远端状态。' }
      }
      if (await loadDetail(id, false)) void loadSessions()
    }
  }
  finally {
    const stopped = stopRequested.value || controller.signal.aborted
    if (active) {
      invalidateMessageResult()
      foreground.value = null
      decidingKind.value = null
      stopRequested.value = false
      if (!activityFailed.value) void loadActivity(stopped)
    }
    registration = null
    decisionSubmitted = false
    if (decisionController === controller) decisionController = null
  }
}
async function changeSession(id: string, change: SessionUpdate): Promise<boolean> {
  if (navigationBusy.value || replies.has(id) || sessionsLoading.value || sessionsFailed.value) return false
  if (change.archived && id === selectedId.value && archiveBlock.value) return false
  managing.value = true
  try {
    const updated = await updateSession(id, change)
    if (!active) return false
    if (selectedId.value === id && change.archived) leaveReply()
    sessions.value = sessions.value.map((item) => item.id === id ? updated : item)
    if (branchOrigin.value?.sourceId === id) branchOrigin.value.sourceTitle = updated.title
    if (selectedId.value === id && change.archived) {
      clearConversation()
    } else if (selectedId.value === id) {
      // 摘要不包含消息，不能用其版本号为本地旧历史授权重新生成。
      detailSequence++
      if (detail.value) {
        detail.value.title = updated.title
        detail.value.pinned_at = updated.pinned_at
        detail.value.archived_at = updated.archived_at
      }
      if (detailLoading.value || (detailLoaded.value && detail.value?.updated_at !== updated.updated_at)) void loadDetail(id)
    }
  } catch (error) {
    if (active) showRequestError(error)
    return false
  } finally {
    managing.value = false
  }
  if (change.archived === false) select(id)
  return true
}

async function viewArchive(id: string): Promise<void> {
  select(id)
  await nextTick()
  restoreButton.value?.ref?.focus()
}

async function restoreCurrent(): Promise<void> {
  const id = selectedId.value
  if (!id || !archived.value) return
  if (await changeSession(id, { archived: false })) sessionList.value?.focusSession(id)
  else restoreButton.value?.ref?.focus()
}

async function remove(session: SessionSummary): Promise<void> {
  if (navigationBusy.value || replies.has(session.id) || sessionsLoading.value || sessionsFailed.value) return
  if (selectedId.value === session.id && hasRunningOperation.value) return
  managing.value = true
  try {
    await ElMessageBox.confirm(`确定永久删除会话“${session.title}”及其对话历史、运维计划和命令执行结果吗？已创建的巡检任务不会随会话删除，正在执行运维命令的会话无法删除。`, '删除会话', {
      confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning', confirmButtonClass: 'delete-confirm-button',
      customClass: 'ai-session-confirm', autofocus: false,
    })
    if (!active) return
    await deleteSession(session.id)
    if (!active) return
    sessions.value = sessions.value.filter((item) => item.id !== session.id)
    preservedDrafts.delete(session.id)
    clearFiles(session.id)
    readingPositions.delete(session.id)
    pendingEdits.delete(session.id)
    if (branchOrigin.value?.sourceId === session.id || branchOrigin.value?.id === session.id) branchOrigin.value = null
    if (selectedId.value === session.id) clearConversation()
  } catch (error) {
    if (active && error !== 'cancel' && error !== 'close') showRequestError(error)
  } finally {
    managing.value = false
  }
}
watch(detailLoaded, (loaded) => {
  // 隐藏标签无法立即恢复位置，保留到消息区重新可见后再应用。
  if (loaded && scrolledAway.value) restoreConversationScroll = true
  syncConversationScroll()
}, { flush: 'post' })
watch([selectedId, operation, visible, pageVisible], syncConversationScroll, { flush: 'post' })
watch([historyActionsDisabled, selectedId, visible, composerFocusId], ([disabled, id, isVisible, focusId]) => {
  if (!focusId) return
  if (id !== focusId) {
    composerFocusId.value = null
    return
  }
  if (disabled || !isVisible || editingMessage.value) return
  const textarea = composer.value?.querySelector('textarea')
  if (!textarea || textarea.disabled) return
  textarea.focus()
  composerFocusId.value = null
}, { flush: 'post' })
function refreshActivityOnFocus(): void {
  if (!activityFailed.value) void loadActivity()
}
function updatePageVisibility(): void {
  pageVisible.value = !document.hidden
}
onMounted(() => {
  conversationResizeObserver = new ResizeObserver(syncConversationScroll)
  if (conversation.value) conversationResizeObserver.observe(conversation.value)
  if (conversationContent.value) conversationResizeObserver.observe(conversationContent.value)
  void loadSessions()
  void loadConnections()
  window.addEventListener('focus', refreshActivityOnFocus)
  window.addEventListener('keydown', searchShortcut)
  document.addEventListener('visibilitychange', updatePageVisibility)
})
onUnmounted(() => {
  active = false
  conversationResizeObserver?.disconnect()
  connectionSequence++
  sessionsController?.abort()
  detailSequence++
  branchController?.abort()
  for (const pending of replies.values()) pending.controller.abort()
  decisionController?.abort()
  activitySequence++
  clearTimeout(activityTimer)
  activityController?.abort()
  stopController?.abort()
  window.removeEventListener('focus', refreshActivityOnFocus)
  window.removeEventListener('keydown', searchShortcut)
  document.removeEventListener('visibilitychange', updatePageVisibility)
})
</script>

<template>
    <main class="console-main ai-main">
      <div class="ai-workspace" :class="{ 'ai-sessions-collapsed': sessionsCollapsed }">
        <ChatSessionList v-show="!sessionsCollapsed" :id="sessionsId" ref="sessionList" :sessions="ordinarySessions" :selected-id="selectedId"
          :loading="sessionsLoading" :failed="sessionsFailed" :busy="navigationBusy" :is-generating="id => replies.has(id)" :archive-block="archiveBlock" :delete-blocked="hasRunningOperation"
          :change="changeSession" :remove="remove" @select="select" @create="newChat" @refresh="loadSessions" @archive="archiveOpen = true" />
        <ChatArchiveDialog v-model="archiveOpen" :sessions="archivedSessions" :busy="navigationBusy"
          :restore="id => changeSession(id, { archived: false })" :remove="remove" @view="viewArchive"
          @restored="sessionList?.focusSession($event)" @dismiss="sessionList?.focusArchive()" />
        <section class="ai-chat" aria-label="对话内容">
          <div class="ai-pane-heading">
            <ElButton text :aria-controls="sessionsId" :aria-expanded="!sessionsCollapsed"
              :aria-label="sessionsCollapsed ? '展开会话列表' : '收起会话列表'"
              :title="sessionsCollapsed ? '展开会话列表' : '收起会话列表'" @click="sessionsCollapsed = !sessionsCollapsed">
              <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true">
                <rect x="3" y="4" width="18" height="16" rx="2" /><path d="M9 4v16" />
              </svg>
            </ElButton>
            <ElButton v-if="sessionsCollapsed" text type="primary" :disabled="navigationBusy" @click="newChat">新建对话</ElButton>
            <h1>{{ selectedSession?.title ?? (selectedId ? '对话' : '新对话') }}</h1>
            <span v-if="detailRefreshing" class="ui-text-muted" role="status">正在刷新对话…</span>
            <ElButton v-if="branchNeedsRefresh" :disabled="navigationBusy || sessionsLoading" @click="loadSessions()">
              刷新会话列表
            </ElButton>
            <ElButton v-if="selectedId && !archived && needsRefresh"
              :loading="checking || activityLoading || detailLoading" :disabled="interactionBusy" @click="refreshChat">
              {{ taskFailure === 'submission' ? '核对提交结果' : '刷新对话' }}
            </ElButton>
            <template v-if="archived">
              <span class="ui-text-muted" role="status">已归档 · 只读</span>
              <ElButton ref="restoreButton" type="primary" :disabled="navigationBusy || sessionsLoading || sessionsFailed" @click="restoreCurrent">取消归档</ElButton>
            </template>
          </div>
          <div v-if="branchOrigin && branchOrigin.id === selectedId" class="ai-branch-notice">
            <span class="ui-text-muted" role="status">已从“{{ branchOrigin.sourceTitle }}”创建分支。原对话的计划与任务保留在原会话中。</span>
            <ElButton link type="primary" :disabled="navigationBusy" @click="select(branchOrigin.sourceId)">返回原对话</ElButton>
          </div>
          <div :id="conversationId" ref="conversation" class="ai-conversation" role="log" aria-label="对话消息" aria-live="polite" :aria-busy="detailLoading" tabindex="0" @scroll.passive="updateConversationScroll">
            <div ref="conversationContent" class="ai-conversation-content">
              <p v-if="selectedId && detailLoading && !detail" class="ai-placeholder">正在读取历史…</p>
              <p v-else-if="selectedId && !detailLoaded && !detailLoading" class="ui-load-retry">{{ editingMessage ? '历史刷新失败，当前编辑内容已保留。' : '历史未加载。' }}<ElButton @click="loadDetail(selectedId!)">重试</ElButton></p>
              <!-- 刷新时保留消息和任务卡片，避免滚动区高度坍缩；失败时仍可取消编辑。 -->
              <template v-if="detail && showHistory">
                <template v-for="row in messageRows" :key="row.message.id">
                  <ChatMessageItem
                    :message="row.message"
                    :accepted="(activeTask ?? replacement)?.trigger_message_id?.toString() === row.message.id"
                    :read-only="archived"
                    :result-confirmed="messageResultConfirmed"
                    :actions-disabled="messageActionsDisabled"
                    :retryable="!!row.retryMessage"
                    :editing="editingMessage?.id === row.message.id"
                    :reasoning-content="task?.answer_message_id === row.message.id ? reasoning : transientReasoningByMessage.get(row.message.id)"
                    @edit="editMessage(row.message)"
                    @retry="row.retryMessage && retry(row.retryMessage)"
                    @branch="fork(row.message)"
                  >
                    <template v-if="row.downloadTaskId" #downloads>
                      <ChatInspectionDownloads :key="row.downloadTaskId" :inspection="inspections.get(row.downloadTaskId)!" />
                    </template>
                    <template #editor>
                      <ChatMessageEditor
                        v-model="editDraft"
                        :busy="interactionBusy"
                        :disabled="historyActionsDisabled || editingSourceMissing"
                        :request-error="editRequestError"
                        :refreshing="activityLoading || detailLoading"
                        @submit="submitEdit"
                        @close="closeEditor"
                        @refresh="loadActivity(true)"
                      />
                    </template>
                  </ChatMessageItem>
                  <ChatTaskCard v-for="id in row.inspectionIds" :key="id" :inspection="inspections.get(id)!"
                    :read-only="archived || row.message.role === 'user'" @activity="refreshActivityOnFocus"
                    @report-toggle="updateReportExpansion(id, $event)" />
                </template>
                <ChatMessageItem v-if="activeTask && (reasoning || draftAnswer)" :message="{ role: 'assistant', content: draftAnswer }"
                  :reasoning-content="reasoning" :reasoning-streaming="activeTask.status === 'running'" />
                <template v-if="activeTask">
                  <template v-for="item in activeTask.supplements" :key="item.request_id">
                    <ChatMessageItem :message="{ role: 'user', content: item.content }" />
                    <p v-if="item.status === 'unrelated'" role="status">这条补充与当前问题无关，未采用。</p>
                  </template>
                  <ChatMessageItem v-if="activeTask.input_question" :message="{ role: 'assistant', content: activeTask.input_question }" />
                  <ChatInvestigation :key="activeTask.agent_task_id" :task="activeTask"
                    :busy="interactionBusy || stopping || taskFailed" @resume="resumeTask" />
                </template>
                <template v-if="reply" :key="reply.history.id">
                  <ChatMessageItem :message="{ role: 'user', content: reply.content.trim() }" />
                  <ChatMessageItem v-if="reply.text || reply.reasoning"
                    :message="{ role: 'assistant', content: reply.text }"
                    :reasoning-content="reply.reasoning" :reasoning-streaming="true" />
                </template>
                <template v-for="proposal in displayedProposals" :key="proposal.id">
                  <ChatOperationCard v-if="proposal.kind === 'operation'" :proposal="proposal" :busy="proposalBusy" :read-only="archived"
                    :open="operationDialogId === proposal.id" :visible="visible && pageVisible"
                    @open="openOperationPlan(proposal.id)" @close="operationDialogId === proposal.id && closeOperationPlan()" @closed="operationDialogClosing = false" @decide="decide" />
                  <ChatProposalCard v-else-if="!proposal.task_id" :proposal="proposal" :busy="proposalBusy" :read-only="archived" @decide="decide" />
                  <p v-if="decisionError?.proposalId === proposal.id" class="ui-execution-status ui-execution-notice" data-execution-state="incomplete" role="status">
                    {{ decisionError.message }}
                    <ElButton v-if="proposal.kind === 'operation'" :disabled="interactionBusy" :loading="activityLoading || detailLoading" @click="refreshOperationResults">刷新执行结果</ElButton>
                  </p>
                  <ChatTaskCard
                    v-if="proposal.kind === 'inspection' && proposal.task_id"
                    :key="proposal.task_id"
                    :inspection="inspections.get(proposal.task_id)!"
                    :read-only="archived"
                    @activity="refreshActivityOnFocus"
                    @report-toggle="updateReportExpansion(proposal.id, $event)"
                  />
                </template>
                <p v-if="!detail.messages.length && !displayedProposals.length && operation !== 'send'" class="ai-placeholder">{{ archived ? '暂无消息' : '开始对话' }}</p>
              </template>
              <template v-else-if="!selectedId">
                <p v-if="connectionsLoading && !connectionsLoaded" class="ai-placeholder">正在读取功能模型配置与连接...</p>
                <p v-else-if="!connectionsLoaded" class="ui-load-retry">功能模型配置或连接未加载。<ElButton @click="loadConnections">重试</ElButton></p>
                <p v-else-if="!newChatAvailable" class="ai-placeholder">{{ featureModels?.chat_connection_id === null ? '尚未指定主模型。' : '指定的对话模型连接不存在，请重新配置。' }}<RouterLink to="/settings/models">前往模型配置</RouterLink></p>
                <p v-else class="ai-placeholder">开始对话</p>
              </template>
            </div>
          </div>
          <ul v-if="!archived && attachments.length && !taskInput" class="ai-attachments" aria-label="待发送附件" aria-live="polite">
            <li v-for="(file, index) in attachments" :key="index">
              <span :title="file.name">{{ file.name }}</span>
              <small class="ui-text-muted">{{ Math.ceil(file.size / 1024).toLocaleString() }} KiB</small>
              <ChatMessageActionButton :label="'移除 ' + file.name" :disabled="reading || submitting || !!foreground"
                @click="removeFile(index); composer?.querySelector('textarea')?.focus()">
                <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M6 18 18 6" /></svg>
              </ChatMessageActionButton>
            </li>
          </ul>
          <div ref="composer" class="ai-composer" :class="{ 'ai-composer-readonly': archived }">
            <ElButton v-if="scrolledAway && detailLoaded" class="ai-scroll-latest" :aria-controls="conversationId" @click="returnToLatest">
              <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path d="M12 4v16m-6-6 6 6 6-6" />
              </svg>
              <span>回到最新</span>
            </ElButton>
            <ElInput
              v-if="!archived"
              :id="inputId"
              v-model="input"
              type="textarea"
              :autosize="{ minRows: 2, maxRows: 6 }" resize="none"
              :maxlength="MAX_MESSAGE_LENGTH"
              :show-word-limit="input.length >= MAX_MESSAGE_LENGTH * 0.9"
              :aria-invalid="!!inputError"
              :aria-describedby="inputError ? `${inputId}-error` : undefined"
              :disabled="taskInput ? interactionBusy || taskFailed || stopping : sendDisabled || !!editingMessage"
              name="chat_message"
              autocomplete="off"
              aria-label="运维消息"
              :placeholder="taskInput === 'inputs' ? '回答当前问题…' : taskInput ? '补充线索或调整调查范围…' : attachments.length ? '描述希望分析的内容，或直接发送附件…' : '输入运维问题，或按 / 查看可用操作…'"
              @input="inputError = ''"
              @keydown="handleInputKeydown"
            />
            <span v-if="inputError" :id="inputId + '-error'" hidden>{{ inputError }}</span>
            <div v-if="!archived" class="ai-composer-actions">
              <template v-if="persistentTasks">
                <input ref="picker" type="file" multiple hidden @change="addFiles" />
                <ElDropdown trigger="click" placement="top-start" :disabled="attachmentDisabled" @command="choose">
                  <ElButton text :loading="reading" :disabled="attachmentDisabled" aria-label="添加附件" title="添加附件">
                    <svg v-if="!reading" class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v16M4 12h16" /></svg>
                  </ElButton>
                  <template #dropdown>
                    <ElDropdownMenu class="ai-session-menu">
                      <ElDropdownItem command="document">
                        <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 3h9l5 5v13H5zM14 3v5h5M9 12h6M9 16h4" /></svg>上传文件
                      </ElDropdownItem>
                      <ElDropdownItem command="image">
                        <svg class="ai-message-action-icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2" /><circle cx="9" cy="9" r="2" /><path d="m4 18 5-5 3 3 5-6 4 5" /></svg>上传图片
                      </ElDropdownItem>
                    </ElDropdownMenu>
                  </template>
                </ElDropdown>
              </template>
              <ElButton v-else text aria-label="可用操作" @click="openActions">＋</ElButton>
              <span class="ui-text-muted ui-execution-status" role="status"
                :data-execution-state="operation === 'create' || operation === 'branch' || operation === 'send' || operation === 'decision' ? 'in-progress' : undefined">
                <template v-if="stopping">正在中止...</template>
                <template v-else-if="operation === 'create'">正在创建会话...</template>
                <template v-else-if="operation === 'branch'">正在创建分支…</template>
                <template v-else-if="regeneratingMessageId && (!activeTask || ['queued', 'running'].includes(activeTask.status))">正在重新生成回复…</template>
                <template v-else-if="operation === 'send'">正在接收回复...</template>
                <template v-else-if="operation === 'decision'">{{ decidingKind === 'operation' ? '正在提交运维计划…' : '正在提交巡检计划…' }}</template>
                <template v-else-if="submitting">正在提交…</template>
                <template v-else-if="activity?.running && !activeTask">后台任务尚未结束...</template>
              </span>
              <ElButton v-if="taskInput" type="primary" :disabled="interactionBusy || taskFailed || stopping || !input.trim()" @click="send">
                {{ taskInput === 'inputs' ? '回答' : '补充' }}
              </ElButton>
              <ElButton v-if="canStop || !running"
                :type="running ? 'danger' : 'primary'"
                :circle="running"
                :loading="operation === 'create' || operation === 'branch'"
                :class="{ 'ai-composer-stop': running }"
                :aria-label="running ? (stopping ? '正在中止' : '中止当前会话的回复和后台任务') : '发送'"
                :title="running ? (stopping ? '正在中止' : '中止当前会话的回复和后台任务') : '发送'"
                :disabled="running ? stopping || submitting : sendDisabled || !!editingMessage || (!input.trim() && !attachments.length)"
                @click="running ? stop() : send()"
              >
                <svg v-if="running" class="ai-stop-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                  <rect x="5" y="5" width="14" height="14" rx="1" />
                </svg>
                <template v-else>发送</template>
              </ElButton>
            </div>
          </div>
        </section>
        <ElDialog v-model="actionsOpen" title="可用操作" width="440px" align-center append-to-body destroy-on-close
          @closed="actionsClosed">
          <div class="ai-chat-options">
            <ElButton text @click="actionsOpen = false; newChat()" :disabled="navigationBusy">新建对话</ElButton>
            <ElButton text @click="searchAfterClose = true; actionsOpen = false">搜索会话（Ctrl + K）</ElButton>
          </div>
        </ElDialog>
      </div>
    </main>
</template>
