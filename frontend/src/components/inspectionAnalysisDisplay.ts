import type { AnalysisEvidence, AnalysisIssue, AnalysisReport, AnalysisSeverity, AnalysisStatus, DiagnosticGroup } from '@/types/inspections'
import type { ExecutionState } from '@/types/executionStatus'
import { runState } from '@/components/inspectionDisplay'

export function analysisStatusLabel(status: AnalysisStatus): string {
  return { not_generated: '未生成', unavailable: '不可用', queued: '排队中', running: '生成中', completed: '已完成', failed: '生成失败', interrupted: '已中断' }[status]
}

export function analysisState(status: AnalysisStatus): ExecutionState | null {
  if (status === 'not_generated' || status === 'unavailable') {
    return null
  }
  return runState(status)
}

export type AnalysisProblem =
  | { id: string; kind: 'finding'; finding: AnalysisEvidence }
  | { id: string; kind: 'issue'; issue: AnalysisIssue; host: string }

export interface AnalysisProblemGroup {
  title: string
  problems: AnalysisProblem[]
}

export function analysisHostAddress(host: Pick<AnalysisEvidence, 'address' | 'port'>): string {
  if (host.port == null) return host.address
  const address = host.address.includes(':') && !host.address.startsWith('[') ? `[${host.address}]` : host.address
  return `${address}:${host.port}`
}

export function analysisHostLabel(host: Pick<AnalysisEvidence, 'host_name' | 'address' | 'port'>): string {
  return `${host.host_name} (${analysisHostAddress(host)})`
}

export function groupAnalysisProblems(report: AnalysisReport): AnalysisProblemGroup[] {
  const groups = new Map<string, AnalysisProblemGroup>()
  function add(title: string, problem: AnalysisProblem): void {
    const group = groups.get(title)
    if (group) group.problems.push(problem)
    else groups.set(title, { title, problems: [problem] })
  }

  for (const item of report.evidence) {
    if (item.kind !== 'finding' || item.severity === 'info') continue
    add(`${item.check_title}异常`, { id: item.id, kind: 'finding', finding: item })
  }

  const logIds = new Set(report.evidence.filter((item) => item.kind === 'log').map((item) => item.id))
  report.issues.forEach((issue, index) => {
    if (!issue.evidence_ids.some((id) => logIds.has(id))) return
    const items = report.evidence.filter((item) => issue.evidence_ids.includes(item.id))
    const hosts = new Map<string, AnalysisEvidence>()
    for (const item of items) {
      // 旧证据缺少主机身份时各自保留，不凭显示名称或地址推定为同一主机。
      const key = item.host_run_id == null ? `evidence:${item.id}` : `host:${item.host_run_id}`
      hosts.set(key, item)
    }
    const host = [...hosts.values()].map(analysisHostLabel).join('、')
    add(issue.title, { id: `issue-${index}`, kind: 'issue', issue, host })
  })
  return [...groups.values()]
}

interface LogDetail {
  id: string
  message: string
  host: string
  path: string | null
  occurrences: number | null
  firstTime: string | null
  lastTime: string | null
}

export function issueLogDetails(issue: AnalysisIssue, evidence: AnalysisEvidence[]): LogDetail[] {
  const ids = new Set(issue.evidence_ids)
  const fragments = new Map<string, AnalysisEvidence[]>()
  for (const item of evidence) {
    if (item.kind !== 'log') continue
    let key = JSON.stringify([item.host_run_id, item.group_id ?? item.id])
    if (item.host_run_id == null && item.group_id == null) {
      // 仅恢复带明确分片标记的历史持久化格式，不据此推定新证据的主机身份。
      const legacySource = item.source.replace(/（片段 \d+\/\d+）$/, '')
      if (legacySource !== item.source) key = JSON.stringify(['legacy-fragment', item.host_name, item.address, legacySource])
    }
    const parts = fragments.get(key)
    if (parts) parts.push(item)
    else fragments.set(key, [item])
  }
  return [...fragments.values()].filter((parts) => parts.some((part) => ids.has(part.id))).map((parts) => {
    const item = parts[0]!
    const content = parts.map((part) => part.content).join('')
    const source = item.source.replace(/（片段 \d+\/\d+）$/, '').replace(/ · 结果序号 \d+$/, '')
    const detail: LogDetail = {
      id: item.id, message: content, host: analysisHostLabel(item),
      path: source.startsWith('/') ? source : null,
      occurrences: item.original_lines?.length || null, firstTime: null, lastTime: null,
    }
    // 历史报告保存结果行或纯日志；新版证据保存精确报错及其采集统计。
    let metadata: unknown
    try { metadata = JSON.parse(content) } catch { return detail }
    if (typeof metadata !== 'object' || metadata === null) return detail
    if ('row' in metadata && Array.isArray(metadata.row) && metadata.row[0] === '匹配' && typeof metadata.row[1] === 'string') {
      detail.message = metadata.row[1]
      detail.occurrences = 1
      const stamp = detail.message.match(/^\[?(\d{4}[-/]\d{2}[-/]\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s{1,2}\d{1,2}\s+\d{2}:\d{2}:\d{2})\]?\s+/)
      if (stamp) detail.firstTime = detail.lastTime = stamp[1]!
      return detail
    }
    if (!('message' in metadata) || typeof metadata.message !== 'string'
      || !('result_indices' in metadata) || !Array.isArray(metadata.result_indices)
      || !metadata.result_indices.every((index: unknown) => typeof index === 'number' && Number.isInteger(index) && index > 0)
      || !('occurrences' in metadata) || typeof metadata.occurrences !== 'number' || !Number.isInteger(metadata.occurrences) || metadata.occurrences < 1
      || !('first_time' in metadata) || (metadata.first_time !== null && typeof metadata.first_time !== 'string')
      || !('last_time' in metadata) || (metadata.last_time !== null && typeof metadata.last_time !== 'string')) return detail
    detail.message = metadata.message
    detail.occurrences = metadata.occurrences
    detail.firstTime = metadata.first_time
    detail.lastTime = metadata.last_time
    return detail
  })
}

export function issueDiagnosticGroups(issue: AnalysisIssue): DiagnosticGroup[] {
  if (issue.diagnostic_groups?.length) return issue.diagnostic_groups
  return issue.diagnostic_group ? [issue.diagnostic_group] : []
}

export function analysisSeverityLabel(severity: AnalysisSeverity): string {
  return { critical: '严重', warning: '警告', info: '信息' }[severity]
}

export function analysisSeverityType(severity: AnalysisSeverity): 'danger' | 'warning' | 'info' {
  return severity === 'critical' ? 'danger' : severity
}
