<template>
  <div class="chat-page-shell relative h-screen w-full min-w-0 flex overflow-hidden">
    <SessionListPanel :state="chatState" />

    <div class="chat-page-main flex-1 flex flex-col min-h-0 min-w-0">
      <div class="flex-1 flex min-h-0 min-w-0">
        <ConversationPane :state="chatState" />
      </div>
    </div>

    <ResourceSidebar :state="chatState" />
    <VoiceTranscriptionSidebar :state="chatState" />
    <GroupMembersSidebar
      v-if="groupMembersSidebarOpen && selectedContact?.isGroup"
      :key="`${selectedAccount}:${selectedContact.username}`"
      :account="selectedAccount"
      :username="selectedContact.username"
      :privacy-mode="privacyMode"
      :state="chatState"
    />
    <RevokeMessagesSidebar
      v-if="revokeSidebarOpen && selectedContact"
      :key="`revoke:${selectedAccount}:${selectedContact.username}`"
      :account="selectedAccount"
      :username="selectedContact.username"
      :is-group="!!selectedContact.isGroup"
      :privacy-mode="privacyMode"
      :state="chatState"
      @close="revokeSidebarOpen = false"
    />
    <ChatAgentPanel v-if="aiSidebarOpen" :account="selectedAccount" :contact="selectedContact" :contacts="contacts" :focus-task-id="aiFocusTaskId" :locate-source="locateAiSource" :prepare-source="prepareAiSource" :profile-state="chatState" @close="aiSidebarOpen = false" />
    <AiReplyDraftDrawer :open="replyDraftOpen" :account="selectedAccount" :contact="selectedContact" @close="replyDraftOpen = false" @insert-draft="handleInsertDraft" />
    <ChatOverlays :state="chatState" />
    <UnifiedSearchDialog
      :open="unifiedSearchOpen"
      :state="chatState"
      :initial-keyword="unifiedSearchInitialKeyword"
      @close="unifiedSearchOpen = false"
    />
  </div>
</template>

<script setup>
import { computed, nextTick, onActivated, onDeactivated, onMounted, onUnmounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'

defineOptions({ name: 'ChatPage' })

import ResourceSidebar from '~/components/chat/ResourceSidebar.vue'
import VoiceTranscriptionSidebar from '~/components/chat/VoiceTranscriptionSidebar.vue'
import GroupMembersSidebar from '~/components/chat/GroupMembersSidebar.vue'
import RevokeMessagesSidebar from '~/components/chat/RevokeMessagesSidebar.vue'
import ChatAgentPanel from '~/components/chat/ChatAgentPanel.vue'
import AiReplyDraftDrawer from '~/components/chat/AiReplyDraftDrawer.vue'
import UnifiedSearchDialog from '~/components/chat/UnifiedSearchDialog.vue'
import { useApi } from '~/composables/useApi'
import { createEmptySearchContext, useChatSearch } from '~/composables/chat/useChatSearch'
import { useChatSessions } from '~/composables/chat/useChatSessions'
import { useChatMessages } from '~/composables/chat/useChatMessages'
import { useChatExport } from '~/composables/chat/useChatExport'
import { useChatEditing } from '~/composables/chat/useChatEditing'
import { useChatHistoryWindows } from '~/composables/chat/useChatHistoryWindows'
import {
  formatCount as formatSearchCount,
  formatMessageFullTime,
  formatTransferAmount,
  getChatHistoryPreviewLines,
  getRedPacketText,
  getTransferTitle,
  highlightKeyword,
  isTransferOverdue,
  isTransferReturned
} from '~/lib/chat/formatters'
import { heatColor } from '~/lib/wrapped/heatmap'
import { parseTextWithEmoji } from '~/lib/wechat-emojis'
import { PROJECT_VOICE_TRANSCRIPTS_INVALIDATED_EVENT } from '~/lib/voice-transcript-invalidation'
import { useChatAccountsStore } from '~/stores/chatAccounts'
import { useChatRealtimeStore } from '~/stores/chatRealtime'
import { usePrivacyStore } from '~/stores/privacy'

definePageMeta({
  key: 'chat'
})

useHead({
  title: '聊天记录 - 微信数据库解密工具'
})

const route = useRoute()
const api = useApi()
const apiBase = useApiBase()
const { openDialog: openSettingsDialog } = useSettingsDialog()

const routeUsername = computed(() => {
  const raw = route.params.username
  return (Array.isArray(raw) ? raw[0] : raw) || ''
})

const isDesktopShell = () => {
  if (!process.client || typeof window === 'undefined') return false
  return !!window.wechatDesktop?.__brand
}

const desktopDebugEnabled = ref(false)
const chatBootstrapStartedAt = process.client && typeof performance !== 'undefined' ? performance.now() : 0
let messageLoadSequence = 0
let firstSelectContactLogged = false
let firstLoadMessagesLogged = false

const resolveDesktopDebugEnabled = async () => {
  if (!isDesktopShell() || typeof window.wechatDesktop?.isDebugEnabled !== 'function') {
    desktopDebugEnabled.value = false
    return false
  }

  try {
    desktopDebugEnabled.value = !!(await window.wechatDesktop.isDebugEnabled())
  } catch {
    desktopDebugEnabled.value = false
  }

  return desktopDebugEnabled.value
}

const chatBootstrapElapsedMs = () => {
  if (!process.client || typeof performance === 'undefined') return null
  const elapsed = performance.now() - chatBootstrapStartedAt
  return Number.isFinite(elapsed) ? Number(elapsed.toFixed(1)) : null
}

const shouldLogChatBootstrap = () => isDesktopShell() || desktopDebugEnabled.value

const logChatBootstrap = (phase, details = {}) => {
  if (!shouldLogChatBootstrap()) return
  try {
    window.wechatDesktop?.logDebug?.('chat-bootstrap', phase, details)
  } catch {}
  console.info(`[chat-bootstrap] ${phase}`, {
    elapsedMs: chatBootstrapElapsedMs(),
    route: route.fullPath,
    ...details
  })
}

const waitForNextPaint = async () => {
  await nextTick()
  if (!process.client || typeof window === 'undefined') return
  await new Promise((resolve) => {
    window.requestAnimationFrame(() => {
      window.setTimeout(resolve, 0)
    })
  })
}

const nextMessageLoadToken = () => {
  messageLoadSequence += 1
  return messageLoadSequence
}

const buildTransientContact = ({ username, name = '', avatar = '', isGroup = null } = {}) => {
  const u = String(username || '').trim()
  const displayName = String(name || u).trim() || u
  return {
    id: u,
    username: u,
    name: displayName,
    avatar: String(avatar || '').trim() || null,
    avatarColor: '#4B5563',
    lastMessage: '',
    lastMessageTime: '',
    unreadCount: 0,
    isGroup: typeof isGroup === 'boolean' ? isGroup : u.endsWith('@chatroom'),
    isTop: false
  }
}

const buildChatPath = (username) => {
  return username ? `/chat/${encodeURIComponent(username)}` : '/chat'
}

const privacyStore = usePrivacyStore()
privacyStore.init()
const { privacyMode } = storeToRefs(privacyStore)

const chatAccounts = useChatAccountsStore()
const { selectedAccount } = storeToRefs(chatAccounts)

const realtimeStore = useChatRealtimeStore()
const {
  enabled: realtimeEnabled,
  toggleSeq: realtimeToggleSeq,
  lastToggleAction: realtimeLastToggleAction,
  changeSeq: realtimeChangeSeq,
  messageEvent: realtimeMessageEvent,
  messageEventSeq: realtimeMessageEventSeq
} = storeToRefs(realtimeStore)

const searchContext = ref(createEmptySearchContext())

const sessionState = useChatSessions({
  chatAccounts,
  selectedAccount,
  realtimeEnabled,
  api
})

const {
  availableAccounts,
  contacts,
  selectedContact,
  searchQuery,
  filteredContacts,
  isLoadingContacts,
  contactsError,
  showSearchAccountSwitcher,
  sessionListWidth,
  sessionListResizing,
  loadContacts,
  loadSessionsForSelectedAccount,
  refreshSessionsForSelectedAccount,
  onSessionListResizerPointerDown,
  stopSessionListResize,
  resetSessionListWidth
} = sessionState

const messageState = useChatMessages({
  api,
  apiBase,
  selectedAccount,
  selectedContact,
  realtimeEnabled,
  privacyMode,
  searchContext
})

const {
  allMessages,
  messagesMeta,
  messages,
  renderMessages,
  hasMoreMessages,
  isLoadingMessages,
  messagesError,
  messageContainerRef,
  showJumpToBottom,
  messagePageSize,
  messageTypeFilter,
  messageTypeFilterOptions,
  reverseMessageSides,
  previewImageUrl,
  previewVideoUrl,
  previewVideoPosterUrl,
  previewVideoError,
  highlightServerIdStr,
  highlightMessageId,
  normalizeMessage,
  updateJumpToBottomState,
  scrollToBottom,
  flashMessage,
  scrollToMessageId,
  openImagePreview,
  closeImagePreview,
  showPrevPreviewImage,
  showNextPreviewImage,
  openVideoPreview,
  closeVideoPreview,
  onPreviewVideoError,
  loadMessages,
  loadMoreMessages,
  refreshSelectedMessages,
  refreshCurrentMessageMedia,
  applyRealtimeMessage,
  queueRealtimeRefresh,
  resetMessageState,
  onAvatarError,
  contactProfileCardOpen,
  contactProfileCardMessageId,
  contactProfileLoading,
  contactProfileError,
  contactProfileResolvedName,
  contactProfileResolvedUsername,
  contactProfileResolvedNickname,
  contactProfileResolvedAlias,
  contactProfileResolvedGender,
  contactProfileResolvedRegion,
  contactProfileResolvedRemark,
  contactProfileResolvedSignature,
  contactProfileResolvedSource,
  contactProfileResolvedSourceScene,
  contactProfileResolvedAvatar,
  clearContactProfileHoverHideTimer,
  closeContactProfileCard,
  onMessageAvatarMouseEnter,
  onMessageAvatarMouseLeave,
  onContactCardMouseEnter,
  toggleReverseMessageSides
} = messageState

const groupAnnouncement = ref('')
const groupAnnouncementOpen = ref(false)
let groupAnnouncementRequestSeq = 0

const loadGroupAnnouncement = async (username) => {
  const seq = ++groupAnnouncementRequestSeq
  const account = String(selectedAccount.value || '').trim()
  const target = String(username || '').trim()
  groupAnnouncement.value = ''
  groupAnnouncementOpen.value = false
  if (!account || !target.endsWith('@chatroom')) return

  try {
    const response = await api.getChatContactProfile({ account, username: target, source: 'auto' })
    if (
      seq !== groupAnnouncementRequestSeq
      || account !== String(selectedAccount.value || '').trim()
      || target !== String(selectedContact.value?.username || '').trim()
    ) return
    groupAnnouncement.value = String(response?.contact?.announcement || '').trim()
  } catch {}
}

const openGroupAnnouncement = () => {
  if (groupAnnouncement.value) groupAnnouncementOpen.value = true
}

const closeGroupAnnouncement = () => {
  groupAnnouncementOpen.value = false
}

let exitSearchContext = async () => {}

const runMessageLoad = async ({ username, reset = true, deferUntilPaint = false, reason = '', token = nextMessageLoadToken() } = {}) => {
  const nextUsername = String(username || '').trim()
  if (!nextUsername) return false

  if (deferUntilPaint) {
    logChatBootstrap('loadMessages:scheduled', {
      username: nextUsername,
      reason,
      token
    })
    await waitForNextPaint()
    if (token !== messageLoadSequence) {
      logChatBootstrap('loadMessages:skipped-stale', {
        username: nextUsername,
        reason,
        token
      })
      return false
    }
  }

  const isFirstLoad = !firstLoadMessagesLogged
  if (isFirstLoad) {
    firstLoadMessagesLogged = true
  }

  logChatBootstrap(isFirstLoad ? 'loadMessages:first:start' : 'loadMessages:start', {
    username: nextUsername,
    reason,
    token,
    reset
  })

  await loadMessages({ username: nextUsername, reset })

  logChatBootstrap(isFirstLoad ? 'loadMessages:first:end' : 'loadMessages:end', {
    username: nextUsername,
    reason,
    token,
    renderedMessages: messages.value.length
  })

  return true
}

const selectContact = async (contact, options = {}) => {
  if (!contact) return
  const selectionReason = String(options.reason || 'manual-select').trim() || 'manual-select'
  const loadToken = nextMessageLoadToken()
  const nextUsername = contact?.username || ''
  if (searchContext.value?.active && searchContext.value.username && searchContext.value.username !== nextUsername) {
    await exitSearchContext()
  }

  const isFirstSelect = !firstSelectContactLogged
  if (isFirstSelect) {
    firstSelectContactLogged = true
  }
  logChatBootstrap(isFirstSelect ? 'selectContact:first' : 'selectContact', {
    username: nextUsername,
    reason: selectionReason,
    deferLoadMessages: !!options.deferLoadMessages,
    skipLoadMessages: !!options.skipLoadMessages,
    syncRoute: options.syncRoute !== false
  })

  selectedContact.value = contact
  if (!nextUsername) return

  if (!options.skipLoadMessages) {
    void runMessageLoad({
      username: nextUsername,
      reset: true,
      deferUntilPaint: !!options.deferLoadMessages,
      reason: selectionReason,
      token: loadToken
    })
  }

  if (options.syncRoute !== false && nextUsername) {
    const current = routeUsername.value || ''
    if (current !== nextUsername) {
      await navigateTo(buildChatPath(nextUsername), { replace: options.replaceRoute !== false })
    }
  }
}

const applyRouteSelection = async (options = {}) => {
  const selectionReason = String(options.reason || 'route-selection').trim() || 'route-selection'
  const requested = routeUsername.value || ''
  const fallbackToFirstWhenMissing = !!options.fallbackToFirstWhenMissing
  if ((!contacts.value || contacts.value.length === 0) && requested) {
    if (selectedContact.value?.username === requested) {
      return
    }
    await selectContact(buildTransientContact({ username: requested }), {
      syncRoute: false,
      deferLoadMessages: !!options.deferLoadMessages,
      reason: `${selectionReason}:transient-route-empty-list`
    })
    return
  }
  if (!contacts.value || contacts.value.length === 0) {
    selectedContact.value = null
    return
  }

  if (requested) {
    if (selectedContact.value?.username === requested) {
      return
    }
    const matched = contacts.value.find((contact) => contact.username === requested)
    if (matched) {
      if (selectedContact.value?.username !== matched.username) {
        await selectContact(matched, {
          syncRoute: false,
          deferLoadMessages: !!options.deferLoadMessages,
          reason: `${selectionReason}:matched-route`
        })
      }
      return
    }
    if (fallbackToFirstWhenMissing) {
      await selectContact(contacts.value[0], {
        syncRoute: true,
        replaceRoute: true,
        deferLoadMessages: !!options.deferLoadMessages,
        reason: `${selectionReason}:route-missing-fallback-first-contact`
      })
      return
    }
    await selectContact(buildTransientContact({ username: requested }), {
      syncRoute: false,
      deferLoadMessages: !!options.deferLoadMessages,
      reason: `${selectionReason}:transient-route`
    })
    return
  }

  await selectContact(contacts.value[0], {
    syncRoute: true,
    replaceRoute: true,
    deferLoadMessages: !!options.deferLoadMessages,
    reason: `${selectionReason}:fallback-first-contact`
  })
}

const searchState = useChatSearch({
  api,
  heatColor,
  contacts,
  selectedAccount,
  selectedContact,
  privacyMode,
  allMessages,
  messagesMeta,
  messages,
  messageContainerRef,
  messagePageSize,
  hasMoreMessages,
  isLoadingMessages,
  normalizeMessage,
  updateJumpToBottomState,
  scrollToMessageId,
  flashMessage,
  highlightMessageId,
  searchContext,
  selectContact,
  loadMoreMessages
})

exitSearchContext = searchState.exitSearchContext

let locateServerIdTimer = null
const locateMessageByServerId = async (serverIdStr) => {
  if (!process.client) return false
  const target = String(serverIdStr || '').trim()
  if (!target) return false
  if (!selectedContact.value) return false

  for (let i = 0; i < 30; i++) {
    const list = messages.value || []
    const found = list.find((message) => String(message?.serverIdStr || message?.serverId || '').trim() === target)
    if (found) {
      await nextTick()
      const container = messageContainerRef.value
      const element = container?.querySelector?.(`[data-server-id="${target}"]`)
      if (element && typeof element.scrollIntoView === 'function') {
        element.scrollIntoView({ block: 'center', behavior: 'smooth' })
      }
      highlightServerIdStr.value = target
      if (locateServerIdTimer) clearTimeout(locateServerIdTimer)
      locateServerIdTimer = setTimeout(() => {
        highlightServerIdStr.value = ''
        locateServerIdTimer = null
      }, 1800)
      return true
    }

    if (!hasMoreMessages.value) break
    if (isLoadingMessages.value) {
      await new Promise((resolve) => setTimeout(resolve, 120))
      continue
    }
    await loadMoreMessages()
  }

  return false
}

const exportState = useChatExport({
  api,
  apiBase,
  contacts,
  selectedAccount,
  selectedContact,
  privacyMode
})

const historyState = useChatHistoryWindows({
  api,
  apiBase,
  selectedAccount,
  selectedContact,
  openImagePreview,
  openVideoPreview
})

const editingState = useChatEditing({
  api,
  selectedAccount,
  selectedContact,
  locateMessageByServerId
})

const {
  contextMenu,
  closeContextMenu,
  closeModifyTextUnavailableDialog
} = editingState

const {
  floatingWindows,
  closeTopFloatingWindow,
  closeChatHistoryModal,
  chatHistoryModalVisible,
  onFloatingWindowMouseMove,
  onFloatingWindowMouseUp
} = historyState

const { stopExportPolling } = exportState

const voiceSidebarOpen = ref(false)
const voicePanelBusy = ref(false)
const voicePanelError = ref('')
const voiceBatchJob = ref({ status: 'idle', percent: 0 })
const voiceBatchConcurrency = ref(0)
let voiceBatchPollTimer = null
let voicePanelRequestRevision = 0

const isVoiceBatchActive = (job = voiceBatchJob.value) => {
  return ['queued', 'running'].includes(String(job?.status || '').toLowerCase())
}

const normalizeVoiceBatchConcurrency = (value) => {
  const concurrency = Number(value)
  return Number.isInteger(concurrency) && concurrency >= 0 ? concurrency : 0
}

const setVoiceBatchConcurrency = (value) => {
  if (voicePanelBusy.value || isVoiceBatchActive()) return
  voiceBatchConcurrency.value = normalizeVoiceBatchConcurrency(value)
}

const voiceApiErrorMessage = (error, fallback) => {
  const detail = error?.data?.detail || error?.detail
  if (detail && typeof detail === 'object') return String(detail.message || fallback)
  return String(detail || error?.message || fallback)
}

const isVoiceJobMissingError = (error) => {
  const status = Number(error?.statusCode || error?.status || error?.response?.status || 0)
  return status === 404 || /\b404\b|(?:任务|job).*(?:不存在|not found)/i.test(voiceApiErrorMessage(error, ''))
}

const beginVoicePanelRequest = () => {
  const context = {
    revision: ++voicePanelRequestRevision,
    account: String(selectedAccount.value || '')
  }
  voicePanelBusy.value = true
  voicePanelError.value = ''
  stopVoiceBatchPolling()
  return context
}

const voicePanelContextStillCurrent = (context) => (
  context?.revision === voicePanelRequestRevision
  && context.account === String(selectedAccount.value || '')
)

const stopVoiceBatchPolling = () => {
  if (!voiceBatchPollTimer) return
  clearTimeout(voiceBatchPollTimer)
  voiceBatchPollTimer = null
}

const scheduleVoiceBatchPoll = () => {
  stopVoiceBatchPolling()
  if (!process.client || !voiceSidebarOpen.value || !isVoiceBatchActive()) return
  voiceBatchPollTimer = window.setTimeout(() => {
    voiceBatchPollTimer = null
    void pollVoiceBatch()
  }, 1200)
}

const applyVoiceBatchJob = (job) => {
  const wasActive = isVoiceBatchActive()
  voiceBatchJob.value = job && typeof job === 'object' ? job : { status: 'idle', percent: 0 }
  if (job && Object.prototype.hasOwnProperty.call(job, 'requestedConcurrency')) {
    voiceBatchConcurrency.value = normalizeVoiceBatchConcurrency(job.requestedConcurrency)
  }
  if (wasActive && !isVoiceBatchActive() && selectedContact.value?.username) {
    void refreshSelectedMessages()
  }
  scheduleVoiceBatchPoll()
}

const pollVoiceBatch = async () => {
  if (!voiceSidebarOpen.value || !selectedAccount.value) return
  const context = {
    revision: voicePanelRequestRevision,
    account: String(selectedAccount.value)
  }
  const jobId = String(voiceBatchJob.value?.jobId || '').trim()
  try {
    const job = jobId && isVoiceBatchActive()
      ? await api.getVoiceTranscriptionBatch(jobId)
      : await api.getLatestVoiceTranscriptionBatch(context.account)
    if (!voicePanelContextStillCurrent(context)) return
    if (job?.account && String(job.account) !== context.account) {
      voiceBatchJob.value = { status: 'idle', percent: 0 }
      voicePanelError.value = '之前的批量转写任务与当前账号不匹配，请重新开始。'
      stopVoiceBatchPolling()
      return
    }
    voicePanelError.value = ''
    applyVoiceBatchJob(job)
  } catch (error) {
    if (!voicePanelContextStillCurrent(context)) return
    if (isVoiceJobMissingError(error)) {
      voiceBatchJob.value = { status: 'idle', percent: 0 }
      voicePanelError.value = '之前的批量转写任务已失效，请重新开始。'
      stopVoiceBatchPolling()
      return
    }
    voicePanelError.value = voiceApiErrorMessage(error, '无法读取批量转写进度')
    scheduleVoiceBatchPoll()
  }
}

const refreshVoicePanel = async () => {
  if (voicePanelBusy.value) return
  const context = beginVoicePanelRequest()
  try {
    await Promise.all([
      messageState.refreshVoiceTranscriptionStatus({ force: true }),
      messageState.refreshNativeVoiceTranscriptionStatus({ force: true })
    ])
    if (!voicePanelContextStillCurrent(context)) return
    if (context.account) {
      const job = await api.getLatestVoiceTranscriptionBatch(context.account)
      if (!voicePanelContextStillCurrent(context)) return
      applyVoiceBatchJob(job)
    }
  } catch (error) {
    if (!voicePanelContextStillCurrent(context)) return
    voicePanelError.value = voiceApiErrorMessage(error, '无法读取语音转文字状态')
  } finally {
    if (voicePanelContextStillCurrent(context)) {
      voicePanelBusy.value = false
      scheduleVoiceBatchPoll()
    }
  }
}

const setVoicePanelDevice = async (device) => {
  if (voicePanelBusy.value || isVoiceBatchActive()) return
  const context = beginVoicePanelRequest()
  try {
    await api.setVoiceTranscriptionDevice(device)
    await messageState.refreshVoiceTranscriptionStatus({ force: true })
  } catch (error) {
    if (!voicePanelContextStillCurrent(context)) return
    voicePanelError.value = voiceApiErrorMessage(error, '无法保存推理设备')
  } finally {
    if (voicePanelContextStillCurrent(context)) voicePanelBusy.value = false
  }
}

const setVoicePanelModel = async (model) => {
  if (voicePanelBusy.value || isVoiceBatchActive()) return
  const context = beginVoicePanelRequest()
  try {
    await api.setVoiceTranscriptionModel(model)
    await messageState.refreshVoiceTranscriptionStatus({ force: true })
  } catch (error) {
    if (!voicePanelContextStillCurrent(context)) return
    voicePanelError.value = voiceApiErrorMessage(error, '无法保存识别模型')
  } finally {
    if (voicePanelContextStillCurrent(context)) voicePanelBusy.value = false
  }
}

const startVoiceBatch = async (engine = 'local', options = {}) => {
  if (voicePanelBusy.value || isVoiceBatchActive() || !selectedAccount.value) return
  const context = beginVoicePanelRequest()
  try {
    const payload = {
      account: context.account,
      force: !!options?.force,
      concurrency: normalizeVoiceBatchConcurrency(voiceBatchConcurrency.value),
      engine
    }
    if (Array.isArray(options?.serverIds) && options.serverIds.length > 0) {
      payload.serverIds = options.serverIds
    }
    const job = await api.startVoiceTranscriptionBatch(payload)
    if (!voicePanelContextStillCurrent(context)) return
    applyVoiceBatchJob(job)
  } catch (error) {
    if (!voicePanelContextStillCurrent(context)) return
    voicePanelError.value = voiceApiErrorMessage(error, '无法开始批量语音转写')
  } finally {
    if (voicePanelContextStillCurrent(context)) {
      voicePanelBusy.value = false
      scheduleVoiceBatchPoll()
    }
  }
}

const fetchVoiceBatchFailures = async (params = {}) => {
  const jobId = String(voiceBatchJob.value?.jobId || '').trim()
  if (!jobId) return { items: [], total: 0, allTotal: 0, serverIds: [], counts: {} }
  return await api.getVoiceTranscriptionBatchFailures(jobId, params)
}

const getVoiceBatchFailuresCsvUrl = (category = 'all') => {
  const jobId = String(voiceBatchJob.value?.jobId || '').trim()
  if (!jobId) return ''
  return api.getVoiceTranscriptionBatchFailuresCsvUrl(jobId, category)
}

const cancelVoiceBatch = async () => {
  const jobId = String(voiceBatchJob.value?.jobId || '').trim()
  if (!jobId || voicePanelBusy.value || !isVoiceBatchActive()) return
  const context = beginVoicePanelRequest()
  try {
    const job = await api.cancelVoiceTranscriptionBatch(jobId)
    if (!voicePanelContextStillCurrent(context)) return
    applyVoiceBatchJob(job)
  } catch (error) {
    if (!voicePanelContextStillCurrent(context)) return
    voicePanelError.value = voiceApiErrorMessage(error, '无法取消批量语音转写')
  } finally {
    if (voicePanelContextStillCurrent(context)) {
      voicePanelBusy.value = false
      scheduleVoiceBatchPoll()
    }
  }
}

const closeVoiceSidebar = () => {
  if (!voiceSidebarOpen.value) return
  voiceSidebarOpen.value = false
  voicePanelRequestRevision += 1
  voicePanelBusy.value = false
  stopVoiceBatchPolling()
}

const openVoiceSidebar = () => {
  aiSidebarOpen.value = false
  messageState.closeResourceSidebar()
  searchState.closeMessageSearch('voice-panel')
  searchState.closeTimeSidebar()
  voiceSidebarOpen.value = true
  void refreshVoicePanel()
}

const toggleVoiceSidebar = () => {
  if (voiceSidebarOpen.value) {
    closeVoiceSidebar()
    return
  }
  openVoiceSidebar()
}

const toggleChatResourceSidebar = async () => {
  aiSidebarOpen.value = false
  closeVoiceSidebar()
  await messageState.toggleResourceSidebar()
}

const toggleChatMessageSearch = async () => {
  aiSidebarOpen.value = false
  closeVoiceSidebar()
  await searchState.toggleMessageSearch()
}

const openChatMessageSearch = async () => {
  aiSidebarOpen.value = false
  closeVoiceSidebar()
  await searchState.openMessageSearch()
}

const unifiedSearchOpen = ref(false)
const unifiedSearchInitialKeyword = ref('')
const replyDraftOpen = ref(false)
const toggleReplyDraft = () => {
  replyDraftOpen.value = !replyDraftOpen.value
  if (replyDraftOpen.value) {
    aiSidebarOpen.value = false
  }
}
const openUnifiedSearch = (keyword = '') => {
  unifiedSearchInitialKeyword.value = String(keyword || '').trim()
  unifiedSearchOpen.value = true
}

const toggleChatTimeSidebar = async () => {
  aiSidebarOpen.value = false
  closeVoiceSidebar()
  await searchState.toggleTimeSidebar()
}

const openVoiceModelSettings = () => {
  closeVoiceSidebar()
  openSettingsDialog('voice')
}

const resetVoiceBatchState = () => {
  voicePanelRequestRevision += 1
  stopVoiceBatchPolling()
  voicePanelBusy.value = false
  voicePanelError.value = ''
  voiceBatchJob.value = { status: 'idle', percent: 0 }
}

const onProjectVoiceTranscriptsInvalidated = () => {
  resetVoiceBatchState()
}

let accountBootstrapInProgress = false
let accountChangeInProgress = false
let accountChangeQueued = false
let accountChangeDisposed = false

const resetAccountScopedState = () => {
  selectedContact.value = null
  resetMessageState()
  searchState.resetSearchState()
  closeContextMenu()
  closeModifyTextUnavailableDialog()
  clearContactProfileHoverHideTimer()
  closeContactProfileCard()
  resetVoiceBatchState()
}

const REALTIME_SESSIONS_REFRESH_MIN_INTERVAL_MS = 3000

let realtimeSessionsRefreshFuture = null
let realtimeSessionsRefreshTimer = null
let realtimeSessionsRefreshQueued = false
let lastRealtimeSessionsRefreshAt = 0

const runRealtimeSessionsRefresh = () => {
  realtimeSessionsRefreshTimer = null
  if (!realtimeSessionsRefreshQueued) return
  if (!process.client || document.visibilityState === 'hidden') return
  if (accountBootstrapInProgress || accountChangeInProgress) return
  if (realtimeSessionsRefreshFuture) return

  realtimeSessionsRefreshQueued = false
  lastRealtimeSessionsRefreshAt = Date.now()
  realtimeSessionsRefreshFuture = refreshSessionsForSelectedAccount({ sourceOverride: 'auto' }).finally(() => {
    realtimeSessionsRefreshFuture = null
    if (realtimeSessionsRefreshQueued) queueRealtimeSessionsRefresh()
  })
}

const queueRealtimeSessionsRefresh = () => {
  realtimeSessionsRefreshQueued = true
  if (realtimeSessionsRefreshFuture || realtimeSessionsRefreshTimer) return

  const elapsed = Date.now() - lastRealtimeSessionsRefreshAt
  const delay = Math.max(0, REALTIME_SESSIONS_REFRESH_MIN_INTERVAL_MS - elapsed)
  realtimeSessionsRefreshTimer = window.setTimeout(runRealtimeSessionsRefresh, delay)
}

const cancelQueuedRealtimeSessionsRefresh = () => {
  realtimeSessionsRefreshQueued = false
  if (!realtimeSessionsRefreshTimer) return
  window.clearTimeout(realtimeSessionsRefreshTimer)
  realtimeSessionsRefreshTimer = null
}

let lastLoadedChatAccount = ''

const onAccountChange = async () => {
  // A second selection can arrive while the previous account's session
  // request is being aborted.  Coalesce those changes and replay the latest
  // selected account instead of dropping the watcher event.
  if (accountChangeInProgress) {
    accountChangeQueued = true
    return
  }
  accountChangeInProgress = true
  cancelQueuedRealtimeSessionsRefresh()
  try {
    const accountAtStart = String(selectedAccount.value || '').trim()
    logChatBootstrap('accountChange:start', {
      selectedAccount: selectedAccount.value
    })
    resetAccountScopedState()
    try {
      await realtimeStore.enable({ silent: true, scope: 'chat' })
      isLoadingContacts.value = true
      contactsError.value = ''
      await loadSessionsForSelectedAccount()
      lastLoadedChatAccount = accountAtStart
    } catch (error) {
      contactsError.value = error?.message || '加载会话失败'
    } finally {
      isLoadingContacts.value = false
    }

    if (accountAtStart !== String(selectedAccount.value || '').trim()) {
      accountChangeQueued = true
      return
    }

    logChatBootstrap('accountChange:applyRouteSelection:start', {
      selectedAccount: selectedAccount.value,
      contactCount: contacts.value.length
    })
    await applyRouteSelection({
      reason: 'account-change',
      fallbackToFirstWhenMissing: true
    })
    logChatBootstrap('accountChange:end', {
      selectedAccount: selectedAccount.value,
      selectedUsername: selectedContact.value?.username || '',
      contactCount: contacts.value.length
    })
  } finally {
    accountChangeInProgress = false
    if (accountChangeQueued && !accountChangeDisposed) {
      accountChangeQueued = false
      void onAccountChange().catch((error) => {
        contactsError.value = error?.message || '加载会话失败'
      })
    } else if (accountChangeDisposed) {
      accountChangeQueued = false
    }
  }
}

const onGlobalClick = (event) => {
  if (contextMenu.value.visible) closeContextMenu()
  if (searchState.messageSearchSenderDropdownOpen.value) {
    const element = searchState.messageSearchSenderDropdownRef.value
    const target = event?.target
    if (element && target && !element.contains(target)) {
      searchState.closeMessageSearchSenderDropdown()
    }
  }
}

const onGlobalKeyDown = (event) => {
  if (!process.client) return

  const key = String(event?.key || '')
  const lower = key.toLowerCase()

  if ((event.ctrlKey || event.metaKey) && lower === 'k') {
    event.preventDefault()
    openUnifiedSearch()
    return
  }

  if ((event.ctrlKey || event.metaKey) && lower === 'f') {
    event.preventDefault()
    void openChatMessageSearch()
    return
  }

  if (previewImageUrl.value) {
    if (key === 'ArrowLeft' || key === 'ArrowUp') {
      event.preventDefault()
      showPrevPreviewImage()
      return
    }
    if (key === 'ArrowRight' || key === 'ArrowDown') {
      event.preventDefault()
      showNextPreviewImage()
      return
    }
  }

  if (key === 'Escape') {
    if (contextMenu.value.visible) closeContextMenu()
    if (previewImageUrl.value) closeImagePreview()
    if (previewVideoUrl.value) closeVideoPreview()
    if (Array.isArray(floatingWindows.value) && floatingWindows.value.length) closeTopFloatingWindow()
    if (chatHistoryModalVisible.value) closeChatHistoryModal()
    if (contactProfileCardOpen.value) {
      clearContactProfileHoverHideTimer()
      closeContactProfileCard()
    }
    if (searchState.messageSearchSenderDropdownOpen.value) searchState.closeMessageSearchSenderDropdown()
    if (searchState.messageSearchOpen.value) searchState.closeMessageSearch()
    if (searchState.timeSidebarOpen.value) searchState.closeTimeSidebar()
    if (voiceSidebarOpen.value) closeVoiceSidebar()
    groupMembersSidebarOpen.value = false
    if (searchContext.value?.active) exitSearchContext()
  }
}

const RESUME_MEDIA_REFRESH_MIN_INTERVAL_MS = 1200
const RESUME_MEDIA_REFRESH_MIN_HIDDEN_MS = 30 * 1000

let lastResumeMediaRefreshAt = 0
let lastPageHiddenAt = 0

const hasLoadedConversationMedia = () => {
  const list = Array.isArray(messages.value) ? messages.value : []
  return list.some((message) => {
    return !!(
      String(message?.imageUrl || '').trim()
      || String(message?.videoThumbUrl || '').trim()
      || String(message?.quoteImageUrl || '').trim()
    )
  })
}

const maybeRefreshMediaOnResume = () => {
  if (!process.client) return
  if (!selectedContact.value?.username) return
  if (searchContext.value?.active) return
  if (!hasLoadedConversationMedia()) return

  const hiddenDuration = lastPageHiddenAt > 0 ? (Date.now() - lastPageHiddenAt) : 0
  if (hiddenDuration < RESUME_MEDIA_REFRESH_MIN_HIDDEN_MS) return

  const now = Date.now()
  if ((now - lastResumeMediaRefreshAt) < RESUME_MEDIA_REFRESH_MIN_INTERVAL_MS) return
  lastResumeMediaRefreshAt = now
  lastPageHiddenAt = 0
  void refreshCurrentMessageMedia()
}

const onWindowFocus = () => {
  maybeRefreshMediaOnResume()
  if (realtimeEnabled.value) {
    queueRealtimeRefresh()
    queueRealtimeSessionsRefresh()
  }
}

const onVisibilityChange = () => {
  if (document.visibilityState === 'hidden') {
    lastPageHiddenAt = Date.now()
    return
  }
  if (document.visibilityState !== 'visible') return
  lastPageHiddenAt = 0
  maybeRefreshMediaOnResume()
  if (realtimeEnabled.value) {
    queueRealtimeRefresh()
    queueRealtimeSessionsRefresh()
  }
}

onMounted(async () => {
  if (!process.client) return

  window.addEventListener(PROJECT_VOICE_TRANSCRIPTS_INVALIDATED_EVENT, onProjectVoiceTranscriptsInvalidated)
  await resolveDesktopDebugEnabled()
  logChatBootstrap('route mount start', {
    requestedUsername: routeUsername.value,
    selectedAccount: selectedAccount.value,
    desktopShell: isDesktopShell()
  })

  document.addEventListener('click', onGlobalClick)
  document.addEventListener('keydown', onGlobalKeyDown)
  document.addEventListener('mousemove', onFloatingWindowMouseMove)
  document.addEventListener('mouseup', onFloatingWindowMouseUp)
  document.addEventListener('touchmove', onFloatingWindowMouseMove)
  document.addEventListener('touchend', onFloatingWindowMouseUp)
  document.addEventListener('touchcancel', onFloatingWindowMouseUp)
  window.addEventListener('focus', onWindowFocus)
  document.addEventListener('visibilitychange', onVisibilityChange)

  logChatBootstrap('loadContacts:start', {
    selectedAccount: selectedAccount.value
  })
  accountBootstrapInProgress = true
  try {
    await chatAccounts.ensureLoaded()
    // Fire realtime activation in parallel with initial contact list fetch to eliminate serial waterfall
    const realtimePromise = realtimeStore.enable({ silent: true, scope: 'chat' }).catch(() => {})
    await loadContacts()
    lastLoadedChatAccount = String(selectedAccount.value || '').trim()
    void realtimePromise
  } finally {
    accountBootstrapInProgress = false
  }
  logChatBootstrap('loadContacts:end', {
    selectedAccount: selectedAccount.value,
    contactCount: contacts.value.length
  })

  const deferInitialConversationBoot = isDesktopShell()
  await waitForNextPaint()
  logChatBootstrap('first render completion', {
    contactCount: contacts.value.length,
    deferInitialConversationBoot
  })

  logChatBootstrap('applyRouteSelection:start', {
    requestedUsername: routeUsername.value,
    deferLoadMessages: deferInitialConversationBoot
  })
  await applyRouteSelection({
    deferLoadMessages: deferInitialConversationBoot,
    reason: deferInitialConversationBoot ? 'initial-route-post-paint' : 'initial-route'
  })
  logChatBootstrap('applyRouteSelection:end', {
    selectedUsername: selectedContact.value?.username || '',
    requestedUsername: routeUsername.value
  })

})

onUnmounted(() => {
  if (!process.client) return

  accountChangeDisposed = true
  accountChangeQueued = false

  document.removeEventListener('click', onGlobalClick)
  document.removeEventListener('keydown', onGlobalKeyDown)
  document.removeEventListener('mousemove', onFloatingWindowMouseMove)
  document.removeEventListener('mouseup', onFloatingWindowMouseUp)
  document.removeEventListener('touchmove', onFloatingWindowMouseMove)
  document.removeEventListener('touchend', onFloatingWindowMouseUp)
  document.removeEventListener('touchcancel', onFloatingWindowMouseUp)
  window.removeEventListener('focus', onWindowFocus)
  window.removeEventListener(PROJECT_VOICE_TRANSCRIPTS_INVALIDATED_EVENT, onProjectVoiceTranscriptsInvalidated)
  document.removeEventListener('visibilitychange', onVisibilityChange)

  if (locateServerIdTimer) clearTimeout(locateServerIdTimer)
  locateServerIdTimer = null
  cancelQueuedRealtimeSessionsRefresh()
  stopVoiceBatchPolling()
  void realtimeStore.disable({ silent: true })
  stopSessionListResize()
  stopExportPolling()
})

watch(realtimeMessageEventSeq, (next, previous) => {
  if (!process.client || document.visibilityState === 'hidden') return
  if (next === previous) return
  if (accountBootstrapInProgress || accountChangeInProgress) return
  const event = realtimeMessageEvent.value
  const username = String(
    event?.username
    || event?.message?.username
    || event?.message?.chatUsername
    || event?.message?.sessionId
    || ''
  ).trim()
  const selectedUsername = String(selectedContact.value?.username || '').trim()
  if (username && username === selectedUsername) void applyRealtimeMessage(event)
  queueRealtimeSessionsRefresh()
})

watch(realtimeChangeSeq, (next, previous) => {
  if (!process.client || document.visibilityState === 'hidden') return
  if (next === previous || realtimeMessageEvent.value?.type !== 'conversation_updated') return
  if (accountBootstrapInProgress || accountChangeInProgress) return
  queueRealtimeSessionsRefresh()
})

watch(realtimeToggleSeq, async () => {
  const action = String(realtimeLastToggleAction.value || '')
  if (action === 'enabled') {
    await refreshSessionsForSelectedAccount({ sourceOverride: 'auto' })
    if (selectedContact.value?.username) {
      await refreshSelectedMessages()
    }
    return
  }

  if (action === 'disabled') {
    await refreshSessionsForSelectedAccount({ sourceOverride: 'auto' })
    if (selectedContact.value?.username) {
      await refreshSelectedMessages()
    }
  }
})

watch(
  () => selectedContact.value?.username,
  (username) => {
    realtimeStore.setPriorityUsername(username || '')
    void loadGroupAnnouncement(username)
  }
)

watch(messageTypeFilter, async (next, prev) => {
  if (String(next || '') === String(prev || '')) return
  if (!selectedContact.value?.username) return
  await refreshSelectedMessages()
})

watch(
  selectedAccount,
  async (next, prev) => {
    if (!process.client) return
    if (accountBootstrapInProgress) return
    if (String(next || '') === String(prev || '')) return
    await onAccountChange()
    if (voiceSidebarOpen.value) await refreshVoicePanel()
  }
)

const isChatPageActive = ref(true)

onActivated(async () => {
  if (!process.client) return
  if (isChatPageActive.value) return
  isChatPageActive.value = true
  document.addEventListener('click', onGlobalClick)
  document.addEventListener('keydown', onGlobalKeyDown)
  document.addEventListener('mousemove', onFloatingWindowMouseMove)
  document.addEventListener('mouseup', onFloatingWindowMouseUp)
  document.addEventListener('touchmove', onFloatingWindowMouseMove)
  document.addEventListener('touchend', onFloatingWindowMouseUp)
  document.addEventListener('touchcancel', onFloatingWindowMouseUp)
  window.addEventListener('focus', onWindowFocus)
  document.addEventListener('visibilitychange', onVisibilityChange)
  // Wait for DOM re-attachment before scrolling/locating anchors so container measurements are valid.
  await nextTick()
  if (!isChatPageActive.value) return
  const currentAcc = String(selectedAccount.value || '').trim()
  if (currentAcc && lastLoadedChatAccount !== currentAcc && !accountBootstrapInProgress && !accountChangeInProgress) {
    logChatBootstrap('keepalive-activate:account-sync', {
      fromAccount: lastLoadedChatAccount,
      toAccount: currentAcc
    })
    await onAccountChange()
  }
  const hasPendingLocate = Boolean(chatLocateTarget.value?.username && chatLocateTarget.value?.anchorId)
  const hasPendingAiNav = Boolean(aiNavigation.value)
  if (hasPendingAiNav) {
    void consumeAiNavigation()
  }
  if (hasPendingLocate) {
    void consumeChatLocateNavigation()
  }
  // Skip default route-based latest-page reload when an explicit anchor jump is pending,
  // otherwise selectContact() overwrites the located historical anchor context.
  if (!hasPendingLocate && !hasPendingAiNav && routeUsername.value && routeUsername.value !== selectedContact.value?.username && contacts.value.length) {
    void applyRouteSelection({ reason: 'keepalive-activate' })
  }
})

onDeactivated(() => {
  if (!process.client) return
  isChatPageActive.value = false
  document.removeEventListener('click', onGlobalClick)
  document.removeEventListener('keydown', onGlobalKeyDown)
  document.removeEventListener('mousemove', onFloatingWindowMouseMove)
  document.removeEventListener('mouseup', onFloatingWindowMouseUp)
  document.removeEventListener('touchmove', onFloatingWindowMouseMove)
  document.removeEventListener('touchend', onFloatingWindowMouseUp)
  document.removeEventListener('touchcancel', onFloatingWindowMouseUp)
  window.removeEventListener('focus', onWindowFocus)
  document.removeEventListener('visibilitychange', onVisibilityChange)
})

watch(
  routeUsername,
  async (next, prev) => {
    if (!process.client || !isChatPageActive.value) return
    if (isLoadingContacts.value) return
    if (!contacts.value.length) return
    logChatBootstrap('routeUsername:change', {
      previousUsername: prev || '',
      nextUsername: next || ''
    })
    await applyRouteSelection({
      reason: 'route-watch'
    })
  }
)

const aiSidebarOpen = ref(false)
const groupMembersSidebarOpen = ref(false)
const revokeSidebarOpen = ref(false)
const revokeSessionInterceptedCount = ref(0)
let revokeCountSeq = 0

const refreshRevokeSessionCount = async () => {
  const acc = String(selectedAccount.value || '').trim()
  const u = String(selectedContact.value?.username || '').trim()
  if (!acc || !u) {
    revokeSessionInterceptedCount.value = 0
    return
  }
  const seq = ++revokeCountSeq
  try {
    const res = await api.getAntiRevokeSessionCount(acc, u)
    if (seq !== revokeCountSeq) return
    revokeSessionInterceptedCount.value = Number(res?.interceptedCount || 0)
  } catch {
    if (seq === revokeCountSeq) revokeSessionInterceptedCount.value = 0
  }
}

const toggleRevokeSidebar = () => {
  if (revokeSidebarOpen.value) {
    revokeSidebarOpen.value = false
    return
  }
  if (!selectedContact.value) return
  aiSidebarOpen.value = false
  groupMembersSidebarOpen.value = false
  closeVoiceSidebar()
  messageState.closeResourceSidebar()
  searchState.closeMessageSearch('revoke')
  searchState.closeTimeSidebar()
  revokeSidebarOpen.value = true
}

const toggleGroupMembersSidebar = () => {
  if (groupMembersSidebarOpen.value) {
    groupMembersSidebarOpen.value = false
    return
  }
  if (!selectedContact.value?.isGroup) return
  aiSidebarOpen.value = false
  revokeSidebarOpen.value = false
  closeVoiceSidebar()
  messageState.closeResourceSidebar()
  searchState.closeMessageSearch('group-members')
  searchState.closeTimeSidebar()
  groupMembersSidebarOpen.value = true
}
watch([selectedAccount, () => selectedContact.value?.username], () => {
  groupMembersSidebarOpen.value = false
  revokeSidebarOpen.value = false
  void refreshRevokeSessionCount()
}, { immediate: true })
watch([
  aiSidebarOpen,
  voiceSidebarOpen,
  messageState.resourceSidebarOpen,
  searchState.messageSearchOpen,
  searchState.timeSidebarOpen
], (opened) => {
  if (opened.some(Boolean)) {
    groupMembersSidebarOpen.value = false
    revokeSidebarOpen.value = false
  }
})
const aiFocusTaskId = ref('')
watch(selectedAccount, () => { aiFocusTaskId.value = '' })
const aiNavigation = useState('ai-navigation-target', () => null)
const aiDiagnosticApi = useAiApi()
const toggleAiSidebar = () => {
  aiSidebarOpen.value = !aiSidebarOpen.value
  if (aiSidebarOpen.value) {
    closeVoiceSidebar()
    messageState.closeResourceSidebar()
    searchState.closeMessageSearch('ai-panel')
    searchState.closeTimeSidebar()
  }
}
const diagnoseAiSource = async (source, operation) => {
  const started = Date.now()
  try {
    const result = await operation()
    aiDiagnosticApi.diagnostic(result === false ? 'source.failed' : 'source.ready', { component: 'source', source_id: source.source, duration_ms: Date.now() - started })
    return result
  } catch (error) {
    aiDiagnosticApi.diagnostic('source.failed', { component: 'source', source_id: source.source, duration_ms: Date.now() - started, trace_id: error?.trace_id, diagnostic_id: error?.diagnostic_id })
    throw error
  }
}
const prepareAiSource = source => diagnoseAiSource(source, () => searchState.prepareAnchorContext({ targetUsername: source.username, anchorId: source.anchor }))
const locateAiSource = source => diagnoseAiSource(source, () => searchState.locateByAnchorId({ targetUsername: source.username, anchorId: source.anchor, kind: 'ai', label: 'AI 消息来源', throwOnError: true }))
const consumeAiNavigation = async () => {
  const target = aiNavigation.value
  if (!target) return
  aiDiagnosticApi.diagnostic('navigation.started', { task_id: target.task_id, component: 'notification' })
  try {
  await chatAccounts.ensureLoaded()
  if (target.account !== selectedAccount.value) chatAccounts.setSelectedAccount(target.account)
  await nextTick()
  // 等待现有账号切换流程结束，防止定位结果被初始会话加载覆盖。
  for (let i = 0; i < 100 && (accountBootstrapInProgress || accountChangeInProgress); i++) await new Promise(resolve => setTimeout(resolve, 100))
  if (aiNavigation.value !== target) { aiDiagnosticApi.diagnostic('response.stale', { task_id: target.task_id, component: 'notification' }); return }
  aiSidebarOpen.value = true
  aiFocusTaskId.value = target.task_id || ''
  if (target.username && target.anchor) await locateAiSource(target)
  aiNavigation.value = null
  aiDiagnosticApi.diagnostic('navigation.finished', { task_id: target.task_id, component: 'notification' })
  } catch {
    aiDiagnosticApi.diagnostic('navigation.failed', { task_id: target.task_id, component: 'notification' })
  }
}
watch(aiNavigation, () => {
  if (!isChatPageActive.value) return
  void consumeAiNavigation()
})
onMounted(() => { void consumeAiNavigation() })

const chatLocateTarget = useState('chat-locate-target', () => null)
const consumeChatLocateNavigation = async () => {
  const target = chatLocateTarget.value
  if (!target || !target.username || !target.anchorId) return
  try {
    await chatAccounts.ensureLoaded()
    if (target.account && target.account !== selectedAccount.value) {
      chatAccounts.setSelectedAccount(target.account)
    }
    await nextTick()
    for (let i = 0; i < 100 && (accountBootstrapInProgress || accountChangeInProgress || isLoadingContacts.value); i++) {
      await new Promise(resolve => setTimeout(resolve, 100))
    }
    if (chatLocateTarget.value !== target) return
    await searchState.locateByAnchorId({
      targetUsername: target.username,
      anchorId: target.anchorId,
      kind: 'revoke',
      label: target.label || '防撤回定位'
    })
  } catch {}
  finally {
    if (chatLocateTarget.value === target) chatLocateTarget.value = null
  }
}
watch(chatLocateTarget, () => {
  if (!isChatPageActive.value) return
  void consumeChatLocateNavigation()
})
onMounted(() => { void consumeChatLocateNavigation() })

const composerInsertSignal = ref(null)
const handleInsertDraft = (text) => {
  composerInsertSignal.value = { text: String(text || ''), seq: Date.now() }
}

const chatState = {
  groupMembersSidebarOpen,
  toggleGroupMembersSidebar,
  revokeSidebarOpen,
  toggleRevokeSidebar,
  revokeSessionInterceptedCount,
  aiSidebarOpen,
  toggleAiSidebar,
  replyDraftOpen,
  toggleReplyDraft,
  composerInsertSignal,
  chatAccounts,
  selectedAccount,
  availableAccounts,
  contacts,
  selectedContact,
  searchContext,
  filteredContacts,
  searchQuery,
  showSearchAccountSwitcher,
  isLoadingContacts,
  contactsError,
  sessionListWidth,
  sessionListResizing,
  onSessionListResizerPointerDown,
  resetSessionListWidth,
  selectContact,
  onAccountChange,
  privacyMode,
  parseTextWithEmoji,
  formatMessageFullTime,
  highlightKeyword,
  formatCount: formatSearchCount,
  formatTransferAmount,
  getChatHistoryPreviewLines,
  getRedPacketText,
  getTransferTitle,
  isTransferOverdue,
  isTransferReturned,
  ...messageState,
  ...searchState,
  ...exportState,
  ...editingState,
  ...historyState,
  groupAnnouncement,
  groupAnnouncementOpen,
  openGroupAnnouncement,
  closeGroupAnnouncement,
  voiceSidebarOpen,
  voicePanelBusy,
  voicePanelError,
  voiceBatchJob,
  voiceBatchConcurrency,
  openVoiceSidebar,
  closeVoiceSidebar,
  toggleVoiceSidebar,
  refreshVoicePanel,
  setVoicePanelDevice,
  setVoicePanelModel,
  setVoiceBatchConcurrency,
  startVoiceBatch,
  fetchVoiceBatchFailures,
  getVoiceBatchFailuresCsvUrl,
  cancelVoiceBatch,
  openVoiceModelSettings,
  toggleResourceSidebar: toggleChatResourceSidebar,
  toggleMessageSearch: toggleChatMessageSearch,
  openMessageSearch: openChatMessageSearch,
  openUnifiedSearch,
  toggleTimeSidebar: toggleChatTimeSidebar
}
</script>
