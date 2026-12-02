<script setup lang="ts">
import { ElAlert, ElTag } from 'element-plus'
defineProps<{ section: string }>()
const alerts = [
  { name: 'HostHighCpuLoad', object: 'web-prod-01 · 10.20.1.21', value: '96.8%', since: '13:32', status: '触发中' },
  { name: 'HostMemoryPressure', object: 'web-prod-01 · 10.20.1.21', value: '91.2%', since: '13:34', status: '触发中' },
  { name: 'NodeExporterDown', object: '10.20.1.27 · 未关联资产', value: '未取得', since: '13:36', status: '已恢复（推送）' },
]
</script>

<template>
  <div v-if="section === 'diagnosis'">
    <div class="section-header"><h2>AI 诊断</h2><ElTag type="success">已完成 · 自动诊断 #1</ElTag></div>
    <p class="ui-text-muted">诊断时间 13:40 · 证据窗口 13:02—13:40 · 示例数据</p>
    <h3 class="subheading">疑似应用进程持续占用 CPU，伴随内存压力</h3>
    <p>CPU 占用在 13:32 后持续高于 90%，与告警触发时间一致。当前日志证据未能取得，尚不能确定具体进程及根因。</p>
    <div class="finding"><strong>建议下一步</strong><p>询问 AI，检查资源占用最高的进程和近期应用变更；审阅处置计划后再决定是否执行。</p></div>
    <p class="ui-field-hint">诊断结论不代表故障已恢复。后续手动诊断作为独立记录保留。</p>
  </div>
  <div v-else-if="section === 'alerts'">
    <div class="section-header"><h2>关联告警</h2><span class="ui-text-muted">3 条 · 2 条触发中</span></div>
    <table class="preview-table"><thead><tr><th scope="col">告警</th><th scope="col">监控对象 / 关联资产</th><th scope="col">当前值</th><th scope="col">首次触发</th><th scope="col">状态 / 来源</th></tr></thead><tbody><tr v-for="alert in alerts" :key="alert.name"><td>{{ alert.name }}</td><td>{{ alert.object }}</td><td>{{ alert.value }}</td><td>{{ alert.since }}</td><td>{{ alert.status }}</td></tr></tbody></table>
    <p class="ui-field-hint">未关联对象仍参与故障与证据分析，不能作为命令执行目标。</p>
  </div>
  <div v-else-if="section === 'evidence'">
    <div class="section-header"><h2>证据</h2><span class="ui-text-muted">13:02—13:40 · 本次诊断快照</span></div>
    <div class="evidence-grid">
      <div class="evidence-box"><div class="section-header"><strong>指标</strong><ElTag type="success">已取得</ElTag></div><div class="metric">96.8% <span>CPU 使用率</span></div><svg class="sparkline" viewBox="0 0 400 60" role="img" aria-label="CPU 使用率在告警触发后从约百分之三十升至百分之九十以上"><path d="M0 50H400M0 25H400" class="grid-line"/><path d="M0 48L28 46L56 49L84 44L112 47L140 43L168 45L196 25L224 10L252 8L280 12L308 7L336 10L364 6L400 8" class="metric-line"/></svg><div class="axis"><span>13:02</span><span>13:32 告警触发</span><span>13:40</span></div></div>
      <div class="evidence-box"><div class="section-header"><strong>日志</strong><ElTag type="warning">未能取得</ElTag></div><p>本次诊断未能取得日志证据。</p><ElAlert title="当前服务异常，请稍后再试/联系管理员或开发者" type="warning" :closable="false"/><p class="ui-field-hint">没有日志证据，不能据此判断日志为空或系统正常。</p></div>
    </div>
  </div>
  <div v-else-if="section === 'operations'">
    <div class="section-header"><h2>运维处置</h2><span class="ui-text-muted">1 个来源会话</span></div>
    <table class="preview-table"><thead><tr><th scope="col">来源会话</th><th scope="col">来源事件</th><th scope="col">计划</th><th scope="col">命令状态</th></tr></thead><tbody><tr><td>检查 web-prod-01 资源占用</td><td>INC-20261201-008</td><td>只读检查 · 已确认</td><td><ElTag>执行中</ElTag></td></tr></tbody></table>
    <p class="ui-field-hint">命令执行成功不等于故障恢复。关闭前须等待本事件及合并子事件的诊断和来源会话命令结束。</p>
  </div>
  <div v-else-if="section === 'timeline'">
    <div class="section-header"><h2>时间线</h2></div>
    <ol class="timeline"><li><time>13:43</time><div><strong>开始执行只读检查</strong><p>来源会话：检查 web-prod-01 资源占用</p></div></li><li><time>13:40</time><div><strong>自动诊断完成</strong><p>指标已取得；日志未能取得。故障仍为活跃。</p></div></li><li><time>13:36</time><div><strong>收到告警恢复推送</strong><p>NodeExporterDown 已恢复，其余告警仍在触发。</p></div></li><li><time>13:32</time><div><strong>创建故障事件</strong><p>收到 HostHighCpuLoad 告警，按 Alertmanager 分组建立事件。</p></div></li></ol>
  </div>
</template>

<style scoped>
.subheading { font-size: var(--ui-font-size-section); margin: var(--ui-space-4) 0 var(--ui-space-2); }
.finding { border-left: 3px solid var(--ui-primary); padding: var(--ui-space-3) var(--ui-space-4); background: var(--ui-primary-soft); margin: var(--ui-space-4) 0; }
.finding p { margin-bottom: 0; }
.evidence-grid { display: grid; grid-template-columns: 1fr 1fr; gap: var(--ui-space-4); }
.evidence-box { border: 1px solid var(--ui-border); border-radius: var(--ui-control-radius); padding: var(--ui-space-4); min-width: 0; }
.metric { font-size: 28px; font-weight: 600; font-variant-numeric: tabular-nums; }.metric span { font-size: var(--ui-font-size-small); font-weight: 400; color: var(--ui-text-secondary); }
.sparkline { width: 100%; height: 80px; margin-top: var(--ui-space-4); }.metric-line { fill: none; stroke: var(--ui-primary); stroke-width: 2; }.grid-line { fill: none; stroke: var(--ui-border); }
.axis { display: flex; justify-content: space-between; font-size: var(--ui-font-size-small); color: var(--ui-text-secondary); }
.preview-table { border-collapse: collapse; width: 100%; text-align: left; font-variant-numeric: tabular-nums; }
.preview-table th { background: var(--ui-surface-muted); font-weight: 600; }.preview-table th, .preview-table td { padding: var(--ui-space-2) var(--ui-space-3); border-bottom: 1px solid var(--ui-border); height: var(--ui-table-row-height); overflow-wrap: anywhere; }.preview-table tr:hover td { background: var(--ui-row-hover); }
.timeline { padding: 0; list-style: none; margin: 0; }.timeline li { display: flex; gap: var(--ui-space-6); border-bottom: 1px solid var(--ui-border); padding: var(--ui-space-3) 0; }.timeline time { color: var(--ui-text-secondary); font-variant-numeric: tabular-nums; }.timeline p { margin: var(--ui-space-1) 0; color: var(--ui-text-secondary); }
</style>
