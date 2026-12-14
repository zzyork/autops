<script setup lang="ts">
import FieldError from '../../frontend/src/components/FieldError.vue'

export type ResourceDraft = { secondsEnabled: boolean; seconds: string; tokensEnabled: boolean; tokens: string }
export type ResourceErrors = Partial<Record<'seconds' | 'tokens', string>>
const draft = defineModel<ResourceDraft>({ required: true })
withDefaults(defineProps<{ prefix: string; errors: ResourceErrors; disabled?: boolean }>(), { disabled: false })
</script>

<template>
  <div class="resource-fields ui-form">
    <div class="field-grid">
      <div class="field">
        <label :for="`${prefix}-seconds-enabled`" class="resource-enable">
          <input :id="`${prefix}-seconds-enabled`" v-model="draft.secondsEnabled" type="checkbox" name="limit_active_time" :disabled="disabled">
          限制累计活跃时长
        </label>
        <div v-if="draft.secondsEnabled" class="resource-number">
          <label :for="`${prefix}-seconds`" class="resource-unit-label">时长上限（秒）</label>
          <input :id="`${prefix}-seconds`" v-model="draft.seconds" name="active_seconds" inputmode="numeric" autocomplete="off" :disabled="disabled"
            type="text" :aria-invalid="!!errors.seconds" :aria-describedby="errors.seconds ? `${prefix}-seconds-error` : undefined">
        </div>
        <FieldError v-if="errors.seconds" :id="`${prefix}-seconds-error`" :message="errors.seconds" />
      </div>
      <div class="field">
        <label :for="`${prefix}-tokens-enabled`" class="resource-enable">
          <input :id="`${prefix}-tokens-enabled`" v-model="draft.tokensEnabled" type="checkbox" name="limit_tokens" :disabled="disabled">
          限制累计 Token 用量
        </label>
        <div v-if="draft.tokensEnabled" class="resource-number">
          <label :for="`${prefix}-tokens`" class="resource-unit-label">用量上限（Token）</label>
          <input :id="`${prefix}-tokens`" v-model="draft.tokens" name="total_tokens" inputmode="numeric" autocomplete="off" :disabled="disabled"
            type="text" :aria-invalid="!!errors.tokens" :aria-describedby="errors.tokens ? `${prefix}-tokens-error` : undefined">
        </div>
        <FieldError v-if="errors.tokens" :id="`${prefix}-tokens-error`" :message="errors.tokens" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.resource-fields { padding: 0; }
.resource-enable { display: flex; align-items: center; gap: var(--ui-space-2); min-height: var(--ui-control-height); }
.resource-enable input { width: var(--ui-icon-size); height: var(--ui-icon-size); margin: 0; }
.resource-number { display: grid; gap: var(--ui-space-1); }
.resource-unit-label { color: var(--ui-text-secondary); font-size: var(--ui-font-size-small); line-height: var(--ui-line-height-small); }
.resource-number input { width: 100%; height: var(--ui-control-height); padding: 0 var(--ui-space-2); border: 1px solid var(--ui-control-border); border-radius: var(--ui-control-radius); background: var(--ui-surface); color: var(--ui-text); font-variant-numeric: tabular-nums; }
.resource-number input[aria-invalid="true"] { border-color: var(--ui-danger); }
.resource-number input:disabled { background: var(--ui-disabled-bg); color: var(--ui-disabled-text); cursor: not-allowed; }
</style>
