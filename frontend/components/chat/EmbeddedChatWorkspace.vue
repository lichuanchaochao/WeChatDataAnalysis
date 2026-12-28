<template>
  <div class="chat-page-shell relative h-full w-full min-h-0 min-w-0 flex overflow-hidden">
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
    <ChatAgentPanel
      v-if="aiSidebarOpen"
      :account="selectedAccount"
      :contact="selectedContact"
      :contacts="contacts"
      :focus-task-id="''"
      :locate-source="locateAiSource"
      :prepare-source="prepareAiSource"
      :profile-state="chatState"
      @close="aiSidebarOpen = false"
    />
    <AiReplyDraftDrawer
      :open="replyDraftOpen"
      :account="selectedAccount"
      :contact="selectedContact"
      @close="replyDraftOpen = false"
      @insert-draft="handleInsertDraft"
    />
    <ChatOverlays :state="chatState" />
  </div>
</template>

<script setup>
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'

import ConversationPane from '~/components/chat/ConversationPane.vue'
import ResourceSidebar from '~/components/chat/ResourceSidebar.vue'
import VoiceTranscriptionSidebar from '~/components/chat/VoiceTranscriptionSidebar.vue'
import GroupMembersSidebar from '~/components/chat/GroupMembersSidebar.vue'
import RevokeMessagesSidebar from '~/components/chat/RevokeMessagesSidebar.vue'
import ChatAgentPanel from '~/components/chat/ChatAgentPanel.vue'
import AiReplyDraftDrawer from '~/components/chat/AiReplyDraftDrawer.vue'
import ChatOverlays from '~/components/chat/ChatOverlays.vue'
import { useApi } from '~/composables/useApi'
import { createEmptySearchContext, useChatSearch } from '~/composables/chat/useChatSearch'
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
import { useChatAccountsStore } from '~/stores/chatAccounts'
import { useChatRealtimeStore } from '~/stores/chatRealtime'
import { usePrivacyStore } from '~/stores/privacy'

const props = defineProps({
  account: { type: String, default: '' },
  username: { type: String, default: '' },
  displayName: { type: String, default: '' },
  avatar: { type: String, default: '' },
  isGroup: { type: Boolean, default: null },
  hidePersonaButton: { type: Boolean, default: false },
})

const api = useApi()
const apiBase = useApiBase()
const { openDialog: openSettingsDialog } = useSettingsDialog()

const privacyStore = usePrivacyStore()
privacyStore.init()
const { privacyMode } = storeToRefs(privacyStore)

const chatAccounts = useChatAccountsStore()
const realtimeStore = useChatRealtimeStore()
const { enabled: realtimeEnabled } = storeToRefs(realtimeStore)

const selectedAccount = computed(() => String(props.account || chatAccounts.selectedAccount || '').trim())
const availableAccounts = computed(() => chatAccounts.accounts || [])
const contacts = ref([])
const selectedContact = ref(null)
const searchQuery = ref('')
const filteredContacts = computed(() => contacts.value)
const isLoadingContacts = ref(false)
const contactsError = ref('')
const showSearchAccountSwitcher = ref(false)
const searchContext = ref(createEmptySearchContext())

const buildContact = ({ username, name = '', avatar = '', isGroup = null } = {}) => {
  const u = String(username || '').trim()
  if (!u) return null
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
    isTop: false,
  }
}

const messageState = useChatMessages({
  api,
  apiBase,
  selectedAccount,
  selectedContact,
  realtimeEnabled,
  privacyMode,
  searchContext,
})

const {
  allMessages,
  messagesMeta,
  messages,
  hasMoreMessages,
  isLoadingMessages,
  messageContainerRef,
  messagePageSize,
  highlightServerIdStr,
  highlightMessageId,
  normalizeMessage,
  updateJumpToBottomState,
  flashMessage,
  scrollToMessageId,
  openImagePreview,
  openVideoPreview,
  loadMessages,
  loadMoreMessages,
} = messageState

const groupAnnouncement = ref('')
const groupAnnouncementOpen = ref(false)
let groupAnnouncementSeq = 0

const loadGroupAnnouncement = async (username) => {
  const seq = ++groupAnnouncementSeq
  const acc = selectedAccount.value
  const target = String(username || '').trim()
  groupAnnouncement.value = ''
  groupAnnouncementOpen.value = false
  if (!acc || !target.endsWith('@chatroom')) return
  try {
    const response = await api.getChatContactProfile({ account: acc, username: target, source: 'auto' })
    if (seq !== groupAnnouncementSeq || acc !== selectedAccount.value || target !== selectedContact.value?.username) return
    groupAnnouncement.value = String(response?.contact?.announcement || '').trim()
  } catch {}
}

const openGroupAnnouncement = () => {
  if (groupAnnouncement.value) groupAnnouncementOpen.value = true
}
const closeGroupAnnouncement = () => {
  groupAnnouncementOpen.value = false
}

const selectContact = async (contact) => {
  if (!contact?.username) {
    selectedContact.value = null
    return
  }
  selectedContact.value = contact
  contacts.value = [contact]
  searchContext.value = createEmptySearchContext()
  void loadGroupAnnouncement(contact.username)
  await loadMessages({ username: contact.username, reset: true })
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
  loadMoreMessages,
})

let locateServerIdTimer = null
const locateMessageByServerId = async (serverIdStr) => {
  if (!process.client) return false
  const target = String(serverIdStr || '').trim()
  if (!target || !selectedContact.value) return false
  for (let i = 0; i < 30; i++) {
    const list = messages.value || []
    const found = list.find((m) => String(m?.serverIdStr || m?.serverId || '').trim() === target)
    if (found) {
      await nextTick()
      const el = messageContainerRef.value?.querySelector?.(`[data-server-id="${target}"]`)
      if (el && typeof el.scrollIntoView === 'function') el.scrollIntoView({ block: 'center', behavior: 'smooth' })
      highlightServerIdStr.value = target
      if (locateServerIdTimer) clearTimeout(locateServerIdTimer)
      locateServerIdTimer = setTimeout(() => { highlightServerIdStr.value = ''; locateServerIdTimer = null }, 1800)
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
  privacyMode,
})

const historyState = useChatHistoryWindows({
  api,
  apiBase,
  selectedAccount,
  selectedContact,
  openImagePreview,
  openVideoPreview,
})

const editingState = useChatEditing({
  api,
  selectedAccount,
  selectedContact,
  locateMessageByServerId,
})

// Right-side tool sidebars
const aiSidebarOpen = ref(false)
const replyDraftOpen = ref(false)
const groupMembersSidebarOpen = ref(false)
const voiceSidebarOpen = ref(false)
const voicePanelBusy = ref(false)
const voicePanelError = ref('')
const voiceBatchJob = ref(null)
const voiceBatchConcurrency = ref(0)

const closeVoiceSidebar = () => { voiceSidebarOpen.value = false }
const refreshVoicePanel = async () => {
  const acc = selectedAccount.value
  if (!acc) return
  voicePanelBusy.value = true
  voicePanelError.value = ''
  try {
    await messageState.refreshVoiceTranscriptionStatus({ force: true })
    if (typeof api.getLatestVoiceTranscriptionBatch === 'function') {
      const res = await api.getLatestVoiceTranscriptionBatch(acc)
      voiceBatchJob.value = res?.job || null
    }
  } catch (e) {
    voicePanelError.value = e?.message || '刷新语音转文字状态失败'
  } finally {
    voicePanelBusy.value = false
  }
}

const openVoiceSidebar = async () => {
  aiSidebarOpen.value = false
  replyDraftOpen.value = false
  groupMembersSidebarOpen.value = false
  messageState.closeResourceSidebar()
  searchState.closeMessageSearch('voice')
  searchState.closeTimeSidebar()
  voiceSidebarOpen.value = true
  await refreshVoicePanel()
}

const toggleVoiceSidebar = () => {
  if (voiceSidebarOpen.value) closeVoiceSidebar()
  else void openVoiceSidebar()
}

const setVoicePanelDevice = async (device) => {
  try {
    await api.setVoiceTranscriptionDevice(device)
    await refreshVoicePanel()
  } catch (e) {
    voicePanelError.value = e?.message || '切换推理设备失败'
  }
}

const setVoicePanelModel = async (model) => {
  try {
    await api.setVoiceTranscriptionModel(model)
    await refreshVoicePanel()
  } catch (e) {
    voicePanelError.value = e?.message || '切换模型失败'
  }
}

const setVoiceBatchConcurrency = (val) => {
  voiceBatchConcurrency.value = Math.max(0, Number(val || 0))
}

const startVoiceBatch = async (opts = {}) => {
  const acc = selectedAccount.value
  if (!acc) return
  voicePanelBusy.value = true
  voicePanelError.value = ''
  try {
    const res = await api.startVoiceTranscriptionBatch({
      account: acc,
      concurrency: voiceBatchConcurrency.value || 0,
      ...opts,
    })
    voiceBatchJob.value = res?.job || null
  } catch (e) {
    voicePanelError.value = e?.message || '启动批量转写失败'
  } finally {
    voicePanelBusy.value = false
  }
}

const fetchVoiceBatchFailures = async (jobId, page = 1, pageSize = 50, category = '') => {
  return await api.getVoiceTranscriptionBatchFailures(jobId, page, pageSize, category)
}

const getVoiceBatchFailuresCsvUrl = (jobId, category = '') => {
  return api.getVoiceTranscriptionBatchFailuresCsvUrl(jobId, category)
}

const cancelVoiceBatch = async () => {
  const jid = voiceBatchJob.value?.jobId || voiceBatchJob.value?.id
  if (!jid) return
  try {
    await api.cancelVoiceTranscriptionBatch(jid)
    await refreshVoicePanel()
  } catch {}
}

const openVoiceModelSettings = () => {
  openSettingsDialog('voice')
}

const toggleAiSidebar = () => {
  aiSidebarOpen.value = !aiSidebarOpen.value
  if (aiSidebarOpen.value) {
    replyDraftOpen.value = false
    groupMembersSidebarOpen.value = false
    revokeSidebarOpen.value = false
    closeVoiceSidebar()
    messageState.closeResourceSidebar()
    searchState.closeMessageSearch('ai')
    searchState.closeTimeSidebar()
  }
}

const toggleReplyDraft = () => {
  replyDraftOpen.value = !replyDraftOpen.value
  if (replyDraftOpen.value) {
    aiSidebarOpen.value = false
    groupMembersSidebarOpen.value = false
    revokeSidebarOpen.value = false
    closeVoiceSidebar()
    messageState.closeResourceSidebar()
    searchState.closeMessageSearch('draft')
    searchState.closeTimeSidebar()
  }
}

const revokeSidebarOpen = ref(false)
const revokeSessionInterceptedCount = ref(0)
let revokeCountSeq = 0

const refreshRevokeSessionCount = async (acc, uname) => {
  if (!acc || !uname) {
    revokeSessionInterceptedCount.value = 0
    return
  }
  const seq = ++revokeCountSeq
  try {
    const res = await api.getAntiRevokeSessionCount(acc, uname)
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
  replyDraftOpen.value = false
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
  replyDraftOpen.value = false
  revokeSidebarOpen.value = false
  closeVoiceSidebar()
  messageState.closeResourceSidebar()
  searchState.closeMessageSearch('group-members')
  searchState.closeTimeSidebar()
  groupMembersSidebarOpen.value = true
}

const toggleChatResourceSidebar = () => {
  if (!messageState.resourceSidebarOpen.value) {
    aiSidebarOpen.value = false
    replyDraftOpen.value = false
    groupMembersSidebarOpen.value = false
    revokeSidebarOpen.value = false
    closeVoiceSidebar()
    searchState.closeMessageSearch('resource')
    searchState.closeTimeSidebar()
  }
  messageState.toggleResourceSidebar()
}

const toggleChatMessageSearch = () => {
  if (!searchState.messageSearchOpen.value) {
    aiSidebarOpen.value = false
    replyDraftOpen.value = false
    groupMembersSidebarOpen.value = false
    revokeSidebarOpen.value = false
    closeVoiceSidebar()
    messageState.closeResourceSidebar()
    searchState.closeTimeSidebar()
  }
  searchState.toggleMessageSearch()
}

const openChatMessageSearch = () => {
  aiSidebarOpen.value = false
  replyDraftOpen.value = false
  groupMembersSidebarOpen.value = false
  revokeSidebarOpen.value = false
  closeVoiceSidebar()
  messageState.closeResourceSidebar()
  searchState.closeTimeSidebar()
  searchState.openMessageSearch()
}

const toggleChatTimeSidebar = () => {
  if (!searchState.timeSidebarOpen.value) {
    aiSidebarOpen.value = false
    replyDraftOpen.value = false
    groupMembersSidebarOpen.value = false
    revokeSidebarOpen.value = false
    closeVoiceSidebar()
    messageState.closeResourceSidebar()
    searchState.closeMessageSearch('time')
  }
  searchState.toggleTimeSidebar()
}

const prepareAiSource = (source) => searchState.prepareAnchorContext({ targetUsername: source.username, anchorId: source.anchor })
const locateAiSource = (source) => searchState.locateByAnchorId({ targetUsername: source.username, anchorId: source.anchor, kind: 'ai', label: 'AI 消息来源', throwOnError: true })

const hidePersonaButton = computed(() => !!props.hidePersonaButton)

const composerInsertSignal = ref(null)
const handleInsertDraft = (text) => {
  composerInsertSignal.value = { text: String(text || ''), seq: Date.now() }
}

const chatState = {
  hidePersonaButton,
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
  selectContact,
  onAccountChange: () => {},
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
  openUnifiedSearch: () => {},
  toggleTimeSidebar: toggleChatTimeSidebar,
}

watch(
  () => [selectedAccount.value, props.username, props.displayName, props.avatar, props.isGroup],
  async ([acc, uname, name, avatar, isGrp]) => {
    const cleanAcc = String(acc || '').trim()
    const cleanUname = String(uname || '').trim()
    if (!cleanAcc || !cleanUname) {
      selectedContact.value = null
      return
    }
    const contact = buildContact({ username: cleanUname, name, avatar, isGroup: isGrp })
    if (!contact) return
    // Reset sidebars when switching target conversation
    groupMembersSidebarOpen.value = false
    revokeSidebarOpen.value = false
    void refreshRevokeSessionCount(cleanAcc, cleanUname)
    const isSame = selectedContact.value?.username === cleanUname && (allMessages.value?.[cleanUname]?.length > 0)
    selectedContact.value = contact
    contacts.value = [contact]
    if (!isSame) {
      searchContext.value = createEmptySearchContext()
      void loadGroupAnnouncement(cleanUname)
      await loadMessages({ username: cleanUname, reset: true })
    }
  },
  { immediate: true }
)

onUnmounted(() => {
  if (locateServerIdTimer) clearTimeout(locateServerIdTimer)
})
</script>
