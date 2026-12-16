<script setup lang="ts">
import { nextTick } from 'vue'
import { ElButton } from 'element-plus'
import { SYSTEM_ERROR_MESSAGE } from '@/api/http'

const props = defineProps<{
  retry: () => Promise<unknown>
  label?: string
  disabled?: boolean
}>()

async function retry(event: MouseEvent) {
  const region = (event.currentTarget as HTMLElement).closest<HTMLElement>('.ui-form, .console-main')!
  await props.retry()
  await nextTick()
  if (!region.isConnected || document.activeElement !== document.body) return
  const target = region.querySelector<HTMLElement>('.asset-error button:enabled')
    ?? region.querySelector<HTMLElement>('[data-recovery-focus]:enabled, .field input:enabled')
  target?.focus()
}
</script>

<template>
  <div class="ui-load-retry asset-error" role="status">
    <strong v-if="label">{{ label }}未加载</strong>
    <span>{{ SYSTEM_ERROR_MESSAGE }}</span>
    <ElButton native-type="button" :disabled="disabled" @click="retry">重试</ElButton>
  </div>
</template>

<style scoped>
.asset-error { flex-wrap: wrap; justify-content: center; text-align: center; background: var(--ui-danger-soft); border-radius: var(--ui-control-radius); }
.asset-error strong { color: var(--ui-danger); }
.ui-panel > .asset-error { margin-bottom: var(--ui-space-4); }
.asset-error.list-error { flex-direction: column; min-height: 200px; background: var(--ui-surface); }
</style>
