<script setup lang="ts">
import { ref, watch } from 'vue'
import DisclosurePanel from '@/components/DisclosurePanel.vue'

const props = defineProps<{
  progress?: string
  reasoning?: string
  streaming?: boolean
}>()

const expanded = ref(props.streaming === true && !!props.reasoning)

watch(() => [props.reasoning, props.streaming], ([reasoning, streaming], [previousReasoning]) => {
  if (streaming && reasoning && !previousReasoning) expanded.value = true
  if (!streaming) expanded.value = false
})
</script>

<template>
  <div v-if="progress || reasoning" class="ai-response-progress">
    <p v-if="progress" class="ai-response-progress-status ui-text-muted" role="status">{{ progress }}</p>
    <DisclosurePanel v-if="reasoning" v-model="expanded" label="思考内容" context="当前助手回复" compact>
      <p class="ai-reasoning-text" aria-live="off">{{ reasoning }}</p>
    </DisclosurePanel>
  </div>
</template>

<style scoped>
.ai-response-progress { min-width: 0; }
.ai-response-progress-status { margin: var(--ui-space-2) 0; }
.ai-reasoning-text { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
