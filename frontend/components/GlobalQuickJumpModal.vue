<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="fixed inset-0 z-[260] flex items-start justify-center bg-black/45 pt-[11vh] px-4 backdrop-blur-[1px]"
      @click.self="$emit('close')"
    >
      <div
        class="w-full max-w-[600px] overflow-hidden rounded-2xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-[#1b1e22] shadow-2xl flex flex-col max-h-[72vh]"
        role="dialog"
        aria-modal="true"
        aria-label="全局快速跳转"
      >
        <!-- Search bar -->
        <div class="flex items-center gap-2.5 border-b border-gray-100 dark:border-gray-800 px-4 py-3">
          <svg class="h-4 w-4 text-[#07C160] shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <circle cx="11" cy="11" r="8" />
            <path d="m21 21-4.3-4.3" />
          </svg>
          <input
            ref="inputRef"
            v-model="query"
            type="text"
            placeholder="输入好友 / 群聊名秒跳聊天，或输入模块名（如 防撤回、私域、自动化）…"
            class="flex-1 bg-transparent text-[14px] text-gray-900 dark:text-gray-100 outline-none placeholder:text-gray-400"
            @keydown.down.prevent="moveSelection(1)"
            @keydown.up.prevent="moveSelection(-1)"
            @keydown.enter.prevent="activateSelected"
            @keydown.esc.prevent="$emit('close')"
          />
          <kbd class="hidden sm:inline-block rounded border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800 px-1.5 py-0.5 text-[10px] font-mono text-gray-400">
            ESC
          </kbd>
        </div>

        <!-- Results -->
        <div class="flex-1 min-h-0 overflow-y-auto p-2 space-y-3 scrollbar-custom">
          <!-- Module shortcuts -->
          <div v-if="matchedModules.length">
            <div class="px-2.5 py-1 text-[10.5px] font-semibold uppercase tracking-wider text-gray-400">
              功能板块
            </div>
            <div class="space-y-0.5">
              <button
                v-for="mod in matchedModules"
                :key="mod.key"
                type="button"
                class="w-full flex items-center justify-between gap-3 rounded-lg px-3 py-2 text-left text-[13px] transition-colors"
                :class="activeFlatKey === mod.key
                  ? 'bg-[#07C160]/12 text-[#047a3c] dark:text-emerald-300 font-medium'
                  : 'text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-800/60'"
                @mouseenter="activeIndex = mod.flatIdx"
                @click="goModule(mod.path)"
              >
                <div class="flex items-center gap-2.5 min-w-0">
                  <span class="text-base leading-none">{{ mod.icon }}</span>
                  <span class="truncate">{{ mod.label }}</span>
                  <span class="text-[11px] text-gray-400 truncate">{{ mod.desc }}</span>
                </div>
                <span class="text-[11px] text-gray-400 shrink-0">回车跳转</span>
              </button>
            </div>
          </div>

          <!-- Contacts / Groups -->
          <div>
            <div class="flex items-center justify-between px-2.5 py-1">
              <span class="text-[10.5px] font-semibold uppercase tracking-wider text-gray-400">
                {{ query.trim() ? '匹配的联系人与群聊' : '常用联系人与群聊' }}
              </span>
              <span v-if="contactsLoading" class="text-[10.5px] text-gray-400">加载中…</span>
            </div>

            <div v-if="!matchedContacts.length && !contactsLoading" class="px-3 py-5 text-center text-xs text-gray-400">
              {{ selectedAccount ? '未找到匹配的联系人或群聊' : '请先在左侧选择或解密账号' }}
            </div>

            <div v-else class="space-y-0.5">
              <div
                v-for="c in matchedContacts"
                :key="c.key"
                class="flex items-center justify-between gap-2 rounded-lg px-3 py-2 transition-colors cursor-pointer"
                :class="activeFlatKey === c.key
                  ? 'bg-[#07C160]/12 text-gray-900 dark:text-white'
                  : 'text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-800/60'"
                @mouseenter="activeIndex = c.flatIdx"
                @click="openContactChat(c)"
              >
                <div class="flex items-center gap-2.5 min-w-0" :class="{ 'privacy-blur': privacyMode }">
                  <div
                    class="h-7 w-7 shrink-0 overflow-hidden bg-gray-200 dark:bg-gray-700"
                    :class="c.isGroup ? 'rounded-md' : 'rounded-full'"
                  >
                    <img v-if="c.avatar" :src="c.avatar" :alt="c.displayName" class="h-full w-full object-cover" loading="lazy" referrerpolicy="no-referrer" @error="c.avatar = ''" />
                    <div v-else class="flex h-full w-full items-center justify-center text-[11px] font-semibold text-white" :class="c.isGroup ? 'bg-emerald-600' : 'bg-slate-500'">
                      {{ c.isGroup ? '群' : (c.displayName || '?').slice(0, 1) }}
                    </div>
                  </div>
                  <div class="min-w-0">
                    <div class="flex items-center gap-1.5">
                      <span class="truncate text-[13px] font-medium">{{ c.displayName }}</span>
                      <span v-if="c.isGroup" class="shrink-0 rounded bg-emerald-50 dark:bg-emerald-950/50 px-1 py-0.2 text-[9.5px] text-emerald-700 dark:text-emerald-300">群聊</span>
                    </div>
                    <div class="truncate text-[11px] text-gray-400 font-mono">{{ c.username }}</div>
                  </div>
                </div>

                <!-- Quick action pills -->
                <div class="flex items-center gap-1 shrink-0" @click.stop>
                  <button
                    type="button"
                    class="rounded-md bg-[#07C160] px-2 py-1 text-[11px] font-medium text-white hover:bg-[#06ad56]"
                    @click="openContactChat(c)"
                  >
                    聊天
                  </button>
                  <button
                    type="button"
                    class="rounded-md border border-gray-200 dark:border-gray-700 px-2 py-1 text-[11px] text-gray-600 dark:text-gray-300 hover:border-[#07C160] hover:text-[#07C160]"
                    @click="openContactCrm(c)"
                  >
                    画像
                  </button>
                  <button
                    type="button"
                    class="rounded-md border border-gray-200 dark:border-gray-700 px-2 py-1 text-[11px] text-amber-700 dark:text-amber-300 hover:border-amber-400"
                    @click="openContactRevokes(c)"
                  >
                    撤回
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- Footer hint -->
        <div class="flex items-center justify-between border-t border-gray-100 dark:border-gray-800 bg-gray-50/70 dark:bg-gray-900/40 px-4 py-2 text-[11px] text-gray-400">
          <span>↑↓ 选择 · Enter 直达聊天 · 点击右侧按钮直达画像或撤回</span>
          <span>Ctrl+K / 聊天页 Ctrl+Shift+K</span>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useApi } from '~/composables/useApi'
import { useChatAccountsStore } from '~/stores/chatAccounts'
import { usePrivacyStore } from '~/stores/privacy'

const props = defineProps({
  open: { type: Boolean, default: false }
})
const emit = defineEmits(['close'])

const api = useApi()
const chatAccounts = useChatAccountsStore()
const { selectedAccount } = storeToRefs(chatAccounts)
const privacyStore = usePrivacyStore()
const { privacyMode } = storeToRefs(privacyStore)

const inputRef = ref(null)
const query = ref('')
const activeIndex = ref(0)
const contactsLoading = ref(false)
const contactCache = new Map() // account -> list
const contacts = ref([])

const MODULES = [
  { id: 'chat', icon: '💬', label: '聊天', desc: '全部单聊与群聊记录', path: '/chat', keywords: 'chat lt 聊天 消息 对话' },
  { id: 'antirecall', icon: '🛡️', label: '防撤回总览', desc: '查看所有人与群聊撤回原文', path: '/antirecall?tab=overview', keywords: 'revoke recall fch 防撤回 撤回' },
  { id: 'crm', icon: '🎯', label: '私域营销', desc: '客户池、画像与跟进工作台', path: '/crm', keywords: 'crm sy 私域 营销 客户 画像' },
  { id: 'automation', icon: '⚡', label: '自动化中心', desc: '待审草稿、AI 自动回复与分层群发', path: '/automation', keywords: 'auto zd 自动化 群发 旅程' },
  { id: 'contacts', icon: '👥', label: '联系人', desc: '通讯录好友与群聊管理', path: '/contacts', keywords: 'contacts lxr 联系人 通讯录 好友' },
  { id: 'sns', icon: '🌐', label: '朋友圈', desc: '朋友圈动态与筛选导出', path: '/sns', keywords: 'sns pyq 朋友圈' },
  { id: 'favorites', icon: '🔖', label: '收藏', desc: '已收藏的消息与笔记', path: '/favorites', keywords: 'fav sc 收藏' },
  { id: 'files', icon: '📁', label: '文件管理', desc: '聊天收发的本地文件', path: '/files', keywords: 'files wj 文件' },
]

const ensureContactsLoaded = async () => {
  const acc = String(selectedAccount.value || '').trim()
  if (!acc) {
    contacts.value = []
    return
  }
  if (contactCache.has(acc)) {
    contacts.value = contactCache.get(acc)
    return
  }
  contactsLoading.value = true
  try {
    const resp = await api.listChatContacts({
      account: acc,
      source: 'auto',
      include_friends: true,
      include_groups: true,
      include_officials: false,
    })
    const raw = Array.isArray(resp?.contacts) ? resp.contacts : (Array.isArray(resp?.items) ? resp.items : [])
    const normalized = raw.map((c) => ({
      username: String(c.username || '').trim(),
      displayName: String(c.displayName || c.remark || c.nickname || c.name || c.username || '').trim(),
      remark: String(c.remark || '').trim(),
      nickname: String(c.nickname || '').trim(),
      avatar: String(c.avatar || c.avatarUrl || '').trim(),
      isGroup: Boolean(c.isGroup || c.type === 'group' || c.type === 'enterprise_group' || String(c.username || '').endsWith('@chatroom')),
    })).filter((c) => c.username)
    contactCache.set(acc, normalized)
    contacts.value = normalized
  } catch {
    contacts.value = []
  } finally {
    contactsLoading.value = false
  }
}

const matchedModules = computed(() => {
  const kw = query.value.trim().toLowerCase()
  const list = kw
    ? MODULES.filter((m) => m.label.toLowerCase().includes(kw) || m.desc.toLowerCase().includes(kw) || m.keywords.toLowerCase().includes(kw))
    : MODULES.slice(0, 5)
  return list.map((m, idx) => ({ ...m, key: `mod:${m.id}`, flatIdx: idx }))
})

const matchedContacts = computed(() => {
  const kw = query.value.trim().toLowerCase()
  const baseIdx = matchedModules.value.length
  const filtered = kw
    ? contacts.value.filter((c) =>
        c.displayName.toLowerCase().includes(kw)
        || c.remark.toLowerCase().includes(kw)
        || c.nickname.toLowerCase().includes(kw)
        || c.username.toLowerCase().includes(kw)
      ).slice(0, 14)
    : contacts.value.slice(0, 8)
  return filtered.map((c, idx) => ({ ...c, key: `c:${c.username}`, flatIdx: baseIdx + idx }))
})

const flatItems = computed(() => [...matchedModules.value, ...matchedContacts.value])
const activeFlatKey = computed(() => flatItems.value[activeIndex.value]?.key || '')

const moveSelection = (delta) => {
  const len = flatItems.value.length
  if (!len) return
  activeIndex.value = (activeIndex.value + delta + len) % len
}

const goModule = async (path) => {
  emit('close')
  await navigateTo(path)
}

const openContactChat = async (c) => {
  emit('close')
  await navigateTo(`/chat/${encodeURIComponent(c.username)}`)
}

const openContactCrm = async (c) => {
  emit('close')
  await navigateTo({
    path: '/crm',
    query: { tab: 'pools', username: c.username, name: c.displayName, avatar: c.avatar || '' }
  })
}

const openContactRevokes = async (c) => {
  emit('close')
  await navigateTo({
    path: '/antirecall',
    query: { tab: 'overview', username: c.username }
  })
}

const activateSelected = () => {
  const item = flatItems.value[activeIndex.value]
  if (!item) return
  if (item.key.startsWith('mod:')) {
    void goModule(item.path)
  } else {
    void openContactChat(item)
  }
}

watch(query, () => { activeIndex.value = 0 })

watch(() => props.open, async (isOpen) => {
  if (!isOpen) return
  query.value = ''
  activeIndex.value = 0
  await nextTick()
  inputRef.value?.focus()
  await chatAccounts.ensureLoaded()
  void ensureContactsLoaded()
})
</script>
