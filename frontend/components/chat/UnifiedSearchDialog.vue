<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="unified-search-overlay"
      role="dialog"
      aria-modal="true"
      aria-label="全局跨会话搜索"
      @mousedown.self="emit('close')"
    >
      <section class="unified-search-modal">
        <!-- 顶部搜索表单 -->
        <div class="unified-search-header">
          <form class="unified-search-form" @submit.prevent="submitSearch">
            <svg class="unified-search-icon" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
            </svg>
            <input
              ref="inputRef"
              v-model="query"
              type="search"
              placeholder="全局搜索聊天记录、语音转写文字、文件或联系人… (Enter 搜索 / Esc 关闭)"
              class="unified-search-input"
              :class="{ 'privacy-blur': privacyMode }"
              @keydown.escape.prevent="emit('close')"
            />
            <button
              type="submit"
              class="unified-search-submit"
              :disabled="loading || !query.trim()"
            >
              {{ loading ? '搜索中…' : '搜索' }}
            </button>
            <button
              type="button"
              class="unified-search-close"
              title="关闭 (Esc)"
              aria-label="关闭"
              @click="emit('close')"
            >
              <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          </form>

          <!-- 分类 Tab + 类型快筛 -->
          <div class="unified-search-tabs">
            <div class="flex items-center gap-1.5">
              <button
                type="button"
                class="unified-search-tab"
                :class="{ 'is-active': category === 'messages' }"
                @click="switchCategory('messages')"
              >
                聊天记录
                <span v-if="category === 'messages' && totalConversations > 0" class="unified-search-badge">
                  {{ totalConversations }} 个会话 · {{ matchTotal }} 条
                </span>
              </button>
              <button
                type="button"
                class="unified-search-tab"
                :class="{ 'is-active': category === 'contacts' }"
                @click="switchCategory('contacts')"
              >
                联系人 / 群聊
                <span v-if="category === 'contacts' && contactsList.length > 0" class="unified-search-badge">
                  {{ contactsList.length }}
                </span>
              </button>
            </div>

            <div v-if="category === 'messages'" class="flex items-center gap-1">
              <button
                v-for="opt in renderTypeOptions"
                :key="opt.value"
                type="button"
                class="unified-type-pill"
                :class="{ 'is-active': renderTypeFilter === opt.value }"
                @click="selectRenderType(opt.value)"
              >
                {{ opt.label }}
              </button>
            </div>
          </div>
        </div>

        <!-- 主体区域 -->
        <div class="unified-search-body">
          <div v-if="error" class="unified-search-empty text-red-500">
            {{ error }}
          </div>

          <div v-else-if="!submittedKeyword" class="unified-search-empty">
            输入关键词后按 Enter 开始纯本地跨会话检索（支持文字、本地语音转写、文件名与链接）
          </div>

          <!-- 聊天记录双栏视图 -->
          <div v-else-if="category === 'messages'" class="unified-search-split">
            <!-- 左栏：命中的会话列表 -->
            <nav
              ref="convListRef"
              class="unified-search-groups"
              @scroll.passive="onConvListScroll"
            >
              <div v-if="!loading && conversations.length === 0" class="unified-search-empty-sm">
                未找到匹配的聊天记录
              </div>
              <button
                v-for="conv in conversations"
                :key="conv.username"
                type="button"
                class="unified-conv-item"
                :class="{ 'is-active': activeConversation === conv.username }"
                @click="selectConversation(conv.username)"
              >
                <div class="unified-conv-avatar" :class="{ 'privacy-blur': privacyMode }">
                  <img v-if="conv.avatar" :src="conv.avatar" alt="" class="w-full h-full object-cover" />
                  <span v-else>{{ (conv.displayName || conv.username || '?').slice(0, 1) }}</span>
                </div>
                <div class="min-w-0 flex-1 text-left">
                  <div class="flex items-center justify-between gap-1.5">
                    <span class="unified-conv-name truncate" :class="{ 'privacy-blur': privacyMode }">
                      {{ conv.displayName || conv.username }}
                    </span>
                    <span class="unified-conv-count">{{ conv.matchCount }} 条</span>
                  </div>
                  <div class="unified-conv-snippet truncate" :class="{ 'privacy-blur': privacyMode }">
                    <template v-for="(seg, idx) in highlightSegments(conv.hit?.snippet || conv.hit?.content || '')" :key="idx">
                      <mark v-if="seg.mark" class="unified-search-mark">{{ seg.text }}</mark>
                      <template v-else>{{ seg.text }}</template>
                    </template>
                  </div>
                </div>
              </button>
              <div v-if="loading" class="unified-search-loading">加载中…</div>
            </nav>

            <!-- 右栏：当前选中会话的命中消息 -->
            <section
              ref="hitsListRef"
              class="unified-search-matches"
              @scroll.passive="onHitsListScroll"
            >
              <div v-if="!activeConversation" class="unified-search-empty-sm">
                请选择左侧会话查看命中消息
              </div>
              <div v-else-if="hitsError" class="unified-search-empty-sm text-red-500">
                {{ hitsError }}
              </div>
              <template v-else>
                <button
                  v-for="hit in hits"
                  :key="hit.id"
                  type="button"
                  class="unified-hit-card"
                  @click="openHit(hit)"
                >
                  <div class="flex items-center justify-between gap-2 mb-1">
                    <div class="flex items-center gap-1.5 min-w-0">
                      <span class="unified-hit-sender truncate" :class="{ 'privacy-blur': privacyMode }">
                        {{ hit.senderDisplayName || hit.senderUsername || (hit.isSent ? '我' : '对方') }}
                      </span>
                      <span v-if="hit.renderType && hit.renderType !== 'text'" class="unified-hit-tag">
                        {{ renderTypeLabel(hit.renderType) }}
                      </span>
                    </div>
                    <span class="unified-hit-time shrink-0">{{ formatTime(hit.createTime) }}</span>
                  </div>
                  <div class="unified-hit-text" :class="{ 'privacy-blur': privacyMode }">
                    <template v-for="(seg, idx) in highlightSegments(hit.snippet || hit.content || '')" :key="idx">
                      <mark v-if="seg.mark" class="unified-search-mark">{{ seg.text }}</mark>
                      <template v-else>{{ seg.text }}</template>
                    </template>
                  </div>
                </button>
                <div v-if="hitsLoading" class="unified-search-loading">正在加载命中消息…</div>
                <div v-else-if="hits.length === 0" class="unified-search-empty-sm">该会话暂无可展示命中</div>
              </template>
            </section>
          </div>

          <!-- 联系人 / 群聊列表 -->
          <div
            v-else
            ref="contactsListRef"
            class="unified-search-contacts"
            @scroll.passive="onContactsListScroll"
          >
            <div v-if="!loading && contactsList.length === 0" class="unified-search-empty-sm">
              未找到匹配的联系人或群聊
            </div>
            <button
              v-for="item in contactsList"
              :key="item.username"
              type="button"
              class="unified-contact-row"
              @click="openContact(item)"
            >
              <div class="unified-conv-avatar" :class="{ 'privacy-blur': privacyMode }">
                <img v-if="item.avatar" :src="item.avatar" alt="" class="w-full h-full object-cover" />
                <span v-else>{{ (item.displayName || item.nickname || item.username || '?').slice(0, 1) }}</span>
              </div>
              <div class="min-w-0 flex-1 text-left">
                <div class="unified-conv-name truncate" :class="{ 'privacy-blur': privacyMode }">
                  <template v-for="(seg, idx) in highlightSegments(item.displayName || item.remark || item.nickname || item.username)" :key="idx">
                    <mark v-if="seg.mark" class="unified-search-mark">{{ seg.text }}</mark>
                    <template v-else>{{ seg.text }}</template>
                  </template>
                </div>
                <div class="text-xs text-[var(--app-text-muted)] truncate" :class="{ 'privacy-blur': privacyMode }">
                  {{ item.username }}
                </div>
              </div>
              <span class="text-xs text-[var(--app-accent)] shrink-0">进入聊天 →</span>
            </button>
            <div v-if="loading" class="unified-search-loading">加载中…</div>
          </div>
        </div>
      </section>
    </div>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useApi } from '~/composables/useApi'

const props = defineProps({
  open: { type: Boolean, default: false },
  state: { type: Object, required: true },
  initialCategory: { type: String, default: 'messages' },
  initialKeyword: { type: String, default: '' },
})

const emit = defineEmits(['close'])

const api = useApi()
const inputRef = ref(null)
const convListRef = ref(null)
const hitsListRef = ref(null)
const contactsListRef = ref(null)

const query = ref('')
const submittedKeyword = ref('')
const category = ref('messages')
const renderTypeFilter = ref('')

const loading = ref(false)
const error = ref('')
const hasMore = ref(false)
const offset = ref(0)

const conversations = ref([])
const matchTotal = ref(0)
const totalConversations = ref(0)
const activeConversation = ref('')

const hits = ref([])
const hitsLoading = ref(false)
const hitsError = ref('')
const hitsHasMore = ref(false)

const contactsList = ref([])

let mainGen = 0
let hitsGen = 0

const renderTypeOptions = [
  { value: '', label: '全部' },
  { value: 'text', label: '纯文本' },
  { value: 'voice', label: '语音转文字' },
  { value: 'file', label: '文件' },
  { value: 'link', label: '链接' },
]

const renderTypeLabel = (rt) => {
  const map = {
    voice: '语音转文字',
    file: '文件',
    link: '链接',
    quote: '引用',
    image: '图片',
    video: '视频',
    transfer: '转账',
    redPacket: '红包',
  }
  return map[rt] || rt
}

const account = computed(() => String(props.state?.selectedAccount?.value ?? props.state?.selectedAccount ?? '').trim())
const privacyMode = computed(() => Boolean(props.state?.privacyMode?.value ?? props.state?.privacyMode ?? false))

const escapeRegExp = (str) => String(str).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

const highlightSegments = (text) => {
  const raw = String(text || '')
  const tokens = [...new Set(String(submittedKeyword.value || '').split(/\s+/).filter(Boolean))]
    .sort((a, b) => b.length - a.length)
  if (!tokens.length || !raw) return [{ text: raw, mark: false }]
  const re = new RegExp(`(${tokens.map(escapeRegExp).join('|')})`, 'gi')
  return raw.split(re).filter(Boolean).map((part) => ({
    text: part,
    mark: tokens.some((t) => t.toLowerCase() === part.toLowerCase()),
  }))
}

const formatTime = (ts) => {
  const fn = props.state?.formatMessageFullTime
  if (typeof fn === 'function') return fn(ts)
  const n = Number(ts || 0)
  if (!n) return ''
  const d = new Date(n * 1000)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

const resetHits = () => {
  hitsGen += 1
  hits.value = []
  hitsError.value = ''
  hitsHasMore.value = true
  hitsLoading.value = false
}

const resetMain = () => {
  mainGen += 1
  error.value = ''
  loading.value = false
  hasMore.value = true
  offset.value = 0
  conversations.value = []
  matchTotal.value = 0
  totalConversations.value = 0
  activeConversation.value = ''
  contactsList.value = []
  resetHits()
}

const loadHits = async () => {
  const uname = activeConversation.value
  if (hitsLoading.value || !hitsHasMore.value || !uname || !submittedKeyword.value) return
  const gen = hitsGen
  const acc = account.value
  hitsLoading.value = true
  hitsError.value = ''
  try {
    const resp = await api.searchChatMessages({
      account: acc,
      q: submittedKeyword.value,
      username: uname,
      render_types: renderTypeFilter.value || undefined,
      retrieval_mode: 'keyword',
      limit: 30,
      offset: hits.value.length,
    })
    if (gen !== hitsGen || acc !== account.value) return
    if (resp?.status === 'index_building' || resp?.status === 'index_error') {
      hitsError.value = resp?.message || '搜索索引暂不可用'
      hitsHasMore.value = false
      return
    }
    const pageHits = Array.isArray(resp?.hits) ? resp.hits : []
    hits.value.push(...pageHits)
    hitsHasMore.value = resp?.hasMore === true
  } catch (e) {
    if (gen === hitsGen) hitsError.value = e?.message || '加载命中消息失败'
  } finally {
    if (gen === hitsGen) hitsLoading.value = false
  }
}

const selectConversation = (uname) => {
  if (!uname) return
  activeConversation.value = uname
  resetHits()
  loadHits()
}

const fetchMainPage = async () => {
  if (loading.value || !hasMore.value || !submittedKeyword.value) return
  if (!account.value) {
    error.value = '请先选择聊天账号'
    return
  }
  const gen = mainGen
  const cat = category.value
  const acc = account.value
  loading.value = true
  error.value = ''
  try {
    if (cat === 'messages') {
      const resp = await api.searchChatConversations({
        account: acc,
        q: submittedKeyword.value,
        render_types: renderTypeFilter.value || undefined,
        limit: 30,
        offset: offset.value,
      })
      if (gen !== mainGen || cat !== category.value || acc !== account.value) return
      if (resp?.status === 'index_building' || resp?.status === 'index_error') {
        error.value = resp?.message || '搜索索引正在构建中，请稍候重试'
        hasMore.value = false
        return
      }
      const rows = Array.isArray(resp?.conversations) ? resp.conversations : []
      conversations.value.push(...rows)
      matchTotal.value = Number(resp?.matchTotal || 0)
      totalConversations.value = Number(resp?.totalConversations || conversations.value.length)
      hasMore.value = resp?.hasMore === true
      offset.value = conversations.value.length
      if (!activeConversation.value && conversations.value.length > 0) {
        selectConversation(conversations.value[0].username)
      }
    } else {
      const resp = await api.listChatContacts({
        account: acc,
        keyword: submittedKeyword.value,
        source: 'auto',
        include_officials: false,
        limit: 30,
        offset: offset.value,
      })
      if (gen !== mainGen || cat !== category.value || acc !== account.value) return
      const rows = Array.isArray(resp?.contacts) ? resp.contacts : []
      contactsList.value.push(...rows)
      hasMore.value = resp?.hasMore === true
      offset.value = Number(resp?.nextOffset ?? offset.value + rows.length)
    }
  } catch (e) {
    if (gen === mainGen) error.value = e?.message || '搜索失败'
  } finally {
    if (gen === mainGen) loading.value = false
  }
}

const submitSearch = () => {
  const kw = query.value.trim()
  if (!kw) return
  submittedKeyword.value = kw
  resetMain()
  fetchMainPage()
}

const switchCategory = (cat) => {
  if (category.value === cat) return
  category.value = cat
  if (submittedKeyword.value) {
    resetMain()
    fetchMainPage()
  }
}

const selectRenderType = (rt) => {
  if (renderTypeFilter.value === rt) return
  renderTypeFilter.value = rt
  if (submittedKeyword.value && category.value === 'messages') {
    resetMain()
    fetchMainPage()
  }
}

const onConvListScroll = () => {
  const el = convListRef.value
  if (!el) return
  if (el.scrollHeight - el.scrollTop - el.clientHeight < 80) fetchMainPage()
}

const onHitsListScroll = () => {
  const el = hitsListRef.value
  if (!el) return
  if (el.scrollHeight - el.scrollTop - el.clientHeight < 80) loadHits()
}

const onContactsListScroll = () => {
  const el = contactsListRef.value
  if (!el) return
  if (el.scrollHeight - el.scrollTop - el.clientHeight < 80) fetchMainPage()
}

const openHit = async (hit) => {
  if (!hit) return
  emit('close')
  if (typeof props.state?.locateSearchHit === 'function') {
    await props.state.locateSearchHit(hit)
  }
}

const openContact = (item) => {
  if (!item?.username) return
  emit('close')
  const existing = (props.state?.contacts?.value || props.state?.contacts || []).find(
    (c) => c?.username === item.username
  )
  if (typeof props.state?.selectContact === 'function') {
    props.state.selectContact(existing || item)
  }
}

const onGlobalKeydown = (e) => {
  if (!props.open) return
  if (e.key === 'Escape') {
    e.preventDefault()
    emit('close')
  }
}

watch(
  () => props.open,
  async (val) => {
    if (val) {
      category.value = props.initialCategory || 'messages'
      if (props.initialKeyword) {
        query.value = props.initialKeyword
        submitSearch()
      }
      await nextTick()
      inputRef.value?.focus?.()
    } else {
      mainGen += 1
      hitsGen += 1
    }
  }
)

onMounted(() => {
  if (process.client) window.addEventListener('keydown', onGlobalKeydown)
})

onUnmounted(() => {
  if (process.client) window.removeEventListener('keydown', onGlobalKeydown)
})
</script>

<style scoped>
.unified-search-overlay {
  position: fixed;
  inset: 0;
  z-index: 2000;
  background: rgba(0, 0, 0, 0.42);
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding-top: 8vh;
}

.unified-search-modal {
  width: min(760px, 92vw);
  height: min(560px, 78vh);
  background: var(--app-surface, #ffffff);
  color: var(--app-text-primary, #111111);
  border: 1px solid var(--app-border, #e5e7eb);
  border-radius: 12px;
  box-shadow: 0 20px 60px rgba(0, 0, 0, 0.22);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.unified-search-header {
  padding: 12px 14px 10px;
  border-bottom: 1px solid var(--app-border, #e5e7eb);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.unified-search-form {
  display: flex;
  align-items: center;
  gap: 8px;
}

.unified-search-icon {
  width: 18px;
  height: 18px;
  color: var(--app-text-muted, #888);
  flex-shrink: 0;
}

.unified-search-input {
  flex: 1;
  min-width: 0;
  height: 34px;
  padding: 0 8px;
  font-size: 13.5px;
  background: var(--app-surface-subtle, #f5f5f5);
  color: var(--app-text-primary, #111);
  border: 1px solid var(--app-border, #e5e7eb);
  border-radius: 7px;
  outline: none;
}

.unified-search-input:focus {
  border-color: var(--app-accent, #07c160);
}

.unified-search-submit {
  height: 34px;
  padding: 0 14px;
  border-radius: 7px;
  background: var(--app-accent, #07c160);
  color: #fff;
  font-size: 13px;
  font-weight: 500;
  border: 0;
  cursor: pointer;
}

.unified-search-submit:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.unified-search-close {
  width: 30px;
  height: 30px;
  border-radius: 6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--app-text-secondary, #666);
  background: transparent;
  border: 0;
  cursor: pointer;
}

.unified-search-close:hover {
  background: rgba(128, 128, 128, 0.14);
}

.unified-search-tabs {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.unified-search-tab {
  font-size: 12.5px;
  padding: 4px 10px;
  border-radius: 6px;
  border: 0;
  background: transparent;
  color: var(--app-text-secondary, #666);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.unified-search-tab.is-active {
  background: rgba(7, 193, 96, 0.12);
  color: var(--app-accent, #07c160);
  font-weight: 600;
}

.unified-search-badge {
  font-size: 11px;
  opacity: 0.85;
}

.unified-type-pill {
  font-size: 11.5px;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--app-border, #e5e7eb);
  background: transparent;
  color: var(--app-text-secondary, #666);
  cursor: pointer;
}

.unified-type-pill.is-active {
  border-color: var(--app-accent, #07c160);
  color: var(--app-accent, #07c160);
  background: rgba(7, 193, 96, 0.08);
}

.unified-search-body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.unified-search-empty {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  font-size: 13px;
  color: var(--app-text-muted, #888);
  text-align: center;
}

.unified-search-empty-sm {
  padding: 28px 14px;
  font-size: 12.5px;
  color: var(--app-text-muted, #888);
  text-align: center;
}

.unified-search-loading {
  padding: 12px;
  font-size: 12px;
  text-align: center;
  color: var(--app-text-muted, #888);
}

.unified-search-split {
  flex: 1;
  min-height: 0;
  display: flex;
}

.unified-search-groups {
  width: 260px;
  flex-shrink: 0;
  border-right: 1px solid var(--app-border, #e5e7eb);
  overflow-y: auto;
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.unified-conv-item {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 8px;
  border-radius: 8px;
  border: 0;
  background: transparent;
  color: inherit;
  cursor: pointer;
}

.unified-conv-item:hover {
  background: var(--app-hover, rgba(128, 128, 128, 0.08));
}

.unified-conv-item.is-active {
  background: rgba(7, 193, 96, 0.12);
}

.unified-conv-avatar {
  width: 34px;
  height: 34px;
  border-radius: 50%;
  overflow: hidden;
  background: var(--app-surface-subtle, #e5e7eb);
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  font-weight: 600;
}

.unified-conv-name {
  font-size: 13px;
  font-weight: 500;
}

.unified-conv-count {
  font-size: 11px;
  color: var(--app-accent, #07c160);
  flex-shrink: 0;
}

.unified-conv-snippet {
  font-size: 11.5px;
  color: var(--app-text-muted, #888);
  margin-top: 2px;
}

.unified-search-matches {
  flex: 1;
  min-width: 0;
  overflow-y: auto;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.unified-hit-card {
  width: 100%;
  text-align: left;
  padding: 9px 11px;
  border-radius: 8px;
  border: 1px solid var(--app-border, #e5e7eb);
  background: var(--app-surface, #fff);
  color: inherit;
  cursor: pointer;
  transition: border-color 120ms ease, background-color 120ms ease;
}

.unified-hit-card:hover {
  border-color: var(--app-accent, #07c160);
  background: var(--app-hover, rgba(7, 193, 96, 0.04));
}

.unified-hit-sender {
  font-size: 12px;
  font-weight: 600;
  color: var(--app-text-primary, #111);
}

.unified-hit-tag {
  font-size: 10.5px;
  padding: 1px 6px;
  border-radius: 4px;
  background: rgba(7, 193, 96, 0.12);
  color: var(--app-accent, #07c160);
}

.unified-hit-time {
  font-size: 11px;
  color: var(--app-text-muted, #888);
}

.unified-hit-text {
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--app-text-secondary, #444);
  word-break: break-word;
}

.unified-search-mark {
  background: rgba(250, 204, 21, 0.38);
  color: inherit;
  padding: 0 2px;
  border-radius: 3px;
}

.unified-search-contacts {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.unified-contact-row {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-radius: 8px;
  border: 0;
  background: transparent;
  color: inherit;
  cursor: pointer;
}

.unified-contact-row:hover {
  background: var(--app-hover, rgba(128, 128, 128, 0.08));
}
</style>
