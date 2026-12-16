import { onScopeDispose, shallowReactive, shallowRef, watch, type Ref } from 'vue'
import { HttpError } from '@/api/http'
import { getInspectionAnalysis, getInspectionTask } from '@/api/inspections'
import { showRequestError } from '@/components/feedback'
import { isActiveRun } from '@/components/inspectionDisplay'
import type { AnalysisResponse, TaskDetail } from '@/types/inspections'

const POLL_MS = 1000
const ANALYSIS_POLL_MS = 2000
const TERMINAL_POLL_COUNT = 5

function createInspection(taskId: string, hasCard: boolean) {
  const task = shallowRef<TaskDetail | null>(null)
  const analysis = shallowRef<AnalysisResponse | null>(null)
  const loading = shallowRef(false)
  const analysisLoading = shallowRef(false)
  const reportExpanded = shallowRef(false)
  let active = true
  let timer: ReturnType<typeof setTimeout> | undefined
  let analysisTimer: ReturnType<typeof setTimeout> | undefined
  let analysisSequence = 0
  let terminalPolls = 0

  function stopAnalysis() {
    analysisSequence++
    clearTimeout(analysisTimer)
    analysisLoading.value = false
  }

  async function loadAnalysis() {
    if (!active || reportExpanded.value || analysisLoading.value) return
    clearTimeout(analysisTimer)
    const current = ++analysisSequence
    analysisLoading.value = true
    try {
      const result = await getInspectionAnalysis(taskId)
      if (current !== analysisSequence) return
      if (result.task_id !== taskId) throw new HttpError()
      analysis.value = result
      const taskActive = task.value !== null && isActiveRun(task.value.status)
      if (!taskActive && result.status === 'not_generated') terminalPolls = Math.max(0, terminalPolls - 1)
      if (taskActive || result.status === 'queued' || result.status === 'running'
        || (hasCard && result.status === 'not_generated' && terminalPolls > 0)) {
        analysisTimer = setTimeout(loadAnalysis, ANALYSIS_POLL_MS)
      }
    } catch (error) {
      if (current !== analysisSequence) return
      analysis.value = null
      showRequestError(error)
    } finally {
      if (current === analysisSequence) analysisLoading.value = false
    }
  }

  async function load() {
    if (!active || loading.value) return
    clearTimeout(timer)
    loading.value = true
    try {
      const result = await getInspectionTask(taskId)
      if (!active) return
      if (result.id !== taskId) throw new HttpError()
      const firstLoad = !task.value
      task.value = result
      const running = isActiveRun(result.status)
      if (running) {
        timer = setTimeout(load, POLL_MS)
        if (!firstLoad || !hasCard) return
      }
      // 任务卡已在首次读取时查询分析，失败后不因巡检结束自动重试。
      if (!firstLoad && hasCard && !analysis.value) return
      terminalPolls = running ? 0 : TERMINAL_POLL_COUNT
      void loadAnalysis()
    } catch (error) {
      if (!active) return
      stopAnalysis()
      task.value = null
      analysis.value = null
      showRequestError(error)
    } finally {
      if (active) loading.value = false
    }
  }

  function setExpanded(expanded: boolean) {
    reportExpanded.value = expanded
    stopAnalysis()
    if (!expanded && hasCard) void loadAnalysis()
  }

  function setCard(visible: boolean) {
    if (hasCard === visible) return
    hasCard = visible
    if (!visible && reportExpanded.value) {
      reportExpanded.value = false
      if (analysis.value?.status === 'queued' || analysis.value?.status === 'running') void loadAnalysis()
    }
  }

  function dispose() {
    active = false
    clearTimeout(timer)
    stopAnalysis()
  }

  void load()
  return { taskId, task, analysis, loading, analysisLoading, reportExpanded, load, loadAnalysis, setExpanded, setCard, dispose }
}

export type ChatInspection = ReturnType<typeof createInspection>

// 同一会话中的多条回复和原计划卡共用一份任务及报告，最后一个入口消失时停止观察。
export function useChatInspections(sessionId: Ref<string | null>, sources: () => Map<string, boolean>) {
  const inspections = shallowReactive(new Map<string, ChatInspection>())
  watch([sessionId, sources], ([session, tasks], [previous]) => {
    for (const [id, inspection] of inspections) {
      if (session !== previous || !tasks.has(id)) {
        inspection.dispose()
        inspections.delete(id)
      }
    }
    for (const [id, hasCard] of tasks) {
      const inspection = inspections.get(id)
      if (inspection) inspection.setCard(hasCard)
      else inspections.set(id, createInspection(id, hasCard))
    }
  }, { immediate: true })
  onScopeDispose(() => inspections.forEach((inspection) => inspection.dispose()))
  return inspections
}
