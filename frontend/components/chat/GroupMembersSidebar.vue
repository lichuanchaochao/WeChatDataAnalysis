<template>
  <aside ref="panelRef" id="group-members-sidebar" class="resource-sidebar relative flex h-full shrink-0 flex-col border-l" :style="{ width: `${panelWidth}px` }" aria-label="群成员">
    <div
      class="absolute -left-1 top-0 bottom-0 z-10 w-2 cursor-col-resize touch-none hover:bg-[#07C160]/20"
      :class="{ 'bg-[#07C160]/20': resizing }"
      role="separator"
      tabindex="0"
      aria-label="调整群成员栏宽度"
      aria-orientation="vertical"
      :aria-valuemin="minWidth"
      :aria-valuemax="maxWidth"
      :aria-valuenow="panelWidth"
      title="拖动调整宽度"
      @pointerdown="startResize"
      @lostpointercapture="finishResize"
      @keydown="resizeKeyboard"
    />
    <div class="resource-sidebar-header border-b px-3.5 py-2.5 flex items-center justify-between gap-2">
      <!-- 成员 / 群动态 双视图切换 -->
      <div class="flex items-center rounded-lg bg-black/[0.04] dark:bg-white/[0.06] p-0.5 text-[11.5px] min-w-0">
        <button
          type="button"
          class="rounded-md px-2.5 py-1 font-medium transition-colors truncate"
          :class="activeSubTab === 'members'
            ? 'bg-white dark:bg-[#2a2e33] text-[var(--app-text-primary,#191919)] shadow-xs'
            : 'text-[var(--app-text-muted,#777)] hover:text-[var(--app-text-primary,#191919)]'"
          @click="activeSubTab = 'members'"
        >
          群成员<span v-if="totalActiveCount != null" class="ml-0.5 text-[10.5px] opacity-75">({{ totalActiveCount }})</span>
        </button>
        <button
          type="button"
          class="rounded-md px-2.5 py-1 font-medium transition-colors truncate"
          :class="activeSubTab === 'events'
            ? 'bg-white dark:bg-[#2a2e33] text-[var(--app-text-primary,#191919)] shadow-xs'
            : 'text-[var(--app-text-muted,#777)] hover:text-[var(--app-text-primary,#191919)]'"
          @click="openEventsTab"
        >
          群动态<span v-if="groupEventsCounts.all > 0" class="ml-0.5 text-[10.5px] opacity-75">({{ groupEventsCounts.all }})</span>
        </button>
      </div>

      <button
        type="button"
        class="shrink-0 p-1 rounded-md text-[var(--app-text-muted,#909090)] hover:text-[var(--app-text-primary,#191919)] hover:bg-[var(--app-list-hover,rgba(128,128,128,0.1))] disabled:opacity-45 transition-colors"
        :disabled="activeSubTab === 'members' ? (loading || rescanning) : groupEventsLoading"
        :title="activeSubTab === 'members' ? '重新同步当前群成员并回溯历史退群成员' : '刷新群动态时间线'"
        @click="activeSubTab === 'members' ? handleRescan() : loadGroupEvents(true)"
      >
        <svg class="w-3.5 h-3.5" :class="{ 'animate-spin': activeSubTab === 'members' ? rescanning : groupEventsLoading }" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M21 12a9 9 0 1 1-2.64-6.36" />
          <polyline points="21 3 21 9 15 9" />
        </svg>
      </button>
    </div>

    <!-- 视图 B：群动态时间线（进群 / 改群名 / 移出 / 公告 / 拍一拍） -->
    <div v-if="activeSubTab === 'events'" class="min-h-0 flex-1 flex flex-col overflow-hidden">
      <div class="flex items-center gap-1 overflow-x-auto border-b border-[var(--app-border,#e5e7eb)] px-3 py-2 scrollbar-custom">
        <button
          v-for="cat in eventCategoryTabs"
          :key="cat.id"
          type="button"
          class="shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium transition-colors"
          :class="groupEventCategory === cat.id
            ? 'bg-[#07C160] text-white'
            : 'bg-black/[0.04] dark:bg-white/[0.07] text-[var(--app-text-muted,#666)] hover:text-[var(--app-text-primary,#191919)]'"
          @click="setGroupEventCategory(cat.id)"
        >
          {{ cat.label }}<span v-if="groupEventsCounts[cat.id] > 0" class="ml-0.5 opacity-80">{{ groupEventsCounts[cat.id] }}</span>
        </button>
      </div>

      <div class="min-h-0 flex-1 overflow-y-auto p-3 space-y-2 scrollbar-custom">
        <div v-if="groupEventsLoading && !groupEvents.length" class="py-10 text-center text-xs text-[var(--app-text-muted,#909090)]">
          正在加载群动态…
        </div>
        <ErrorNotice v-else-if="groupEventsError" :message="groupEventsError" compact class="text-xs" />
        <div v-else-if="!groupEvents.length" class="py-10 text-center text-xs text-[var(--app-text-muted,#909090)]">
          暂无此类群动态记录
        </div>
        <button
          v-for="ev in groupEvents"
          :key="ev.id"
          type="button"
          class="w-full text-left rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#ffffff)] px-3 py-2 hover:border-[#07C160] transition-colors space-y-1"
          style="content-visibility: auto; contain-intrinsic-size: 0 58px;"
          title="点击定位到聊天记录中的对应位置"
          @click="locateGroupEvent(ev)"
        >
          <div class="flex items-center justify-between gap-2">
            <span class="rounded px-1.5 py-0.5 text-[10px] font-medium" :class="eventCategoryClass(ev.category)">
              {{ ev.categoryLabel }}
            </span>
            <span class="text-[10.5px] text-[var(--app-text-muted,#909090)] tabular-nums">{{ ev.createTimeText }}</span>
          </div>
          <p class="text-[12px] leading-relaxed text-[var(--app-text-primary,#191919)] break-words" :class="{ 'privacy-blur': privacyMode }">
            {{ ev.text }}
          </p>
        </button>
      </div>
    </div>

    <div v-show="activeSubTab === 'members'" ref="scrollRef" class="min-h-0 flex-1 overflow-y-auto p-4 scrollbar-custom" @scroll.passive="onScroll">
      <!-- 现存群成员（与电脑端微信实时同步） -->
      <div class="grid grid-cols-[repeat(auto-fill,minmax(42px,1fr))] gap-x-2 gap-y-3">
        <div
          v-for="member in members"
          :key="member.username"
          class="min-w-0 text-center cursor-pointer rounded-md py-0.5 hover:bg-[var(--app-list-hover,rgba(128,128,128,0.08))] transition-colors"
          :class="{ 'privacy-blur': privacyMode }"
          :title="`${member.displayName} · 点击查看TA在本群的全部发言`"
          @click="onMemberClick(member, false)"
          @mouseenter="onMemberMouseEnter($event, member)"
          @mouseleave="state.onMessageAvatarMouseLeave"
        >
          <div class="mx-auto flex h-8 w-8 items-center justify-center overflow-hidden rounded-md bg-gray-200 text-xs text-gray-500">
            <img v-if="member.avatar" :src="member.avatar" :alt="member.displayName" class="h-full w-full object-cover" loading="lazy" referrerpolicy="no-referrer" @error="member.avatar = ''" />
            <span v-else>{{ member.displayName.charAt(0) }}</span>
          </div>
          <div class="mt-1 truncate text-[11px]">{{ member.displayName }}</div>
        </div>
      </div>

      <ErrorNotice v-if="error" :message="error" compact class="mt-3 text-xs" />
      <div v-if="loading" class="resource-sidebar-muted py-4 text-center text-xs">加载中...</div>
      <div v-else-if="!members.length && !error" class="resource-sidebar-muted py-4 text-center text-xs">暂无群成员</div>

      <!-- 已移出 / 历史退群成员（可折叠暗淡灰度头像分区） -->
      <section
        v-if="removedMembers.length > 0 || ignoredCount > 0"
        class="mt-5 pt-3 border-t border-[var(--app-border,#e5e7eb)]"
      >
        <div class="flex items-center justify-between gap-2 mb-2.5">
          <button
            type="button"
            class="flex items-center gap-1 min-w-0 text-left text-[11.5px] font-medium text-[var(--app-text-muted,#909090)] hover:text-[var(--app-text-primary,#191919)] transition-colors"
            :aria-expanded="!removedCollapsed"
            @click="toggleRemovedCollapsed"
          >
            <svg
              class="w-3 h-3 shrink-0 transition-transform"
              :class="{ '-rotate-90': removedCollapsed }"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2.2"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <path d="M6 9l6 6 6-6" />
            </svg>
            <span class="truncate">已移出 / 历史退群 ({{ removedCount }})</span>
          </button>

          <button
            v-if="ignoredCount > 0"
            type="button"
            class="shrink-0 text-[10.5px] text-[var(--app-text-muted,#909090)] hover:text-[var(--app-accent,#07c160)] transition-colors"
            @click="toggleShowIgnored"
          >
            {{ showIgnored ? '收起已隐藏' : `已隐藏 ${ignoredCount}` }}
          </button>
        </div>

        <div v-if="!removedCollapsed">
          <div class="grid grid-cols-[repeat(auto-fill,minmax(42px,1fr))] gap-x-2 gap-y-3">
            <div
              v-for="member in visibleRemovedMembers"
              :key="`removed:${member.username}`"
              class="group relative min-w-0 text-center cursor-pointer rounded-md py-0.5 hover:bg-[var(--app-list-hover,rgba(128,128,128,0.08))] transition-colors"
              :class="{ 'privacy-blur': privacyMode }"
              :title="`${removedMemberTooltip(member)}\n点击查看TA在本群的全部发言`"
              @click="onMemberClick(member, true)"
              @mouseenter="onMemberMouseEnter($event, member)"
              @mouseleave="state.onMessageAvatarMouseLeave"
            >
              <!-- 暗淡灰度头像 + 细虚线框 + 右下角暗色移出角标 -->
              <div class="relative mx-auto h-8 w-8">
                <div
                  class="flex h-8 w-8 items-center justify-center overflow-hidden rounded-md border border-dashed border-[var(--app-border,#cbd5e1)] bg-[var(--app-surface-soft,#f3f4f6)] text-xs text-[var(--app-text-muted,#909090)] grayscale opacity-35 group-hover:opacity-75 transition-opacity"
                  :class="{ 'opacity-20': member.status === 'ignored' }"
                >
                  <img
                    v-if="member.avatar"
                    :src="member.avatar"
                    :alt="member.displayName"
                    class="h-full w-full object-cover"
                    loading="lazy"
                    referrerpolicy="no-referrer"
                    @error="member.avatar = ''"
                  />
                  <span v-else>{{ member.displayName.charAt(0) }}</span>
                </div>

                <!-- 极小移出状态点（区分实时捕获 vs 历史回溯） -->
                <span
                  class="pointer-events-none absolute -right-0.5 -bottom-0.5 h-2.5 w-2.5 rounded-full border border-[var(--app-surface-bg,#ffffff)] flex items-center justify-center text-[7px] leading-none"
                  :class="member.detectSource === 'snapshot_diff' ? 'bg-amber-500/80 text-white' : 'bg-gray-400/85 text-white'"
                  aria-hidden="true"
                >−</span>

                <!-- 悬停时单条隐藏/恢复按钮 -->
                <button
                  type="button"
                  class="opacity-0 group-hover:opacity-100 focus:opacity-100 absolute -top-1.5 -right-1.5 z-10 h-4 w-4 rounded-full bg-[var(--app-surface-bg,#ffffff)] border border-[var(--app-border,#d1d5db)] text-[10px] leading-none text-[var(--app-text-muted,#666)] hover:text-rose-600 hover:border-rose-300 shadow-sm flex items-center justify-center transition-opacity"
                  :title="member.status === 'ignored' ? '恢复显示该移出成员' : '暂时隐藏该条移出记录（仅隐藏本地显示）'"
                  @click.stop="toggleMemberIgnored(member)"
                >
                  {{ member.status === 'ignored' ? '+' : '×' }}
                </button>
              </div>

              <div
                class="mt-1 truncate text-[11px] text-[var(--app-text-muted,#909090)] opacity-70 group-hover:opacity-100 transition-opacity"
                :class="{ 'line-through opacity-45': member.status === 'ignored' }"
              >
                {{ member.displayName }}
              </div>
              <div class="truncate text-[9.5px] leading-tight text-[var(--app-text-muted,#909090)] opacity-60">
                {{ removedMemberShortMeta(member) }}
              </div>
            </div>
          </div>

          <button
            v-if="!removedExpandedAll && removedMembers.length > DEFAULT_REMOVED_VISIBLE"
            type="button"
            class="mt-3 w-full py-1.5 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-soft,#f7f7f7)] text-[11px] text-[var(--app-text-secondary,#5f5f5f)] hover:border-[var(--app-accent,#07c160)] hover:text-[var(--app-accent,#07c160)] transition-colors"
            @click="removedExpandedAll = true"
          >
            展开剩余 {{ removedMembers.length - DEFAULT_REMOVED_VISIBLE }} 位已移出成员
          </button>

          <p class="mt-2.5 text-[10px] leading-relaxed text-[var(--app-text-muted,#909090)] opacity-75">
            暗淡头像仅记录于本机账本：实时变动自动捕获所有退群/移出，历史退群自动从群发言与旧快照回溯。
          </p>
        </div>
      </section>
    </div>
  </aside>
  <Teleport to="body">
    <div v-if="memberProfileOpen" ref="profileHost" class="fixed z-[160] w-[400px] max-w-[92vw]" :style="profileStyle">
      <ContactProfileCard :state="state" />
    </div>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, unref, watch } from 'vue'
import { useApi } from '~/composables/useApi'
import { useAgentPanelResize } from '~/composables/useAgentPanelResize'
import ContactProfileCard from '~/components/chat/ContactProfileCard.vue'

const LS_REMOVED_COLLAPSED_KEY = 'chat-group-removed-members-collapsed-v1'
const DEFAULT_REMOVED_VISIBLE = 24

const props = defineProps({
  account: { type: String, required: true },
  username: { type: String, required: true },
  privacyMode: { type: Boolean, default: false },
  state: { type: Object, required: true }
})
const api = useApi()
const panelRef = ref(null)
const { width: panelWidth, minimum: minWidth, maximum: maxWidth, resizing, start: startResize, finish: finishResize, keyboard: resizeKeyboard } = useAgentPanelResize(panelRef, ref(false), {
  storageKey: 'chat-group-members-width', defaultWidth: 280, minWidth: 220
})
const scrollRef = ref(null)
const activeSubTab = ref('members') // 'members' | 'events'
const groupEvents = ref([])
const groupEventsCounts = ref({ all: 0, join: 0, rename: 0, remove: 0, announce: 0, pat: 0, other: 0 })
const groupEventCategory = ref('all')
const groupEventsLoading = ref(false)
const groupEventsError = ref('')
let groupEventsLoadedOnce = false

const eventCategoryTabs = [
  { id: 'all', label: '全部' },
  { id: 'join', label: '进群' },
  { id: 'rename', label: '改群名' },
  { id: 'remove', label: '移出/退群' },
  { id: 'announce', label: '公告' },
  { id: 'pat', label: '拍一拍' },
]

const eventCategoryClass = (cat) => ({
  join: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300',
  rename: 'bg-sky-50 text-sky-700 dark:bg-sky-950/50 dark:text-sky-300',
  remove: 'bg-rose-50 text-rose-700 dark:bg-rose-950/50 dark:text-rose-300',
  announce: 'bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300',
  pat: 'bg-purple-50 text-purple-700 dark:bg-purple-950/50 dark:text-purple-300',
}[cat] || 'bg-gray-100 text-gray-600 dark:bg-gray-800 dark:text-gray-300')

const loadGroupEvents = async (force = false) => {
  if (groupEventsLoading.value) return
  if (groupEventsLoadedOnce && !force) return
  groupEventsLoading.value = true
  groupEventsError.value = ''
  try {
    const res = await api.getGroupSystemEvents(props.account, props.username, groupEventCategory.value, 120)
    groupEvents.value = Array.isArray(res?.items) ? res.items : []
    if (res?.counts && typeof res.counts === 'object') {
      groupEventsCounts.value = { all: 0, join: 0, rename: 0, remove: 0, announce: 0, pat: 0, other: 0, ...res.counts }
    }
    groupEventsLoadedOnce = true
  } catch (err) {
    groupEventsError.value = err?.message || '加载群动态失败'
  } finally {
    groupEventsLoading.value = false
  }
}

const openEventsTab = () => {
  activeSubTab.value = 'events'
  void loadGroupEvents(false)
}

const setGroupEventCategory = (cat) => {
  if (groupEventCategory.value === cat) return
  groupEventCategory.value = cat
  void loadGroupEvents(true)
}

const locateGroupEvent = async (ev) => {
  const anchorId = String(ev?.anchorId || '').trim()
  if (!anchorId || typeof props.state?.locateByAnchorId !== 'function') return
  await props.state.locateByAnchorId({
    targetUsername: props.username,
    anchorId,
    kind: 'group-event',
    label: ev.categoryLabel || '群动态定位'
  })
}

const members = ref([])
const totalActiveCount = ref(null)
const removedMembers = ref([])
const removedCount = ref(0)
const ignoredCount = ref(0)
const showIgnored = ref(false)
const removedCollapsed = ref(false)
const removedExpandedAll = ref(false)
const loading = ref(false)
const rescanning = ref(false)
const error = ref('')
const hasMore = ref(true)
let nextOffset = 0
const controller = new AbortController()
const profileHost = ref(null)
const profileStyle = ref({})
const memberCardPrefix = `group-member:${props.username}:`
const memberProfileOpen = computed(() => unref(props.state.contactProfileCardOpen)
  && String(unref(props.state.contactProfileCardMessageId)).startsWith(memberCardPrefix))
let memberAnchor = null
let profileObserver = null

const visibleRemovedMembers = computed(() => {
  if (removedExpandedAll.value) return removedMembers.value
  return removedMembers.value.slice(0, DEFAULT_REMOVED_VISIBLE)
})

const formatShortDate = (ts) => {
  const n = Number(ts || 0)
  if (!n) return ''
  const d = new Date(n > 1e12 ? n : n * 1000)
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  return `${mm}/${dd}`
}

const formatDateTime = (ts) => {
  const n = Number(ts || 0)
  if (!n) return ''
  const d = new Date(n > 1e12 ? n : n * 1000)
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  const hh = String(d.getHours()).padStart(2, '0')
  const mi = String(d.getMinutes()).padStart(2, '0')
  return `${d.getFullYear()}-${mm}-${dd} ${hh}:${mi}`
}

const removedMemberShortMeta = (m) => {
  if (m.status === 'ignored') return '已隐藏'
  if (m.removedAt > 0) return `${formatShortDate(m.removedAt)} 移出`
  if (m.lastMessageAt > 0) return `${formatShortDate(m.lastMessageAt)} 活跃`
  return '已移出'
}

const removedMemberTooltip = (m) => {
  const parts = [`${m.displayName}（已不在当前群聊）`]
  if (m.detectSource === 'snapshot_diff' && m.removedAt > 0) {
    parts.push(`实时变动发现于：${formatDateTime(m.removedAt)}`)
  } else if (m.detectSource === 'decrypted_contact_diff') {
    parts.push('来源：旧解密快照对比')
  } else {
    parts.push('来源：历史群消息回溯')
  }
  if (m.messageCount > 0) {
    parts.push(`群内历史发言：${m.messageCount} 条${m.lastMessageAt > 0 ? `（最后发言 ${formatDateTime(m.lastMessageAt)}）` : ''}`)
  }
  return parts.join('\n')
}

const toggleRemovedCollapsed = () => {
  removedCollapsed.value = !removedCollapsed.value
  try {
    localStorage.setItem(LS_REMOVED_COLLAPSED_KEY, removedCollapsed.value ? '1' : '0')
  } catch {}
}

const updateProfilePosition = () => {
  if (!profileHost.value || !memberAnchor) return
  const card = profileHost.value.getBoundingClientRect()
  profileStyle.value = {
    left: `${Math.max(8, memberAnchor.left - card.width - 8)}px`,
    top: `${Math.max(8, Math.min(memberAnchor.top, window.innerHeight - card.height - 8))}px`
  }
}
watch(profileHost, (element) => {
  profileObserver?.disconnect()
  if (!element) return
  updateProfilePosition()
  profileObserver = new ResizeObserver(updateProfilePosition)
  profileObserver.observe(element)
})

const onMemberClick = (member, isRemoved) => {
  props.state.closeContactProfileCard?.()
  props.state.openSenderMessages?.({
    username: member.username,
    displayName: member.displayName,
    avatar: member.avatar,
    memberStatus: isRemoved ? 'removed' : 'active',
    count: typeof member.messageCount === 'number' ? member.messageCount : null
  })
}

const onMemberMouseEnter = (event, member) => {
  const cardId = memberCardPrefix + member.username
  if (unref(props.state.contactProfileCardMessageId) !== cardId) props.state.closeContactProfileCard()
  memberAnchor = event.currentTarget.getBoundingClientRect()
  updateProfilePosition()
  props.state.onMessageAvatarMouseEnter({
    id: cardId,
    senderUsername: member.username,
    senderDisplayName: member.displayName,
    avatar: member.avatar,
    isGroup: false
  })
}

const applyRemovedMeta = (result) => {
  if (typeof result?.totalActiveCount === 'number') {
    totalActiveCount.value = result.totalActiveCount
  }
  if (Array.isArray(result?.removedMembers)) {
    removedMembers.value = result.removedMembers
  }
  if (typeof result?.removedCount === 'number') {
    removedCount.value = result.removedCount
  }
  if (typeof result?.ignoredCount === 'number') {
    ignoredCount.value = result.ignoredCount
  }
}

const loadMore = async () => {
  if (loading.value || !hasMore.value || controller.signal.aborted) return
  loading.value = true
  error.value = ''
  try {
    const isFirstPage = nextOffset === 0
    const result = await api.getChatGroupMembers({
      account: props.account,
      username: props.username,
      offset: nextOffset,
      includeRemoved: isFirstPage,
      includeIgnored: showIgnored.value,
      signal: controller.signal
    })
    if (controller.signal.aborted) return
    members.value.push(...(result.members || []))
    nextOffset = result.nextOffset
    hasMore.value = result.hasMore
    if (isFirstPage) applyRemovedMeta(result)
  } catch (err) {
    if (!controller.signal.aborted) error.value = err?.message || '群成员加载失败'
  } finally {
    loading.value = false
  }
  await nextTick()
  const el = scrollRef.value
  if (!error.value && el && el.scrollHeight <= el.clientHeight) void loadMore()
}

const handleRescan = async () => {
  if (rescanning.value || loading.value) return
  rescanning.value = true
  error.value = ''
  try {
    const res = await api.rescanChatGroupMembers({
      account: props.account,
      username: props.username,
      includeIgnored: showIgnored.value
    })
    applyRemovedMeta(res)
    // 同时刷新第一页在群成员，保持与最新状态一致
    members.value = []
    nextOffset = 0
    hasMore.value = true
    await loadMore()
  } catch (err) {
    error.value = err?.message || '重新同步群成员失败'
  } finally {
    rescanning.value = false
  }
}

const toggleShowIgnored = async () => {
  showIgnored.value = !showIgnored.value
  try {
    const result = await api.getChatGroupMembers({
      account: props.account,
      username: props.username,
      limit: 1,
      offset: 0,
      includeRemoved: true,
      includeIgnored: showIgnored.value
    })
    applyRemovedMeta(result)
  } catch {}
}

const toggleMemberIgnored = async (member) => {
  const nextIgnored = member.status !== 'ignored'
  try {
    await api.setGroupRemovedMemberState({
      account: props.account,
      username: props.username,
      memberUsername: member.username,
      ignored: nextIgnored
    })
    const result = await api.getChatGroupMembers({
      account: props.account,
      username: props.username,
      limit: 1,
      offset: 0,
      includeRemoved: true,
      includeIgnored: showIgnored.value
    })
    applyRemovedMeta(result)
  } catch (err) {
    error.value = err?.message || '更新移出成员显示状态失败'
  }
}

const onScroll = (event) => {
  props.state.closeContactProfileCard()
  const el = event.currentTarget
  if (el.scrollHeight - el.scrollTop - el.clientHeight < 120) void loadMore()
}

watch(resizing, async (active) => {
  props.state.closeContactProfileCard()
  if (active) return
  await nextTick()
  const el = scrollRef.value
  if (el && el.scrollHeight <= el.clientHeight) void loadMore()
})

onMounted(() => {
  try {
    removedCollapsed.value = localStorage.getItem(LS_REMOVED_COLLAPSED_KEY) === '1'
  } catch {}
  void loadMore()
})
onUnmounted(() => {
  controller.abort()
  profileObserver?.disconnect()
  props.state.closeContactProfileCard()
})
</script>
