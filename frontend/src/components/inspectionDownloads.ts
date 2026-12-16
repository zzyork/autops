import { shallowReactive } from 'vue'
import { getInspectionReportArchive } from '@/api/inspections'
import { showRequestError } from '@/components/feedback'
import { analysisHostLabel, analysisSeverityLabel as severityLabel, groupAnalysisProblems, issueDiagnosticGroups } from '@/components/inspectionAnalysisDisplay'
import { isActiveRun, runLabel } from '@/components/inspectionDisplay'
import { timeLabel } from '@/components/timeDisplay'
import type { AnalysisIssue, AnalysisReport, TaskSummary } from '@/types/inspections'

export const downloadingArchives = shallowReactive(new Set<string>())
export const downloadingAnalyses = shallowReactive(new Set<string>())

async function saveFile(blob: Blob, filename: string): Promise<void> {
  const link = document.createElement('a')
  const url = URL.createObjectURL(blob)
  try {
    link.href = url
    link.download = filename
    document.body.append(link)
    link.click()
  } finally {
    link.remove()
    // 在浏览器接管下载前保留对象 URL 和该文件的重复点击保护。
    await new Promise<void>((resolve) => setTimeout(resolve, 1000))
    URL.revokeObjectURL(url)
  }
}

export async function downloadInspectionArchive(task: TaskSummary, isCurrent: () => boolean): Promise<void> {
  const { id } = task
  if (isActiveRun(task.status) || downloadingArchives.has(id)) return
  downloadingArchives.add(id)
  try {
    const archive = await getInspectionReportArchive(id)
    if (isCurrent()) await saveFile(archive, `inspection-${id}.zip`)
  } catch (error) {
    if (isCurrent()) showRequestError(error)
  } finally {
    downloadingArchives.delete(id)
  }
}

export async function downloadInspectionAnalysis(taskId: string, report: AnalysisReport): Promise<void> {
  if (downloadingAnalyses.has(taskId)) return
  downloadingAnalyses.add(taskId)
  try {
    const content = analysisText(report)
    await saveFile(new Blob([content], { type: 'text/plain;charset=utf-8' }), '巡检AI汇报.txt')
  } catch (error) {
    showRequestError(error)
  } finally {
    downloadingAnalyses.delete(taskId)
  }
}

function analysisText(value: AnalysisReport): string {
  const ids = new Set(value.issues.flatMap((issue) => issue.evidence_ids))
  const analyzedLogEvidence = value.evidence.filter((item) => item.kind === 'log' && ids.has(item.id))
  const issueLines = (issue: AnalysisIssue, host: string) => [
    `[${severityLabel(issue.severity)}] ${issue.title} · ${host}`,
    ...(issue.log_source != null ? [`日志文件路径 / 来源：${issue.log_source}`] : []),
    ...(issue.log_message != null ? [`报错内容：${issue.log_message}`] : []),
    ...issueDiagnosticGroups(issue).flatMap((group) => [
      `诊断组：${group.id}；${group.host_count} 台主机；${group.occurrences} 次来源观察`,
      `报错模板：${group.template}`,
      ...group.observations.map((item) => `${analysisHostLabel(item)} · ${item.source} · ${item.occurrences} 次 · ${item.first_time ?? '时间未知'} 至 ${item.last_time ?? '时间未知'}`),
    ]),
    `报错原因：${issue.analysis}`,
    `处理手段建议：${issue.recommendation}`,
    `证据：${issue.evidence_ids.join('、') || '无'}`,
    '',
  ]
  return [
    '巡检 AI 汇报', `任务：${value.task_name}（${runLabel(value.task_status)}）`,
    `采集开始：${timeLabel(value.inspection_started_at)}；结束：${timeLabel(value.inspection_finished_at)}`,
    `生成时间：${timeLabel(value.generated_at)}`, `模型：${value.model_name} (v${value.model_version})`,
    `范围：${value.host_count} 台主机，${value.finding_count} 条发现，${value.log_count} 条日志`,
    ...groupAnalysisProblems(value).flatMap((group) => [
      '', `${group.title}（${group.problems.length} 项）`,
      ...group.problems.flatMap((problem) => {
        if (problem.kind === 'issue') return issueLines(problem.issue, problem.host)
        const item = problem.finding
        return [`[${severityLabel(item.severity)}] ${analysisHostLabel(item)} · ${item.check_title}：${item.content}`]
      }),
    ]),
    ...(analyzedLogEvidence.length ? [
      '', '日志证据',
      ...analyzedLogEvidence.flatMap((item) => [
        `[${item.id}] ${severityLabel(item.severity)} / 日志 / ${analysisHostLabel(item)}`,
        `${item.check_title} / ${item.source}${item.source_table_index != null ? ` / 来源表 ${item.source_table_index}` : ''}`, item.content,
        ...(item.original_lines ?? []).map((line, index) => item.original_indices?.[index] != null ? `结果行 ${item.original_indices[index]}：${line}` : line), '',
      ]),
    ] : []),
  ].join('\n')
}
