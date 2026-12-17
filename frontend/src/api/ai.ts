import type { ChatProgressStage, ChatSession, FeatureModelsConfig, MessageBranchInput, MessageRegenerationInput, ModelConnection, ModelConnectionInput, SessionActivity, SessionSummary, SessionUpdate } from '@/types/ai'
import { MAX_OUTPUT_TOKENS, MIN_OUTPUT_TOKENS } from '@/types/ai'
import { get, HttpError, request, streamEvents, streamRequest } from './http'
import type { AgentTask } from '@/types/ai'
import { assertSSHRequestCurrent, ensureSSHIdentities, rememberSSHOperation, withSSHIdentities } from './sshIdentity'
import type { SSHIdentityOptions } from '@/types/sshIdentity'
import type { PageResponse } from '@/types/api'

const connectionPath = (id: number) => `/ai/connections/${encodeURIComponent(id)}`
const sessionPath = (id: string) => `/ai/sessions/${encodeURIComponent(id)}`
const isRecord = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value)
const isErrorCode = (value: unknown): boolean => value === null || typeof value === 'string'
const isResultStatus = (value: unknown): boolean => value === 'queued' || value === 'running'
  || value === 'succeeded' || value === 'failed' || value === 'unknown' || value === 'skipped'

function isOperationExecution(value: unknown): boolean {
  if (value === null) return true
  return isRecord(value) && (value.status === 'interrupted' || value.status !== 'skipped' && isResultStatus(value.status))
    && isErrorCode(value.error_code) && Array.isArray(value.hosts)
    && value.hosts.every((host: unknown) => isRecord(host) && typeof host.id === 'number'
      && typeof host.name === 'string' && typeof host.address === 'string' && isResultStatus(host.status)
      && isErrorCode(host.error_code) && Array.isArray(host.steps)
      && host.steps.every((step: unknown) => isRecord(step) && typeof step.name === 'string'
        && isResultStatus(step.status) && isErrorCode(step.error_code)
        && (step.exit_status === null || typeof step.exit_status === 'number' && Number.isInteger(step.exit_status))
        && typeof step.stdout === 'string' && typeof step.stderr === 'string'))
}

function featureModelsConfig(value: unknown): FeatureModelsConfig {
  if (!isRecord(value) || !('chat_connection_id' in value) || !('inspection_report_connection_id' in value)
    || ![value.chat_connection_id, value.inspection_report_connection_id].every((id) =>
      id === null || typeof id === 'number' && Number.isSafeInteger(id) && id > 0)
    || ![value.chat_max_tokens, value.inspection_report_max_tokens].every((limit) =>
      typeof limit === 'number' && Number.isSafeInteger(limit) && limit >= MIN_OUTPUT_TOKENS && limit <= MAX_OUTPUT_TOKENS)) throw new HttpError()
  return value as unknown as FeatureModelsConfig
}

function isSessionSummary(value: unknown): value is SessionSummary {
  return isRecord(value) && typeof value.id === 'string' && typeof value.title === 'string'
    && typeof value.connection_id === 'number' && typeof value.created_at === 'string'
    && typeof value.updated_at === 'string' && Number.isFinite(Date.parse(value.updated_at))
    && [value.pinned_at, value.archived_at].every((date) => date === null
      || typeof date === 'string' && Number.isFinite(Date.parse(date)))
}

function isChatSession(value: unknown): value is ChatSession {
  if (!isRecord(value) || !isSessionSummary(value) || !Array.isArray(value.messages) || !Array.isArray(value.proposals)
    || !isRecord(value.proposal_message_ids)
    || !Object.values(value.proposal_message_ids).every((messageId) => typeof messageId === 'string')) return false
  if (value.retained_inspections != null && (!isRecord(value.retained_inspections)
    || !Object.values(value.retained_inspections).every(ids => Array.isArray(ids) && ids.every(id => typeof id === 'string')))) return false
  return value.messages.every((message: unknown) => isRecord(message) && typeof message.id === 'string'
    && (message.role === 'user' || message.role === 'assistant') && typeof message.content === 'string'
    && typeof message.created_at === 'string'
    && (message.inspection_download_task_id == null || typeof message.inspection_download_task_id === 'string')
    && (message.task_result == null || message.task_result === 'accepted' || message.task_result === 'cancelled'
      || message.task_result === 'failed' || message.task_result === 'has_results' || message.task_result === 'interrupted')
    && (message.status === 'completed' || message.status === 'failed' || message.status === 'interrupted'))
    && value.proposals.every((proposal: unknown) => isRecord(proposal) && typeof proposal.id === 'string'
      && typeof proposal.name === 'string' && Array.isArray(proposal.hosts)
      && proposal.hosts.every((host: unknown) => isRecord(host) && typeof host.id === 'number'
        && typeof host.version === 'number' && typeof host.name === 'string' && typeof host.address === 'string')
      && Array.isArray(proposal.checks) && proposal.checks.every((check: unknown) =>
        check === 'server_info' || check === 'system_resources' || check === 'service_status' || check === 'network_info'
        || check === 'log_error')
      && (proposal.status === 'pending' || proposal.status === 'confirmed' || proposal.status === 'cancelled')
      && (proposal.task_id === null || typeof proposal.task_id === 'string')
      && Array.isArray(proposal.commands) && proposal.commands.every((command: unknown) => isRecord(command)
        && typeof command.name === 'string' && typeof command.command === 'string'
        && typeof command.timeout_seconds === 'number' && Number.isFinite(command.timeout_seconds) && command.timeout_seconds > 0)
      && isOperationExecution(proposal.execution)
      && (proposal.kind === 'inspection' && proposal.commands.length === 0 && proposal.execution === null
        || proposal.kind === 'operation' && proposal.checks.length === 0 && proposal.task_id === null))
}

function chatSession(value: unknown): ChatSession {
  if (!isChatSession(value)) throw new HttpError()
  return value
}

function sessionActivity(value: unknown): SessionActivity {
  if (!isRecord(value) || typeof value.running !== 'boolean' || typeof value.stopping !== 'boolean'
    || value.stopping && !value.running) {
    throw new HttpError()
  }
  return { running: value.running, stopping: value.stopping }
}

export function agentPath(sessionId: string, taskId?: string) {
  return taskId ? '/ai/agent-tasks/' + encodeURIComponent(taskId) : sessionPath(sessionId) + '/agent-tasks'
}

export async function latestTask(id: string, signal: AbortSignal, requestId?: string) {
  const path = agentPath(id) + (requestId ? '?request_id=' + encodeURIComponent(requestId) : '')
  const page = await request<PageResponse<AgentTask>>(path, { signal })
  const task = page.items[0]
  if (task && (task.session_id !== id || requestId && task.request_id !== requestId)) throw new HttpError()
  return task
}

export async function observeTask(task: AgentTask, signal: AbortSignal,
  update: (task: AgentTask) => boolean, append: (kind: 'token' | 'reasoning', text: string) => void) {
  let cursor = task.last_event_seq
  const path = agentPath(task.session_id, task.agent_task_id) + '/events?after_seq=' + task.last_event_seq
  await streamEvents(path, {
    signal, method: 'GET', connectTimeoutMs: 8000, idleTimeoutMs: 35000,
    async onEvent(kind, payload) {
      if (!isRecord(payload) || payload.agent_task_id !== task.agent_task_id) throw new HttpError()
      if (kind === 'reasoning' || kind === 'token') {
        if (typeof payload.text !== 'string') throw new HttpError()
        if (!signal.aborted) append(kind, payload.text)
        return false
      }
      if (payload.kind !== kind || typeof payload.seq !== 'number' || !Number.isSafeInteger(payload.seq)
        || payload.seq > cursor + 1) throw new HttpError()
      if (payload.seq <= cursor) return false
      const snapshot = await request<AgentTask>(agentPath(task.session_id, task.agent_task_id), { signal })
      if (snapshot.agent_task_id !== task.agent_task_id || snapshot.session_id !== task.session_id
        || snapshot.last_event_seq < payload.seq) throw new HttpError()
      cursor = snapshot.last_event_seq
      return signal.aborted || update(snapshot)
    },
  })
}

export const listConnections = () => get<ModelConnection[]>('/ai/connections')
export const listConnectionsPage = (page: number, pageSize: number) => get<PageResponse<ModelConnection>>(`/ai/connections?page=${page}&page_size=${pageSize}`)
export const getFeatureModels = async () => featureModelsConfig(await get<unknown>('/ai/feature-models'))
export const updateFeatureModels = async (body: FeatureModelsConfig) => featureModelsConfig(await request<unknown>('/ai/feature-models', { method: 'PUT', body }))
export const createConnection = (body: ModelConnectionInput) => request<ModelConnection>('/ai/connections', { method: 'POST', body })
export const updateConnection = (id: number, body: ModelConnectionInput) => request<ModelConnection>(connectionPath(id), { method: 'PUT', body })
export const deleteConnection = (id: number) => request<void>(connectionPath(id), { method: 'DELETE' })
export const testConnection = (id: number) => request<ModelConnection>(`${connectionPath(id)}/test`, { method: 'POST', timeoutMs: 150000 })
export async function listSessions(signal?: AbortSignal): Promise<SessionSummary[]> {
  const result = await request<unknown>('/ai/sessions/management', { signal })
  if (!Array.isArray(result) || !result.every(isSessionSummary)) throw new HttpError()
  return result
}
export async function createSession(): Promise<SessionSummary> {
  const result = await request<unknown>('/ai/sessions', { method: 'POST' })
  if (!isSessionSummary(result)) throw new HttpError()
  return result
}
export async function updateSession(id: string, body: SessionUpdate): Promise<SessionSummary> {
  const result = await request<unknown>(sessionPath(id), { method: 'PATCH', body })
  if (!isSessionSummary(result) || result.id !== id
    || body.title !== undefined && result.title !== body.title
    || body.pinned !== undefined && (result.pinned_at !== null) !== body.pinned
    || body.archived !== undefined && ((result.archived_at !== null) !== body.archived || result.pinned_at !== null)) throw new HttpError()
  return result
}
export const getSession = async (id: string, signal?: AbortSignal) => chatSession(await request<unknown>(sessionPath(id), { signal }))
export const getSessionActivity = async (id: string, signal: AbortSignal) => sessionActivity(await request<unknown>(`${sessionPath(id)}/activity`, { signal }))
export const stopSession = async (id: string, signal: AbortSignal) => sessionActivity(await request<unknown>(`${sessionPath(id)}/stop`, { method: 'POST', signal }))
export const deleteSession = (id: string) => request<void>(sessionPath(id), { method: 'DELETE' })
export async function createMessageBranch(id: string, messageId: string, body: MessageBranchInput, signal: AbortSignal): Promise<ChatSession> {
  const result = await request<unknown>(`${sessionPath(id)}/messages/${encodeURIComponent(messageId)}/branches`, { method: 'POST', body, signal })
  if (!isChatSession(result) || result.id === id) throw new HttpError()
  return result
}
export async function registerOperation(id: string): Promise<string> {
  const result = await request<unknown>(`${sessionPath(id)}/operations`, { method: 'POST' })
  if (!isRecord(result) || typeof result.operation_id !== 'string'
    || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(result.operation_id)) {
    throw new HttpError()
  }
  return result.operation_id
}
export const releaseOperation = (sessionId: string, operationId: string) => request<void>(`${sessionPath(sessionId)}/operations/${encodeURIComponent(operationId)}`, { method: 'DELETE' })

type RegisteredOperationOptions = SSHIdentityOptions & {
  onRegister?: (pending: Promise<string>) => void
  onSubmit?: () => void
}

export async function withRegisteredOperation<T>(sessionId: string, submit: (operationId: string) => Promise<T>, options: RegisteredOperationOptions = {}): Promise<T> {
  assertSSHRequestCurrent(options)
  // 登记与释放不绑定页面取消信号，以便取得已接受的登记并完成针对性清理。
  const pending = registerOperation(sessionId)
  options.onRegister?.(pending)
  const operationId = await pending
  let submitted = false
  try {
    assertSSHRequestCurrent(options)
    options.onSubmit?.()
    submitted = true
    return await submit(operationId)
  } finally {
    // 提交发出后结果可能未知，不能把请求失败当作未执行来清理。
    if (!submitted) await releaseOperation(sessionId, operationId)
  }
}

export async function decideProposal(sessionId: string, proposalId: string, approve: boolean, options: RegisteredOperationOptions = {}) {
  const failedHostIds: number[] = []
  const execute = () => withRegisteredOperation(sessionId, async (operationId) =>
    chatSession(await request<unknown>(`${sessionPath(sessionId)}/proposals/${encodeURIComponent(proposalId)}/decision`, {
      method: 'POST', timeoutMs: 120000, signal: options.signal,
      body: { approve, operation_id: operationId, ssh_failed_host_ids: failedHostIds.length ? failedHostIds : undefined },
    })), options)
  if (!approve) return execute()
  const session = await getSession(sessionId, options.signal)
  const proposal = session.proposals.find((item) => item.id === proposalId)
  if (!proposal) throw new HttpError()
  const targets = proposal.hosts.map(host => ({ target_type: 'host' as const, target_id: host.id, version: host.version }))
  if (proposal.kind === 'operation') return withSSHIdentities(targets, execute, options)
  await ensureSSHIdentities(targets, { ...options, onInspectionConnectionFailure: id => failedHostIds.push(id) })
  const result = await execute()
  const taskId = result.proposals.find((item) => item.id === proposalId)?.task_id
  if (taskId) rememberSSHOperation(taskId)
  return result
}
type ChatStreamCallbacks = {
  onToken: (text: string) => void
  onReasoning: (text: string) => void
  onProgress?: (stage: ChatProgressStage) => void
}

function isChatProgressStage(value: string): value is ChatProgressStage {
  return value === 'model' || value === 'answer' || value === 'query_assets' || value === 'prepare_inspection'
    || value === 'execute_readonly' || value === 'prepare_operation' || value === 'read_inspection'
    || value === 'read_readonly' || value === 'read_operation'
}

function chatStreamCallbacks(callbacks: ChatStreamCallbacks) {
  return {
    ...callbacks,
    onProgress: (stage: string) => {
      if (!isChatProgressStage(stage)) throw new HttpError()
      callbacks.onProgress?.(stage)
    },
  }
}

export const sendMessage = (id: string, content: string, signal: AbortSignal, callbacks: ChatStreamCallbacks, operationId?: string) => streamRequest<ChatSession>(`${sessionPath(id)}/messages`, { body: { content, operation_id: operationId }, signal, timeoutMs: 300000, ...chatStreamCallbacks(callbacks), validateResult: isChatSession })
export const regenerateMessage = (id: string, messageId: string, body: MessageRegenerationInput, signal: AbortSignal, callbacks: ChatStreamCallbacks) => streamRequest<ChatSession>(`${sessionPath(id)}/messages/${encodeURIComponent(messageId)}/regenerate`, {
  body, signal, timeoutMs: 300000, ...chatStreamCallbacks(callbacks),
  validateResult: (value): value is ChatSession => isChatSession(value) && value.id === id,
})
