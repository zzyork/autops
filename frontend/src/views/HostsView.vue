<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, useId, watch } from 'vue'
import {
  ElAlert, ElButton, ElDialog, ElDropdown, ElDropdownItem, ElDropdownMenu, ElEmpty, ElForm, ElIcon, ElInput,
  ElLoading, ElMessage, ElMessageBox, ElOption, ElSelect, ElTable, ElTableColumn,
} from 'element-plus'
import { ArrowDown } from '@element-plus/icons-vue'
import { useHostColumnWidths } from '@/components/hostColumnWidths'
import { createHost, deleteHost, getHost, listGroups, listHostsPage, updateHost } from '@/api/assets'
import { listJumpHosts } from '@/api/jump_hosts'
import { listSSHKeys } from '@/api/ssh_keys'
import AssetLoadError from '@/components/AssetLoadError.vue'
import { useAssetOptions } from '@/components/assetOptions'
import HostSSHStatus from '@/components/HostSSHStatus.vue'
import TestStatus from '@/components/TestStatus.vue'
import { useSSHConnectionTest } from '@/components/sshConnectionTest'
import BatchSSHConnectionDialog from '@/components/BatchSSHConnectionDialog.vue'
import ListPagination from '@/components/ListPagination.vue'
import HostForm, { type HostFormData } from '@/components/HostForm.vue'
import HostBasicInfoDialog from '@/components/HostBasicInfoDialog.vue'
import BatchHostBasicInfoDialog from '@/components/BatchHostBasicInfoDialog.vue'
import { focusFormFeedback } from '@/components/formFeedback'
import { hostDisplayName } from '@/components/hostDisplay'
import { PAGE_SIZES } from '@/components/pagination'
import { useServerPagination } from '@/components/serverPagination'
import { showSystemError } from '@/components/feedback'
import type { Host, HostInput } from '@/types/api'
import '@/styles/assets.css'

interface HostSelectionSnapshot {
  search: string
  groupId: number | null
  page: number
  pageSize: number
  hosts: Pick<Host, 'id' | 'created_at'>[]
}

const HOST_SELECTION_KEY = 'autops:hosts:selection'
function readHostSelection(): HostSelectionSnapshot | null {
  try {
    const stored = sessionStorage.getItem(HOST_SELECTION_KEY)
    if (stored === null) return null
    const value: unknown = JSON.parse(stored)
    if (!value || typeof value !== 'object') throw new Error('Invalid host selection')
    const snapshot = value as Partial<HostSelectionSnapshot> & { hostIds?: unknown }
    const positiveInteger = (id: unknown): id is number => typeof id === 'number' && Number.isSafeInteger(id) && id > 0
    if (typeof snapshot.search !== 'string'
      || !(snapshot.groupId === null || positiveInteger(snapshot.groupId))
      || !positiveInteger(snapshot.page)
      || typeof snapshot.pageSize !== 'number' || !PAGE_SIZES.includes(snapshot.pageSize)
    ) throw new Error('Invalid host selection')
    const { search, groupId, page, pageSize, hosts, hostIds } = snapshot
    // 旧快照只能恢复查询条件，不能用当前记录补齐原实例标识。
    if (hosts === undefined && Array.isArray(hostIds) && hostIds.every(positiveInteger) && hostIds.length <= pageSize) {
      sessionStorage.removeItem(HOST_SELECTION_KEY)
      return { search, groupId, page, pageSize, hosts: [] }
    }
    if (!Array.isArray(hosts) || hosts.length > pageSize || !hosts.every(host =>
      positiveInteger(host?.id) && typeof host.created_at === 'string' && host.created_at.length > 0
    )) throw new Error('Invalid host selection')
    return { search, groupId, page, pageSize, hosts }
  } catch {
    showSystemError()
    return null
  }
}

const savedSelection = readHostSelection()
let pendingSelection = savedSelection?.hosts ?? []
const selectedGroup = ref<number | null>(savedSelection?.groupId ?? null)
const search = ref(savedSelection?.search ?? '')
const { items: groups, loading: groupsLoading, loaded: groupsLoaded, failed: groupsLoadFailed,
  refresh: refreshGroups } = useAssetOptions(listGroups)
const { items: jumpHosts, loading: jumpHostsLoading, loaded: jumpHostsLoaded, failed: jumpsFailed,
  refresh: refreshJumpHosts } = useAssetOptions(listJumpHosts)
const { items: sshKeys, loading: sshKeysLoading, loaded: sshKeysLoaded, failed: keysFailed,
  refresh: refreshSSHKeys } = useAssetOptions(listSSHKeys)
const vLoading = ElLoading.directive
const { items: hosts, page, pageSize, total, loading: hostsLoading, loadFailed: hostsLoadFailed,
  refresh: loadHosts, resetPage, invalidate } = useServerPagination<Host>(
  (currentPage, size) => listHostsPage(search.value.trim(), selectedGroup.value, currentPage, size),
  { page: savedSelection?.page, pageSize: savedSelection?.pageSize, inlineError: true },
)
const { testing, testConnection, isTestTarget, connectionTestDisplay, clearConnectionTest } = useSSHConnectionTest(loadHosts)
const hostTable = ref<{
  clearSelection: () => void
  toggleAllSelection: () => void
  toggleRowSelection: (host: Host, selected: boolean) => void
  setScrollLeft: (left: number) => void
} | null>(null)
const {
  tableRegion, selectionWidth, hostColumnWidths, resizeColumn, onTableScroll,
  showStatusHandle, startDrag, moveDrag, endDrag,
} = useHostColumnWidths(hostTable)
const groupPanelId = useId()
const groupsCollapsed = ref(false)
const foldButton = ref<InstanceType<typeof ElButton>>()
const allGroupsButton = ref<HTMLButtonElement | null>(null)
const allHostCount = computed(() => groups.value.reduce((count, group) => count + group.host_count, 0))

async function toggleGroups() {
  groupsCollapsed.value = !groupsCollapsed.value
  await nextTick()
  foldButton.value?.ref?.focus()
}
const missingGroup = computed(() => groupsLoaded.value && selectedGroup.value !== null
  && !groups.value.some(group => group.id === selectedGroup.value))
const showHostCounts = computed(() => !hostsLoading.value && !hostsLoadFailed.value && !missingGroup.value)
const listBusy = computed(() => hostsLoading.value || groupsLoading.value || jumpHostsLoading.value)
const canOpenForm = computed(() => groupsLoaded.value && jumpHostsLoaded.value && !missingGroup.value)
const canSelect = computed(() => groupsLoaded.value && !missingGroup.value && !jumpHostsLoading.value)
const groupErrorOnly = computed(() => groupsLoadFailed.value && !hostsLoadFailed.value && !jumpsFailed.value)
const relatedFailures = computed(() => {
  const labels = []
  if (groupsLoadFailed.value) labels.push('分组')
  if (jumpsFailed.value) labels.push('跳板机')
  return labels
})
const listFailureLabel = computed(() => {
  const labels = relatedFailures.value
  if (hostsLoadFailed.value && labels.length) return ['主机', ...labels].join('、')
  return labels.join('、')
})
function operationBlocked(host: Host) {
  return !groupsLoaded.value || missingGroup.value || (host.jump_host_id !== null && !jumpHostsLoaded.value)
}
const dialogError = ref('')
const formRoot = ref<HTMLElement | null>(null)
const saving = ref(false)
const formTesting = ref(false)
const formTestHost = ref<Host | null>(null)
const formBusy = computed(() => saving.value || formTesting.value)
const formTestDisplay = computed(() => formTestHost.value ? connectionTestDisplay(formTestHost.value) : null)
const openingHost = ref(false)
const hostDialog = ref(false)
const basicInfoHost = ref<Host | null>(null)
const basicInfoDialog = ref(false)
const selectedHosts = ref<Host[]>([])
const allHostsSelected = computed(() => hosts.value.length > 0 && selectedHosts.value.length === hosts.value.length)
const MIN_BATCH_HOSTS = 2
function toggleAllHosts() {
  if (!canSelect.value || hostsLoading.value || hostsLoadFailed.value || !hosts.value.length) return
  hostTable.value?.toggleAllSelection()
}
function clearSelectedHosts() {
  pendingSelection = []
  selectedHosts.value = []
  hostTable.value?.clearSelection()
}
watch([page, pageSize], clearSelectedHosts, { flush: 'sync' })
watch([hostsLoadFailed, groupsLoadFailed, jumpsFailed, missingGroup], (failures) => {
  if (failures.some(Boolean)) clearSelectedHosts()
}, { flush: 'sync' })
watch([missingGroup, hostDialog], async ([missing, open]) => {
  if (!missing || open) return
  groupsCollapsed.value = false
  await nextTick()
  allGroupsButton.value?.focus()
})
watch([hostsLoading, groupsLoaded, jumpHostsLoaded], () => {
  if (!pendingSelection.length || hostsLoading.value || hostsLoadFailed.value || !canOpenForm.value) return
  const restoredHosts = hosts.value.filter(host => pendingSelection.some(saved =>
    saved.id === host.id && saved.created_at === host.created_at))
  pendingSelection = []
  selectedHosts.value = restoredHosts
  for (const host of restoredHosts) hostTable.value?.toggleRowSelection(host, true)
}, { flush: 'post' })
watch(selectedHosts, (selection) => {
  if (pendingSelection.length) return
  try {
    if (!selection.length) {
      sessionStorage.removeItem(HOST_SELECTION_KEY)
      return
    }
    const snapshot: HostSelectionSnapshot = {
      search: search.value, groupId: selectedGroup.value, page: page.value, pageSize: pageSize.value,
      hosts: selection.map(({ id, created_at }) => ({ id, created_at })),
    }
    sessionStorage.setItem(HOST_SELECTION_KEY, JSON.stringify(snapshot))
  } catch {
    showSystemError()
  }
}, { flush: 'post' })
const batchHosts = ref<Host[]>([])
const batchDialog = ref(false)
const batchBasicInfoDialog = ref(false)
const batchDisabled = computed(() => !canSelect.value || hostsLoading.value || hostsLoadFailed.value || batchDialog.value
  || batchBasicInfoDialog.value || testing.value || selectedHosts.value.some(operationBlocked))
function startBatchOperation(command: string) {
  if (batchDisabled.value || selectedHosts.value.length < MIN_BATCH_HOSTS) return
  if (command !== 'test-connection' && command !== 'collect-basic-info') return
  clearConnectionTest()
  batchHosts.value = [...selectedHosts.value]
  if (command === 'test-connection') batchDialog.value = true
  else batchBasicInfoDialog.value = true
}
const editingHost = ref<Host | null>(null)
const hostInvalidFields = ref<Set<keyof HostFormData>>(new Set())
const missingRequiredFields = ref(false)
const hostAuthChanged = ref(false)

function emptyHost(groupId: number | null): HostFormData {
  return {
    name: '', address: '', lan_ip: '', group_id: groupId ?? '', username: '', port: 22,
    auth_type: 'password', ssh_key_id: null, password: '', vip: '', jump_host_id: null, remark: '',
  }
}

const hostForm = ref<HostFormData>(emptyHost(null))
watch(() => ({ ...hostForm.value }), (next, previous) => {
  formTestHost.value = null
  for (const key of Object.keys(next) as (keyof HostFormData)[]) {
    if (next[key] !== previous[key]) hostInvalidFields.value.delete(key)
  }
  if (!hostInvalidFields.value.size) dialogError.value = ''
}, { flush: 'sync' })
const fieldErrors = computed(() => {
  const errors: Partial<Record<keyof HostFormData, string>> = {}
  for (const field of hostInvalidFields.value) {
    if (missingRequiredFields.value) {
      errors[field] = field === 'address' ? '请填写地址。' : '请填写用户名。'
    } else {
      errors[field] = dialogError.value
    }
  }
  return errors
})
function showHostValidation(message: string) {
  dialogError.value = message
  focusFormFeedback(formRoot.value)
}
watch(() => hostForm.value.auth_type, (next, previous) => {
  if (hostDialog.value && next !== previous) {
    hostInvalidFields.value.delete('password')
    hostInvalidFields.value.delete('ssh_key_id')
    if (!hostInvalidFields.value.size) dialogError.value = ''
    hostAuthChanged.value = true
    hostForm.value.password = ''
    hostForm.value.ssh_key_id = null
  }
}, { flush: 'sync' })
const needsKey = computed(() => hostForm.value.auth_type === 'key')
const formBlocked = computed(() => !groupsLoaded.value || !jumpHostsLoaded.value
  || (needsKey.value && !sshKeysLoaded.value))
const formFailures = computed(() => {
  const labels = [...relatedFailures.value]
  if (needsKey.value && keysFailed.value) labels.push('SSH 密钥')
  return labels.join('、')
})

async function retryFailed() {
  const requests = []
  if (!hostDialog.value && hostsLoadFailed.value) requests.push(refreshHosts())
  if (groupsLoadFailed.value) requests.push(refreshGroups())
  if (jumpsFailed.value) requests.push(refreshJumpHosts())
  if (hostDialog.value && needsKey.value && keysFailed.value) requests.push(refreshSSHKeys())
  await Promise.all(requests)
}

let searchTimer: ReturnType<typeof setTimeout> | undefined
function refreshHosts() {
  clearTimeout(searchTimer)
  clearConnectionTest()
  clearSelectedHosts()
  return loadHosts()
}

watch([search, selectedGroup], () => {
  clearTimeout(searchTimer)
  clearSelectedHosts()
  invalidate()
  resetPage()
  searchTimer = setTimeout(refreshHosts, search.value ? 250 : 0)
}, { flush: 'sync' })
onMounted(() => {
  void refreshGroups()
  void refreshJumpHosts()
})
onUnmounted(() => {
  clearTimeout(searchTimer)
})

function openHostDialog() {
  hostInvalidFields.value.clear()
  dialogError.value = ''
  hostDialog.value = true
  void refreshGroups()
  void refreshJumpHosts()
  void refreshSSHKeys()
}

function openNewHost() {
  if (!canOpenForm.value) return
  if (!groups.value.length) { ElMessage.warning('请先新增分组，再新增主机。'); return }
  editingHost.value = null
  hostAuthChanged.value = false
  hostForm.value = emptyHost(selectedGroup.value)
  openHostDialog()
}

function fillHostForm(host: Host) {
  editingHost.value = host
  hostAuthChanged.value = false
  hostForm.value = {
    name: host.name, address: host.address, lan_ip: host.lan_ip ?? '', group_id: host.group_id,
    username: host.username, port: host.port, auth_type: host.auth_type,
    ssh_key_id: host.ssh_key_id, password: '', vip: host.vip ?? '',
    jump_host_id: host.jump_host_id, remark: host.remark,
  }
}

async function openEditHost(id: number) {
  if (!canOpenForm.value || openingHost.value) return
  openingHost.value = true
  try {
    const host = await getHost(id)
    if (!canOpenForm.value) return
    fillHostForm(host)
    openHostDialog()
  } catch {
    showSystemError()
  } finally {
    openingHost.value = false
  }
}

function isIpAddress(value: string): boolean {
  if (!value.includes(':')) {
    const parts = value.split('.')
    return parts.length === 4 && parts.every((part) =>
      /^(0|[1-9]\d{0,2})$/.test(part) && Number(part) <= 255)
  }
  if (!/^[0-9a-f:.]+$/i.test(value)) return false
  // 浏览器 URL 解析器校验 IPv6 分组、压缩写法及内嵌 IPv4。
  try {
    return new URL(`http://[${value}]/`).hostname.startsWith('[')
  } catch {
    return false
  }
}

function validateHost(): string {
  const form = hostForm.value
  hostInvalidFields.value.clear()
  missingRequiredFields.value = false
  if (!form.address.trim() || !form.username.trim()) {
    missingRequiredFields.value = true
    if (!form.address.trim()) hostInvalidFields.value.add('address')
    if (!form.username.trim()) hostInvalidFields.value.add('username')
    return '请填写地址和用户名。'
  }
  if (form.name.trim().length > 100) {
    hostInvalidFields.value.add('name')
    return '主机名不能超过 100 个字符。'
  }
  if (form.lan_ip.trim().length > 253) {
    hostInvalidFields.value.add('lan_ip')
    return '局域网 IP 不能超过 253 个字符。'
  }
  if (!isIpAddress(form.address.trim())) {
    hostInvalidFields.value.add('address')
    return '主机地址须为有效 IPv4 或 IPv6 地址。'
  }
  if (!Number.isInteger(form.port) || form.port < 1 || form.port > 65535) {
    hostInvalidFields.value.add('port')
    return '主机端口须在 1 到 65535 之间。'
  }
  if (form.auth_type === 'key' && form.ssh_key_id === null) {
    hostInvalidFields.value.add('ssh_key_id')
    return editingHost.value?.auth_type === 'key' && editingHost.value.ssh_key_id === null
      ? '旧记录尚未关联密钥，请先导入并选择 SSH 密钥。' : '请选择 SSH 密钥。'
  }
  if (form.auth_type === 'key' && !sshKeys.value.some((item) => item.id === form.ssh_key_id)) {
    hostInvalidFields.value.add('ssh_key_id')
    return '原密钥已不存在，请重新选择。'
  }
  if (form.auth_type === 'password' && !form.password &&
    !(editingHost.value?.auth_type === 'password' && editingHost.value.has_password && !hostAuthChanged.value)) {
    hostInvalidFields.value.add('password')
    return '请输入主机密码；切换为密码认证时不能沿用原凭据。'
  }
  if (editingHost.value && form.auth_type === 'password' && !form.password &&
    (form.address.trim() !== editingHost.value.address || form.username.trim() !== editingHost.value.username || form.port !== editingHost.value.port)) {
    hostInvalidFields.value.add('password')
    return '连接信息已变更，请重新填写主机密码。'
  }
  if (!groups.value.some(group => group.id === form.group_id)) {
    hostInvalidFields.value.add('group_id')
    return '原分组已不存在，请重新选择。'
  }
  if (form.jump_host_id !== null && !jumpHosts.value.some((item) => item.id === form.jump_host_id)) {
    hostInvalidFields.value.add('jump_host_id')
    return '原跳板机已不存在，请重新选择或解除关联。'
  }
  return ''
}

async function saveHost(testAfterSave = false) {
  if (formBusy.value || formBlocked.value || (testAfterSave && testing.value)) return
  const groupId = hostForm.value.group_id
  if (groupId === '' || !Number.isInteger(groupId) || groupId <= 0) {
    hostInvalidFields.value.clear()
    missingRequiredFields.value = false
    hostInvalidFields.value.add('group_id')
    showHostValidation('请选择所属分组。')
    return
  }
  const validation = validateHost()
  if (validation) { showHostValidation(validation); return }
  const form = hostForm.value
  const previous = editingHost.value
  const body: HostInput = {
    name: form.name.trim(), address: form.address.trim(), group_id: groupId,
    lan_ip: form.lan_ip.trim() || null,
    username: form.username.trim(), port: form.port, auth_type: form.auth_type,
    ssh_key_id: form.auth_type === 'key' ? form.ssh_key_id : null,
    vip: form.vip.trim() || null,
    jump_host_id: form.jump_host_id,
    remark: form.remark.trim(),
  }
  if (form.auth_type === 'password' && form.password) body.password = form.password

  saving.value = true
  formTesting.value = testAfterSave
  dialogError.value = ''
  formTestHost.value = null
  try {
    const saved = previous
      ? await updateHost(previous.id, { ...body, version: previous.version, created_at: previous.created_at })
      : await createHost(body)
    fillHostForm(saved)
    if (testAfterSave) {
      saving.value = false
      formTestHost.value = saved
      await testConnection({ target_type: 'host', target_id: saved.id, version: saved.version, name: hostDisplayName(saved) })
    } else {
      hostDialog.value = false
      await refreshHosts()
    }
    await refreshGroups()
  } catch {
    showSystemError()
  } finally {
    saving.value = false
    formTesting.value = false
  }
}

async function removeHost(host: Host) {
  if (operationBlocked(host)) return
  try {
    await ElMessageBox.confirm(`确定删除主机“${hostDisplayName(host)}”吗？此操作不可撤销。`, '删除主机', {
      confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning', confirmButtonClass: 'delete-confirm-button',
    })
  } catch { return }
  if (operationBlocked(host)) return
  try {
    await deleteHost(host.id, host.version, host.created_at)
    await Promise.all([refreshHosts(), refreshGroups()])
  } catch {
    showSystemError()
  }
}

function groupName(id: number) {
  if (groupsLoading.value) return '加载中'
  if (groupsLoadFailed.value) return '未加载'
  return groups.value.find((group) => group.id === id)?.name ?? '原分组已不存在'
}

function startHostConnectionTest(host: Host) {
  if (operationBlocked(host)) return
  void testConnection({ target_type: 'host', target_id: host.id, version: host.version, name: hostDisplayName(host) })
}

function openBasicInfo(host: Host) {
  if (operationBlocked(host)) return
  basicInfoHost.value = host
  basicInfoDialog.value = true
}

function jumpHostAddress(id: number | null) {
  if (id === null) return '未关联'
  if (jumpHostsLoading.value) return '加载中'
  if (jumpsFailed.value) return '未加载'
  const jumpHost = jumpHosts.value.find((item) => item.id === id)
  return jumpHost?.address ?? '原跳板机已不存在'
}

function dateLabel(value: string) {
  return new Date(value).toLocaleString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}
</script>

<template>
    <main class="console-main asset-main hosts-main">
      <ElAlert v-if="groupsLoaded && !missingGroup && !groups.length" title="暂无分组，请前往分组管理新增分组。" type="info" :closable="false" show-icon class="ui-page-alert" />
      <div class="assets-layout" :class="{ 'groups-collapsed': groupsCollapsed }">
        <aside v-show="!groupsCollapsed" :id="groupPanelId" class="group-sidebar" aria-label="主机分组">
          <div class="section-header">
            <h2>分组筛选</h2>
            <ElButton v-if="!groupsCollapsed" ref="foldButton" link type="primary" aria-expanded="true" :aria-controls="groupPanelId"
              :disabled="missingGroup || listBusy" @click="toggleGroups">收起</ElButton>
          </div>
          <AssetLoadError v-if="groupErrorOnly && !groupsCollapsed && !hostDialog" label="分组" :retry="retryFailed" :disabled="listBusy" />
          <div v-if="!groupsLoadFailed" v-loading="groupsLoading" class="group-list">
            <button ref="allGroupsButton" type="button" class="group-choice" :disabled="!groupsLoaded" :aria-pressed="selectedGroup === null" @click="selectedGroup = null">
              全部主机<span v-if="groupsLoaded && showHostCounts" class="group-count">{{ allHostCount }}</span>
            </button>
            <button v-for="group in groups" :key="group.id" type="button" class="group-choice"
              :title="group.remark ? group.name + '：' + group.remark : group.name" :aria-pressed="selectedGroup === group.id" @click="selectedGroup = group.id">
              <span class="group-name">{{ group.name }}</span><span v-if="showHostCounts" class="group-count">{{ group.host_count }}</span>
            </button>
          </div>
          <RouterLink class="manage-groups" to="/assets/groups">管理分组</RouterLink>
        </aside>
        <section class="ui-panel asset-list host-list" aria-labelledby="host-title">
          <div class="section-header">
            <div class="asset-title">
              <h1 id="host-title">主机管理</h1>
              <span v-if="showHostCounts" class="asset-total">共 {{ total }} 台</span>
            </div>
            <ElButton type="primary" :disabled="!canOpenForm" @click="openNewHost">新增主机</ElButton>
          </div>
          <div class="ui-toolbar">
            <div class="ui-toolbar-left">
              <template v-if="groupsCollapsed">
                <ElButton ref="foldButton" aria-expanded="false" :aria-controls="groupPanelId" :disabled="listBusy" @click="toggleGroups">展开分组</ElButton>
                <ElSelect v-if="groupsLoaded" v-model="selectedGroup" clearable :value-on-clear="null" class="host-group-filter"
                  placeholder="全部主机" aria-label="分组筛选">
                  <ElOption v-for="group in groups" :key="group.id" :value="group.id" :label="group.name" />
                </ElSelect>
              </template>
              <ElInput v-model="search" :disabled="missingGroup" clearable placeholder="搜索名称或地址" aria-label="搜索主机名称或地址" class="ui-search" />
            </div>
            <div class="ui-toolbar-right">
              <ElButton :disabled="!canSelect || hostsLoading || hostsLoadFailed || !hosts.length" :aria-label="allHostsSelected ? '取消全选当前页主机' : '全选当前页主机'" @click="toggleAllHosts">{{ allHostsSelected ? '取消全选' : '全选当前页' }}</ElButton>
              <ElButton data-recovery-focus :loading="listBusy" @click="refreshGroups(); refreshJumpHosts(); refreshHosts()">刷新</ElButton>
            </div>
          </div>
          <AssetLoadError
            v-if="!hostDialog && (hostsLoadFailed || jumpsFailed || (groupErrorOnly && groupsCollapsed))"
            :class="{ 'list-error': hostsLoadFailed }" :label="listFailureLabel" :retry="retryFailed" :disabled="listBusy"
          />
          <ElAlert v-if="missingGroup" title="当前分组已不存在，请选择其他分组或全部主机。" type="warning" class="ui-page-alert" :closable="false" show-icon>
            <ElButton link type="primary" @click="selectedGroup = null">查看全部主机</ElButton>
          </ElAlert>
          <div v-if="selectedHosts.length" class="host-selection">
            <span role="status">已选 {{ selectedHosts.length }} 台</span>
            <ElButton link type="primary" @click="clearSelectedHosts">取消选择</ElButton>
            <ElDropdown v-if="selectedHosts.length >= MIN_BATCH_HOSTS" trigger="click" :disabled="batchDisabled" @command="startBatchOperation">
              <ElButton :disabled="batchDisabled">批量操作<ElIcon class="el-icon--right" aria-hidden="true"><ArrowDown /></ElIcon></ElButton>
              <template #dropdown>
                <ElDropdownMenu>
                  <ElDropdownItem command="test-connection">测试连接</ElDropdownItem>
                  <ElDropdownItem command="collect-basic-info">获取基础信息</ElDropdownItem>
                </ElDropdownMenu>
              </template>
            </ElDropdown>
            <span v-if="selectedHosts.some(operationBlocked)" class="ui-text-muted">所选主机的跳板机信息未加载</span>
          </div>
          <div v-if="!hostsLoadFailed && !missingGroup && (hostsLoading || hosts.length)" ref="tableRegion" class="ui-table-wrap">
            <ElTable ref="hostTable" v-loading="hostsLoading || openingHost" :data="hosts" row-key="id" border height="100%" :fit="false"
              class="ui-table" scrollbar-always-on empty-text="加载中" @header-dragend="resizeColumn" @scroll="onTableScroll" @selection-change="selectedHosts = $event">
              <ElTableColumn type="selection" :width="selectionWidth" :resizable="false" :selectable="() => canSelect" />
              <ElTableColumn label="主机" column-key="name" :width="hostColumnWidths.name">
                <template #default="{ row }">
                  <div class="ui-item-title">{{ hostDisplayName(row as Host) }}</div>
                </template>
              </ElTableColumn>
              <ElTableColumn label="局域网 IP" column-key="lan_ip" :width="hostColumnWidths.lan_ip">
                <template #default="{ row }"><div class="ui-text-pre-wrap">{{ row.lan_ip || '未填写' }}</div></template>
              </ElTableColumn>
              <ElTableColumn label="实际连接 IP" column-key="address" :width="hostColumnWidths.address">
                <template #default="{ row }"><div class="ui-text-pre-wrap">{{ row.vip || row.address }}</div></template>
              </ElTableColumn>
              <ElTableColumn label="分组" column-key="group_id" :width="hostColumnWidths.group_id"><template #default="{ row }">{{ groupName(row.group_id) }}</template></ElTableColumn>
              <ElTableColumn label="登录" column-key="username" :width="hostColumnWidths.username"><template #default="{ row }"><div>{{ row.username }} · {{ row.port }}</div><div class="ui-item-secondary">{{ row.auth_type === 'key' ? '密钥认证' : '密码认证' }}</div></template></ElTableColumn>
              <ElTableColumn label="跳板机" column-key="jump_host_id" :width="hostColumnWidths.jump_host_id"><template #default="{ row }">{{ jumpHostAddress(row.jump_host_id) }}</template></ElTableColumn>
              <ElTableColumn label="更新时间" column-key="updated_at" :width="hostColumnWidths.updated_at"><template #default="{ row }">{{ dateLabel(row.updated_at) }}</template></ElTableColumn>
              <ElTableColumn label="连接状态" column-key="connection_status" :width="hostColumnWidths.connection_status" align="center">
                <template #header>
                  <span v-if="showStatusHandle" class="host-resize" title="调整连接状态列宽"
                    @pointerdown.prevent.stop="startDrag($event, 'connection_status')" @pointermove="moveDrag" @lostpointercapture="endDrag"></span>
                  <span class="host-status-title">连接状态</span>
                </template>
                <template #default="{ row }">
                  <HostSSHStatus
                    :host="row as Host"
                    :display="connectionTestDisplay(row as Host, row.connection_status)"
                  />
                </template>
              </ElTableColumn>
              <ElTableColumn label="操作" :width="hostColumnWidths.actions" :resizable="false">
                <template #header>
                  <span class="host-resize" title="调整操作列宽"
                    @pointerdown.prevent.stop="startDrag($event, 'actions')" @pointermove="moveDrag" @lostpointercapture="endDrag"></span>
                  操作
                </template>
                <template #default="{ row }">
                  <div class="host-row-actions">
                    <ElButton
                      link type="primary"
                      :loading="testing && isTestTarget(row as Host)"
                      :disabled="testing || operationBlocked(row as Host)"
                      @click="startHostConnectionTest(row as Host)"
                    >连接测试</ElButton>
                    <ElDropdown :disabled="operationBlocked(row as Host)" trigger="click">
                      <ElButton link type="primary" :disabled="operationBlocked(row as Host)">更多<ElIcon aria-hidden="true"><ArrowDown /></ElIcon></ElButton>
                      <template #dropdown>
                        <ElDropdownMenu>
                          <ElDropdownItem :disabled="!canOpenForm" @click="openEditHost(row.id)">编辑</ElDropdownItem>
                          <ElDropdownItem @click="openBasicInfo(row as Host)">获取基础信息</ElDropdownItem>
                          <ElDropdownItem divided @click="removeHost(row as Host)"><span class="host-delete">删除</span></ElDropdownItem>
                        </ElDropdownMenu>
                      </template>
                    </ElDropdown>
                  </div>
                </template>
              </ElTableColumn>
            </ElTable>
          </div>
          <ElEmpty v-else-if="!missingGroup && !hostsLoadFailed" :description="search || selectedGroup !== null ? '暂无符合条件的主机' : '暂无主机，请新增主机'" class="ui-empty" />
          <ListPagination v-if="!missingGroup && !hostsLoadFailed" v-model:page="page" v-model:page-size="pageSize" :total="total" :total-known="!hostsLoading" :disabled="hostsLoading" />
        </section>
      </div>
    </main>

    <BatchSSHConnectionDialog v-model="batchDialog" :hosts="batchHosts" @status-changed="loadHosts" />
    <BatchHostBasicInfoDialog v-model="batchBasicInfoDialog" :hosts="batchHosts" @status-changed="loadHosts" />
    <HostBasicInfoDialog v-model="basicInfoDialog" :host="basicInfoHost" @saved="loadHosts" />
     <ElDialog v-model="hostDialog" align-center :title="editingHost ? '编辑主机' : '新增主机'" width="min(var(--ui-dialog-width), calc(100vw - 32px))" class="host-dialog" :close-on-click-modal="false" :close-on-press-escape="!formBusy" :show-close="!formBusy">
       <ElForm :disabled="formBusy" @submit.prevent="saveHost()">
       <div ref="formRoot" class="ui-form host-form">
         <AssetLoadError v-if="formFailures" :label="formFailures" :retry="retryFailed" :disabled="formBusy || groupsLoading || jumpHostsLoading || (needsKey && sshKeysLoading)" />
         <HostForm
           v-model="hostForm"
           :disabled="formBusy"
           :groups="groups"
           :groups-loaded="groupsLoaded"
           :jump-hosts="jumpHosts"
           :jump-hosts-loading="jumpHostsLoading"
           :jump-hosts-loaded="jumpHostsLoaded"
           :ssh-keys="sshKeys"
           :ssh-keys-loading="sshKeysLoading"
           :ssh-keys-loaded="sshKeysLoaded"
           :editing-host="editingHost"
           :auth-changed="hostAuthChanged"
           :errors="fieldErrors"
         />
      </div>
      </ElForm>
      <template #footer>
        <div class="host-form-footer">
          <div role="status" aria-live="polite">
            <TestStatus v-if="formTestDisplay" v-bind="formTestDisplay" />
          </div>
          <div class="ui-toolbar-right host-form-actions">
            <ElButton :disabled="formBusy" @click="hostDialog = false">取消</ElButton>
            <ElButton :loading="formTesting" :disabled="formBlocked || saving || testing" @click="saveHost(true)">保存并测试连接</ElButton>
            <ElButton type="primary" :loading="saving && !formTesting" :disabled="formBlocked || formTesting" @click="saveHost()">保存</ElButton>
          </div>
        </div>
      </template>
    </ElDialog>
</template>

<style scoped>
.host-form-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--ui-space-4);
  text-align: left;
}
.host-form-actions {
  margin-left: auto;
}
.host-row-actions {
  display: flex;
  align-items: center;
  gap: var(--ui-space-2);
  white-space: nowrap;
}
.host-delete { color: var(--ui-danger); }
.host-status-title { white-space: nowrap; }
.host-resize {
  position: absolute;
  inset: 0 auto 0 0;
  width: 12px;
  cursor: col-resize;
  touch-action: none;
  user-select: none;
}
.host-resize:is(:hover, :active) { box-shadow: inset 1px 0 var(--ui-primary); }
</style>
