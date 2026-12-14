<template>
  <div class="h-full flex flex-col min-h-0 bg-[var(--app-bg,#f5f5f5)] text-[var(--app-text-primary,#111)]">
    <!-- 顶栏：私域营销中心导航与视图控制 -->
    <header class="px-4 py-2.5 border-b border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex items-center justify-between gap-3 flex-wrap shrink-0">
      <div class="flex items-center gap-3 flex-wrap">
        <div class="flex items-center gap-2">
          <h1 class="text-base font-semibold">私域营销中心</h1>
          <span class="px-2 py-0.5 rounded-full text-[10px] bg-[#07c160]/12 text-[#07c160] font-medium">纯本地只读 · 半自动副驾驶</span>
        </div>

        <nav class="flex items-center gap-1 bg-[var(--app-surface-subtle,#f3f4f6)] p-0.5 rounded-lg text-xs">
          <button
            v-for="tab in mainTabs"
            :key="tab.id"
            type="button"
            class="px-3 py-1 rounded-md transition-colors flex items-center gap-1.5"
            :class="activeTab === tab.id ? 'bg-[var(--app-surface,#fff)] text-[var(--app-accent,#07c160)] font-medium shadow-xs' : 'text-[var(--app-text-secondary,#666)] hover:text-[var(--app-text-primary,#111)]'"
            @click="switchTab(tab.id)"
          >
            <span>{{ tab.label }}</span>
            <span v-if="tab.badge > 0" class="px-1.5 py-0.2 rounded-full text-[10px] tabular-nums" :class="tab.badgeClass || 'bg-rose-100 text-rose-600'">
              {{ tab.badge }}
            </span>
          </button>
        </nav>
      </div>

      <div class="flex items-center gap-1.5 shrink-0">
        <button
          v-if="activeTab !== 'knowledge'"
          type="button"
          class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] text-xs hover:border-[var(--app-accent,#07c160)]"
          @click="toggleMiddlePane"
        >
          {{ middlePaneOpen ? '隐藏档案' : '显示档案' }}
        </button>
        <button
          v-if="activeTab !== 'knowledge'"
          type="button"
          class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] text-xs hover:border-[var(--app-accent,#07c160)]"
          @click="toggleRightChat"
        >
          {{ rightChatOpen ? '隐藏对话' : '显示对话' }}
        </button>
        <button
          type="button"
          class="px-3 py-1 rounded-md bg-[var(--app-accent,#07c160)] text-white text-xs font-medium hover:brightness-95 disabled:opacity-50"
          :disabled="loadingAny"
          @click="refreshAll"
        >
          {{ loadingAny ? '扫描中…' : '刷新扫描' }}
        </button>
      </div>
    </header>

    <!-- 全局反馈条 -->
    <div v-if="globalNotice || globalError" class="px-4 py-1.5 border-b border-[var(--app-border,#e5e7eb)] text-xs shrink-0" :class="globalError ? 'bg-rose-50 text-rose-700' : 'bg-emerald-50 text-emerald-700'">
      {{ globalError || globalNotice }}
    </div>

    <!-- 主工作区：知识库与红线全宽双栏视图 -->
    <div v-if="activeTab === 'knowledge'" class="flex-1 min-h-0 flex overflow-hidden">
      <!-- 左侧：知识库列表 + 红线设置入口 -->
      <aside class="w-64 shrink-0 border-r border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex flex-col min-h-0">
        <div class="p-3 border-b border-[var(--app-border,#e5e7eb)] flex items-center justify-between gap-2">
          <span class="text-xs font-semibold">私域知识库 & 红线</span>
          <button type="button" class="px-2 py-1 rounded bg-[var(--app-accent,#07c160)] text-white text-[11px]" @click="kbCreateModalOpen = true">+ 新建库</button>
        </div>
        <div class="p-2 border-b border-[var(--app-border,#e5e7eb)]">
          <button
            type="button"
            class="w-full px-2.5 py-2 rounded-lg text-left text-xs font-medium transition-colors"
            :class="kbSubView === 'guardrails' ? 'bg-rose-50 text-rose-700 border border-rose-200' : 'hover:bg-[var(--app-hover,rgba(128,128,128,0.08))]'"
            @click="kbSubView = 'guardrails'"
          >
            🛡️ 销冠 5 大红线与价格底线
          </button>
        </div>
        <div class="flex-1 overflow-y-auto p-2 flex flex-col gap-1">
          <div v-if="!knowledgeBases.length" class="text-[11px] text-[var(--app-text-muted,#888)] text-center py-6 px-2">
            暂无知识库，点击「+ 新建库」创建报价单、5 阶培育内容或销冠话术库。
          </div>
          <button
            v-for="kb in knowledgeBases"
            :key="kb.id"
            type="button"
            class="w-full p-2 rounded-lg text-left transition-colors"
            :class="kbSubView === 'base' && activeKbId === kb.id ? 'bg-[#07c160]/12 text-[var(--app-text-primary,#111)]' : 'hover:bg-[var(--app-hover,rgba(128,128,128,0.08))]'"
            @click="selectKnowledgeBase(kb.id)"
          >
            <div class="text-xs font-medium truncate">{{ kb.name }}</div>
            <div class="text-[10px] text-[var(--app-text-muted,#888)]">{{ kb.chunkCount || 0 }} 条资料片段</div>
          </button>
        </div>
      </aside>

      <!-- 右侧：红线配置 OR 知识库详情 + 从聊天提炼销冠话术 -->
      <main class="flex-1 min-w-0 overflow-y-auto p-5">
        <!-- 5 大红线配置 -->
        <div v-if="kbSubView === 'guardrails'" class="max-w-3xl mx-auto flex flex-col gap-4">
          <div>
            <h2 class="text-base font-semibold">销冠 5 大停手红线与价格底线</h2>
            <p class="text-xs text-[var(--app-text-muted,#888)] mt-0.5">
              严格落实「提示词管怎么说话与红线，知识库管卖什么与报价单」。以下规则会自动注入「帮我回 2.0」，命中关键词时立刻提醒你人工接管。
            </p>
          </div>
          <div class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-3">
            <div>
              <label class="block text-xs font-medium mb-1">价格底线规则（AI 绝不越界）</label>
              <textarea v-model="guardrailsDraft.priceFloorRule" rows="2" class="w-full text-xs p-2.5 rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </div>
            <div>
              <label class="block text-xs font-medium mb-1">严禁承诺事项</label>
              <textarea v-model="guardrailsDraft.forbiddenPromises" rows="2" class="w-full text-xs p-2.5 rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </div>
            <div>
              <div class="text-xs font-medium mb-1.5">内置 5 条「碰到就停」人工接管触发器</div>
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <div v-for="t in guardrailsDraft.handoffTriggers" :key="t.id" class="p-2.5 rounded-lg border border-[var(--app-border,#eee)] bg-[var(--app-surface-subtle,#fafafa)]">
                  <div class="text-xs font-semibold text-rose-700">{{ t.label }}</div>
                  <div class="text-[11px] text-[var(--app-text-muted,#666)] mt-1">触发词：{{ (t.keywords || []).join('、') }}</div>
                </div>
              </div>
            </div>
            <div class="flex justify-end">
              <button type="button" class="px-4 py-1.5 rounded-lg bg-[var(--app-accent,#07c160)] text-white text-xs font-medium" :disabled="savingGuardrails" @click="saveGuardrailsNow">
                {{ savingGuardrails ? '保存中…' : '保存红线配置' }}
              </button>
            </div>
          </div>
        </div>

        <!-- 知识库详情 -->
        <div v-else-if="activeKb" class="max-w-4xl mx-auto flex flex-col gap-4">
          <div class="flex items-center justify-between gap-3 flex-wrap pb-3 border-b border-[var(--app-border,#e5e7eb)]">
            <div>
              <h2 class="text-base font-semibold">{{ activeKb.name }}</h2>
              <p class="text-xs text-[var(--app-text-muted,#888)]">{{ activeKb.description || '用于「帮我回 2.0」与私域问答的本地事实铁笼' }}</p>
            </div>
            <div class="flex items-center gap-2">
              <button type="button" class="px-3 py-1.5 rounded-lg bg-[var(--app-accent,#07c160)] text-white text-xs font-medium" @click="openExtractModal">
                ✨ 从聊天记录提炼销冠话术
              </button>
              <button type="button" class="px-2.5 py-1.5 rounded-lg border border-rose-200 text-rose-600 text-xs" @click="removeActiveKb">
                删除库
              </button>
            </div>
          </div>

          <!-- 添加报价/培育内容/FAQ 笔记 -->
          <form class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2.5" @submit.prevent="submitKbNote">
            <div class="text-xs font-semibold">手动录入资料（报价单 / 5阶培育内容 / 常见异议）</div>
            <input v-model="kbNoteTitle" type="text" placeholder="标题，如：2026最新报价阶梯表 / 客户嫌贵标准应对" class="h-8 px-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
            <textarea v-model="kbNoteContent" rows="3" placeholder="粘贴具体资料、价格或话术正文…" class="w-full p-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
            <div class="flex justify-end">
              <button type="submit" class="px-3.5 py-1.5 rounded-md bg-[var(--app-accent,#07c160)] text-white text-xs font-medium" :disabled="!kbNoteContent.trim()">录入知识库</button>
            </div>
          </form>

          <!-- 已有片段列表 -->
          <div class="flex flex-col gap-2">
            <div v-if="!kbChunks.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-8 bg-[var(--app-surface,#fff)] rounded-xl border border-[var(--app-border,#e5e7eb)]">
              暂无资料片段，可在上方录入或点击「从聊天记录提炼销冠话术」自动生成。
            </div>
            <article v-for="ck in kbChunks" :key="ck.id" class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-3.5 flex flex-col gap-1.5">
              <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                  <span class="text-xs font-semibold">{{ ck.title || '资料片段' }}</span>
                  <span v-if="ck.sourceType === 'champion_playbook'" class="px-1.5 py-0.5 rounded text-[10px] bg-amber-100 text-amber-800">销冠提炼</span>
                </div>
                <button type="button" class="text-[11px] text-rose-500 hover:underline" @click="removeKbChunk(ck.id)">删除</button>
              </div>
              <pre class="text-xs whitespace-pre-wrap break-words leading-5 text-[var(--app-text-secondary,#333)] font-sans max-h-60 overflow-y-auto">{{ ck.content }}</pre>
            </article>
          </div>
        </div>
      </main>
    </div>

    <!-- 主工作区：左（筛人列表）｜中（统一客户档案/画像/破冰）｜右（完整微信对话界面）三栏可拖拽记忆 -->
    <div v-else ref="splitRootRef" class="flex-1 min-h-0 flex overflow-hidden">
      <!-- 左栏：找谁聊 -->
      <aside
        class="shrink-0 border-r border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex flex-col min-h-0"
        :style="{ width: `${leftWidth}px` }"
      >
        <!-- 1. 今日防漏与承诺 -->
        <template v-if="activeTab === 'followup'">
          <div class="p-2.5 border-b border-[var(--app-border,#e5e7eb)] grid grid-cols-2 gap-1.5 text-left">
            <button type="button" class="p-2 rounded-lg border text-xs transition" :class="followupSubTab === 'need_reply' ? 'border-rose-400 bg-rose-50/70' : 'border-[var(--app-border,#eee)]'" @click="followupSubTab = 'need_reply'">
              <div class="text-[10px] text-[var(--app-text-muted,#888)]">真漏 · 待我回复</div>
              <div class="text-base font-semibold text-rose-600">{{ queueSummary.needReplyCount || 0 }}</div>
            </button>
            <button type="button" class="p-2 rounded-lg border text-xs transition" :class="followupSubTab === 'need_nudge' ? 'border-amber-400 bg-amber-50/70' : 'border-[var(--app-border,#eee)]'" @click="followupSubTab = 'need_nudge'">
              <div class="text-[10px] text-[var(--app-text-muted,#888)]">该催 · 等待对方</div>
              <div class="text-base font-semibold text-amber-600">{{ queueSummary.needNudgeCount || 0 }}</div>
            </button>
            <button type="button" class="p-2 rounded-lg border text-xs transition" :class="followupSubTab === 'promises' ? 'border-[#07c160] bg-emerald-50/60' : 'border-[var(--app-border,#eee)]'" @click="followupSubTab = 'promises'">
              <div class="text-[10px] text-[var(--app-text-muted,#888)]">待兑现承诺</div>
              <div class="text-base font-semibold text-emerald-600">{{ (queueSummary.pendingPromiseCount || 0) + (queueSummary.activePromiseCount || 0) }}</div>
            </button>
            <button type="button" class="p-2 rounded-lg border text-xs transition" :class="followupSubTab === 'milestones' ? 'border-blue-400 bg-blue-50/60' : 'border-[var(--app-border,#eee)]'" @click="followupSubTab = 'milestones'">
              <div class="text-[10px] text-[var(--app-text-muted,#888)]">临期关键日子</div>
              <div class="text-base font-semibold text-blue-600">{{ upcomingMilestones.length }}</div>
            </button>
          </div>

          <div class="flex-1 overflow-y-auto p-2 flex flex-col gap-1.5">
            <!-- 真漏 -->
            <template v-if="followupSubTab === 'need_reply'">
              <div v-if="!needReply.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-10">太棒了，暂无漏回消息</div>
              <div
                v-for="item in needReply"
                :key="item.username"
                class="p-2.5 rounded-xl border cursor-pointer transition-colors"
                :class="activeCustomer?.username === item.username ? 'border-[#07c160] bg-[#07c160]/8' : 'border-[var(--app-border,#eee)] hover:border-gray-300'"
                @click="selectCustomer(item)"
              >
                <div class="flex items-center gap-2">
                  <div class="w-8 h-8 rounded-full overflow-hidden bg-gray-200 shrink-0 flex items-center justify-center text-xs font-semibold" :class="{ 'privacy-blur': privacyMode }">
                    <img v-if="item.avatar" :src="item.avatar" alt="" class="w-full h-full object-cover" />
                    <span v-else>{{ (item.displayName || item.username || '?').slice(0, 1) }}</span>
                  </div>
                  <div class="min-w-0 flex-1">
                    <div class="flex items-center justify-between gap-1">
                      <span class="text-xs font-semibold truncate" :class="{ 'privacy-blur': privacyMode }">{{ item.displayName }}</span>
                      <span class="text-[10px] text-rose-600 shrink-0">{{ item.waitText }}</span>
                    </div>
                    <div class="text-[11px] text-[var(--app-text-muted,#777)] truncate" :class="{ 'privacy-blur': privacyMode }">{{ item.lastMsgText || item.reason }}</div>
                  </div>
                </div>
                <div class="mt-2 flex items-center justify-end gap-1" @click.stop>
                  <button type="button" class="px-2 py-0.5 rounded bg-[#07c160] text-white text-[10px]" @click="markHandled(item.username, 'done', item.lastMsgTime)">已处理</button>
                  <button type="button" class="px-2 py-0.5 rounded border border-[var(--app-border,#e5e7eb)] text-[10px]" @click="markHandled(item.username, 'snoozed', item.lastMsgTime)">无需回</button>
                </div>
              </div>
            </template>

            <!-- 该催 -->
            <template v-else-if="followupSubTab === 'need_nudge'">
              <div v-if="!needNudge.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-10">暂无超期未回的待催客户</div>
              <div
                v-for="item in needNudge"
                :key="item.username"
                class="p-2.5 rounded-xl border cursor-pointer transition-colors"
                :class="activeCustomer?.username === item.username ? 'border-amber-400 bg-amber-50/70' : 'border-[var(--app-border,#eee)] hover:border-gray-300'"
                @click="selectCustomer(item)"
              >
                <div class="flex items-center justify-between gap-1">
                  <span class="text-xs font-semibold truncate" :class="{ 'privacy-blur': privacyMode }">{{ item.displayName }}</span>
                  <span class="text-[10px] text-amber-600 shrink-0">{{ item.waitText }}未回</span>
                </div>
                <div class="text-[11px] text-[var(--app-text-muted,#777)] truncate mt-0.5" :class="{ 'privacy-blur': privacyMode }">我最后发：{{ item.lastMsgText }}</div>
              </div>
            </template>

            <!-- 承诺 -->
            <template v-else-if="followupSubTab === 'promises'">
              <div v-if="!promises.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-10">暂无承诺记录</div>
              <div
                v-for="p in promises"
                :key="p.id"
                class="p-2.5 rounded-xl border cursor-pointer transition-colors"
                :class="activeCustomer?.username === p.username ? 'border-[#07c160] bg-[#07c160]/8' : 'border-[var(--app-border,#eee)]'"
                @click="p.username && !p.username.startsWith('manual:') && selectCustomer({ username: p.username, displayName: p.displayName })"
              >
                <div class="flex items-center gap-1.5 flex-wrap">
                  <span class="px-1.5 py-0.5 rounded text-[10px]" :class="p.owner === 'me' ? 'bg-rose-50 text-rose-700' : 'bg-blue-50 text-blue-700'">{{ p.owner === 'me' ? '我答应' : '对方答应' }}</span>
                  <span class="text-xs font-medium truncate" :class="{ 'privacy-blur': privacyMode }">{{ p.displayName }}</span>
                </div>
                <div class="text-xs mt-1" :class="{ 'line-through opacity-60': p.status === 'done', 'privacy-blur': privacyMode }">{{ p.content }}</div>
                <div class="mt-1.5 flex items-center justify-end gap-1" @click.stop>
                  <button v-if="p.status === 'pending_confirm'" type="button" class="px-2 py-0.5 rounded bg-[#07c160] text-white text-[10px]" @click="setPromiseStatus(p.id, 'active')">确认</button>
                  <button v-if="p.status === 'active'" type="button" class="px-2 py-0.5 rounded bg-emerald-600 text-white text-[10px]" @click="setPromiseStatus(p.id, 'done')">已兑现</button>
                  <button type="button" class="px-1.5 py-0.5 rounded text-rose-500 text-[10px]" @click="removePromise(p.id)">删</button>
                </div>
              </div>
            </template>

            <!-- 临期关键日子 -->
            <template v-else>
              <div v-if="!upcomingMilestones.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-10 px-3">
                暂无 30 天内临期的关键日子。可在中栏给客户设置交房/婚期/开学等节点，或点「AI 自动分层」提取。
              </div>
              <div
                v-for="m in upcomingMilestones"
                :key="m.username"
                class="p-2.5 rounded-xl border cursor-pointer transition-colors"
                :class="activeCustomer?.username === m.username ? 'border-blue-400 bg-blue-50/70' : 'border-[var(--app-border,#eee)]'"
                @click="selectCustomer(m)"
              >
                <div class="flex items-center justify-between gap-1">
                  <span class="text-xs font-semibold truncate" :class="{ 'privacy-blur': privacyMode }">{{ m.displayName }}</span>
                  <span class="text-[10px] font-medium px-1.5 py-0.5 rounded bg-blue-100 text-blue-700">
                    {{ m.milestoneDaysLeft >= 0 ? `还剩 ${m.milestoneDaysLeft} 天` : `已过 ${-m.milestoneDaysLeft} 天` }}
                  </span>
                </div>
                <div class="text-[11px] text-[var(--app-text-secondary,#444)] mt-1">{{ m.milestoneText }} ({{ m.milestoneDate }})</div>
              </div>
            </template>
          </div>
        </template>

        <!-- 2. 沉默激活雷达（15/30/60/90/180天） -->
        <template v-else-if="activeTab === 'silent'">
          <div class="p-2.5 border-b border-[var(--app-border,#e5e7eb)] flex flex-col gap-2">
            <div class="text-[11px] text-[var(--app-text-muted,#888)]">纯本地零 Token 扫描（已自动屏蔽「熟人池」「勿扰池」与群聊）</div>
            <div class="flex flex-wrap gap-1">
              <button
                v-for="d in [15, 30, 60, 90, 180]"
                :key="d"
                type="button"
                class="px-2 py-0.5 rounded-full text-[11px] border transition"
                :class="silentMinDays === d ? 'border-[#07c160] bg-[#07c160]/12 text-[#07c160] font-medium' : 'border-[var(--app-border,#e5e7eb)] text-[var(--app-text-secondary,#666)]'"
                @click="changeSilentDays(d)"
              >
                {{ d }}天+
              </button>
            </div>
          </div>
          <div class="flex-1 overflow-y-auto p-2 flex flex-col gap-1.5">
            <div v-if="loadingSilent" class="text-xs text-center text-[var(--app-text-muted,#888)] py-10">正在扫描沉默老客户…</div>
            <div v-else-if="!silentItems.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-10">当前档位暂无沉默老客户</div>
            <div
              v-for="item in silentItems"
              :key="item.username"
              class="p-2.5 rounded-xl border cursor-pointer transition-colors"
              :class="activeCustomer?.username === item.username ? 'border-[#07c160] bg-[#07c160]/8' : 'border-[var(--app-border,#eee)] hover:border-gray-300'"
              @click="selectCustomer(item)"
            >
              <div class="flex items-center justify-between gap-1">
                <span class="text-xs font-semibold truncate" :class="{ 'privacy-blur': privacyMode }">{{ item.displayName }}</span>
                <span class="px-1.5 py-0.5 rounded text-[10px] bg-amber-100 text-amber-800 shrink-0">沉默 {{ item.silentDays }} 天</span>
              </div>
              <div class="text-[11px] text-[var(--app-text-muted,#777)] truncate mt-0.5" :class="{ 'privacy-blur': privacyMode }">{{ item.lastMsgText || '无文本预览' }}</div>
              <div class="mt-1.5 flex items-center justify-between gap-1" @click.stop>
                <span v-if="item.milestoneText" class="text-[10px] text-blue-600 truncate">📅 {{ item.milestoneText }}</span>
                <span v-else />
                <button type="button" class="text-[10px] px-1.5 py-0.5 rounded border border-[var(--app-border,#e5e7eb)] text-[var(--app-text-muted,#666)] hover:text-rose-600" title="亲友/同事不进入激活雷达" @click="quickMoveToPool(item, 'acquaintance')">
                  归熟人屏蔽
                </button>
              </div>
            </div>
          </div>
        </template>

        <!-- 3. 7大客户池 & 旅途 -->
        <template v-else-if="activeTab === 'pools'">
          <div class="p-2.5 border-b border-[var(--app-border,#e5e7eb)] flex flex-col gap-2">
            <div class="flex items-center gap-1.5">
              <input v-model="poolSearch" type="search" placeholder="搜索姓名/标签/微信号…" class="flex-1 h-7 px-2 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] outline-none focus:border-[#07c160]" />
              <button type="button" class="h-7 px-2 rounded-md bg-[#07c160] text-white text-[11px] shrink-0" @click="openAddContactModal">+ 建档</button>
            </div>
            <div class="flex flex-wrap gap-1">
              <button
                type="button"
                class="px-2 py-0.5 rounded-full text-[10px] border"
                :class="!selectedPoolFilter ? 'border-[#07c160] bg-[#07c160]/12 text-[#07c160] font-medium' : 'border-[var(--app-border,#e5e7eb)]'"
                @click="selectedPoolFilter = ''"
              >全部 {{ mergedCustomers.length }}</button>
              <button
                v-for="p in customerPools"
                :key="p.id"
                type="button"
                class="px-2 py-0.5 rounded-full text-[10px] border"
                :class="selectedPoolFilter === p.id ? 'border-[#07c160] bg-[#07c160]/12 text-[#07c160] font-medium' : 'border-[var(--app-border,#e5e7eb)]'"
                :title="p.desc"
                @click="selectedPoolFilter = p.id"
              >{{ p.label }} {{ poolCounts[p.id] || 0 }}</button>
            </div>
            <select v-model="selectedStageFilter" class="h-7 px-2 text-[11px] rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]">
              <option value="">全部旅途阶段</option>
              <option v-for="s in journeyStages" :key="s.id" :value="s.id">{{ s.label }} ({{ stageCounts[s.id] || 0 }})</option>
            </select>
          </div>

          <div class="flex-1 overflow-y-auto p-2 flex flex-col gap-1">
            <div v-if="!filteredPoolCustomers.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-10 px-2">
              暂无客户，点击右上「+ 建档」从微信联系人加入，或在聊天列表右键加入人物画像。
            </div>
            <button
              v-for="c in filteredPoolCustomers"
              :key="c.username"
              type="button"
              class="w-full p-2 rounded-xl border text-left transition-colors"
              :class="activeCustomer?.username === c.username ? 'border-[#07c160] bg-[#07c160]/8' : 'border-transparent hover:bg-[var(--app-hover,rgba(128,128,128,0.06))]'"
              @click="selectCustomer(c)"
            >
              <div class="flex items-center gap-2">
                <div class="w-8 h-8 rounded-full overflow-hidden bg-gray-200 shrink-0 flex items-center justify-center text-xs font-semibold" :class="{ 'privacy-blur': privacyMode }">
                  <img v-if="c.avatar" :src="c.avatar" alt="" class="w-full h-full object-cover" />
                  <span v-else>{{ (c.displayName || c.username || '?').slice(0, 1) }}</span>
                </div>
                <div class="min-w-0 flex-1">
                  <div class="flex items-center justify-between gap-1">
                    <span class="text-xs font-medium truncate" :class="{ 'privacy-blur': privacyMode }">{{ c.displayName }}</span>
                    <span class="text-[10px] px-1.5 py-0.2 rounded bg-gray-100 text-gray-600 shrink-0">{{ poolLabel(c.pool) }}</span>
                  </div>
                  <div class="flex items-center gap-1 mt-0.5 flex-wrap">
                    <span class="text-[10px] text-[#07c160]">{{ stageLabel(c.journeyStage) }}</span>
                    <span v-for="t in (c.tags || []).slice(0, 2)" :key="t" class="text-[10px] px-1 rounded bg-blue-50 text-blue-600">#{{ t }}</span>
                  </div>
                </div>
              </div>
            </button>
          </div>
        </template>
      </aside>

      <!-- 分隔条 1：拖拽左栏宽度 -->
      <div
        class="w-1.5 shrink-0 cursor-col-resize bg-transparent hover:bg-[#07c160]/45 active:bg-[#07c160]/70 transition-colors select-none"
        title="左右拖拽调整左侧列表宽度（双击恢复默认）"
        @pointerdown="startResizeLeft"
        @dblclick="resetLeftWidth"
      />

      <!-- 中栏：统一私域客户档案（分层标签 + 关键日子 + 记忆破冰 + 人物画像 + 承诺） -->
      <main v-if="middlePaneOpen" class="flex-1 min-w-[300px] overflow-y-auto p-4">
        <div v-if="!activeCustomer" class="h-full flex flex-col items-center justify-center text-center text-[var(--app-text-muted,#888)] gap-2 px-6">
          <p class="text-sm font-medium text-[var(--app-text-secondary,#555)]">在左侧选择一位客户，或点击「+ 建档」加入微信联系人</p>
          <p class="text-xs max-w-md">中栏集中展示该客户的 7 大客户池分层、旅途阶段、关键日子、AI 人物画像与「先翻一年历史」破冰话术；最右栏同步展示完整微信对话界面。</p>
        </div>

        <div v-else class="flex flex-col gap-3.5 max-w-3xl mx-auto">
          <!-- 客户头栏 -->
          <div class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-3.5 flex flex-col gap-3">
            <div class="flex items-center justify-between gap-2 flex-wrap">
              <div class="flex items-center gap-2.5 min-w-0">
                <div class="w-10 h-10 rounded-full overflow-hidden bg-gray-200 shrink-0 flex items-center justify-center text-sm font-semibold" :class="{ 'privacy-blur': privacyMode }">
                  <img v-if="activeCustomer.avatar" :src="activeCustomer.avatar" alt="" class="w-full h-full object-cover" />
                  <span v-else>{{ (activeCustomer.displayName || activeCustomer.username || '?').slice(0, 1) }}</span>
                </div>
                <div class="min-w-0">
                  <div class="text-sm font-semibold truncate" :class="{ 'privacy-blur': privacyMode }">{{ activeCustomer.displayName }}</div>
                  <div class="text-[11px] text-[var(--app-text-muted,#888)] truncate" :class="{ 'privacy-blur': privacyMode }">{{ activeCustomer.username }}</div>
                </div>
              </div>
              <div class="flex items-center gap-1.5 flex-wrap">
                <button type="button" class="px-2.5 py-1 rounded-md border border-[#07c160]/40 bg-[#07c160]/10 text-[#07c160] text-xs font-medium disabled:opacity-50" :disabled="classifying" @click="runAiClassify">
                  {{ classifying ? '分层中…' : 'AI 自动分层打标' }}
                </button>
                <button type="button" class="px-2.5 py-1 rounded-md bg-[#07c160] text-white text-xs font-medium disabled:opacity-50" :disabled="analyzingPersona" @click="runPersonaAnalyze">
                  {{ analyzingPersona ? '生成画像中…' : (activePersona?.card?.summary ? '刷新画像' : 'AI 生成画像') }}
                </button>
                <button type="button" class="px-2 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] text-xs" @click="jumpFullChat(activeCustomer.username)">
                  全屏聊天
                </button>
              </div>
            </div>

            <!-- 7大池子 + 旅途 + 关键日子 + 标签 -->
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
              <div>
                <label class="block text-[10px] text-[var(--app-text-muted,#888)] mb-0.5">所属客户池（7大池）</label>
                <select v-model="crmForm.pool" class="w-full h-7 px-2 rounded border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" @change="saveCrmForm">
                  <option v-for="p in customerPools" :key="p.id" :value="p.id">{{ p.label }} · {{ p.desc.slice(0, 12) }}</option>
                </select>
              </div>
              <div>
                <label class="block text-[10px] text-[var(--app-text-muted,#888)] mb-0.5">客户旅途阶段</label>
                <select v-model="crmForm.journeyStage" class="w-full h-7 px-2 rounded border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" @change="saveCrmForm">
                  <option v-for="s in journeyStages" :key="s.id" :value="s.id">{{ s.label }}</option>
                </select>
              </div>
              <div>
                <label class="block text-[10px] text-[var(--app-text-muted,#888)] mb-0.5">关键日子说明（供 AI 算日子）</label>
                <input v-model="crmForm.milestoneText" type="text" placeholder="如：10月底交房 / 五一婚期 / 孩子开学" class="w-full h-7 px-2 rounded border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" @blur="saveCrmForm" />
              </div>
              <div>
                <label class="block text-[10px] text-[var(--app-text-muted,#888)] mb-0.5">目标日期</label>
                <input v-model="crmForm.milestoneDate" type="date" class="w-full h-7 px-2 rounded border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" @change="saveCrmForm" />
              </div>
            </div>

            <div>
              <label class="block text-[10px] text-[var(--app-text-muted,#888)] mb-0.5">客户标签（逗号分隔，失焦自动保存）</label>
              <input v-model="crmTagsInput" type="text" placeholder="如：89平刚需, 怕甲醛, 高客单意向" class="w-full h-7 px-2 text-xs rounded border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" @blur="saveCrmForm" />
            </div>
          </div>

          <!-- 「先翻一年历史算日子」沉默激活/破冰生成器 -->
          <section class="rounded-xl border border-amber-200 bg-amber-50/40 p-3.5 flex flex-col gap-2.5">
            <div class="flex items-center justify-between gap-2">
              <div>
                <h3 class="text-xs font-semibold text-amber-900">✨ 专属记忆破冰（禁用「在吗/忙吗/有活动」）</h3>
                <p class="text-[11px] text-amber-800/80">先翻过去一年历史记录，帮对方算日子、提专属细节，生成自然不讨嫌的开场短句。</p>
              </div>
              <button type="button" class="px-3 py-1 rounded-md bg-amber-500 text-white text-xs font-medium shrink-0 disabled:opacity-50" :disabled="generatingIcebreaker" @click="runIcebreaker">
                {{ generatingIcebreaker ? '翻记录中…' : '生成记忆破冰' }}
              </button>
            </div>
            <div v-if="icebreakerResult" class="flex flex-col gap-2">
              <div v-if="icebreakerResult.memoryHook" class="text-[11px] px-2.5 py-1.5 rounded bg-white border border-amber-200 text-amber-900">
                <span class="font-semibold">翻出的历史记忆点：</span>{{ icebreakerResult.memoryHook }}
              </div>
              <div v-for="(opt, oIdx) in (icebreakerResult.options || [])" :key="oIdx" class="rounded-lg bg-white border border-[var(--app-border,#e5e7eb)] p-2.5 flex flex-col gap-1.5">
                <div class="flex items-center justify-between gap-2">
                  <span class="text-xs font-semibold">{{ opt.title }}</span>
                  <button type="button" class="px-2 py-0.5 rounded bg-[#07c160] text-white text-[10px]" @click="copyText(opt.text, `ice-${oIdx}`)">
                    {{ copiedKey === `ice-${oIdx}` ? '已复制 ✓' : '复制全部' }}
                  </button>
                </div>
                <div v-for="(b, bIdx) in (opt.bubbles || [])" :key="bIdx" class="flex items-center justify-between gap-2 px-2 py-1 rounded bg-[#95ec69]/25 text-xs">
                  <span class="flex-1">{{ b }}</span>
                  <button type="button" class="text-[10px] px-1.5 py-0.5 rounded bg-white border border-gray-200 shrink-0" @click="copyText(b, `ice-${oIdx}-${bIdx}`)">
                    {{ copiedKey === `ice-${oIdx}-${bIdx}` ? '✓' : `第${bIdx + 1}条` }}
                  </button>
                </div>
                <div v-if="opt.why" class="text-[10px] text-[var(--app-text-muted,#777)]">思路：{{ opt.why }}</div>
              </div>
            </div>
          </section>

          <!-- 零 Token 互动统计 + 补充备注 + AI 人物画像 -->
          <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-3.5 flex flex-col gap-3">
            <div class="grid grid-cols-4 gap-2 text-center">
              <div class="p-2 rounded-lg bg-[var(--app-surface-subtle,#f8fafc)]">
                <div class="text-[10px] text-[var(--app-text-muted,#888)]">消息总数</div>
                <div class="text-sm font-semibold">{{ activePersona?.stats?.totalMessages || 0 }}</div>
              </div>
              <div class="p-2 rounded-lg bg-[var(--app-surface-subtle,#f8fafc)]">
                <div class="text-[10px] text-[var(--app-text-muted,#888)]">我 / 对方</div>
                <div class="text-sm font-semibold">{{ activePersona?.stats?.selfMessages || 0 }}/{{ activePersona?.stats?.otherMessages || 0 }}</div>
              </div>
              <div class="p-2 rounded-lg bg-[var(--app-surface-subtle,#f8fafc)]">
                <div class="text-[10px] text-[var(--app-text-muted,#888)]">活跃天数</div>
                <div class="text-sm font-semibold">{{ activePersona?.stats?.activeDays || 0 }}天</div>
              </div>
              <div class="p-2 rounded-lg bg-[var(--app-surface-subtle,#f8fafc)]">
                <div class="text-[10px] text-[var(--app-text-muted,#888)]">高峰时段</div>
                <div class="text-sm font-semibold">{{ activePersona?.stats?.peakHour != null ? `${activePersona.stats.peakHour}:00` : '—' }}</div>
              </div>
            </div>

            <div>
              <div class="flex items-center justify-between mb-1">
                <span class="text-xs font-semibold">补充背景与备注（AI 画像与帮我回自动参考）</span>
                <button type="button" class="text-[11px] text-[#07c160] hover:underline" @click="savePersonaNotes">保存备注</button>
              </div>
              <textarea v-model="personaNotesDraft" rows="2" placeholder="如：老板本人决策、注重交付速度、忌讳发长语音…" class="w-full p-2 text-xs rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" :class="{ 'privacy-blur': privacyMode }" />
            </div>

            <div v-if="activePersona?.card?.summary" class="flex flex-col gap-2.5 pt-1 border-t border-[var(--app-border,#eee)]">
              <div class="text-xs leading-5 text-[var(--app-text-secondary,#333)]" :class="{ 'privacy-blur': privacyMode }">
                <span class="font-semibold text-[var(--app-text-primary,#111)]">关系概述：</span>{{ activePersona.card.summary }}
              </div>
              <div class="grid grid-cols-1 md:grid-cols-2 gap-2">
                <div v-for="sec in personaCardSections" :key="sec.key" class="p-2.5 rounded-lg bg-[var(--app-surface-subtle,#f8fafc)] border border-[var(--app-border,#eee)]">
                  <div class="text-[11px] font-semibold mb-1">{{ sec.title }}</div>
                  <ul v-if="sec.items.length" class="list-disc pl-4 space-y-0.5 text-[11px] text-[var(--app-text-secondary,#444)]" :class="{ 'privacy-blur': privacyMode }">
                    <li v-for="(ln, i) in sec.items" :key="i">{{ ln }}</li>
                  </ul>
                  <div v-else class="text-[11px] text-[var(--app-text-muted,#999)]">暂无明显记录</div>
                </div>
              </div>
            </div>

            <div v-if="activePersona?.facts?.length" class="pt-1 border-t border-[var(--app-border,#eee)] flex flex-col gap-1.5">
              <div class="text-xs font-semibold">原文证据事实（{{ activePersona.facts.length }} 条）</div>
              <div v-for="f in activePersona.facts" :key="f.id" class="p-2 rounded-lg border border-[var(--app-border,#eee)] flex items-start justify-between gap-2 text-xs">
                <div class="min-w-0 flex-1">
                  <span class="px-1.5 py-0.2 rounded text-[10px] bg-[#07c160]/12 text-[#07c160] mr-1">{{ f.aspect }}</span>
                  <span :class="{ 'privacy-blur': privacyMode }">{{ f.content }}</span>
                  <div v-if="f.quote" class="text-[10px] text-[var(--app-text-muted,#777)] italic mt-0.5" :class="{ 'privacy-blur': privacyMode }">“{{ f.quote }}”</div>
                </div>
                <button type="button" class="text-[10px] text-rose-500 shrink-0" @click="removePersonaFact(f.id)">删</button>
              </div>
            </div>
          </section>
        </div>
      </main>

      <!-- 分隔条 2：拖拽右栏完整微信对话宽度 -->
      <div
        v-if="rightChatOpen"
        class="w-1.5 shrink-0 cursor-col-resize bg-[var(--app-border,#e5e7eb)]/60 hover:bg-[#07c160]/50 active:bg-[#07c160]/70 transition-colors select-none"
        title="左右拖拽调整右侧对话栏宽度（双击恢复默认）"
        @pointerdown="startResizeRight"
        @dblclick="resetRightWidth"
      />

      <!-- 最右栏：100% 完整微信对话界面 -->
      <div
        v-if="rightChatOpen"
        class="shrink-0 min-h-0 flex flex-col border-l border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]"
        :style="middlePaneOpen ? { width: `${rightChatWidth}px` } : { flex: '1 1 0%' }"
      >
        <EmbeddedChatWorkspace
          v-if="activeCustomer?.username"
          :account="selectedAccount"
          :username="activeCustomer.username"
          :display-name="activeCustomer.displayName"
          :avatar="activeCustomer.avatar"
          :hide-persona-button="true"
        />
        <div v-else class="flex-1 flex flex-col items-center justify-center text-center px-6 text-[var(--app-text-muted,#888)] gap-1">
          <p class="text-sm font-medium text-[var(--app-text-secondary,#555)]">选择左侧任意客户</p>
          <p class="text-xs">右侧将直接打开完整微信对话界面（含语音转文字与销冠帮我回 2.0）。</p>
        </div>
      </div>
    </div>

    <!-- 弹窗：从微信联系人新建私域档案 -->
    <div v-if="addContactModalOpen" class="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" @mousedown.self="addContactModalOpen = false">
      <div class="w-full max-w-md rounded-xl bg-[var(--app-surface,#fff)] border border-[var(--app-border,#e5e7eb)] shadow-xl p-4 flex flex-col gap-3">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-semibold">从微信联系人加入私域客户池</h3>
          <button type="button" class="text-xs text-[var(--app-text-muted,#888)]" @click="addContactModalOpen = false">关闭</button>
        </div>
        <input v-model="contactModalKw" type="search" placeholder="搜索昵称 / 备注 / 微信号…" class="h-8 px-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
        <div class="max-h-72 overflow-y-auto flex flex-col gap-1">
          <button v-for="c in contactModalCandidates" :key="c.username" type="button" class="w-full flex items-center gap-2.5 p-2 rounded-lg text-left hover:bg-[var(--app-hover,rgba(128,128,128,0.08))]" @click="addContactFromModal(c)">
            <div class="w-8 h-8 rounded-full overflow-hidden bg-gray-200 shrink-0 flex items-center justify-center text-xs">
              <img v-if="c.avatar" :src="c.avatar" alt="" class="w-full h-full object-cover" />
              <span v-else>{{ (c.displayName || c.username || '?').slice(0, 1) }}</span>
            </div>
            <div class="min-w-0 flex-1">
              <div class="text-xs font-medium truncate">{{ c.displayName || c.remark || c.nickname || c.username }}</div>
              <div class="text-[11px] text-[var(--app-text-muted,#888)] truncate">{{ c.username }}</div>
            </div>
            <span class="text-xs text-[#07c160]">加入</span>
          </button>
        </div>
      </div>
    </div>

    <!-- 弹窗：新建本地知识库 -->
    <div v-if="kbCreateModalOpen" class="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" @mousedown.self="kbCreateModalOpen = false">
      <form class="w-full max-w-sm rounded-xl bg-[var(--app-surface,#fff)] border border-[var(--app-border,#e5e7eb)] shadow-xl p-4 flex flex-col gap-3" @submit.prevent="createKbNow">
        <h3 class="text-sm font-semibold">新建私域知识库</h3>
        <input v-model="newKbName" type="text" placeholder="库名称，如：产品报价单 / 销冠话术库 / 5阶培育内容" class="h-8 px-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)]" />
        <input v-model="newKbDesc" type="text" placeholder="用途说明（可选）" class="h-8 px-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)]" />
        <div class="flex justify-end gap-2">
          <button type="button" class="px-3 py-1 rounded text-xs border" @click="kbCreateModalOpen = false">取消</button>
          <button type="submit" class="px-3.5 py-1 rounded text-xs bg-[#07c160] text-white" :disabled="!newKbName.trim()">创建</button>
        </div>
      </form>
    </div>

    <!-- 弹窗：从聊天记录一键提炼销冠话术 -->
    <div v-if="extractModalOpen" class="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" @mousedown.self="extractModalOpen = false">
      <div class="w-full max-w-md rounded-xl bg-[var(--app-surface,#fff)] border border-[var(--app-border,#e5e7eb)] shadow-xl p-4 flex flex-col gap-3">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-semibold">从真实聊天记录提炼销冠话术</h3>
          <button type="button" class="text-xs text-[var(--app-text-muted,#888)]" @click="extractModalOpen = false">关闭</button>
        </div>
        <p class="text-[11px] text-[var(--app-text-muted,#666)]">勾选 1~10 个会话（建议同时选「成交客户」与「砍价/丢单客户」），AI 自动提炼高频问答、异议应对与避坑指南直接写入当前知识库。</p>
        <input v-model="extractTitle" type="text" placeholder="生成手册标题" class="h-8 px-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)]" />
        <div class="max-h-60 overflow-y-auto flex flex-col gap-1 border rounded-lg p-2">
          <label v-for="c in contactModalCandidates" :key="c.username" class="flex items-center gap-2 p-1.5 rounded hover:bg-gray-50 cursor-pointer text-xs">
            <input v-model="extractSelectedUsernames" type="checkbox" :value="c.username" />
            <span class="truncate flex-1">{{ c.displayName || c.remark || c.nickname || c.username }}</span>
          </label>
        </div>
        <div class="flex justify-end gap-2">
          <button type="button" class="px-3 py-1 rounded text-xs border" @click="extractModalOpen = false">取消</button>
          <button type="button" class="px-3.5 py-1 rounded text-xs bg-[#07c160] text-white disabled:opacity-50" :disabled="extractingPlaybook || !extractSelectedUsernames.length" @click="runExtractPlaybook">
            {{ extractingPlaybook ? 'AI 提炼中…' : `开始提炼 (${extractSelectedUsernames.length})` }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import EmbeddedChatWorkspace from '~/components/chat/EmbeddedChatWorkspace.vue'
import { useApi } from '~/composables/useApi'
import { useChatAccountsStore } from '~/stores/chatAccounts'
import { usePrivacyStore } from '~/stores/privacy'

useHead({ title: '私域营销中心 - 微信数据分析工具' })

const route = useRoute()
const api = useApi()
const chatAccounts = useChatAccountsStore()
const { selectedAccount } = storeToRefs(chatAccounts)
const privacyStore = usePrivacyStore()
const { privacyMode } = storeToRefs(privacyStore)

// 布局宽度记忆（SSG 水合安全，onMounted 恢复 + 拖拽实时保存）
const LEFT_W_KEY = 'wda_crm_left_width_v1'
const RIGHT_W_KEY = 'wda_crm_right_width_v1'
const MID_OPEN_KEY = 'wda_crm_mid_open_v1'
const RIGHT_OPEN_KEY = 'wda_crm_right_open_v1'

const readNum = (key, fallback, min, max) => {
  if (!process.client || typeof window === 'undefined') return fallback
  try {
    const v = Number(window.localStorage.getItem(key))
    if (Number.isFinite(v) && v >= min && v <= max) return Math.round(v)
  } catch {}
  return fallback
}

const splitRootRef = ref(null)
const leftWidth = ref(310)
const rightChatWidth = ref(500)
const middlePaneOpen = ref(true)
const rightChatOpen = ref(true)

const restoreLayout = () => {
  if (!process.client || typeof window === 'undefined') return
  leftWidth.value = readNum(LEFT_W_KEY, 310, 240, 560)
  rightChatWidth.value = readNum(RIGHT_W_KEY, 500, 320, 960)
  try {
    middlePaneOpen.value = window.localStorage.getItem(MID_OPEN_KEY) !== '0'
    rightChatOpen.value = window.localStorage.getItem(RIGHT_OPEN_KEY) !== '0'
  } catch {}
}

const toggleMiddlePane = () => {
  middlePaneOpen.value = !middlePaneOpen.value
  try { window.localStorage.setItem(MID_OPEN_KEY, middlePaneOpen.value ? '1' : '0') } catch {}
}
const toggleRightChat = () => {
  rightChatOpen.value = !rightChatOpen.value
  try { window.localStorage.setItem(RIGHT_OPEN_KEY, rightChatOpen.value ? '1' : '0') } catch {}
}

let dragCleanup = null
const startDrag = (onMove) => {
  if (!process.client || typeof window === 'undefined') return
  if (dragCleanup) dragCleanup()
  const handleUp = () => { if (dragCleanup) dragCleanup() }
  document.body.style.cursor = 'col-resize'
  document.body.style.userSelect = 'none'
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', handleUp)
  dragCleanup = () => {
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', handleUp)
    document.body.style.cursor = ''
    document.body.style.userSelect = ''
    dragCleanup = null
  }
}

const startResizeLeft = (e) => {
  const startX = e.clientX
  const startW = leftWidth.value
  startDrag((ev) => {
    leftWidth.value = Math.max(240, Math.min(560, Math.round(startW + (ev.clientX - startX))))
    try { window.localStorage.setItem(LEFT_W_KEY, String(leftWidth.value)) } catch {}
  })
}
const resetLeftWidth = () => {
  leftWidth.value = 310
  try { window.localStorage.setItem(LEFT_W_KEY, '310') } catch {}
}
const startResizeRight = (e) => {
  const startX = e.clientX
  const startW = rightChatWidth.value
  const totalW = splitRootRef.value?.clientWidth || 1360
  const maxW = Math.max(360, Math.min(960, totalW - leftWidth.value - 260))
  startDrag((ev) => {
    rightChatWidth.value = Math.max(320, Math.min(maxW, Math.round(startW - (ev.clientX - startX))))
    try { window.localStorage.setItem(RIGHT_W_KEY, String(rightChatWidth.value)) } catch {}
  })
}
const resetRightWidth = () => {
  rightChatWidth.value = 500
  try { window.localStorage.setItem(RIGHT_W_KEY, '500') } catch {}
}
onBeforeUnmount(() => { if (dragCleanup) dragCleanup() })

// 核心状态
const activeTab = ref('followup')
const followupSubTab = ref('need_reply')
const globalNotice = ref('')
const globalError = ref('')
const copiedKey = ref('')

const loadingQueue = ref(false)
const loadingSilent = ref(false)
const loadingWorkspace = ref(false)
const loadingAny = computed(() => loadingQueue.value || loadingSilent.value || loadingWorkspace.value)

// 防漏数据
const queueSummary = ref({ needReplyCount: 0, needNudgeCount: 0, pendingPromiseCount: 0, activePromiseCount: 0 })
const needReply = ref([])
const needNudge = ref([])
const promises = ref([])

// CRM 数据
const customerPools = ref([])
const journeyStages = ref([])
const poolCounts = ref({})
const stageCounts = ref({})
const upcomingMilestones = ref([])
const crmContacts = ref([])
const personaSubjects = ref([])

// 沉默雷达
const silentMinDays = ref(15)
const silentItems = ref([])

// 客户池筛选
const poolSearch = ref('')
const selectedPoolFilter = ref('')
const selectedStageFilter = ref('')

// 当前选中客户 + 画像 + 破冰
const activeCustomer = ref(null)
const activePersona = ref(null)
const personaNotesDraft = ref('')
const crmForm = ref({ pool: 'nurture', journeyStage: 'new_icebreak', milestoneText: '', milestoneDate: '' })
const crmTagsInput = ref('')
const classifying = ref(false)
const analyzingPersona = ref(false)
const generatingIcebreaker = ref(false)
const icebreakerResult = ref(null)

// 知识库 & 红线
const kbSubView = ref('guardrails')
const knowledgeBases = ref([])
const activeKbId = ref('')
const kbChunks = ref([])
const kbNoteTitle = ref('')
const kbNoteContent = ref('')
const kbCreateModalOpen = ref(false)
const newKbName = ref('')
const newKbDesc = ref('')
const guardrailsDraft = ref({ priceFloorRule: '', forbiddenPromises: '', handoffTriggers: [] })
const savingGuardrails = ref(false)

// 建档 & 提炼弹窗
const addContactModalOpen = ref(false)
const contactModalKw = ref('')
const contactModalCandidates = ref([])
const extractModalOpen = ref(false)
const extractTitle = ref('销冠聊天记录提炼话术与异议处理')
const extractSelectedUsernames = ref([])
const extractingPlaybook = ref(false)

const mainTabs = computed(() => [
  { id: 'followup', label: '今日防漏', badge: Number(queueSummary.value.needReplyCount || 0) },
  { id: 'silent', label: '沉默雷达', badge: silentItems.value.length, badgeClass: 'bg-amber-100 text-amber-800' },
  { id: 'pools', label: '7大客户池 & 画像', badge: mergedCustomers.value.length, badgeClass: 'bg-emerald-100 text-emerald-700' },
  { id: 'knowledge', label: '知识库 & 红线', badge: knowledgeBases.value.length, badgeClass: 'bg-gray-200 text-gray-700' },
])

const mergedCustomers = computed(() => {
  const byU = new Map()
  for (const c of crmContacts.value) {
    byU.set(c.username, { ...c })
  }
  for (const s of personaSubjects.value) {
    const prev = byU.get(s.username)
    if (prev) {
      prev.personaId = s.id
      prev.displayName = prev.displayName || s.displayName
      prev.avatar = prev.avatar || s.avatar
    } else {
      byU.set(s.username, {
        username: s.username,
        displayName: s.displayName || s.username,
        avatar: s.avatar || '',
        pool: 'nurture',
        journeyStage: 'new_icebreak',
        tags: [],
        milestoneText: '',
        milestoneDate: '',
        personaId: s.id,
      })
    }
  }
  return Array.from(byU.values())
})

const filteredPoolCustomers = computed(() => {
  const kw = poolSearch.value.trim().toLowerCase()
  return mergedCustomers.value.filter((c) => {
    if (selectedPoolFilter.value && c.pool !== selectedPoolFilter.value) return false
    if (selectedStageFilter.value && c.journeyStage !== selectedStageFilter.value) return false
    if (!kw) return true
    const hay = `${c.displayName} ${c.username} ${(c.tags || []).join(' ')} ${c.milestoneText || ''}`.toLowerCase()
    return hay.includes(kw)
  })
})

const activeKb = computed(() => knowledgeBases.value.find((k) => k.id === activeKbId.value) || null)

const personaCardSections = computed(() => {
  const c = activePersona.value?.card || {}
  return [
    { key: 'background', title: '身份与背景', items: c.background || [] },
    { key: 'communicationStyle', title: '沟通风格与性格', items: c.communicationStyle || [] },
    { key: 'preferencesAndTaboos', title: '偏好与雷区', items: c.preferencesAndTaboos || [] },
    { key: 'keyEventsAndPromises', title: '关键往来与约定', items: c.keyEventsAndPromises || [] },
    { key: 'suggestions', title: '沟通推进建议', items: c.suggestions || [] },
  ]
})

const poolLabel = (id) => customerPools.value.find((p) => p.id === id)?.label || '培育池'
const stageLabel = (id) => journeyStages.value.find((s) => s.id === id)?.label || '新加破冰'

const flashNotice = (msg) => {
  globalError.value = ''
  globalNotice.value = msg
  setTimeout(() => { if (globalNotice.value === msg) globalNotice.value = '' }, 3200)
}

const copyText = async (text, key) => {
  try {
    await navigator.clipboard.writeText(String(text || ''))
    copiedKey.value = key
    setTimeout(() => { if (copiedKey.value === key) copiedKey.value = '' }, 1600)
  } catch {}
}

// 数据加载
const loadWorkspace = async () => {
  if (!selectedAccount.value) return
  loadingWorkspace.value = true
  try {
    const [ws, pRes, kbRes] = await Promise.all([
      api.getCrmWorkspace(selectedAccount.value),
      api.listPersonaSubjects(selectedAccount.value),
      api.listKnowledgeBases(selectedAccount.value),
    ])
    customerPools.value = ws?.pools || []
    journeyStages.value = ws?.stages || []
    poolCounts.value = ws?.poolCounts || {}
    stageCounts.value = ws?.stageCounts || {}
    upcomingMilestones.value = ws?.upcomingMilestones || []
    crmContacts.value = ws?.contacts || []
    if (ws?.guardrails) guardrailsDraft.value = { ...ws.guardrails }
    personaSubjects.value = pRes?.subjects || []
    knowledgeBases.value = kbRes?.bases || []
    if (!activeKbId.value && knowledgeBases.value.length) {
      activeKbId.value = knowledgeBases.value[0].id
    }
  } catch (e) {
    globalError.value = e?.message || '加载私域工作台失败'
  } finally {
    loadingWorkspace.value = false
  }
}

const loadQueue = async () => {
  if (!selectedAccount.value) return
  loadingQueue.value = true
  try {
    const resp = await api.getCopilotQueue(selectedAccount.value, 60)
    queueSummary.value = resp?.summary || queueSummary.value
    needReply.value = resp?.needReply || []
    needNudge.value = resp?.needNudge || []
    promises.value = resp?.promises || []
  } catch (e) {
    globalError.value = e?.message || '扫描防漏跟进失败'
  } finally {
    loadingQueue.value = false
  }
}

const loadSilentRadar = async () => {
  if (!selectedAccount.value) return
  loadingSilent.value = true
  try {
    const resp = await api.getCrmSilentRadar(selectedAccount.value, { minDays: silentMinDays.value, maxSessions: 120 })
    silentItems.value = resp?.items || []
  } catch (e) {
    globalError.value = e?.message || '扫描沉默客户失败'
  } finally {
    loadingSilent.value = false
  }
}

const changeSilentDays = (d) => {
  silentMinDays.value = d
  void loadSilentRadar()
}

const switchTab = (tabId) => {
  activeTab.value = tabId
  if (tabId === 'silent' && !silentItems.value.length) void loadSilentRadar()
  if (tabId === 'knowledge' && activeKbId.value && kbSubView.value === 'base') void loadKbChunks(activeKbId.value)
}

const refreshAll = async () => {
  globalError.value = ''
  await chatAccounts.ensureLoaded()
  await Promise.all([loadWorkspace(), loadQueue()])
  if (activeTab.value === 'silent') await loadSilentRadar()
}

// 选中客户并加载其 CRM 档案 + 人物画像
const selectCustomer = async (item) => {
  const u = String(item?.username || '').trim()
  if (!u || !selectedAccount.value) return
  activeCustomer.value = {
    username: u,
    displayName: String(item?.displayName || u),
    avatar: String(item?.avatar || ''),
  }
  icebreakerResult.value = null
  const existingCrm = crmContacts.value.find((c) => c.username === u)
  crmForm.value = {
    pool: existingCrm?.pool || item?.pool || 'nurture',
    journeyStage: existingCrm?.journeyStage || item?.journeyStage || 'new_icebreak',
    milestoneText: existingCrm?.milestoneText || item?.milestoneText || '',
    milestoneDate: existingCrm?.milestoneDate || item?.milestoneDate || '',
  }
  crmTagsInput.value = (existingCrm?.tags || item?.tags || []).join(', ')

  const subj = personaSubjects.value.find((s) => s.username === u)
  if (subj?.id) {
    try {
      const resp = await api.getPersonaSubject(subj.id)
      activePersona.value = resp?.subject || null
      personaNotesDraft.value = activePersona.value?.notes || ''
    } catch {
      activePersona.value = null
    }
  } else {
    activePersona.value = null
    personaNotesDraft.value = ''
  }
}

const saveCrmForm = async () => {
  if (!activeCustomer.value || !selectedAccount.value) return
  const tags = crmTagsInput.value.split(/[,，、\s]+/).map((x) => x.trim()).filter(Boolean)
  try {
    await api.upsertCrmContact(activeCustomer.value.username, {
      account: selectedAccount.value,
      display_name: activeCustomer.value.displayName,
      avatar: activeCustomer.value.avatar,
      pool: crmForm.value.pool,
      journey_stage: crmForm.value.journeyStage,
      tags,
      milestone_text: crmForm.value.milestoneText,
      milestone_date: crmForm.value.milestoneDate,
    })
    await loadWorkspace()
    flashNotice('客户分层与时间节点已保存')
  } catch (e) {
    globalError.value = e?.message || '保存分层失败'
  }
}

const quickMoveToPool = async (item, pool) => {
  if (!selectedAccount.value) return
  try {
    await api.upsertCrmContact(item.username, {
      account: selectedAccount.value,
      display_name: item.displayName,
      avatar: item.avatar || '',
      pool,
    })
    await Promise.all([loadWorkspace(), loadSilentRadar()])
    flashNotice(`已将「${item.displayName}」移入${poolLabel(pool)}`)
  } catch {}
}

const runAiClassify = async () => {
  if (!activeCustomer.value || classifying.value) return
  classifying.value = true
  globalError.value = ''
  try {
    const resp = await api.aiClassifyCrmContact(activeCustomer.value.username, {
      account: selectedAccount.value,
      display_name: activeCustomer.value.displayName,
      avatar: activeCustomer.value.avatar,
    })
    const c = resp?.contact
    if (c) {
      crmForm.value = {
        pool: c.pool,
        journeyStage: c.journeyStage,
        milestoneText: c.milestoneText || '',
        milestoneDate: c.milestoneDate || '',
      }
      crmTagsInput.value = (c.tags || []).join(', ')
    }
    await loadWorkspace()
    flashNotice(resp?.reason ? `AI 分层完成：${resp.reason}` : 'AI 已完成客户分层与标签建议')
  } catch (e) {
    globalError.value = e?.data?.detail || e?.message || 'AI 分层失败'
  } finally {
    classifying.value = false
  }
}

const ensurePersonaSubject = async () => {
  if (activePersona.value?.id) return activePersona.value.id
  const resp = await api.createPersonaSubject({
    account: selectedAccount.value,
    username: activeCustomer.value.username,
    display_name: activeCustomer.value.displayName,
    avatar: activeCustomer.value.avatar,
    notes: personaNotesDraft.value,
  })
  activePersona.value = resp?.subject || null
  await loadWorkspace()
  return activePersona.value?.id
}

const runPersonaAnalyze = async () => {
  if (!activeCustomer.value || analyzingPersona.value) return
  analyzingPersona.value = true
  globalError.value = ''
  try {
    const sid = await ensurePersonaSubject()
    if (!sid) throw new Error('创建档案失败')
    const resp = await api.analyzePersonaSubject(sid, { max_messages: 300 })
    activePersona.value = resp?.subject || activePersona.value
    await loadWorkspace()
    flashNotice(resp?.message || 'AI 人物画像已生成')
  } catch (e) {
    globalError.value = e?.data?.detail || e?.message || '生成画像失败，请检查 AI 模型设置'
  } finally {
    analyzingPersona.value = false
  }
}

const savePersonaNotes = async () => {
  if (!activeCustomer.value) return
  try {
    const sid = await ensurePersonaSubject()
    if (!sid) return
    const resp = await api.updatePersonaSubject(sid, { notes: personaNotesDraft.value })
    activePersona.value = resp?.subject || activePersona.value
    flashNotice('补充备注已保存')
  } catch {}
}

const removePersonaFact = async (factId) => {
  try {
    await api.deletePersonaFact(factId)
    if (activePersona.value?.id) {
      const resp = await api.getPersonaSubject(activePersona.value.id)
      activePersona.value = resp?.subject || activePersona.value
    }
  } catch {}
}

const runIcebreaker = async () => {
  if (!activeCustomer.value || generatingIcebreaker.value) return
  generatingIcebreaker.value = true
  globalError.value = ''
  try {
    icebreakerResult.value = await api.generateCrmIcebreaker(activeCustomer.value.username, {
      account: selectedAccount.value,
      display_name: activeCustomer.value.displayName,
    })
  } catch (e) {
    globalError.value = e?.data?.detail || e?.message || '生成记忆破冰失败'
  } finally {
    generatingIcebreaker.value = false
  }
}

// 防漏操作
const markHandled = async (username, status, lastMsgTime) => {
  try {
    await api.updateCopilotSessionState(username, {
      account: selectedAccount.value,
      status,
      last_handled_msg_time: Math.max(Number(lastMsgTime || 0), Math.floor(Date.now() / 1000)),
    })
    await loadQueue()
    flashNotice(status === 'done' ? '已标记处理完成' : '已标记无需回复')
  } catch {}
}
const setPromiseStatus = async (id, status) => {
  try { await api.updateCopilotPromise(id, { status }); await loadQueue() } catch {}
}
const removePromise = async (id) => {
  try { await api.deleteCopilotPromise(id); await loadQueue() } catch {}
}
const jumpFullChat = (username) => {
  if (username) void navigateTo(`/chat/${encodeURIComponent(username)}`)
}

// 知识库 & 红线操作
const loadKbChunks = async (kbId) => {
  try {
    const resp = await api.listKnowledgeChunks(kbId, 80, 0)
    kbChunks.value = resp?.chunks || []
  } catch {}
}
const selectKnowledgeBase = (kbId) => {
  activeKbId.value = kbId
  kbSubView.value = 'base'
  void loadKbChunks(kbId)
}
const createKbNow = async () => {
  if (!newKbName.value.trim() || !selectedAccount.value) return
  try {
    const resp = await api.createKnowledgeBase({ account: selectedAccount.value, name: newKbName.value.trim(), description: newKbDesc.value.trim() })
    newKbName.value = ''
    newKbDesc.value = ''
    kbCreateModalOpen.value = false
    await loadWorkspace()
    if (resp?.base?.id) selectKnowledgeBase(resp.base.id)
    flashNotice('知识库已创建')
  } catch (e) {
    globalError.value = e?.message || '创建失败'
  }
}
const submitKbNote = async () => {
  if (!activeKb.value || !kbNoteContent.value.trim()) return
  try {
    await api.addKnowledgeNote(activeKb.value.id, { title: kbNoteTitle.value.trim() || '私域资料', content: kbNoteContent.value.trim() })
    kbNoteTitle.value = ''
    kbNoteContent.value = ''
    await Promise.all([loadKbChunks(activeKb.value.id), loadWorkspace()])
    flashNotice('已录入知识库')
  } catch {}
}
const removeKbChunk = async (id) => {
  try {
    await api.deleteKnowledgeChunk(id)
    if (activeKb.value) await Promise.all([loadKbChunks(activeKb.value.id), loadWorkspace()])
  } catch {}
}
const removeActiveKb = async () => {
  if (!activeKb.value) return
  try {
    await api.deleteKnowledgeBase(activeKb.value.id)
    activeKbId.value = ''
    kbChunks.value = []
    kbSubView.value = 'guardrails'
    await loadWorkspace()
  } catch {}
}
const saveGuardrailsNow = async () => {
  if (!selectedAccount.value) return
  savingGuardrails.value = true
  try {
    await api.saveCrmGuardrails({
      account: selectedAccount.value,
      price_floor_rule: guardrailsDraft.value.priceFloorRule,
      forbidden_promises: guardrailsDraft.value.forbiddenPromises,
      handoff_triggers: guardrailsDraft.value.handoffTriggers,
    })
    flashNotice('销冠 5 大红线与价格底线已保存')
  } catch (e) {
    globalError.value = e?.message || '保存红线失败'
  } finally {
    savingGuardrails.value = false
  }
}

// 联系人弹窗 & 销冠提炼弹窗
const loadModalContacts = async () => {
  if (!selectedAccount.value) return
  try {
    const resp = await api.listChatContacts({ account: selectedAccount.value, keyword: contactModalKw.value || '', include_officials: false, limit: 50, offset: 0 })
    contactModalCandidates.value = resp?.contacts || []
  } catch {}
}
const openAddContactModal = async () => {
  addContactModalOpen.value = true
  await loadModalContacts()
}
const addContactFromModal = async (c) => {
  addContactModalOpen.value = false
  const name = c.displayName || c.remark || c.nickname || c.username
  try {
    await api.upsertCrmContact(c.username, { account: selectedAccount.value, display_name: name, avatar: c.avatar || '', pool: 'nurture' })
    await api.createPersonaSubject({ account: selectedAccount.value, username: c.username, display_name: name, avatar: c.avatar || '' })
    await loadWorkspace()
    await selectCustomer({ username: c.username, displayName: name, avatar: c.avatar || '' })
    flashNotice(`已将「${name}」加入私域客户池`)
  } catch {}
}
const openExtractModal = async () => {
  extractModalOpen.value = true
  extractSelectedUsernames.value = []
  await loadModalContacts()
}
const runExtractPlaybook = async () => {
  if (!activeKb.value || !extractSelectedUsernames.value.length || extractingPlaybook.value) return
  extractingPlaybook.value = true
  globalError.value = ''
  try {
    await api.extractKnowledgeFromChats(activeKb.value.id, {
      usernames: extractSelectedUsernames.value,
      title: extractTitle.value.trim() || '销冠聊天记录提炼话术与异议处理',
    })
    extractModalOpen.value = false
    await Promise.all([loadKbChunks(activeKb.value.id), loadWorkspace()])
    flashNotice('已从所选聊天记录提炼《销冠话术与避坑手册》并写入知识库')
  } catch (e) {
    globalError.value = e?.data?.detail || e?.message || '提炼销冠话术失败'
  } finally {
    extractingPlaybook.value = false
  }
}

let kwTimer = null
watch(contactModalKw, () => {
  if (!addContactModalOpen.value) return
  if (kwTimer) clearTimeout(kwTimer)
  kwTimer = setTimeout(loadModalContacts, 220)
})

const applyRouteQuery = async () => {
  const qTab = String(route.query?.tab || '').trim()
  if (['followup', 'silent', 'pools', 'knowledge'].includes(qTab)) {
    activeTab.value = qTab
  }
  const qUser = String(route.query?.username || '').trim()
  if (qUser && selectedAccount.value) {
    const qName = String(route.query?.name || qUser)
    const qAvatar = String(route.query?.avatar || '')
    if (!crmContacts.value.some((c) => c.username === qUser)) {
      try {
        await api.upsertCrmContact(qUser, { account: selectedAccount.value, display_name: qName, avatar: qAvatar, pool: 'nurture' })
        await api.createPersonaSubject({ account: selectedAccount.value, username: qUser, display_name: qName, avatar: qAvatar })
        await loadWorkspace()
      } catch {}
    }
    await selectCustomer({ username: qUser, displayName: qName, avatar: qAvatar })
  } else if (!activeCustomer.value) {
    const first = needReply.value[0] || needNudge.value[0] || mergedCustomers.value[0]
    if (first) await selectCustomer(first)
  }
}

watch(selectedAccount, async () => {
  activeCustomer.value = null
  activePersona.value = null
  await refreshAll()
  await applyRouteQuery()
})

watch(() => [route.query?.tab, route.query?.username], () => {
  void applyRouteQuery()
})

onMounted(async () => {
  restoreLayout()
  await refreshAll()
  await applyRouteQuery()
})
</script>
