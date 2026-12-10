<script setup lang="ts">
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue'
import { ElAlert, ElButton, ElDialog, ElOption, ElSelect, ElTable, ElTableColumn } from 'element-plus'
import { collectHostBasicInfo, saveHostBasicInfo } from '@/api/host_basic_info'
import { RequestCancelledError } from '@/api/http'
import { vNativeFieldAria } from '@/components/formFeedback'
import { hostDisplayName } from '@/components/hostDisplay'
import { workspaceVisibleKey } from '@/components/workspace'
import type { Host } from '@/types/api'
import type { HostBasicInfo } from '@/types/hostBasicInfo'

const props = defineProps<{ modelValue: boolean; hosts: Host[] }>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  'status-changed': []
}>()
interface Row {
  host: Host
  result: HostBasicInfo | null
  addresses: { address: string; label: string }[]
  ip: string | null
  state: 'pending' | 'collecting' | 'ready' | 'unavailable' | 'cancelled' | 'saving' | 'saved' | 'unconfirmed'
}
const visible = inject(workspaceVisibleKey, ref(true))
const rows = ref<Row[]>([])
const collecting = ref(false)
const saving = ref(false)
const saveAttempted = ref(false)
const serviceError = ref(false)
const canSave = computed(() => visible.value && !collecting.value && !saving.value && !saveAttempted.value
  && rows.value.some((row) => row.state === 'ready' && row.addresses.length)
  && rows.value.filter((row) => row.state === 'ready' && row.addresses.length).every((row) => row.addresses.some((option) => option.address === row.ip)))
let sequence = 0
let controller: AbortController | null = null

function stop() {
  sequence++
  controller?.abort()
  controller = null
  collecting.value = false
  saving.value = false
  for (const row of rows.value) {
    if (row.state === 'collecting') row.state = 'cancelled'
    if (row.state === 'saving') row.state = 'unconfirmed'
  }
}

async function collect() {
  const current = sequence
  const requestController = new AbortController()
  controller = requestController
  const isCurrent = () => current === sequence && props.modelValue && visible.value
  collecting.value = true
  try {
    for (const row of rows.value) {
      if (!isCurrent()) return
      row.state = 'collecting'
      try {
        const result = await collectHostBasicInfo(row.host, {
          signal: requestController.signal, isCurrent,
          onTrusted: () => emit('status-changed'),
        })
        if (!isCurrent()) return
        row.result = result
        const addresses = new Map<string, string[]>()
        for (const item of result.addresses) {
          const interfaces = addresses.get(item.address) ?? []
          if (!interfaces.includes(item.interface)) interfaces.push(item.interface)
          addresses.set(item.address, interfaces)
        }
        row.addresses = [...addresses].map(([address, interfaces]) => ({ address, label: `${address}（${interfaces.join('、')}）` }))
        row.ip = row.addresses.length === 1 ? row.addresses[0]!.address : null
        row.state = 'ready'
      } catch (error) {
        if (!isCurrent()) return
        row.state = error instanceof RequestCancelledError ? 'cancelled' : 'unavailable'
        serviceError.value = !(error instanceof RequestCancelledError)
        break
      }
    }
  } finally {
    if (current === sequence) {
      collecting.value = false
      controller = null
    }
  }
}

async function save() {
  if (!canSave.value) return
  const current = sequence
  saveAttempted.value = true
  saving.value = true
  serviceError.value = false
  try {
    for (const row of rows.value) {
      if (current !== sequence || !props.modelValue || !visible.value) return
      if (row.state !== 'ready' || !row.result || !row.ip) continue
      row.state = 'saving'
      try {
        await saveHostBasicInfo(row.host.id, {
          version: row.result.version, name: row.result.name, lan_ip: row.ip,
          access_snapshot: row.result.access_snapshot,
        })
        emit('status-changed')
        if (current !== sequence) return
        row.state = 'saved'
      } catch {
        emit('status-changed')
        if (current !== sequence) return
        row.state = 'unconfirmed'
        serviceError.value = true
        return
      }
    }
    emit('update:modelValue', false)
  } finally {
    if (current === sequence) saving.value = false
  }
}

watch(() => props.modelValue, (open) => {
  stop()
  if (!open) return
  rows.value = props.hosts.map((host) => ({ host, result: null, addresses: [], ip: null, state: 'pending' }))
  saveAttempted.value = false
  serviceError.value = false
  if (visible.value) void collect()
}, { immediate: true, flush: 'sync' })
watch(visible, (isVisible) => { if (!isVisible) stop() }, { flush: 'sync' })
onBeforeUnmount(stop)

function close(value: boolean) {
  if (!value && saving.value) return
  emit('update:modelValue', value)
}
</script>

<template>
  <ElDialog
    :model-value="modelValue"
    title="批量获取基础信息"
    align-center
    width="min(var(--ui-dialog-width), calc(100vw - 32px))"
    :close-on-click-modal="false"
    :close-on-press-escape="!saving"
    :show-close="!saving"
    @update:model-value="close"
  >
    <div class="ui-form batch-info-form">
      <p class="ui-text-muted">共 {{ rows.length }} 台</p>
      <ElAlert v-if="serviceError" title="当前服务异常，请稍后再试/联系管理员或开发者" type="error" :closable="false" show-icon />
      <div class="ui-table-wrap batch-info-table-wrap">
        <ElTable :data="rows" row-key="host.id" class="ui-table batch-info-table" :cell-style="{ height: '68px' }">
          <ElTableColumn label="主机" min-width="160">
            <template #default="{ row }">
              <div class="batch-info-value">{{ hostDisplayName(row.host) }}</div>
              <div class="ui-item-secondary batch-info-value">{{ row.host.address }}:{{ row.host.port }}</div>
              <div v-if="row.state === 'unconfirmed'" class="ui-item-secondary" role="status">需核实此次保存结果</div>
            </template>
          </ElTableColumn>
          <ElTableColumn label="主机名" min-width="160">
            <template #default="{ row }">
              <div v-if="row.result" class="batch-info-value">{{ row.result.name }}</div>
              <div v-else-if="!collecting" class="batch-info-value">未获得采集结果</div>
              <div class="ui-item-secondary batch-info-value">当前：{{ row.host.name || '未填写' }}</div>
            </template>
          </ElTableColumn>
          <ElTableColumn label="局域网 IP" min-width="220">
            <template #default="{ row }">
              <div class="batch-info-ip-control">
                <ElSelect
                  v-if="row.result && row.addresses.length"
                  v-model="row.ip"
                  v-native-field-aria
                  :aria-label="`${hostDisplayName(row.host)} ${row.host.address}:${row.host.port} 保存为局域网 IP（必选）`"
                  :disabled="collecting || saving || saveAttempted || !visible"
                  placeholder="请选择 IP"
                  class="full-width"
                >
                  <ElOption v-for="option in row.addresses" :key="option.address" :value="option.address" :label="option.address">
                    {{ option.label }}
                  </ElOption>
                </ElSelect>
                <div v-else-if="row.result" class="batch-info-value batch-info-ip-unavailable">未采集到可选 IP，无法保存。</div>
              </div>
              <div class="ui-item-secondary batch-info-value">当前：{{ row.host.lan_ip || '未填写' }}</div>
            </template>
          </ElTableColumn>
        </ElTable>
      </div>
      <p v-if="rows.some((row) => row.state === 'unconfirmed')" role="status">请关闭弹窗并刷新资产列表核实，勿直接重复保存。</p>
    </div>
    <template #footer>
      <ElButton :disabled="saving" @click="close(false)">关闭</ElButton>
      <ElButton type="primary" :loading="collecting || saving" :disabled="!canSave" @click="save">{{ collecting ? '采集中…' : '保存基础信息' }}</ElButton>
    </template>
  </ElDialog>
</template>

<style scoped>
.batch-info-form,
.batch-info-table-wrap { min-width: 0; }
.batch-info-table { width: 100%; min-width: 0; }
.batch-info-ip-control { display: flex; align-items: center; height: var(--ui-control-height); }
.batch-info-ip-unavailable { font-size: var(--ui-font-size-small); line-height: var(--ui-line-height-small); }
.batch-info-value { overflow-wrap: anywhere; }
</style>
