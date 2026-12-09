<script setup lang="ts">
import { computed, shallowRef, useTemplateRef, watch } from 'vue'
import { ElButton, ElDialog, ElTag } from 'element-plus'
import type { InspectionProposal, OperationResultStatus, OperationStatus } from '@/types/ai'
import type { ExecutionState } from '@/types/executionStatus'

const props = defineProps<{ proposal: InspectionProposal; busy: boolean; open: boolean; visible: boolean }>()
const emit = defineEmits<{ open: []; close: []; closed: []; decide: [id: string, approve: boolean] }>()
const planContent = useTemplateRef<HTMLDivElement>('planContent')
const pendingDecision = shallowRef<boolean | null>(null)
const statusLabels: Record<OperationStatus | OperationResultStatus, string> = {
  queued: '等待执行', running: '正在执行', succeeded: '执行成功', failed: '执行失败',
  unknown: '结果未知', interrupted: '已中止', skipped: '未执行',
}
const errorLabels: Record<string, string> = {
  timeout: '执行或连接超时', connection: 'SSH 连接失败', authentication: 'SSH 身份认证失败',
  configuration: '连接配置不可用', host_key_required: '需要确认 SSH 服务器身份',
  asset_changed: '主机资产已变更', interrupted: '执行已中止', output_limit: '命令输出达到上限',
  exit_status: '命令以非 0 状态退出', internal: '内部错误', unknown: '执行结果未知',
  server_restarted: '应用服务重启，执行过程被中断', dispatch_failed: '任务分派失败', not_executed: '未执行',
}
const completeResults = computed(() => !!props.proposal.execution?.hosts.length
  && props.proposal.execution.hosts.every((host) => host.steps.length > 0))
const proposalLabel = computed(() => {
  if (props.proposal.status === 'pending') return '待确认'
  if (props.proposal.status === 'cancelled') return '已拒绝'
  const execution = props.proposal.execution
  if (!execution) return '等待执行状态'
  if (!completeResults.value && execution.status === 'succeeded') return '执行结果不完整，尚未确认'
  return statusLabels[execution.status]
})
const uncertain = computed(() => {
  const execution = props.proposal.execution
  return execution?.status === 'unknown' || execution?.status === 'interrupted'
    || execution?.hosts.some((host) => host.status === 'unknown' || host.steps.some((step) => step.status === 'unknown'))
})

function executionState(status: OperationStatus | OperationResultStatus, hasResults = true): ExecutionState {
  if (status === 'queued' || status === 'skipped') return 'not-started'
  if (status === 'running') return 'in-progress'
  if (status === 'succeeded') return hasResults ? 'completed' : 'incomplete'
  if (status === 'interrupted') return 'aborted'
  return 'incomplete'
}
function errorLabel(code: string): string {
  if (Object.prototype.hasOwnProperty.call(errorLabels, code)) return `${errorLabels[code]}（${code}）`
  return code
}
function close(): void {
  pendingDecision.value = null
  emit('close')
}
function decide(approve: boolean): void {
  if (props.busy || !props.visible || props.proposal.status !== 'pending') return
  pendingDecision.value = approve
  emit('close')
}
function finishClose(): void {
  const approve = pendingDecision.value
  pendingDecision.value = null
  emit('closed')
  // 先释放计划弹窗的焦点与滚动锁，再进入共用 SSH 身份确认流程。
  if (approve !== null && props.visible && !props.busy && props.proposal.status === 'pending') {
    emit('decide', props.proposal.id, approve)
  }
}
function focusPlan(): void {
  if (props.open && props.visible) planContent.value?.focus()
}
watch(() => props.visible, (value) => { if (!value) close() })
watch(() => props.proposal.status, (value) => { if (value !== 'pending') close() })
</script>

<template>
  <section class="ai-proposal" :aria-label="`运维计划 ${proposal.name}`">
    <div class="ai-card-heading">
      <strong>{{ proposal.name }}</strong>
      <ElTag class="ui-execution-status" :data-execution-state="proposal.execution ? executionState(proposal.execution.status, completeResults) : undefined" size="small">{{ proposalLabel }}</ElTag>
    </div>
    <p class="ui-text-muted">运维计划 · {{ proposal.hosts.length }} 台目标主机 · {{ proposal.commands.length }} 步命令</p>
    <div class="ai-proposal-actions">
      <ElButton :disabled="busy || !visible" @click="emit('open')">{{ proposal.status === 'pending' ? '查看并确认' : '查看运维计划' }}</ElButton>
    </div>
    <template v-if="proposal.status === 'confirmed'">
      <p v-if="uncertain" class="ui-execution-status ui-execution-notice" data-execution-state="incomplete" role="status">任务可能已经在远端执行，取消或断连不代表回滚。结果未知的命令不会自动重试，请先核对远端状态。</p>
      <p v-if="proposal.execution?.error_code" class="ui-execution-status ui-execution-notice" data-execution-state="incomplete" role="status">任务原因：{{ errorLabel(proposal.execution.error_code) }}</p>
      <p v-if="!proposal.execution || !proposal.execution.hosts.length" class="ui-text-muted" role="status">{{ proposal.execution?.status === 'running' ? '正在执行，等待主机与步骤结果…' : '暂无主机与步骤结果，执行结果尚未确认。' }}</p>
      <section v-for="host in proposal.execution?.hosts ?? []" :key="host.id" class="operation-host" :aria-label="`${host.name} 执行结果`">
        <div class="ai-card-heading">
          <strong>{{ host.name }} · {{ host.address }}</strong>
          <span class="ui-execution-status" :data-execution-state="executionState(host.status, host.steps.length > 0)">{{ host.status === 'succeeded' && !host.steps.length ? '步骤结果为空，尚未确认' : statusLabels[host.status] }}</span>
        </div>
        <p v-if="host.error_code" class="ui-text-muted">主机原因：{{ errorLabel(host.error_code) }}</p>
        <p v-if="!host.steps.length" class="ui-text-muted">暂无步骤结果{{ host.status === 'running' || host.status === 'queued' ? '，等待执行结果…' : '，无法核对命令执行情况。' }}</p>
        <section v-for="(step, index) in host.steps" :key="index" class="operation-step" :aria-label="`步骤 ${index + 1} ${step.name}`">
          <div class="ai-card-heading">
            <strong>{{ index + 1 }}. {{ step.name }}</strong>
            <span class="ui-execution-status" :data-execution-state="executionState(step.status)">{{ statusLabels[step.status] }}</span>
            <span class="ui-text-muted">退出码：{{ step.exit_status === null ? '尚未取得' : step.exit_status }}</span>
          </div>
          <p v-if="step.error_code" class="ui-text-muted">步骤原因：{{ errorLabel(step.error_code) }}</p>
          <p class="ui-text-muted">标准输出（stdout）</p>
          <pre v-if="step.stdout" class="operation-code" tabindex="0" :aria-label="`${host.name} 步骤 ${index + 1} 标准输出`" translate="no"><code>{{ step.stdout }}</code></pre>
          <p v-else class="ui-text-muted">{{ step.status === 'queued' || step.status === 'running' ? '等待输出…' : '无标准输出' }}</p>
          <p class="ui-text-muted">标准错误（stderr）</p>
          <pre v-if="step.stderr" class="operation-code" tabindex="0" :aria-label="`${host.name} 步骤 ${index + 1} 标准错误`" translate="no"><code>{{ step.stderr }}</code></pre>
          <p v-else class="ui-text-muted">{{ step.status === 'queued' || step.status === 'running' ? '等待输出…' : '无标准错误输出' }}</p>
        </section>
      </section>
    </template>
  </section>
  <ElDialog
    :model-value="open && visible"
    :title="proposal.status === 'pending' ? '确认运维计划' : '运维计划'"
    class="operation-dialog"
    body-class="operation-dialog-body" footer-class="operation-dialog-footer"
    align-center append-to-body :close-on-click-modal="false"
    @update:model-value="!$event && close()"
    @close="emit('close')"
    @opened="focusPlan"
    @closed="finishClose"
  >
    <template #header="{ titleId }">
      <div class="operation-summary">
        <h2 :id="titleId" class="operation-dialog-title">{{ proposal.status === 'pending' ? '确认运维计划' : '运维计划' }}</h2>
        <strong class="operation-plan-name">{{ proposal.name }}</strong>
        <div class="operation-targets" tabindex="0" aria-label="全部目标主机">
          <span class="operation-targets-label">目标主机</span>
          <ul class="operation-target-list">
            <li v-for="host in proposal.hosts" :key="host.id">{{ host.name }} · {{ host.address }}</li>
          </ul>
          <p v-if="!proposal.hosts.length">暂无目标主机，无法确认执行。</p>
        </div>
      </div>
    </template>
    <div class="operation-plan">
      <h3 class="operation-commands-title">执行命令（{{ proposal.commands.length }}）</h3>
      <div ref="planContent" class="operation-commands" tabindex="0" aria-label="完整命令，按步骤顺序执行">
        <section v-for="(command, index) in proposal.commands" :key="index" class="operation-command" :aria-label="`步骤 ${index + 1} ${command.name}`">
          <div class="operation-command-heading">
            <h4 class="operation-command-name">{{ index + 1 }}. {{ command.name }}</h4>
            <span class="operation-timeout">时限 {{ command.timeout_seconds }} 秒</span>
          </div>
          <pre class="operation-code operation-command-code" translate="no"><code>{{ command.command }}</code></pre>
        </section>
        <p v-if="!proposal.commands.length" class="ui-text-muted">暂无命令，无法确认执行。</p>
      </div>
    </div>
    <template #footer>
      <div class="operation-footer">
        <p class="operation-risk">失败或结果未知时停止后续执行，不自动重试。<br>中止或断连不代表回滚，远端命令可能已执行。</p>
        <div class="ai-proposal-actions operation-dialog-actions">
          <template v-if="proposal.status === 'pending'">
            <ElButton :disabled="busy" @click="decide(false)">拒绝</ElButton>
            <ElButton type="primary" :disabled="busy || !proposal.hosts.length || !proposal.commands.length" @click="decide(true)">确认并执行</ElButton>
          </template>
          <ElButton v-else @click="close">关闭</ElButton>
        </div>
      </div>
    </template>
  </ElDialog>
</template>

<style scoped>
.operation-summary, .operation-plan, .operation-host, .operation-step, .operation-command {
  min-width: 0;
  display: grid;
  gap: var(--ui-space-2);
  overflow-wrap: anywhere;
}
.operation-summary { gap: var(--ui-space-3); }
.operation-dialog-title {
  font-size: var(--ui-font-size-section);
  line-height: var(--ui-line-height-section);
}
.operation-plan-name, .operation-commands-title, .operation-command-name {
  margin: 0;
  font-size: var(--ui-font-size-base);
  line-height: var(--ui-line-height-base);
  font-weight: 600;
}
.operation-targets {
  display: flex;
  align-items: baseline;
  gap: var(--ui-space-2);
  max-height: 88px;
  overflow: auto;
  overscroll-behavior: contain;
  color: var(--ui-text-secondary);
  font-size: var(--ui-font-size-base);
  line-height: var(--ui-line-height-base);
}
.operation-targets-label { flex: none; }
.operation-target-list { min-width: 0; margin: 0; padding: 0; list-style: none; }
.operation-target-list li + li { margin-top: var(--ui-space-1); }
.operation-targets p, .operation-plan p, .operation-host p, .operation-step p { margin: 0; }
.operation-plan { min-height: 0; flex: 1; grid-template-rows: auto minmax(0, 1fr); gap: var(--ui-space-4); }
.operation-commands {
  min-height: 0;
  overflow: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
}
.operation-command + .operation-command {
  margin-top: var(--ui-space-4);
  border-top: 1px solid var(--ui-border);
  padding-top: var(--ui-space-4);
}
.operation-command-heading { display: flex; align-items: baseline; gap: var(--ui-space-2); }
.operation-command-name { min-width: 0; flex: 1; }
.operation-timeout, .operation-risk {
  color: var(--ui-text-muted);
  font-size: var(--ui-font-size-small);
  line-height: var(--ui-line-height-small);
}
.operation-timeout { flex: none; font-variant-numeric: tabular-nums; }
.operation-footer { width: 100%; min-width: 0; }
.operation-risk { margin: 0; padding-bottom: var(--ui-space-4); text-align: left; overflow-wrap: anywhere; }
.operation-dialog-actions { border-top: 1px solid var(--ui-border); padding-top: var(--ui-space-4); }
.operation-host, .operation-step {
  border-top: 1px solid var(--ui-border);
  padding-top: var(--ui-space-3);
}
.operation-step .ai-card-heading strong { font-size: var(--ui-font-size-base); }
.operation-code {
  min-width: 0;
  max-width: 100%;
  max-height: 320px;
  overflow: auto;
  overscroll-behavior: contain;
  margin: 0;
  padding: var(--ui-space-3);
  border: 1px solid var(--ui-border);
  border-radius: var(--ui-control-radius);
  background: var(--ui-surface-muted);
  color: var(--ui-text);
  font-family: var(--ui-font-mono);
  font-size: var(--ui-font-size-code);
  line-height: var(--ui-line-height-code);
  white-space: pre;
  overflow-wrap: normal;
  tab-size: 4;
}
.operation-code code { font: inherit; }
.operation-command-code {
  max-height: none;
  overflow: visible;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.operation-targets:focus-visible, .operation-commands:focus-visible, .operation-code:focus-visible {
  outline: var(--ui-focus-width) solid var(--ui-primary);
  outline-offset: var(--ui-focus-offset);
}
</style>

<style>
.operation-dialog { --ui-dialog-width: 960px; height: min(720px, calc(100dvh - 32px)); }
.operation-dialog .operation-dialog-body { display: flex; flex: 1; overflow: hidden; border-top: 1px solid var(--ui-border); padding-top: var(--ui-space-4); }
.operation-dialog .operation-dialog-footer { border-top: 1px solid var(--ui-border); padding-top: var(--ui-space-3); margin-top: var(--ui-space-4); }
</style>
