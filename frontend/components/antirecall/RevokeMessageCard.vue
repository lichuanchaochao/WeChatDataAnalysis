<template>
  <article
    class="rounded-xl border transition-colors"
    :class="[
      compact
        ? 'border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#ffffff)] p-3 hover:border-amber-300 dark:hover:border-amber-700/70'
        : 'border-gray-200 dark:border-gray-800 bg-white dark:bg-[#1b1e22] p-4 shadow-xs hover:border-amber-300 dark:hover:border-amber-700/70'
    ]"
  >
    <!-- Header row: session + sender + status + time -->
    <div class="flex items-start justify-between gap-2.5">
      <div class="flex items-center gap-2.5 min-w-0">
        <!-- Avatar -->
        <div
          class="shrink-0 overflow-hidden bg-gray-200 dark:bg-gray-700"
          :class="[
            compact ? 'h-7 w-7' : 'h-9 w-9',
            (!compact && item.isChatroom) ? 'rounded-lg' : 'rounded-md',
            { 'privacy-blur': privacyMode }
          ]"
        >
          <img
            v-if="primaryAvatar && !avatarBroken"
            :src="primaryAvatar"
            :alt="primaryName"
            class="h-full w-full object-cover"
            loading="lazy"
            referrerpolicy="no-referrer"
            @error="avatarBroken = true"
          />
          <div
            v-else
            class="flex h-full w-full items-center justify-center text-[11px] font-semibold text-white"
            :class="(!compact && item.isChatroom) ? 'bg-emerald-600' : 'bg-slate-500'"
          >
            {{ (!compact && item.isChatroom) ? '群' : (primaryName ? primaryName.slice(0, 1) : '撤') }}
          </div>
        </div>

        <div class="min-w-0">
          <!-- Global view: show Session + Sender -->
          <div v-if="!compact" class="flex items-center gap-1.5 flex-wrap" :class="{ 'privacy-blur': privacyMode }">
            <button
              type="button"
              class="truncate max-w-[240px] text-[13.5px] font-semibold text-gray-900 dark:text-gray-100 hover:text-emerald-600 dark:hover:text-emerald-400 transition-colors text-left"
              :title="`筛选会话：${item.sessionDisplayName}`"
              @click="$emit('filter-session', item.sessionUsername)"
            >
              {{ item.sessionDisplayName }}
            </button>
            <span
              class="shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium"
              :class="item.isChatroom
                ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300'
                : 'bg-sky-50 text-sky-700 dark:bg-sky-950/50 dark:text-sky-300'"
            >
              {{ item.isChatroom ? '群聊' : '单聊' }}
            </span>
            <template v-if="item.isChatroom && item.senderDisplayName">
              <span class="text-gray-300 dark:text-gray-600 text-[11px]">·</span>
              <button
                type="button"
                class="inline-flex items-center gap-1 truncate max-w-[180px] text-[12px] font-medium text-amber-700 dark:text-amber-300 hover:underline"
                :title="`撤回人：${item.senderDisplayName}`"
                @click="$emit('filter-sender', item.senderUsername || item.senderDisplayName)"
              >
                <span>{{ item.senderDisplayName }}</span>
                <span class="font-normal text-gray-500 dark:text-gray-400">试图撤回</span>
              </button>
            </template>
            <span v-else class="text-[11.5px] text-gray-500 dark:text-gray-400">
              {{ item.status === 'intercepted' ? '试图撤回' : '撤回了一条消息' }}
            </span>
          </div>

          <!-- Compact (single-conversation drawer) view: show Sender -->
          <div v-else class="flex items-center gap-1.5 min-w-0" :class="{ 'privacy-blur': privacyMode }">
            <button
              type="button"
              class="truncate text-[12.5px] font-semibold text-[var(--app-text-primary,#191919)] hover:text-[#07C160] transition-colors text-left"
              :title="item.senderDisplayName"
              @click="$emit('filter-sender', item.senderUsername || item.senderDisplayName)"
            >
              {{ item.senderDisplayName || item.sessionDisplayName }}
            </button>
            <span class="shrink-0 text-[10.5px] text-[var(--app-text-muted,#909090)]">
              {{ item.status === 'intercepted' ? '试图撤回' : '撤回提示' }}
            </span>
          </div>

          <div
            class="mt-0.5 text-[11px] text-gray-400 dark:text-gray-500 tabular-nums"
            :title="item.revokeTimeText ? `撤回时间：${item.revokeTimeText}` : ''"
          >
            {{ shortTimeText }}
          </div>
        </div>
      </div>

      <!-- Status Pill -->
      <span
        class="shrink-0 inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10.5px] font-medium"
        :class="item.status === 'intercepted'
          ? 'bg-amber-50 text-amber-800 border border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800/60'
          : 'bg-gray-100 text-gray-600 dark:bg-gray-800 dark:text-gray-400'"
      >
        <svg v-if="item.status === 'intercepted'" class="w-3 h-3 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
          <path d="m9 12 2 2 4-4" />
        </svg>
        <span>{{ item.status === 'intercepted' ? '已拦截原文' : '未拦截提示' }}</span>
      </span>
    </div>

    <!-- Original content body -->
    <div
      class="mt-2.5 rounded-lg border px-3 py-2 text-[13px] leading-relaxed"
      :class="[
        item.hasOriginal
          ? 'border-amber-100 bg-amber-50/45 text-gray-900 dark:border-amber-900/40 dark:bg-amber-950/20 dark:text-gray-100'
          : 'border-gray-100 bg-gray-50 text-gray-500 italic dark:border-gray-800 dark:bg-gray-900/40 dark:text-gray-400',
        { 'privacy-blur': privacyMode }
      ]"
    >
      <div class="flex items-start gap-2">
        <span
          v-if="item.hasOriginal && item.messageType && item.messageType !== 'text'"
          class="mt-0.5 shrink-0 rounded bg-amber-200/70 dark:bg-amber-900/60 px-1.5 py-0.5 text-[10px] font-medium text-amber-900 dark:text-amber-200"
        >
          {{ item.messageTypeLabel || item.messageType }}
        </span>
        <p class="min-w-0 flex-1 whitespace-pre-wrap break-words" :class="compact ? 'text-[12.5px]' : 'text-[13.5px]'">
          {{ displayContent }}
        </p>
      </div>

      <!-- Quote preview if applicable -->
      <div
        v-if="item.meta?.quoteContent"
        class="mt-1.5 border-l-2 border-amber-300 dark:border-amber-700 pl-2 text-[11.5px] text-gray-500 dark:text-gray-400 line-clamp-2"
      >
        引用：{{ item.meta.quoteContent }}
      </div>

      <!-- Image thumbnail preview + un-cached fallback -->
      <div v-if="item.hasOriginal && item.messageType === 'image'" class="mt-2">
        <button
          v-if="resolvedImageUrl && !imgFailed"
          type="button"
          class="group relative inline-block overflow-hidden rounded-lg border border-gray-200 dark:border-gray-700 bg-gray-100 dark:bg-gray-800 shadow-2xs"
          title="点击查看大图预览"
          @click="$emit('preview-image', { url: resolvedImageUrl, item })"
        >
          <img
            :src="resolvedImageUrl"
            alt="已拦截图片"
            class="block min-h-[72px] min-w-[72px] max-h-48 max-w-[260px] object-contain transition-transform duration-150 group-hover:scale-[1.02]"
            loading="lazy"
            @error="imgFailed = true"
          />
          <span class="pointer-events-none absolute bottom-1.5 right-1.5 rounded bg-black/60 px-1.5 py-0.5 text-[10px] font-medium text-white opacity-0 transition-opacity group-hover:opacity-100">
            查看大图
          </span>
        </button>
        <div
          v-else
          class="inline-flex items-center gap-2 rounded-lg border border-dashed border-amber-300/80 dark:border-amber-800/60 bg-white/70 dark:bg-black/20 px-3 py-2 text-[11.5px] text-gray-500 dark:text-gray-400"
        >
          <svg class="h-4 w-4 shrink-0 text-amber-500" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8">
            <rect x="3" y="3" width="18" height="18" rx="2" ry="2" />
            <circle cx="8.5" cy="8.5" r="1.5" />
            <polyline points="21 15 16 10 5 21" />
          </svg>
          <span>微信本机暂未缓存该图片缩略图，可点下方「定位到原消息」在会话中查看</span>
        </div>
      </div>

      <!-- Animated Emoji / Sticker preview -->
      <div v-else-if="item.hasOriginal && item.messageType === 'emoji' && resolvedEmojiUrl && !emojiFailed" class="mt-2">
        <button
          type="button"
          class="group relative inline-block overflow-hidden rounded-lg border border-gray-200/80 dark:border-gray-700/80 bg-white/80 dark:bg-gray-800/60 p-1.5"
          title="点击放大查看表情"
          @click="$emit('preview-image', { url: resolvedEmojiUrl, item })"
        >
          <img
            :src="resolvedEmojiUrl"
            alt="已拦截表情"
            class="max-h-28 max-w-[140px] object-contain transition-transform group-hover:scale-105"
            loading="lazy"
            referrerpolicy="no-referrer"
            @error="emojiFailed = true"
          />
        </button>
      </div>

      <!-- Video cover + play preview -->
      <div v-else-if="item.hasOriginal && item.messageType === 'video'" class="mt-2">
        <button
          type="button"
          class="group relative flex overflow-hidden rounded-xl border border-gray-200 dark:border-gray-700 bg-slate-900 text-left shadow-xs transition hover:border-[#07C160]"
          :class="compact ? 'h-[116px] w-[196px]' : 'h-[136px] w-[232px]'"
          title="点击预览播放撤回视频"
          @click="$emit('preview-video', { videoUrl: resolvedVideoUrl, posterUrl: (!videoThumbFailed ? resolvedVideoThumbUrl : ''), item })"
        >
          <img
            v-if="resolvedVideoThumbUrl && !videoThumbFailed"
            :src="resolvedVideoThumbUrl"
            alt="已拦截视频封面"
            class="h-full w-full object-cover opacity-90 transition-transform duration-200 group-hover:scale-[1.03]"
            loading="lazy"
            @error="videoThumbFailed = true"
          />
          <div
            v-else
            class="flex h-full w-full flex-col items-center justify-center bg-gradient-to-br from-slate-800 via-slate-900 to-black px-3 text-center"
          >
            <span class="mt-7 text-[10.5px] text-slate-400">
              {{ resolvedVideoUrl ? '点击尝试播放本地视频' : '视频封面未缓存' }}
            </span>
          </div>

          <!-- Play button overlay -->
          <div class="pointer-events-none absolute inset-0 flex items-center justify-center bg-black/20 transition-colors group-hover:bg-black/30">
            <div class="flex h-11 w-11 items-center justify-center rounded-full bg-black/60 text-white shadow-md ring-1 ring-white/25 transition-transform group-hover:scale-110">
              <svg class="ml-0.5 h-5 w-5" fill="currentColor" viewBox="0 0 24 24">
                <path d="M8 5v14l11-7z" />
              </svg>
            </div>
          </div>

          <!-- Bottom bar: label & duration -->
          <div class="pointer-events-none absolute inset-x-0 bottom-0 flex items-center justify-between bg-gradient-to-t from-black/80 via-black/40 to-transparent px-2.5 pb-1.5 pt-4 text-[10.5px] font-medium text-white">
            <span class="inline-flex items-center gap-1">
              <svg class="h-3 w-3 opacity-90" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <polygon points="23 7 16 12 23 17 23 7" />
                <rect x="1" y="5" width="15" height="14" rx="2" ry="2" />
              </svg>
              <span>视频预览</span>
            </span>
            <span v-if="formattedVideoDuration" class="tabular-nums">{{ formattedVideoDuration }}</span>
          </div>
        </button>
      </div>
    </div>

    <!-- Action footer -->
    <div class="mt-2.5 flex items-center justify-between gap-2">
      <span v-if="!compact && item.originalCreateTimeText && item.hasOriginal" class="text-[11px] text-gray-400 dark:text-gray-500 truncate">
        原消息发于 {{ item.originalCreateTimeText }}
      </span>
      <span v-else class="text-[10.5px] text-gray-400 dark:text-gray-500"></span>

      <div class="flex items-center gap-1.5 shrink-0">
        <button
          v-if="canOpenMediaFolder"
          type="button"
          class="rounded-md border border-gray-200 dark:border-gray-700 px-2 py-1 text-[11px] font-medium text-gray-600 dark:text-gray-300 hover:border-[#07C160] hover:text-[#07C160] disabled:opacity-50 transition-colors"
          :disabled="openingMedia"
          @click="openRevokedMedia"
        >
          {{ openingMedia ? '定位中…' : '打开位置' }}
        </button>
        <button
          v-if="item.hasOriginal && item.contentText && !['image', 'video', 'emoji'].includes(item.messageType)"
          type="button"
          class="rounded-md border border-gray-200 dark:border-gray-700 px-2 py-1 text-[11px] font-medium text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors"
          @click="copyContent"
        >
          {{ copied ? '已复制' : '复制原文' }}
        </button>
        <button
          type="button"
          class="inline-flex items-center gap-1 rounded-md bg-[#07C160] px-2.5 py-1 text-[11px] font-medium text-white hover:bg-[#06ad56] transition-colors"
          @click="$emit('locate', item)"
        >
          <svg class="w-3 h-3" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <circle cx="12" cy="12" r="3" />
            <path d="M12 2v3M12 19v3M2 12h3M19 12h3" />
          </svg>
          <span>定位到原消息</span>
        </button>
      </div>
    </div>
    <div v-if="openMediaNotice" class="mt-1.5 text-[11px] text-amber-700 dark:text-amber-300">
      {{ openMediaNotice }}
    </div>
  </article>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useChatAccountsStore } from '~/stores/chatAccounts'

const props = defineProps({
  item: { type: Object, required: true },
  compact: { type: Boolean, default: false },
  privacyMode: { type: Boolean, default: false }
})

defineEmits(['locate', 'filter-session', 'filter-sender', 'preview-image', 'preview-video'])

const api = useApi()
const chatAccounts = useChatAccountsStore()
const apiBase = String(useApiBase() || '/api').replace(/\/$/, '')
const avatarBroken = ref(false)
const imgFailed = ref(false)
const emojiFailed = ref(false)
const videoThumbFailed = ref(false)
const copied = ref(false)
const openingMedia = ref(false)
const openMediaNotice = ref('')

watch(
  () => props.item?.id,
  () => {
    avatarBroken.value = false
    imgFailed.value = false
    emojiFailed.value = false
    videoThumbFailed.value = false
    openMediaNotice.value = ''
  }
)

const canOpenMediaFolder = computed(() => {
  if (!props.item?.hasOriginal) return false
  const t = String(props.item?.messageType || '')
  if (t === 'file') return Boolean(props.item?.meta?.fileMd5 || props.item?.meta?.fileName)
  if (t === 'video') return Boolean(props.item?.meta?.videoMd5 || props.item?.meta?.fileId)
  if (t === 'voice') return Boolean(props.item?.serverId && props.item.serverId !== '0')
  if (t === 'image') return Boolean(props.item?.meta?.md5 || props.item?.meta?.fileId)
  if (t === 'emoji') return Boolean(props.item?.meta?.emojiMd5)
  return false
})

const openRevokedMedia = async () => {
  if (openingMedia.value || !canOpenMediaFolder.value) return
  const account = String(chatAccounts.selectedAccount || '').trim()
  if (!account) return
  const t = String(props.item?.messageType || '')
  const params = {
    account,
    username: String(props.item?.sessionUsername || '').trim(),
    kind: t,
  }
  if (t === 'file') {
    if (props.item?.meta?.fileMd5) params.md5 = props.item.meta.fileMd5
    if (props.item?.meta?.fileName) params.file_name = props.item.meta.fileName
  } else if (t === 'video') {
    if (props.item?.meta?.videoMd5) params.md5 = props.item.meta.videoMd5
    if (props.item?.meta?.fileId) params.file_id = props.item.meta.fileId
  } else if (t === 'voice') {
    params.server_id = props.item.serverId
  } else if (t === 'image') {
    if (props.item?.meta?.md5) params.md5 = props.item.meta.md5
    if (props.item?.meta?.fileId) params.file_id = props.item.meta.fileId
  } else if (t === 'emoji') {
    if (props.item?.meta?.emojiMd5) params.md5 = props.item.meta.emojiMd5
  }
  openingMedia.value = true
  openMediaNotice.value = ''
  try {
    await api.openChatMediaFolder(params)
  } catch (err) {
    openMediaNotice.value = err?.message || '打开位置失败'
  } finally {
    openingMedia.value = false
  }
}

const normalizeMediaUrl = (raw) => {
  const u = String(raw || '').trim()
  if (!u) return ''
  if (/^(?:https?:|data:|blob:)/i.test(u)) return u
  if (u.startsWith('/api/')) return `${apiBase}${u.slice(4)}`
  if (u.startsWith('/')) {
    const origin = apiBase.endsWith('/api') ? apiBase.slice(0, -4) : apiBase
    return `${origin}${u}`
  }
  return u
}

const resolvedImageUrl = computed(() => normalizeMediaUrl(props.item?.imageUrl))
const resolvedVideoThumbUrl = computed(() => normalizeMediaUrl(props.item?.videoThumbUrl))
const resolvedVideoUrl = computed(() => normalizeMediaUrl(props.item?.videoUrl))
const resolvedEmojiUrl = computed(() => normalizeMediaUrl(props.item?.emojiUrl || props.item?.imageUrl))

const formattedVideoDuration = computed(() => {
  const sec = Number(props.item?.meta?.duration || 0)
  if (!Number.isFinite(sec) || sec <= 0) return ''
  const mins = Math.floor(sec / 60)
  const rem = Math.floor(sec % 60)
  return `${mins}:${String(rem).padStart(2, '0')}`
})

const primaryAvatar = computed(() => {
  const raw = props.compact
    ? (props.item?.senderAvatarUrl || props.item?.sessionAvatarUrl || '')
    : (props.item?.sessionAvatarUrl || props.item?.senderAvatarUrl || '')
  return normalizeMediaUrl(raw)
})

const primaryName = computed(() => {
  if (props.compact) {
    return props.item?.senderDisplayName || props.item?.sessionDisplayName || ''
  }
  return props.item?.sessionDisplayName || props.item?.senderDisplayName || ''
})

const displayContent = computed(() => {
  const txt = String(props.item?.contentText || '').trim()
  if (txt) return txt
  return String(props.item?.noticeText || '（无文本内容）')
})

const shortTimeText = computed(() => {
  const ts = Number(props.item?.revokeTime || 0)
  if (!ts) return props.item?.revokeTimeText || ''
  const now = new Date()
  const d = new Date(ts * 1000)
  const pad = (n) => String(n).padStart(2, '0')
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`
  if (d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate()) {
    return `今天 ${hm}`
  }
  const yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1)
  if (d.getFullYear() === yesterday.getFullYear() && d.getMonth() === yesterday.getMonth() && d.getDate() === yesterday.getDate()) {
    return `昨天 ${hm}`
  }
  if (d.getFullYear() === now.getFullYear()) {
    return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${hm}`
  }
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${hm}`
})

const copyContent = async () => {
  const text = String(props.item?.contentText || '').trim()
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    copied.value = true
    setTimeout(() => { copied.value = false }, 1600)
  } catch {}
}
</script>
