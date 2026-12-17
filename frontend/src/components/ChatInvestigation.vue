<script setup lang="ts">
import { ElButton } from 'element-plus'
import type { AgentTask } from '@/types/ai'

defineProps<{ task: AgentTask; busy: boolean }>()
const emit = defineEmits<{ resume: [] }>()
</script>

<template>
  <div v-if="task.status === 'paused' || task.status === 'interrupted'" class="ai-resume">
    <p role="status">{{ task.status === 'interrupted' ? '本次任务已中断。' : '本次任务已暂停。' }}</p>
    <ElButton v-if="task.allowed_actions.includes('resume')" type="primary" :disabled="busy" @click="emit('resume')">
      继续
    </ElButton>
  </div>
</template>

<style scoped>
.ai-resume { display: grid; justify-items: start; gap: var(--ui-space-2); font-variant-numeric: tabular-nums; }
</style>
