<template>
  <div
    class="sidebar-rail theme-scope border-r flex flex-col relative"
    :class="{
      'sidebar-rail--expanded': sidebarExpanded,
      'sidebar-rail--resizing': sidebarResizing,
    }"
    :style="sidebarRailStyle"
  >
    <!-- 右边缘拖拽条：支持左右拖拽调节导航栏宽度并自动记忆 -->
    <div
      class="sidebar-rail-resizer"
      :class="{ 'sidebar-rail-resizer--active': sidebarResizing }"
      title="左右拖拽调整导航栏宽度（双击恢复默认）"
      @pointerdown.stop.prevent="startSidebarResize"
      @dblclick.stop="resetSidebarWidth"
    />
    <div
      v-if="isMacosDesktop"
      class="macos-sidebar-titlebar-spacer"
      aria-hidden="true"
    />
    <div class="flex-1 flex flex-col justify-start pt-0 gap-0">
      <!-- Avatar -->
      <div class="w-full h-[52px] flex items-center justify-center">
        <button
          type="button"
          class="group relative w-[34px] h-[34px] rounded-md overflow-hidden bg-gray-300 flex-shrink-0 ring-1 ring-transparent transition hover:ring-[#07b75b]/40"
          :title="avatarButtonTitle"
          @click="openAccountDialog"
        >
          <img
            v-if="selfAvatarUrl && !isAvatarBroken(selfAvatarUrl)"
            :src="selfAvatarUrl"
            alt="avatar"
            class="w-full h-full object-cover"
            @error="markAvatarBroken(selfAvatarUrl)"
          />
          <div
            v-else
            class="w-full h-full flex items-center justify-center text-white text-xs font-bold"
            :style="{ backgroundColor: '#4B5563' }"
          >
            我
          </div>
        </button>
      </div>

      <!-- 浏览分组标题（仅展开态显示） -->
      <div v-if="sidebarExpanded" class="sidebar-rail-group-label flex items-center justify-between gap-1">
        <span>浏览（可拖拽排序）</span>
        <button
          v-if="isCustomNavOrder"
          type="button"
          class="text-[10px] font-normal text-[#07c160] hover:underline"
          title="恢复默认模块顺序"
          @click.stop="resetNavOrder"
        >
          重置
        </button>
      </div>

      <!-- 可上下拖拽排序的高频主功能模块导航列表 -->
      <div
        v-for="item in primaryNavItems"
        :key="item.id"
        draggable="true"
        class="sidebar-rail-action w-full h-[var(--sidebar-rail-step)] flex items-center justify-center cursor-pointer group relative select-none"
        :class="{
          'opacity-40': draggingNavId === item.id,
          'sidebar-rail-action--drop-before': dragOverNavId === item.id && dragOverPosition === 'before',
          'sidebar-rail-action--drop-after': dragOverNavId === item.id && dragOverPosition === 'after',
        }"
        :title="item.title"
        @click="handleNavClick(item)"
        @pointerenter="prefetchNavRoute(item.id)"
        @dragstart="onNavDragStart(item.id, $event)"
        @dragover.prevent="onNavDragOver(item.id, $event)"
        @drop.prevent="onNavDrop(item.id)"
        @dragend="onNavDragEnd"
      >
        <div class="sidebar-rail-plate relative w-[var(--sidebar-rail-btn)] h-[var(--sidebar-rail-btn)] rounded-md flex items-center justify-center transition-colors bg-transparent">
          <span
            v-if="item.id === 'antirecall' && antiRecallUnreadCount > 0"
            class="pointer-events-none absolute -top-0.5 -right-0.5 z-10 min-w-[16px] h-[16px] px-1 rounded-full bg-amber-500 text-white text-[9.5px] font-bold leading-[16px] text-center tabular-nums shadow-xs"
            :title="`新拦截 ${antiRecallUnreadCount} 条撤回消息`"
          >
            {{ antiRecallUnreadCount > 99 ? '99+' : antiRecallUnreadCount }}
          </span>
          <div
            class="sidebar-rail-icon"
            :class="[item.iconClass || 'w-[var(--sidebar-rail-icon)] h-[var(--sidebar-rail-icon)]', { 'sidebar-rail-icon-active': isNavItemActive(item) }]"
          >
            <svg v-if="item.id === 'chat'" class="w-full h-full" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              <path d="M12 19.8C17.52 19.8 22 15.99 22 11.3C22 6.6 17.52 2.8 12 2.8C6.48 2.8 2 6.6 2 11.3C2 13.29 2.8 15.12 4.15 16.57C4.6 17.05 4.82 17.29 4.92 17.44C5.14 17.79 5.21 17.99 5.23 18.4C5.24 18.59 5.22 18.81 5.16 19.26C5.1 19.75 5.07 19.99 5.13 20.16C5.23 20.49 5.53 20.71 5.87 20.72C6.04 20.72 6.27 20.63 6.72 20.43L8.07 19.86C8.43 19.71 8.61 19.63 8.77 19.59C8.95 19.55 9.04 19.54 9.22 19.54C9.39 19.53 9.64 19.57 10.14 19.65C10.74 19.75 11.37 19.8 12 19.8Z" />
            </svg>
            <svg v-else-if="item.id === 'sns'" class="w-full h-full" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <circle cx="12" cy="12" r="10" />
              <line x1="14.31" y1="8" x2="20.05" y2="17.94" />
              <line x1="9.69" y1="8" x2="21.17" y2="8" />
              <line x1="7.38" y1="12" x2="13.12" y2="2.06" />
              <line x1="9.69" y1="16" x2="3.95" y2="6.06" />
              <line x1="14.31" y1="16" x2="2.83" y2="16" />
              <line x1="16.62" y1="12" x2="10.88" y2="21.94" />
            </svg>
            <svg v-else-if="item.id === 'favorites'" class="w-full h-full" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M6.5 4.5A2.5 2.5 0 0 1 9 2h6a2.5 2.5 0 0 1 2.5 2.5V21L12 17.5 6.5 21V4.5Z" />
            </svg>
            <svg v-else-if="item.id === 'files'" class="w-full h-full" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"></path>
            </svg>
            <svg v-else-if="item.id === 'contacts'" class="w-full h-full" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M17 21v-2a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v2" />
              <circle cx="10" cy="7" r="4" />
              <path d="M23 21v-2a4 4 0 0 0-3-3.87" />
              <path d="M16 3.13a4 4 0 0 1 0 7.75" />
            </svg>
            <svg v-else-if="item.id === 'biz'" class="w-full h-full" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M11 5L6 9H2v6h4l5 4V5z"></path>
              <path d="M19.07 4.93a10 10 0 0 1 0 14.14M15.54 8.46a5 5 0 0 1 0 7.07"></path>
            </svg>
            <svg v-else-if="item.id === 'mini-programs'" class="w-full h-full" viewBox="0 0 1025 1024" fill="currentColor" aria-hidden="true">
              <path d="M740.672 37.504c156.352 0 283.52 115.584 283.52 258.496 0 44.416-13.056 87.872-36.608 127.04-35.648 57.216-92.672 99.584-161.664 119.744a161.408 161.408 0 0 1-45.184 7.36 52.8 52.8 0 0 1-53.76-52.928c0-29.76 23.68-52.864 53.76-52.864 2.112 0 6.528 0 11.904-2.048 46.336-12.8 82.944-39.168 103.424-74.24 13.952-22.144 20.48-46.72 20.48-72.064 0-83.84-78.72-152.512-174.72-152.512a197.76 197.76 0 0 0-94.72 24.32c-50.816 28.544-80.896 76.16-80.896 128.192v443.904c0 89.984-50.752 172.672-134.848 219.328-45.184 25.408-96 38.272-147.712 38.272-156.288 0-283.52-115.648-283.52-258.56 0-44.352 13.12-87.872 36.608-127.04 35.648-57.216 92.736-99.584 161.664-119.68 19.328-5.312 32.384-7.36 45.184-7.36 30.272 0 53.824 23.36 53.824 52.864a52.8 52.8 0 0 1-53.76 52.928c-2.176 0-6.592 0-11.904 2.048-46.4 13.76-82.944 40.32-103.424 74.176-14.016 22.208-20.48 46.72-20.48 72.128 0 83.84 78.72 152.448 175.616 152.448a197.76 197.76 0 0 0 94.784-24.256c50.752-28.608 80.832-76.224 80.832-128.192V296.192c0-89.984 50.752-172.608 134.848-219.328a283.52 283.52 0 0 1 146.752-39.36z" />
            </svg>
            <svg v-else-if="item.id === 'finder'" class="w-full h-full" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <rect x="3" y="5" width="14" height="14" rx="2" />
              <path d="M17 9l4-2v10l-4-2" />
              <path d="M8.5 9.2v5.6L13 12l-4.5-2.8Z" />
            </svg>
            <svg v-else-if="item.id === 'payments'" class="w-full h-full" viewBox="0 0 1109 1024" fill="currentColor" aria-hidden="true">
              <path d="M391.183105 392.073178H42.628017a18.472141 18.472141 0 0 1-14.209339-30.976359l330.651321-355.233477a18.472141 18.472141 0 0 1 31.971013 12.646311v227.349426a18.472141 18.472141 0 0 0 18.472141 18.330047H1089.856308a18.614234 18.614234 0 0 1 18.472141 18.472141v90.93977a18.472141 18.472141 0 0 1-18.472141 18.472141H391.183105z m325.962239 239.853644H1065.700432a18.472141 18.472141 0 0 1 14.209339 30.976359l-330.367134 355.233477a18.472141 18.472141 0 0 1-31.971013-12.646311V778.851388a18.472141 18.472141 0 0 0-18.472141-18.472141H18.472141a18.472141 18.472141 0 0 1-18.472141-18.472141v-91.650237a18.472141 18.472141 0 0 1 18.472141-18.47214h698.673203z" />
            </svg>
            <svg v-else-if="item.id === 'wrapped'" class="w-full h-full" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <rect x="4" y="5" width="16" height="15" rx="2" />
              <path d="M8 3v4" />
              <path d="M16 3v4" />
              <path d="M4 9h16" />
              <path d="M8.5 15l2-2 1.5 1.5 3-3" />
            </svg>
            <svg v-else-if="item.id === 'antirecall'" class="w-full h-full" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
              <path d="m9 12 2 2 4-4" />
            </svg>
            <svg v-else-if="item.id === 'crm'" class="w-full h-full" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
              <circle cx="9" cy="7" r="4" />
              <path d="m16 11 2 2 4-4" />
            </svg>
            <svg v-else-if="item.id === 'automation'" class="w-full h-full" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M13 2 4 14h6l-1 8 9-12h-6l1-8Z" />
            </svg>
            <svg v-else-if="item.id === 'trash'" class="w-full h-full" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <polyline points="3 6 5 6 21 6" />
              <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
              <path d="M10 11v6" />
              <path d="M14 11v6" />
              <path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" />
            </svg>
            <svg v-else-if="item.id === 'export'" class="w-full h-full" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M12 3v11" />
              <path d="M7.5 10.5L12 15l4.5-4.5" />
              <path d="M4 19h16" />
            </svg>
          </div>
        </div>
      </div>

      <!-- 低频功能收纳：「更多」（支持把主栏模块拖入隐藏，也支持内部上下拖拽与拖回主栏） -->
      <div
        class="relative w-full"
        @dragover.prevent="onMoreContainerDragOver"
        @dragleave="moreDragOver = false"
        @drop.prevent="onDropIntoMore()"
      >
        <div
          class="sidebar-rail-action w-full h-[var(--sidebar-rail-step)] flex items-center justify-center cursor-pointer group select-none"
          :class="{ 'ring-2 ring-[#07c160] rounded-md bg-[#07c160]/10': moreDragOver }"
          :title="moreMenuOpen ? '收起更多（可拖拽模块到此隐藏）' : '更多（可拖拽主栏模块到此隐藏）'"
          @click="moreMenuOpen = !moreMenuOpen"
        >
          <div class="sidebar-rail-plate w-[var(--sidebar-rail-btn)] h-[var(--sidebar-rail-btn)] rounded-md flex items-center justify-center transition-colors bg-transparent">
            <div class="sidebar-rail-icon w-[var(--sidebar-rail-icon)] h-[var(--sidebar-rail-icon)]" :class="{ 'sidebar-rail-icon-active': isMoreNavActive }">
              <svg class="w-full h-full" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <circle cx="5" cy="12" r="1.5" fill="currentColor" />
                <circle cx="12" cy="12" r="1.5" fill="currentColor" />
                <circle cx="19" cy="12" r="1.5" fill="currentColor" />
              </svg>
            </div>
          </div>
        </div>

        <!-- 展开态：内联折叠子列表（每项可上下拖拽排序，也可拖回主栏） -->
        <div v-if="moreMenuOpen && sidebarExpanded" class="pl-3 pr-1 pb-1 flex flex-col gap-0.5">
          <div
            v-for="sub in moreNavItems"
            :key="sub.id"
            draggable="true"
            class="w-full px-2.5 py-1.5 rounded-md text-left text-[12px] flex items-center gap-2 cursor-pointer transition-colors hover:bg-black/5 dark:hover:bg-white/10 select-none"
            :class="[
              sub.isActive() ? 'text-[#07c160] font-medium bg-[#07c160]/10' : 'text-[var(--app-text-secondary,#555)]',
              draggingNavId === sub.id ? 'opacity-40' : '',
              dragOverNavId === sub.id && dragOverPosition === 'before' ? 'border-t-2 border-[#07c160]' : '',
              dragOverNavId === sub.id && dragOverPosition === 'after' ? 'border-b-2 border-[#07c160]' : '',
            ]"
            title="可上下拖拽排序，或拖回上方主导航栏"
            @click="onMoreNavClick(sub)"
            @dragstart.stop="onNavDragStart(sub.id, $event)"
            @dragover.stop.prevent="onNavDragOver(sub.id, $event)"
            @drop.stop.prevent="onDropIntoMore(sub.id)"
            @dragend="onNavDragEnd"
          >
            <span class="w-1.5 h-1.5 rounded-full shrink-0" :class="sub.isActive() ? 'bg-[#07c160]' : 'bg-gray-300'" />
            <span class="truncate flex-1">{{ sub.title }}</span>
          </div>
        </div>

        <!-- 收起态：右侧轻浮菜单 -->
        <div
          v-if="moreMenuOpen && !sidebarExpanded"
          class="fixed z-[120] left-[58px] rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] shadow-xl p-1.5 min-w-[148px] flex flex-col gap-0.5"
          style="transform: translateY(-42px);"
        >
          <div class="px-2 py-1 text-[10.5px] text-[var(--app-text-muted,#888)] font-medium">更多模块（可拖拽）</div>
          <button
            v-for="sub in moreNavItems"
            :key="sub.id"
            type="button"
            draggable="true"
            class="w-full px-2.5 py-1.5 rounded-lg text-left text-xs flex items-center justify-between gap-2 transition-colors hover:bg-black/5 dark:hover:bg-white/10"
            :class="sub.isActive() ? 'text-[#07c160] font-medium bg-[#07c160]/10' : 'text-[var(--app-text-primary,#222)]'"
            @click="onMoreNavClick(sub)"
            @dragstart.stop="onNavDragStart(sub.id, $event)"
            @dragover.stop.prevent="onNavDragOver(sub.id, $event)"
            @drop.stop.prevent="onDropIntoMore(sub.id)"
            @dragend="onNavDragEnd"
          >
            <span>{{ sub.title }}</span>
          </button>
        </div>
      </div>

      <div class="mt-auto">
        <!-- 展开 / 收起导航栏 -->
        <div
          class="sidebar-rail-action w-full h-[var(--sidebar-rail-step)] flex items-center justify-center cursor-pointer group"
          :title="sidebarExpanded ? '收起导航栏' : '展开导航栏'"
          @click="toggleSidebarExpanded"
        >
          <div class="sidebar-rail-plate w-[var(--sidebar-rail-btn)] h-[var(--sidebar-rail-btn)] rounded-md flex items-center justify-center transition-colors bg-transparent">
            <svg class="sidebar-rail-icon w-[var(--sidebar-rail-icon)] h-[var(--sidebar-rail-icon)]" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <rect x="3" y="4" width="18" height="16" rx="2" />
              <path d="M9 4v16" />
              <path v-if="sidebarExpanded" d="m15 10-2 2 2 2" />
              <path v-else d="m13 10 2 2-2 2" />
            </svg>
          </div>
        </div>

        <!-- Guide -->
        <div
          class="sidebar-rail-action w-full h-[var(--sidebar-rail-step)] flex items-center justify-center cursor-pointer group"
          title="引导页"
          @click="goGuide"
        >
          <div class="sidebar-rail-plate w-[var(--sidebar-rail-btn)] h-[var(--sidebar-rail-btn)] rounded-md flex items-center justify-center transition-colors bg-transparent">
            <svg class="sidebar-rail-icon w-[var(--sidebar-rail-icon)] h-[var(--sidebar-rail-icon)]" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M3 10.5L12 3l9 7.5" />
              <path d="M5 9.5V20h14V9.5" />
              <path d="M10 20v-6h4v6" />
            </svg>
          </div>
        </div>

        <!-- Settings -->
        <div
          class="sidebar-rail-action w-full h-[var(--sidebar-rail-step)] flex items-center justify-center cursor-pointer group"
          @click="goSettings"
          title="设置"
        >
          <div class="sidebar-rail-plate w-[var(--sidebar-rail-btn)] h-[var(--sidebar-rail-btn)] rounded-md flex items-center justify-center transition-colors bg-transparent">
            <svg class="sidebar-rail-icon w-[var(--sidebar-rail-icon)] h-[var(--sidebar-rail-icon)]" :class="{ 'sidebar-rail-icon-active': settingsDialogOpen }" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5">
              <path
                stroke-linecap="round"
                stroke-linejoin="round"
                d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z"
              />
              <path stroke-linecap="round" stroke-linejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
            </svg>
          </div>
        </div>
      </div>
    </div>
  </div>

  <div
    v-if="accountDialogOpen"
    class="account-info-dialog theme-scope fixed inset-0 z-[130] flex items-center justify-center bg-black/35 px-4"
    @click.self="closeAccountDialog"
  >
    <div class="account-info-dialog-panel w-full max-w-[520px] overflow-hidden rounded-[12px] border border-[#e7e7e7] bg-white shadow-2xl">
      <div class="flex items-center justify-between border-b border-[#efefef] px-4 py-3">
        <div class="text-[14px] font-semibold text-[#222]">账号切换</div>
        <button
          type="button"
          class="flex h-7 w-7 items-center justify-center rounded-md text-[#888] transition hover:bg-[#f2f2f2] hover:text-[#222]"
          title="关闭"
          :disabled="accountDeleteLoading"
          @click="closeAccountDialog"
        >
          <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
            <path d="M6 6l12 12M18 6L6 18" />
          </svg>
        </button>
      </div>

      <div class="space-y-3 px-4 py-4">
        <div class="rounded-[10px] border border-[#ededed] bg-[#fafafa] p-2">
          <div class="mb-2 flex items-center justify-between px-1">
            <div class="text-[12px] font-medium text-[#444]">可切换账号</div>
            <button
              type="button"
              class="text-[11px] text-[#07b75b] hover:text-[#04994c] disabled:cursor-not-allowed disabled:opacity-50"
              :disabled="chatAccounts.loading"
              @click="refreshSwitchableAccounts"
            >
              {{ chatAccounts.loading ? '刷新中...' : '刷新' }}
            </button>
          </div>

          <div v-if="chatAccounts.loading && !switchableAccountItems.length" class="px-1 py-2 text-[12px] text-[#7a7a7a]">
            正在加载可切换账号...
          </div>
          <div v-else-if="!switchableAccountItems.length" class="space-y-1 px-1 py-2">
            <div class="text-[12px] text-[#666]">暂无可切换账号</div>
            <div class="text-[11px] leading-relaxed text-[#8a8a8a]">
              完成数据库解密（或保存数据库密钥）的微信账号都会出现在这里供一键切换。
            </div>
            <ErrorNotice v-if="chatAccounts.error" :message="chatAccounts.error" compact class="text-[11px] text-red-600" />
          </div>
          <div v-else class="max-h-[260px] space-y-1 overflow-y-auto pr-1">
            <button
              v-for="item in switchableAccountItems"
              :key="item.account"
              type="button"
              class="flex w-full items-center gap-3 rounded-[8px] border px-2.5 py-2 text-left transition"
              :class="item.active ? 'border-[#07b75b]/45 bg-[#ecfff5]' : 'border-transparent bg-white hover:border-[#e4e4e4] hover:bg-[#f7f7f7]'"
              :disabled="accountDeleteLoading"
              @click="selectAccountFromDialog(item.account)"
            >
              <div class="h-[38px] w-[38px] shrink-0 overflow-hidden rounded-md bg-gray-300">
                <img
                  v-if="item.avatarUrl && !isAvatarBroken(item.avatarUrl)"
                  :src="item.avatarUrl"
                  alt="avatar"
                  class="h-full w-full object-cover"
                  loading="lazy"
                  @error="markAvatarBroken(item.avatarUrl)"
                />
                <div
                  v-else
                  class="flex h-full w-full items-center justify-center text-xs font-bold text-white"
                  :style="{ backgroundColor: '#4B5563' }"
                >
                  {{ accountFallbackText(item.displayName || item.account) }}
                </div>
              </div>
              <div class="min-w-0 flex-1">
                <div class="truncate text-[13px] font-semibold text-[#222]">{{ item.displayName || item.account }}</div>
                <div class="truncate text-[10px] text-[#8a8a8a]">{{ item.account }}</div>
              </div>
              <div class="flex shrink-0 items-center gap-1">
                <span
                  class="rounded-full px-1.5 py-0.5 text-[10px] font-medium"
                  :class="item.dbReady ? 'bg-[#eefbf4] text-[#07964c]' : 'bg-gray-100 text-gray-500'"
                >DB</span>
                <span
                  class="rounded-full px-1.5 py-0.5 text-[10px] font-medium"
                  :class="item.imageReady ? 'bg-[#eefbf4] text-[#07964c]' : 'bg-amber-50 text-amber-700'"
                  :title="item.imageReady ? '图片密钥已就绪' : '图片密钥尚未配置（可正常查看文字/语音，如需看加密图可点下方检测补配）'"
                >{{ item.imageReady ? '图片' : '图片未配' }}</span>
              </div>
            </button>
          </div>

          <div class="mt-2 flex items-center gap-2 border-t border-[#ececec] pt-2">
            <button
              type="button"
              class="flex-1 rounded-[8px] bg-[#07C160] px-3 py-1.5 text-[12px] font-medium text-white transition hover:bg-[#06AD56] disabled:cursor-not-allowed disabled:opacity-50"
              :disabled="accountDeleteLoading"
              @click="goDetectAnotherAccount"
            >
              + 检测并接入其他微信账号
            </button>
            <button
              type="button"
              class="rounded-[8px] border border-[#dcdcdc] bg-white px-3 py-1.5 text-[12px] text-[#444] transition hover:border-[#07C160] hover:text-[#07C160] disabled:cursor-not-allowed disabled:opacity-50"
              :disabled="accountDeleteLoading"
              @click="goImportFromDialog"
            >
              导入备份
            </button>
          </div>
          <div class="mt-1 px-1 text-[10.5px] leading-relaxed text-[#8a8a8a]">
            电脑上登录了多个微信？点击「检测并接入其他微信账号」完成密钥获取与解密后，所有已接入账号都会列在上方供一键切换。
          </div>
        </div>

        <div v-if="accountInfoLoading" class="text-[12px] text-[#7a7a7a]">正在加载账号信息...</div>
        <template v-else>
          <div class="flex items-center gap-3">
            <div class="w-[42px] h-[42px] rounded-md overflow-hidden bg-gray-300 flex-shrink-0">
              <img
                v-if="selfAvatarUrl && !isAvatarBroken(selfAvatarUrl)"
                :src="selfAvatarUrl"
                alt="avatar"
                class="w-full h-full object-cover"
                @error="markAvatarBroken(selfAvatarUrl)"
              />
              <div
                v-else
                class="w-full h-full flex items-center justify-center text-white text-xs font-bold"
                :style="{ backgroundColor: '#4B5563' }"
              >
                我
              </div>
            </div>
            <div class="min-w-0 flex-1">
              <div class="truncate text-[14px] font-semibold text-[#222]">{{ selectedAccountDisplayName || selectedAccount || '未选择账号' }}</div>
              <div v-if="selectedAccountDisplayName" class="mt-0.5 truncate text-[11px] text-[#8a8a8a]">{{ selectedAccount }}</div>
              <div v-else class="mt-0.5 text-[11px] text-[#8a8a8a]">账号标识（wxid）</div>
            </div>
          </div>

            <div class="rounded-[8px] border border-[#ededed] bg-[#fafafa] px-3 py-2 text-[12px] text-[#5f5f5f] space-y-1.5">
            <div class="flex items-start justify-between gap-3">
              <span class="text-[#8a8a8a] shrink-0">本地解密库数量</span>
              <span class="font-medium text-[#333]">{{ accountInfo?.database_count ?? '—' }}</span>
            </div>
            <div class="flex items-start justify-between gap-3">
              <span class="text-[#8a8a8a] shrink-0">数据目录</span>
              <span class="break-all text-right text-[#444]">{{ accountDataPath }}</span>
            </div>
            <div class="flex items-start justify-between gap-3">
              <span class="text-[#8a8a8a] shrink-0">最近会话库更新时间</span>
              <span class="text-[#444]">{{ sessionUpdatedAtText }}</span>
            </div>
          </div>
        </template>

        <div class="rounded-[8px] border border-amber-200 bg-amber-50 px-3 py-2 text-[12px] leading-relaxed text-amber-900">
          仅删除本项目中的该账号解析数据和缓存，不会删除微信客户端中的任何聊天内容或账号数据。
        </div>

        <button
          type="button"
          class="w-full rounded-[8px] border border-red-200 bg-red-50 px-3 py-2 text-[12px] font-medium text-red-700 transition hover:bg-red-100 disabled:cursor-not-allowed disabled:opacity-50"
          :disabled="!selectedAccount || accountDeleteLoading"
          @click="deleteCurrentAccountData"
        >
          {{ accountDeleteLoading ? '删除中...' : '删除当前账号的项目数据' }}
        </button>
        <div class="text-[11px] text-[#8a8a8a]">删除成功后将自动返回引导页。</div>

        <ErrorNotice v-if="accountInfoError" :message="accountInfoError" compact class="text-[11px] text-red-600" />
        <ErrorNotice v-if="accountDeleteError" :message="accountDeleteError" compact class="text-[11px] text-red-600" />
      </div>
    </div>
  </div>

  <GlobalExportDialog v-if="showGlobalExportEntry" :open="exportDialogOpen" @close="closeExportDialog" />
</template>

<script setup>
import { storeToRefs } from 'pinia'
import { buildAccountAvatarUrl } from '~/lib/account-avatar'
import { useChatAccountsStore } from '~/stores/chatAccounts'
import { usePrivacyStore } from '~/stores/privacy'
import { useThemeStore } from '~/stores/theme'

const route = useRoute()

const chatAccounts = useChatAccountsStore()
const {
  selectedAccount,
  switchableAccounts,
  accountInfoByName,
} = storeToRefs(chatAccounts)

const privacyStore = usePrivacyStore()
const { privacyMode } = storeToRefs(privacyStore)

const themeStore = useThemeStore()
themeStore.init()

// 主题存在 localStorage 里，服务端渲染时无从得知，而 Vue 不会修正 hydration
// 的属性不一致 —— 直接绑 isDark 的话，深色下这里会一直挂着「切换深色模式」。
// 挂载后再给标题，避免服务端先写死一个反的值。
const themeMounted = ref(false)
onMounted(() => { themeMounted.value = true })
const themeToggleTitle = computed(() => {
  if (!themeMounted.value) return '切换深色/浅色模式'
  return themeStore.isDark ? '切换浅色模式' : '切换深色模式'
})

const { open: settingsDialogOpen, openDialog: openSettingsDialog } = useSettingsDialog()
const { getChatAccountInfo, deleteChatAccount, getAntiRevokeUnreadBadge } = useApi()

const showGlobalExportEntry = true
const accountDialogOpen = ref(false)
const exportDialogOpen = ref(false)
const accountInfoLoading = ref(false)
const accountInfoError = ref('')
const accountInfo = ref(null)
const accountDeleteLoading = ref(false)
const accountDeleteError = ref('')
const accountInfoApiUnsupported = ref(false)
const deleteAccountApiUnsupported = ref(false)
const brokenAvatarUrls = ref({})
const isMacosDesktop = ref(false)

const normalizeAccountName = (value) => String(value || '').trim()

const accountDataPath = computed(() => {
  const info = accountInfo.value || {}
  return String(
    info.dataSourcePath
    || info.dbStoragePath
    || info.wxidDir
    || info.path
    || (selectedAccount.value ? `output/databases/${selectedAccount.value}` : '—')
  )
})

const avatarButtonTitle = computed(() => {
  const count = Array.isArray(switchableAccounts.value) ? switchableAccounts.value.length : 0
  if (count > 1) return '切换账号'
  return '账号信息'
})

const accountAvatarUrl = (account, info = null) => {
  const acc = normalizeAccountName(account)
  if (!acc) return ''
  const resolvedInfo = info || accountInfoByName.value?.[acc] || null
  return buildAccountAvatarUrl(apiBase, acc, resolvedInfo)
}

const accountDisplayName = (account, info = null) => {
  const acc = normalizeAccountName(account)
  const source = info && typeof info === 'object' ? info : {}
  const candidate = normalizeAccountName(
    source.selfDisplayName
    || source.self_display_name
    || source.nickname
    || source.nickName
    || source.nick_name
    || source.displayName
    || source.display_name
  )
  return candidate && candidate.toLowerCase() !== acc.toLowerCase() ? candidate : ''
}

const accountFallbackText = (account) => {
  const value = normalizeAccountName(account)
  if (!value) return '我'
  return value.slice(0, 1).toUpperCase()
}

const switchableAccountItems = computed(() => {
  const list = Array.isArray(switchableAccounts.value) ? switchableAccounts.value : []
  return list
    .map((account) => normalizeAccountName(account))
    .filter(Boolean)
    .map((account) => {
      const info = accountInfoByName.value?.[account] || null
      return {
        account,
        active: account === normalizeAccountName(selectedAccount.value),
        displayName: accountDisplayName(account, info),
        avatarUrl: accountAvatarUrl(account, info),
        dbReady: !!(info?.dbKeyPresent || info?.hasDecryptedDbs || Number(info?.database_count || 0) > 0),
        imageReady: !!(info?.imageKeyPresent),
      }
    })
})

const isAvatarBroken = (url) => !!brokenAvatarUrls.value[String(url || '')]

const markAvatarBroken = (url) => {
  const key = String(url || '').trim()
  if (!key) return
  brokenAvatarUrls.value = { ...brokenAvatarUrls.value, [key]: true }
}

const sessionUpdatedAtText = computed(() => {
  const ts = Number(accountInfo.value?.session_updated_at || 0)
  if (!Number.isFinite(ts) || ts <= 0) return '—'
  try {
    return new Date(ts * 1000).toLocaleString('zh-CN')
  } catch {
    return '—'
  }
})

const isNotFoundError = (error) => {
  const status = Number(
    error?.statusCode
    ?? error?.status
    ?? error?.response?.status
    ?? error?.data?.statusCode
    ?? 0
  )
  return status === 404
}

const loadAccountInfoByDesktopBridge = async (account) => {
  if (!process.client || typeof window === 'undefined') return null
  if (!window.wechatDesktop?.getAccountInfo) return null
  const res = await window.wechatDesktop.getAccountInfo(account)
  return res && typeof res === 'object' ? res : null
}

const loadAccountInfo = async () => {
  accountInfoLoading.value = true
  accountInfoError.value = ''
  const account = String(selectedAccount.value || '').trim()
  if (!account) {
    accountInfo.value = null
    accountInfoLoading.value = false
    return
  }
  try {
    let lastError = null
    if (!accountInfoApiUnsupported.value) {
      try {
        const res = await getChatAccountInfo({ account })
        if (res?.status !== 'success') {
          throw new Error(res?.message || '读取账号信息失败')
        }
        accountInfo.value = res
        return
      } catch (e) {
        lastError = e
        if (isNotFoundError(e)) {
          accountInfoApiUnsupported.value = true
        }
      }
    }

    try {
      const fallback = await loadAccountInfoByDesktopBridge(account)
      if (fallback?.status === 'success') {
        accountInfo.value = fallback
        accountInfoError.value = ''
        return
      }
      if (fallback && fallback?.status && fallback.status !== 'success') {
        lastError = new Error(fallback?.message || '读取账号信息失败')
      } else if (!lastError) {
        lastError = new Error('读取账号信息失败')
      }
    } catch (fallbackErr) {
      if (!lastError) {
        lastError = fallbackErr
      }
    }

    accountInfo.value = null
    accountInfoError.value = lastError?.message || '读取账号信息失败'
  } finally {
    accountInfoLoading.value = false
  }
}

const deleteAccountDataByDesktopBridge = async (account) => {
  if (!process.client || typeof window === 'undefined') return null
  if (!window.wechatDesktop?.deleteAccountData) return null
  const res = await window.wechatDesktop.deleteAccountData(account)
  return res && typeof res === 'object' ? res : { status: 'success' }
}

const openAccountDialog = async () => {
  accountDialogOpen.value = true
  accountDeleteError.value = ''
  await chatAccounts.ensureLoaded({ force: true })
  await loadAccountInfo()
}

const openExportDialog = () => {
  exportDialogOpen.value = true
}

const closeAccountDialog = () => {
  if (accountDeleteLoading.value) return
  accountDialogOpen.value = false
}

const closeExportDialog = () => {
  exportDialogOpen.value = false
}

watch(selectedAccount, () => {
  if (!accountDialogOpen.value) return
  void loadAccountInfo()
})

onMounted(async () => {
  isMacosDesktop.value = window?.wechatDesktop?.platform === 'darwin'
  restoreSidebarLayout()
  await chatAccounts.ensureLoaded()
  if (process.client && typeof window !== 'undefined') {
    window.addEventListener('keydown', onWindowKeydown)
  }
})

onBeforeUnmount(() => {
  if (sidebarResizeCleanup) sidebarResizeCleanup()
  if (!process.client || typeof window === 'undefined') return
  window.removeEventListener('keydown', onWindowKeydown)
})

const apiBase = useApiBase()

const selfAvatarUrl = computed(() => {
  const acc = String(selectedAccount.value || '').trim()
  if (!acc) return ''
  return accountAvatarUrl(acc, accountInfo.value || accountInfoByName.value?.[acc] || null)
})

const selectedAccountDisplayName = computed(() => {
  const acc = String(selectedAccount.value || '').trim()
  if (!acc) return ''
  return accountDisplayName(acc, accountInfo.value || accountInfoByName.value?.[acc] || null)
})

const refreshSwitchableAccounts = async () => {
  await chatAccounts.ensureLoaded({ force: true })
}

const selectAccountFromDialog = async (account) => {
  const next = normalizeAccountName(account)
  if (!next || accountDeleteLoading.value) return
  if (next === normalizeAccountName(selectedAccount.value)) return

  accountInfoError.value = ''
  accountDeleteError.value = ''
  accountInfo.value = null
  chatAccounts.setSelectedAccount(next)
}

const isChatRoute = computed(() => route.path?.startsWith('/chat'))
const isSnsRoute = computed(() => route.path?.startsWith('/sns'))
const isFavoritesRoute = computed(() => route.path?.startsWith('/favorites'))
const isFilesRoute = computed(() => route.path?.startsWith('/files'))
const isContactsRoute = computed(() => route.path?.startsWith('/contacts'))
const isBizRoute = computed(() => route.path?.startsWith('/biz')) // 新增
const isMiniProgramsRoute = computed(() => route.path?.startsWith('/mini-programs'))
const isFinderRoute = computed(() => route.path?.startsWith('/finder'))
const isPaymentsRoute = computed(() => route.path?.startsWith('/payments'))
const isWrappedRoute = computed(() => route.path?.startsWith('/wrapped'))
const isAntiRecallRoute = computed(() => route.path?.startsWith('/antirecall'))
const isCrmRoute = computed(() =>
  route.path?.startsWith('/crm')
  || route.path?.startsWith('/persona')
  || route.path?.startsWith('/knowledge')
  || route.path?.startsWith('/followup')
)

const goChat = async () => { await navigateTo('/chat') }
const goSns = async () => { await navigateTo('/sns') }
const goFavorites = async () => { await navigateTo('/favorites') }
const goFiles = async () => { await navigateTo('/files') }
const goContacts = async () => { await navigateTo('/contacts') }
const goBiz = async () => { await navigateTo('/biz') }
const goMiniPrograms = async () => { await navigateTo('/mini-programs') }
const goFinder = async () => { await navigateTo('/finder') }
const goPayments = async () => { await navigateTo('/payments') }
const goWrapped = async () => { await navigateTo('/wrapped') }
const goAntiRecall = async () => { await navigateTo('/antirecall') }
const goCrm = async () => { await navigateTo('/crm') }
const isAutomationRoute = computed(() => route.path?.startsWith('/automation'))
const goAutomation = async () => { await navigateTo('/automation') }
const goGuide = async () => { await navigateTo({ path: '/', query: { stay: '1' } }) }
const goDetectAnotherAccount = async () => {
  accountDialogOpen.value = false
  await navigateTo('/detection-result')
}
const goImportFromDialog = async () => {
  accountDialogOpen.value = false
  await navigateTo('/import')
}
const goSettings = () => { openSettingsDialog() }

const onWindowKeydown = (event) => {
  if (event?.key !== 'Escape') return
  if (exportDialogOpen.value) {
    return
  }
  event.preventDefault()
  if (accountDialogOpen.value) {
    closeAccountDialog()
  }
}

const deleteCurrentAccountData = async () => {
  const account = String(selectedAccount.value || '').trim()
  if (!account || accountDeleteLoading.value) return

  if (process.client && typeof window !== 'undefined') {
    const confirmed = window.confirm(
      '将删除当前账号在本项目中的数据（解析缓存、导出缓存等），不会删除微信客户端内容。确认删除吗？'
    )
    if (!confirmed) return
  }

  accountDeleteLoading.value = true
  accountDeleteError.value = ''
  try {
    let deleted = false
    let lastError = null

    if (!deleteAccountApiUnsupported.value) {
      try {
        const apiRes = await deleteChatAccount({ account })
        if (apiRes?.status && apiRes.status !== 'success') {
          throw new Error(apiRes?.message || '删除账号数据失败')
        }
        deleted = true
      } catch (apiErr) {
        lastError = apiErr
        if (isNotFoundError(apiErr)) {
          deleteAccountApiUnsupported.value = true
        }
      }
    }

    if (!deleted) {
      const desktopRes = await deleteAccountDataByDesktopBridge(account)
      if (!desktopRes) {
        throw lastError || new Error('删除账号数据失败')
      }
      if (desktopRes?.status && desktopRes.status !== 'success') {
        throw new Error(desktopRes?.message || '删除账号数据失败')
      }
    }

    accountDialogOpen.value = false
    await chatAccounts.ensureLoaded({ force: true })
    await navigateTo({ path: '/', query: { stay: '1' } })
  } catch (e) {
    accountDeleteError.value = e?.message || '删除账号数据失败'
  } finally {
    accountDeleteLoading.value = false
  }
}

const SIDEBAR_WIDTH_KEY = 'wda_sidebar_rail_width_v1'
const SIDEBAR_COLLAPSED_WIDTH = 52
const SIDEBAR_DEFAULT_EXPANDED_WIDTH = 184
const SIDEBAR_MIN_EXPANDED_WIDTH = 108
const SIDEBAR_MAX_EXPANDED_WIDTH = 280
const SIDEBAR_COLLAPSE_THRESHOLD = 84

const sidebarExpanded = ref(false)
const sidebarExpandedWidth = ref(SIDEBAR_DEFAULT_EXPANDED_WIDTH)
const sidebarResizing = ref(false)
let sidebarResizeCleanup = null

const restoreSidebarLayout = () => {
  if (!process.client || typeof window === 'undefined') return
  try {
    sidebarExpanded.value = window.localStorage.getItem('ui.sidebarExpanded') === '1'
    const savedW = Number(window.localStorage.getItem(SIDEBAR_WIDTH_KEY))
    if (Number.isFinite(savedW) && savedW >= SIDEBAR_MIN_EXPANDED_WIDTH && savedW <= SIDEBAR_MAX_EXPANDED_WIDTH) {
      sidebarExpandedWidth.value = Math.round(savedW)
    }
  } catch {}
}

restoreSidebarLayout()

const persistSidebarLayout = () => {
  if (!process.client || typeof window === 'undefined') return
  try {
    window.localStorage.setItem('ui.sidebarExpanded', sidebarExpanded.value ? '1' : '0')
    window.localStorage.setItem(SIDEBAR_WIDTH_KEY, String(Math.round(sidebarExpandedWidth.value)))
  } catch {}
}

const sidebarRailStyle = computed(() => {
  const w = sidebarExpanded.value ? sidebarExpandedWidth.value : SIDEBAR_COLLAPSED_WIDTH
  return {
    width: `${w}px`,
    minWidth: `${w}px`,
    maxWidth: `${w}px`,
  }
})

const toggleSidebarExpanded = () => {
  sidebarExpanded.value = !sidebarExpanded.value
  persistSidebarLayout()
}

const resetSidebarWidth = () => {
  sidebarExpandedWidth.value = SIDEBAR_DEFAULT_EXPANDED_WIDTH
  sidebarExpanded.value = true
  persistSidebarLayout()
}

const startSidebarResize = (e) => {
  if (!process.client || typeof window === 'undefined') return
  if (sidebarResizeCleanup) sidebarResizeCleanup()
  const startX = e.clientX
  const startW = sidebarExpanded.value ? sidebarExpandedWidth.value : SIDEBAR_COLLAPSED_WIDTH
  sidebarResizing.value = true

  const onMove = (ev) => {
    const rawW = Math.round(startW + (ev.clientX - startX))
    if (rawW < SIDEBAR_COLLAPSE_THRESHOLD) {
      sidebarExpanded.value = false
    } else {
      sidebarExpanded.value = true
      sidebarExpandedWidth.value = Math.max(
        SIDEBAR_MIN_EXPANDED_WIDTH,
        Math.min(SIDEBAR_MAX_EXPANDED_WIDTH, rawW)
      )
    }
    persistSidebarLayout()
  }

  const onUp = () => {
    sidebarResizing.value = false
    persistSidebarLayout()
    if (sidebarResizeCleanup) sidebarResizeCleanup()
  }

  document.body.style.cursor = 'col-resize'
  document.body.style.userSelect = 'none'
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
  sidebarResizeCleanup = () => {
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    document.body.style.cursor = ''
    document.body.style.userSelect = ''
    sidebarResizeCleanup = null
  }
}

const NAV_ORDER_STORAGE_KEY = 'wda_sidebar_nav_order_v1'
const MORE_IDS_STORAGE_KEY = 'wda_sidebar_more_ids_v1'
const DEFAULT_NAV_ORDER = [
  'chat', 'crm', 'automation', 'sns', 'favorites', 'files', 'contacts', 'biz',
  'mini-programs', 'finder', 'payments', 'wrapped', 'antirecall', 'trash', 'export',
]
const DEFAULT_MORE_IDS = ['biz', 'mini-programs', 'finder', 'wrapped', 'trash']

const loadSavedMoreIds = () => {
  if (!process.client || typeof window === 'undefined') return [...DEFAULT_MORE_IDS]
  try {
    const raw = window.localStorage.getItem(MORE_IDS_STORAGE_KEY)
    if (!raw) return [...DEFAULT_MORE_IDS]
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return [...DEFAULT_MORE_IDS]
    const validSet = new Set(DEFAULT_NAV_ORDER)
    return parsed.filter((id) => typeof id === 'string' && validSet.has(id))
  } catch {
    return [...DEFAULT_MORE_IDS]
  }
}

const moreNavIds = ref(loadSavedMoreIds())
const moreDragOver = ref(false)
const persistMoreIds = (ids) => {
  if (!process.client || typeof window === 'undefined') return
  try { window.localStorage.setItem(MORE_IDS_STORAGE_KEY, JSON.stringify(ids)) } catch {}
}

const loadSavedNavOrder = () => {
  if (!process.client || typeof window === 'undefined') return [...DEFAULT_NAV_ORDER]
  try {
    const raw = window.localStorage.getItem(NAV_ORDER_STORAGE_KEY)
    if (!raw) return [...DEFAULT_NAV_ORDER]
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return [...DEFAULT_NAV_ORDER]
    const validSet = new Set(DEFAULT_NAV_ORDER)
    const migrated = parsed.map((id) => (id === 'persona' || id === 'followup' || id === 'knowledge' ? 'crm' : id))
    const cleaned = []
    for (const id of migrated) {
      if (typeof id === 'string' && validSet.has(id) && !cleaned.includes(id)) cleaned.push(id)
    }
    for (const id of DEFAULT_NAV_ORDER) {
      if (!cleaned.includes(id)) cleaned.push(id)
    }
    return cleaned
  } catch {
    return [...DEFAULT_NAV_ORDER]
  }
}

const navOrder = ref(loadSavedNavOrder())
const draggingNavId = ref('')
const dragOverNavId = ref('')
const dragOverPosition = ref('before')

const persistNavOrder = (ids) => {
  if (!process.client || typeof window === 'undefined') return
  try {
    window.localStorage.setItem(NAV_ORDER_STORAGE_KEY, JSON.stringify(ids))
  } catch {}
}

const isCustomNavOrder = computed(() => {
  if (navOrder.value.length !== DEFAULT_NAV_ORDER.length) return true
  if (navOrder.value.some((id, idx) => id !== DEFAULT_NAV_ORDER[idx])) return true
  if (moreNavIds.value.length !== DEFAULT_MORE_IDS.length) return true
  return moreNavIds.value.some((id) => !DEFAULT_MORE_IDS.includes(id))
})

const resetNavOrder = () => {
  navOrder.value = [...DEFAULT_NAV_ORDER]
  moreNavIds.value = [...DEFAULT_MORE_IDS]
  if (process.client && typeof window !== 'undefined') {
    try {
      window.localStorage.removeItem(NAV_ORDER_STORAGE_KEY)
      window.localStorage.removeItem(MORE_IDS_STORAGE_KEY)
    } catch {}
  }
}

const isTrashRoute = computed(() => route.path.startsWith('/trash'))
const goTrash = () => { void navigateTo('/trash') }

const navItemRegistry = computed(() => ({
  chat: { id: 'chat', title: '聊天', isActive: () => isChatRoute.value, onClick: goChat },
  sns: { id: 'sns', title: '朋友圈', isActive: () => isSnsRoute.value, onClick: goSns },
  favorites: { id: 'favorites', title: '收藏', isActive: () => isFavoritesRoute.value, onClick: goFavorites },
  files: { id: 'files', title: '文件管理', isActive: () => isFilesRoute.value, onClick: goFiles },
  contacts: { id: 'contacts', title: '联系人', isActive: () => isContactsRoute.value, onClick: goContacts },
  biz: { id: 'biz', title: '服务号', isActive: () => isBizRoute.value, onClick: goBiz },
  'mini-programs': { id: 'mini-programs', title: '小程序', iconClass: 'sidebar-rail-icon-mini-program w-[18px] h-[18px]', isActive: () => isMiniProgramsRoute.value, onClick: goMiniPrograms },
  finder: { id: 'finder', title: '视频号 / 直播', isActive: () => isFinderRoute.value, onClick: goFinder },
  payments: { id: 'payments', title: '转账 / 红包', iconClass: 'w-[16px] h-[16px]', isActive: () => isPaymentsRoute.value, onClick: goPayments },
  wrapped: { id: 'wrapped', title: '年度总结', isActive: () => isWrappedRoute.value, onClick: goWrapped },
  antirecall: { id: 'antirecall', title: '防撤回', isActive: () => isAntiRecallRoute.value, onClick: goAntiRecall },
  crm: { id: 'crm', title: '私域营销', isActive: () => isCrmRoute.value, onClick: goCrm },
  automation: { id: 'automation', title: '自动化中心', isActive: () => isAutomationRoute.value, onClick: goAutomation },
  trash: { id: 'trash', title: '回收站', isActive: () => isTrashRoute.value, onClick: goTrash },
  export: { id: 'export', title: '导出', isActive: () => exportDialogOpen.value, onClick: openExportDialog, visible: () => showGlobalExportEntry.value },
}))

const orderedNavItems = computed(() => {
  const reg = navItemRegistry.value
  return navOrder.value
    .map((id) => reg[id])
    .filter((item) => item && (typeof item.visible !== 'function' || item.visible()))
})

const onNavDragStart = (id, event) => {
  draggingNavId.value = id
  dragOverNavId.value = ''
  try {
    event?.dataTransfer?.setData('text/plain', id)
    if (event?.dataTransfer) event.dataTransfer.effectAllowed = 'move'
  } catch {}
}

const onNavDragOver = (targetId, event) => {
  if (!draggingNavId.value || draggingNavId.value === targetId) return
  const rect = event?.currentTarget?.getBoundingClientRect?.()
  if (rect && event?.clientY != null) {
    dragOverPosition.value = (event.clientY - rect.top) < rect.height / 2 ? 'before' : 'after'
  }
  dragOverNavId.value = targetId
}

const onNavDrop = (targetId) => {
  const sourceId = draggingNavId.value
  if (!sourceId || sourceId === targetId) {
    onNavDragEnd()
    return
  }
  // 拖到主栏项时，如果原属于「更多」，则自动移出「更多」回到主栏
  if (moreNavIds.value.includes(sourceId)) {
    moreNavIds.value = moreNavIds.value.filter((id) => id !== sourceId)
    persistMoreIds(moreNavIds.value)
  }
  const next = navOrder.value.filter((id) => id !== sourceId)
  let targetIdx = next.indexOf(targetId)
  if (targetIdx === -1) {
    next.push(sourceId)
  } else {
    if (dragOverPosition.value === 'after') targetIdx += 1
    next.splice(targetIdx, 0, sourceId)
  }
  navOrder.value = next
  persistNavOrder(next)
  onNavDragEnd()
}

const onMoreContainerDragOver = () => {
  if (draggingNavId.value) moreDragOver.value = true
}

const onDropIntoMore = (targetSubId = '') => {
  const sourceId = draggingNavId.value
  moreDragOver.value = false
  if (!sourceId) {
    onNavDragEnd()
    return
  }
  if (!moreNavIds.value.includes(sourceId)) {
    moreNavIds.value = [...moreNavIds.value, sourceId]
    persistMoreIds(moreNavIds.value)
  }
  if (targetSubId && targetSubId !== sourceId) {
    const next = navOrder.value.filter((id) => id !== sourceId)
    let targetIdx = next.indexOf(targetSubId)
    if (targetIdx === -1) {
      next.push(sourceId)
    } else {
      if (dragOverPosition.value === 'after') targetIdx += 1
      next.splice(targetIdx, 0, sourceId)
    }
    navOrder.value = next
    persistNavOrder(next)
  }
  moreMenuOpen.value = true
  onNavDragEnd()
}

const onNavDragEnd = () => {
  draggingNavId.value = ''
  dragOverNavId.value = ''
  moreDragOver.value = false
}

const optimisticNavId = ref('')
const isNavItemActive = (item) => {
  if (!item) return false
  if (optimisticNavId.value) return optimisticNavId.value === item.id
  return Boolean(item.isActive?.())
}
const NAV_PREFETCH_ROUTES = {
  chat: '/chat',
  sns: '/sns',
  favorites: '/favorites',
  files: '/files',
  contacts: '/contacts',
  biz: '/biz',
  'mini-programs': '/mini-programs',
  finder: '/finder',
  payments: '/payments',
  wrapped: '/wrapped',
  antirecall: '/antirecall',
  crm: '/crm',
  automation: '/automation',
  trash: '/trash',
}
const prefetchedRoutes = new Set()
const prefetchNavRoute = (id) => {
  const path = NAV_PREFETCH_ROUTES[id]
  if (!path || prefetchedRoutes.has(path)) return
  prefetchedRoutes.add(path)
  try {
    void preloadRouteComponents(path)
  } catch {}
}
const handleNavClick = async (item) => {
  if (!item) return
  if (item.id && item.id !== 'export') {
    optimisticNavId.value = item.id
  }
  try {
    await item.onClick?.()
  } finally {
    if (optimisticNavId.value === item.id) {
      setTimeout(() => {
        if (optimisticNavId.value === item.id) optimisticNavId.value = ''
      }, 120)
    }
  }
}
watch(() => route.path, () => {
  optimisticNavId.value = ''
})

// 防撤回新拦截未读角标 + 后台预热
const antiRecallUnreadCount = useState('antirecall-unread-count', () => 0)
const ANTIRECALL_SEEN_PREFIX = 'wda_antirecall_seen_ts:'
let antiRecallBadgeTimer = null
let antiRecallWarmupTimer = null

const pollAntiRecallUnreadBadge = async () => {
  if (!process.client) return
  if (document.visibilityState === 'hidden') return
  const acc = String(selectedAccount.value || '').trim()
  if (!acc) {
    antiRecallUnreadCount.value = 0
    return
  }
  if (route.path?.startsWith('/antirecall')) {
    antiRecallUnreadCount.value = 0
    return
  }
  let seenTs = 0
  try {
    seenTs = Number(window.localStorage.getItem(`${ANTIRECALL_SEEN_PREFIX}${acc}`) || 0)
  } catch {}
  try {
    const res = await getAntiRevokeUnreadBadge(acc, seenTs, true)
    if (!res?.warmed) {
      // Backend started non-blocking background warmup; re-check once in 6s
      if (antiRecallWarmupTimer) clearTimeout(antiRecallWarmupTimer)
      antiRecallWarmupTimer = setTimeout(() => { void pollAntiRecallUnreadBadge() }, 6000)
      return
    }
    const latestTs = Number(res?.latestRevokeTime || 0)
    if (!seenTs && latestTs > 0) {
      // First visit baseline: establish seen_ts at current latest so historical revokes don't spam unread badge
      try { window.localStorage.setItem(`${ANTIRECALL_SEEN_PREFIX}${acc}`, String(latestTs)) } catch {}
      antiRecallUnreadCount.value = 0
      return
    }
    antiRecallUnreadCount.value = Number(res?.unreadCount || 0)
  } catch {}
}

watch(selectedAccount, () => {
  antiRecallUnreadCount.value = 0
  if (antiRecallWarmupTimer) clearTimeout(antiRecallWarmupTimer)
  antiRecallWarmupTimer = setTimeout(() => { void pollAntiRecallUnreadBadge() }, 3000)
})
onMounted(() => {
  if (!process.client) return
  antiRecallWarmupTimer = setTimeout(() => { void pollAntiRecallUnreadBadge() }, 3500)
  antiRecallBadgeTimer = setInterval(() => { void pollAntiRecallUnreadBadge() }, 45000)
})
onUnmounted(() => {
  if (antiRecallWarmupTimer) clearTimeout(antiRecallWarmupTimer)
  if (antiRecallBadgeTimer) clearInterval(antiRecallBadgeTimer)
})

const moreMenuOpen = ref(false)
const primaryNavItems = computed(() => orderedNavItems.value.filter((item) => !moreNavIds.value.includes(item.id)))
const moreNavItems = computed(() => orderedNavItems.value.filter((item) => moreNavIds.value.includes(item.id)))
const isMoreNavActive = computed(() => moreNavItems.value.some((item) => item.isActive()))
const onMoreNavClick = (sub) => {
  if (!sidebarExpanded.value) moreMenuOpen.value = false
  sub.onClick()
}

</script>

<style scoped>
.sidebar-rail {
  width: 52px;
  min-width: 52px;
  max-width: 52px;
  background-color: var(--sidebar-rail-bg);
  border-color: var(--sidebar-rail-border);
  overflow-y: auto;
  scrollbar-width: none;
  transition: width 160ms ease, min-width 160ms ease, max-width 160ms ease;
}

.sidebar-rail--expanded {
  width: 184px;
  min-width: 184px;
  max-width: 184px;
}

.sidebar-rail--expanded .sidebar-rail-action {
  justify-content: flex-start;
  padding: 0 10px;
  gap: 10px;
}

.sidebar-rail--expanded .sidebar-rail-action::after {
  content: attr(title);
  font-size: 13px;
  color: var(--app-text-primary, #1f2937);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.sidebar-rail--expanded .sidebar-rail-action:hover {
  background-color: var(--sidebar-rail-hover);
}

.sidebar-rail-group-label {
  padding: 6px 12px 2px;
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--app-text-muted, #909090);
  user-select: none;
}

.macos-sidebar-titlebar-spacer {
  width: 100%;
  height: var(--desktop-titlebar-height, 32px);
  min-height: var(--desktop-titlebar-height, 32px);
  -webkit-app-region: drag;
}

.sidebar-rail::-webkit-scrollbar {
  display: none;
}

.sidebar-rail-plate {
  transition: background-color 0.15s ease;
}

.sidebar-rail-action:hover .sidebar-rail-plate {
  background-color: var(--sidebar-rail-hover);
}

.advanced-features-plate {
  --advanced-features-bg: var(--sidebar-rail-bg);
  border: 1px solid transparent;
  background:
    linear-gradient(var(--advanced-features-bg), var(--advanced-features-bg)) padding-box,
    linear-gradient(110deg, rgba(7, 183, 91, 0.16) 42%, #07b75b 47%, #b9f6d3 50%, #07b75b 53%, rgba(7, 183, 91, 0.16) 58%) border-box;
  background-repeat: no-repeat;
  background-size: 100% 100%, 300% 100%;
  animation: advanced-features-border-flow 2.4s linear infinite;
}

.sidebar-rail-action:hover .advanced-features-plate {
  --advanced-features-bg: var(--sidebar-rail-hover);
}

.advanced-features-icon {
  color: var(--sidebar-rail-icon-color);
  font-size: 17px;
}

@keyframes advanced-features-border-flow {
  from { background-position: 0 0, 100% 0; }
  to { background-position: 0 0, 0 0; }
}

@media (prefers-reduced-motion: reduce) {
  .advanced-features-plate { animation: none; }
}

.sidebar-rail-icon {
  color: var(--sidebar-rail-icon-color);
  transition: color 0.15s ease;
}

.sidebar-rail-icon-active {
  color: var(--sidebar-rail-icon-active-color);
}

.sidebar-rail-action--drop-before::before,
.sidebar-rail-action--drop-after::before {
  content: '';
  position: absolute;
  left: 6px;
  right: 6px;
  height: 2px;
  border-radius: 2px;
  background-color: var(--app-accent, #07c160);
  pointer-events: none;
}

.sidebar-rail-action--drop-before::before {
  top: 0;
}

.sidebar-rail-action--drop-after::before {
  bottom: 0;
}

.sidebar-rail--resizing {
  transition: none !important;
}

.sidebar-rail-resizer {
  position: absolute;
  top: 0;
  right: 0;
  bottom: 0;
  width: 5px;
  cursor: col-resize;
  z-index: 25;
  background-color: transparent;
  transition: background-color 0.15s ease;
}

.sidebar-rail-resizer:hover,
.sidebar-rail-resizer--active {
  background-color: rgba(7, 193, 96, 0.45);
}

</style>
