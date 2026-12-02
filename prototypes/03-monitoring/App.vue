<script setup lang="ts">
import { shallowRef } from 'vue'
import { ElButton, ElDrawer, ElTag } from 'element-plus'
import DetailSections from './DetailSections.vue'

const detailOpen = shallowRef(false)
const activeDetail = shallowRef({ id: 'evidence', label: '分析依据' })
const details = [
  { id: 'alerts', label: '关联告警（3）' },
  { id: 'evidence', label: '分析依据' },
  { id: 'diagnosis', label: '完整诊断' },
  { id: 'timeline', label: '时间线' },
]
function showDetail(detail: { id: string; label: string }) {
  activeDetail.value = detail
  detailOpen.value = true
}
</script>

<template>
  <a href="#detail" class="skip-link">跳到故障详情</a>
  <div class="workspace console-page">
    <header class="console-topbar"><div class="brand"><span class="brand-mark">a.</span>autops</div><span class="console-version">页面原型 · 示例数据</span></header>
    <aside class="console-sidebar" aria-label="导航位置示意">
      <div class="console-sidebar-heading">控制台</div>
      <div class="nav-static">AI 对话</div>
      <div class="nav-group">资产管理</div><div class="nav-static indent">主机管理</div>
      <div class="nav-group">巡检管理</div><div class="nav-static indent">巡检任务</div><div class="nav-static indent">巡检记录</div>
      <div class="nav-group">监控与故障</div><div class="nav-static indent">监控总览</div><div class="nav-static indent">告警中心</div><div class="nav-static indent current">故障事件</div>
      <div class="nav-group">配置管理</div><div class="nav-static indent">模型配置</div><div class="nav-static indent">巡检规则</div><div class="nav-static indent">监控接入</div>
    </aside>
    <div class="console-content">
      <div class="workspace-strip"><span>故障事件</span><span class="selected-workspace">故障详情</span></div>
      <main id="detail" class="prototype-main" tabindex="-1">
        <section class="ui-panel incident" aria-labelledby="incident-title">
          <header class="incident-heading">
            <div class="title-line"><h1 id="incident-title">生产 Web 主机资源异常</h1><ElTag type="danger">活跃</ElTag></div>
            <p class="incident-meta">严重 · web-prod-01 等 2 个监控对象 · 首次发现于 13:32</p>
          </header>

          <section class="analysis" aria-labelledby="analysis-title">
            <div class="section-header"><h2 id="analysis-title">AI 判断</h2><span class="ui-text-muted">13:40 更新</span></div>
            <h3>疑似应用进程持续占用 CPU，伴随内存压力</h3>
            <p>CPU 和内存持续处于高位。日志证据未能取得，具体根因仍待确认。</p>
            <div class="key-evidence" aria-label="关键依据"><span>CPU <strong>96.8%</strong></span><span>内存 <strong>91.2%</strong></span><span class="evidence-missing">日志未能取得</span></div>
          </section>

          <section class="next-step" aria-labelledby="next-title">
            <div><h2 id="next-title">下一步</h2><p>资源占用检查正在执行，等待结果后再决定处置。</p></div>
            <ElButton type="primary" @click="showDetail({ id: 'operations', label: '处置进度' })">查看处置进度</ElButton>
          </section>

          <footer class="incident-footer">
            <nav class="detail-links" aria-label="查看故障明细"><ElButton v-for="item in details" :key="item.id" link type="primary" @click="showDetail(item)">{{ item.label }}</ElButton></nav>
            <div class="closure"><ElButton disabled aria-describedby="close-reason">关闭事件</ElButton><span id="close-reason">告警未全部恢复，且检查仍在执行</span></div>
          </footer>
        </section>

        <details class="other-actions"><summary>其他操作</summary><div class="other-actions-content"><ElButton disabled>询问 AI</ElButton><ElButton disabled>重新诊断</ElButton><ElButton disabled>合并事件</ElButton><span class="ui-field-hint">本轮为布局预览，以上业务操作尚未接入。</span></div></details>
      </main>
    </div>
    <ElDrawer v-model="detailOpen" :title="activeDetail.label" size="800px" class="incident-drawer" destroy-on-close><DetailSections :section="activeDetail.id"/></ElDrawer>
  </div>
</template>

<style scoped>
.prototype-main { padding: var(--ui-page-padding); font-size: var(--ui-font-size-base); }
.workspace-strip { height: var(--ui-tabs-height); background: var(--ui-surface-muted); border-bottom: 1px solid var(--ui-border); display: flex; gap: var(--ui-space-1); padding: var(--ui-space-1) var(--ui-space-3) 0; font-size: var(--ui-font-size-base); }
.workspace-strip span { padding: var(--ui-space-2) var(--ui-space-3); background: var(--ui-surface); border: 1px solid var(--ui-border); }
.workspace-strip .selected-workspace { background: var(--ui-primary-soft); color: var(--ui-primary); box-shadow: inset 0 2px var(--ui-primary); }
.nav-static, .nav-group { min-height: var(--ui-menu-item-height); padding: var(--ui-space-2) var(--ui-space-4); font-size: var(--ui-font-size-base); }
.nav-group { margin-top: var(--ui-space-2); border-top: 1px solid var(--ui-border); font-weight: 600; }
.indent { padding-left: var(--ui-space-8); }
.current { background: var(--ui-primary-soft); color: var(--ui-primary); border-left: 3px solid var(--ui-primary); font-weight: 600; }
.incident { padding: var(--ui-panel-padding); }
.incident-heading { padding-bottom: var(--ui-space-6); border-bottom: 1px solid var(--ui-border); }
.title-line { display: flex; gap: var(--ui-space-3); align-items: center; }
.title-line h1 { margin: 0; font-size: var(--ui-font-size-title); line-height: var(--ui-line-height-title); }
.incident-meta { color: var(--ui-text-secondary); margin: var(--ui-space-2) 0 0; }
.analysis { padding: var(--ui-space-6) 0; }
.analysis .section-header { margin-bottom: var(--ui-space-4); }
.analysis h3 { font-size: var(--ui-font-size-section); margin: 0 0 var(--ui-space-2); font-weight: 600; }
.analysis p { margin: 0; color: var(--ui-text-secondary); }
.key-evidence { display: flex; align-items: center; gap: var(--ui-space-6); margin-top: var(--ui-space-4); color: var(--ui-text-secondary); font-size: var(--ui-font-size-small); }
.key-evidence strong { color: var(--ui-text); font-size: var(--ui-font-size-base); font-variant-numeric: tabular-nums; margin-left: var(--ui-space-1); }
.evidence-missing { color: var(--ui-warning); }
.next-step { display: flex; align-items: center; justify-content: space-between; gap: var(--ui-space-6); padding: var(--ui-space-4); background: var(--ui-primary-soft); border-left: 3px solid var(--ui-primary); border-radius: var(--ui-control-radius); }
.next-step h2 { margin: 0; font-size: var(--ui-font-size-section); line-height: var(--ui-line-height-section); }
.next-step p { margin: var(--ui-space-1) 0 0; color: var(--ui-text-secondary); }
.incident-footer { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: var(--ui-space-4); padding-top: var(--ui-space-6); }
.detail-links { display: flex; gap: var(--ui-space-4); }
.detail-links .el-button + .el-button { margin-left: 0; }
.closure { display: flex; gap: var(--ui-space-2); align-items: center; font-size: var(--ui-font-size-small); color: var(--ui-text-secondary); }
.other-actions { margin: var(--ui-space-4) var(--ui-space-4) 0; color: var(--ui-text-secondary); }
.other-actions summary { cursor: pointer; width: fit-content; }
.other-actions-content { display: flex; flex-wrap: wrap; align-items: center; gap: var(--ui-space-2); margin-top: var(--ui-space-3); }
.other-actions-content .el-button + .el-button { margin-left: 0; }
.skip-link { position: fixed; top: -60px; left: var(--ui-space-4); z-index: 100; padding: var(--ui-space-2); background: var(--ui-surface); }
.skip-link:focus { top: var(--ui-space-2); }
</style>
