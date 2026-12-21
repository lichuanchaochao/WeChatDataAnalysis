<template>
  <section
    v-if="contact"
    ref="rootEl"
    class="chat-composer relative shrink-0 flex flex-col select-none border-t border-[var(--chat-header-border,var(--app-border,#e5e7eb))] bg-[var(--chat-composer-bg,var(--app-surface-bg,#ffffff))] text-[var(--app-text-primary,#191919)]"
    :class="{ 'is-dragging': dragging, 'is-collapsed': collapsed }"
    :style="collapsed ? undefined : { height: `${panelHeight}px` }"
    @dragenter.prevent="onDragEnter"
    @dragover.prevent="onDragOver"
    @dragleave.prevent="onDragLeave"
    @drop.prevent="onDrop"
  >
    <!-- 顶部可拖拽调节高度手柄 -->
    <div
      v-if="!collapsed"
      class="composer-resizer h-1.5 -mt-0.5 cursor-row-resize shrink-0 flex items-center justify-center group"
      title="上下拖拽调节发送框高度（双击恢复默认）"
      @mousedown.prevent="startResize"
      @dblclick="resetHeight"
    >
      <span class="w-10 h-0.5 rounded-full bg-transparent group-hover:bg-[var(--app-accent,#07c160)]/70 transition-colors" />
    </div>

    <!-- 拖拽附件浮层 -->
    <div
      v-if="dragging"
      class="pointer-events-none absolute inset-1 z-30 rounded-lg border-2 border-dashed border-[var(--app-accent,#07c160)] bg-[var(--app-accent,#07c160)]/10 flex items-center justify-center backdrop-blur-[1px]"
    >
      <div class="px-3 py-1.5 rounded-md bg-[var(--app-surface-bg,#ffffff)]/95 border border-[var(--app-accent,#07c160)]/40 text-xs font-medium text-[var(--app-accent,#07c160)] shadow-sm">
        松开即可添加本地图片 / 视频 / 文件
      </div>
    </div>

    <!-- 上方功能工具栏 -->
    <div class="composer-toolbar px-3 py-1.5 flex items-center justify-between gap-2 shrink-0">
      <div class="flex items-center gap-1 min-w-0 flex-wrap">
        <!-- 表情按钮 + 浮层 -->
        <div ref="emojiAnchorEl" class="relative">
          <button
            type="button"
            class="composer-tool-btn"
            :class="{ 'is-active': emojiOpen }"
            title="插入常用表情"
            @click.stop="toggleEmoji"
          >
            <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <circle cx="12" cy="12" r="9" />
              <path d="M8.5 14.5s1.3 2 3.5 2 3.5-2 3.5-2" />
              <circle cx="9" cy="10" r="0.8" fill="currentColor" />
              <circle cx="15" cy="10" r="0.8" fill="currentColor" />
            </svg>
            <span class="hidden sm:inline">表情</span>
          </button>

          <div
            v-if="emojiOpen"
            class="composer-popover absolute left-0 bottom-full mb-1.5 z-40 w-[264px] rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-bg,#ffffff)] shadow-xl p-2"
            @click.stop
          >
            <div class="text-[10.5px] text-[var(--app-text-muted,#909090)] px-1 pb-1.5 flex items-center justify-between">
              <span>常用表情</span>
              <button type="button" class="hover:text-[var(--app-text-primary,#191919)]" @click="emojiOpen = false">关闭</button>
            </div>
            <div class="grid grid-cols-8 gap-1">
              <button
                v-for="emo in EMOJI_LIST"
                :key="emo"
                type="button"
                class="h-7 w-7 rounded-md text-base flex items-center justify-center hover:bg-[var(--app-list-hover,#eaeaea)] transition-colors"
                @click="insertEmoji(emo)"
              >
                {{ emo }}
              </button>
            </div>
          </div>
        </div>

        <!-- 选择本地文件 -->
        <button
          type="button"
          class="composer-tool-btn"
          :disabled="choosingFiles || sending"
          title="选择本地图片、视频或任意文件（支持多选和直接拖拽）"
          @click="chooseLocalFiles"
        >
          <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M21.44 11.05l-8.49 8.49a5.5 5.5 0 01-7.78-7.78l8.49-8.49a3.5 3.5 0 014.95 4.95l-8.5 8.49a1.5 1.5 0 01-2.12-2.12l7.78-7.78" />
          </svg>
          <span class="hidden sm:inline">{{ choosingFiles ? '选择中…' : '图片/文件' }}</span>
        </button>

        <!-- @ 群成员（仅群聊显示） -->
        <div v-if="isGroup" ref="mentionAnchorEl" class="relative">
          <button
            type="button"
            class="composer-tool-btn"
            :class="{ 'is-active': mentionOpen }"
            title="选择群成员插入 @昵称（只读本地群成员目录）"
            @click.stop="toggleMention"
          >
            <span class="text-[13px] font-semibold leading-none">@</span>
            <span class="hidden sm:inline">群成员</span>
          </button>

          <div
            v-if="mentionOpen"
            class="composer-popover absolute left-0 bottom-full mb-1.5 z-40 w-[260px] rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-bg,#ffffff)] shadow-xl p-2 flex flex-col gap-1.5"
            @click.stop
          >
            <div class="flex items-center gap-1.5">
              <input
                ref="mentionSearchEl"
                v-model="mentionQuery"
                type="text"
                placeholder="搜索群成员昵称…"
                class="flex-1 h-7 px-2 text-xs rounded-md border border-[var(--app-input-border,#e5e7eb)] bg-[var(--app-input-bg,#ffffff)] text-[var(--app-text-primary,#191919)] outline-none focus:border-[var(--app-accent,#07c160)]"
              />
              <button
                type="button"
                class="h-7 px-2 rounded-md border border-[var(--app-border,#e5e7eb)] text-[10.5px] text-[var(--app-text-secondary,#5f5f5f)] hover:bg-[var(--app-list-hover,#eaeaea)]"
                :disabled="loadingMembers"
                title="重新拉取本地群成员"
                @click="loadGroupMembers(true)"
              >
                刷新
              </button>
            </div>
            <div v-if="loadingMembers" class="py-4 text-center text-[11px] text-[var(--app-text-muted,#909090)]">
              正在读取本地群成员…
            </div>
            <div v-else-if="membersError" class="py-2 px-1 text-[11px] text-rose-500">
              {{ membersError }}
            </div>
            <div v-else class="max-h-48 overflow-y-auto flex flex-col gap-0.5">
              <button
                type="button"
                class="w-full text-left px-2 py-1.5 rounded-md text-xs font-medium text-[var(--app-accent,#07c160)] hover:bg-[var(--app-list-hover,#eaeaea)] flex items-center justify-between"
                @click="insertMention('所有人')"
              >
                <span>@所有人</span>
                <span class="text-[10px] text-[var(--app-text-muted,#909090)]">快捷</span>
              </button>
              <button
                v-for="m in filteredGroupMembers"
                :key="m.username"
                type="button"
                class="w-full text-left px-2 py-1.5 rounded-md text-xs hover:bg-[var(--app-list-hover,#eaeaea)] flex items-center justify-between gap-2"
                @click="insertMention(m.displayName || m.groupNickname || m.nickname || m.username)"
              >
                <span class="truncate text-[var(--app-text-primary,#191919)]">{{ m.displayName || m.groupNickname || m.nickname || m.username }}</span>
                <span v-if="m.groupNickname && m.nickname && m.groupNickname !== m.nickname" class="text-[10px] text-[var(--app-text-muted,#909090)] truncate max-w-[84px]">
                  {{ m.nickname }}
                </span>
              </button>
              <div v-if="!filteredGroupMembers.length" class="py-3 text-center text-[11px] text-[var(--app-text-muted,#909090)]">
                无匹配群成员
              </div>
            </div>
          </div>
        </div>

        <!-- AI 帮我回快捷切换 -->
        <button
          type="button"
          class="composer-tool-btn"
          :class="{ 'is-active': replyDraftOpen }"
          title="打开或关闭右侧「AI 帮我回」草稿抽屉"
          @click="emit('toggle-reply-draft')"
        >
          <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M12 3l1.9 4.5L18.5 9l-4.6 1.5L12 15l-1.9-4.5L5.5 9l4.6-1.5L12 3z" />
            <path d="M18.5 15.5l.8 1.9 1.9.8-1.9.8-.8 1.9-.8-1.9-1.9-.8 1.9-.8.8-1.9z" />
          </svg>
          <span class="hidden sm:inline">帮我回</span>
        </button>

        <!-- 收起状态下的草稿提示 -->
        <button
          v-if="collapsed && (draftText.trim() || files.length)"
          type="button"
          class="ml-1 px-2 py-0.5 rounded-full text-[10.5px] bg-[var(--app-accent,#07c160)]/12 text-[var(--app-accent,#07c160)] hover:bg-[var(--app-accent,#07c160)]/20"
          @click="toggleCollapsed(false)"
        >
          有未发送草稿{{ files.length ? `（${files.length}附件）` : '' }}
        </button>
      </div>

      <!-- 右侧轻量状态与收起/展开 -->
      <div class="flex items-center gap-1.5 shrink-0">
        <button
          v-if="circuitOpen"
          type="button"
          class="px-2 py-0.5 rounded-full text-[10.5px] font-medium bg-rose-600 text-white hover:bg-rose-700 transition-colors"
          :title="circuitReason ? `熔断原因：${circuitReason}（点击前往自动化中心重置）` : '当前账号已触发熔断保护，点击前往重置'"
          @click="openAutomationReset"
        >
          ⚠️ 已熔断 · 去重置
        </button>
        <button
          v-else
          type="button"
          class="px-2 py-0.5 rounded-full text-[10.5px] border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-soft,#f7f7f7)] text-[var(--app-text-muted,#909090)] hover:text-[var(--app-text-primary,#191919)] transition-colors"
          title="点击前往「自动化中心」切换执行器或调整风控参数"
          @click="openAutomationSettings"
        >
          {{ modeLabel }}
        </button>

        <button
          type="button"
          class="composer-tool-btn !px-1.5"
          :title="collapsed ? '展开底部发送框' : '收起底部发送框（腾出更多聊天阅读区）'"
          @click="toggleCollapsed()"
        >
          <svg
            class="w-3.5 h-3.5 transition-transform"
            :class="{ 'rotate-180': collapsed }"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <path d="M6 9l6 6 6-6" />
          </svg>
          <span class="text-[11px]">{{ collapsed ? '展开' : '收起' }}</span>
        </button>
      </div>
    </div>

    <!-- 展开后的编辑区与底部栏 -->
    <template v-if="!collapsed">
      <!-- 已选附件紧凑标签条 -->
      <div
        v-if="files.length"
        class="px-3 pb-1.5 flex items-center gap-1.5 flex-wrap max-h-20 overflow-y-auto shrink-0"
      >
        <span
          v-for="path in files"
          :key="path"
          class="inline-flex items-center gap-1 max-w-full pl-2 pr-1 py-0.5 rounded-full border border-[var(--app-accent,#07c160)]/35 bg-[var(--app-surface-soft,#f7f7f7)] text-[11px] text-[var(--app-text-primary,#191919)]"
          :title="path"
        >
          <span aria-hidden="true">{{ attachmentKindIcon(path) }}</span>
          <span class="truncate max-w-[180px]">{{ attachmentFileName(path) }}</span>
          <span class="text-[9.5px] uppercase text-[var(--app-text-muted,#909090)]">
            {{ attachmentExtension(path).replace('.', '') || '文件' }}
          </span>
          <button
            type="button"
            class="w-4 h-4 inline-flex items-center justify-center rounded-full text-rose-500 hover:bg-rose-500/15 font-bold leading-none disabled:opacity-40"
            :disabled="sending"
            title="移除该附件"
            @click="removeFile(path)"
          >
            ×
          </button>
        </span>
        <button
          v-if="files.length > 1"
          type="button"
          class="text-[10.5px] text-[var(--app-text-muted,#909090)] hover:text-rose-500 px-1"
          :disabled="sending"
          @click="clearFiles"
        >
          清空附件
        </button>
      </div>

      <!-- 中间文本输入区 -->
      <div class="flex-1 min-h-0 px-3 flex flex-col">
        <textarea
          ref="textareaEl"
          v-model="draftText"
          :disabled="sending"
          :placeholder="inputPlaceholder"
          class="composer-textarea flex-1 w-full min-h-[34px] resize-none bg-transparent text-[13.5px] leading-relaxed text-[var(--app-text-primary,#191919)] placeholder:text-[var(--app-text-muted,#909090)] outline-none select-text disabled:opacity-60"
          @focus="closePopovers"
          @mousedown="closePopovers"
          @keydown="onKeydown"
          @paste="onPaste"
        />
      </div>

      <!-- 底部回执 / 快捷键切换 / 发送按钮 -->
      <div class="px-3 py-1.5 flex items-center justify-between gap-2 shrink-0">
        <div class="min-w-0 flex-1 flex items-center gap-2">
          <!-- 状态回执 / 拦截提示 -->
          <div
            v-if="feedback"
            class="text-[11px] truncate flex items-center gap-1.5"
            :class="feedbackClass"
            :title="feedback.text"
          >
            <span class="truncate">{{ feedback.text }}</span>
            <button
              v-if="feedback.showReset"
              type="button"
              class="shrink-0 underline font-medium hover:opacity-80"
              @click="openAutomationReset"
            >
              去重置
            </button>
          </div>
          <span v-else class="text-[10.5px] text-[var(--app-text-muted,#909090)] truncate">
            支持拖拽或粘贴本地文件路径 · {{ enterToSend ? 'Enter 发送，Shift+Enter 换行' : 'Ctrl+Enter 发送，Enter 换行' }}
          </span>
        </div>

        <div class="flex items-center gap-2 shrink-0">
          <!-- 快捷键模式切换（防误发） -->
          <button
            type="button"
            class="px-2 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-soft,#f7f7f7)] text-[10.5px] text-[var(--app-text-secondary,#5f5f5f)] hover:border-[var(--app-accent,#07c160)] transition-colors"
            :title="enterToSend ? '当前：Enter 直接发送 / Shift+Enter 换行（点击切回 Ctrl+Enter 防误发）' : '当前：Ctrl+Enter 发送 / Enter 换行（点击切换为微信原生 Enter 发送）'"
            @click="toggleEnterToSend"
          >
            {{ enterToSend ? 'Enter 发送' : 'Ctrl+Enter 发送' }}
          </button>

          <!-- 发送按钮 -->
          <button
            type="button"
            class="h-8 px-4 rounded-md bg-[var(--app-accent,#07c160)] hover:bg-[var(--app-accent-hover,#06ad56)] text-white text-xs font-medium transition-colors disabled:opacity-45 disabled:cursor-not-allowed flex items-center gap-1.5"
            :disabled="!canSend"
            @click="handleSend"
          >
            <span>{{ sending ? '发送中…' : sendButtonLabel }}</span>
          </button>
        </div>
      </div>
    </template>
  </section>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useApi } from '~/composables/useApi'
import {
  attachmentExtension,
  attachmentFileName,
  attachmentKindIcon,
  cleanAttachmentPath,
  inferAttachmentMessageType,
  parseAttachmentPaths,
} from '~/utils/attachmentFiles'

// 按 account:username 在前端内存中暂存未发完的文字与附件，切会话再切回不丢失
const DRAFT_STORE = new Map()
const GROUP_MEMBERS_CACHE = new Map()

const LS_HEIGHT_KEY = 'wda_chat_composer_height_v1'
const LS_COLLAPSED_KEY = 'wda_chat_composer_collapsed_v1'
const LS_ENTER_SEND_KEY = 'wda_chat_composer_enter_send_v1'
const DEFAULT_HEIGHT = 144
const MIN_HEIGHT = 96
const MAX_HEIGHT = 360

const EMOJI_LIST = [
  '😀', '😄', '😁', '😂', '🤣', '😊', '😉', '😍',
  '🥰', '😘', '🤔', '😅', '😭', '😤', '😳', '🙏',
  '👍', '👏', '🤝', '👌', '💪', '🎉', '🔥', '❤️',
  '🌹', '☕', '🎁', '✅', '⚡', '📌', '💡', '🚀',
  '📦', '📄', '💰', '📞', '⏰', '✨', '🫡', '🥳',
]

const props = defineProps({
  account: { type: String, default: '' },
  contact: { type: Object, default: null },
  replyDraftOpen: { type: Boolean, default: false },
  insertSignal: { type: Object, default: null },
})

const emit = defineEmits(['toggle-reply-draft', 'sent'])
const api = useApi()

const rootEl = ref(null)
const emojiAnchorEl = ref(null)
const mentionAnchorEl = ref(null)
const textareaEl = ref(null)
const mentionSearchEl = ref(null)

const panelHeight = ref(DEFAULT_HEIGHT)
const collapsed = ref(false)
const enterToSend = ref(false)

const draftText = ref('')
const files = ref([])
const sending = ref(false)
const choosingFiles = ref(false)
const dragging = ref(false)
let dragDepth = 0

const emojiOpen = ref(false)
const mentionOpen = ref(false)
const mentionQuery = ref('')
const groupMembers = ref([])
const loadingMembers = ref(false)
const membersError = ref('')

const automationMode = ref('win_direct_ocr')
const circuitOpen = ref(false)
const circuitReason = ref('')

const feedback = ref(null) // { tone: 'ok' | 'warn' | 'err' | 'info', text: string, showReset?: boolean }
let feedbackTimer = null

const isGroup = computed(() => {
  const c = props.contact
  if (!c) return false
  return Boolean(c.isGroup || String(c.username || '').endsWith('@chatroom'))
})

const contactKey = computed(() => {
  const acc = String(props.account || '').trim()
  const uname = String(props.contact?.username || props.contact?.id || '').trim()
  return uname ? `${acc}:${uname}` : ''
})

const modeLabel = computed(() => ({
  win_direct_ocr: '免UIA直发',
  clipboard_only: '仅复制',
  wecom_api: '企微插槽',
}[automationMode.value] || automationMode.value || '免UIA直发'))

const sendButtonLabel = computed(() => {
  if (automationMode.value === 'clipboard_only') return '复制待发'
  if (files.value.length && !draftText.value.trim()) return `发送附件(${files.value.length})`
  return '发送'
})

const inputPlaceholder = computed(() => {
  const name = props.contact?.name || props.contact?.displayName || '当前会话'
  return `给「${name}」发消息（免UIA + OCR核对标题直发，可拖拽图片/文件）…`
})

const canSend = computed(() => {
  if (sending.value || !props.contact) return false
  return Boolean(draftText.value.trim() || files.value.length)
})

const feedbackClass = computed(() => {
  const tone = feedback.value?.tone
  if (tone === 'ok') return 'text-emerald-600 dark:text-emerald-400 font-medium'
  if (tone === 'warn') return 'text-amber-600 dark:text-amber-400 font-medium'
  if (tone === 'err') return 'text-rose-600 dark:text-rose-400 font-medium'
  return 'text-[var(--app-text-secondary,#5f5f5f)]'
})

const filteredGroupMembers = computed(() => {
  const q = mentionQuery.value.trim().toLowerCase()
  const list = groupMembers.value || []
  if (!q) return list.slice(0, 120)
  return list.filter((m) => {
    const hay = `${m.displayName || ''} ${m.groupNickname || ''} ${m.nickname || ''} ${m.username || ''}`.toLowerCase()
    return hay.includes(q)
  }).slice(0, 120)
})

const setFeedback = (tone, text, { autoClearMs = 0, showReset = false } = {}) => {
  if (feedbackTimer) {
    clearTimeout(feedbackTimer)
    feedbackTimer = null
  }
  feedback.value = text ? { tone, text, showReset } : null
  if (text && autoClearMs > 0) {
    feedbackTimer = setTimeout(() => {
      feedback.value = null
      feedbackTimer = null
    }, autoClearMs)
  }
}

const persistCurrentDraft = (key = contactKey.value) => {
  if (!key) return
  const t = draftText.value
  const f = files.value.slice()
  if (!t && !f.length) {
    DRAFT_STORE.delete(key)
  } else {
    DRAFT_STORE.set(key, { text: t, files: f })
  }
}

const restoreDraftForKey = (key) => {
  if (!key) {
    draftText.value = ''
    files.value = []
    return
  }
  const saved = DRAFT_STORE.get(key)
  draftText.value = saved?.text || ''
  files.value = Array.isArray(saved?.files) ? saved.files.slice() : []
}

// 切换联系人时自动保存旧草稿并恢复新草稿
watch(contactKey, (nextKey, prevKey) => {
  if (prevKey && prevKey !== nextKey) {
    persistCurrentDraft(prevKey)
  }
  emojiOpen.value = false
  mentionOpen.value = false
  mentionQuery.value = ''
  setFeedback(null, '')
  restoreDraftForKey(nextKey)
}, { immediate: true })

watch([draftText, files], () => {
  persistCurrentDraft()
}, { deep: true })

const loadAutomationStatus = async () => {
  const acc = String(props.account || '').trim()
  if (!acc) return
  try {
    const resp = await api.getAutomationSettings(acc)
    const resolvedMode = resp?.config?.adapter_mode || resp?.config?.mode
    if (resolvedMode) automationMode.value = String(resolvedMode)
    circuitOpen.value = Boolean(resp?.state?.circuitOpen)
    circuitReason.value = String(resp?.state?.circuitReason || '')
  } catch {
    // 非致命，保留上次状态
  }
}

watch(() => props.account, () => {
  void loadAutomationStatus()
}, { immediate: true })

// 接收来自「AI 帮我回」抽屉的一键填入信号
watch(() => props.insertSignal, async (sig) => {
  const incoming = String(sig?.text || '').trim()
  if (!incoming) return
  if (collapsed.value) toggleCollapsed(false)
  if (!draftText.value.trim()) {
    draftText.value = incoming
  } else {
    const sep = draftText.value.endsWith('\n') ? '' : '\n'
    draftText.value = `${draftText.value}${sep}${incoming}`
  }
  persistCurrentDraft()
  setFeedback('info', '已填入 AI 草稿，可微调后发送', { autoClearMs: 3200 })
  await nextTick()
  const el = textareaEl.value
  if (el) {
    el.focus()
    const pos = el.value.length
    el.setSelectionRange(pos, pos)
  }
})

// 高度拖拽
let resizeStartY = 0
let resizeStartH = DEFAULT_HEIGHT

const onResizeMove = (ev) => {
  const delta = resizeStartY - ev.clientY
  const next = Math.max(MIN_HEIGHT, Math.min(MAX_HEIGHT, Math.round(resizeStartH + delta)))
  panelHeight.value = next
}

const stopResize = () => {
  window.removeEventListener('mousemove', onResizeMove)
  window.removeEventListener('mouseup', stopResize)
  try {
    localStorage.setItem(LS_HEIGHT_KEY, String(panelHeight.value))
  } catch {}
}

const startResize = (ev) => {
  resizeStartY = ev.clientY
  resizeStartH = panelHeight.value
  window.addEventListener('mousemove', onResizeMove)
  window.addEventListener('mouseup', stopResize)
}

const resetHeight = () => {
  panelHeight.value = DEFAULT_HEIGHT
  try {
    localStorage.setItem(LS_HEIGHT_KEY, String(DEFAULT_HEIGHT))
  } catch {}
}

const toggleCollapsed = (nextVal) => {
  collapsed.value = typeof nextVal === 'boolean' ? nextVal : !collapsed.value
  emojiOpen.value = false
  mentionOpen.value = false
  try {
    localStorage.setItem(LS_COLLAPSED_KEY, collapsed.value ? '1' : '0')
  } catch {}
}

const toggleEnterToSend = () => {
  enterToSend.value = !enterToSend.value
  try {
    localStorage.setItem(LS_ENTER_SEND_KEY, enterToSend.value ? '1' : '0')
  } catch {}
}

const insertAtCursor = async (snippet) => {
  if (collapsed.value) toggleCollapsed(false)
  await nextTick()
  const el = textareaEl.value
  const current = draftText.value || ''
  if (!el) {
    draftText.value = current + snippet
    return
  }
  const start = typeof el.selectionStart === 'number' ? el.selectionStart : current.length
  const end = typeof el.selectionEnd === 'number' ? el.selectionEnd : current.length
  draftText.value = current.slice(0, start) + snippet + current.slice(end)
  await nextTick()
  const nextPos = start + snippet.length
  el.focus()
  el.setSelectionRange(nextPos, nextPos)
}

const closePopovers = () => {
  emojiOpen.value = false
  mentionOpen.value = false
}

const toggleEmoji = () => {
  mentionOpen.value = false
  emojiOpen.value = !emojiOpen.value
}

const insertEmoji = async (emo) => {
  emojiOpen.value = false
  await insertAtCursor(emo)
}

const loadGroupMembers = async (force = false) => {
  const uname = String(props.contact?.username || '').trim()
  const acc = String(props.account || '').trim()
  if (!uname || !isGroup.value) return
  const cacheKey = `${acc}:${uname}`
  if (!force && GROUP_MEMBERS_CACHE.has(cacheKey)) {
    groupMembers.value = GROUP_MEMBERS_CACHE.get(cacheKey)
    return
  }
  loadingMembers.value = true
  membersError.value = ''
  try {
    const resp = await api.listDirectoryGroupMembers(uname, acc, 500)
    const list = Array.isArray(resp?.members) ? resp.members : []
    groupMembers.value = list
    GROUP_MEMBERS_CACHE.set(cacheKey, list)
  } catch (e) {
    membersError.value = e?.data?.detail || e?.message || '读取群成员失败'
  } finally {
    loadingMembers.value = false
  }
}

const toggleMention = async () => {
  emojiOpen.value = false
  mentionOpen.value = !mentionOpen.value
  if (mentionOpen.value) {
    mentionQuery.value = ''
    void loadGroupMembers(false)
    await nextTick()
    mentionSearchEl.value?.focus()
  }
}

const insertMention = async (displayName) => {
  mentionOpen.value = false
  const clean = String(displayName || '').trim()
  if (!clean) return
  await insertAtCursor(`@${clean} `)
}

const addFilePaths = (rawPaths) => {
  const incoming = parseAttachmentPaths(rawPaths)
  if (!incoming.length) return 0
  const existing = new Set(files.value)
  let added = 0
  const next = files.value.slice()
  for (const p of incoming) {
    if (!existing.has(p)) {
      existing.add(p)
      next.push(p)
      added += 1
    }
  }
  if (added > 0) {
    files.value = next
    if (collapsed.value) toggleCollapsed(false)
  }
  return added
}

const removeFile = (path) => {
  files.value = files.value.filter((p) => p !== path)
}

const clearFiles = () => {
  files.value = []
}

const chooseLocalFiles = async () => {
  if (choosingFiles.value || sending.value) return
  const desktop = typeof window !== 'undefined' ? window.wechatDesktop : null
  if (!desktop?.chooseFiles) {
    setFeedback('warn', '当前非桌面端环境，可直接粘贴本地文件绝对路径（支持带双引号）', { autoClearMs: 4000 })
    return
  }
  choosingFiles.value = true
  try {
    const res = await desktop.chooseFiles({ title: '选择要发送的图片 / 视频 / 文件' })
    const picked = Array.isArray(res) ? res : Array.isArray(res?.filePaths) ? res.filePaths : []
    const added = addFilePaths(picked)
    if (added > 0) {
      setFeedback('info', `已添加 ${added} 个本地附件`, { autoClearMs: 2400 })
    }
  } catch (e) {
    setFeedback('err', e?.message || '选择本地文件失败')
  } finally {
    choosingFiles.value = false
  }
}

const onDragEnter = () => {
  if (sending.value) return
  dragDepth += 1
  dragging.value = true
}

const onDragOver = (ev) => {
  if (sending.value) return
  if (ev?.dataTransfer) ev.dataTransfer.dropEffect = 'copy'
  dragging.value = true
}

const onDragLeave = () => {
  dragDepth = Math.max(0, dragDepth - 1)
  if (dragDepth === 0) dragging.value = false
}

const onDrop = (ev) => {
  dragDepth = 0
  dragging.value = false
  if (sending.value) return
  const dropped = Array.from(ev?.dataTransfer?.files || [])
  if (!dropped.length) return
  const desktop = typeof window !== 'undefined' ? window.wechatDesktop : null
  const resolvedPaths = []
  const unresolved = []
  for (const file of dropped) {
    let p = ''
    try {
      if (desktop?.getPathForFile) p = String(desktop.getPathForFile(file) || '')
    } catch {
      p = ''
    }
    if (!p && typeof file?.path === 'string') p = file.path
    p = cleanAttachmentPath(p)
    if (p) resolvedPaths.push(p)
    else if (file?.name) unresolved.push(file.name)
  }
  const added = addFilePaths(resolvedPaths)
  if (added > 0 && !unresolved.length) {
    setFeedback('info', `已拖入 ${added} 个本地附件`, { autoClearMs: 2400 })
  } else if (unresolved.length) {
    setFeedback('warn', `无法读取部分拖拽文件绝对路径：${unresolved.join('、')}`, { autoClearMs: 4500 })
  }
}

// 检测粘贴内容是否为纯本地绝对文件路径（支持单条或多行，带不带单/双引号均可）
const looksLikeAbsoluteLocalPath = (line) => {
  const s = cleanAttachmentPath(line)
  if (!s || /^https?:\/\//i.test(s)) return false
  // Windows 盘符路径 (C:\foo\bar.ext) 或 UNC 路径 (\\server\share\file.ext)
  if (/^[A-Za-z]:[\\/]/.test(s)) {
    return /[^\\/]\.[A-Za-z0-9]{1,10}$/.test(s)
  }
  if (/^\\\\[^\\]+\\[^\\]+/.test(s)) {
    return /[^\\/]\.[A-Za-z0-9]{1,10}$/.test(s)
  }
  return false
}

const onPaste = async (ev) => {
  const dt = ev?.clipboardData
  if (!dt) return
  const desktop = typeof window !== 'undefined' ? window.wechatDesktop : null

  // 1) 若剪贴板直接带文件对象（从资源管理器 Ctrl+C 文件）
  const clipFiles = Array.from(dt.files || [])
  if (clipFiles.length) {
    const paths = []
    for (const f of clipFiles) {
      let p = ''
      try {
        if (desktop?.getPathForFile) p = String(desktop.getPathForFile(f) || '')
      } catch {
        p = ''
      }
      if (!p && typeof f?.path === 'string') p = f.path
      p = cleanAttachmentPath(p)
      if (p) paths.push(p)
    }
    if (paths.length) {
      ev.preventDefault()
      const added = addFilePaths(paths)
      if (added > 0) setFeedback('info', `已粘贴 ${added} 个本地附件`, { autoClearMs: 2400 })
      return
    }
  }

  // 2) 若剪贴板包含无本地磁盘路径的截图位图（image/*），通过 Electron 写入临时 PNG 并加入附件列表
  const hasClipboardImage =
    clipFiles.some((f) => String(f?.type || '').toLowerCase().startsWith('image/')) ||
    Array.from(dt.items || []).some(
      (it) => it?.kind === 'file' && String(it?.type || '').toLowerCase().startsWith('image/')
    )
  if (hasClipboardImage) {
    ev.preventDefault()
    if (!desktop?.saveClipboardImageToTemp) {
      setFeedback('warn', '当前非桌面端环境，暂不支持直接粘贴剪贴板截图，请先保存为图片后拖拽或选择', { autoClearMs: 4000 })
      return
    }
    try {
      const res = await desktop.saveClipboardImageToTemp()
      if (res?.ok && res?.path) {
        const added = addFilePaths([res.path])
        if (added > 0) setFeedback('info', '已将剪贴板截图添加为图片附件', { autoClearMs: 2600 })
      } else {
        setFeedback('warn', '未能读取剪贴板图片，请重试截图或选择本地图片文件', { autoClearMs: 3500 })
      }
    } catch (err) {
      setFeedback('err', err?.message || '保存剪贴板截图失败', { autoClearMs: 4000 })
    }
    return
  }

  // 3) 若剪贴板为带/不带双引号的本地文件绝对路径文本（如资源管理器“复制文件地址”）
  const rawText = String(dt.getData('text/plain') || '')
  const lines = rawText.split(/\r?\n/).map((x) => x.trim()).filter(Boolean)
  if (lines.length && lines.every(looksLikeAbsoluteLocalPath)) {
    ev.preventDefault()
    const added = addFilePaths(lines)
    if (added > 0) {
      setFeedback('info', `已自动识别 ${added} 个本地文件路径为附件`, { autoClearMs: 2600 })
    }
  }
}

const onKeydown = (ev) => {
  if (ev.isComposing || ev.keyCode === 229) return
  if (ev.key !== 'Enter') return
  if (enterToSend.value) {
    // 微信原生模式：Enter 发送，Shift+Enter / Ctrl+Enter 换行
    if (!ev.shiftKey && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
      ev.preventDefault()
      if (canSend.value) void handleSend()
    }
  } else {
    // 默认防误发模式：Ctrl+Enter / Cmd+Enter 发送，Enter 换行
    if (ev.ctrlKey || ev.metaKey) {
      ev.preventDefault()
      if (canSend.value) void handleSend()
    }
  }
}

const formatSendFailure = (resp, expectTitle) => {
  const ar = resp?.adapterResult || resp?.item?.adapterResult || {}
  const gov = resp?.governor || {}
  const reason = String(ar.reason || gov.code || resp?.status || resp?.error || '')
  const baseMsg = String(resp?.message || gov.message || resp?.error || resp?.status || '发送未完成')

  if (reason.includes('title_mismatch_aborted')) {
    const raw = String(ar.ocrRaw || '').trim() || '（未识别到标题）'
    const exp = String(ar.expectTitle || expectTitle || '').trim() || '（未设置）'
    return {
      tone: 'err',
      text: `防发错拦截（标题不匹配）· 实读: ${raw} / 期望: ${exp}`,
      showReset: false,
    }
  }
  if (reason.includes('circuit_open') || gov.code === 'circuit_open') {
    circuitOpen.value = true
    return {
      tone: 'err',
      text: `账号已触发熔断保护，本次已拦截（${baseMsg}）`,
      showReset: true,
    }
  }
  if (resp?.status === 'outcome_unknown') {
    return {
      tone: 'warn',
      text: `${baseMsg}（结果未知，为防重复绝不自动重发，请先在微信核对）`,
      showReset: false,
    }
  }
  return {
    tone: 'err',
    text: baseMsg,
    showReset: false,
  }
}

const handleSend = async () => {
  const c = props.contact
  if (!c || sending.value) return
  const text = String(draftText.value || '').trim()
  const attached = files.value.slice()
  if (!text && !attached.length) return

  const sentKey = contactKey.value
  const targetUsername = String(c.username || c.id || '').trim()
  const expectTitle = String(c.name || c.displayName || targetUsername).trim()
  const messageType = attached.length ? inferAttachmentMessageType(attached, text) : 'text'

  sending.value = true
  setFeedback('info', '正在经统一动作网关校验并发送到微信…')
  try {
    const resp = await api.sendViaAutomation({
      account: String(props.account || '').trim(),
      target_username: targetUsername,
      search_key: expectTitle,
      expect_title: expectTitle,
      text,
      files: attached,
      message_type: messageType,
      manual: true,
      bypass_quiet: true,
    })

    if (resp?.ok) {
      if (sentKey) DRAFT_STORE.delete(sentKey)
      if (contactKey.value === sentKey) {
        draftText.value = ''
        files.value = []
        const okMsg = resp?.message || (automationMode.value === 'clipboard_only' ? '已复制到剪贴板，请切回微信粘贴发送' : '已发送并回读确认')
        setFeedback('ok', okMsg, { autoClearMs: 4500 })
      }
      emit('sent', resp)
      void loadAutomationStatus()
    } else {
      // 发送被拦截或失败时保留文字与附件不清空
      if (contactKey.value === sentKey) {
        const fail = formatSendFailure(resp, expectTitle)
        setFeedback(fail.tone, fail.text, { showReset: fail.showReset })
      }
      void loadAutomationStatus()
    }
  } catch (e) {
    if (contactKey.value === sentKey) {
      const detail = e?.data?.detail || e?.message || '真实发送请求异常'
      const isCircuit = String(detail).includes('circuit_open') || String(detail).includes('熔断')
      setFeedback('err', detail, { showReset: isCircuit })
    }
    void loadAutomationStatus()
  } finally {
    sending.value = false
  }
}

const openAutomationReset = () => {
  void navigateTo({ path: '/automation', query: { tab: 'inbox' } })
}

const openAutomationSettings = () => {
  void navigateTo({ path: '/automation', query: { tab: 'settings' } })
}

const onDocumentClick = (ev) => {
  if (emojiOpen.value && emojiAnchorEl.value && !emojiAnchorEl.value.contains(ev.target)) {
    emojiOpen.value = false
  }
  if (mentionOpen.value && mentionAnchorEl.value && !mentionAnchorEl.value.contains(ev.target)) {
    mentionOpen.value = false
  }
}

const onGlobalKeydown = (ev) => {
  if (ev.key === 'Escape') {
    emojiOpen.value = false
    mentionOpen.value = false
  }
}

onMounted(() => {
  try {
    const savedH = Number(localStorage.getItem(LS_HEIGHT_KEY))
    if (Number.isFinite(savedH) && savedH >= MIN_HEIGHT && savedH <= MAX_HEIGHT) {
      panelHeight.value = savedH
    }
    collapsed.value = localStorage.getItem(LS_COLLAPSED_KEY) === '1'
    enterToSend.value = localStorage.getItem(LS_ENTER_SEND_KEY) === '1'
  } catch {}
  document.addEventListener('click', onDocumentClick)
  document.addEventListener('keydown', onGlobalKeydown)
})

onUnmounted(() => {
  if (feedbackTimer) clearTimeout(feedbackTimer)
  window.removeEventListener('mousemove', onResizeMove)
  window.removeEventListener('mouseup', stopResize)
  document.removeEventListener('click', onDocumentClick)
  document.removeEventListener('keydown', onGlobalKeydown)
})
</script>

<style scoped>
.composer-tool-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 8px;
  border-radius: 6px;
  font-size: 11.5px;
  color: var(--chat-header-icon, var(--app-text-secondary, #5f5f5f));
  background: transparent;
  transition: background-color 0.15s ease, color 0.15s ease;
}

.composer-tool-btn:hover:not(:disabled) {
  background: var(--app-list-hover, rgba(128, 128, 128, 0.12));
  color: var(--chat-header-icon-hover, var(--app-text-primary, #191919));
}

.composer-tool-btn.is-active {
  background: color-mix(in srgb, var(--app-accent, #07c160) 14%, transparent);
  color: var(--app-accent, #07c160);
}

.composer-tool-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.composer-textarea::-webkit-scrollbar {
  width: 6px;
}
.composer-textarea::-webkit-scrollbar-thumb {
  background: var(--scrollbar-thumb, rgba(128, 128, 128, 0.35));
  border-radius: 999px;
}
</style>
