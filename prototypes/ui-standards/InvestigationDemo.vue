<script setup lang="ts">
import { computed, nextTick, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { ElButton } from 'element-plus'
import DemoChatFrame, { type Layout } from './DemoChatFrame.vue'
import DemoComposer from './DemoComposer.vue'
import ChatMessageItem from '../../frontend/src/components/ChatMessageItem.vue'
import DisclosurePanel from '../../frontend/src/components/DisclosurePanel.vue'

type Scene = 'image' | 'scope' | 'cpu' | 'chat'
type Stage = 'usage' | 'scope' | 'database' | 'cpu' | 'service' | 'identity' | 'done' | 'stopping' | 'stopped'
type Message = { role: 'user' | 'assistant'; content: string }
const props = defineProps<{ scene: Scene; layout: Layout }>()
const titles = { image: '光盘镜像与进程占用', scope: '应用访问超时', cpu: 'CPU 持续高负载', chat: '日常问答' }
const initial: Record<Scene, Stage> = { image: 'usage', scope: 'scope', cpu: 'cpu', chat: 'done' }
const history: Record<Scene, Message[]> = {
  image: [
    { role: 'user', content: '166 和 167 的 CDROM 都挂载了吗？为什么显示 100%？' },
    { role: 'assistant', content: '两台主机的 /dev/sr0 均挂载在 /cdrom。ISO9660 的容量通常全部计为已用，因此显示 100%。' },
    { role: 'user', content: '这个镜像是什么？' },
    { role: 'assistant', content: '两台主机的卷标和安装说明均指向虚拟机工具安装盘。' },
    { role: 'user', content: '检查一下这个镜像是否在使用，我想要取消挂载。' },
  ],
  scope: [{ role: 'user', content: '检查 166 的应用为什么访问超时。' }],
  cpu: [{ role: 'user', content: '166 的 CPU 是不是一直这么高？' }],
  chat: [],
}
const readings = [92, 96, 94, 91]
const findings: Record<string, string> = {
  '166': '166 · 文件引用检查未发现访问 /cdrom 的进程。',
  '167': '167 · 安装进程（PID 2416）正在读取 /cdrom/tools/install.sh。',
}
const stage = shallowRef<Stage>(initial[props.scene])
const messages = ref<Message[]>([])
const hosts = shallowRef<string[]>([])
const checked = shallowRef<string[]>([])
const count = shallowRef(1)
const lastEvidence = shallowRef('')
const generation = shallowRef(0)
const viewingTask = shallowRef(true)
const draft = shallowRef('')
const error = shallowRef('')
const details = shallowRef(false)
const conversation = useTemplateRef<HTMLElement>('conversation')
const active = computed(() => !['done', 'stopped'].includes(stage.value))
const canAdvance = computed(() => active.value && stage.value !== 'scope')
const remaining = computed(() => hosts.value.filter(host => !checked.value.includes(host)))
const progress = computed(() => {
  switch (stage.value) {
    case 'identity': return '正在核对 ' + hosts.value.join('、') + ' 的卷标和安装说明…'
    case 'usage': return '正在检查 ' + hosts.value.join('、') + ' 的镜像占用 · 已核对 ' + (hosts.value.length - remaining.value.length) + '/' + hosts.value.length + ' 台'
    case 'scope': return '166 的应用连接数据库时超时。是否将数据库主机 167 纳入调查？'
    case 'database': return '正在核对 167 的数据库服务与连接记录…'
    case 'cpu': return '正在观察 166 的 CPU · 已采集 ' + count.value + '/' + readings.length + ' 次'
    case 'service': return '正在检查 166 的 Nginx 服务…'
    case 'stopping': return '正在中止，等待已发出的检查结束…'
    case 'stopped': return '已中止，保留此前取得的结果。'
    case 'done': return ''
  }
})
const evidence = computed(() => {
  if (stage.value === 'cpu') return readings.slice(0, count.value).map((value, i) =>
    '10:00:' + String(i * 10).padStart(2, '0') + '　CPU 使用率 ' + value + '%')
  if (stage.value === 'database') return ['166 的应用日志记录了连接超时。', '已将 167 纳入本次检查。']
  if (stage.value === 'service') return ['目标服务为 nginx.service。']
  return ['已确认 /dev/sr0 挂载在 /cdrom。', ...checked.value.map(host => findings[host])]
})
const prompts = computed(() => {
  if (stage.value === 'scope') return ['纳入 167', '只查 166']
  if (stage.value === 'usage') return ['只查 166', '只查 167', '两台都查', '重点看占用进程']
  if (active.value) return []
  if (props.scene === 'image') return ['查看上次占用依据', '再查一次占用', '这个镜像是什么？', '为什么显示 100%？']
  if (props.scene === 'scope') return ['重新调查超时原因', '查看 166 的依据']
  if (props.scene === 'cpu') return ['重新观察 CPU', '什么是 CPU 使用率？']
  return ['为什么显示 100%？', '166 的 Nginx 在运行吗？']
})
const follow = shallowRef(true)
function trackScroll(): void {
  const el = conversation.value
  if (el) follow.value = el.scrollHeight - el.scrollTop - el.clientHeight < 32
}
function scrollLatest(): void {
  nextTick(() => {
    const el = conversation.value
    if (el) el.scrollTop = el.scrollHeight
  })
}
watch([stage, count, checked, () => messages.value.length], () => {
  if (follow.value) scrollLatest()
})
function reset(): void {
  stage.value = initial[props.scene]
  generation.value++
  viewingTask.value = true
  hosts.value = ['166', '167']
  checked.value = []
  messages.value = [...history[props.scene]]
  count.value = 1
  lastEvidence.value = ''
  error.value = draft.value = ''
  details.value = props.scene === 'cpu'
  follow.value = true
  scrollLatest()
}
function showHistory(value: string): void {
  viewingTask.value = value === 'current'
  follow.value = true
  scrollLatest()
}
function finish(content: string): void {
  messages.value.push({ role: 'assistant', content })
  stage.value = 'done'
  details.value = false
}
function finishUsage(): void {
  const result = hosts.value.map(host => findings[host]).join('\n\n')
  lastEvidence.value = '10:02 · 挂载点 /cdrom 的文件引用记录\n\n' + result
  finish(result + '\n\n当前系统不支持取消挂载。')
}
function focusConversation(): void {
  nextTick(() => conversation.value?.focus({ preventScroll: true }))
}
function advance(): void {
  switch (stage.value) {
    case 'identity':
      finish(hosts.value.join('、') + ' 的镜像为虚拟机工具安装盘。卷标 VM_TOOLS 与安装说明中的产品名称一致。')
      break
    case 'usage':
      checked.value = [...checked.value, remaining.value[0]]
      if (!remaining.value.length) finishUsage()
      break
    case 'cpu':
      count.value++
      if (count.value === readings.length) finish('166 在 30 秒内的 4 次 CPU 采样分别为 92%、96%、94% 和 91%。这段时间使用率持续偏高，更早的情况尚未核实。')
      break
    case 'database':
      finish('167 的数据库服务在 10:01 至 10:03 停止运行，与 166 的连接超时记录吻合。服务停止原因尚未确认。')
      break
    case 'service':
      finish('166 的 Nginx 正在运行，已连续运行 12 天。')
      break
    case 'stopping':
      stage.value = 'stopped'
      break
  }
}
function stop(): void {
  if (stage.value === 'cpu' || (stage.value === 'usage' && checked.value.length)) {
    const partial = '中止前已取得的记录\n\n' + evidence.value.join('\n\n')
    if (stage.value === 'usage') lastEvidence.value = partial
    messages.value.push({ role: 'assistant', content: partial })
  }
  stage.value = 'stopping'
  details.value = false
  focusConversation()
}
function submit(text: string): void {
  const value = text.trim()
  if (!prompts.value.includes(value)) {
    error.value = '本原型仅支持示例问题，请在“原型场景”中选择示例提问。'
    nextTick(() => conversation.value?.parentElement?.querySelector('textarea')?.focus())
    return
  }
  if (stage.value === 'scope') messages.value.push({ role: 'assistant', content: progress.value })
  messages.value.push({ role: 'user', content: value })
  error.value = draft.value = ''
  follow.value = true
  switch (value) {
    case '纳入 167': stage.value = 'database'; break
    case '只查 166':
    case '只查 167':
    case '两台都查':
      if (stage.value === 'scope') finish('166 的应用日志显示数据库连接超时。范围仅限 166，数据库端原因尚未核实。')
      else {
        hosts.value = value === '两台都查' ? ['166', '167'] : [value.slice(-3)]
        if (!remaining.value.length) finishUsage()
      }
      break
    case '重点看占用进程': details.value = true; break
    case '这个镜像是什么？':
      checked.value = []
      stage.value = 'identity'
      break
    case '再查一次占用':
      checked.value = []
      stage.value = 'usage'
      break
    case '查看上次占用依据': finish(lastEvidence.value || '尚未完成一次占用检查。'); break
    case '重新调查超时原因': stage.value = 'scope'; break
    case '查看 166 的依据': finish('166 的应用日志在 10:01 和 10:02 记录了连接 167 数据库超时。'); break
    case '重新观察 CPU': stage.value = 'cpu'; count.value = 1; details.value = true; break
    case '什么是 CPU 使用率？': finish('CPU 使用率表示统计时段内处理器用于执行工作的时间比例。'); break
    case '166 的 Nginx 在运行吗？': stage.value = 'service'; break
    case '为什么显示 100%？': finish('ISO9660 镜像的容量通常全部计为已用。这里的 100% 不能用来判断系统盘剩余空间。'); break
  }
  if (!prompts.value.includes(value)) focusConversation()
  scrollLatest()
}
reset()
defineExpose({ reset, advance, canAdvance, prompts, submit, viewingTask })
</script>

<template>
  <DemoChatFrame :key="generation" v-slot="{ archived }" :layout="layout" :title="titles[scene]" :active="active" @navigate="showHistory">
    <div ref="conversation" class="ai-conversation" role="log" tabindex="0" aria-live="polite" aria-label="对话消息" @scroll.passive="trackScroll">
      <div class="ai-conversation-content">
        <p v-if="!messages.length" class="ai-placeholder">开始对话</p>
        <ChatMessageItem v-for="(message, index) in messages" :key="index" :message="{ ...message, id: String(index) }"
          :read-only="archived" :retryable="message.role === 'assistant'" actions-disabled />
        <Teleport v-if="progress" defer to="#demo-task" :disabled="layout === 'inline'">
          <div :class="{ 'top-progress': layout === 'top' }">
          <ChatMessageItem :message="{ role: 'assistant', content: stage === 'scope' ? progress : '' }"
            :response-progress="stage === 'scope' ? '' : progress" />
          <template v-if="stage === 'scope'">
            <ElButton v-for="choice in prompts" :key="choice" @click="submit(choice)">{{ choice }}</ElButton>
          </template>
          <ul v-else-if="layout !== 'inline' && canAdvance && stage !== 'stopping'" class="evidence">
            <li v-for="line in evidence" :key="line">{{ line }}</li>
          </ul>
          <DisclosurePanel v-else-if="canAdvance && stage !== 'stopping'" v-model="details" label="调查详情" compact>
            <ul class="evidence"><li v-for="line in evidence" :key="line">{{ line }}</li></ul>
          </DisclosurePanel>
          </div>
        </Teleport>
      </div>
    </div>
    <DemoComposer v-if="!archived" v-model="draft" :error="error" :away="!follow" :disabled="!prompts.length"
      :running="active" :stopping="stage === 'stopping'" :status="active ? '后台任务尚未结束…' : ''"
      @input="error = ''" @latest="scrollLatest" @stop="stop" @send="submit(draft)" />
  </DemoChatFrame>
</template>

<style scoped>
.top-progress { display: flex; align-items: center; flex-wrap: wrap; gap: var(--ui-space-3); }
.top-progress .evidence { display: flex; flex-wrap: wrap; gap: var(--ui-space-6); }
.evidence { display: grid; gap: var(--ui-space-1); padding-left: var(--ui-space-6); color: var(--ui-text-secondary); font-variant-numeric: tabular-nums; }
</style>
