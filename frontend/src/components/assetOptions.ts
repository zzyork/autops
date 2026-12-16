import { computed, onUnmounted, ref, shallowRef } from 'vue'

// 列表与弹窗共用关联资料，只有最近一次读取可以更新选项。
export function useAssetOptions<T>(load: () => Promise<T[]>) {
  const items = shallowRef<T[]>([])
  const state = ref<'idle' | 'loading' | 'loaded' | 'failed'>('idle')
  let request = 0

  async function refresh() {
    const current = ++request
    state.value = 'loading'
    items.value = []
    try {
      const result = await load()
      if (current !== request) return
      items.value = result
      state.value = 'loaded'
    } catch {
      if (current === request) state.value = 'failed'
    }
  }

  onUnmounted(() => { request++ })
  return {
    items, refresh,
    loading: computed(() => state.value === 'loading'),
    loaded: computed(() => state.value === 'loaded'),
    failed: computed(() => state.value === 'failed'),
  }
}
