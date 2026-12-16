import { computed, nextTick, ref, watch, type Ref } from 'vue'
import type { TableColumnCtx } from 'element-plus'
import type { Host } from '@/types/api'
import { showSystemError } from './feedback'

const storageKey = 'autops:hosts:column-widths'
const defaults = {
  name: 145, lan_ip: 140, address: 170, group_id: 110, username: 150,
  jump_host_id: 190, updated_at: 160, connection_status: 100, actions: 202,
}
const selectionWidth = 44
const statusMinimum = 96
const actionMinimum = 168
type ColumnKey = keyof typeof defaults
type FillColumn = 'updated_at' | 'jump_host_id'
type LeftHandle = 'actions' | 'connection_status'

function readPreferences(): { widths: typeof defaults; fill: FillColumn } {
  const initial = { widths: { ...defaults }, fill: 'updated_at' as const }
  try {
    const stored = localStorage.getItem(storageKey)
    if (stored === null) return initial
    const value: unknown = JSON.parse(stored)
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Invalid column preferences')
    // 旧记录只有数据列。余量归属单独保存，避免刷新后拉宽刚调整的列。
    const { fill = initial.fill, ...columns } = value as Record<string, unknown>
    if (fill !== 'updated_at' && fill !== 'jump_host_id') throw new Error('Invalid fill column')
    for (const [key, width] of Object.entries(columns)) {
      if (!Object.hasOwn(defaults, key) || typeof width !== 'number' || !Number.isSafeInteger(width)
        || width < (key === 'actions' ? actionMinimum : 30)) throw new Error('Invalid column width')
    }
    const widths = { ...defaults, ...columns }
    widths.connection_status = Math.max(statusMinimum, widths.connection_status)
    return { widths, fill }
  } catch {
    showSystemError()
    return initial
  }
}

export function useHostColumnWidths(table: Ref<{ setScrollLeft: (left: number) => void } | null>) {
  const saved = readPreferences()
  const widths = ref(saved.widths)
  const fill = ref(saved.fill)
  const tableRegion = ref<HTMLElement>()
  const available = ref(0)
  watch(tableRegion, (region, _, onCleanup) => {
    if (!region) return
    const observer = new ResizeObserver(([entry]) => {
      available.value = Math.floor(entry.contentRect.width)
    })
    observer.observe(region)
    onCleanup(() => observer.disconnect())
  }, { flush: 'post' })

  const maxActionWidth = computed(() => Math.max(actionMinimum, available.value - selectionWidth - defaults.name))
  const actionWidth = computed(() => Math.min(widths.value.actions, maxActionWidth.value))
  const fitted = computed(() => ({ ...widths.value, actions: actionWidth.value }))
  const spare = computed(() => {
    const total = Object.values(fitted.value).reduce((sum, width) => sum + width, selectionWidth)
    return Math.max(0, available.value - total)
  })
  const hostColumnWidths = computed(() => {
    const displayed = { ...fitted.value }
    displayed[fill.value] += spare.value
    return displayed
  })

  function save() {
    try {
      localStorage.setItem(storageKey, JSON.stringify({ ...widths.value, fill: fill.value }))
    } catch {
      showSystemError()
    }
  }

  function resizeColumn(width: number, _previous: number, column: TableColumnCtx<Host>) {
    const key = column.columnKey as ColumnKey
    if (!Object.hasOwn(defaults, key)) return
    if (key === fill.value) fill.value = key === 'updated_at' ? 'jump_host_id' : 'updated_at'
    const next = Math.max(key === 'connection_status' ? statusMinimum : 30, Math.floor(width))
    // Element Plus 先改内部宽度再触发事件，达到下限时也要同步表头和表体。
    column.width = column.realWidth = next
    widths.value[key] = next
    save()
  }

  let scrollLeft = 0
  function onTableScroll(position: { scrollLeft: number }) {
    scrollLeft = position.scrollLeft
  }
  const drag = ref<{ key: LeftHandle; x: number; width: number; scroll: number; spare: number }>()
  const showStatusHandle = computed(() => spare.value > 0 || drag.value?.key === 'connection_status')
  function startDrag(event: PointerEvent, key: LeftHandle) {
    if (event.button !== 0 || !event.isPrimary) return
    const handle = event.currentTarget as HTMLElement
    handle.setPointerCapture(event.pointerId)
    drag.value = { key, x: event.clientX, width: hostColumnWidths.value[key], scroll: scrollLeft, spare: spare.value }
  }
  function moveDrag(event: PointerEvent) {
    const start = drag.value
    if (!start || !event.isPrimary) return
    const width = start.width + Math.round(start.x - event.clientX)
    if (start.key === 'connection_status') {
      widths.value.connection_status = Math.max(statusMinimum, Math.min(width, start.width + start.spare))
      return
    }
    widths.value.actions = Math.max(actionMinimum, Math.min(width, maxActionWidth.value))
    // 先消费余量，超出的部分由表格滚动吸收，保持末列左边界跟随指针。
    const left = start.scroll + actionWidth.value - start.width + spare.value - start.spare
    nextTick(() => table.value?.setScrollLeft(left))
  }
  function endDrag() {
    const start = drag.value
    if (!start) return
    drag.value = undefined
    if (hostColumnWidths.value[start.key] !== start.width) save()
  }

  return { tableRegion, selectionWidth, hostColumnWidths, resizeColumn, onTableScroll, showStatusHandle, startDrag, moveDrag, endDrag }
}
