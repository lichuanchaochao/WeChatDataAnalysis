<template>
  <div class="h-full flex min-h-0 bg-[var(--app-bg,#f5f5f5)] text-[var(--app-text-primary,#111)]">
    <!-- 左栏：人物档案列表（宽度可拖拽） -->
    <aside
      class="shrink-0 border-r border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex flex-col min-h-0 relative"
      :style="{ width: `${listWidth}px` }"
    >
      <div class="p-3 border-b border-[var(--app-border,#e5e7eb)] flex items-center justify-between gap-2">
        <h1 class="text-sm font-semibold">人物画像</h1>
        <button
          type="button"
          class="px-2.5 py-1 rounded-md bg-[var(--app-accent,#07c160)] text-white text-xs font-medium hover:brightness-95"
          @click="openCreateModal"
        >
          + 新建人物
        </button>
      </div>

      <div class="p-2 border-b border-[var(--app-border,#e5e7eb)]">
        <input
          v-model="searchText"
          type="search"
          placeholder="搜索已建档人物…"
          class="w-full h-8 px-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#f7f7f7)] outline-none focus:border-[var(--app-accent,#07c160)]"
        />
      </div>

      <div class="flex-1 overflow-y-auto p-2 flex flex-col gap-1">
        <div v-if="loadingList" class="text-xs text-[var(--app-text-muted,#888)] text-center py-6">加载中…</div>
        <div v-else-if="!filteredSubjects.length" class="text-xs text-[var(--app-text-muted,#888)] text-center py-8 px-3">
          暂无人物档案，点击上方「+ 新建人物」从微信联系人创建。
        </div>
        <button
          v-for="item in filteredSubjects"
          :key="item.id"
          type="button"
          class="w-full flex items-center gap-2.5 p-2 rounded-lg text-left transition-colors"
          :class="activeId === item.id ? 'bg-[#07c160]/12 text-[var(--app-text-primary,#111)]' : 'hover:bg-[var(--app-hover,rgba(128,128,128,0.08))]'"
          @click="selectSubject(item.id)"
        >
          <div class="w-9 h-9 rounded-full overflow-hidden bg-gray-200 shrink-0 flex items-center justify-center text-xs font-semibold" :class="{ 'privacy-blur': privacyMode }">
            <img v-if="item.avatar" :src="item.avatar" alt="" class="w-full h-full object-cover" />
            <span v-else>{{ (item.displayName || item.username || '?').slice(0, 1) }}</span>
          </div>
          <div class="min-w-0 flex-1">
            <div class="text-xs font-medium truncate" :class="{ 'privacy-blur': privacyMode }">{{ item.displayName || item.username }}</div>
            <div class="text-[11px] text-[var(--app-text-muted,#888)] truncate">
              {{ item.stats?.totalMessages || 0 }} 条消息 · {{ item.factCount || 0 }} 条事实
            </div>
          </div>
        </button>
      </div>
    </aside>

    <!-- 分隔条 1：拖拽调整左侧人物列表宽度 -->
    <div
      class="w-1.5 shrink-0 cursor-col-resize bg-transparent hover:bg-[#07c160]/35 active:bg-[#07c160]/60 transition-colors select-none"
      title="左右拖拽调整人物列表宽度（双击恢复默认）"
      @pointerdown="startResizeList"
      @dblclick="resetListWidth"
    />

    <!-- 右侧主工作区：双栏设计（中栏画像 + 右栏同屏聊天，宽度均支持左右拖拽） -->
    <div ref="rightSplitContainerRef" class="flex-1 min-w-0 flex min-h-0 overflow-hidden">
      <!-- 中栏：人物画像详情 -->
      <main class="flex-1 min-w-[280px] overflow-y-auto p-5">
      <div v-if="!activeSubject" class="h-full flex flex-col items-center justify-center text-center text-[var(--app-text-muted,#888)] gap-2">
        <p class="text-sm font-medium text-[var(--app-text-secondary,#555)]">选择或新建一位联系人，生成纯本地人物画像</p>
        <p class="text-xs max-w-md">零 Token 自动统计双方互动规律；点击「AI 生成/刷新画像」将使用您自配的模型提炼沟通风格、偏好雷区、历史约定与原文证据。</p>
      </div>

      <div v-else class="max-w-4xl mx-auto flex flex-col gap-5">
        <!-- 头部 -->
        <header class="flex items-center justify-between gap-4 flex-wrap pb-4 border-b border-[var(--app-border,#e5e7eb)]">
          <div class="flex items-center gap-3 min-w-0">
            <div class="w-12 h-12 rounded-full overflow-hidden bg-gray-200 shrink-0 flex items-center justify-center text-base font-semibold" :class="{ 'privacy-blur': privacyMode }">
              <img v-if="activeSubject.avatar" :src="activeSubject.avatar" alt="" class="w-full h-full object-cover" />
              <span v-else>{{ (activeSubject.displayName || activeSubject.username || '?').slice(0, 1) }}</span>
            </div>
            <div class="min-w-0">
              <h2 class="text-lg font-semibold truncate" :class="{ 'privacy-blur': privacyMode }">{{ activeSubject.displayName }}</h2>
              <p class="text-xs text-[var(--app-text-muted,#888)] truncate" :class="{ 'privacy-blur': privacyMode }">
                {{ activeSubject.username }}
                <span v-if="activeSubject.lastAnalyzedAt"> · 最近分析于 {{ formatTs(activeSubject.lastAnalyzedAt) }}</span>
              </p>
            </div>
          </div>

          <div class="flex items-center gap-2">
            <button
              type="button"
              class="px-3 py-1.5 rounded-lg bg-[var(--app-accent,#07c160)] text-white text-xs font-medium hover:brightness-95 disabled:opacity-50"
              :disabled="analyzing"
              @click="runAnalyze"
            >
              {{ analyzing ? '正在生成画像…' : (activeSubject.card?.summary ? '刷新 AI 画像' : 'AI 生成画像') }}
            </button>
            <button
              type="button"
              class="px-3 py-1.5 rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] text-xs hover:border-[var(--app-accent,#07c160)]"
              @click="exportPersonaMarkdown"
            >
              导出 Markdown
            </button>
            <button
              type="button"
              class="px-3 py-1.5 rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] text-xs hover:border-[var(--app-accent,#07c160)]"
              @click="toggleInlineChatPane"
            >
              {{ inlineChatOpen ? '隐藏同屏聊天' : '显示同屏聊天' }}
            </button>
            <button
              type="button"
              class="px-3 py-1.5 rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] text-xs hover:border-[var(--app-accent,#07c160)]"
              @click="jumpToChat(activeSubject.username)"
            >
              进入聊天
            </button>
            <button
              type="button"
              class="px-2.5 py-1.5 rounded-lg border border-rose-200 text-rose-600 text-xs hover:bg-rose-50"
              @click="removeSubject"
            >
              删除
            </button>
          </div>
        </header>

        <div v-if="statusNotice" class="text-xs px-3 py-2 rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200">
          {{ statusNotice }}
        </div>
        <div v-if="errorNotice" class="text-xs px-3 py-2 rounded-lg bg-rose-50 text-rose-600 border border-rose-200">
          {{ errorNotice }}
        </div>

        <!-- 零 Token 行为统计卡片 -->
        <section class="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <div class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-3">
            <div class="text-[11px] text-[var(--app-text-muted,#888)]">扫描消息总数</div>
            <div class="text-lg font-semibold mt-0.5">{{ activeSubject.stats?.totalMessages || 0 }}</div>
          </div>
          <div class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-3">
            <div class="text-[11px] text-[var(--app-text-muted,#888)]">我方 / 对方</div>
            <div class="text-lg font-semibold mt-0.5">
              {{ activeSubject.stats?.selfMessages || 0 }} / {{ activeSubject.stats?.otherMessages || 0 }}
            </div>
          </div>
          <div class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-3">
            <div class="text-[11px] text-[var(--app-text-muted,#888)]">活跃天数 / 高峰时段</div>
            <div class="text-lg font-semibold mt-0.5">
              {{ activeSubject.stats?.activeDays || 0 }} 天
              <span v-if="activeSubject.stats?.peakHour != null" class="text-xs font-normal text-[var(--app-text-muted,#888)]">
                ({{ activeSubject.stats.peakHour }}:00)
              </span>
            </div>
          </div>
          <div class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-3">
            <div class="text-[11px] text-[var(--app-text-muted,#888)]">互动跨度</div>
            <div class="text-xs font-medium mt-1.5">
              {{ activeSubject.stats?.firstTimeText || '—' }} ~ {{ activeSubject.stats?.lastTimeText || '—' }}
            </div>
          </div>
        </section>

        <!-- 用户补充背景备注 -->
        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4">
          <div class="flex items-center justify-between mb-2">
            <h3 class="text-xs font-semibold">补充背景与备注（AI 分析时会参考）</h3>
            <button
              type="button"
              class="text-xs text-[var(--app-accent,#07c160)] hover:underline"
              @click="saveNotes"
            >
              保存备注
            </button>
          </div>
          <textarea
            v-model="notesDraft"
            rows="2"
            placeholder="例如：大客户采购负责人、偏好直接看报价、常用暗语或关系背景…"
            class="w-full text-xs p-2.5 rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] outline-none focus:border-[var(--app-accent,#07c160)]"
            :class="{ 'privacy-blur': privacyMode }"
          />
        </section>

        <!-- 结构化人物画像卡片 -->
        <section v-if="activeSubject.card?.summary" class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-5 flex flex-col gap-4">
          <div>
            <h3 class="text-sm font-semibold mb-1.5">关系概述</h3>
            <p class="text-xs leading-6 text-[var(--app-text-secondary,#333)]" :class="{ 'privacy-blur': privacyMode }">
              {{ activeSubject.card.summary }}
            </p>
          </div>

          <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div v-for="sec in cardSections" :key="sec.key" class="rounded-lg bg-[var(--app-surface-subtle,#f8fafc)] p-3.5 border border-[var(--app-border,#eee)]">
              <h4 class="text-xs font-semibold mb-2 text-[var(--app-text-primary,#111)]">{{ sec.title }}</h4>
              <ul v-if="sec.items.length" class="list-disc pl-4 space-y-1 text-xs text-[var(--app-text-secondary,#444)]" :class="{ 'privacy-blur': privacyMode }">
                <li v-for="(line, i) in sec.items" :key="i">{{ line }}</li>
              </ul>
              <p v-else class="text-xs text-[var(--app-text-muted,#999)]">暂无明显记录</p>
            </div>
          </div>
        </section>

        <!-- 证据事实列表 -->
        <section v-if="activeSubject.facts?.length" class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4">
          <h3 class="text-sm font-semibold mb-3">原文证据事实（{{ activeSubject.facts.length }} 条）</h3>
          <div class="flex flex-col gap-2">
            <div
              v-for="fact in activeSubject.facts"
              :key="fact.id"
              class="p-3 rounded-lg border border-[var(--app-border,#eee)] flex items-start justify-between gap-3"
            >
              <div class="min-w-0 flex-1">
                <div class="flex items-center gap-2 mb-1">
                  <span class="px-1.5 py-0.5 rounded text-[10px] bg-[#07c160]/12 text-[#07c160] font-medium">{{ fact.aspect }}</span>
                  <span class="text-xs font-medium" :class="{ 'privacy-blur': privacyMode }">{{ fact.content }}</span>
                </div>
                <p v-if="fact.quote" class="text-[11px] text-[var(--app-text-muted,#777)] italic" :class="{ 'privacy-blur': privacyMode }">
                  “{{ fact.quote }}”
                </p>
              </div>
              <div class="flex items-center gap-1.5 shrink-0">
                <button
                  type="button"
                  class="text-[11px] px-2 py-1 rounded border border-[var(--app-border,#e5e7eb)] hover:border-[var(--app-accent,#07c160)]"
                  @click="jumpToChat(fact.username || activeSubject.username)"
                >
                  查看会话
                </button>
                <button
                  type="button"
                  class="text-[11px] px-2 py-1 rounded text-rose-500 hover:bg-rose-50"
                  title="移除不准确事实"
                  @click="removeFact(fact.id)"
                >
                  移除
                </button>
              </div>
            </div>
          </div>
        </section>
      </div>
    </main>

      <!-- 分隔条 2：拖拽调整画像栏与聊天栏宽度 -->
      <div
        v-if="activeSubject && inlineChatOpen"
        class="w-1.5 shrink-0 cursor-col-resize bg-[var(--app-border,#e5e7eb)]/60 hover:bg-[#07c160]/50 active:bg-[#07c160]/70 transition-colors select-none"
        title="左右拖拽调整画像与聊天栏宽度（双击恢复默认）"
        @pointerdown="startResizeChatPane"
        @dblclick="resetChatPaneWidth"
      />

      <!-- 右栏：完整微信对话界面（与聊天页一致） -->
      <div
        v-if="activeSubject && inlineChatOpen"
        class="shrink-0 min-h-0 flex flex-col border-l border-[var(--app-border,#e5e7eb)]"
        :style="{ width: `${chatPaneWidth}px` }"
      >
        <EmbeddedChatWorkspace
          :account="selectedAccount"
          :username="activeSubject.username"
          :display-name="activeSubject.displayName"
          :avatar="activeSubject.avatar"
          :hide-persona-button="true"
        />
      </div>
    </div>

    <!-- 新建人物弹窗 -->
    <div v-if="createModalOpen" class="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" @mousedown.self="createModalOpen = false">
      <div class="w-full max-w-md rounded-xl bg-[var(--app-surface,#fff)] border border-[var(--app-border,#e5e7eb)] shadow-xl p-4 flex flex-col gap-3">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-semibold">从联系人新建人物画像</h3>
          <button type="button" class="text-xs text-[var(--app-text-muted,#888)]" @click="createModalOpen = false">关闭</button>
        </div>
        <input
          v-model="contactKeyword"
          type="search"
          placeholder="搜索联系人昵称 / 备注 / 微信号…"
          class="w-full h-8 px-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#f7f7f7)] outline-none focus:border-[var(--app-accent,#07c160)]"
        />
        <div class="max-h-72 overflow-y-auto flex flex-col gap-1">
          <button
            v-for="c in contactCandidates"
            :key="c.username"
            type="button"
            class="w-full flex items-center gap-2.5 p-2 rounded-lg text-left hover:bg-[var(--app-hover,rgba(128,128,128,0.08))]"
            @click="createFromContact(c)"
          >
            <div class="w-8 h-8 rounded-full overflow-hidden bg-gray-200 shrink-0 flex items-center justify-center text-xs">
              <img v-if="c.avatar" :src="c.avatar" alt="" class="w-full h-full object-cover" />
              <span v-else>{{ (c.displayName || c.username || '?').slice(0, 1) }}</span>
            </div>
            <div class="min-w-0 flex-1">
              <div class="text-xs font-medium truncate">{{ c.displayName || c.remark || c.nickname || c.username }}</div>
              <div class="text-[11px] text-[var(--app-text-muted,#888)] truncate">{{ c.username }}</div>
            </div>
            <span class="text-xs text-[var(--app-accent,#07c160)]">建档</span>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import EmbeddedChatWorkspace from '~/components/chat/EmbeddedChatWorkspace.vue'
import { useApi } from '~/composables/useApi'
import { useChatAccountsStore } from '~/stores/chatAccounts'
import { usePrivacyStore } from '~/stores/privacy'

useHead({ title: '人物画像 - 微信数据分析工具' })

const route = useRoute()
const api = useApi()
const chatAccounts = useChatAccountsStore()
const { selectedAccount } = storeToRefs(chatAccounts)
const privacyStore = usePrivacyStore()
const { privacyMode } = storeToRefs(privacyStore)

const LIST_WIDTH_KEY = 'wda_persona_list_width_v1'
const CHAT_WIDTH_KEY = 'wda_persona_chat_width_v1'
const INLINE_CHAT_OPEN_KEY = 'wda_persona_inline_chat_open_v1'

const readNum = (key, fallback, min, max) => {
  if (!process.client || typeof window === 'undefined') return fallback
  try {
    const v = Number(window.localStorage.getItem(key))
    if (Number.isFinite(v) && v >= min && v <= max) return Math.round(v)
  } catch {}
  return fallback
}

const listWidth = ref(readNum(LIST_WIDTH_KEY, 240, 180, 420))
const chatPaneWidth = ref(readNum(CHAT_WIDTH_KEY, 520, 320, 960))
const inlineChatOpen = ref(
  process.client && typeof window !== 'undefined'
    ? window.localStorage.getItem(INLINE_CHAT_OPEN_KEY) !== '0'
    : true
)
const rightSplitContainerRef = ref(null)

const restorePersonaWidths = () => {
  if (!process.client || typeof window === 'undefined') return
  listWidth.value = readNum(LIST_WIDTH_KEY, 240, 180, 420)
  chatPaneWidth.value = readNum(CHAT_WIDTH_KEY, 520, 320, 960)
  try {
    inlineChatOpen.value = window.localStorage.getItem(INLINE_CHAT_OPEN_KEY) !== '0'
  } catch {}
}

const toggleInlineChatPane = () => {
  inlineChatOpen.value = !inlineChatOpen.value
  if (process.client && typeof window !== 'undefined') {
    try { window.localStorage.setItem(INLINE_CHAT_OPEN_KEY, inlineChatOpen.value ? '1' : '0') } catch {}
  }
}

const resetListWidth = () => {
  listWidth.value = 240
  try { window.localStorage.setItem(LIST_WIDTH_KEY, '240') } catch {}
}

const resetChatPaneWidth = () => {
  const containerW = rightSplitContainerRef.value?.clientWidth || 0
  const next = containerW > 720 ? Math.round(containerW * 0.5) : 520
  chatPaneWidth.value = Math.max(320, Math.min(960, next))
  try { window.localStorage.setItem(CHAT_WIDTH_KEY, String(chatPaneWidth.value)) } catch {}
}

let activeResizeCleanup = null
const startDragResize = (onMove, onDone) => {
  if (!process.client || typeof window === 'undefined') return
  if (activeResizeCleanup) activeResizeCleanup()
  const handleMove = (e) => onMove(e)
  const handleUp = () => {
    window.removeEventListener('pointermove', handleMove)
    window.removeEventListener('pointerup', handleUp)
    document.body.style.cursor = ''
    document.body.style.userSelect = ''
    activeResizeCleanup = null
    if (onDone) onDone()
  }
  document.body.style.cursor = 'col-resize'
  document.body.style.userSelect = 'none'
  window.addEventListener('pointermove', handleMove)
  window.addEventListener('pointerup', handleUp)
  activeResizeCleanup = () => {
    window.removeEventListener('pointermove', handleMove)
    window.removeEventListener('pointerup', handleUp)
    document.body.style.cursor = ''
    document.body.style.userSelect = ''
  }
}

const startResizeList = (e) => {
  const startX = e.clientX
  const startW = listWidth.value
  startDragResize(
    (ev) => {
      listWidth.value = Math.max(180, Math.min(420, Math.round(startW + (ev.clientX - startX))))
      try { window.localStorage.setItem(LIST_WIDTH_KEY, String(listWidth.value)) } catch {}
    },
    () => {
      try { window.localStorage.setItem(LIST_WIDTH_KEY, String(listWidth.value)) } catch {}
    }
  )
}

const startResizeChatPane = (e) => {
  const startX = e.clientX
  const startW = chatPaneWidth.value
  const containerW = rightSplitContainerRef.value?.clientWidth || 1200
  const maxChatW = Math.max(360, Math.min(960, containerW - 280))
  startDragResize(
    (ev) => {
      // Dragging left increases right chat pane width
      chatPaneWidth.value = Math.max(320, Math.min(maxChatW, Math.round(startW - (ev.clientX - startX))))
      try { window.localStorage.setItem(CHAT_WIDTH_KEY, String(chatPaneWidth.value)) } catch {}
    },
    () => {
      try { window.localStorage.setItem(CHAT_WIDTH_KEY, String(chatPaneWidth.value)) } catch {}
    }
  )
}

onBeforeUnmount(() => {
  if (activeResizeCleanup) activeResizeCleanup()
})

const subjects = ref([])
const loadingList = ref(false)
const searchText = ref('')
const activeId = ref('')
const activeSubject = ref(null)
const notesDraft = ref('')
const analyzing = ref(false)
const statusNotice = ref('')
const errorNotice = ref('')

const createModalOpen = ref(false)
const contactKeyword = ref('')
const contactCandidates = ref([])

const filteredSubjects = computed(() => {
  const kw = searchText.value.trim().toLowerCase()
  if (!kw) return subjects.value
  return subjects.value.filter(
    (s) =>
      String(s.displayName || '').toLowerCase().includes(kw) ||
      String(s.username || '').toLowerCase().includes(kw)
  )
})

const cardSections = computed(() => {
  const c = activeSubject.value?.card || {}
  return [
    { key: 'background', title: '身份与背景', items: c.background || [] },
    { key: 'communicationStyle', title: '沟通风格与性格', items: c.communicationStyle || [] },
    { key: 'preferencesAndTaboos', title: '偏好、关注点与雷区', items: c.preferencesAndTaboos || [] },
    { key: 'keyEventsAndPromises', title: '关键往来事件与约定', items: c.keyEventsAndPromises || [] },
    { key: 'suggestions', title: '相处与沟通建议', items: c.suggestions || [] },
  ]
})

const formatTs = (sec) => {
  if (!sec) return ''
  return new Date(sec * 1000).toLocaleString()
}

const loadSubjects = async () => {
  await chatAccounts.ensureLoaded()
  if (!selectedAccount.value) return
  loadingList.value = true
  try {
    const resp = await api.listPersonaSubjects(selectedAccount.value)
    subjects.value = Array.isArray(resp?.subjects) ? resp.subjects : []
    if (!activeId.value && subjects.value.length) {
      await selectSubject(subjects.value[0].id)
    }
  } finally {
    loadingList.value = false
  }
}

const selectSubject = async (id) => {
  activeId.value = id
  statusNotice.value = ''
  errorNotice.value = ''
  try {
    const resp = await api.getPersonaSubject(id)
    activeSubject.value = resp?.subject || null
    notesDraft.value = activeSubject.value?.notes || ''
  } catch (e) {
    errorNotice.value = e?.message || '读取人物档案失败'
  }
}

const loadContactsForModal = async () => {
  if (!selectedAccount.value) return
  try {
    const resp = await api.listChatContacts({
      account: selectedAccount.value,
      keyword: contactKeyword.value || '',
      include_officials: false,
      limit: 40,
      offset: 0,
    })
    contactCandidates.value = Array.isArray(resp?.contacts) ? resp.contacts : []
  } catch {}
}

const openCreateModal = async () => {
  createModalOpen.value = true
  await loadContactsForModal()
}

const createFromContact = async (c) => {
  createModalOpen.value = false
  errorNotice.value = ''
  try {
    const resp = await api.createPersonaSubject({
      account: selectedAccount.value,
      username: c.username,
      display_name: c.displayName || c.remark || c.nickname || c.username,
      avatar: c.avatar || '',
    })
    await loadSubjects()
    if (resp?.subject?.id) await selectSubject(resp.subject.id)
    statusNotice.value = '已创建人物档案并完成基础互动统计'
  } catch (e) {
    errorNotice.value = e?.message || '创建失败'
  }
}

const saveNotes = async () => {
  if (!activeSubject.value) return
  try {
    const resp = await api.updatePersonaSubject(activeSubject.value.id, { notes: notesDraft.value })
    activeSubject.value = resp?.subject || activeSubject.value
    statusNotice.value = '补充备注已保存'
  } catch (e) {
    errorNotice.value = e?.message || '保存备注失败'
  }
}

const runAnalyze = async () => {
  if (!activeSubject.value || analyzing.value) return
  analyzing.value = true
  statusNotice.value = ''
  errorNotice.value = ''
  try {
    const resp = await api.analyzePersonaSubject(activeSubject.value.id, { max_messages: 300 })
    activeSubject.value = resp?.subject || activeSubject.value
    statusNotice.value = resp?.message || 'AI 人物画像已生成并保存至本地'
    await loadSubjects()
  } catch (e) {
    errorNotice.value = e?.data?.detail || e?.message || '生成画像失败，请检查「设置 → AI 服务」配置'
  } finally {
    analyzing.value = false
  }
}

const removeFact = async (factId) => {
  try {
    await api.deletePersonaFact(factId)
    if (activeSubject.value?.id) await selectSubject(activeSubject.value.id)
  } catch {}
}

const removeSubject = async () => {
  if (!activeSubject.value) return
  try {
    await api.deletePersonaSubject(activeSubject.value.id)
    activeSubject.value = null
    activeId.value = ''
    await loadSubjects()
  } catch {}
}

const jumpToChat = async (username) => {
  if (!username) return
  await navigateTo(`/chat/${encodeURIComponent(username)}`)
}

const exportPersonaMarkdown = () => {
  const s = activeSubject.value
  if (!s) return
  const lines = [
    `# 人物画像：${s.displayName} (${s.username})`,
    '',
    `- 总消息数：${s.stats?.totalMessages || 0}（我方 ${s.stats?.selfMessages || 0} / 对方 ${s.stats?.otherMessages || 0}）`,
    `- 互动跨度：${s.stats?.firstTimeText || '—'} ~ ${s.stats?.lastTimeText || '—'}`,
    s.notes ? `- 补充背景：${s.notes}` : '',
    '',
    s.card?.summary ? `## 关系概述\n\n${s.card.summary}\n` : '',
  ]
  for (const sec of cardSections.value) {
    if (sec.items.length) {
      lines.push(`## ${sec.title}\n`)
      for (const it of sec.items) lines.push(`- ${it}`)
      lines.push('')
    }
  }
  if (s.facts?.length) {
    lines.push('## 原文证据事实\n')
    for (const f of s.facts) {
      lines.push(`- **[${f.aspect}]** ${f.content}${f.quote ? `（原文：“${f.quote}”）` : ''}`)
    }
  }
  const blob = new Blob([lines.filter((x) => x !== '').join('\n')], { type: 'text/markdown;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `persona-${s.displayName || s.username}.md`
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

let kwTimer = null
watch(contactKeyword, () => {
  if (!createModalOpen.value) return
  if (kwTimer) clearTimeout(kwTimer)
  kwTimer = setTimeout(loadContactsForModal, 220)
})

watch(selectedAccount, () => {
  activeId.value = ''
  activeSubject.value = null
  void loadSubjects()
})

const handleRouteQuickPersona = async () => {
  const uname = String(route.query?.username || '').trim()
  if (!uname || !selectedAccount.value) return
  const existing = subjects.value.find((s) => s.username === uname)
  if (existing) {
    await selectSubject(existing.id)
    return
  }
  try {
    const resp = await api.createPersonaSubject({
      account: selectedAccount.value,
      username: uname,
      display_name: String(route.query?.name || uname),
      avatar: String(route.query?.avatar || ''),
    })
    await loadSubjects()
    if (resp?.subject?.id) {
      await selectSubject(resp.subject.id)
      statusNotice.value = `已将「${resp.subject.displayName || uname}」加入人物画像并更新基础统计`
    }
  } catch (e) {
    errorNotice.value = e?.message || '快捷加入人物画像失败'
  }
}

watch(
  () => route.query?.username,
  (uname) => {
    if (uname && selectedAccount.value) {
      void handleRouteQuickPersona()
    }
  }
)

onMounted(async () => {
  restorePersonaWidths()
  await loadSubjects()
  await handleRouteQuickPersona()
})
</script>
