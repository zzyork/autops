<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, shallowRef, useId, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElButton, ElTag } from 'element-plus'
import { getInspectionAnalysis, getInspectionTask } from '@/api/inspections'
import { SYSTEM_ERROR_MESSAGE } from '@/api/http'
import { showRequestError } from '@/components/feedback'
import { ensureSSHIdentities, wasSSHOperationStarted } from '@/api/sshIdentity'
import { hostProgressLabel, inspectionFailureReason, isActiveRun, runLabel, runState } from '@/components/inspectionDisplay'
import { analysisState, analysisStatusLabel } from '@/components/inspectionAnalysisDisplay'
import InspectionAnalysisReport from '@/components/InspectionAnalysisReport.vue'
import type { AnalysisResponse, TaskDetail } from '@/types/inspections'
import type { ExecutionState } from '@/types/executionStatus'
import '@/styles/inspections.css'

const props = defineProps<{ taskId: string; readOnly?: boolean }>()
const emit = defineEmits<{
  activity: []
  reportToggle: [expanded: boolean]
}>()
const router = useRouter()
const task = ref<TaskDetail | null>(null)
const loaded = ref(false)
const loading = ref(false)
const failedHosts = computed(() => task.value?.hosts.filter((host) => !isActiveRun(host.status)
  && host.status !== 'completed' && host.failure_code && host.failure_code !== 'host_key_required') ?? [])
const serviceFailure = computed(() => failedHosts.value.some((host) => inspectionFailureReason(host.failure_code) === SYSTEM_ERROR_MESSAGE))
const businessFailedHosts = computed(() => failedHosts.value.filter((host) => inspectionFailureReason(host.failure_code) !== SYSTEM_ERROR_MESSAGE))
const analysis = ref<AnalysisResponse | null>(null)
const analysisLoaded = ref(false)
const analysisLoading = ref(false)
const displayStatus = computed<{ label: string; state: ExecutionState | null } | null>(() => {
  const status = task.value?.status
  if (!status) return null
  if (status !== 'completed') return { label: runLabel(status), state: runState(status) }
  const current = analysisLoaded.value ? analysis.value : null
  if (!current || (current.status === 'completed' && current.report === null)) {
    return { label: '报告状态待确认', state: null }
  }
  if (current.status !== 'completed') {
    return { label: `AI 报告${analysisStatusLabel(current.status)}`, state: analysisState(current.status) }
  }
  return { label: runLabel(status), state: runState(status) }
})
const reportExpanded = shallowRef(false)
const reportContentId = `chat-report-${useId()}`
const reportAvailable = computed(() => {
  if (!analysisLoaded.value || !analysis.value || !task.value) return false
  return analysis.value.report !== null || (!isActiveRun(task.value.status) && analysis.value.status !== 'queued' && analysis.value.status !== 'running')
})
let active = true
let timer: ReturnType<typeof setTimeout> | undefined
let analysisTimer: ReturnType<typeof setTimeout> | undefined
let sequence = 0
let analysisSequence = 0
let terminalPolls = 0
let observedRunning = false
const promptedHosts = new Set<string>()
const POLL_MS = 1000
const ANALYSIS_POLL_MS = 2000
const TERMINAL_POLL_COUNT = 5

async function loadAnalysis() {
  if (reportExpanded.value) return
  clearTimeout(analysisTimer)
  const current = ++analysisSequence
  analysisLoading.value = true
  try {
    const result = await getInspectionAnalysis(props.taskId)
    if (!active || current !== analysisSequence) return
    analysis.value = result
    analysisLoaded.value = true
    const taskActive = task.value !== null && isActiveRun(task.value.status)
    if (!taskActive && result.status === 'not_generated') terminalPolls = Math.max(0, terminalPolls - 1)
    if (taskActive || result.status === 'queued' || result.status === 'running' || (result.status === 'not_generated' && terminalPolls > 0)) {
      analysisTimer = setTimeout(() => { void loadAnalysis() }, ANALYSIS_POLL_MS)
    }
  } catch (error) {
    if (!active || current !== analysisSequence) return
    analysisLoaded.value = false
    showRequestError(error)
  } finally {
    if (active && current === analysisSequence) analysisLoading.value = false
  }
}

function updateExpandedAnalysis(result: AnalysisResponse | null): void {
  if (!active || !reportExpanded.value || (result !== null && result.task_id !== props.taskId)) return
  analysis.value = result
  analysisLoaded.value = result !== null
}

function toggleReport(): void {
  if (!reportExpanded.value && !reportAvailable.value) return
  reportExpanded.value = !reportExpanded.value
  emit('reportToggle', reportExpanded.value)
  analysisSequence++
  clearTimeout(analysisTimer)
  analysisLoading.value = false
  if (!reportExpanded.value) void loadAnalysis()
}

async function load() {
  clearTimeout(timer)
  const current = ++sequence
  loading.value = true
  try {
    const result = await getInspectionTask(props.taskId)
    if (!active || current !== sequence) return
    const firstLoad = task.value === null
    const justFinished = task.value !== null && isActiveRun(task.value.status) && !isActiveRun(result.status)
    task.value = result
    loaded.value = true
    if (wasSSHOperationStarted(result.id) || isActiveRun(result.status)) observedRunning = true
    if (observedRunning && !props.readOnly) {
      for (const host of result.hosts) {
        if (host.failure_code !== 'host_key_required' || promptedHosts.has(host.id)) continue
        promptedHosts.add(host.id)
        void ensureSSHIdentities([{ target_type: 'host', target_id: host.host_id }], {
          isCurrent: () => active && !props.readOnly && props.taskId === result.id,
        }).catch((error: unknown) => {
          if (active && props.taskId === result.id) showRequestError(error)
        })
      }
    }
    if (isActiveRun(result.status)) timer = setTimeout(() => { void load() }, POLL_MS)
    if (firstLoad || justFinished) {
      terminalPolls = isActiveRun(result.status) ? 0 : TERMINAL_POLL_COUNT
      void loadAnalysis()
    }
  } catch (error) {
    if (!active || current !== sequence) return
    loaded.value = false
    showRequestError(error)
  } finally {
    if (active && current === sequence) loading.value = false
  }
}
watch(() => props.taskId, () => {
  sequence++
  analysisSequence++
  clearTimeout(timer)
  clearTimeout(analysisTimer)
  task.value = null
  loaded.value = false
  analysis.value = null
  analysisLoaded.value = false
  reportExpanded.value = false
  emit('reportToggle', false)
  observedRunning = false
  promptedHosts.clear()
  void load()
})
watch([() => task.value?.status, () => analysis.value?.status], ([taskStatus, reportStatus]) => {
  if (taskStatus === 'queued' || taskStatus === 'running' || reportStatus === 'queued' || reportStatus === 'running') {
    emit('activity')
  }
})
onMounted(() => { void load() })
onUnmounted(() => {
  active = false
  sequence++
  analysisSequence++
  clearTimeout(timer)
  clearTimeout(analysisTimer)
  emit('reportToggle', false)
})
</script>

<template>
  <section class="ai-task" :aria-label="`巡检任务 ${task?.name ?? taskId}`">
    <template v-if="loaded && task">
      <div class="ai-card-heading">
        <strong>{{ task.name }}</strong>
        <ElTag v-if="displayStatus" class="ui-execution-status" :data-execution-state="displayStatus.state" role="status" size="small">
          {{ displayStatus.label }}
        </ElTag>
      </div>
      <p class="ui-text-muted ui-execution-status" :data-execution-state="task.failed_hosts ? 'incomplete' : undefined">
        主机巡检：{{ hostProgressLabel(task) }}。
      </p>
      <div v-if="failedHosts.length" role="status" aria-label="主机巡检未完成原因">
        <p v-if="serviceFailure" class="ui-execution-status ui-execution-notice" data-execution-state="incomplete">{{ SYSTEM_ERROR_MESSAGE }}</p>
        <p v-for="host in businessFailedHosts" :key="host.id" class="ui-execution-status ui-execution-notice" data-execution-state="incomplete">
          {{ host.host_name }}（{{ host.address }}）未完成巡检：{{ inspectionFailureReason(host.failure_code) }}。
        </p>
      </div>
      <p v-if="task.hosts.some((host) => host.failure_code === 'host_key_required')" class="ui-text-muted">有主机需要确认 SSH 身份；确认后本次巡检不会自动重试，请重新发起巡检。</p>
      <template v-if="!reportExpanded">
        <div v-if="analysisLoaded && analysis" class="ai-task-analysis-status">
          <p class="ui-text-muted ui-execution-status ui-execution-notice" :data-execution-state="analysisState(analysis.status)" role="status">
            AI 报告：{{ analysisStatusLabel(analysis.status) }}<template v-if="analysis.report && analysis.status !== 'completed'">，可查看上次成功生成的报告</template>。
          </p>
          <ElButton link type="primary" :loading="analysisLoading" @click="loadAnalysis">刷新报告状态</ElButton>
        </div>
        <p v-else-if="analysisLoading" class="ui-text-muted">正在读取 AI 报告状态...</p>
        <p v-else class="ui-load-retry">AI 报告状态未加载。<ElButton @click="loadAnalysis">重试</ElButton></p>
      </template>
      <div class="ai-task-actions">
        <ElButton
          type="primary"
          :disabled="!reportExpanded && !reportAvailable"
          :aria-expanded="reportExpanded"
          :aria-controls="reportContentId"
          @click="toggleReport"
        >{{ reportExpanded ? '收起 AI 报告' : '查看 AI 报告' }}</ElButton>
        <ElButton @click="router.push({ name: 'inspection-record-detail', params: { taskId: task.id } })">查看巡检记录</ElButton>
      </div>
      <div v-show="reportExpanded" :id="reportContentId" class="inspection-detail">
        <InspectionAnalysisReport
          v-if="reportExpanded"
          :task-id="task.id"
          :task-status="task.status"
          :read-only="readOnly"
          @activity="emit('activity')"
          @analysis-change="updateExpandedAnalysis"
        />
      </div>
    </template>
    <p v-else-if="loading" class="ui-text-muted">正在读取任务...</p>
    <p v-else class="ui-load-retry">任务未加载。<ElButton @click="load">重试</ElButton></p>
  </section>
</template>
