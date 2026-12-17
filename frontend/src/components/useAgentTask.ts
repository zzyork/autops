import { computed, shallowRef, watch } from 'vue'
import { agentPath, latestTask, observeTask } from '@/api/ai'
import { HttpError, request } from '@/api/http'
import { showRequestError } from '@/components/feedback'
import type { AgentTask } from '@/types/ai'

type Action = 'create' | 'inputs' | 'supplements' | 'resume'
interface Submission { action: Action; requestId: string; taskId?: string; regenerate?: boolean }

// 局域网 HTTP 页面也可使用 getRandomValues，randomUUID 仅在安全上下文可用。
function requestUuid() {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6]! & 15) | 64
  bytes[8] = (bytes[8]! & 63) | 128
  return Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('')
    .replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, '$1-$2-$3-$4-$5')
}

export function useAgentTask(
  session: () => string | null,
  refresh: (id: string) => void,
  onReconciled: (submission: Submission) => void,
) {
  const task = shallowRef<AgentTask>()
  const reasoning = shallowRef('')
  const draftAnswer = shallowRef('')
  const submitting = shallowRef(false)
  const failure = shallowRef<'submission' | 'read'>()
  const failed = computed(() => !!failure.value)
  const checking = shallowRef(false)
  const revision = shallowRef(0)
  const reload = () => revision.value++
  const activeTask = computed(() => task.value && !['completed', 'failed', 'cancelled'].includes(task.value.status)
    ? task.value : undefined)

  async function reconcile(id: string, signal: AbortSignal) {
    const key = 'agent-request:' + id
    const raw = sessionStorage.getItem(key)
    if (!raw) return
    const pending: Submission = JSON.parse(raw)
    if (pending.action === 'create') {
      if (!await latestTask(id, signal, pending.requestId)) throw new HttpError()
    } else {
      const action = pending.action === 'resume' ? 'resume' : 'inputs'
      const path = agentPath(id, pending.taskId) + '?control_action=' + action + '&control_request_id=' + pending.requestId
      const result = await request<AgentTask>(path, { signal })
      if (result.session_id !== id || result.agent_task_id !== pending.taskId || result.control_result?.action !== action
        || result.control_result.request_id !== pending.requestId) throw new HttpError()
    }
    if (signal.aborted || sessionStorage.getItem(key) !== raw) return
    sessionStorage.removeItem(key)
    onReconciled(pending)
    refresh(id)
  }

  watch([session, revision], async ([id], [previous], cleanup) => {
    if (previous !== id) {
      failure.value = undefined
      task.value = undefined
      reasoning.value = ''
      draftAnswer.value = ''
    }
    checking.value = !!id && !submitting.value
    if (!id || submitting.value) return
    const controller = new AbortController()
    const { signal } = controller
    cleanup(() => controller.abort())
    let reconciling = true
    try {
      await reconcile(id, signal)
      reconciling = false
      if (signal.aborted) return
      const initial = await latestTask(id, signal)
      if (signal.aborted) return
      checking.value = false
      failure.value = undefined
      if (!initial) return
      function update(snapshot: AgentTask) {
        if (snapshot.session_id !== id) throw new HttpError()
        const before = task.value
        task.value = snapshot
        if ((before && before.status !== snapshot.status && !activeTask.value)
          || (activeTask.value && (before?.proposal_id !== snapshot.proposal_id || before?.status !== snapshot.status)
            && (snapshot.status.startsWith('waiting_') || snapshot.status === 'paused'))) refresh(snapshot.session_id)
        return !activeTask.value || snapshot.status === 'interrupted'
      }
      if (!update(initial)) {
        await observeTask(initial, signal, update, (kind, text) => {
          if (kind === 'reasoning') reasoning.value += text
          else draftAnswer.value += text
        })
      }
    } catch {
      if (!signal.aborted) {
        draftAnswer.value = ''
        checking.value = false
        failure.value = reconciling ? 'submission' : 'read'
        showRequestError()
      }
    }
  }, { immediate: true })

  async function submit(id: string, action: Action, body: object) {
    const key = 'agent-request:' + id
    if (submitting.value || failed.value) return false
    submitting.value = true
    reload()
    try {
      if (sessionStorage.getItem(key)) throw new HttpError()
      const current = action === 'create' ? undefined : task.value
      if (action !== 'create' && current?.session_id !== id) throw new HttpError()
      const requestId = requestUuid()
      if (!current) {
        draftAnswer.value = ''
        reasoning.value = ''
      }
      const taskId = current?.agent_task_id
      const path = agentPath(id, taskId) + (current ? '/' + action : '')
      const regenerate = action === 'create' && 'mode' in body && body.mode === 'regenerate'
      sessionStorage.setItem(key, JSON.stringify({ requestId, action, taskId, regenerate }))
      const result = await request<AgentTask>(path, { method: 'POST', body: {
        ...body, request_id: requestId, expected_version: current?.version,
      } })
      if (result.session_id !== id || (current && result.agent_task_id !== taskId)
        || (current ? result.control_result?.request_id : result.request_id) !== requestId) throw new HttpError()
      sessionStorage.removeItem(key)
      if (id === session()) task.value = result
      return true
    } catch (error) {
      if (error instanceof HttpError && error.status && [404, 409, 422].includes(error.status)) {
        sessionStorage.removeItem(key)
        if (id === session()) showRequestError()
        return false
      }
      if (id === session()) {
        failure.value = 'submission'
        showRequestError(error)
      }
      return false
    } finally {
      submitting.value = false
      reload()
    }
  }
  return { task, activeTask, reasoning, draftAnswer, submitting, checking, failed, failure, submit, reload }
}
