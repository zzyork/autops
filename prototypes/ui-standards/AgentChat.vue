<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ElButton, ElInput, ElTag } from 'element-plus'
import ChatMessageItem from '../../frontend/src/components/ChatMessageItem.vue'
import ChatOperationCard from '../../frontend/src/components/ChatOperationCard.vue'
import DisclosurePanel from '../../frontend/src/components/DisclosurePanel.vue'
import FieldError from '../../frontend/src/components/FieldError.vue'
import AgentResourceFields from './AgentResourceFields.vue'
import type { ResourceDraft, ResourceErrors } from './AgentResourceFields.vue'
import type { InspectionProposal } from '../../frontend/src/types/ai'

type State = 'idle' | 'queued' | 'running' | 'input' | 'approval' | 'external' | 'draining' | 'paused' | 'interrupted' | 'stopping' | 'cancelled' | 'completed' | 'failed'
type Observation = 'live' | 'disconnected' | 'loading' | 'snapshot' | 'failed' | 'submit_unknown'
type Limits = { seconds: number | null; tokens: number | null }
type Sample = 'new' | 'running' | 'clarification' | 'approval' | 'waiting' | 'token' | 'draining' | 'unknown' | 'paused_plan' | 'restart' | 'disconnected' | 'submit_unknown' | 'completed' | 'error'
const question = '检查生产应用主机的日志目录和磁盘占用。如需创建归档目录，先准备计划，经我确认后执行，再核实目录权限。'
const samples: { value: Sample; label: string }[] = [
  { value: 'new', label: '发送前设置' }, { value: 'running', label: '调查进行中' },
  { value: 'clarification', label: '需要补充' }, { value: 'approval', label: '计划待批准' },
  { value: 'waiting', label: '等待独立执行' }, { value: 'token', label: 'Token 达额暂停' },
  { value: 'draining', label: '时长达额收尾' }, { value: 'unknown', label: '用量未知' },
  { value: 'paused_plan', label: '暂停且有待批准计划' }, { value: 'restart', label: '重启中断' },
  { value: 'disconnected', label: '查看断开' }, { value: 'submit_unknown', label: '提交结果未知' },
  { value: 'completed', label: '结束但部分达成' }, { value: 'error', label: '服务异常' },
]
const sample = ref<Sample>('new')
const state = ref<State>('idle')
const observedState = ref<State>('idle')
const observation = ref<Observation>('live')
const session = ref<'current' | 'history'>('current')
const input = ref(question)
const sent = ref(question)
const clarification = ref('')
const clarificationAnswer = ref('')
const messageError = ref('')
const clarificationError = ref('')
const resourceErrors = ref<ResourceErrors>({})
const limits = ref<Limits>({ seconds: null, tokens: null })
const usedSeconds = ref(82)
const usedTokens = ref(12840)
const tokensComplete = ref(true)
const timeComplete = ref(true)
const plan = ref<InspectionProposal | null>(null)
const observedPlan = ref<InspectionProposal | null>(null)
const observedUsage = ref({ seconds: 0, tokens: 0, tokensComplete: true, timeComplete: true })
const observedLimits = ref<Limits>({ seconds: null, tokens: null })
const planOpen = ref(false)
const usageOpen = ref(false)
const taskArea = ref<HTMLElement>()
const composer = ref<HTMLElement>()
const resourceArea = ref<HTMLElement>()
const clarificationArea = ref<HTMLElement>()
const emptyDraft = (): ResourceDraft => ({ secondsEnabled: false, seconds: '', tokensEnabled: false, tokens: '' })
const draft = ref<ResourceDraft>(emptyDraft())
const adjustment = ref<ResourceDraft>(emptyDraft())
const displayState = computed(() => observedState.value)
const ended = computed(() => ['idle', 'completed', 'cancelled', 'failed'].includes(state.value))
const mayAct = computed(() => session.value === 'current' && ['live', 'snapshot'].includes(observation.value))
const maySend = computed(() => mayAct.value && ended.value)
const mayStop = computed(() => mayAct.value && !ended.value && state.value !== 'stopping')
const limitLabel = computed(() => [observedLimits.value.seconds === null ? '时长不限' : `活跃时长 ${number(observedLimits.value.seconds)} 秒`,
  observedLimits.value.tokens === null ? 'Token 不限' : `${number(observedLimits.value.tokens)} Token`].join(' · '))
const compactUsage = computed(() => `${observedUsage.value.tokensComplete ? '已用' : '已知至少'} ${number(observedUsage.value.tokens)} Token · ${observedUsage.value.seconds} 秒`)
const blockedTokens = computed(() => limits.value.tokens !== null && (!tokensComplete.value || usedTokens.value >= limits.value.tokens))
const blockedTime = computed(() => limits.value.seconds !== null && (!timeComplete.value || usedSeconds.value >= limits.value.seconds))
const labels: Record<State, string> = {
  idle: '开始对话', queued: '已接受，等待处理', running: '正在核对日志目录', input: '需要补充范围',
  approval: '等待你确认计划', external: '正在执行已确认计划', draining: '已停止新工作，正在收尾',
  paused: '已暂停，等待资源决定', interrupted: '任务已中断', stopping: '正在中止',
  cancelled: '已中止', completed: '本次分析已结束 · 部分达成', failed: '未能完成答复',
}
const tone = computed(() => {
  if (['paused', 'draining', 'interrupted', 'stopping', 'cancelled'].includes(displayState.value)) return 'aborted'
  if (['failed', 'completed'].includes(displayState.value)) return 'incomplete'
  return 'in-progress'
})
const finalAnswer = computed(() => {
  if (observedPlan.value?.status === 'cancelled') return '创建归档目录的计划已拒绝，未执行该计划。已有记录显示应用日志占用较高；本次未完成目录准备和后续权限核实。'
  if (observedPlan.value?.status === 'confirmed') return '归档目录已按确认计划创建，并完成权限核实。日志保留周期尚未确定，日志轮转配置尚未完成，不能据此判断磁盘告警已解除。'
  return '已核对日志目录和磁盘占用，应用日志是当前的主要占用来源。目录权限尚未完整核实，本次结论只覆盖已取得的证据，未执行修改。'
})

function number(value: number): string { return new Intl.NumberFormat('zh-CN').format(value) }
function updateState(value: State, controlAccepted = false): void {
  state.value = value
  // 控制提交的接受结果更新快照；读取它不等于自动恢复进展订阅。
  if (session.value === 'current' && (observation.value === 'live' || controlAccepted)) captureSnapshot()
}
function captureSnapshot(): void {
  observedState.value = state.value
  observedPlan.value = plan.value
  observedLimits.value = { ...limits.value }
  observedUsage.value = { seconds: usedSeconds.value, tokens: usedTokens.value,
    tokensComplete: tokensComplete.value, timeComplete: timeComplete.value }
}
function draftFromLimits(): ResourceDraft {
  return { secondsEnabled: limits.value.seconds !== null, seconds: limits.value.seconds?.toString() ?? '',
    tokensEnabled: limits.value.tokens !== null, tokens: limits.value.tokens?.toString() ?? '' }
}
function examplePlan(): InspectionProposal {
  return { id: 'demo-plan', kind: 'operation', name: '创建应用日志归档目录',
    hosts: [{ id: 1, version: 1, name: 'app-prod-01', address: '生产跳板机 (10.24.0.5:22) → 10.24.1.11:22' }],
    checks: [], status: 'pending', task_id: null, execution: null,
    commands: [{ name: '创建归档目录', command: 'sudo -n mkdir -p /var/log/app/archive', timeout_seconds: 30 },
      { name: '核对目录权限', command: 'ls -ld /var/log/app/archive', timeout_seconds: 30 }] }
}
function loadSample(): void {
  session.value = 'current'; observation.value = 'live'; plan.value = null; planOpen.value = false
  usageOpen.value = false
  messageError.value = ''; clarificationError.value = ''; resourceErrors.value = {}
  clarification.value = ''; clarificationAnswer.value = ''; input.value = question; sent.value = question
  tokensComplete.value = true; timeComplete.value = true; usedTokens.value = 12840; usedSeconds.value = 82
  limits.value = { seconds: null, tokens: null }; draft.value = emptyDraft()
  const states: Record<Sample, State> = { new: 'idle', running: 'running', clarification: 'input', approval: 'approval',
    waiting: 'external', token: 'paused', draining: 'draining', unknown: 'paused', paused_plan: 'paused',
    restart: 'interrupted', disconnected: 'running', submit_unknown: 'queued', completed: 'completed', error: 'failed' }
  if (['approval', 'waiting', 'paused_plan'].includes(sample.value)) plan.value = examplePlan()
  if (sample.value === 'waiting' && plan.value) plan.value = { ...plan.value, status: 'confirmed', execution: { status: 'running', error_code: null, hosts: [] } }
  if (['token', 'unknown', 'paused_plan'].includes(sample.value)) limits.value.tokens = 12000
  if (sample.value === 'draining') { limits.value.seconds = 80; usedSeconds.value = 84 }
  if (sample.value === 'unknown') { usedTokens.value = 6000; tokensComplete.value = false }
  if (sample.value === 'restart') { limits.value.seconds = 120; timeComplete.value = false }
  state.value = observedState.value = states[sample.value]
  captureSnapshot()
  if (sample.value === 'disconnected') observation.value = 'disconnected'
  if (sample.value === 'submit_unknown') observation.value = 'submit_unknown'
  adjustment.value = draftFromLimits()
}
function validateResources(value: ResourceDraft, resuming: boolean): Limits | null {
  const errors: ResourceErrors = {}
  function parse(key: 'seconds' | 'tokens', enabled: boolean, maximum: number): number | null {
    if (!enabled) return null
    const raw = value[key].trim()
    const amount = Number(raw)
    if (!/^[1-9]\d*$/.test(raw) || !Number.isSafeInteger(amount) || amount > maximum) {
      errors[key] = `请输入 1 至 ${number(maximum)} 的整数。`; return null
    }
    if (resuming) {
      const complete = key === 'seconds' ? timeComplete.value : tokensComplete.value
      const settled = key === 'seconds' ? usedSeconds.value : usedTokens.value
      if (!complete) errors[key] = '本项用量不完整，请关闭此限制后继续。'
      else if (amount <= settled) errors[key] = `新上限须高于已用 ${number(settled)}${key === 'seconds' ? ' 秒' : ' Token'}，也可关闭本项限制。`
    }
    return amount
  }
  const result = { seconds: parse('seconds', value.secondsEnabled, 2147483647), tokens: parse('tokens', value.tokensEnabled, Number.MAX_SAFE_INTEGER) }
  resourceErrors.value = errors
  if (Object.keys(errors).length) {
    if (resuming) nextTick(() => resourceArea.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus())
    return null
  }
  return result
}
function send(): void {
  if (!maySend.value) return
  if (!input.value.trim()) {
    messageError.value = '请输入运维问题。'
    nextTick(() => composer.value?.querySelector('textarea')?.focus()); return
  }
  const policy = validateResources(draft.value, false)
  if (!policy) {
    usageOpen.value = true
    nextTick(() => composer.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus())
    return
  }
  limits.value = policy; adjustment.value = draftFromLimits(); sent.value = input.value.trim(); input.value = ''
  plan.value = null; clarificationAnswer.value = ''; usedTokens.value = 0; usedSeconds.value = 0
  tokensComplete.value = true; timeComplete.value = true; updateState('queued', true)
}
function reply(): void {
  if (!mayAct.value || state.value !== 'input') return
  if (!clarification.value.trim()) {
    clarificationError.value = '请补充本次检查范围。'
    nextTick(() => clarificationArea.value?.querySelector('textarea')?.focus()); return
  }
  clarificationAnswer.value = clarification.value.trim(); clarification.value = ''; clarificationError.value = ''
  updateState('running', true); focusTask()
}
function resume(): void {
  if (!mayAct.value || !['paused', 'interrupted'].includes(state.value)) return
  const policy = validateResources(adjustment.value, true)
  if (!policy) return
  limits.value = policy
  resourceErrors.value = {}; usageOpen.value = false
  const next = plan.value?.status === 'pending' ? 'approval' : plan.value?.execution?.status === 'running' ? 'external' : 'running'
  updateState(next, true); focusTask()
}
function closeTokenLimit(): void {
  adjustment.value = { ...adjustment.value, tokensEnabled: false }; resume()
}
function decide(_id: string, approve: boolean): void {
  if (!mayAct.value || !plan.value || plan.value.status !== 'pending') return
  plan.value = { ...plan.value, status: approve ? 'confirmed' : 'cancelled',
    execution: approve ? { status: 'running', error_code: null, hosts: [] } : null }
  if (state.value !== 'paused') updateState(approve ? 'external' : 'running', true)
  else captureSnapshot()
  focusTask()
}
function stop(): void {
  if (mayStop.value) { updateState('stopping', true); focusTask() }
}
function focusTask(): void { nextTick(() => taskArea.value?.focus({ preventScroll: true })) }
function navigate(value: 'current' | 'history'): void {
  if (value === session.value) return
  planOpen.value = false; session.value = value
  if (value === 'history') observation.value = 'disconnected'
  else observation.value = 'loading'
}
function readSnapshot(): void {
  captureSnapshot(); adjustment.value = draftFromLimits(); observation.value = 'snapshot'
}
function continueViewing(): void { readSnapshot(); observation.value = 'live' }
function simulateAdvance(): void {
  if (observation.value === 'loading') { readSnapshot(); return }
  if (state.value === 'queued') { usedSeconds.value = 12; usedTokens.value = 2400; updateState('running') }
  else if (state.value === 'running') updateState('completed')
  else if (state.value === 'external') {
    if (plan.value) plan.value = { ...plan.value, execution: { status: 'succeeded', error_code: null,
      hosts: [{ id: 1, name: plan.value.hosts[0].name, address: plan.value.hosts[0].address, status: 'succeeded', error_code: null,
        steps: plan.value.commands.map(command => ({ name: command.name, status: 'succeeded', exit_status: 0, error_code: null, stdout: '', stderr: '' })) }] } }
    updateState('running')
  } else if (state.value === 'draining') { updateState('paused'); adjustment.value = draftFromLimits() }
  else if (state.value === 'stopping') updateState('cancelled')
}
function inputKeydown(event: KeyboardEvent): void {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && event.keyCode !== 229) { event.preventDefault(); send() }
}
function usagePanelKeydown(event: KeyboardEvent): void {
  if (!event.shiftKey || event.key !== 'Tab') return
  const target = event.target
  if (!(target instanceof HTMLElement) || !target.closest('.ui-disclosure-toggle')) return
  usageOpen.value = false
  const messageField = composer.value?.querySelector<HTMLTextAreaElement>('textarea')
  if (!messageField || messageField.disabled) return
  event.preventDefault()
  nextTick(() => messageField.focus())
}
loadSample()
</script>

<template>
  <div class="prototype-page">
    <header class="review-tools" aria-label="原型演示控制">
      <div><strong>对话任务交互原型 · 待确认</strong><p class="ui-text-muted">固定示例数据，仅演示操作与状态；不连接模型或主机。</p></div>
      <label class="sample-select">演示场景 <select v-model="sample" name="demo_scene" @change="loadSample"><option v-for="item in samples" :key="item.value" :value="item.value">{{ item.label }}</option></select></label>
      <ElButton @click="loadSample">重置示例</ElButton>
      <ElButton :disabled="!['queued', 'running', 'external', 'draining', 'stopping'].includes(state) && observation !== 'loading'" @click="simulateAdvance">推进演示状态</ElButton>
      <ElButton :disabled="session !== 'current' || ended || observation !== 'live'" @click="observation = 'disconnected'">模拟查看断开</ElButton>
      <ElButton :disabled="session !== 'current' || displayState === 'idle'" @click="observation = 'failed'">模拟读取失败</ElButton>
    </header>
    <div class="demo-shell">
      <header class="demo-topbar"><span class="demo-brand"><span class="brand-mark">A</span>autops</span><span>智能运维工作台</span></header>
      <aside class="demo-nav" aria-label="系统导航示意">
        <strong>工作台</strong><span class="demo-nav-active">AI 对话</span><span>资产管理</span><span>主机巡检</span><span>模型配置</span>
      </aside>
      <div class="demo-content">
        <div class="demo-tabs"><strong>AI 对话</strong></div>
        <main class="demo-main">
          <div class="ai-workspace">
            <aside class="ai-sessions" aria-label="会话列表">
              <div class="ai-pane-heading"><strong>会话</strong><ElButton :disabled="!ended" @click="sample = 'new'; loadSample()">新建对话</ElButton></div>
              <div class="ai-session-scroll">
                <div class="ai-session-row" :class="{ active: session === 'current' }"><button class="ai-session-select" type="button" :aria-current="session === 'current' ? 'true' : undefined" @click="navigate('current')"><strong>生产应用日志目录调查</strong><small>今天 · 当前会话</small></button></div>
                <div class="ai-session-row" :class="{ active: session === 'history' }"><button class="ai-session-select" type="button" :aria-current="session === 'history' ? 'true' : undefined" @click="navigate('history')"><strong>上周的主机负载分析</strong><small>已结束</small></button></div>
              </div>
            </aside>
            <section class="ai-chat" aria-label="对话内容">
              <div class="ai-pane-heading"><strong>{{ session === 'current' ? '生产应用日志目录调查' : '上周的主机负载分析' }}</strong></div>
              <div class="ai-conversation" tabindex="0" aria-label="对话消息">
                <div v-if="session === 'history'" class="ai-conversation-content">
                  <ChatMessageItem :message="{ role: 'user', content: '上周的负载升高是什么原因？' }" />
                  <ChatMessageItem :message="{ role: 'assistant', content: '现有记录显示负载升高与批处理时间重叠。这是当时的分析，不能代替当前主机状态。' }" />
                  <p class="ui-text-muted">当前任务仍保留在“生产应用日志目录调查”会话中。</p>
                  <ElButton class="return-button" @click="navigate('current')">返回当前会话</ElButton>
                </div>
                <div v-else class="ai-conversation-content">
                  <p v-if="displayState === 'idle'" class="ai-placeholder">说明目标、主机范围和需要核实的结果。</p>
                  <ChatMessageItem v-else :message="{ role: 'user', content: sent }" />
                  <div v-if="observation === 'submit_unknown'" class="observation-notice">
                    <strong>提交结果待核对</strong><p>先核对这次提交是否已接受，再继续操作。</p>
                    <ElButton @click="readSnapshot">核对提交结果</ElButton>
                  </div>
                  <div v-else-if="observation === 'loading'" class="observation-notice" role="status">正在读取任务最新状态…</div>
                  <div v-else-if="observation === 'failed'" class="observation-notice">
                    <p>当前服务异常，请稍后再试/联系管理员或开发者</p><ElButton @click="readSnapshot">重新读取状态</ElButton>
                  </div>
                  <div v-else-if="observation === 'disconnected'" class="observation-notice">
                    <strong>当前查看已断开</strong><p>任务不会因此中止，以下是上次取得的状态。</p><ElButton @click="readSnapshot">读取最新状态</ElButton>
                  </div>
                  <div v-else-if="observation === 'snapshot' && !ended" class="observation-notice">
                    <p>状态已更新。</p><ElButton @click="continueViewing">继续查看进展</ElButton>
                  </div>
                  <template v-if="displayState !== 'idle' && !['loading', 'failed', 'submit_unknown'].includes(observation)">
                    <ChatMessageItem v-if="displayState === 'completed'" :message="{ role: 'assistant', content: finalAnswer }" />
                    <template v-else-if="clarificationAnswer">
                      <ChatMessageItem :message="{ role: 'assistant', content: '本次检查 app-prod-01，还是生产组中的全部应用主机？' }" />
                      <ChatMessageItem :message="{ role: 'user', content: clarificationAnswer }" />
                    </template>
                    <section ref="taskArea" class="task-inline" tabindex="-1" aria-label="当前任务状态与操作">
                      <div class="task-heading"><span class="ui-execution-status" :data-execution-state="tone" role="status">{{ labels[displayState] }}</span><ElButton v-if="mayStop" type="danger" plain @click="stop">中止任务</ElButton></div>
                      <p v-if="displayState === 'running'" class="ui-text-muted">已核对 2 / 3 项相关证据；正在核对目录权限。</p>
                      <p v-if="displayState === 'draining'">活跃时长已达到 {{ limits.seconds }} 秒。正在保存已发出检查的结果，收尾结束后才可调整并继续。</p>
                      <p v-if="displayState === 'stopping'">已登记中止，正在等待在途工作结束；不代表远端操作已回滚。</p>
                      <p v-if="displayState === 'cancelled'">已有结果保留，尚未核实的范围仍未确认。</p>
                      <p v-if="displayState === 'failed'">当前服务异常，请稍后再试/联系管理员或开发者</p>
                      <form v-if="displayState === 'input'" ref="clarificationArea" class="inline-form" @submit.prevent="reply">
                        <label for="clarification">本次检查 app-prod-01，还是生产组中的全部应用主机？</label>
                        <ElInput id="clarification" v-model="clarification" name="clarification" type="textarea" :rows="2" maxlength="8000" autocomplete="off" placeholder="例如：只检查 app-prod-01…" :disabled="!mayAct" :aria-invalid="!!clarificationError" :aria-describedby="clarificationError ? 'clarification-error' : undefined" @input="clarificationError = ''" />
                        <FieldError v-if="clarificationError" id="clarification-error" :message="clarificationError" />
                        <div class="inline-actions"><ElButton native-type="submit" type="primary" :disabled="!mayAct">补充并继续</ElButton></div>
                      </form>
                      <template v-if="displayState === 'paused' || displayState === 'interrupted'">
                        <p v-if="displayState === 'interrupted'">原执行段已中断，继续不会重新执行旧命令。</p>
                        <p v-if="blockedTokens && tokensComplete">Token 用量已达到当前上限。</p>
                        <p v-if="blockedTokens && !tokensComplete">部分 Token 用量未取得，无法确定剩余额度；提高上限不能消除未知。</p>
                        <p v-if="blockedTime && timeComplete">累计活跃时长已达到当前上限。</p>
                        <p v-if="blockedTime && !timeComplete">中断时存在无法结算的处理时长；提高上限不能消除未知。</p>
                      </template>
                    </section>
                    <ChatOperationCard v-if="observedPlan" :proposal="observedPlan" :busy="observedPlan.status === 'pending' && (!mayAct || !['approval', 'paused'].includes(state))" :open="planOpen" :visible="session === 'current'" @open="planOpen = true" @close="planOpen = false" @decide="decide" @closed="focusTask" />
                  </template>
                </div>
              </div>
              <div v-if="session === 'current'" ref="composer" class="ai-composer">
                <form class="composer-message" @submit.prevent="send">
                <label for="task-message">运维问题</label>
                <ElInput id="task-message" v-model="input" type="textarea" :rows="3" name="message" autocomplete="off" maxlength="8000" :disabled="!maySend" :aria-invalid="!!messageError" :aria-describedby="messageError ? 'message-error' : undefined" :placeholder="maySend ? '输入运维问题，Enter 发送…' : ''" @input="messageError = ''" @keydown="inputKeydown" />
                <FieldError v-if="messageError" id="message-error" :message="messageError" />
                </form>
                <div class="composer-toolbar">
                  <span class="composer-usage" aria-label="本次任务用量">{{ compactUsage }}</span>
                  <DisclosurePanel v-model="usageOpen" label="资源与用量" :context="compactUsage" compact @keydown="usagePanelKeydown">
                    <div ref="resourceArea" class="resource-popover">
                      <section class="resource-popover-section">
                        <strong>累计用量</strong>
                        <p>{{ observedUsage.tokensComplete ? '已用' : '已知至少' }} {{ number(observedUsage.tokens) }} Token</p>
                        <p>{{ observedUsage.timeComplete ? '活跃时长' : '已知活跃时长至少' }} {{ number(observedUsage.seconds) }} 秒</p>
                        <p v-if="!observedUsage.tokensComplete || !observedUsage.timeComplete" class="resource-uncertain">有用量尚未确认</p>
                      </section>
                      <section class="resource-popover-section">
                        <strong>本次限制</strong>
                        <p>{{ limitLabel }}</p>
                      </section>
                      <div v-if="ended" class="resource-popover-section">
                        <strong>发送前设置</strong>
                        <AgentResourceFields v-model="draft" prefix="new-task" :errors="resourceErrors" :disabled="!mayAct" />
                      </div>
                      <form v-else-if="displayState === 'paused' || displayState === 'interrupted'" class="resource-popover-section" @submit.prevent="resume">
                        <strong>调整本次任务限制</strong>
                        <AgentResourceFields v-model="adjustment" prefix="adjustment" :errors="resourceErrors" :disabled="!mayAct" />
                        <div class="inline-actions">
                          <ElButton v-if="blockedTokens && !blockedTime" :disabled="!mayAct" @click="closeTokenLimit">关闭 Token 限制并继续</ElButton>
                          <ElButton native-type="submit" type="primary" :disabled="!mayAct">{{ blockedTokens || blockedTime ? '调整并继续' : '继续分析' }}</ElButton>
                        </div>
                      </form>
                    </div>
                  </DisclosurePanel>
                  <ElButton native-type="button" type="primary" :disabled="!maySend || !input.trim()" @click="send">发送</ElButton>
                </div>
              </div>
            </section>
          </div>
        </main>
      </div>
    </div>
  </div>
</template>

<style scoped>
.prototype-page { --ui-page-padding: 16px; --ui-module-gap: 16px; min-width: 1050px; height: 100dvh; display: flex; flex-direction: column; }
.review-tools { display: flex; align-items: center; flex-wrap: wrap; gap: var(--ui-space-2); padding: var(--ui-space-3) var(--ui-space-4); border-bottom: 1px solid var(--ui-border); background: var(--ui-surface-muted); }
.review-tools > div { margin-right: auto; }
.review-tools .el-button + .el-button { margin-left: 0; }
.sample-select { display: flex; align-items: center; gap: var(--ui-space-2); }
.sample-select select { height: var(--ui-control-height); background: var(--ui-surface); color: var(--ui-text); border: 1px solid var(--ui-control-border); border-radius: var(--ui-control-radius); padding: 0 var(--ui-space-2); font: inherit; }
.demo-shell { display: grid; grid-template-columns: var(--ui-sidebar-width) minmax(0, 1fr); grid-template-rows: var(--ui-header-height) minmax(0, 1fr); flex: 1; min-height: 600px; }
.demo-topbar { grid-column: 1 / -1; display: flex; align-items: center; gap: var(--ui-space-4); background: var(--ui-header-bg); border-bottom: 1px solid var(--ui-border); padding: 0 var(--ui-space-4); }
.demo-brand { display: flex; align-items: center; gap: var(--ui-space-2); width: calc(var(--ui-sidebar-width) - var(--ui-space-4)); font-size: var(--ui-font-size-title); font-weight: 600; }
.brand-mark { display: grid; place-items: center; width: var(--ui-control-height); height: var(--ui-control-height); border-radius: var(--ui-control-radius); background: var(--ui-primary); color: var(--ui-on-primary); font-size: var(--ui-font-size-section); }
.demo-nav { display: flex; flex-direction: column; background: var(--ui-sidebar-bg); border-right: 1px solid var(--ui-border); }
.demo-nav > * { padding: var(--ui-space-2) var(--ui-space-4); min-height: var(--ui-menu-item-height); }
.demo-nav > strong { font-size: var(--ui-font-size-small); color: var(--ui-text-secondary); }
.demo-nav-active { border-left: 3px solid var(--ui-primary); background: var(--ui-primary-soft); color: var(--ui-primary); font-weight: 600; }
.demo-content { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.demo-tabs { display: flex; align-items: center; gap: var(--ui-space-4); height: var(--ui-tabs-height); flex: none; border-bottom: 1px solid var(--ui-border); background: var(--ui-surface); padding: 0 var(--ui-space-4); }
.demo-tabs strong { height: 100%; padding: var(--ui-space-2) var(--ui-space-3); border-bottom: 2px solid var(--ui-primary); color: var(--ui-primary); }
.demo-main { display: flex; flex: 1; min-height: 0; padding: var(--ui-page-padding); }
.task-inline { display: grid; gap: var(--ui-space-2); padding: var(--ui-space-3); background: var(--ui-surface-muted); border-radius: var(--ui-control-radius); min-width: 0; overflow-wrap: anywhere; }
.task-heading { display: flex; align-items: center; justify-content: space-between; gap: var(--ui-space-3); min-height: var(--ui-control-height); }
.task-heading > span { font-weight: 600; }
.inline-form, .composer-message { display: grid; gap: var(--ui-space-2); }
.inline-actions { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: var(--ui-space-2); }
.inline-actions .el-button + .el-button { margin-left: 0; }
.composer-toolbar { position: relative; display: flex; align-items: center; justify-content: space-between; gap: var(--ui-space-2); min-height: var(--ui-control-height); }
.composer-usage { min-width: 0; color: var(--ui-text-secondary); font-size: var(--ui-font-size-small); line-height: var(--ui-line-height-small); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.resource-popover { display: grid; gap: var(--ui-space-3); }
.resource-popover-section { display: grid; gap: var(--ui-space-1); }
.resource-popover-section + .resource-popover-section { border-top: 1px solid var(--ui-border); padding-top: var(--ui-space-3); }
.resource-popover-section > strong { font-size: var(--ui-font-size-base); }
.resource-popover-section p { color: var(--ui-text-secondary); font-size: var(--ui-font-size-small); line-height: var(--ui-line-height-small); font-variant-numeric: tabular-nums; }
.resource-uncertain { color: var(--ui-warning) !important; }
.composer-toolbar :deep(.ui-disclosure-content) { position: absolute; z-index: 4; right: 72px; bottom: calc(100% + var(--ui-space-2)); width: min(440px, calc(100vw - var(--ui-space-8))); max-height: min(70dvh, 520px); overflow: auto; overscroll-behavior: contain; margin-top: 0; padding: var(--ui-space-4); border: 1px solid var(--ui-border); border-radius: var(--ui-panel-radius); background: var(--ui-surface); box-shadow: 0 8px 24px rgba(32, 36, 62, 0.14); }
.observation-notice { display: grid; justify-items: start; gap: var(--ui-space-2); padding: var(--ui-space-3); background: var(--ui-info-soft); color: var(--ui-info); border-radius: var(--ui-control-radius); }
.return-button { align-self: flex-start; }
</style>
