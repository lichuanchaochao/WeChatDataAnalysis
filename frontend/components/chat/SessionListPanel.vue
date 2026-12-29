<template>
    <div
      class="session-list-panel border-r flex flex-col min-h-0 shrink-0 relative"
      data-testid="session-list-panel"
      :style="{ '--session-list-width': sessionListWidth + 'px' }"
    >
      <!-- 拖动调整会话列表宽度 -->
      <div
        class="session-list-resizer"
        :class="{ 'session-list-resizer-active': sessionListResizing }"
        title="拖动调整会话列表宽度"
        @pointerdown="onSessionListResizerPointerDown"
        @dblclick="resetSessionListWidth"
      />
      <!-- 聊天列表 -->
      <div class="h-full flex flex-col min-h-0">
        <!-- 搜索栏 -->
        <div class="session-list-search p-2.5 border-b">
          <div class="flex items-center gap-2">
            <div ref="searchInputWrapperRef" class="contact-search-wrapper flex-1">
              <svg class="contact-search-icon" fill="none" stroke="currentColor" viewBox="0 0 16 16">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5" d="M7.33333 12.6667C10.2789 12.6667 12.6667 10.2789 12.6667 7.33333C12.6667 4.38781 10.2789 2 7.33333 2C4.38781 2 2 4.38781 2 7.33333C2 10.2789 4.38781 12.6667 7.33333 12.6667Z" />
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5" d="M14 14L11.1 11.1" />
              </svg>
              <input
                type="text"
                placeholder="搜索联系人"
                v-model="searchQuery"
                class="contact-search-input"
                :class="{ 'privacy-blur': privacyMode }"
                @focus="openGeneralSearchPanel"
                @blur="scheduleCloseGeneralSearchPanel"
              >
              <button
                v-if="searchQuery"
                type="button"
                class="contact-search-clear"
                @click="searchQuery = ''"
              >
                <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12"/>
                </svg>
              </button>
            </div>
            <button
              type="button"
              class="shrink-0 h-7 px-2 rounded-md border border-[var(--app-border,#e5e7eb)] text-[11px] text-[var(--app-text-secondary,#666)] hover:text-[var(--app-accent,#07c160)] hover:border-[var(--app-accent,#07c160)] transition-colors flex items-center gap-1"
              title="全局跨会话搜索 (Ctrl+K)"
              @click="state?.openUnifiedSearch?.(searchQuery)"
            >
              <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z"/>
              </svg>
              <span>全局</span>
            </button>

            <select
              v-if="showSearchAccountSwitcher"
              v-model="selectedAccount"
              @change="onAccountChange"
              class="account-select"
            >
              <option v-if="!availableAccounts.length" disabled value="">{{ chatAccounts.loading ? '加载中...' : (chatAccounts.error || '无账号') }}</option>
              <option v-for="acc in availableAccounts" :key="acc" :value="acc">{{ acc }}</option>
            </select>
          </div>
          <!-- 会话快捷筛选（纯前端，零额外请求） -->
          <div class="mt-2 flex flex-wrap items-center gap-1" role="tablist" aria-label="快捷筛选会话">
            <button
              v-for="tab in sessionFilterTabs"
              :key="tab.key"
              type="button"
              role="tab"
              :aria-selected="sessionFilter === tab.key && !activeCollectionId"
              class="rounded-full px-2 py-0.5 text-[11px] transition"
              :class="sessionFilter === tab.key && !activeCollectionId
                ? 'bg-[var(--sx-brand-soft,#ecfdf3)] text-[var(--sx-brand-text,#047a3c)] font-medium border border-[var(--sx-brand-border,#b7ebcf)]'
                : 'text-[var(--session-list-meta,#6b7280)] border border-transparent hover:bg-[var(--session-list-item-hover,#eaeaea)]'"
              @click="activeCollectionId = ''; sessionFilter = tab.key"
            >
              {{ tab.label }}<span v-if="tab.count > 0" class="ml-0.5 tabular-nums opacity-75">{{ tab.count }}</span>
            </button>
            <button
              v-for="col in collections"
              :key="col.id"
              type="button"
              class="rounded-full px-2 py-0.5 text-[11px] transition"
              :class="activeCollectionId === col.id
                ? 'bg-[var(--sx-brand-soft,#ecfdf3)] text-[var(--sx-brand-text,#047a3c)] font-medium border border-[var(--sx-brand-border,#b7ebcf)]'
                : 'text-[var(--session-list-meta,#6b7280)] border border-transparent hover:bg-[var(--session-list-item-hover,#eaeaea)]'"
              :title="`分组：${col.name}（双击删除分组）`"
              @click="activeCollectionId = activeCollectionId === col.id ? '' : col.id; inFoldedFolder = false"
              @dblclick.stop="onDeleteCollection(col)"
            >
              #{{ col.name }}<span v-if="col.memberCount > 0" class="ml-0.5 tabular-nums opacity-75">{{ col.memberCount }}</span>
            </button>
            <button
              type="button"
              class="rounded-full border border-dashed border-[var(--app-border,#d1d5db)] px-2 py-0.5 text-[10px] text-[var(--session-list-meta,#6b7280)] hover:border-[var(--app-accent,#07c160)] hover:text-[var(--app-accent,#07c160)]"
              title="新建本地自定义分组"
              @click="onCreateCollection"
            >+ 分组</button>
          </div>
        </div>

        <!-- 联系人列表 -->
        <div class="session-list-scroll flex-1 overflow-y-auto min-h-0">
          <div v-if="isLoadingContacts" class="px-3 py-4 h-full overflow-hidden">
            <div v-for="i in 15" :key="i" class="flex h-[56px] items-center gap-2.5">
              <div class="h-9 w-9 shrink-0 rounded-md bg-gray-200 skeleton-pulse"></div>
              <div class="flex-1 space-y-2">
                <div class="h-3.5 bg-gray-200 rounded skeleton-pulse" :style="{ width: (60 + (i % 4) * 15) + 'px' }"></div>
                <div class="h-3 bg-gray-200 rounded skeleton-pulse" :style="{ width: (80 + (i % 3) * 20) + 'px' }"></div>
              </div>
            </div>
          </div>
          <ErrorNotice v-else-if="contactsError" :message="contactsError" compact class="session-list-status px-3 py-2 text-sm text-red-500" />
          <div v-else-if="contacts.length === 0" class="session-list-status px-3 py-2 text-sm">
            暂无会话
          </div>
          <div v-else-if="displayedSessionContacts.length === 0 && (!inFoldedFolder && foldedSessionCount === 0)" class="session-list-status px-3 py-4 text-center text-xs">
            当前筛选下暂无会话
          </div>
          <div v-else class="pb-4">
            <!-- 折叠文件夹顶部返回栏 -->
            <div
              v-if="inFoldedFolder"
              class="flex items-center justify-between gap-2 border-b px-3 py-2 text-xs"
              style="border-color: var(--session-list-item-border); background: var(--session-list-item-top-bg);"
            >
              <button
                type="button"
                class="inline-flex items-center gap-1 font-medium text-[var(--app-accent,#07c160)] hover:underline"
                @click="inFoldedFolder = false"
              >
                <svg class="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 19l-7-7 7-7"/></svg>
                <span>返回全部会话</span>
              </button>
              <span class="text-[11px] text-[var(--session-list-meta)]">折叠的聊天 ({{ foldedSessionCount }})</span>
            </div>

            <!-- 置顶聊天一键折叠开关（置顶数 >= 2 时显示） -->
            <button
              v-if="!inFoldedFolder && pinnedSessionCount >= 2"
              type="button"
              class="flex w-full items-center justify-between border-b px-3 py-1.5 text-[11px] transition hover:bg-[var(--session-list-item-hover)]"
              style="border-color: var(--session-list-item-border); background: var(--session-list-item-top-bg); color: var(--session-list-meta);"
              @click="togglePinnedCollapsed"
            >
              <span>置顶聊天 ({{ pinnedSessionCount }})</span>
              <span>{{ pinnedCollapsed ? '展开 ▼' : '折叠 ▲' }}</span>
            </button>

            <!-- 折叠的聊天入口行（主列表且存在折叠会话时显示） -->
            <div
              v-if="!inFoldedFolder && foldedSessionCount > 0"
              class="session-list-item flex h-[56px] cursor-pointer items-center px-3 transition-colors duration-150"
              @click="inFoldedFolder = true"
            >
              <div class="flex w-full min-w-0 items-center gap-2.5">
                <div class="session-list-avatar flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-[var(--app-surface-muted,#eaeaea)] text-[var(--session-list-meta,#6b7280)]">
                  <svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                    <path d="M3 7v10a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-6l-2-2H5a2 2 0 0 0-2 2Z" />
                  </svg>
                </div>
                <div class="min-w-0 flex-1">
                  <div class="flex items-center justify-between gap-2">
                    <h3 class="session-list-item-name truncate text-[14px] leading-5">折叠的聊天</h3>
                    <span class="rounded bg-[var(--app-surface-muted,#eaeaea)] px-1.5 py-0.5 text-[10px] leading-4 text-[var(--session-list-meta)]">{{ foldedSessionCount }} 个</span>
                  </div>
                  <p class="session-list-item-preview mt-0.5 truncate text-[12px] leading-5">{{ foldedPreviewText }}</p>
                </div>
              </div>
            </div>

            <div v-for="contact in displayedSessionContacts" :key="contact.id"
              class="session-list-item flex h-[56px] cursor-pointer items-center px-3 transition-colors duration-150"
              style="content-visibility: auto; contain-intrinsic-size: 0 56px;"
              :class="{
                'session-list-item--top': contact.isTop,
                'session-list-item--selected': selectedContact?.id === contact.id
              }"
              @click="selectContact(contact)"
              @contextmenu.prevent="openSessionContextMenu($event, contact)">
              <div class="flex w-full min-w-0 items-center gap-2.5">
                <!-- 联系人头像 -->
                <div class="relative flex-shrink-0" :class="{ 'privacy-blur': privacyMode }">
                  <div class="session-list-avatar h-9 w-9 overflow-hidden rounded-md bg-gray-300">
                    <div v-if="contact.avatar" class="w-full h-full">
                      <img :src="contact.avatar" :alt="contact.name" class="w-full h-full object-cover" loading="lazy" referrerpolicy="no-referrer" @error="onAvatarError($event, contact)">
                    </div>
                    <div v-else class="w-full h-full flex items-center justify-center text-white text-xs font-bold"
                      :style="{ backgroundColor: contact.avatarColor || '#4B5563' }">
                      {{ contact.name.charAt(0) }}
                    </div>
                  </div>
                  <span
                    v-if="contact.unreadCount > 0"
                    class="absolute -right-1 -top-1 z-10 h-2.5 w-2.5 rounded-full bg-[#ed4d4d]"
                  ></span>
                </div>
                
                <!-- 联系人信息 -->
                <div class="flex-1 min-w-0">
                  <div class="grid min-w-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-2">
                    <h3 class="session-list-item-name flex min-w-0 items-center gap-1.5 text-[14px] leading-5">
                      <span class="min-w-0 truncate" :class="{ 'privacy-blur': privacyMode }">{{ contact.name }}</span>
                      <span
                        v-if="contact.enterpriseName"
                        class="min-w-0 max-w-[8rem] truncate text-[12px] text-[#ff8000]"
                        :class="{ 'privacy-blur': privacyMode }"
                      >@{{ contact.enterpriseName }}</span>
                      <img
                        v-if="contact.isEnterpriseGroup"
                        src="/assets/images/wechat/wecom.png"
                        alt="企业微信群"
                        title="企业微信群"
                        class="h-4 w-4 shrink-0"
                      >
                    </h3>
                    <span
                      class="session-list-item-time max-w-[92px] truncate whitespace-nowrap text-[11px]"
                      :title="contact.lastMessageTime"
                    >{{ formatSessionListTime(contact.lastMessageTime) }}</span>
                  </div>
                  <p class="session-list-item-preview mt-0.5 truncate text-[12px] leading-5" :class="{ 'privacy-blur': privacyMode }">
                    <span
                      v-for="(seg, idx) in parseTextWithEmoji(
                        (contact.unreadCount > 0 ? `[${contact.unreadCount > 99 ? '99+' : contact.unreadCount}条] ` : '') +
                        String(contact.lastMessage || '')
                      )"
                      :key="idx"
                    >
                      <span v-if="seg.type === 'text'">{{ seg.content }}</span>
                      <img v-else :src="seg.emojiSrc" :alt="seg.content" class="inline-block w-[1.25em] h-[1.25em] align-text-bottom mx-px" />
                    </span>
                  </p>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 样式展示列表已移除 -->
    </div>

    <Teleport to="body">
      <div
        v-if="generalSearchPanelOpen"
        class="general-search-panel theme-scope fixed z-[140] overflow-hidden rounded-xl border border-[#e5e7eb] bg-white shadow-[0_18px_45px_rgba(15,23,42,0.16)]"
        :style="generalSearchPanelStyle"
        @mousedown.prevent
      >
        <div class="flex items-center justify-between gap-3 border-b border-[#f0f2f5] px-4 py-3">
          <div class="min-w-0">
            <div class="truncate text-[13px] font-semibold text-[#111827]">搜索相关记录</div>
          </div>
          <button
            type="button"
            class="shrink-0 rounded-md px-2 py-1 text-[12px] text-[#07C160] transition hover:bg-[#f0fdf4] disabled:opacity-60"
            :disabled="generalSearchLoading"
            @click="loadGeneralSearchRecords({ force: true })"
          >
            {{ generalSearchLoading ? '刷新中' : '刷新' }}
          </button>
        </div>

        <div class="flex gap-1 border-b border-[#f0f2f5] bg-[#fafafa] px-3 py-2">
          <button
            v-for="tab in generalSearchSourceTabs"
            :key="tab.key"
            type="button"
            class="flex min-w-0 items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[12px] font-medium transition"
            :class="generalSearchActiveSource === tab.key ? 'bg-white text-[#07C160] shadow-sm ring-1 ring-[#d9fbe6]' : 'text-[#6b7280] hover:bg-white hover:text-[#111827]'"
            @click="generalSearchActiveSource = tab.key"
          >
            <span>{{ tab.label }}</span>
            <span
              class="rounded-full px-1.5 py-0.5 text-[10px] tabular-nums"
              :class="generalSearchActiveSource === tab.key ? 'bg-[#ecfff5] text-[#047857]' : 'bg-[#f1f5f9] text-[#64748b]'"
            >
              {{ generalSearchSourceCounts[tab.key] || 0 }}
            </span>
          </button>
        </div>

        <div class="max-h-[340px] overflow-y-auto py-1">
          <div v-if="generalSearchLoading && !generalSearchRecords.length" class="px-4 py-4 text-[13px] text-[#6b7280]">
            正在读取搜索记录…
          </div>
          <ErrorNotice v-else-if="generalSearchError" :message="generalSearchError" compact class="px-4 py-3 text-[13px] leading-5 text-[#b91c1c]" />
          <div v-else-if="!filteredGeneralSearchRecords.length" class="px-4 py-4 text-[13px] text-[#6b7280]">
            暂无匹配记录
          </div>
          <template v-else>
            <button
              v-for="item in filteredGeneralSearchRecords"
              :key="`${item.source}-${item.keyword}-${item.timestamp}-${item.username || ''}`"
              type="button"
              class="grid w-full grid-cols-[minmax(0,1fr)_118px] items-center gap-3 px-4 py-2.5 text-left transition hover:bg-[#f7fdf9]"
              @click="selectGeneralSearchRecord(item)"
            >
              <span class="flex min-w-0 items-center gap-2">
                <span
                  v-if="isGeneralChatSearchRecord(item)"
                  class="flex h-8 w-8 shrink-0 items-center justify-center overflow-hidden rounded-md bg-[#e5e7eb] text-[12px] font-semibold text-white"
                  :style="{ backgroundColor: generalSearchAvatar(item) ? '#e5e7eb' : generalSearchAvatarColor(item) }"
                >
                  <img
                    v-if="generalSearchAvatar(item)"
                    :src="generalSearchAvatar(item)"
                    :alt="generalSearchAvatarAlt(item)"
                    class="h-full w-full object-cover"
                    loading="lazy"
                    referrerpolicy="no-referrer"
                    @error="onGeneralSearchAvatarError($event, item)"
                  >
                  <span v-else>{{ generalSearchAvatarFallback(item) }}</span>
                </span>
                <span class="min-w-0">
                  <span class="block truncate text-[13px] text-[#111827]">{{ item.keyword || '（空关键词）' }}</span>
                  <span
                    v-if="generalSearchSubtitle(item)"
                    class="mt-0.5 block truncate text-[11px] text-[#9ca3af]"
                    :title="generalSearchSubtitleTitle(item)"
                  >
                    {{ generalSearchSubtitle(item) }}
                  </span>
                </span>
              </span>
              <span class="shrink-0 text-right text-[11px] text-[#9ca3af]">{{ item.timeText || '—' }}</span>
            </button>
          </template>
        </div>
      </div>
    </Teleport>

    <!-- 会话右键折叠 & 分组菜单 -->
    <Teleport to="body">
      <div
        v-if="sessionMenu.open && sessionMenu.contact"
        class="fixed z-50 min-w-[152px] rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-bg,#fff)] py-1 shadow-lg text-xs text-[var(--app-text-primary,#1f2937)]"
        :style="{ left: `${sessionMenu.x}px`, top: `${sessionMenu.y}px` }"
        @click.stop
      >
        <button
          type="button"
          class="block w-full px-3 py-1.5 text-left hover:bg-[var(--app-list-hover,#f3f4f6)]"
          @click="openSessionPersona(sessionMenu.contact); closeSessionContextMenu()"
        >
          人物画像（建档 / 查看）
        </button>
        <div class="my-1 border-t border-[var(--app-border,#e5e7eb)]"></div>
        <button
          type="button"
          class="block w-full px-3 py-1.5 text-left hover:bg-[var(--app-list-hover,#f3f4f6)]"
          @click="toggleFoldSession(sessionMenu.contact); closeSessionContextMenu()"
        >
          {{ isSessionFolded(sessionMenu.contact) ? '取消折叠该聊天' : '折叠该聊天' }}
        </button>
        <div v-if="collections.length > 0" class="my-1 border-t border-[var(--app-border,#e5e7eb)]"></div>
        <button
          v-for="col in collections"
          :key="col.id"
          type="button"
          class="block w-full px-3 py-1.5 text-left hover:bg-[var(--app-list-hover,#f3f4f6)]"
          @click="toggleSessionInCollection(col, sessionMenu.contact); closeSessionContextMenu()"
        >
          {{ isContactInCollection(col, sessionMenu.contact) ? `✓ 移出「${col.name}」` : `+ 加入「${col.name}」` }}
        </button>
        <div class="my-1 border-t border-[var(--app-border,#e5e7eb)]"></div>
        <button
          type="button"
          class="block w-full px-3 py-1.5 text-left text-rose-600 hover:bg-rose-50"
          @click="openDeleteSessionModal(sessionMenu.contact); closeSessionContextMenu()"
        >
          删除记录
        </button>
      </div>
    </Teleport>

    <!-- 右键「删除记录」确认弹窗（含是否同时清空聊天信息勾选框，移入「更多 → 回收站」可随时恢复） -->
    <Teleport to="body">
      <div
        v-if="deleteSessionModal.open && deleteSessionModal.contact"
        class="fixed inset-0 z-[140] bg-black/40 flex items-center justify-center p-4"
        @mousedown.self="deleteSessionModal.open = false"
      >
        <div class="w-full max-w-md rounded-xl bg-[var(--app-surface,#fff)] border border-[var(--app-border,#e5e7eb)] shadow-xl p-5 flex flex-col gap-3.5 text-[var(--app-text-primary,#111)]">
          <h3 class="text-sm font-semibold">删除「{{ deleteSessionModal.contact.name || deleteSessionModal.contact.username }}」</h3>
          <p class="text-xs text-[var(--app-text-secondary,#555)] leading-5">
            删除后该会话将移入「更多 → 回收站」，绝不破坏原始微信数据，随时可恢复。
          </p>
          <label class="flex items-start gap-2 p-3 rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] cursor-pointer select-none">
            <input v-model="deleteSessionModal.clearMessages" type="checkbox" class="mt-0.5 accent-rose-600" />
            <div class="text-xs leading-5">
              <div class="font-medium">同时清空聊天信息</div>
              <div class="text-[11px] text-[var(--app-text-muted,#888)]">
                不勾选：仅从聊天界面隐藏该会话，不清空消息；勾选：隐藏会话并屏蔽其历史消息（在回收站仍可勾选恢复）。
              </div>
            </div>
          </label>
          <div class="flex justify-end gap-2 pt-1">
            <button type="button" class="px-3 py-1.5 rounded-md border border-[var(--app-border,#e5e7eb)] text-xs" @click="deleteSessionModal.open = false">取消</button>
            <button
              type="button"
              class="px-4 py-1.5 rounded-md bg-rose-600 text-white text-xs font-medium hover:brightness-95 disabled:opacity-50"
              :disabled="deleteSessionModal.submitting"
              @click="confirmDeleteSession"
            >
              {{ deleteSessionModal.submitting ? '删除中…' : '确认删除' }}
            </button>
          </div>
        </div>
      </div>
    </Teleport>
</template>

<script>
import { computed, defineComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useApi } from '~/composables/useApi'
import { invalidateChatSessionsCache } from '~/composables/chat/useChatSessions'
import { formatSessionListTime } from '~/lib/chat/formatters'

export default defineComponent({
  name: 'SessionListPanel',
  props: {
    state: { type: Object, required: true }
  },
  setup(props) {
    const api = useApi()
    const generalSearchPanelOpen = ref(false)
    const generalSearchLoading = ref(false)
    const generalSearchError = ref('')
    const generalSearchRecords = ref([])
    const generalSearchLoadedAccount = ref('')
    const generalSearchPanelStyle = ref({})
    const generalSearchBrokenAvatarKeys = ref(new Set())
    const searchInputWrapperRef = ref(null)
    let closePanelTimer = null

    const PANEL_MIN_WIDTH = 360
    const PANEL_WIDTH = 460
    const PANEL_MAX_WIDTH = 520
    const PANEL_VIEWPORT_MARGIN = 16
    const PANEL_GAP = 8
    const generalSearchActiveSource = ref('聊天搜索')
    const generalSearchSourceTabs = [
      { key: '聊天搜索', label: '聊天搜索' },
      { key: '品牌搜索', label: '品牌搜索' },
      { key: '网页搜索', label: '网页搜索' }
    ]

    const currentAccount = () => String(props.state?.selectedAccount?.value || '').trim()
    const normalizeUsername = (value) => String(value || '').trim().toLowerCase()
    const isUsefulResolvedName = (name, username) => {
      const n = String(name || '').trim()
      const u = String(username || '').trim()
      return !!n && (!u || n.toLowerCase() !== u.toLowerCase())
    }

    const contactByUsername = computed(() => {
      const out = new Map()
      for (const contact of Array.isArray(props.state?.contacts?.value) ? props.state.contacts.value : []) {
        const username = normalizeUsername(contact?.username || contact?.id)
        if (!username) continue
        out.set(username, contact)
      }
      return out
    })

    const updateGeneralSearchPanelPosition = () => {
      if (typeof window === 'undefined') return
      const anchorEl = searchInputWrapperRef.value
      if (!anchorEl || typeof anchorEl.getBoundingClientRect !== 'function') return

      const rect = anchorEl.getBoundingClientRect()
      const viewportWidth = Math.max(window.innerWidth || 0, 320)
      const maxUsableWidth = Math.max(viewportWidth - PANEL_VIEWPORT_MARGIN * 2, 280)
      const preferredWidth = Math.min(PANEL_WIDTH, PANEL_MAX_WIDTH, maxUsableWidth)
      const minWidth = Math.min(PANEL_MIN_WIDTH, maxUsableWidth)
      let width = Math.max(minWidth, preferredWidth)
      width = Math.min(width, maxUsableWidth)

      let left = rect.left
      const maxLeft = viewportWidth - PANEL_VIEWPORT_MARGIN - width
      if (left > maxLeft) {
        left = Math.max(PANEL_VIEWPORT_MARGIN, maxLeft)
      }

      generalSearchPanelStyle.value = {
        left: `${Math.round(left)}px`,
        top: `${Math.round(rect.bottom + PANEL_GAP)}px`,
        width: `${Math.round(width)}px`,
      }
    }

    const generalSearchSourceCounts = computed(() => {
      const out = {}
      for (const tab of generalSearchSourceTabs) out[tab.key] = 0
      for (const item of Array.isArray(generalSearchRecords.value) ? generalSearchRecords.value : []) {
        const source = String(item?.source || '')
        out[source] = (out[source] || 0) + 1
      }
      return out
    })

    const filteredGeneralSearchRecords = computed(() => {
      const keyword = String(props.state?.searchQuery?.value || '').trim().toLowerCase()
      const rows = Array.isArray(generalSearchRecords.value) ? generalSearchRecords.value : []
      const source = String(generalSearchActiveSource.value || '')
      const scopedRows = source ? rows.filter((item) => String(item?.source || '') === source) : rows
      if (!keyword) return scopedRows.slice(0, 12)
      return scopedRows
        .filter((item) => {
          const resolved = resolveGeneralSearchContact(item)
          const summary = item?.summaryText || item?.payloadSummary?.summaryText || ''
          const hay = `${item?.keyword || ''} ${item?.source || ''} ${item?.username || ''} ${resolved?.name || ''} ${summary}`.toLowerCase()
          return hay.includes(keyword)
        })
        .slice(0, 12)
    })

    const generalSearchBadgeClass = (source) => {
      if (source === '聊天搜索') return 'bg-[#eff6ff] text-[#1d4ed8]'
      if (source === '品牌搜索') return 'bg-[#fff7ed] text-[#c2410c]'
      return 'bg-[#f0fdf4] text-[#047857]'
    }

    const generalSearchSubtitle = (item) => {
      const source = String(item?.source || '')
      if (source === '聊天搜索') {
        const username = String(item?.username || '').trim()
        const resolved = resolveGeneralSearchContact(item)
        if (resolved?.hasResolvedName && resolved?.name) {
          return `${resolved.isGroup ? '群聊' : '会话'}：${resolved.name}`
        }
        return username ? `${username.includes('@chatroom') ? '群聊ID' : '会话ID'}：${username}` : ''
      }

      return ''
    }

    const generalSearchSubtitleTitle = (item) => {
      const source = String(item?.source || '')
      if (source === '聊天搜索') {
        const username = String(item?.username || '').trim()
        const resolved = resolveGeneralSearchContact(item)
        if (resolved?.hasResolvedName && resolved?.name && username) {
          return `${resolved.name} · ${username}`
        }
        return username
      }
      return ''
    }

    const resolveGeneralSearchContact = (item) => {
      const username = normalizeUsername(item?.username)
      if (!username) return null
      const contact = contactByUsername.value.get(username)
      const backend = (item?.contact && typeof item.contact === 'object') ? item.contact : {}
      const rawUsername = String(
        contact?.username || contact?.id || backend?.username || item?.username || ''
      ).trim()
      const candidates = [
        contact?.name,
        contact?.displayName,
        backend?.displayName,
        backend?.name,
        backend?.nickname,
        backend?.remark,
      ]
      const resolvedName = candidates.map((value) => String(value || '').trim()).find((value) => {
        return isUsefulResolvedName(value, rawUsername)
      })
      const fallbackName = String(candidates.find((value) => String(value || '').trim()) || rawUsername).trim()
      const avatar = String(contact?.avatar || backend?.avatar || backend?.avatarUrl || '').trim()
      const isGroup = !!contact?.isGroup || !!backend?.isGroup || rawUsername.includes('@chatroom')
      return {
        name: resolvedName || fallbackName || rawUsername,
        username: rawUsername,
        avatar,
        isGroup,
        hasResolvedName: !!resolvedName || !!backend?.hasResolvedName
      }
    }

    const isGeneralChatSearchRecord = (item) => String(item?.source || '') === '聊天搜索'

    const generalSearchAvatarKey = (item) => {
      return `${item?.source || ''}::${item?.username || ''}::${item?.timestamp || ''}`
    }

    const generalSearchAvatar = (item) => {
      if (!isGeneralChatSearchRecord(item)) return ''
      const key = generalSearchAvatarKey(item)
      if (generalSearchBrokenAvatarKeys.value.has(key)) return ''
      const resolved = resolveGeneralSearchContact(item)
      return String(resolved?.avatar || '').trim()
    }

    const generalSearchAvatarFallback = (item) => {
      const resolved = resolveGeneralSearchContact(item)
      if (resolved?.isGroup) return '群'
      const name = String(resolved?.name || item?.keyword || '').trim()
      return name ? name.charAt(0) : '会'
    }

    const generalSearchAvatarAlt = (item) => {
      const resolved = resolveGeneralSearchContact(item)
      return String(resolved?.name || item?.keyword || 'avatar')
    }

    const generalSearchAvatarColor = (item) => {
      const resolved = resolveGeneralSearchContact(item)
      return resolved?.isGroup ? '#07C160' : '#64748b'
    }

    const onGeneralSearchAvatarError = (event, item) => {
      try { event?.target && (event.target.style.display = 'none') } catch {}
      const key = generalSearchAvatarKey(item)
      const next = new Set(generalSearchBrokenAvatarKeys.value)
      next.add(key)
      generalSearchBrokenAvatarKeys.value = next
    }

    const syncActiveGeneralSearchSource = () => {
      const counts = generalSearchSourceCounts.value || {}
      if (counts[generalSearchActiveSource.value] > 0) return
      const next = generalSearchSourceTabs.find((tab) => counts[tab.key] > 0)
      if (next) generalSearchActiveSource.value = next.key
    }

    const loadGeneralSearchRecords = async (options = {}) => {
      const account = currentAccount()
      if (!account) {
        generalSearchRecords.value = []
        generalSearchLoadedAccount.value = ''
        generalSearchError.value = '未找到可用账号，先完成检测或导入。'
        return
      }
      if (!options.force && generalSearchLoadedAccount.value === account && generalSearchRecords.value.length) return

      generalSearchLoading.value = true
      generalSearchError.value = ''
      try {
        const resp = await api.listGeneralSearchRecords({ account, limit: 50 })
        generalSearchRecords.value = Array.isArray(resp?.items) ? resp.items : []
        generalSearchBrokenAvatarKeys.value = new Set()
        generalSearchLoadedAccount.value = account
        syncActiveGeneralSearchSource()
      } catch (e) {
        generalSearchRecords.value = []
        generalSearchLoadedAccount.value = ''
        generalSearchError.value = e?.message || '读取搜索记录失败'
      } finally {
        generalSearchLoading.value = false
      }
    }

    const openGeneralSearchPanel = async () => {
      if (closePanelTimer) clearTimeout(closePanelTimer)
      generalSearchPanelOpen.value = true
      await nextTick()
      updateGeneralSearchPanelPosition()
      await loadGeneralSearchRecords()
    }

    const scheduleCloseGeneralSearchPanel = () => {
      if (closePanelTimer) clearTimeout(closePanelTimer)
      closePanelTimer = setTimeout(() => {
        generalSearchPanelOpen.value = false
      }, 140)
    }

    const selectGeneralSearchRecord = (item) => {
      if (isGeneralChatSearchRecord(item)) {
        const username = String(item?.username || item?.contact?.username || '').trim()
        if (username) {
          const resolved = resolveGeneralSearchContact(item) || {}
          const existing = contactByUsername.value.get(normalizeUsername(username))
          const targetContact = existing || {
            id: username,
            username,
            name: String(resolved?.name || item?.keyword || username).trim(),
            avatar: String(resolved?.avatar || '').trim() || null,
            avatarColor: resolved?.isGroup ? '#07C160' : '#4B5563',
            lastMessage: '',
            lastMessageTime: '',
            unreadCount: 0,
            isGroup: !!resolved?.isGroup || username.includes('@chatroom'),
            isTop: false
          }
          if (typeof props.state?.selectContact === 'function') {
            void props.state.selectContact(targetContact, { reason: 'general-search-record' })
          } else {
            void navigateTo(`/chat/${encodeURIComponent(username)}`)
          }
          generalSearchPanelOpen.value = false
          return
        }
      }
      const keyword = String(item?.keyword || '').trim()
      if (keyword && props.state?.searchQuery) {
        props.state.searchQuery.value = keyword
      }
      generalSearchPanelOpen.value = false
    }

    watch(
      () => currentAccount(),
      () => {
        generalSearchRecords.value = []
        generalSearchBrokenAvatarKeys.value = new Set()
        generalSearchLoadedAccount.value = ''
        if (generalSearchPanelOpen.value) {
          void loadGeneralSearchRecords({ force: true })
        }
      }
    )

    watch(
      () => props.state?.sessionListWidth?.value,
      () => {
        if (!generalSearchPanelOpen.value) return
        void nextTick(() => {
          updateGeneralSearchPanelPosition()
        })
      }
    )

    const onWindowResize = () => {
      if (!generalSearchPanelOpen.value) return
      updateGeneralSearchPanelPosition()
    }

    onMounted(() => {
      if (typeof window === 'undefined') return
      window.addEventListener('resize', onWindowResize)
      window.addEventListener('scroll', onWindowResize, true)
    })

    onBeforeUnmount(() => {
      if (closePanelTimer) clearTimeout(closePanelTimer)
      if (typeof window !== 'undefined') {
        window.removeEventListener('resize', onWindowResize)
        window.removeEventListener('scroll', onWindowResize, true)
      }
    })

    const sessionFilter = ref('all')
    const collections = ref([])
    const activeCollectionId = ref('')
    const inFoldedFolder = ref(false)
    const pinnedCollapsed = ref(false)

    const currentAccountValue = computed(() => String(props.state?.selectedAccount?.value ?? props.state?.selectedAccount ?? '').trim())

    const loadCollections = async () => {
      const acc = currentAccountValue.value
      if (!acc) {
        collections.value = []
        return
      }
      try {
        const res = await api.listChatCollections(acc)
        collections.value = Array.isArray(res?.collections) ? res.collections : []
        if (activeCollectionId.value && !collections.value.some((c) => c.id === activeCollectionId.value)) {
          activeCollectionId.value = ''
        }
      } catch {
        collections.value = []
      }
    }

    const onCreateCollection = async () => {
      const acc = currentAccountValue.value
      if (!acc || typeof window === 'undefined') return
      const name = String(window.prompt('请输入自定义分组名称（例如：重点客户、股票群）：', '') || '').trim()
      if (!name) return
      try {
        await api.createChatCollection({ account: acc, name })
        await loadCollections()
      } catch {}
    }

    const onDeleteCollection = async (col) => {
      const acc = currentAccountValue.value
      if (!acc || !col?.id || typeof window === 'undefined') return
      if (!window.confirm(`确定删除本地分组「${col.name}」？（不会影响任何聊天记录）`)) return
      try {
        await api.deleteChatCollection(col.id, acc)
        if (activeCollectionId.value === col.id) activeCollectionId.value = ''
        await loadCollections()
      } catch {}
    }

    const isContactInCollection = (col, contact) => {
      const u = String(contact?.username || contact?.id || '').trim()
      return Boolean(u && Array.isArray(col?.usernames) && col.usernames.includes(u))
    }

    const toggleSessionInCollection = async (col, contact) => {
      const acc = currentAccountValue.value
      const u = String(contact?.username || contact?.id || '').trim()
      if (!acc || !col?.id || !u) return
      try {
        if (isContactInCollection(col, contact)) {
          await api.removeChatCollectionMember(col.id, u, acc)
        } else {
          await api.addChatCollectionMember(col.id, {
            account: acc,
            username: u,
            displayName: contact?.name || u,
          })
        }
        await loadCollections()
      } catch {}
    }

    watch(currentAccountValue, () => {
      activeCollectionId.value = ''
      loadCollections()
    }, { immediate: true })
    const localFoldedUsernames = ref(new Set())
    const localUnfoldedUsernames = ref(new Set())
    const sessionMenu = ref({ open: false, x: 0, y: 0, contact: null })

    if (typeof window !== 'undefined') {
      try {
        pinnedCollapsed.value = window.localStorage.getItem('ui.pinnedCollapsed') === '1'
        const savedFolded = JSON.parse(window.localStorage.getItem('ui.foldedSessions') || '[]')
        if (Array.isArray(savedFolded)) localFoldedUsernames.value = new Set(savedFolded.map(String))
        const savedUnfolded = JSON.parse(window.localStorage.getItem('ui.unfoldedSessions') || '[]')
        if (Array.isArray(savedUnfolded)) localUnfoldedUsernames.value = new Set(savedUnfolded.map(String))
      } catch {}
    }

    const persistFoldedPrefs = () => {
      if (typeof window === 'undefined') return
      try {
        window.localStorage.setItem('ui.foldedSessions', JSON.stringify([...localFoldedUsernames.value]))
        window.localStorage.setItem('ui.unfoldedSessions', JSON.stringify([...localUnfoldedUsernames.value]))
      } catch {}
    }

    const isSessionFolded = (c) => {
      const u = String(c?.username || c?.id || '').trim()
      if (!u) return false
      if (localUnfoldedUsernames.value.has(u)) return false
      if (localFoldedUsernames.value.has(u)) return true
      return c?.isFolded === true
    }

    const toggleFoldSession = (c) => {
      const u = String(c?.username || c?.id || '').trim()
      if (!u) return
      const nextFolded = new Set(localFoldedUsernames.value)
      const nextUnfolded = new Set(localUnfoldedUsernames.value)
      if (isSessionFolded(c)) {
        nextFolded.delete(u)
        if (c?.isFolded === true) nextUnfolded.add(u)
      } else {
        nextUnfolded.delete(u)
        nextFolded.add(u)
      }
      localFoldedUsernames.value = nextFolded
      localUnfoldedUsernames.value = nextUnfolded
      persistFoldedPrefs()
    }

    const togglePinnedCollapsed = () => {
      pinnedCollapsed.value = !pinnedCollapsed.value
      if (typeof window !== 'undefined') {
        try {
          window.localStorage.setItem('ui.pinnedCollapsed', pinnedCollapsed.value ? '1' : '0')
        } catch {}
      }
    }

    const openSessionPersona = async (contact) => {
      const uname = String(contact?.username || contact?.id || '').trim()
      if (!uname) return
      const name = String(contact?.name || contact?.displayName || uname)
      const avatar = String(contact?.avatar || '')
      await navigateTo({
        path: '/crm',
        query: { tab: 'pools', username: uname, name, avatar },
      })
    }

    const openSessionContextMenu = (event, contact) => {
      sessionMenu.value = {
        open: true,
        x: Math.min(event.clientX, (window?.innerWidth || 1000) - 150),
        y: Math.min(event.clientY, (window?.innerHeight || 700) - 60),
        contact,
      }
    }

    const closeSessionContextMenu = () => {
      if (sessionMenu.value.open) {
        sessionMenu.value = { open: false, x: 0, y: 0, contact: null }
      }
    }

    const baseFilteredContacts = computed(() => {
      const list = props.state?.filteredContacts?.value ?? props.state?.filteredContacts
      return Array.isArray(list) ? list : []
    })
    const foldedSessions = computed(() => baseFilteredContacts.value.filter((c) => isSessionFolded(c)))
    const foldedSessionCount = computed(() => foldedSessions.value.length)
    const foldedPreviewText = computed(() => {
      const first = foldedSessions.value[0]
      if (!first) return '右键任意会话可将其折叠到这里'
      const msg = String(first.lastMessage || '').trim()
      return msg ? `${first.name}: ${msg}` : first.name
    })
    const mainNonFoldedContacts = computed(() => baseFilteredContacts.value.filter((c) => !isSessionFolded(c)))
    const pinnedSessionCount = computed(() => mainNonFoldedContacts.value.filter((c) => c?.isTop === true).length)

    const needReplySet = ref(new Set())
    const sessionFilterTabs = computed(() => {
      const all = mainNonFoldedContacts.value
      let unread = 0
      let single = 0
      let group = 0
      for (const c of all) {
        if (Number(c?.unreadCount || 0) > 0) unread += 1
        if (c?.isGroup || String(c?.username || '').endsWith('@chatroom')) group += 1
        else single += 1
      }
      return [
        { key: 'all', label: '全部', count: all.length },
        { key: 'need_reply', label: '待我回复', count: needReplySet.value.size || unread },
        { key: 'unread', label: '未读', count: unread },
        { key: 'single', label: '单聊', count: single },
        { key: 'group', label: '群聊', count: group },
      ]
    })
    const refreshNeedReplySet = async () => {
      const acc = String(props.state?.selectedAccount?.value || '').trim()
      if (!acc) return
      try {
        const resp = await api.getCopilotQueue(acc, 60)
        const list = Array.isArray(resp?.needReply) ? resp.needReply : []
        needReplySet.value = new Set(list.map((x) => String(x?.username || '').trim()).filter(Boolean))
      } catch {}
    }
    watch(sessionFilter, (v) => {
      if (v === 'need_reply') void refreshNeedReplySet()
    })
    const displayedSessionContacts = computed(() => {
      if (inFoldedFolder.value) return foldedSessions.value
      if (activeCollectionId.value) {
        const col = collections.value.find((c) => c.id === activeCollectionId.value)
        const set = new Set(Array.isArray(col?.usernames) ? col.usernames : [])
        return baseFilteredContacts.value.filter((c) => set.has(String(c?.username || c?.id || '').trim()))
      }
      let list = mainNonFoldedContacts.value
      if (pinnedCollapsed.value && pinnedSessionCount.value >= 2) {
        list = list.filter((c) => c?.isTop !== true)
      }
      if (sessionFilter.value === 'need_reply') {
        if (needReplySet.value.size > 0) {
          return list.filter((c) => needReplySet.value.has(String(c?.username || c?.id || '').trim()))
        }
        return list.filter((c) => Number(c?.unreadCount || 0) > 0 && !c?.isGroup && !String(c?.username || '').endsWith('@chatroom'))
      }
      if (sessionFilter.value === 'unread') return list.filter((c) => Number(c?.unreadCount || 0) > 0)
      if (sessionFilter.value === 'group') return list.filter((c) => c?.isGroup || String(c?.username || '').endsWith('@chatroom'))
      if (sessionFilter.value === 'single') return list.filter((c) => !c?.isGroup && !String(c?.username || '').endsWith('@chatroom'))
      return list
    })

    onMounted(() => {
      if (typeof window !== 'undefined') window.addEventListener('click', closeSessionContextMenu)
    })
    onBeforeUnmount(() => {
      if (typeof window !== 'undefined') window.removeEventListener('click', closeSessionContextMenu)
    })

    const deleteSessionModal = ref({ open: false, contact: null, clearMessages: false, submitting: false })
    const openDeleteSessionModal = (contact) => {
      if (!contact?.username) return
      deleteSessionModal.value = { open: true, contact, clearMessages: false, submitting: false }
    }
    const confirmDeleteSession = async () => {
      const target = deleteSessionModal.value.contact
      const rawAcc = props.state?.selectedAccount
      const acc = String((rawAcc && typeof rawAcc === 'object' && 'value' in rawAcc ? rawAcc.value : rawAcc) || '').trim()
      if (!target?.username || !acc || deleteSessionModal.value.submitting) return
      deleteSessionModal.value.submitting = true
      try {
        await api.trashChatSession({
          account: acc,
          username: target.username,
          display_name: String(target.name || target.username),
          avatar: String(target.avatar || ''),
          is_group: Boolean(target.isGroup || String(target.username).endsWith('@chatroom')),
          clear_messages: Boolean(deleteSessionModal.value.clearMessages),
        })
        invalidateChatSessionsCache(acc)
        // 立刻从当前会话列表移除，无需等待整页刷新
        const contactsRef = props.state?.contacts
        if (contactsRef && Array.isArray(contactsRef.value)) {
          contactsRef.value = contactsRef.value.filter((c) => c.username !== target.username)
        }
        const selRef = props.state?.selectedContact
        if (selRef && selRef.value?.username === target.username) {
          selRef.value = null
        }
        deleteSessionModal.value.open = false
      } catch (e) {
        if (typeof window !== 'undefined') window.alert(e?.message || '删除会话失败')
      } finally {
        deleteSessionModal.value.submitting = false
      }
    }

    return {
      ...props.state,
      deleteSessionModal,
      openDeleteSessionModal,
      confirmDeleteSession,
      sessionFilter,
      collections,
      activeCollectionId,
      onCreateCollection,
      onDeleteCollection,
      isContactInCollection,
      toggleSessionInCollection,
      sessionFilterTabs,
      displayedSessionContacts,
      inFoldedFolder,
      foldedSessionCount,
      foldedPreviewText,
      pinnedCollapsed,
      pinnedSessionCount,
      togglePinnedCollapsed,
      isSessionFolded,
      toggleFoldSession,
      sessionMenu,
      openSessionPersona,
      openSessionContextMenu,
      closeSessionContextMenu,
      generalSearchPanelOpen,
      generalSearchLoading,
      generalSearchError,
      generalSearchRecords,
      generalSearchPanelStyle,
      searchInputWrapperRef,
      generalSearchActiveSource,
      generalSearchSourceTabs,
      generalSearchSourceCounts,
      filteredGeneralSearchRecords,
      generalSearchBadgeClass,
      generalSearchSubtitle,
      generalSearchSubtitleTitle,
      isGeneralChatSearchRecord,
      generalSearchAvatar,
      generalSearchAvatarFallback,
      generalSearchAvatarAlt,
      generalSearchAvatarColor,
      onGeneralSearchAvatarError,
      formatSessionListTime,
      loadGeneralSearchRecords,
      openGeneralSearchPanel,
      scheduleCloseGeneralSearchPanel,
      selectGeneralSearchRecord
    }
  }
})
</script>
