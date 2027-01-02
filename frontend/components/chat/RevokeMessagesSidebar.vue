<template>
  <aside
    ref="panelRef"
    id="revoke-messages-sidebar"
    class="resource-sidebar relative flex h-full shrink-0 flex-col border-l"
    :style="{ width: `${panelWidth}px` }"
    aria-label="本会话撤回消息"
  >
    <!-- Resizer -->
    <div
      class="absolute -left-1 top-0 bottom-0 z-10 w-2 cursor-col-resize touch-none hover:bg-[#07C160]/20"
      :class="{ 'bg-[#07C160]/20': resizing }"
      role="separator"
      tabindex="0"
      aria-label="调整撤回消息栏宽度"
      aria-orientation="vertical"
      :aria-valuemin="minWidth"
      :aria-valuemax="maxWidth"
      :aria-valuenow="panelWidth"
      title="拖动调整宽度"
      @pointerdown="startResize"
      @lostpointercapture="finishResize"
    />

    <!-- Header -->
    <div class="resource-sidebar-header border-b px-3.5 py-3 flex items-center justify-between gap-2">
      <div class="min-w-0 flex items-center gap-1.5">
        <svg class="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
          <path d="m9 12 2 2 4-4" />
        </svg>
        <h3 class="resource-sidebar-title text-sm font-medium truncate">本会话撤回</h3>
        <span
          v-if="interceptedTotal > 0"
          class="rounded-full bg-amber-100 dark:bg-amber-900/50 px-1.5 py-0.5 text-[10.5px] font-semibold text-amber-800 dark:text-amber-200 tabular-nums"
        >
          {{ interceptedTotal }}
        </span>
      </div>

      <div class="flex items-center gap-1 shrink-0">
        <button
          type="button"
          class="rounded-md px-2 py-1 text-[11px] font-medium text-[#07C160] hover:bg-[#07C160]/10 transition-colors"
          title="打开防撤回全局总览，查看所有人与所有群的撤回"
          @click="openGlobalOverview"
        >
          全部总览 ↗
        </button>
        <button
          type="button"
          class="p-1 rounded-md text-[var(--app-text-muted,#909090)] hover:text-[var(--app-text-primary,#191919)] hover:bg-[var(--app-list-hover,rgba(128,128,128,0.1))] disabled:opacity-45 transition-colors"
          :disabled="loading"
          title="重新扫描本会话撤回记录"
          @click="loadItems({ refresh: true })"
        >
          <svg class="w-3.5 h-3.5" :class="{ 'animate-spin': loading }" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M21 12a9 9 0 1 1-2.64-6.36" />
            <polyline points="21 3 21 9 15 9" />
          </svg>
        </button>
        <button
          type="button"
          class="p-1 rounded-md text-[var(--app-text-muted,#909090)] hover:text-[var(--app-text-primary,#191919)] hover:bg-[var(--app-list-hover,rgba(128,128,128,0.1))] transition-colors"
          title="关闭"
          @click="$emit('close')"
        >
          <svg class="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M18 6 6 18M6 6l12 12" />
          </svg>
        </button>
      </div>
    </div>

    <!-- Filters -->
    <div class="border-b border-[var(--app-border,#e5e7eb)] px-3 py-2.5 space-y-2">
      <!-- Mode segmented toggle -->
      <div class="flex rounded-lg bg-black/[0.04] dark:bg-white/[0.06] p-0.5 text-[11.5px]">
        <button
          type="button"
          class="flex-1 rounded-md py-1 font-medium transition-colors"
          :class="mode === 'intercepted'
            ? 'bg-white dark:bg-[#2a2e33] text-[var(--app-text-primary,#191919)] shadow-xs'
            : 'text-[var(--app-text-muted,#777)] hover:text-[var(--app-text-primary,#191919)]'"
          @click="setMode('intercepted')"
        >
          已拦截原文 ({{ interceptedTotal }})
        </button>
        <button
          type="button"
          class="flex-1 rounded-md py-1 font-medium transition-colors"
          :class="mode === 'all'
            ? 'bg-white dark:bg-[#2a2e33] text-[var(--app-text-primary,#191919)] shadow-xs'
            : 'text-[var(--app-text-muted,#777)] hover:text-[var(--app-text-primary,#191919)]'"
          @click="setMode('all')"
        >
          全部撤回 ({{ allTotal }})
        </button>
      </div>

      <!-- Keyword search -->
      <div class="relative">
        <input
          v-model="keyword"
          type="text"
          placeholder="搜索本会话撤回内容或撤回人…"
          class="w-full rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#ffffff)] py-1.5 pl-2.5 pr-7 text-[12px] text-[var(--app-text-primary,#191919)] outline-none placeholder:text-[var(--app-text-muted,#9ca3af)] focus:border-[#07C160]"
        />
        <button
          v-if="keyword"
          type="button"
          class="absolute right-2 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
          @click="keyword = ''"
        >
          <svg class="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M18 6 6 18M6 6l12 12" />
          </svg>
        </button>
      </div>

      <!-- Group chat sender pills -->
      <div v-if="isGroup && senders.length > 1" class="flex items-center gap-1.5 overflow-x-auto pb-0.5 scrollbar-custom">
        <button
          type="button"
          class="shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium transition-colors"
          :class="!selectedSender
            ? 'bg-[#07C160] text-white'
            : 'bg-black/[0.05] dark:bg-white/[0.08] text-[var(--app-text-muted,#666)] hover:text-[var(--app-text-primary,#191919)]'"
          @click="selectSender('')"
        >
          全部成员
        </button>
        <button
          v-for="s in senders.slice(0, 15)"
          :key="s.senderKey"
          type="button"
          class="shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium transition-colors max-w-[140px] truncate"
          :class="selectedSender === s.senderKey
            ? 'bg-amber-500 text-white'
            : 'bg-black/[0.05] dark:bg-white/[0.08] text-[var(--app-text-muted,#666)] hover:text-[var(--app-text-primary,#191919)]'"
          :title="`${s.displayName} (${s.count}条)`"
          @click="selectSender(s.senderKey)"
        >
          <span :class="{ 'privacy-blur': privacyMode }">{{ s.displayName }}</span> ({{ s.count }})
        </button>
      </div>
    </div>

    <!-- Body list -->
    <div class="min-h-0 flex-1 overflow-y-auto p-3 space-y-2.5 scrollbar-custom">
      <div v-if="loading && !items.length" class="py-12 text-center text-xs text-[var(--app-text-muted,#909090)]">
        正在读取本会话撤回记录…
      </div>

      <ErrorNotice v-else-if="error" :message="error" compact class="text-xs" />

      <div v-else-if="!items.length" class="py-12 px-3 text-center space-y-2">
        <div class="text-xs text-[var(--app-text-muted,#909090)]">
          {{ mode === 'intercepted' ? '本会话暂无已拦截的撤回原消息' : '本会话暂无撤回记录' }}
        </div>
        <button
          v-if="mode === 'intercepted' && noticeOnlyTotal > 0"
          type="button"
          class="text-[11.5px] font-medium text-[#07C160] hover:underline"
          @click="setMode('all')"
        >
          查看 {{ noticeOnlyTotal }} 条装防撤回前的历史撤回提示
        </button>
      </div>

      <template v-else>
        <RevokeMessageCard
          v-for="item in items"
          :key="item.id"
          :item="item"
          compact
          :privacy-mode="privacyMode"
          @locate="handleLocate"
          @filter-sender="selectSender"
          @preview-image="openImagePreview"
          @preview-video="openVideoPreview"
        />

        <button
          v-if="hasMore"
          type="button"
          class="w-full rounded-lg border border-[var(--app-border,#e5e7eb)] py-1.5 text-xs font-medium text-[var(--app-text-muted,#666)] hover:border-[#07C160] hover:text-[#07C160] disabled:opacity-50 transition-colors"
          :disabled="loading"
          @click="loadItems({ append: true })"
        >
          {{ loading ? '加载中…' : `加载更多（${items.length} / ${total}）` }}
        </button>
      </template>
    </div>

    <!-- Image & Video preview modal -->
    <RevokeMediaPreviewModal
      :media="previewMedia"
      @close="previewMedia = null"
      @locate="handleLocate"
    />
  </aside>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import RevokeMediaPreviewModal from '~/components/antirecall/RevokeMediaPreviewModal.vue'
import RevokeMessageCard from '~/components/antirecall/RevokeMessageCard.vue'
import { useApi } from '~/composables/useApi'

const props = defineProps({
  account: { type: String, required: true },
  username: { type: String, required: true },
  isGroup: { type: Boolean, default: false },
  privacyMode: { type: Boolean, default: false },
  state: { type: Object, required: true }
})

defineEmits(['close'])

const api = useApi()
const STORAGE_WIDTH_KEY = 'wda_revoke_sidebar_width'
const minWidth = 300
const maxWidth = 540
const panelWidth = ref(360)
const resizing = ref(false)
let dragStartX = 0
let dragStartWidth = 360

const mode = ref('intercepted')
const keyword = ref('')
const selectedSender = ref('')
const items = ref([])
const senders = ref([])
const total = ref(0)
const interceptedTotal = ref(0)
const noticeOnlyTotal = ref(0)
const allTotal = computed(() => interceptedTotal.value + noticeOnlyTotal.value)
const hasMore = ref(false)
const loading = ref(false)
const error = ref('')
const previewMedia = ref(null)

const openImagePreview = (payload) => {
  const url = typeof payload === 'string' ? payload : String(payload?.url || '').trim()
  if (!url) return
  previewMedia.value = {
    kind: 'image',
    url,
    item: typeof payload === 'object' ? payload?.item || null : null
  }
}

const openVideoPreview = (payload) => {
  if (!payload) return
  previewMedia.value = {
    kind: 'video',
    videoUrl: String(payload.videoUrl || '').trim(),
    posterUrl: String(payload.posterUrl || '').trim(),
    item: payload.item || null
  }
}
let requestSeq = 0
let kwTimer = null

const startResize = (e) => {
  resizing.value = true
  dragStartX = e.clientX
  dragStartWidth = panelWidth.value
  e.currentTarget?.setPointerCapture?.(e.pointerId)
  const onMove = (ev) => {
    const delta = dragStartX - ev.clientX
    panelWidth.value = Math.max(minWidth, Math.min(maxWidth, dragStartWidth + delta))
  }
  const onUp = () => {
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    finishResize()
  }
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
}

const finishResize = () => {
  resizing.value = false
  try {
    localStorage.setItem(STORAGE_WIDTH_KEY, String(panelWidth.value))
  } catch {}
}

const loadItems = async ({ append = false, refresh = false } = {}) => {
  const acc = String(props.account || '').trim()
  const u = String(props.username || '').trim()
  if (!acc || !u) return
  const rid = ++requestSeq
  loading.value = true
  error.value = ''
  try {
    const resp = await api.getAntiRevokeMessages({
      account: acc,
      username: u,
      mode: mode.value,
      sender: selectedSender.value,
      q: keyword.value.trim(),
      limit: 40,
      offset: append ? items.value.length : 0,
      refresh
    })
    if (rid !== requestSeq) return
    const list = Array.isArray(resp?.items) ? resp.items : []
    items.value = append ? [...items.value, ...list] : list
    total.value = Number(resp?.total || 0)
    interceptedTotal.value = Number(resp?.interceptedTotal || 0)
    noticeOnlyTotal.value = Number(resp?.noticeOnlyTotal || 0)
    hasMore.value = !!resp?.hasMore
    if (Array.isArray(resp?.senders)) {
      senders.value = resp.senders
    }
    // Auto-switch to 'all' on initial load if there are 0 intercepted but >0 noticeOnly
    if (!append && mode.value === 'intercepted' && interceptedTotal.value === 0 && noticeOnlyTotal.value > 0 && !keyword.value.trim() && !selectedSender.value) {
      mode.value = 'all'
      await loadItems({ append: false, refresh: false })
    }
  } catch (e) {
    if (rid === requestSeq) {
      error.value = e?.message || '加载本会话撤回记录失败'
    }
  } finally {
    if (rid === requestSeq) loading.value = false
  }
}

const setMode = (nextMode) => {
  if (mode.value === nextMode) return
  mode.value = nextMode
  selectedSender.value = ''
  void loadItems()
}

const selectSender = (senderKey) => {
  const clean = String(senderKey || '').trim()
  selectedSender.value = selectedSender.value === clean ? '' : clean
  void loadItems()
}

const handleLocate = async (item) => {
  const anchorId = String(item?.anchorId || '').trim()
  if (!anchorId || typeof props.state?.locateByAnchorId !== 'function') return
  await props.state.locateByAnchorId({
    targetUsername: props.username,
    anchorId,
    kind: 'revoke',
    label: '防撤回定位'
  })
}

const openGlobalOverview = () => {
  void navigateTo({ path: '/antirecall', query: { tab: 'overview' } })
}

watch(keyword, () => {
  if (kwTimer) clearTimeout(kwTimer)
  kwTimer = setTimeout(() => { void loadItems() }, 250)
})

watch(() => [props.account, props.username], () => {
  mode.value = 'intercepted'
  keyword.value = ''
  selectedSender.value = ''
  items.value = []
  void loadItems()
})

onMounted(() => {
  try {
    const saved = Number(localStorage.getItem(STORAGE_WIDTH_KEY) || 0)
    if (saved >= minWidth && saved <= maxWidth) panelWidth.value = saved
  } catch {}
  void loadItems()
})
</script>
