<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ElButton, ElInput, ElPopover } from 'element-plus'
import DemoChatFrame, { type Layout } from './DemoChatFrame.vue'
import DemoComposer from './DemoComposer.vue'
import InvestigationDemo from './InvestigationDemo.vue'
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
type Sample = 'new' | 'running' | 'clarification' | 'approval' | 'waiting' | 'token' | 'draining' | 'unknown' | 'paused_plan' | 'restart' | 'disconnected' | 'submit_unknown' | 'completed' | 'error' | 'plans'
const investigations = [
  { value: 'image', label: '镜像占用 · 连续追问' },
  { value: 'scope', label: '应用超时 · 扩大范围' },
  { value: 'cpu', label: 'CPU · 短期观察' },
  { value: 'chat', label: '日常问答 · 实时查询' },
] as const
type Investigation = typeof investigations[number]['value']
const scene = ref<Sample | Investigation>('image')
const layout = ref<Layout>('inline')
const layouts = [
  { value: 'inline', label: 'A 对话内嵌' },
  { value: 'side', label: 'B 右侧任务栏' },
  { value: 'top', label: 'C 顶部任务区' },
] as const
const investigation = computed(() => investigations.find(item => item.value === scene.value))
const demo = ref<InstanceType<typeof InvestigationDemo>>()
const previousPlan = ref<InspectionProposal | null>(null)
const previousOpen = ref(false)
const multiple = computed(() => sample.value === 'plans')
function selectScene(): void {
  if (investigation.value) return
  sample.value = scene.value as Sample
  loadSample()
}
const question = '检查生产应用主机的日志目录和磁盘占用。如需创建归档目录，先准备计划，经我确认后执行，再核实目录权限。'
const samples: { value: Sample; label: string }[] = [
  { value: 'plans', label: '两份计划 · 逐项确认' },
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
const composer = ref<InstanceType<typeof DemoComposer>>()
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
  if (displayState.value === 'completed' && observedPlan.value?.execution?.status === 'succeeded') return 'completed'
  if (['paused', 'draining', 'interrupted', 'stopping', 'cancelled'].includes(displayState.value)) return 'aborted'
  if (['failed', 'completed'].includes(displayState.value)) return 'incomplete'
  return 'in-progress'
})
const finalAnswer = computed(() => {
  if (multiple.value) {
    if (observedPlan.value?.status === 'cancelled') return previousPlan.value
      ? '归档目录已创建。第二份计划已拒绝，Nginx 开机设置未修改。'
      : '创建目录的计划已拒绝，Nginx 开机设置也未执行。'
    return '已确认归档目录存在，Nginx 已设为开机自启。'
  }
  if (observedPlan.value?.status === 'cancelled') return '创建归档目录的计划已拒绝，未执行该计划。已有记录显示应用日志占用较高；本次未完成目录准备和后续权限核实。'
  if (observedPlan.value?.execution?.status === 'succeeded') return '应用日志是磁盘的主要占用来源。归档目录已创建，核实权限为 755。'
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
const generation = ref(0)
function loadSample(): void {
  generation.value++
  previousPlan.value = null
  previousOpen.value = false
  session.value = 'current'; observation.value = 'live'; plan.value = null; planOpen.value = false
  usageOpen.value = false
  messageError.value = ''; clarificationError.value = ''; resourceErrors.value = {}
  clarification.value = ''; clarificationAnswer.value = ''; input.value = question; sent.value = question
  tokensComplete.value = true; timeComplete.value = true; usedTokens.value = 12840; usedSeconds.value = 82
  limits.value = { seconds: null, tokens: null }; draft.value = emptyDraft()
  const states: Record<Sample, State> = { plans: 'approval', new: 'idle', running: 'running', clarification: 'input', approval: 'approval',
    waiting: 'external', token: 'paused', draining: 'draining', unknown: 'paused', paused_plan: 'paused',
    restart: 'interrupted', disconnected: 'running', submit_unknown: 'queued', completed: 'completed', error: 'failed' }
  if (['approval', 'waiting', 'paused_plan'].includes(sample.value)) plan.value = examplePlan()
  if (sample.value === 'waiting' && plan.value) plan.value = { ...plan.value, status: 'confirmed', execution: { status: 'running', error_code: null, hosts: [] } }
  if (['token', 'unknown', 'paused_plan'].includes(sample.value)) limits.value.tokens = 12000
  if (sample.value === 'draining') { limits.value.seconds = 80; usedSeconds.value = 84 }
  if (sample.value === 'unknown') { usedTokens.value = 6000; tokensComplete.value = false }
  if (sample.value === 'restart') { limits.value.seconds = 120; timeComplete.value = false }
  if (multiple.value) {
    sent.value = '在 app-prod-01 创建应用日志归档目录，再设置 Nginx 开机自启。分别让我确认，完成后核实结果。'
    plan.value = examplePlan()
  }
  if (sample.value !== 'new') input.value = ''
  else usedSeconds.value = usedTokens.value = 0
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
    nextTick(() => composer.value?.$el.querySelector('textarea')?.focus()); return
  }
  const policy = validateResources(draft.value, false)
  if (!policy) {
    usageOpen.value = true
    nextTick(() => composer.value?.$el.querySelector('[aria-invalid="true"]')?.focus())
    return
  }
  if (multiple.value) {
    sample.value = 'new'
    scene.value = 'new'
  }
  previousPlan.value = null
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
  if (plan.value?.status === 'cancelled') {
    updateState('completed', true)
    focusTask()
    return
  }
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
  if (state.value !== 'paused') updateState(approve ? 'external' : 'completed', true)
  else captureSnapshot()
  focusTask()
}
function stop(): void {
  if (mayStop.value) { updateState('stopping', true); focusTask() }
}
function focusTask(): void { nextTick(() => taskArea.value?.focus({ preventScroll: true })) }
function navigate(value: 'current' | 'history'): void {
  if (value === session.value) return
  previousOpen.value = false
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
  else if (state.value === 'running') {
    if (multiple.value && plan.value?.execution?.status === 'succeeded' && !previousPlan.value) {
      previousPlan.value = plan.value
      plan.value = { ...examplePlan(), id: 'nginx', name: '设置 Nginx 开机自启', commands: [
        { name: '启用开机自启', command: 'sudo -n systemctl enable nginx.service', timeout_seconds: 30 },
        { name: '检查自启状态', command: 'systemctl is-enabled nginx.service', timeout_seconds: 30 },
      ] }
      updateState('approval')
    } else updateState('completed')
  }
  else if (state.value === 'external') {
    if (plan.value) plan.value = { ...plan.value, execution: { status: 'succeeded', error_code: null,
      hosts: [{ id: 1, name: plan.value.hosts[0].name, address: plan.value.hosts[0].address, status: 'succeeded', error_code: null,
        steps: plan.value.commands.map(command => ({ name: command.name, status: 'succeeded', exit_status: 0, error_code: null, stdout: '', stderr: '' })) }] } }
    updateState('running')
  } else if (state.value === 'draining') { updateState('paused'); adjustment.value = draftFromLimits() }
  else if (state.value === 'stopping') {
    if (plan.value?.execution?.status === 'running') {
      plan.value = { ...plan.value, execution: { ...plan.value.execution, status: 'unknown' } }
    }
    updateState('cancelled')
  }
}
function usagePanelKeydown(event: KeyboardEvent): void {
  if (!event.shiftKey || event.key !== 'Tab') return
  const target = event.target
  if (!(target instanceof HTMLElement) || !target.closest('.ui-disclosure-toggle')) return
  usageOpen.value = false
  const messageField = composer.value?.$el.querySelector('textarea')
  if (!messageField || messageField.disabled) return
  event.preventDefault()
  nextTick(() => messageField.focus())
}
const stageLabel = computed(() => {
  if (tone.value === 'completed') return multiple.value ? '两项操作已核实' : '已核实目录权限'
  if (!multiple.value) return labels[displayState.value]
  if (displayState.value === 'approval') return previousPlan.value ? '等待确认第 2 份计划' : '等待确认第 1 份计划'
  if (displayState.value === 'running') return previousPlan.value ? '正在核实开机设置…' : '正在核实归档目录…'
  if (displayState.value === 'completed') return '任务已结束'
  return labels[displayState.value]
})
const canAdvance = computed(() => {
  if (investigation.value) return demo.value?.canAdvance
  return ['queued', 'running', 'external', 'draining', 'stopping'].includes(state.value) || observation.value === 'loading'
})
loadSample()
</script>

<template>
  <main class="console-main ai-main">
    <div class="review-tools" role="group" aria-label="原型演示控制">
      <div class="layout-options" role="group" aria-label="切换原型布局">
        <button v-for="option in layouts" :key="option.value" type="button" :aria-pressed="layout === option.value"
          @click="layout = option.value">{{ option.label }}</button>
      </div>
      <ElButton size="small" :disabled="!canAdvance" @click="investigation ? demo?.advance() : simulateAdvance()">推进演示状态</ElButton>
      <ElPopover placement="bottom-end" trigger="click" :width="320">
        <template #reference><ElButton size="small">原型场景</ElButton></template>
        <div class="review-settings">
          <label class="sample-select">演示场景
            <select v-model="scene" name="demo_scene" @change="selectScene">
              <option v-for="item in [...investigations, ...samples]" :key="item.value" :value="item.value">{{ item.label }}</option>
            </select>
          </label>
          <p class="ui-text-muted">固定示例数据，手动推进，不连接模型或主机。</p>
          <ElButton @click="investigation ? demo?.reset() : loadSample()">重置示例</ElButton>
          <template v-if="demo?.viewingTask && demo.prompts.length">
            <strong>示例提问</strong>
            <ElButton v-for="prompt in demo.prompts" :key="prompt" @click="demo.submit(prompt)">{{ prompt }}</ElButton>
          </template>
          <template v-if="!investigation">
            <ElButton :disabled="session !== 'current' || ended || observation !== 'live'" @click="observation = 'disconnected'">模拟查看断开</ElButton>
            <ElButton :disabled="session !== 'current' || displayState === 'idle'" @click="observation = 'failed'">模拟读取失败</ElButton>
          </template>
        </div>
      </ElPopover>
    </div>
    <InvestigationDemo v-if="investigation" :key="scene" ref="demo" :scene="investigation.value" :layout="layout" />
    <DemoChatFrame v-else :key="generation" v-slot="{ archived }" :layout="layout" title="生产应用日志目录调查" :active="!ended" @navigate="navigate">
      <div class="ai-conversation" role="log" aria-live="polite" tabindex="0" aria-label="对话消息">
        <div class="ai-conversation-content">
          <p v-if="displayState === 'idle'" class="ai-placeholder">开始对话</p>
          <ChatMessageItem v-else actions-disabled :message="{ id: 'request', role: 'user', content: sent }" />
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
            <ChatMessageItem v-if="displayState === 'completed'" retryable actions-disabled :message="{ id: 'result', role: 'assistant', content: finalAnswer }" />
            <template v-else-if="clarificationAnswer">
              <ChatMessageItem :message="{ role: 'assistant', content: '本次检查 app-prod-01，还是生产组中的全部应用主机？' }" />
              <ChatMessageItem :message="{ role: 'user', content: clarificationAnswer }" />
            </template>
            <Teleport defer to="#demo-task" :disabled="layout === 'inline'">
            <section ref="taskArea" class="task-inline" tabindex="-1" aria-label="当前任务状态与操作">
              <ChatMessageItem v-if="displayState === 'running' || displayState === 'queued'" :message="{ role: 'assistant', content: '' }" :response-progress="stageLabel" />
              <div v-else class="task-heading"><span class="ui-execution-status" :data-execution-state="tone" role="status">{{ stageLabel }}</span></div>
              <p v-if="displayState === 'running' && !multiple" class="ui-text-muted">已核对 2 / 3 项相关证据；正在核对目录权限。</p>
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
            <ChatOperationCard v-if="previousPlan && observedPlan?.id === 'nginx'" :proposal="previousPlan" read-only :busy="false" :open="previousOpen" :visible="session === 'current'" @open="previousOpen = true" @close="previousOpen = false" @closed="focusTask" />
            <ChatOperationCard v-if="observedPlan" :key="observedPlan.id" :proposal="observedPlan" :busy="observedPlan.status === 'pending' && (!mayAct || !['approval', 'paused'].includes(state))" :open="planOpen" :visible="session === 'current'" @open="planOpen = true" @close="planOpen = false" @decide="decide" @closed="focusTask" />
            </Teleport>
          </template>
        </div>
      </div>
      <DemoComposer v-if="!archived" ref="composer" v-model="input" :running="mayStop || displayState === 'stopping'"
        :stopping="displayState === 'stopping'" :disabled="!maySend" :error="messageError" :status="compactUsage"
        @input="messageError = ''" @send="send" @stop="stop">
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
      </DemoComposer>
    </DemoChatFrame>
  </main>
</template>

<style scoped>
.layout-options { display: flex; border: 1px solid var(--ui-control-border); border-radius: var(--ui-control-radius); overflow: hidden; }
.layout-options button { padding: 0 var(--ui-space-3); min-height: var(--ui-inline-control-height); border: 0; background: var(--ui-surface); color: var(--ui-text-secondary); font: inherit; cursor: pointer; }
.layout-options button:hover { background: var(--ui-row-hover); }
.layout-options button[aria-pressed="true"] { background: var(--ui-primary); color: var(--ui-on-primary); }
.layout-options button:focus-visible { outline: 2px solid currentColor; outline-offset: -3px; }
.review-tools { position: fixed; top: var(--ui-space-2); right: 72px; z-index: calc(var(--ui-z-header) + 1); display: flex; align-items: center; height: var(--ui-control-height); gap: var(--ui-space-2); }
.review-settings { max-height: 75dvh; overflow: auto; display: grid; gap: var(--ui-space-2); }
.review-tools .el-button + .el-button, .review-settings .el-button + .el-button { margin-left: 0; }
.sample-select { display: grid; gap: var(--ui-space-1); }
.sample-select select { height: var(--ui-control-height); background: var(--ui-surface); color: var(--ui-text); border: 1px solid var(--ui-control-border); border-radius: var(--ui-control-radius); padding: 0 var(--ui-space-2); font: inherit; }
.task-inline { display: grid; gap: var(--ui-space-2); min-width: 0; overflow-wrap: anywhere; }
.task-heading { display: flex; align-items: center; justify-content: space-between; gap: var(--ui-space-3); min-height: var(--ui-control-height); }
.task-heading > span { font-weight: 600; }
.inline-form { display: grid; gap: var(--ui-space-2); }
.inline-actions { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: var(--ui-space-2); }
.inline-actions .el-button + .el-button { margin-left: 0; }
.resource-popover { display: grid; gap: var(--ui-space-3); }
.resource-popover-section { display: grid; gap: var(--ui-space-1); }
.resource-popover-section + .resource-popover-section { border-top: 1px solid var(--ui-border); padding-top: var(--ui-space-3); }
.resource-popover-section > strong { font-size: var(--ui-font-size-base); }
.resource-popover-section p { color: var(--ui-text-secondary); font-size: var(--ui-font-size-small); line-height: var(--ui-line-height-small); font-variant-numeric: tabular-nums; }
.resource-popover-section .resource-uncertain { color: var(--ui-warning); }
.ai-composer :deep(.ui-disclosure-content) { position: absolute; z-index: 4; right: 72px; bottom: calc(100% + var(--ui-space-2)); width: min(440px, calc(100vw - var(--ui-space-8))); max-height: min(70dvh, 520px); overflow: auto; overscroll-behavior: contain; margin-top: 0; padding: var(--ui-space-4); border: 1px solid var(--ui-border); border-radius: var(--ui-panel-radius); background: var(--ui-surface); box-shadow: 0 8px 24px rgba(32, 36, 62, 0.14); }
.observation-notice { display: grid; justify-items: start; gap: var(--ui-space-2); padding: var(--ui-space-3); background: var(--ui-info-soft); color: var(--ui-info); border-radius: var(--ui-control-radius); }
</style>
