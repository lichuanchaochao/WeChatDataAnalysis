<template>
  <div class="antirecall-page theme-scope h-screen flex flex-col overflow-hidden" style="background-color: var(--app-shell-bg)">
    <!-- Header + Primary Tabs -->
    <div class="flex-shrink-0 px-6 pt-5 pb-3 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 class="text-[24px] font-bold tracking-tight text-[#111827] dark:text-[#f3f4f6]">防撤回</h1>
        <p class="text-[12px] text-gray-500 dark:text-gray-400 mt-0.5">
          全局撤回消息总览（单聊 / 群聊按最新排序）与触发器管理
        </p>
      </div>

      <!-- Primary 2-Tab Switcher -->
      <div class="flex items-center rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-[#1b1e22] p-1 shadow-xs text-[13px]">
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 font-medium transition-colors"
          :class="activeTab === 'overview'
            ? 'bg-[#07C160] text-white shadow-xs'
            : 'text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800'"
          @click="switchTab('overview')"
        >
          <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z" />
            <circle cx="12" cy="12" r="3" />
          </svg>
          <span>撤回消息总览</span>
          <span
            v-if="feedGlobalInterceptedTotal > 0"
            class="rounded-full px-1.5 py-0.2 text-[10.5px] font-semibold tabular-nums"
            :class="activeTab === 'overview'
              ? 'bg-white/25 text-white'
              : 'bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-200'"
          >
            {{ feedGlobalInterceptedTotal }}
          </span>
        </button>

        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 font-medium transition-colors"
          :class="activeTab === 'triggers'
            ? 'bg-blue-600 text-white shadow-xs'
            : 'text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800'"
          @click="switchTab('triggers')"
        >
          <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
            <path d="m9 12 2 2 4-4" />
          </svg>
          <span>触发器管理</span>
          <span
            v-if="totalCount > 0"
            class="rounded-full px-1.5 py-0.2 text-[10.5px] font-medium tabular-nums"
            :class="activeTab === 'triggers'
              ? 'bg-white/25 text-white'
              : 'bg-gray-100 text-gray-600 dark:bg-gray-800 dark:text-gray-300'"
          >
            {{ installedCount }}/{{ totalCount }}
          </span>
        </button>
      </div>
    </div>

    <!-- =================================================================== -->
    <!-- TAB 1: 全局撤回消息总览                                               -->
    <!-- =================================================================== -->
    <div v-if="activeTab === 'overview'" class="flex-1 min-h-0 flex flex-col px-6 pb-6 gap-3 overflow-hidden">
      <!-- Top Summary Stats -->
      <section class="flex-shrink-0 grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div class="rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-[#1b1e22] px-4 py-3 shadow-xs">
          <div class="text-[11.5px] text-gray-500 dark:text-gray-400">已拦截原文</div>
          <div class="mt-1 text-[22px] font-bold tabular-nums text-amber-600 dark:text-amber-400">
            {{ feedInterceptedTotal }}
          </div>
        </div>
        <div class="rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-[#1b1e22] px-4 py-3 shadow-xs">
          <div class="text-[11.5px] text-gray-500 dark:text-gray-400">今日拦截</div>
          <div class="mt-1 text-[22px] font-bold tabular-nums text-gray-900 dark:text-gray-100">
            {{ feedTodayIntercepted }}
          </div>
        </div>
        <div class="rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-[#1b1e22] px-4 py-3 shadow-xs">
          <div class="text-[11.5px] text-gray-500 dark:text-gray-400">近 7 天拦截</div>
          <div class="mt-1 text-[22px] font-bold tabular-nums text-gray-900 dark:text-gray-100">
            {{ feedWeekIntercepted }}
          </div>
        </div>
        <div class="rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-[#1b1e22] px-4 py-3 shadow-xs flex items-center justify-between gap-2">
          <div>
            <div class="text-[11.5px] text-gray-500 dark:text-gray-400">涉及会话</div>
            <div class="mt-1 text-[22px] font-bold tabular-nums text-gray-900 dark:text-gray-100">
              {{ feedSessionCount }}
            </div>
          </div>
          <button
            type="button"
            class="flex items-center gap-1 rounded-lg border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800/80 px-2.5 py-1.5 text-[12px] font-medium text-gray-700 dark:text-gray-200 hover:bg-gray-100 dark:hover:bg-gray-700 transition disabled:opacity-50"
            :disabled="feedLoading || !selectedAccount"
            title="强制重新扫描全部聊天库"
            @click="loadFeed({ refresh: true, manualToast: true })"
          >
            <svg class="h-3.5 w-3.5" :class="{ 'animate-spin': feedLoading }" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
              <path d="M3 3v5h5" />
              <path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16" />
              <path d="M16 21h5v-5" />
            </svg>
            <span>刷新</span>
          </button>
        </div>
      </section>

      <!-- Main Feed Container -->
      <section class="flex-1 min-h-0 flex flex-col rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-[#1b1e22] shadow-sm overflow-hidden">
        <!-- Filter Toolbar -->
        <div class="flex flex-wrap items-center gap-2.5 border-b border-gray-100 dark:border-gray-800 px-4 py-3">
          <!-- Scope filter: All / Single / Group -->
          <div class="flex rounded-lg bg-gray-100 dark:bg-gray-800 p-0.5 text-[12px]">
            <button
              v-for="tab in scopeTabs"
              :key="tab.id"
              type="button"
              class="rounded-md px-2.5 py-1 font-medium transition"
              :class="feedSessionType === tab.id
                ? 'bg-white dark:bg-gray-700 text-gray-900 dark:text-white shadow-xs'
                : 'text-gray-500 dark:text-gray-400 hover:text-gray-800 dark:hover:text-gray-200'"
              @click="setFeedSessionType(tab.id)"
            >
              {{ tab.label }}
            </button>
          </div>

          <!-- Target Session Selector -->
          <select
            v-model="feedUsername"
            class="max-w-[220px] rounded-lg border border-gray-200 dark:border-gray-700 bg-gray-50/70 dark:bg-gray-800/60 px-2.5 py-1.5 text-[12px] text-gray-800 dark:text-gray-100 outline-none focus:border-[#07C160]"
            :class="{ 'privacy-blur': privacyMode && feedUsername }"
            @change="onFeedSessionChange"
          >
            <option value="">全部会话（按最新排列）</option>
            <option v-for="s in feedSessions" :key="s.username" :value="s.username">
              {{ s.isChatroom ? '[群] ' : '' }}{{ s.displayName }} ({{ s.count }}条)
            </option>
          </select>

          <!-- Mode Filter: Intercepted vs All -->
          <div class="flex rounded-lg bg-gray-100 dark:bg-gray-800 p-0.5 text-[12px]">
            <button
              type="button"
              class="rounded-md px-2.5 py-1 font-medium transition"
              :class="feedMode === 'intercepted'
                ? 'bg-amber-500 text-white shadow-xs'
                : 'text-gray-500 dark:text-gray-400 hover:text-gray-800 dark:hover:text-gray-200'"
              @click="setFeedMode('intercepted')"
            >
              仅已拦截原文 ({{ feedInterceptedTotal }})
            </button>
            <button
              type="button"
              class="rounded-md px-2.5 py-1 font-medium transition"
              :class="feedMode === 'all'
                ? 'bg-white dark:bg-gray-700 text-gray-900 dark:text-white shadow-xs'
                : 'text-gray-500 dark:text-gray-400 hover:text-gray-800 dark:hover:text-gray-200'"
              @click="setFeedMode('all')"
            >
              全部撤回 ({{ feedAllTotal }})
            </button>
          </div>

          <!-- Keyword Search -->
          <div class="relative flex-1 min-w-[180px]">
            <svg class="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <circle cx="11" cy="11" r="8" />
              <path d="m21 21-4.3-4.3" />
            </svg>
            <input
              v-model="feedKeyword"
              type="text"
              placeholder="搜索原消息内容、撤回人、群名或好友…"
              class="w-full rounded-lg border border-gray-200 dark:border-gray-700 bg-gray-50/70 dark:bg-gray-800/60 py-1.5 pl-8 pr-7 text-[12px] text-gray-800 dark:text-gray-100 outline-none transition placeholder:text-gray-400 focus:border-[#07C160] focus:bg-white dark:focus:bg-[#1b1e22]"
            />
            <button
              v-if="feedKeyword"
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
              @click="feedKeyword = ''"
            >
              <svg class="h-3.5 w-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <path d="M18 6 6 18M6 6l12 12" />
              </svg>
            </button>
          </div>

          <!-- Active sender filter chip -->
          <button
            v-if="feedSender"
            type="button"
            class="inline-flex items-center gap-1 rounded-full bg-amber-100 dark:bg-amber-900/50 px-2.5 py-1 text-[11.5px] font-medium text-amber-800 dark:text-amber-200 hover:bg-amber-200 dark:hover:bg-amber-900/70"
            @click="clearFeedSender"
          >
            <span>撤回人筛选中</span>
            <span>✕</span>
          </button>
        </div>

        <!-- Active Filter Hint / Group Member Pills -->
        <div
          v-if="feedUsername || feedSender"
          class="border-b border-gray-100 dark:border-gray-800/80 bg-amber-50/50 dark:bg-amber-950/20 px-4 py-2 space-y-2"
        >
          <div class="flex items-center justify-between gap-2 text-[11.5px] text-amber-800 dark:text-amber-200">
            <span>
              当前查看筛选后的 {{ feedTotal }} 条撤回记录（下拉框仍可直接切换到其他会话）
            </span>
            <button type="button" class="font-medium underline hover:opacity-80 shrink-0" @click="resetFeedFilters">
              清除筛选，看全部会话
            </button>
          </div>
          <!-- Group member quick filter pills when viewing a specific group -->
          <div
            v-if="feedUsername && feedSenders.length > 1"
            class="flex items-center gap-1.5 overflow-x-auto pb-0.5 scrollbar-custom"
          >
            <span class="text-[11px] text-amber-700/80 dark:text-amber-300/80 shrink-0 mr-0.5">撤回成员：</span>
            <button
              type="button"
              class="shrink-0 rounded-full px-2.5 py-0.5 text-[11px] font-medium transition-colors"
              :class="!feedSender
                ? 'bg-[#07C160] text-white'
                : 'bg-white/80 dark:bg-gray-800 text-gray-600 dark:text-gray-300 border border-amber-200/70 dark:border-amber-800/50 hover:border-amber-400'"
              @click="clearFeedSender"
            >
              全部成员
            </button>
            <button
              v-for="s in feedSenders.slice(0, 20)"
              :key="s.senderKey"
              type="button"
              class="shrink-0 rounded-full px-2.5 py-0.5 text-[11px] font-medium transition-colors max-w-[160px] truncate"
              :class="feedSender === s.senderKey
                ? 'bg-amber-500 text-white'
                : 'bg-white/80 dark:bg-gray-800 text-gray-700 dark:text-gray-200 border border-amber-200/70 dark:border-amber-800/50 hover:border-amber-400'"
              :title="`${s.displayName} (${s.count}条)`"
              @click="filterBySender(s.senderKey)"
            >
              <span :class="{ 'privacy-blur': privacyMode }">{{ s.displayName }}</span> ({{ s.count }})
            </button>
          </div>
        </div>

        <!-- Feed List -->
        <div class="flex-1 min-h-0 overflow-y-auto p-4 space-y-3 scrollbar-custom">
          <div v-if="feedLoading && !feedItems.length" class="flex flex-col items-center justify-center py-16 text-gray-400">
            <svg class="h-6 w-6 animate-spin text-[#07C160] mb-2" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <circle cx="12" cy="12" r="10" stroke-opacity="0.25" />
              <path d="M12 2a10 10 0 0 1 10 10" />
            </svg>
            <div class="text-[13px]">正在扫描各聊天库中的撤回消息（首次扫描约 1–3 秒，随后自动缓存）…</div>
          </div>

          <ErrorNotice v-else-if="feedError" :message="feedError" />

          <div v-else-if="!feedItems.length" class="flex flex-col items-center justify-center py-16 text-center space-y-2.5">
            <div class="text-[14px] font-medium text-gray-600 dark:text-gray-300">
              {{ feedMode === 'intercepted' ? '暂无已拦截的撤回原消息' : '暂无符合条件的撤回记录' }}
            </div>
            <div class="text-[12px] text-gray-400 dark:text-gray-500 max-w-md">
              <template v-if="installedCount === 0">
                你还没有为会话安装防撤回触发器，请先切到右上角「触发器管理」一键安装。
              </template>
              <template v-else-if="feedMode === 'intercepted' && feedNoticeOnlyTotal > 0">
                你可以切换到「全部撤回」查看装防撤回前的 {{ feedNoticeOnlyTotal }} 条历史撤回提示。
              </template>
              <template v-else>
                当好友或群成员撤回消息时，防撤回触发器会自动保留原文并按最新时间展示在这里。
              </template>
            </div>
            <div class="flex items-center gap-2 pt-1">
              <button
                v-if="installedCount === 0"
                type="button"
                class="rounded-lg bg-blue-600 px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-blue-700"
                @click="switchTab('triggers')"
              >
                去安装防撤回触发器
              </button>
              <button
                v-if="feedMode === 'intercepted' && feedNoticeOnlyTotal > 0"
                type="button"
                class="rounded-lg border border-gray-200 dark:border-gray-700 px-3.5 py-1.5 text-[12px] font-medium text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-800"
                @click="setFeedMode('all')"
              >
                查看全部撤回 ({{ feedAllTotal }})
              </button>
            </div>
          </div>

          <template v-else>
            <RevokeMessageCard
              v-for="item in feedItems"
              :key="item.id"
              :item="item"
              :privacy-mode="privacyMode"
              @locate="locateInChat"
              @filter-session="filterBySession"
              @filter-sender="filterBySender"
              @preview-image="openImagePreview"
              @preview-video="openVideoPreview"
            />

            <button
              v-if="feedHasMore"
              type="button"
              class="w-full rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-[#1b1e22] py-2.5 text-[13px] font-medium text-gray-600 dark:text-gray-300 hover:border-[#07C160] hover:text-[#07C160] disabled:opacity-50 transition-colors"
              :disabled="feedLoading"
              @click="loadFeed({ append: true })"
            >
              {{ feedLoading ? '加载中…' : `加载更多（已显示 ${feedItems.length} / ${feedTotal} 条）` }}
            </button>
          </template>
        </div>
      </section>
    </div>

    <!-- =================================================================== -->
    <!-- TAB 2: 触发器管理（完整保留原有功能）                                  -->
    <!-- =================================================================== -->
    <div v-else class="flex-1 min-h-0 flex flex-col px-6 pb-6 gap-3 overflow-hidden">
      <!-- Top Card: Status -->
      <section class="flex-shrink-0 rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-[#1b1e22] p-4 shadow-sm">
        <div class="flex items-center justify-between gap-4">
          <div class="flex items-center gap-3 min-w-0">
            <div class="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-blue-500/10 text-blue-600 dark:bg-blue-500/20 dark:text-blue-400">
              <svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                <path d="m9 12 2 2 4-4" />
              </svg>
            </div>
            <div class="min-w-0">
              <div class="text-[15px] font-semibold text-gray-900 dark:text-gray-100">
                <template v-if="loading && !sessions.length">正在读取会话与触发器状态...</template>
                <template v-else>已安装 {{ installedCount }} / {{ totalCount }} 个会话</template>
              </div>
              <div class="text-[12px] text-gray-500 dark:text-gray-400 mt-0.5">
                触发器常在微信端，装好后不必保持本软件运行
              </div>
            </div>
          </div>

          <button
            type="button"
            class="flex items-center gap-1.5 rounded-lg border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800/80 px-3 py-1.5 text-[12px] font-medium text-gray-700 dark:text-gray-200 hover:bg-gray-100 dark:hover:bg-gray-700 transition disabled:opacity-50 disabled:cursor-not-allowed shrink-0"
            :disabled="busy || !selectedAccount"
            @click="refreshData(true)"
          >
            <svg class="h-3.5 w-3.5" :class="{ 'animate-spin': busy }" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
              <path d="M3 3v5h5" />
              <path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16" />
              <path d="M16 21h5v-5" />
            </svg>
            <span>{{ busy ? '处理中…' : '刷新状态' }}</span>
          </button>
        </div>

        <div class="mt-3 border-t border-gray-100 dark:border-gray-800/70 pt-2.5 text-[11px] leading-relaxed text-gray-400 dark:text-gray-500">
          对选中的会话安装防撤回触发器后，对方撤回的消息在微信本体仍会保留可见。安装/卸载针对具体会话，微信升级后一般无需重复。
        </div>

        <div
          v-if="requiresWechatQuit"
          class="mt-3 rounded-lg border px-3 py-2 text-[12px] leading-relaxed"
          :class="wechatRunning
            ? 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-200'
            : 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-200'"
        >
          <span v-if="wechatRunning">
            检测到微信客户端正在运行：为避免写库冲突并保护聊天记录，安装或还原防撤回前请先完全退出微信（Cmd+Q），再点击右上角“刷新状态”即可操作。
          </span>
          <span v-else>
            检测到微信客户端已退出，当前可安全写入防撤回触发器；安装或还原完成后重新打开微信即可生效。
          </span>
        </div>
      </section>

      <!-- Middle Card: Sessions List -->
      <section class="flex-1 min-h-0 flex flex-col rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-[#1b1e22] shadow-sm overflow-hidden">
        <!-- Panel Header -->
        <div class="flex flex-wrap items-center justify-between gap-3 border-b border-gray-100 dark:border-gray-800 px-4 py-3">
          <div class="flex items-center gap-2">
            <svg class="h-4 w-4 text-blue-600 dark:text-blue-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
              <path d="m9 12 2 2 4-4" />
            </svg>
            <h2 class="text-[14px] font-semibold text-gray-900 dark:text-gray-100">会话</h2>
          </div>

          <div class="flex items-center gap-2.5">
            <!-- Search -->
            <div class="relative w-48 sm:w-60">
              <svg class="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <circle cx="11" cy="11" r="8" />
                <path d="m21 21-4.3-4.3" />
              </svg>
              <input
                v-model="searchQuery"
                type="text"
                placeholder="搜索会话…"
                class="w-full rounded-lg border border-gray-200 dark:border-gray-700 bg-gray-50/70 dark:bg-gray-800/60 py-1.5 pl-8 pr-7 text-[12px] text-gray-800 dark:text-gray-100 outline-none transition placeholder:text-gray-400 focus:border-blue-500 focus:bg-white dark:focus:bg-[#1b1e22]"
              />
              <button
                v-if="searchQuery"
                type="button"
                class="absolute right-2 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
                @click="searchQuery = ''"
              >
                <svg class="h-3.5 w-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                  <path d="M18 6 6 18M6 6l12 12" />
                </svg>
              </button>
            </div>

            <!-- Segmented Filter -->
            <div class="flex rounded-lg bg-gray-100 dark:bg-gray-800 p-0.5 text-[12px]">
              <button
                v-for="tab in filterTabs"
                :key="tab.id"
                type="button"
                class="rounded-md px-2.5 py-1 font-medium transition"
                :class="currentFilter === tab.id
                  ? 'bg-white dark:bg-gray-700 text-gray-900 dark:text-white shadow-xs'
                  : 'text-gray-500 dark:text-gray-400 hover:text-gray-800 dark:hover:text-gray-200'"
                @click="currentFilter = tab.id"
              >
                {{ tab.label }}
              </button>
            </div>
          </div>
        </div>

        <!-- Panel Subheader / Actions -->
        <div class="flex items-center justify-between border-b border-gray-100 dark:border-gray-800/80 bg-gray-50/50 dark:bg-gray-900/30 px-4 py-2 text-[12px]">
          <span class="text-gray-500 dark:text-gray-400">
            当前显示 {{ filteredSessions.length }} / {{ totalCount }} 个会话
          </span>

          <div class="flex items-center gap-2">
            <button
              type="button"
              class="flex items-center gap-1 rounded-md bg-blue-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition"
              :disabled="busy || !uninstalledSessionIds.length || (requiresWechatQuit && wechatRunning)"
              :title="requiresWechatQuit && wechatRunning ? '请先退出微信客户端后再安装防撤回' : ''"
              @click="installBatch(uninstalledSessionIds)"
            >
              <svg class="h-3.5 w-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                <path d="M12 8v8M8 12h8" />
              </svg>
              <span>全部安装</span>
            </button>

            <button
              type="button"
              class="flex items-center gap-1 rounded-md border border-red-200 dark:border-red-900/60 bg-red-50 dark:bg-red-950/40 px-2.5 py-1 text-[11px] font-medium text-red-600 dark:text-red-400 hover:bg-red-100 dark:hover:bg-red-900/60 disabled:opacity-50 disabled:cursor-not-allowed transition"
              :disabled="busy || !installedSessionIds.length || (requiresWechatQuit && wechatRunning)"
              :title="requiresWechatQuit && wechatRunning ? '请先退出微信客户端后再还原防撤回' : ''"
              @click="uninstallBatch(installedSessionIds)"
            >
              <svg class="h-3.5 w-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
                <path d="M3 3v5h5" />
              </svg>
              <span>全部还原</span>
            </button>
          </div>
        </div>

        <!-- Session List -->
        <div class="flex-1 min-h-0 overflow-y-auto divide-y divide-gray-100 dark:divide-gray-800/40 p-1">
          <div v-if="loading && !sessions.length" class="flex flex-col items-center justify-center py-16 text-gray-400">
            <svg class="h-6 w-6 animate-spin text-blue-500 mb-2" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <circle cx="12" cy="12" r="10" stroke-opacity="0.25" />
              <path d="M12 2a10 10 0 0 1 10 10" />
            </svg>
            <div class="text-[13px]">正在读取会话与触发器状态…</div>
          </div>

          <div v-else-if="!filteredSessions.length" class="flex flex-col items-center justify-center py-16 text-gray-400">
            <div class="text-[13px]">没有符合当前筛选的会话</div>
          </div>

          <div
            v-for="s in filteredSessions"
            :key="s.username"
            class="flex items-center gap-3 px-3 py-1.5 hover:bg-gray-50 dark:hover:bg-gray-800/40 transition rounded-md group"
            style="content-visibility: auto; contain-intrinsic-size: 0 32px;"
          >
            <!-- Avatar -->
            <div
              class="h-6 w-6 shrink-0 overflow-hidden bg-gray-200 dark:bg-gray-700"
              :class="[
                s.isChatroom ? 'rounded' : 'rounded-full',
                { 'privacy-blur': privacyMode }
              ]"
            >
              <img
                v-if="s.avatarUrl && !brokenAvatars[s.username]"
                :src="s.avatarUrl"
                :alt="s.displayName"
                class="h-full w-full object-cover"
                loading="lazy"
                referrerpolicy="no-referrer"
                @error="brokenAvatars[s.username] = true"
              />
              <div
                v-else
                class="flex h-full w-full items-center justify-center text-[10px] font-semibold text-white"
                :class="s.isChatroom ? 'bg-emerald-600' : 'bg-gray-500'"
              >
                {{ s.isChatroom ? '群' : (s.displayName ? s.displayName.slice(0, 1) : '人') }}
              </div>
            </div>

            <!-- Name & Info -->
            <div class="min-w-0 flex-[0_1_45%] flex items-center gap-1.5" :class="{ 'privacy-blur': privacyMode }">
              <span class="truncate text-[12px] font-medium text-gray-900 dark:text-gray-100" :title="s.displayName">
                {{ s.displayName }}
              </span>
              <span
                v-if="s.isChatroom"
                class="shrink-0 rounded bg-gray-100 dark:bg-gray-800 px-1 py-0.2 text-[9px] text-gray-500 dark:text-gray-400"
              >
                群聊
              </span>
            </div>

            <!-- Username / wxid -->
            <div class="min-w-0 flex-1 truncate font-mono text-[11px] text-gray-400 dark:text-gray-500" :class="{ 'privacy-blur': privacyMode }">
              {{ s.username }}
            </div>

            <!-- Action Button -->
            <div class="shrink-0">
              <button
                type="button"
                class="rounded px-2.5 py-0.5 text-[11px] font-medium transition disabled:opacity-50 disabled:cursor-not-allowed"
                :class="s.installed
                  ? 'border border-gray-200 dark:border-gray-700 bg-transparent text-gray-600 dark:text-gray-400 hover:border-red-300 hover:text-red-600 dark:hover:border-red-800 dark:hover:text-red-400'
                  : 'border border-blue-500/30 bg-blue-50 text-blue-600 hover:bg-blue-600 hover:text-white dark:bg-blue-950/40 dark:text-blue-400 dark:border-blue-800 dark:hover:bg-blue-600 dark:hover:text-white'"
                :disabled="busy || operatingSession === s.username || (requiresWechatQuit && wechatRunning)"
                :title="requiresWechatQuit && wechatRunning ? '请先退出微信客户端后再操作' : ''"
                @click="toggleSession(s)"
              >
                <span v-if="operatingSession === s.username">处理中…</span>
                <span v-else>{{ s.installed ? '还原' : '安装' }}</span>
              </button>
            </div>
          </div>
        </div>
      </section>

      <!-- Bottom Card: Auto & Batch Settings -->
      <section class="flex-shrink-0 rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-[#1b1e22] p-4 shadow-sm">
        <div class="flex items-center gap-2 border-b border-gray-100 dark:border-gray-800 pb-2.5 mb-3">
          <svg class="h-4 w-4 text-blue-600 dark:text-blue-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
            <path d="M3 3v5h5" />
          </svg>
          <h3 class="text-[13px] font-semibold text-gray-900 dark:text-gray-100">自动与批量</h3>
        </div>

        <div class="flex items-center justify-between gap-4">
          <div class="flex items-start gap-3 min-w-0">
            <div class="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-blue-500/10 text-blue-600 dark:bg-blue-500/20 dark:text-blue-400">
              <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                <path d="M12 8v8M8 12h8" />
              </svg>
            </div>
            <div class="min-w-0">
              <div class="text-[13px] font-medium text-gray-900 dark:text-gray-100">新群聊自动安装偏好</div>
              <div class="text-[11px] text-gray-400 dark:text-gray-500 mt-0.5">
                <template v-if="requiresWechatQuit">
                  仅保存账号偏好；为保护微信数据库安全，macOS 端暂不在微信运行时自动写库，请退出微信后点击上方「全部安装」补齐新群。
                </template>
                <template v-else>
                  只处理开启后首次观察到的新群，会延迟排队，不影响消息通知
                </template>
              </div>
            </div>
          </div>

          <!-- Switch -->
          <button
            type="button"
            role="switch"
            :aria-checked="autoApplyNewGroups"
            class="relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none disabled:opacity-50"
            :class="autoApplyNewGroups ? 'bg-blue-600' : 'bg-gray-200 dark:bg-gray-700'"
            :disabled="busy || configLoading"
            @click="toggleAutoApply"
          >
            <span
              aria-hidden="true"
              class="pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow ring-0 transition duration-200 ease-in-out"
              :class="autoApplyNewGroups ? 'translate-x-4' : 'translate-x-0'"
            />
          </button>
        </div>

        <!-- 收口原 /revokes 诊断入口 -->
        <details class="mt-3 pt-2.5 border-t border-gray-100 dark:border-gray-800/80 text-[11.5px] text-gray-500 dark:text-gray-400">
          <summary class="cursor-pointer select-none hover:text-gray-700 dark:hover:text-gray-200">
            高级诊断：微信底层可撤回候选索引
          </summary>
          <div class="mt-2 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-gray-50 dark:bg-gray-900/40 px-3 py-2">
            <span>查看 `general.db` 中的微信原厂可批量撤回候选缓存与底层撤回索引（原独立页面已收口至此）。</span>
            <button
              type="button"
              class="shrink-0 rounded-md border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 px-2.5 py-1 text-[11px] font-medium text-gray-700 dark:text-gray-200 hover:border-[#07C160] hover:text-[#07C160]"
              @click="navigateTo('/revokes')"
            >
              打开底层索引 →
            </button>
          </div>
        </details>
      </section>
    </div>

    <!-- Image & Video Preview Modal -->
    <RevokeMediaPreviewModal
      :media="previewMedia"
      @close="previewMedia = null"
      @locate="locateInChat"
    />

    <!-- Floating Toast Notification -->
    <Transition name="toast">
      <div
        v-if="toast.visible"
        class="fixed bottom-6 right-6 z-50 flex items-center gap-2 rounded-lg px-4 py-2.5 text-[12px] font-medium shadow-lg transition-all"
        :class="toast.type === 'error'
          ? 'bg-red-600 text-white shadow-red-900/20'
          : 'bg-emerald-600 text-white shadow-emerald-900/20'"
      >
        <svg v-if="toast.type === 'error'" class="h-4 w-4 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <circle cx="12" cy="12" r="10" />
          <line x1="12" y1="8" x2="12" y2="12" />
          <line x1="12" y1="16" x2="12.01" y2="16" />
        </svg>
        <svg v-else class="h-4 w-4 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <path d="M20 6 9 17l-5-5" />
        </svg>
        <span>{{ toast.message }}</span>
      </div>
    </Transition>
  </div>
</template>

<script setup>
import { onActivated } from 'vue'
import { storeToRefs } from 'pinia'
import RevokeMediaPreviewModal from '~/components/antirecall/RevokeMediaPreviewModal.vue'
import RevokeMessageCard from '~/components/antirecall/RevokeMessageCard.vue'
import { useChatAccountsStore } from '~/stores/chatAccounts'
import { usePrivacyStore } from '~/stores/privacy'

defineOptions({ name: 'AntiRecallPage' })
useHead({ title: '防撤回 - 微信数据分析助手' })

const antiRecallUnreadCount = useState('antirecall-unread-count', () => 0)
const ANTIRECALL_SEEN_PREFIX = 'wda_antirecall_seen_ts:'
const markAntiRecallSeen = (latestTs = 0) => {
  antiRecallUnreadCount.value = 0
  if (!process.client) return
  const acc = String(selectedAccount.value || '').trim()
  if (!acc) return
  try {
    const prev = Number(window.localStorage.getItem(`${ANTIRECALL_SEEN_PREFIX}${acc}`) || 0)
    const nextTs = Math.max(prev, Number(latestTs || 0), Math.floor(Date.now() / 1000))
    window.localStorage.setItem(`${ANTIRECALL_SEEN_PREFIX}${acc}`, String(nextTs))
  } catch {}
}

const route = useRoute()
const api = useApi()
const chatAccounts = useChatAccountsStore()
const { selectedAccount } = storeToRefs(chatAccounts)
const privacyStore = usePrivacyStore()
const { privacyMode } = storeToRefs(privacyStore)

const chatLocateTarget = useState('chat-locate-target', () => null)

const activeTab = ref(route.query?.tab === 'triggers' ? 'triggers' : 'overview')
const userSwitchedTab = ref(Boolean(route.query?.tab))

// --- Feed (Tab 1) state ---
const feedItems = ref([])
const feedSessions = ref([])
const feedSenders = ref([])
const feedTotal = ref(0)
const feedInterceptedTotal = ref(0)
const feedGlobalInterceptedTotal = ref(0)
const feedNoticeOnlyTotal = ref(0)
const feedAllTotal = computed(() => feedInterceptedTotal.value + feedNoticeOnlyTotal.value)
const feedTodayIntercepted = ref(0)
const feedWeekIntercepted = ref(0)
const feedSessionCount = ref(0)
const feedHasMore = ref(false)
const feedLoading = ref(false)
const feedError = ref('')
const feedSessionType = ref('all') // all | single | group
const feedUsername = ref(String(route.query?.username || '').trim())
const feedMode = ref('intercepted') // intercepted | all
const feedSender = ref('')
const feedKeyword = ref('')
const previewMedia = ref(null)

const openImagePreview = (payload) => {
  const url = typeof payload === 'string' ? payload : String(payload?.url || '').trim()
  if (!url) return
  previewMedia.value = {
    kind: 'image',
    url,
    item: typeof payload === 'object' ? payload?.item || null : null
  }
}

const openVideoPreview = (payload) => {
  if (!payload) return
  previewMedia.value = {
    kind: 'video',
    videoUrl: String(payload.videoUrl || '').trim(),
    posterUrl: String(payload.posterUrl || '').trim(),
    item: payload.item || null
  }
}
let feedRequestSeq = 0
let feedKeywordTimer = null

const scopeTabs = [
  { id: 'all', label: '全部会话' },
  { id: 'single', label: '仅单聊' },
  { id: 'group', label: '仅群聊' },
]

// --- Triggers (Tab 2) state ---
const sessions = ref([])
const totalCount = ref(0)
const installedCount = ref(0)
const requiresWechatQuit = ref(false)
const wechatRunning = ref(false)
const loading = ref(false)
const busy = ref(false)
const configLoading = ref(false)
const autoApplyNewGroups = ref(false)
const searchQuery = ref('')
const currentFilter = ref('all')
const brokenAvatars = reactive({})
const operatingSession = ref(null)

const toast = reactive({
  visible: false,
  message: '',
  type: 'success',
  timer: null
})

const showToast = (message, type = 'success', duration = null) => {
  if (toast.timer) clearTimeout(toast.timer)
  toast.message = message
  toast.type = type
  toast.visible = true
  const timeoutMs = Number.isFinite(duration) && duration > 0 ? duration : (type === 'error' ? 7000 : 3500)
  toast.timer = setTimeout(() => {
    toast.visible = false
  }, timeoutMs)
}

const filterTabs = [
  { id: 'all', label: '全部' },
  { id: 'installed', label: '已安装' },
  { id: 'uninstalled', label: '未安装' },
]

const filteredSessions = computed(() => {
  const kw = searchQuery.value.trim().toLowerCase()
  return sessions.value.filter((s) => {
    if (currentFilter.value === 'installed' && !s.installed) return false
    if (currentFilter.value === 'uninstalled' && s.installed) return false
    if (!kw) return true
    return (s.displayName || '').toLowerCase().includes(kw) || s.username.toLowerCase().includes(kw)
  })
})

const installedSessionIds = computed(() => sessions.value.filter(s => s.installed).map(s => s.username))
const uninstalledSessionIds = computed(() => sessions.value.filter(s => !s.installed).map(s => s.username))

const switchTab = (tab) => {
  userSwitchedTab.value = true
  activeTab.value = tab
  if (tab === 'overview' && !feedItems.value.length && !feedLoading.value) {
    void loadFeed()
  }
}

const loadFeed = async ({ append = false, refresh = false, manualToast = false } = {}) => {
  if (!selectedAccount.value) {
    feedItems.value = []
    feedTotal.value = 0
    feedInterceptedTotal.value = 0
    feedGlobalInterceptedTotal.value = 0
    feedNoticeOnlyTotal.value = 0
    feedTodayIntercepted.value = 0
    feedWeekIntercepted.value = 0
    feedSessionCount.value = 0
    feedSessions.value = []
    feedSenders.value = []
    feedHasMore.value = false
    return
  }

  const rid = ++feedRequestSeq
  feedLoading.value = true
  feedError.value = ''
  try {
    const resp = await api.getAntiRevokeMessages({
      account: selectedAccount.value,
      username: feedUsername.value,
      session_type: feedSessionType.value,
      mode: feedMode.value,
      sender: feedSender.value,
      q: feedKeyword.value.trim(),
      limit: 50,
      offset: append ? feedItems.value.length : 0,
      refresh,
      include_all_sessions: true
    })
    if (rid !== feedRequestSeq) return
    const list = Array.isArray(resp?.items) ? resp.items : []
    feedItems.value = append ? [...feedItems.value, ...list] : list
    feedTotal.value = Number(resp?.total || 0)
    feedInterceptedTotal.value = Number(resp?.interceptedTotal || 0)
    feedGlobalInterceptedTotal.value = Number(
      resp?.globalInterceptedTotal != null ? resp.globalInterceptedTotal : (resp?.interceptedTotal || 0)
    )
    feedNoticeOnlyTotal.value = Number(resp?.noticeOnlyTotal || 0)
    feedTodayIntercepted.value = Number(resp?.todayIntercepted || 0)
    feedWeekIntercepted.value = Number(resp?.weekIntercepted || 0)
    feedSessionCount.value = Number(resp?.sessionCount || 0)
    feedHasMore.value = !!resp?.hasMore
    if (Array.isArray(resp?.sessions) && (resp.sessions.length > 0 || !feedUsername.value)) {
      feedSessions.value = resp.sessions
    }
    if (Array.isArray(resp?.senders)) {
      feedSenders.value = resp.senders
    }
    const newestTs = list.reduce((mx, it) => Math.max(mx, Number(it?.revokeTime || 0)), 0)
    markAntiRecallSeen(newestTs)
    if (manualToast) {
      showToast(`已刷新撤回消息总览（共已拦截 ${feedGlobalInterceptedTotal.value} 条）`)
    }
  } catch (err) {
    if (rid === feedRequestSeq) {
      feedError.value = err?.message || '读取撤回消息总览失败'
    }
  } finally {
    if (rid === feedRequestSeq) feedLoading.value = false
  }
}

const setFeedSessionType = (stype) => {
  if (feedSessionType.value === stype) return
  feedSessionType.value = stype
  feedUsername.value = ''
  feedSender.value = ''
  void loadFeed()
}

const setFeedMode = (nextMode) => {
  if (feedMode.value === nextMode) return
  feedMode.value = nextMode
  void loadFeed()
}

const onFeedSessionChange = () => {
  feedSender.value = ''
  void loadFeed()
}

const filterBySession = (username) => {
  const u = String(username || '').trim()
  if (!u) return
  feedUsername.value = u
  feedSender.value = ''
  void loadFeed()
}

const filterBySender = (senderKey) => {
  const s = String(senderKey || '').trim()
  if (!s) return
  feedSender.value = feedSender.value === s ? '' : s
  void loadFeed()
}

const clearFeedSender = () => {
  feedSender.value = ''
  void loadFeed()
}

const resetFeedFilters = () => {
  feedSessionType.value = 'all'
  feedUsername.value = ''
  feedSender.value = ''
  feedKeyword.value = ''
  void loadFeed()
}

const locateInChat = async (item) => {
  const uname = String(item?.sessionUsername || '').trim()
  const anchorId = String(item?.anchorId || '').trim()
  if (!uname) return
  chatLocateTarget.value = {
    account: selectedAccount.value,
    username: uname,
    anchorId,
    label: '防撤回定位',
    seq: Date.now()
  }
  await navigateTo(`/chat/${encodeURIComponent(uname)}`)
}

const refreshData = async (manual = false) => {
  if (!selectedAccount.value) {
    sessions.value = []
    totalCount.value = 0
    installedCount.value = 0
    requiresWechatQuit.value = false
    wechatRunning.value = false
    return
  }

  loading.value = true
  if (manual) busy.value = true
  try {
    const [sessionsRes, configRes] = await Promise.all([
      api.getAntiRevokeSessions(selectedAccount.value, Boolean(manual)),
      api.getAntiRevokeConfig(selectedAccount.value).catch(() => ({ antiRevokeAutoApplyNewGroups: false }))
    ])

    if (sessionsRes?.success) {
      sessions.value = Array.isArray(sessionsRes.sessions) ? sessionsRes.sessions : []
      totalCount.value = Number(sessionsRes.totalCount || sessions.value.length)
      installedCount.value = Number(sessionsRes.installedCount || sessions.value.filter(s => s.installed).length)
      requiresWechatQuit.value = Boolean(sessionsRes.requiresWechatQuit)
      wechatRunning.value = Boolean(sessionsRes.wechatRunning)

      // If no triggers installed yet and user didn't explicitly pick a tab, guide to triggers tab
      if (!userSwitchedTab.value && installedCount.value === 0 && feedInterceptedTotal.value === 0) {
        activeTab.value = 'triggers'
      }
    }

    if (configRes && typeof configRes.antiRevokeAutoApplyNewGroups === 'boolean') {
      autoApplyNewGroups.value = configRes.antiRevokeAutoApplyNewGroups
    }

    if (manual) {
      showToast('防撤回状态已刷新')
    }
  } catch (err) {
    showToast(`刷新状态失败: ${err.message || err}`, 'error')
  } finally {
    loading.value = false
    if (manual) busy.value = false
  }
}

const toggleSession = async (session) => {
  if (busy.value || !selectedAccount.value) return
  operatingSession.value = session.username
  busy.value = true

  const willInstall = !session.installed
  try {
    const fn = willInstall ? api.installAntiRevokeTriggers : api.uninstallAntiRevokeTriggers
    const res = await fn(selectedAccount.value, [session.username])
    if (res?.success) {
      session.installed = willInstall
      installedCount.value = sessions.value.filter(s => s.installed).length
      showToast(willInstall ? `已为「${session.displayName}」安装防撤回` : `已还原「${session.displayName}」的防撤回`)
      await refreshData()
    } else {
      if (res?.code === 'wechat_running') {
        wechatRunning.value = true
      }
      showToast(res?.error || '操作失败', 'error')
    }
  } catch (err) {
    showToast(`操作失败: ${err.message || err}`, 'error')
  } finally {
    operatingSession.value = null
    busy.value = false
  }
}

const installBatch = async (sessionIds) => {
  if (!sessionIds.length || busy.value || !selectedAccount.value) return
  busy.value = true
  try {
    const res = await api.installAntiRevokeTriggers(selectedAccount.value, sessionIds)
    if (res?.success) {
      const ok = res.rows?.filter(r => r.success).length || 0
      const failed = res.rows?.filter(r => !r.success).length || 0
      showToast(`防撤回安装完成，成功 ${ok}${failed ? ` / 失败 ${failed}` : ''}`)
      const successSet = new Set(
        res.rows?.filter(r => r.success).map(r => r.sessionId || r.session_id) || sessionIds
      )
      for (const s of sessions.value) {
        if (successSet.has(s.username)) {
          s.installed = true
        }
      }
      installedCount.value = sessions.value.filter(s => s.installed).length
      await refreshData()
    } else {
      if (res?.code === 'wechat_running') {
        wechatRunning.value = true
      }
      showToast(res?.error || '批量安装失败', 'error')
    }
  } catch (err) {
    showToast(`批量安装失败: ${err.message || err}`, 'error')
  } finally {
    busy.value = false
  }
}

const uninstallBatch = async (sessionIds) => {
  if (!sessionIds.length || busy.value || !selectedAccount.value) return
  busy.value = true
  try {
    const res = await api.uninstallAntiRevokeTriggers(selectedAccount.value, sessionIds)
    if (res?.success) {
      const ok = res.rows?.filter(r => r.success).length || 0
      showToast(`防撤回已还原，成功 ${ok}`)
      const successSet = new Set(
        res.rows?.filter(r => r.success).map(r => r.sessionId || r.session_id) || sessionIds
      )
      for (const s of sessions.value) {
        if (successSet.has(s.username)) {
          s.installed = false
        }
      }
      installedCount.value = sessions.value.filter(s => s.installed).length
      await refreshData()
    } else {
      if (res?.code === 'wechat_running') {
        wechatRunning.value = true
      }
      showToast(res?.error || '批量还原失败', 'error')
    }
  } catch (err) {
    showToast(`批量还原失败: ${err.message || err}`, 'error')
  } finally {
    busy.value = false
  }
}

const toggleAutoApply = async () => {
  if (!selectedAccount.value || configLoading.value) return
  const nextVal = !autoApplyNewGroups.value
  configLoading.value = true
  try {
    const res = await api.setAntiRevokeConfig(selectedAccount.value, nextVal)
    if (res?.success) {
      autoApplyNewGroups.value = nextVal
      showToast(nextVal ? '已开启新群聊自动防撤回' : '已关闭新群聊自动防撤回')
    } else {
      showToast('设置保存失败', 'error')
    }
  } catch (err) {
    showToast(`设置失败: ${err.message || err}`, 'error')
  } finally {
    configLoading.value = false
  }
}

watch(feedKeyword, () => {
  if (feedKeywordTimer) clearTimeout(feedKeywordTimer)
  feedKeywordTimer = setTimeout(() => { void loadFeed() }, 250)
})

watch(selectedAccount, () => {
  feedUsername.value = ''
  feedSender.value = ''
  void Promise.all([refreshData(), loadFeed()])
})

let lastAntiRecallActivateAt = 0
let antiRecallMountedOnce = false

onMounted(async () => {
  privacyStore.init()
  await chatAccounts.ensureLoaded()
  await Promise.all([refreshData(), loadFeed()])
  lastAntiRecallActivateAt = Date.now()
  antiRecallMountedOnce = true
})

onActivated(() => {
  if (!antiRecallMountedOnce) return
  if (!String(route.path || '').startsWith('/antirecall')) return
  const qTab = String(route.query?.tab || '').trim()
  if (qTab === 'overview' || qTab === 'triggers') {
    activeTab.value = qTab
  }
  const qUser = String(route.query?.username || '').trim()
  if (qUser && qUser !== feedUsername.value) {
    activeTab.value = 'overview'
    feedUsername.value = qUser
    feedSender.value = ''
    void loadFeed()
    lastAntiRecallActivateAt = Date.now()
    return
  }
  markAntiRecallSeen()
  if (Date.now() - lastAntiRecallActivateAt > 20000) {
    lastAntiRecallActivateAt = Date.now()
    void Promise.all([refreshData(), loadFeed()])
  }
})
</script>

<style scoped>
.toast-enter-active,
.toast-leave-active {
  transition: all 0.25s cubic-bezier(0.16, 1, 0.3, 1);
}
.toast-enter-from,
.toast-leave-to {
  opacity: 0;
  transform: translateY(12px) scale(0.95);
}
</style>
