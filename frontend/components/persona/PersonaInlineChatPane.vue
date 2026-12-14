<template>
  <section class="h-full flex flex-col min-h-0 min-w-0 bg-[var(--app-surface,#fff)]">
    <!-- 顶部工具栏 -->
    <header class="px-3.5 py-2.5 border-b border-[var(--app-border,#e5e7eb)] flex items-center justify-between gap-2 shrink-0">
      <div class="min-w-0 flex items-center gap-2">
        <span class="text-xs font-semibold truncate" :class="{ 'privacy-blur': privacyMode }">
          与 {{ displayName || username }} 的聊天
        </span>
        <span class="text-[10px] px-1.5 py-0.5 rounded bg-[var(--app-surface-subtle,#f3f4f6)] text-[var(--app-text-muted,#888)] shrink-0">
          {{ filteredMessages.length }} 条
        </span>
      </div>
      <div class="flex items-center gap-1.5 shrink-0">
        <button
          type="button"
          class="px-2 py-1 rounded border border-[var(--app-border,#e5e7eb)] text-[11px] hover:border-[var(--app-accent,#07c160)] disabled:opacity-50"
          :disabled="loading"
          title="刷新聊天记录"
          @click="loadMessages(false)"
        >
          {{ loading ? '刷新中…' : '刷新' }}
        </button>
        <button
          type="button"
          class="px-2 py-1 rounded border border-[var(--app-border,#e5e7eb)] text-[11px] hover:border-[var(--app-accent,#07c160)]"
          title="在完整聊天页中打开"
          @click="$emit('open-full-chat', username)"
        >
          全屏聊天
        </button>
      </div>
    </header>

    <!-- 快捷搜索条 -->
    <div class="px-3 py-2 border-b border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] shrink-0">
      <input
        v-model="keyword"
        type="search"
        placeholder="筛选当前对话中的关键词…"
        class="w-full h-7 px-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] outline-none focus:border-[var(--app-accent,#07c160)]"
      />
    </div>

    <!-- 消息列表 -->
    <div ref="scrollRef" class="flex-1 overflow-y-auto px-3.5 py-3 flex flex-col gap-2.5 bg-[var(--app-bg,#f5f5f5)]">
      <div v-if="hasMore && !keyword" class="text-center">
        <button
          type="button"
          class="text-[11px] px-3 py-1 rounded-full border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] text-[var(--app-text-secondary,#555)] hover:border-[var(--app-accent,#07c160)] disabled:opacity-50"
          :disabled="loadingMore"
          @click="loadOlder"
        >
          {{ loadingMore ? '正在加载更早消息…' : '加载更早消息' }}
        </button>
      </div>

      <div v-if="loading && !messages.length" class="text-xs text-[var(--app-text-muted,#888)] text-center py-8">
        正在读取聊天记录…
      </div>
      <div v-else-if="errorMsg" class="text-xs text-rose-600 text-center py-6 px-3">
        {{ errorMsg }}
      </div>
      <div v-else-if="!filteredMessages.length" class="text-xs text-[var(--app-text-muted,#888)] text-center py-8">
        {{ keyword ? '未找到匹配的消息' : '暂无聊天记录' }}
      </div>

      <div
        v-for="msg in filteredMessages"
        :key="msg.id"
        class="flex flex-col gap-0.5"
        :class="msg.isSent ? 'items-end' : 'items-start'"
      >
        <div class="text-[10px] text-[var(--app-text-muted,#888)] px-1" :class="{ 'privacy-blur': privacyMode }">
          <span>{{ msg.isSent ? '我' : (msg.senderDisplayName || displayName || '对方') }}</span>
          <span v-if="msg.createTime" class="ml-1.5">{{ formatTime(msg.createTime) }}</span>
        </div>
        <div
          class="max-w-[88%] rounded-xl px-3 py-2 text-xs leading-5 break-words whitespace-pre-wrap shadow-sm"
          :class="[
            msg.isSent
              ? 'bg-[#95ec69] text-[#111]'
              : 'bg-[var(--app-surface,#fff)] text-[var(--app-text-primary,#111)] border border-[var(--app-border,#e5e7eb)]',
            { 'privacy-blur': privacyMode }
          ]"
        >
          <template v-if="msg.renderType === 'voice'">
            <div class="flex items-center gap-1.5 text-[11px] font-medium opacity-80">
              <span>🎤 语音消息</span>
              <span v-if="msg.voiceDuration">{{ Math.max(1, Math.round(Number(msg.voiceDuration) / 1000)) }}″</span>
            </div>
            <div v-if="msg.voiceTranscript" class="mt-1 pt-1 border-t border-black/10 text-xs">
              {{ msg.voiceTranscript }}
            </div>
            <div v-else class="mt-0.5 text-[11px] opacity-65">（未转文字）</div>
          </template>
          <template v-else-if="msg.renderType === 'image'">
            <span class="opacity-80">[图片]</span>
            <span v-if="msg.content && msg.content !== '[图片]'" class="ml-1">{{ msg.content }}</span>
          </template>
          <template v-else>
            {{ messageText(msg) }}
          </template>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useApi } from '~/composables/useApi'

const props = defineProps({
  account: { type: String, default: '' },
  username: { type: String, default: '' },
  displayName: { type: String, default: '' },
  privacyMode: { type: Boolean, default: false },
})

defineEmits(['open-full-chat'])

const api = useApi()
const messages = ref([])
const loading = ref(false)
const loadingMore = ref(false)
const hasMore = ref(false)
const offset = ref(0)
const errorMsg = ref('')
const keyword = ref('')
const scrollRef = ref(null)

const PAGE_SIZE = 60

const messageText = (m) => {
  const parts = [m?.content, m?.title, m?.quoteContent].map((x) => String(x || '').trim()).filter(Boolean)
  if (parts.length) return parts.join('\n')
  return `[${m?.renderType || '消息'}]`
}

const filteredMessages = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  if (!kw) return messages.value
  return messages.value.filter((m) => {
    const hay = `${messageText(m)} ${m?.voiceTranscript || ''}`.toLowerCase()
    return hay.includes(kw)
  })
})

const formatTime = (sec) => {
  const n = Number(sec || 0)
  if (!n) return ''
  const d = new Date(n * 1000)
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  const hh = String(d.getHours()).padStart(2, '0')
  const mi = String(d.getMinutes()).padStart(2, '0')
  return `${mm}-${dd} ${hh}:${mi}`
}

const scrollToBottom = async () => {
  await nextTick()
  const el = scrollRef.value
  if (el) el.scrollTop = el.scrollHeight
}

const loadMessages = async (appendOlder = false) => {
  const acc = String(props.account || '').trim()
  const uname = String(props.username || '').trim()
  if (!acc || !uname) {
    messages.value = []
    hasMore.value = false
    return
  }
  if (appendOlder) {
    loadingMore.value = true
  } else {
    loading.value = true
    offset.value = 0
  }
  errorMsg.value = ''
  try {
    const resp = await api.getChatMessages({
      account: acc,
      username: uname,
      limit: PAGE_SIZE,
      offset: appendOlder ? offset.value : 0,
    })
    const batch = Array.isArray(resp?.messages) ? resp.messages : []
    hasMore.value = !!resp?.hasMore
    if (appendOlder) {
      const seen = new Set(messages.value.map((x) => x.id))
      const older = batch.filter((x) => !seen.has(x.id))
      messages.value = [...older, ...messages.value]
      offset.value += batch.length
    } else {
      messages.value = batch
      offset.value = batch.length
      await scrollToBottom()
    }
  } catch (e) {
    errorMsg.value = e?.message || '读取聊天记录失败'
  } finally {
    loading.value = false
    loadingMore.value = false
  }
}

const loadOlder = () => {
  if (loadingMore.value || !hasMore.value) return
  void loadMessages(true)
}

watch(
  () => [props.account, props.username],
  () => {
    keyword.value = ''
    void loadMessages(false)
  },
  { immediate: true }
)
</script>
