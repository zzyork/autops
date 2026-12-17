import type { SSHIdentityTarget } from '@/types/sshIdentity'

const baseUrl = (import.meta.env.VITE_API_BASE_URL || '/api/v1').replace(/\/$/, '')

export const SYSTEM_ERROR_MESSAGE = '当前服务异常，请稍后再试/联系管理员或开发者'

export class HttpError extends Error {
  constructor(readonly status?: number) {
    super(SYSTEM_ERROR_MESSAGE)
    this.name = 'HttpError'
  }
}

interface RequestOptions { method?: string; body?: unknown; timeoutMs?: number; signal?: AbortSignal }

export class RequestCancelledError extends Error {
  constructor() { super('操作已取消'); this.name = 'RequestCancelledError' }
}
export class SSHIdentityRequiredError extends HttpError {
  constructor(readonly target: SSHIdentityTarget) { super(); this.name = 'SSHIdentityRequiredError' }
}

const SSH_CONNECTION_FAILURE_REASONS = {
  timeout: '连接超时，请检查网络、SSH 端口和防火墙',
  dns: '服务器地址解析失败，请检查地址和 DNS 配置',
  connection_refused: 'SSH 连接被拒绝，请检查端口和 SSH 服务是否启动',
  network_unreachable: '服务器网络不可达，请检查网络和路由',
  connection: '无法建立 SSH 连接，请检查网络、地址、端口和 SSH 服务',
  authentication: 'SSH 身份认证失败，请检查登录凭据',
  configuration: 'SSH 连接配置或凭据不可用，请检查资产配置',
}
type SSHConnectionFailureReason = keyof typeof SSH_CONNECTION_FAILURE_REASONS

export class SSHConnectionFailedError extends HttpError {
  constructor(readonly target: SSHIdentityTarget, readonly stage: 'target' | 'jump_host', reason: SSHConnectionFailureReason) {
    super()
    this.name = 'SSHConnectionFailedError'
    const stageLabel = stage === 'jump_host' ? '经跳板机建立 SSH 连接失败' : '目标服务器 SSH 连接失败'
    this.message = `${stageLabel}：${SSH_CONNECTION_FAILURE_REASONS[reason]}。`
  }
}

function identityTarget(value: unknown): SSHIdentityTarget | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const item = value as Record<string, unknown>
  if (item.target_type !== 'host' && item.target_type !== 'jump_host') return null
  if (typeof item.target_id !== 'number' || !Number.isSafeInteger(item.target_id) || item.target_id <= 0) return null
  return { target_type: item.target_type, target_id: item.target_id }
}

function requestSignal(options: RequestOptions): AbortSignal {
  const timeout = AbortSignal.timeout(options.timeoutMs ?? 8000)
  return options.signal ? AbortSignal.any([timeout, options.signal]) : timeout
}

async function sendRequest(path: string, options: RequestOptions, accept: string): Promise<Response> {
  let response: Response
  try {
    response = await fetch(`${baseUrl}${path}`, {
      method: options.method || 'GET',
      headers: {
        Accept: accept,
        ...(options.body === undefined ? {} : { 'Content-Type': 'application/json' }),
      },
      ...(options.body === undefined ? {} : { body: JSON.stringify(options.body) }),
      signal: requestSignal(options),
    })
  } catch {
    if (options.signal?.aborted) throw new RequestCancelledError()
    throw new HttpError()
  }
  if (!response.ok) {
    if (response.status === 409 || response.status === 502 || response.status === 504) {
      let payload: unknown
      try { payload = await response.json() } catch { throw new HttpError() }
      if (payload && typeof payload === 'object' && 'detail' in payload) {
        const detail = payload.detail
        if (detail && typeof detail === 'object' && 'code' in detail && detail.code === 'ssh_identity_required' && 'target' in detail) {
          const target = identityTarget(detail.target)
          if (target) throw new SSHIdentityRequiredError(target)
        }
        if (detail && typeof detail === 'object' && 'code' in detail && detail.code === 'ssh_connection_failed'
          && 'target' in detail && 'stage' in detail && (detail.stage === 'target' || detail.stage === 'jump_host')
          && 'reason' in detail && typeof detail.reason === 'string'
          && Object.prototype.hasOwnProperty.call(SSH_CONNECTION_FAILURE_REASONS, detail.reason)) {
          const target = identityTarget(detail.target)
          if (target) throw new SSHConnectionFailedError(target, detail.stage, detail.reason as SSHConnectionFailureReason)
        }
      }
    }
    throw new HttpError(response.status)
  }
  return response
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await sendRequest(path, options, 'application/json')
  if (response.status === 204) return undefined as T
  try {
    return await response.json() as T
  } catch {
    throw new HttpError()
  }
}

export const get = <T>(path: string) => request<T>(path)

export async function getBlob(path: string, mediaType: string): Promise<Blob> {
  const response = await sendRequest(path, {}, mediaType)
  if (response.headers.get('content-type')?.split(';')[0]?.trim().toLowerCase() !== mediaType) throw new HttpError()
  try {
    return await response.blob()
  } catch {
    throw new HttpError()
  }
}

export async function streamEvents(path: string, options: RequestOptions & {
  connectTimeoutMs: number; idleTimeoutMs: number; totalTimeoutMs?: number; onEvent: (event: string, payload: unknown) => boolean | Promise<boolean>
}): Promise<void> {
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined
  const controller = new AbortController()
  const signal = options.signal ? AbortSignal.any([controller.signal, options.signal]) : controller.signal
  let timer: ReturnType<typeof setTimeout> | undefined
  const totalTimer = options.totalTimeoutMs === undefined ? undefined : setTimeout(() => controller.abort(), options.totalTimeoutMs)
  const timeout = (ms: number) => { clearTimeout(timer); timer = setTimeout(() => controller.abort(), ms) }
  try {
    timeout(options.connectTimeoutMs)
    const response = await fetch(`${baseUrl}${path}`, {
      method: options.method ?? 'POST',
      headers: { Accept: 'text/event-stream', ...(options.body === undefined ? {} : { 'Content-Type': 'application/json' }) },
      ...(options.body === undefined ? {} : { body: JSON.stringify(options.body) }),
      signal,
    })
    if (!response.ok || !response.body || !response.headers.get('content-type')?.toLowerCase().includes('text/event-stream')) throw new HttpError()
    reader = response.body.getReader()
    const decoder = new TextDecoder('utf-8', { fatal: true })
    let buffer = ''
    let event = ''
    let data: string[] = []
    let completed = false
    const dispatch = async () => {
      if (!event && !data.length) return
      if (!event || !data.length) throw new HttpError()
      let payload: unknown
      try { payload = JSON.parse(data.join('\n')) } catch { throw new HttpError() }
      completed = await options.onEvent(event, payload)
      event = ''
      data = []
    }
    while (!completed) {
      timeout(options.idleTimeoutMs)
      const chunk = await reader.read()
      if (chunk.done) break
      timeout(options.idleTimeoutMs)
      buffer += decoder.decode(chunk.value, { stream: !chunk.done })
      let index = 0
      while (index < buffer.length) {
        const end = buffer.slice(index).search(/[\r\n]/)
        if (end < 0) break
        const position = index + end
        if (buffer[position] === '\r' && position === buffer.length - 1 && !chunk.done) break
        const line = buffer.slice(index, position)
        index = position + (buffer[position] === '\r' && buffer[position + 1] === '\n' ? 2 : 1)
        if (!line) await dispatch()
        else if (line.startsWith('event:')) event = line.slice(6).trimStart()
        else if (line.startsWith('data:')) data.push(line.slice(5).trimStart())
        else if (!line.startsWith(':') && !line.startsWith('id:') && !line.startsWith('retry:')) throw new HttpError()
        if (completed) break
      }
      buffer = buffer.slice(index)
    }
    if (!completed) throw new HttpError()
  } catch (error) {
    if (options.signal?.aborted) throw new RequestCancelledError()
    throw new HttpError()
  } finally {
    clearTimeout(timer)
    clearTimeout(totalTimer)
    controller.abort()
    if (reader) void reader.cancel().catch(() => undefined)
  }
}

export async function streamRequest<T>(path: string, options: RequestOptions & {
  onToken: (text: string) => void
  onReasoning: (text: string) => void
  onProgress: (stage: string) => void
  validateResult: (value: unknown) => value is T
}): Promise<T> {
  let result: T | undefined
  await streamEvents(path, { ...options, method: options.method ?? 'POST', connectTimeoutMs: options.timeoutMs ?? 8000,
    idleTimeoutMs: options.timeoutMs ?? 8000, totalTimeoutMs: options.timeoutMs ?? 8000, onEvent: (event, payload) => {
      if (!payload || typeof payload !== 'object' || Array.isArray(payload)) throw new HttpError()
      const value = payload as Record<string, unknown>
      if (event === 'token' && typeof value.text === 'string') { options.onToken(value.text); return false }
      if (event === 'reasoning' && typeof value.text === 'string') { options.onReasoning(value.text); return false }
      if (event === 'progress' && typeof value.stage === 'string') { options.onProgress(value.stage); return false }
      if (event === 'done' && options.validateResult(value.session)) { result = value.session; return true }
      throw new HttpError()
    } })
  if (result === undefined) throw new HttpError()
  return result
}
