<script setup lang="ts">
import { onBeforeUnmount } from 'vue'
import { ElButton } from 'element-plus'
import { Download } from '@element-plus/icons-vue'
import type { ChatInspection } from '@/components/chatInspections'
import { isActiveRun } from '@/components/inspectionDisplay'
import { downloadInspectionAnalysis, downloadInspectionArchive, downloadingAnalyses, downloadingArchives } from '@/components/inspectionDownloads'
import { timeLabel } from '@/components/timeDisplay'

const props = defineProps<{ inspection: ChatInspection }>()
const { taskId, task, analysis, loading, analysisLoading, reportExpanded, load, loadAnalysis } = props.inspection
let active = true
onBeforeUnmount(() => { active = false })

function downloadArchive() {
  if (task.value) return downloadInspectionArchive(task.value, () => active && task.value?.id === taskId)
}
</script>

<template>
  <section class="ai-inspection-downloads" :aria-label="task ? `巡检报告：${task.name}` : '巡检报告'">
    <template v-if="task">
      <div class="ai-card-heading"><strong>{{ task.name }}</strong></div>
      <template v-if="!isActiveRun(task.status)">
        <span v-if="analysis?.report && analysis.status !== 'completed'" class="ui-text-muted">
          上次成功报告生成于 {{ timeLabel(analysis.report.generated_at) }}
        </span>
        <div class="ai-task-actions">
          <ElButton link type="primary" :icon="Download" :loading="downloadingArchives.has(taskId)" @click="downloadArchive">下载原始巡检报告（ZIP）</ElButton>
          <ElButton v-if="analysis?.report" link type="primary" :icon="Download" :loading="downloadingAnalyses.has(taskId)"
            @click="downloadInspectionAnalysis(taskId, analysis.report)">下载 AI 分析报告（TXT）</ElButton>
          <ElButton v-else-if="!reportExpanded && analysis?.status !== 'queued' && analysis?.status !== 'running'"
            link type="primary" :loading="analysisLoading" @click="loadAnalysis">刷新报告状态</ElButton>
        </div>
      </template>
    </template>
    <p v-else-if="loading" class="ui-text-muted">正在读取巡检任务…</p>
    <p v-else class="ai-task-actions ui-text-muted">任务未加载。<ElButton link type="primary" @click="load">重试</ElButton></p>
  </section>
</template>

<style scoped>
.ai-inspection-downloads {
  display: grid;
  gap: var(--ui-space-2);
  margin-top: var(--ui-space-2);
  padding-inline: var(--ui-space-3);
}
</style>
