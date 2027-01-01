<template>
  <div class="h-full flex flex-col min-h-0 bg-[var(--app-bg,#f5f5f5)] text-[var(--app-text-primary,#111)]">
    <!-- 顶栏：私域营销中心导航与视图控制 -->
    <header class="px-4 py-2.5 border-b border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex items-center justify-between gap-3 flex-wrap shrink-0">
      <div class="flex items-center gap-3 flex-wrap">
        <h1 class="text-base font-semibold">私域营销</h1>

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
          v-if="!isFullWidthTab"
          type="button"
          class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] text-xs hover:border-[var(--app-accent,#07c160)]"
          @click="toggleMiddlePane"
        >
          {{ middlePaneOpen ? '隐藏档案' : '显示档案' }}
        </button>
        <button
          v-if="!isFullWidthTab"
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

    <!-- 主区 2 子导航栏：客户旅途看板 / 运营日历 / 7大池列表 -->
    <div v-if="activeTab === 'journey'" class="px-4 py-2 border-b border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex items-center justify-between gap-2 shrink-0">
      <div class="flex items-center gap-1 bg-[var(--app-surface-subtle,#f3f4f6)] p-0.5 rounded-lg text-xs">
        <button
          type="button"
          class="px-3 py-1 rounded-md transition"
          :class="journeySubView === 'kanban' ? 'bg-[var(--app-surface,#fff)] text-[#07c160] font-semibold shadow-xs' : 'text-[var(--app-text-secondary,#666)]'"
          @click="journeySubView = 'kanban'"
        >
          🗂️ 旅途看板
        </button>
        <button
          type="button"
          class="px-3 py-1 rounded-md transition"
          :class="journeySubView === 'calendar' ? 'bg-[var(--app-surface,#fff)] text-[#07c160] font-semibold shadow-xs' : 'text-[var(--app-text-secondary,#666)]'"
          @click="switchToCalendarView"
        >
          📅 运营日历
        </button>
        <button
          type="button"
          class="px-3 py-1 rounded-md transition"
          :class="journeySubView === 'list' ? 'bg-[var(--app-surface,#fff)] text-[#07c160] font-semibold shadow-xs' : 'text-[var(--app-text-secondary,#666)]'"
          @click="journeySubView = 'list'"
        >
          👥 7大池列表 ({{ mergedCustomers.length }})
        </button>
      </div>
    </div>

    <!-- 旅途看板（全宽） -->
    <div v-if="activeTab === 'journey' && journeySubView === 'kanban'" class="flex-1 min-h-0 overflow-hidden">
      <JourneyKanbanBoard
        :stages="journeyStages"
        :pools="customerPools"
        :customers="mergedCustomers"
        :journey-sops="journeySops"
        :completed-steps="completedJourneySteps"
        :privacy-mode="privacyMode"
        @move-stage="onKanbanMoveStage"
        @open-customer="openCustomerFromJourneyView"
        @add-contact="openAddContactModal"
      />
    </div>

    <!-- 私域运营日历（全宽） -->
    <div v-else-if="activeTab === 'journey' && journeySubView === 'calendar'" class="flex-1 min-h-0 overflow-hidden">
      <OperationCalendarView
        :year="calendarYear"
        :month="calendarMonth"
        :events-by-date="calendarEventsByDate"
        :privacy-mode="privacyMode"
        @change-month="onCalendarChangeMonth"
        @open-customer="openCustomerFromJourneyView"
        @complete-step="onCompleteCalendarStep"
      />
    </div>

    <!-- 主区 3：规则与素材后台（左侧二级导航 + 右侧配置区） -->
    <div v-else-if="activeTab === 'rules'" class="flex-1 min-h-0 flex overflow-hidden">
      <aside class="w-48 shrink-0 border-r border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-2.5 flex flex-col gap-1 text-xs">
        <div class="px-2 py-1 text-[10.5px] font-semibold text-[var(--app-text-muted,#888)]">配一次 · 自动派活</div>
        <button
          v-for="rm in rulesSubMenus"
          :key="rm.id"
          type="button"
          class="w-full px-2.5 py-2 rounded-lg text-left transition flex items-center justify-between gap-1"
          :class="rulesSubView === rm.id ? 'bg-[#07c160]/12 text-[#07c160] font-semibold' : 'text-[var(--app-text-secondary,#555)] hover:bg-[var(--app-hover,rgba(128,128,128,0.08))]'"
          @click="switchRulesSubView(rm.id)"
        >
          <span>{{ rm.label }}</span>
        </button>
      </aside>

      <div class="flex-1 min-w-0 flex overflow-hidden">
        <!-- 3.1 旅途 SOP 模板编辑器 -->
        <div v-if="rulesSubView === 'sops'" class="flex-1 min-h-0 overflow-y-auto p-5">
          <JourneySopEditor
            :stages="journeyStages"
            :sops="journeySops"
            :saving="savingSops"
            @save="saveJourneySopsNow"
          />
        </div>

        <!-- 3.2 沉默激活阶梯（春阳同款卡片） -->
        <div v-else-if="rulesSubView === 'silent'" class="flex-1 min-h-0 overflow-y-auto p-5">
          <div class="max-w-3xl mx-auto flex flex-col gap-3">
            <div class="flex items-center justify-between gap-2 flex-wrap">
              <div>
                <h2 class="text-base font-semibold">沉默激活阶梯 · 先给你过目</h2>
                <p class="text-xs text-[var(--app-text-muted,#888)]">从最后一条消息算起；已成交/熟人/勿扰池不触发，命中后仅进「今日待办」等你确认发送。</p>
              </div>
              <div class="flex items-center gap-2 text-xs">
                <label class="inline-flex items-center gap-1.5 cursor-pointer select-none">
                  <input v-model="silentConfig.masterEnabled" type="checkbox" class="accent-[#07c160]" @change="persistSilentConfig" />
                  <span>总开关</span>
                </label>
                <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#d1d5db)] bg-white hover:border-[#07c160]" @click="openAddSilentRuleModal">
                  + 自定义时间
                </button>
              </div>
            </div>
            <div v-if="loadingSilent" class="text-xs text-center text-[var(--app-text-muted,#888)] py-10">正在按阶梯扫描沉默客户…</div>
            <div
              v-for="rule in silentConfig.rules"
              :key="rule.id"
              class="rounded-xl border bg-[var(--app-surface,#fff)] transition"
              :class="rule.enabled && silentConfig.masterEnabled ? 'border-gray-300' : 'border-[var(--app-border,#eee)] opacity-75'"
            >
              <div class="px-4 py-3 flex items-center justify-between gap-2 cursor-pointer" @click="toggleExpandSilentRule(rule.id)">
                <div class="min-w-0 flex-1">
                  <div class="flex items-center gap-2">
                    <span class="text-xs font-semibold">{{ rule.label }}</span>
                    <span v-if="(silentTierHits[rule.id] || []).length > 0" class="px-1.5 py-0.2 rounded-full text-[10px] font-medium bg-amber-100 text-amber-800">
                      命中 {{ (silentTierHits[rule.id] || []).length }} 人
                    </span>
                  </div>
                  <div class="text-[11px] text-[var(--app-text-muted,#888)] mt-0.5">
                    {{ rule.enabled && silentConfig.masterEnabled ? (rule.strategy || '开着 · 命中后进今日待办') : '关着' }}
                  </div>
                </div>
                <div class="flex items-center gap-2 shrink-0" @click.stop>
                  <button type="button" class="px-2.5 py-1 rounded border border-[var(--app-border,#e5e7eb)] text-xs hover:border-[#07c160]" @click="openEditSilentRule(rule)">编辑</button>
                  <input v-model="rule.enabled" type="checkbox" class="w-4 h-4 accent-[#07c160] cursor-pointer" @change="persistSilentConfig" />
                </div>
              </div>
              <div v-if="expandedSilentRuleId === rule.id" class="border-t border-[var(--app-border,#f1f5f9)] p-3 flex flex-col gap-1.5 bg-[var(--app-surface-subtle,#fafafa)] rounded-b-xl">
                <div v-if="!(silentTierHits[rule.id] || []).length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-3">当前档位暂无命中客户</div>
                <div
                  v-for="item in (silentTierHits[rule.id] || [])"
                  :key="item.username"
                  class="p-2.5 rounded-lg border border-[var(--app-border,#eee)] bg-white flex items-center justify-between gap-2 cursor-pointer hover:border-[#07c160]"
                  @click="openCustomerFromJourneyView(item)"
                >
                  <div class="min-w-0">
                    <div class="text-xs font-medium truncate">{{ item.displayName }} · <span class="text-amber-700">{{ formatSilentDuration(item.silentMinutes) }}</span></div>
                    <div class="text-[11px] text-[var(--app-text-muted,#777)] truncate">{{ item.lastMsgText || '无文本预览' }}</div>
                  </div>
                  <span class="text-[11px] text-[#07c160] shrink-0">查看对话 →</span>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- 3.3 内容资产库 -->
        <div v-else-if="rulesSubView === 'assets'" class="flex-1 min-h-0 overflow-y-auto p-5">
      <div class="max-w-5xl mx-auto flex flex-col gap-4">
        <div class="flex items-center justify-between gap-3 flex-wrap">
          <div>
            <h2 class="text-base font-semibold">私域内容资产库（1v1 / 朋友圈 / 社群可复用）</h2>
            <p class="text-xs text-[var(--app-text-muted,#888)] mt-0.5">
              把经过实战验证的好话术、避坑清单、朋友圈晒单文案沉淀成资产；使用 ≥5 次且回复率 &lt;10% 时自动亮「建议淘汰」黄灯。
            </p>
          </div>
          <div class="flex items-center gap-1.5 text-xs">
            <button
              v-for="ch in [{ id: '', label: '全部渠道' }, { id: '1v1', label: '1v1 私聊' }, { id: 'moments', label: '朋友圈' }, { id: 'group', label: '社群' }]"
              :key="ch.id"
              type="button"
              class="px-2.5 py-1 rounded-md border"
              :class="assetChannelFilter === ch.id ? 'border-[#07c160] bg-[#07c160]/12 text-[#07c160] font-medium' : 'border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]'"
              @click="assetChannelFilter = ch.id"
            >
              {{ ch.label }}
            </button>
          </div>
        </div>

        <!-- 新增资产表单 -->
        <form class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2.5" @submit.prevent="submitContentAsset">
          <div class="text-xs font-semibold">新增可复用内容资产</div>
          <div class="grid grid-cols-1 sm:grid-cols-4 gap-2 text-xs">
            <input v-model="assetForm.title" type="text" placeholder="资产标题（如：嫌贵降阶对比模板）" class="sm:col-span-2 h-8 px-2.5 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
            <select v-model="assetForm.channel" class="h-8 px-2 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]">
              <option value="1v1">渠道：1v1 私聊</option>
              <option value="moments">渠道：朋友圈</option>
              <option value="group">渠道：社群</option>
            </select>
            <select v-model="assetForm.stage" class="h-8 px-2 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]">
              <option value="">适用阶段：全部</option>
              <option v-for="s in journeyStages" :key="s.id" :value="s.id">{{ s.label }}</option>
            </select>
          </div>
          <textarea v-model="assetForm.body" rows="3" placeholder="输入话术正文或轻价值清单内容…" class="w-full p-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
          <div class="flex justify-end">
            <button type="submit" class="px-4 py-1.5 rounded-md bg-[#07c160] text-white text-xs font-medium disabled:opacity-50" :disabled="!assetForm.title.trim() || !assetForm.body.trim()">
              保存到资产库
            </button>
          </div>
        </form>

        <!-- 资产卡片列表 -->
        <div v-if="!filteredAssets.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-12 rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]">
          暂无内容资产，先在上方沉淀 1 条你最常用的高转化话术或避坑清单吧。
        </div>
        <div v-else class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <article v-for="a in filteredAssets" :key="a.id" class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-3.5 flex flex-col gap-2">
            <div class="flex items-start justify-between gap-2">
              <div class="min-w-0">
                <div class="text-xs font-semibold flex items-center gap-1.5 flex-wrap">
                  <span>{{ a.title }}</span>
                  <span class="px-1.5 py-0.5 rounded text-[10px] bg-gray-100 text-gray-600">{{ a.channel === 'moments' ? '朋友圈' : a.channel === 'group' ? '社群' : '1v1' }}</span>
                  <span v-if="a.shouldRetire" class="px-1.5 py-0.5 rounded text-[10px] bg-amber-100 text-amber-800 font-medium">⚠️ 低命中建议淘汰</span>
                </div>
                <div class="text-[10.5px] text-[var(--app-text-muted,#888)] mt-0.5">
                  已用 {{ a.usedCount || 0 }} 次 · 收到回复 {{ a.replyCount || 0 }} 次 · 命中率 {{ a.hitRate != null ? `${a.hitRate}%` : '待样本' }}
                </div>
              </div>
              <div class="flex items-center gap-1 shrink-0">
                <button type="button" class="px-2 py-1 rounded bg-[#07c160] text-white text-[10px]" @click="copyAsset(a)">
                  {{ copiedKey === `asset-${a.id}` ? '已复制 ✓' : '复制' }}
                </button>
                <button type="button" class="px-1.5 py-1 rounded text-rose-500 text-[10px] hover:underline" @click="removeAsset(a.id)">删</button>
              </div>
            </div>
            <pre class="text-xs whitespace-pre-wrap break-words leading-5 text-[var(--app-text-secondary,#333)] font-sans bg-[var(--app-surface-subtle,#f8fafc)] p-2.5 rounded-lg max-h-40 overflow-y-auto">{{ a.body }}</pre>
          </article>
        </div>
      </div>
    </div>

        <!-- 3.4 周复盘看板 -->
        <div v-else-if="rulesSubView === 'review'" class="flex-1 min-h-0 overflow-y-auto p-5">
      <div class="max-w-5xl mx-auto flex flex-col gap-4">
        <div class="flex items-center justify-between gap-3 flex-wrap">
          <div>
            <h2 class="text-base font-semibold">私域周复盘看板（诚实口径 · 只算真实回填）</h2>
            <p class="text-xs text-[var(--app-text-muted,#888)] mt-0.5">
              {{ weeklyReview?.dataSourceNotice || '基于本机人工回填的触达日志与红线拦截记录统计，绝不编造不可观测数据。' }}
            </p>
          </div>
          <div class="flex items-center gap-1.5 text-xs">
            <button
              v-for="d in [7, 14, 30]"
              :key="d"
              type="button"
              class="px-2.5 py-1 rounded-md border"
              :class="reviewDays === d ? 'border-[#07c160] bg-[#07c160]/12 text-[#07c160] font-medium' : 'border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]'"
              @click="changeReviewDays(d)"
            >
              近 {{ d }} 天
            </button>
          </div>
        </div>

        <!-- 核心可观测指标 -->
        <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
          <div class="p-3 rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]">
            <div class="text-[11px] text-[var(--app-text-muted,#888)]">人工已发触达</div>
            <div class="text-xl font-semibold mt-1 text-[#07c160]">{{ weeklyReview?.metrics?.sentCount ?? 0 }}</div>
          </div>
          <div class="p-3 rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]">
            <div class="text-[11px] text-[var(--app-text-muted,#888)]">客户已回复</div>
            <div class="text-xl font-semibold mt-1 text-blue-600">{{ weeklyReview?.metrics?.repliedCount ?? 0 }}</div>
          </div>
          <div class="p-3 rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]">
            <div class="text-[11px] text-[var(--app-text-muted,#888)]">阶段推进</div>
            <div class="text-xl font-semibold mt-1 text-emerald-700">{{ weeklyReview?.metrics?.progressedCount ?? 0 }}</div>
          </div>
          <div class="p-3 rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]">
            <div class="text-[11px] text-[var(--app-text-muted,#888)]">建议采纳率</div>
            <div class="text-xl font-semibold mt-1">{{ weeklyReview?.metrics?.adoptionRate != null ? `${weeklyReview.metrics.adoptionRate}%` : '—' }}</div>
          </div>
          <div class="p-3 rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]">
            <div class="text-[11px] text-[var(--app-text-muted,#888)]">红线人工接管</div>
            <div class="text-xl font-semibold mt-1 text-rose-600">{{ weeklyReview?.metrics?.redlineInterceptCount ?? 0 }}</div>
          </div>
          <div class="p-3 rounded-xl border border-dashed border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#f9fafb)]">
            <div class="text-[11px] text-[var(--app-text-muted,#888)]">删好友率 / 线下成交</div>
            <div class="text-xs font-medium mt-1.5 text-[var(--app-text-muted,#666)]">unknown（纯本地只读不可观测）</div>
          </div>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
          <!-- 驳回原因分布 -->
          <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2">
            <div class="text-xs font-semibold">AI 建议驳回原因分布（用于反向调优）</div>
            <div v-if="!Object.keys(weeklyReview?.rejectBreakdown || {}).length" class="text-xs text-[var(--app-text-muted,#888)] py-4">暂无驳回记录</div>
            <div v-for="(cnt, rKey) in (weeklyReview?.rejectBreakdown || {})" :key="rKey" class="flex items-center justify-between text-xs py-1 border-b border-[var(--app-border,#f1f5f9)]">
              <span>{{ rejectReasonLabel(rKey) }}</span>
              <span class="font-semibold tabular-nums">{{ cnt }} 次</span>
            </div>
          </section>

          <!-- 低命中待淘汰内容资产 -->
          <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2">
            <div class="text-xs font-semibold">低命中待淘汰话术（使用 ≥5 次且回复率 &lt;10%）</div>
            <div v-if="!(weeklyReview?.lowHitAssets || []).length" class="text-xs text-[var(--app-text-muted,#888)] py-4">当前暂无需要淘汰的低效话术</div>
            <div v-for="a in (weeklyReview?.lowHitAssets || [])" :key="a.id" class="flex items-center justify-between text-xs py-1 border-b border-[var(--app-border,#f1f5f9)]">
              <span class="truncate">{{ a.title }}</span>
              <span class="text-amber-700 shrink-0">{{ a.replyCount }}/{{ a.usedCount }} ({{ a.hitRate ?? 0 }}%)</span>
            </div>
          </section>
        </div>

        <!-- 最近触达回填明细 -->
        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2">
          <div class="text-xs font-semibold">最近人工触达与回填记录</div>
          <div v-if="!(weeklyReview?.recentLogs || []).length" class="text-xs text-[var(--app-text-muted,#888)] py-6 text-center">
            暂无回填记录。在「今日作战台」「破冰」或「帮我回」点击「标记已发送」后将自动出现在这里。
          </div>
          <div v-for="lg in (weeklyReview?.recentLogs || [])" :key="lg.id" class="flex items-center justify-between gap-3 text-xs py-2 border-b border-[var(--app-border,#f1f5f9)]">
            <div class="min-w-0 flex-1 overflow-hidden">
              <div class="flex items-center gap-1.5 flex-wrap">
                <span class="font-medium truncate max-w-[180px]" :class="{ 'privacy-blur': privacyMode }">{{ lg.displayName || lg.username }}</span>
                <span class="px-1.5 py-0.2 rounded text-[10px] shrink-0" :class="lg.outcome === 'rejected' ? 'bg-rose-50 text-rose-600' : lg.outcome === 'progressed' ? 'bg-emerald-50 text-emerald-700' : 'bg-blue-50 text-blue-700'">
                  {{ outcomeLabel(lg.outcome) }}
                </span>
              </div>
              <div class="text-[var(--app-text-muted,#666)] truncate mt-0.5" :title="lg.contentSnapshot || lg.rejectReason || lg.actionType">
                {{ lg.contentSnapshot || lg.rejectReason || lg.actionType }}
              </div>
            </div>
            <div v-if="lg.outcome === 'sent'" class="flex items-center gap-1.5 shrink-0">
              <button type="button" class="px-2 py-0.5 rounded border border-blue-200 bg-white text-blue-600 text-[10.5px] hover:bg-blue-50 whitespace-nowrap" @click="quickLogOutcome(lg, 'replied')">标为已回</button>
              <button type="button" class="px-2 py-0.5 rounded border border-emerald-200 bg-white text-emerald-700 text-[10.5px] hover:bg-emerald-50 whitespace-nowrap" @click="quickLogOutcome(lg, 'progressed')">标为推进</button>
            </div>
          </div>
        </section>
      </div>
    </div>

        <!-- 3.5 知识库与红线 -->
        <div v-else-if="rulesSubView === 'knowledge'" class="flex-1 min-h-0 flex overflow-hidden">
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
      </div>
    </div>

    <!-- 主工作区：左（筛人列表）｜中（统一客户档案/画像/破冰）｜右（完整微信对话界面）三栏可拖拽记忆 -->
    <div v-else ref="splitRootRef" class="flex-1 min-h-0 flex overflow-hidden">
      <!-- 左栏：找谁聊 -->
      <aside
        class="shrink-0 border-r border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex flex-col min-h-0"
        :style="{ width: `${leftWidth}px` }"
      >
        <!-- 1. 今日作战台（NBA 机会窗口推荐卡 + 防漏与承诺队列） -->
        <template v-if="activeTab === 'nba'">
          <div class="p-2 border-b border-[var(--app-border,#e5e7eb)] flex items-center gap-1 bg-[var(--app-surface-subtle,#f8fafc)]">
            <button
              type="button"
              class="flex-1 py-1 rounded-md text-xs font-medium transition"
              :class="nbaMode === 'cards' ? 'bg-[var(--app-surface,#fff)] text-[#07c160] shadow-xs' : 'text-[var(--app-text-secondary,#666)]'"
              @click="nbaMode = 'cards'"
            >
              🎯 作战推荐 ({{ nbaCards.length }})
            </button>
            <button
              type="button"
              class="flex-1 py-1 rounded-md text-xs font-medium transition"
              :class="nbaMode === 'queue' ? 'bg-[var(--app-surface,#fff)] text-[#07c160] shadow-xs' : 'text-[var(--app-text-secondary,#666)]'"
              @click="nbaMode = 'queue'"
            >
              📋 防漏承诺 ({{ Number(queueSummary.needReplyCount || 0) }})
            </button>
          </div>

          <!-- 模式 A：今日机会窗口推荐卡（NBA + 旅途 SOP 到期统一汇流） -->
          <template v-if="nbaMode === 'cards'">
            <div class="px-2 py-1.5 border-b border-[var(--app-border,#eee)] flex flex-wrap gap-1">
              <button
                v-for="pill in nbaFilterPills"
                :key="pill.id"
                type="button"
                class="px-2 py-0.5 rounded-full text-[10.5px] border transition"
                :class="nbaFilter === pill.id ? 'border-[#07c160] bg-[#07c160]/12 text-[#07c160] font-semibold' : 'border-[var(--app-border,#e5e7eb)] text-[var(--app-text-secondary,#666)]'"
                @click="nbaFilter = pill.id"
              >
                {{ pill.label }} {{ pill.count }}
              </button>
            </div>
            <div class="flex-1 overflow-y-auto p-2 flex flex-col gap-2">
              <div v-if="loadingNba" class="text-xs text-center text-[var(--app-text-muted,#888)] py-10">正在计算今日待办…</div>
              <div v-else-if="!filteredNbaCards.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-10 px-3">
                该分类下暂无待办！可切到「客户旅途 & 日历」拖拽推进客户，或到「规则与素材」配置旅途 SOP。
              </div>
              <div
                v-for="card in filteredNbaCards"
                :key="card.username"
                class="p-2.5 rounded-xl border cursor-pointer transition-colors flex flex-col gap-1.5"
                :class="activeCustomer?.username === card.username ? 'border-[#07c160] bg-[#07c160]/8' : (card.handoffPack ? 'border-rose-300 bg-rose-50/40 hover:border-rose-400' : 'border-[var(--app-border,#eee)] hover:border-gray-300')"
                @click="selectCustomer(card)"
              >
                <div class="flex items-center gap-2">
                  <div class="w-8 h-8 rounded-full overflow-hidden bg-gray-200 shrink-0 flex items-center justify-center text-xs font-semibold" :class="{ 'privacy-blur': privacyMode }">
                    <img v-if="card.avatar" :src="card.avatar" alt="" class="w-full h-full object-cover" />
                    <span v-else>{{ (card.displayName || card.username || '?').slice(0, 1) }}</span>
                  </div>
                  <div class="min-w-0 flex-1">
                    <div class="flex items-center justify-between gap-1">
                      <span class="text-xs font-semibold truncate" :class="{ 'privacy-blur': privacyMode }">{{ card.displayName }}</span>
                      <span
                        class="px-1.5 py-0.5 rounded text-[10px] font-medium shrink-0"
                        :class="card.handoffPack ? 'bg-rose-600 text-white' : (card.priority === 'high' ? 'bg-rose-100 text-rose-700' : 'bg-amber-100 text-amber-800')"
                      >
                        {{ card.priorityTag || `得分 ${card.score}` }}
                      </span>
                    </div>
                    <div class="text-[11px] text-[var(--app-text-secondary,#444)] leading-4 mt-0.5">{{ card.whyNow }}</div>
                  </div>
                </div>

                <div v-if="card.evidenceRef?.quote" class="text-[10.5px] px-2 py-1 rounded bg-[var(--app-surface-subtle,#f8fafc)] text-[var(--app-text-muted,#666)] truncate" :class="{ 'privacy-blur': privacyMode }">
                  原话：{{ card.evidenceRef.quote }}
                </div>

                <div v-if="card.forbiddenHints?.length" class="text-[10px] text-rose-600 truncate">
                  🚫 禁忌：{{ card.forbiddenHints.join('；') }}
                </div>

                <div class="flex items-center justify-between gap-1 pt-0.5 flex-wrap" @click.stop>
                  <div class="flex items-center gap-1">
                    <button type="button" class="px-1.5 py-0.5 rounded bg-[#07c160] text-white text-[10px]" @click="markNbaSent(card)">标已发</button>
                    <button type="button" class="px-1.5 py-0.5 rounded border border-[#07c160]/40 text-[#07c160] bg-[#07c160]/8 text-[10px] font-medium" title="调用自动化中心真实发送到电脑端微信（OCR核对+本地库回读）" @click="openNbaDirectSend(card)">真发</button>
                    <button type="button" class="px-1.5 py-0.5 rounded border border-[var(--app-border,#e5e7eb)] text-[10px]" @click="snoozeCard(card, 7)">稍后7天</button>
                    <button type="button" class="px-1.5 py-0.5 rounded border border-[var(--app-border,#e5e7eb)] text-[10px] text-[var(--app-text-muted,#666)] hover:text-rose-600" @click="quickMoveToPool(card, 'dnd')">归勿扰</button>
                  </div>
                  <button type="button" class="px-1.5 py-0.5 rounded text-[10px] text-rose-500 hover:bg-rose-50" @click="openRejectPopover(card)">驳回</button>
                </div>

                <!-- 驳回原因快捷选择条 -->
                <div v-if="rejectingUsername === card.username" class="mt-1 p-2 rounded-lg bg-rose-50 border border-rose-200 flex flex-col gap-1" @click.stop>
                  <div class="text-[10px] font-medium text-rose-700">选择驳回原因（计入周复盘调优）：</div>
                  <div class="flex flex-wrap gap-1">
                    <button
                      v-for="r in rejectReasons"
                      :key="r.id"
                      type="button"
                      class="px-1.5 py-0.5 rounded bg-white border border-rose-200 text-[10px] text-rose-700 hover:bg-rose-100"
                      @click="submitRejectNba(card, r.id)"
                    >
                      {{ r.label }}
                    </button>
                    <button type="button" class="px-1.5 py-0.5 rounded text-[10px] text-gray-500" @click="rejectingUsername = ''">取消</button>
                  </div>
                </div>
              </div>
            </div>
          </template>

          <!-- 模式 B：防漏与承诺 4 宫格队列 -->
          <template v-else>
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
        </template>

        <!-- 2. 7大客户池列表（当切到 客户旅途&日历 → 7大池列表 时显示） -->
        <template v-else-if="activeTab === 'journey' && journeySubView === 'list'">
          <div class="p-2 border-b border-[var(--app-border,#e5e7eb)] flex items-center gap-1 bg-[var(--app-surface-subtle,#f8fafc)]">
            <button
              type="button"
              class="flex-1 py-1 rounded-md text-xs font-medium transition"
              :class="poolsSubMode === 'pools' ? 'bg-[var(--app-surface,#fff)] text-[#07c160] shadow-xs' : 'text-[var(--app-text-secondary,#666)]'"
              @click="poolsSubMode = 'pools'"
            >
              7大池 ({{ mergedCustomers.length }})
            </button>
            <button
              type="button"
              class="flex-1 py-1 rounded-md text-xs font-medium transition"
              :class="poolsSubMode === 'silent' ? 'bg-[var(--app-surface,#fff)] text-amber-600 shadow-xs' : 'text-[var(--app-text-secondary,#666)]'"
              @click="switchPoolsToSilent"
            >
              沉默雷达 ({{ silentItems.length }})
            </button>
          </div>

          <template v-if="poolsSubMode === 'silent'">
            <!-- 春阳同款「沉默激活」极简交互：先给你过目 + 总开关 + 阶梯卡片 -->
            <div class="p-2.5 border-b border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#f8fafc)] flex flex-col gap-2">
              <div class="flex items-center justify-between gap-2">
                <div class="min-w-0">
                  <div class="text-xs font-semibold">沉默激活 · 先给你过目</div>
                  <div class="text-[10.5px] text-[var(--app-text-muted,#777)] leading-4">
                    从最后一条消息算起；已成交/熟人/勿扰池不触发，命中后仅进作战台等你复制发送。
                  </div>
                </div>
                <div class="flex items-center gap-1.5 shrink-0">
                  <label class="inline-flex items-center gap-1 text-[11px] cursor-pointer select-none" title="沉默激活总开关">
                    <input v-model="silentConfig.masterEnabled" type="checkbox" class="accent-[#07c160]" @change="persistSilentConfig" />
                    <span>总开关</span>
                  </label>
                  <button type="button" class="px-2 py-0.5 rounded border border-[var(--app-border,#d1d5db)] bg-white text-[10.5px] hover:border-[#07c160]" @click="openAddSilentRuleModal">
                    + 自定义
                  </button>
                </div>
              </div>
            </div>

            <div class="flex-1 overflow-y-auto p-2 flex flex-col gap-1.5">
              <div v-if="loadingSilent" class="text-xs text-center text-[var(--app-text-muted,#888)] py-10">正在按阶梯扫描沉默客户…</div>
              <div
                v-for="rule in silentConfig.rules"
                :key="rule.id"
                class="rounded-xl border transition-colors bg-[var(--app-surface,#fff)]"
                :class="rule.enabled && silentConfig.masterEnabled ? 'border-gray-300' : 'border-[var(--app-border,#eee)] opacity-75'"
              >
                <div
                  class="px-3 py-2.5 flex items-center justify-between gap-2 cursor-pointer"
                  @click="toggleExpandSilentRule(rule.id)"
                >
                  <div class="min-w-0 flex-1">
                    <div class="flex items-center gap-1.5">
                      <span class="text-xs font-semibold">{{ rule.label }}</span>
                      <span
                        v-if="(silentTierHits[rule.id] || []).length > 0"
                        class="px-1.5 py-0.2 rounded-full text-[10px] font-medium bg-amber-100 text-amber-800"
                      >
                        命中 {{ (silentTierHits[rule.id] || []).length }} 人
                      </span>
                    </div>
                    <div class="text-[10.5px] text-[var(--app-text-muted,#888)] truncate mt-0.5">
                      <template v-if="rule.enabled && silentConfig.masterEnabled">
                        {{ rule.strategy || '开着 · 命中后进作战台待你过目' }}
                      </template>
                      <template v-else>关着</template>
                    </div>
                  </div>
                  <div class="flex items-center gap-2 shrink-0" @click.stop>
                    <button
                      type="button"
                      class="px-2 py-0.5 rounded border border-[var(--app-border,#e5e7eb)] text-[10.5px] hover:border-[#07c160]"
                      @click="openEditSilentRule(rule)"
                    >
                      编辑
                    </button>
                    <input
                      v-model="rule.enabled"
                      type="checkbox"
                      class="w-4 h-4 accent-[#07c160] cursor-pointer"
                      :title="rule.enabled ? '关闭此档位' : '开启此档位'"
                      @change="persistSilentConfig"
                    />
                  </div>
                </div>

                <!-- 展开查看该档位命中的客户 -->
                <div v-if="expandedSilentRuleId === rule.id" class="border-t border-[var(--app-border,#f1f5f9)] p-2 flex flex-col gap-1.5 bg-[var(--app-surface-subtle,#fafafa)] rounded-b-xl">
                  <div v-if="!(silentTierHits[rule.id] || []).length" class="text-[11px] text-center text-[var(--app-text-muted,#888)] py-3">
                    {{ rule.enabled && silentConfig.masterEnabled ? '当前档位暂无命中的沉默客户' : '开启此档位开关后自动扫描命中客户' }}
                  </div>
                  <div
                    v-for="item in (silentTierHits[rule.id] || [])"
                    :key="item.username"
                    class="p-2 rounded-lg border bg-[var(--app-surface,#fff)] cursor-pointer transition-colors"
                    :class="activeCustomer?.username === item.username ? 'border-[#07c160] bg-[#07c160]/8' : 'border-[var(--app-border,#eee)] hover:border-gray-300'"
                    @click="selectCustomer(item)"
                  >
                    <div class="flex items-center justify-between gap-1">
                      <span class="text-xs font-medium truncate" :class="{ 'privacy-blur': privacyMode }">{{ item.displayName }}</span>
                      <span class="text-[10px] text-amber-700 shrink-0">{{ formatSilentDuration(item.silentMinutes) }}</span>
                    </div>
                    <div class="text-[10.5px] text-[var(--app-text-muted,#777)] truncate mt-0.5" :class="{ 'privacy-blur': privacyMode }">{{ item.lastMsgText || '无文本预览' }}</div>
                    <div class="mt-1 flex items-center justify-end gap-1" @click.stop>
                      <button type="button" class="text-[10px] px-1.5 py-0.5 rounded border border-[var(--app-border,#e5e7eb)] text-[var(--app-text-muted,#666)] hover:text-rose-600" @click="quickMoveToPool(item, 'acquaintance')">
                        归熟人屏蔽
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </template>

          <template v-else>
          <div class="p-2.5 border-b border-[var(--app-border,#e5e7eb)] flex flex-col gap-2">
            <div class="flex items-center gap-1.5">
              <input v-model="poolSearch" type="search" placeholder="搜索姓名/标签/微信号…" class="flex-1 h-7 px-2 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] outline-none focus:border-[#07c160]" />
              <button type="button" class="h-7 px-2 rounded-md border border-[var(--app-border,#e5e7eb)] text-[11px] shrink-0" :class="batchRemoveMode ? 'border-rose-400 bg-rose-50 text-rose-600' : ''" @click="toggleBatchRemoveMode">
                {{ batchRemoveMode ? '完成' : '管理' }}
              </button>
              <button type="button" class="h-7 px-2 rounded-md bg-[#07c160] text-white text-[11px] shrink-0" @click="openAddContactModal">+ 建档</button>
            </div>
            <div v-if="batchRemoveMode" class="flex items-center justify-between gap-2 px-2 py-1 rounded-md bg-rose-50 border border-rose-200 text-[11px]">
              <span class="text-rose-700">已选 {{ batchRemoveUsernames.length }} 人</span>
              <button type="button" class="px-2 py-0.5 rounded bg-rose-600 text-white text-[10.5px] disabled:opacity-40" :disabled="!batchRemoveUsernames.length" @click="confirmBatchRemove">
                批量移出私域
              </button>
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
            <div
              v-for="c in filteredPoolCustomers"
              :key="c.username"
              class="group w-full p-2 rounded-xl border text-left transition-colors cursor-pointer"
              :class="activeCustomer?.username === c.username ? 'border-[#07c160] bg-[#07c160]/8' : 'border-transparent hover:bg-[var(--app-hover,rgba(128,128,128,0.06))]'"
              @click="batchRemoveMode ? toggleBatchRemoveUser(c.username) : selectCustomer(c)"
            >
              <div class="flex items-center gap-2">
                <input
                  v-if="batchRemoveMode"
                  type="checkbox"
                  :checked="batchRemoveUsernames.includes(c.username)"
                  class="shrink-0 accent-rose-600"
                  @click.stop="toggleBatchRemoveUser(c.username)"
                />
                <div class="w-8 h-8 rounded-full overflow-hidden bg-gray-200 shrink-0 flex items-center justify-center text-xs font-semibold" :class="{ 'privacy-blur': privacyMode }">
                  <img v-if="c.avatar" :src="c.avatar" alt="" class="w-full h-full object-cover" />
                  <span v-else>{{ (c.displayName || c.username || '?').slice(0, 1) }}</span>
                </div>
                <div class="min-w-0 flex-1">
                  <div class="flex items-center justify-between gap-1">
                    <span class="text-xs font-medium truncate" :class="{ 'privacy-blur': privacyMode }">{{ c.displayName }}</span>
                    <div class="flex items-center gap-1 shrink-0">
                      <span class="text-[10px] px-1.5 py-0.2 rounded font-medium" :class="poolBadgeClass(c.pool)">{{ poolLabel(c.pool) }}</span>
                      <button
                        v-if="!batchRemoveMode"
                        type="button"
                        class="hidden group-hover:inline-flex px-1 py-0.2 rounded text-[10px] text-rose-500 hover:bg-rose-50"
                        title="移出私域（不删原聊天记录）"
                        @click.stop="removeCustomerFromCrm(c)"
                      >
                        移出
                      </button>
                    </div>
                  </div>
                  <div class="flex items-center gap-1 mt-0.5 flex-wrap">
                    <span class="text-[10px] text-[#07c160]">{{ stageLabel(c.journeyStage) }}</span>
                    <span v-for="t in (c.tags || []).slice(0, 2)" :key="t" class="text-[10px] px-1 rounded bg-blue-50 text-blue-600">#{{ t }}</span>
                  </div>
                </div>
              </div>
            </div>
          </div>
          </template>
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
                <button type="button" class="px-2 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] text-xs text-[var(--app-text-secondary,#555)] hover:border-[#07c160]" title="查看并自定义 AI 自动分层打标的底层提示词" @click="openClassifyPromptModal">
                  ⚙️ 分层提示词
                </button>
                <button type="button" class="px-2.5 py-1 rounded-md bg-[#07c160] text-white text-xs font-medium disabled:opacity-50" :disabled="analyzingPersona" @click="runPersonaAnalyze">
                  {{ analyzingPersona ? '生成画像中…' : (activePersona?.card?.summary ? '刷新画像' : 'AI 生成画像') }}
                </button>
                <button type="button" class="px-2 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] text-xs" @click="jumpFullChat(activeCustomer.username)">
                  全屏聊天
                </button>
                <button type="button" class="px-2 py-1 rounded-md border border-rose-200 text-rose-600 text-xs hover:bg-rose-50" title="将此联系人移出私域客户池（不删除原始微信聊天记录）" @click="removeCustomerFromCrm(activeCustomer)">
                  移出私域
                </button>
              </div>
            </div>

            <!-- 7大池子 + 旅途 + 关键日子 + 标签 -->
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
              <div class="relative">
                <label class="block text-[10px] text-[var(--app-text-muted,#888)] mb-0.5">所属客户池（7大池）</label>
                <button
                  type="button"
                  class="w-full h-7 px-2 rounded border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] flex items-center justify-between gap-1 text-left hover:border-[#07c160]"
                  @click="poolDropdownOpen = !poolDropdownOpen"
                >
                  <span class="truncate flex items-center gap-1.5 min-w-0">
                    <span class="px-1.5 py-0.2 rounded text-[10.5px] font-semibold shrink-0" :class="poolBadgeClass(crmForm.pool)">{{ poolLabel(crmForm.pool) }}</span>
                    <span class="text-[11px] text-[var(--app-text-muted,#999)] opacity-75 truncate">({{ poolDesc(crmForm.pool) }})</span>
                  </span>
                  <span class="text-[10px] text-[var(--app-text-muted,#888)] shrink-0">▾</span>
                </button>
                <div
                  v-if="poolDropdownOpen"
                  class="absolute left-0 right-0 top-full mt-1 z-30 rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] shadow-lg py-1 max-h-64 overflow-y-auto"
                >
                  <button
                    v-for="p in customerPools"
                    :key="p.id"
                    type="button"
                    class="w-full px-2.5 py-1.5 text-left flex items-baseline gap-1.5 hover:bg-[var(--app-hover,rgba(128,128,128,0.08))]"
                    :class="crmForm.pool === p.id ? 'bg-[#07c160]/10' : ''"
                    @click="selectPoolOption(p.id)"
                  >
                    <span class="px-1.5 py-0.2 rounded text-[11px] font-semibold shrink-0" :class="poolBadgeClass(p.id)">{{ p.label }}</span>
                    <span class="text-[11px] text-[var(--app-text-muted,#9ca3af)] opacity-70 truncate">({{ p.desc }})</span>
                  </button>
                </div>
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

            <!-- Phase 2：本地互斥意向分层 + 人工锁定保护 + AI 自动打标 -->
            <div class="pt-2 border-t border-[var(--app-border,#f1f5f9)] flex items-center gap-2 flex-wrap text-[11px]">
              <span class="text-[10px] text-[var(--app-text-muted,#888)]">本地意向分层</span>
              <select v-model="crmForm.intentTier" class="h-7 px-1.5 rounded border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" @change="saveCrmForm">
                <option value="">未分层</option>
                <option v-for="t in intentTiers" :key="t.id" :value="t.id">{{ t.label }}</option>
              </select>
              <label class="inline-flex items-center gap-1 cursor-pointer select-none" title="人工锁定后 AI 只能给建议，不能覆盖分层">
                <input type="checkbox" :checked="intentLocked" class="accent-[#07c160]" @change="toggleTagLock('intent_tier')" />
                <span>锁定分层</span>
              </label>
              <label class="inline-flex items-center gap-1 cursor-pointer select-none" title="人工锁定后 AI 不会修改此客户标签">
                <input type="checkbox" :checked="tagsLocked" class="accent-[#07c160]" @change="toggleTagLock('tags')" />
                <span>锁定标签</span>
              </label>
              <button type="button" class="px-2 py-0.5 rounded border border-indigo-300 text-indigo-700 bg-indigo-50 disabled:opacity-50" :disabled="taggingAi" @click="runAiAutoTag">
                {{ taggingAi ? '打标中…' : 'AI 自动分层打标' }}
              </button>
              <button
                type="button"
                class="px-2 py-0.5 rounded border border-[var(--app-border,#d1d5db)] text-[var(--app-text-secondary,#555)] hover:border-[#07c160] hover:text-[#07c160]"
                title="零 Hook 不改写微信原生备注；一键复制带分层前缀的备注文本，方便粘贴到微信"
                @click="copyTieredRemark"
              >
                复制分层备注
              </button>
              <span v-if="activeCrmContact?.aiTags?.length" class="text-[10px] text-indigo-700">AI标签：{{ activeCrmContact.aiTags.map((t) => '#' + t).join(' ') }}</span>
              <span v-if="tagAuditNote" class="text-[10px] text-[var(--app-text-muted,#777)]">{{ tagAuditNote }}</span>
            </div>

            <!-- 当前阶段旅途 SOP 进度条（把死下拉框盘活：一眼看到下一步发什么） -->
            <div v-if="activeCustomerSopSteps.length" class="pt-2 border-t border-[var(--app-border,#f1f5f9)] flex flex-col gap-1.5">
              <div class="flex items-center justify-between text-[11px]">
                <span class="font-semibold text-[var(--app-text-primary,#111)]">🛣️ 当前阶段「{{ stageLabel(crmForm.journeyStage) }}」跟进 SOP</span>
                <button type="button" class="text-[10.5px] text-[#07c160] hover:underline" @click="activeTab = 'rules'; rulesSubView = 'sops'">编辑模板</button>
              </div>
              <div class="flex flex-col gap-1">
                <div
                  v-for="st in activeCustomerSopSteps"
                  :key="st.id"
                  class="px-2.5 py-1.5 rounded-lg border text-xs flex items-center justify-between gap-2"
                  :class="st.done ? 'border-emerald-200 bg-emerald-50/40 opacity-70' : 'border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]'"
                >
                  <div class="min-w-0 flex-1">
                    <div class="flex items-center gap-1.5">
                      <span>{{ st.done ? '✅' : '⏰' }}</span>
                      <span class="font-medium truncate" :class="{ 'line-through': st.done }">{{ st.title }}</span>
                      <span class="text-[10px] text-[var(--app-text-muted,#888)] shrink-0">D+{{ st.dayOffset }}</span>
                    </div>
                    <div v-if="st.content && !st.done" class="text-[10.5px] text-[var(--app-text-muted,#666)] truncate mt-0.5">{{ st.content }}</div>
                  </div>
                  <div v-if="!st.done" class="flex items-center gap-1 shrink-0">
                    <button v-if="st.content" type="button" class="px-1.5 py-0.5 rounded border border-[var(--app-border,#e5e7eb)] bg-white text-[10px]" @click="copyText(st.content, `sop-${st.id}`)">
                      {{ copiedKey === `sop-${st.id}` ? '已复制 ✓' : '复制' }}
                    </button>
                    <button type="button" class="px-1.5 py-0.5 rounded bg-[#07c160] text-white text-[10px]" @click="completeActiveSopStep(st)">标完成</button>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <!-- 五类结构化记忆库（默认折叠降噪，有待确认时自动提示） -->
          <details class="rounded-xl border border-indigo-200 bg-indigo-50/35 p-3.5 group" :open="pendingMemories.length > 0">
            <summary class="list-none cursor-pointer flex items-center justify-between gap-2 select-none">
              <div class="flex items-center gap-2 flex-wrap">
                <span class="text-xs font-semibold text-indigo-950">🧠 五类客户记忆库</span>
                <span v-if="pendingMemories.length" class="px-1.5 py-0.2 rounded-full text-[10px] bg-amber-100 text-amber-800 font-medium">待确认 {{ pendingMemories.length }}</span>
                <span class="px-1.5 py-0.2 rounded-full text-[10px] bg-indigo-100 text-indigo-700">已入档 {{ confirmedMemories.length }}</span>
              </div>
              <span class="text-[11px] text-indigo-700 group-open:hidden">展开查看 ▾</span>
              <span class="text-[11px] text-indigo-700 hidden group-open:inline">收起 ▴</span>
            </summary>
            <div class="flex flex-col gap-2.5 mt-3">
            <div class="flex items-center justify-between gap-2 flex-wrap">
              <div>
                <p class="text-[10.5px] text-indigo-900/75">
                  全量扫描历史（突破 300 条上限），先进入「待确认」；<strong>只有人工点「确认入档」的记忆</strong>才会注入破冰和帮我回。
                </p>
              </div>
              <button
                type="button"
                class="px-2.5 py-1 rounded-md bg-indigo-600 text-white text-xs font-medium shrink-0 disabled:opacity-50"
                :disabled="extractingMemories"
                @click="runExtractMemories"
              >
                {{ extractingMemories ? '全量扫描中…' : '全量抽取五类记忆' }}
              </button>
            </div>

            <div class="flex items-center justify-between gap-2 flex-wrap">
              <div class="flex items-center gap-1 text-[11px]">
                <button
                  type="button"
                  class="px-2 py-0.5 rounded border"
                  :class="memoryFilterTab === 'pending_confirm' ? 'border-amber-500 bg-amber-50 text-amber-800 font-medium' : 'border-[var(--app-border,#e5e7eb)] bg-white'"
                  @click="memoryFilterTab = 'pending_confirm'"
                >
                  待确认 ({{ pendingMemories.length }})
                </button>
                <button
                  type="button"
                  class="px-2 py-0.5 rounded border"
                  :class="memoryFilterTab === 'confirmed' ? 'border-[#07c160] bg-[#07c160]/12 text-[#07c160] font-medium' : 'border-[var(--app-border,#e5e7eb)] bg-white'"
                  @click="memoryFilterTab = 'confirmed'"
                >
                  已确认入档 ({{ confirmedMemories.length }})
                </button>
              </div>
            </div>

            <!-- 手动快录一条已确认记忆 -->
            <form class="flex items-center gap-1.5 text-xs flex-wrap" @submit.prevent="submitManualMemory">
              <select v-model="manualMemoryForm.category" class="h-7 px-1.5 rounded border border-[var(--app-border,#e5e7eb)] bg-white">
                <option value="fact">硬事实</option>
                <option value="concern">顾虑痛点</option>
                <option value="promise">历史承诺</option>
                <option value="time_anchor">时间锚</option>
                <option value="taboo">否定偏好</option>
              </select>
              <input v-model="manualMemoryForm.content" type="text" placeholder="手动补充一条记忆（如：10月底交房 / 不喜欢长语音）" class="flex-1 min-w-[160px] h-7 px-2 rounded border border-[var(--app-border,#e5e7eb)] bg-white" />
              <input v-if="manualMemoryForm.category === 'time_anchor'" v-model="manualMemoryForm.targetDate" type="date" class="h-7 px-1.5 rounded border border-[var(--app-border,#e5e7eb)] bg-white" />
              <button type="submit" class="h-7 px-2.5 rounded bg-[#07c160] text-white text-[11px] disabled:opacity-50" :disabled="!manualMemoryForm.content.trim()">录入</button>
            </form>

            <div v-if="!visibleMemories.length" class="text-[11px] text-center text-[var(--app-text-muted,#888)] py-4 bg-white/80 rounded-lg border border-dashed border-indigo-200">
              {{ memoryFilterTab === 'pending_confirm' ? '暂无待确认候选记忆，点右上「全量抽取五类记忆」开始挖掘' : '暂无已确认入档记忆，确认后将自动用于破冰算日子与帮我回' }}
            </div>
            <div v-else class="flex flex-col gap-1.5">
              <div v-for="m in visibleMemories" :key="m.id" class="p-2 rounded-lg bg-white border border-[var(--app-border,#e5e7eb)] flex items-start justify-between gap-2 text-xs">
                <div class="min-w-0 flex-1">
                  <div class="flex items-center gap-1.5 flex-wrap">
                    <span class="px-1.5 py-0.2 rounded text-[10px] font-medium" :class="memoryCatBadge(m.category)">{{ memoryCatLabel(m.category) }}</span>
                    <span class="font-medium" :class="{ 'privacy-blur': privacyMode }">{{ m.content }}</span>
                    <span v-if="m.calcNote" class="px-1.5 py-0.2 rounded text-[10px] bg-blue-100 text-blue-700 font-medium">⏱️ {{ m.calcNote }}</span>
                  </div>
                  <div v-if="m.quote" class="text-[10.5px] text-[var(--app-text-muted,#777)] italic mt-0.5" :class="{ 'privacy-blur': privacyMode }">原话：“{{ m.quote }}”</div>
                </div>
                <div class="flex items-center gap-1 shrink-0">
                  <button v-if="m.status === 'pending_confirm'" type="button" class="px-2 py-0.5 rounded bg-[#07c160] text-white text-[10px]" @click="setMemoryStatus(m.id, 'confirmed')">确认入档</button>
                  <button v-if="m.status === 'pending_confirm'" type="button" class="px-1.5 py-0.5 rounded border border-rose-200 text-rose-600 text-[10px]" @click="setMemoryStatus(m.id, 'rejected')">驳回</button>
                  <button type="button" class="px-1 py-0.5 text-[10px] text-gray-400 hover:text-rose-500" @click="removeMemory(m.id)">删</button>
                </div>
              </div>
            </div>
            </div>
          </details>

          <!-- 「四零件记忆破冰」生成器（事实+算账+轻价值+退让，带代码级禁句拦截） -->
          <section class="rounded-xl border border-amber-200 bg-amber-50/40 p-3.5 flex flex-col gap-2.5">
            <div class="flex items-center justify-between gap-2">
              <div>
                <h3 class="text-xs font-semibold text-amber-900">✨ 四零件记忆破冰（硬拦截「在吗/忙吗/有优惠」）</h3>
                <p class="text-[11px] text-amber-800/80">强制包含「①具体事实 + ②算账倒推 + ③轻价值资料 + ④明确退让」，仅引用已确认记忆。</p>
              </div>
              <button type="button" class="px-3 py-1 rounded-md bg-amber-500 text-white text-xs font-medium shrink-0 disabled:opacity-50" :disabled="generatingIcebreaker" @click="runIcebreaker">
                {{ generatingIcebreaker ? '生成四零件中…' : '生成四零件破冰' }}
              </button>
            </div>
            <div v-if="icebreakerResult" class="flex flex-col gap-2">
              <div v-if="icebreakerResult.interceptedPhrases?.length" class="text-[11px] px-2.5 py-1.5 rounded bg-rose-50 border border-rose-200 text-rose-700">
                🛡️ 已代码级拦截并剔除禁句：{{ icebreakerResult.interceptedPhrases.join('、') }}
              </div>
              <div v-if="icebreakerResult.memoryHook" class="text-[11px] px-2.5 py-1.5 rounded bg-white border border-amber-200 text-amber-900">
                <span class="font-semibold">翻出的历史记忆点（已引用 {{ icebreakerResult.usedConfirmedMemoriesCount || 0 }} 条已确认记忆）：</span>{{ icebreakerResult.memoryHook }}
              </div>
              <div v-for="(opt, oIdx) in (icebreakerResult.options || [])" :key="oIdx" class="rounded-lg bg-white border border-[var(--app-border,#e5e7eb)] p-2.5 flex flex-col gap-1.5">
                <div class="flex items-center justify-between gap-2">
                  <span class="text-xs font-semibold">{{ opt.title }}</span>
                  <div class="flex items-center gap-1.5">
                    <button type="button" class="px-2 py-0.5 rounded border border-[var(--app-border,#e5e7eb)] text-[10px] hover:border-[#07c160]" @click="logIcebreakerSent(opt)">
                      标记已发送
                    </button>
                    <button type="button" class="px-2 py-0.5 rounded bg-[#07c160] text-white text-[10px]" @click="copyText(opt.text, `ice-${oIdx}`)">
                      {{ copiedKey === `ice-${oIdx}` ? '已复制 ✓' : '复制全部' }}
                    </button>
                  </div>
                </div>
                <div v-if="opt.parts && (opt.parts.fact || opt.parts.calc || opt.parts.value || opt.parts.retreat)" class="grid grid-cols-1 sm:grid-cols-2 gap-1 text-[10.5px] bg-amber-50/50 p-2 rounded border border-amber-100">
                  <div v-if="opt.parts.fact"><span class="font-semibold text-amber-900">① 事实：</span>{{ opt.parts.fact }}</div>
                  <div v-if="opt.parts.calc"><span class="font-semibold text-amber-900">② 算账：</span>{{ opt.parts.calc }}</div>
                  <div v-if="opt.parts.value"><span class="font-semibold text-amber-900">③ 轻价值：</span>{{ opt.parts.value }}</div>
                  <div v-if="opt.parts.retreat"><span class="font-semibold text-amber-900">④ 退让：</span>{{ opt.parts.retreat }}</div>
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

          <!-- 零 Token 互动统计 + 补充备注 + AI 人物画像（可折叠降噪） -->
          <details class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-3.5 group">
            <summary class="list-none cursor-pointer flex items-center justify-between gap-2 select-none">
              <div class="flex items-center gap-2 text-xs">
                <span class="font-semibold">👤 互动统计与 AI 人物画像</span>
                <span class="text-[11px] text-[var(--app-text-muted,#888)]">{{ activePersona?.stats?.totalMessages || 0 }} 条消息 · {{ activePersona?.stats?.activeDays || 0 }} 天活跃</span>
              </div>
              <span class="text-[11px] text-[var(--app-text-muted,#888)] group-open:hidden">展开详情 ▾</span>
              <span class="text-[11px] text-[var(--app-text-muted,#888)] hidden group-open:inline">收起 ▴</span>
            </summary>
            <div class="flex flex-col gap-3 mt-3">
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
            </div>
          </details>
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

    <!-- 弹窗：从微信联系人新建私域档案（加高显示更多联系人） -->
    <div v-if="addContactModalOpen" class="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" @mousedown.self="addContactModalOpen = false">
      <div class="w-full max-w-lg max-h-[84vh] rounded-xl bg-[var(--app-surface,#fff)] border border-[var(--app-border,#e5e7eb)] shadow-xl p-4 flex flex-col gap-3">
        <div class="flex items-center justify-between shrink-0">
          <h3 class="text-sm font-semibold">从微信联系人加入私域客户池</h3>
          <button type="button" class="text-xs text-[var(--app-text-muted,#888)] hover:text-[var(--app-text-primary,#111)]" @click="addContactModalOpen = false">关闭</button>
        </div>
        <input v-model="contactModalKw" type="search" placeholder="搜索昵称 / 备注 / 微信号…" class="h-9 px-3 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] shrink-0" />
        <div class="flex-1 min-h-[420px] max-h-[64vh] overflow-y-auto flex flex-col gap-1 pr-1">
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

    <!-- 弹窗：查看与编辑 AI 自动分层打标底层提示词（宽度不变，加高自适应舒适比例） -->
    <div v-if="classifyPromptModalOpen" class="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" @mousedown.self="classifyPromptModalOpen = false">
      <div class="w-full max-w-2xl max-h-[86vh] rounded-xl bg-[var(--app-surface,#fff)] border border-[var(--app-border,#e5e7eb)] shadow-xl p-5 flex flex-col gap-3">
        <div class="flex items-center justify-between gap-2 shrink-0">
          <div>
            <h3 class="text-sm font-semibold">AI 自动分层打标 · 底层提示词</h3>
            <p class="text-[11px] text-[var(--app-text-muted,#888)] mt-0.5">可用占位符：<code>{today}</code>（今天日期）、<code>{display_name}</code>（客户名称）。你可以按自己行业修改判断标准与标签约束。</p>
          </div>
          <button type="button" class="text-xs text-[var(--app-text-muted,#888)] hover:text-[var(--app-text-primary,#111)]" @click="classifyPromptModalOpen = false">关闭</button>
        </div>
        <textarea
          v-model="classifyPromptDraft"
          class="w-full flex-1 h-[56vh] min-h-[380px] resize-y p-3.5 text-xs leading-6 rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] font-mono outline-none focus:border-[#07c160]"
        />
        <div class="flex items-center justify-between gap-2">
          <button type="button" class="px-2.5 py-1 rounded text-xs border border-[var(--app-border,#e5e7eb)] text-[var(--app-text-secondary,#555)] hover:border-amber-400" @click="resetClassifyPromptToDefault">
            恢复默认提示词
          </button>
          <div class="flex items-center gap-2">
            <button type="button" class="px-3 py-1 rounded text-xs border" @click="classifyPromptModalOpen = false">取消</button>
            <button type="button" class="px-3.5 py-1 rounded text-xs bg-[#07c160] text-white font-medium disabled:opacity-50" :disabled="savingGuardrails" @click="saveClassifyPromptNow">
              {{ savingGuardrails ? '保存中…' : '保存提示词' }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 弹窗：编辑或新增春阳阶梯沉默规则 -->
    <div v-if="silentRuleModalOpen" class="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" @mousedown.self="silentRuleModalOpen = false">
      <form class="w-full max-w-md rounded-xl bg-[var(--app-surface,#fff)] border border-[var(--app-border,#e5e7eb)] shadow-xl p-4 flex flex-col gap-3" @submit.prevent="saveSilentRuleModal">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-semibold">{{ editingSilentRuleIsNew ? '新增自定义沉默时间档' : `编辑「${silentRuleForm.label}」` }}</h3>
          <button type="button" class="text-xs text-[var(--app-text-muted,#888)]" @click="silentRuleModalOpen = false">关闭</button>
        </div>
        <div class="grid grid-cols-2 gap-2 text-xs">
          <div>
            <label class="block text-[11px] text-[var(--app-text-muted,#888)] mb-0.5">档位名称</label>
            <input v-model="silentRuleForm.label" type="text" required placeholder="如：沉默 2 小时" class="w-full h-8 px-2 rounded border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
          </div>
          <div>
            <label class="block text-[11px] text-[var(--app-text-muted,#888)] mb-0.5">沉默时长（分钟）</label>
            <input v-model.number="silentRuleForm.minutes" type="number" min="5" required class="w-full h-8 px-2 rounded border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
          </div>
        </div>
        <div class="text-xs">
          <label class="block text-[11px] text-[var(--app-text-muted,#888)] mb-0.5">触发策略说明（简短展示在卡片上）</label>
          <input v-model="silentRuleForm.strategy" type="text" placeholder="如：半天未回，补一份避坑清单或轻选项" class="w-full h-8 px-2 rounded border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
        </div>
        <div class="text-xs">
          <label class="block text-[11px] text-[var(--app-text-muted,#888)] mb-0.5">可选：自定义破冰参考话术</label>
          <textarea v-model="silentRuleForm.template" rows="3" placeholder="留空则由 AI 四零件破冰结合聊天历史自动生成" class="w-full p-2 rounded border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
        </div>
        <div class="flex items-center justify-between gap-2 pt-1">
          <button v-if="!editingSilentRuleIsNew" type="button" class="px-2.5 py-1 rounded text-xs text-rose-600 hover:bg-rose-50" @click="deleteSilentRuleInModal">删除档位</button>
          <span v-else />
          <div class="flex items-center gap-2">
            <button type="button" class="px-3 py-1 rounded text-xs border" @click="silentRuleModalOpen = false">取消</button>
            <button type="submit" class="px-3.5 py-1 rounded text-xs bg-[#07c160] text-white font-medium">保存规则</button>
          </div>
        </div>
      </form>
    </div>

    <!-- 弹窗：私域今日待办真实发送（统一走自动化中心网关） -->
    <div v-if="nbaDirectModalOpen" class="fixed inset-0 z-[60] bg-black/40 flex items-center justify-center p-4" @mousedown.self="nbaDirectModalOpen = false">
      <div class="w-full max-w-lg rounded-xl bg-[var(--app-surface,#fff)] border border-[var(--app-border,#e5e7eb)] shadow-xl p-4 flex flex-col gap-3 text-xs">
        <div class="flex items-center justify-between gap-2">
          <div>
            <h3 class="text-sm font-semibold">真实发送到电脑端微信</h3>
            <p class="text-[11px] text-[var(--app-text-muted,#888)] mt-0.5">目标：{{ nbaDirectCard?.displayName }}（顶栏 OCR 核对一致后才发送，结果未知不自动重发）</p>
          </div>
          <button type="button" class="text-[var(--app-text-muted,#888)] hover:text-[var(--app-text-primary,#111)]" @click="nbaDirectModalOpen = false">关闭</button>
        </div>
        <textarea
          v-model="nbaDirectText"
          rows="4"
          placeholder="可在此微调后确认真实发送（可留空，仅发送下方附件）…"
          class="w-full p-2.5 rounded-lg border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)] resize-y"
        />
        <AttachmentDropField
          v-model="nbaDirectFilesText"
          title="附件（图片 / 视频 / 文件，可选）"
          hint="支持点击「选择本地文件」多选、直接拖拽本地文件到此虚线区，或手动粘贴绝对路径（每行一个，带不带双引号均可）。"
          :rows="2"
          :disabled="nbaDirectSending"
        />
        <div v-if="nbaDirectResult" class="px-2.5 py-2 rounded-lg border" :class="nbaDirectResult.ok ? 'bg-emerald-50 border-emerald-200 text-emerald-800' : 'bg-amber-50 border-amber-200 text-amber-900'">
          {{ nbaDirectResult.message || nbaDirectResult.status }}
        </div>
        <div class="flex items-center justify-end gap-2">
          <button type="button" class="px-3 py-1 rounded border border-[var(--app-border,#e5e7eb)]" @click="nbaDirectModalOpen = false">取消</button>
          <button type="button" class="px-4 py-1 rounded bg-[#07c160] text-white font-medium disabled:opacity-50" :disabled="nbaDirectSending || (!nbaDirectText.trim() && !nbaDirectFiles.length)" @click="runNbaDirectSend">
            {{ nbaDirectSending ? '发送中…' : '确认真实发送' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onActivated, onBeforeUnmount, onMounted, ref, watch } from 'vue'
defineOptions({ name: 'CrmPage' })
import { storeToRefs } from 'pinia'
import AttachmentDropField from '~/components/automation/AttachmentDropField.vue'
import EmbeddedChatWorkspace from '~/components/chat/EmbeddedChatWorkspace.vue'
import JourneyKanbanBoard from '~/components/crm/JourneyKanbanBoard.vue'
import JourneySopEditor from '~/components/crm/JourneySopEditor.vue'
import OperationCalendarView from '~/components/crm/OperationCalendarView.vue'
import { useApi } from '~/composables/useApi'
import { useChatAccountsStore } from '~/stores/chatAccounts'
import { useCrmCacheStore } from '~/stores/crmCache'
import { inferAttachmentMessageType, parseAttachmentPaths } from '~/utils/attachmentFiles'
import { usePrivacyStore } from '~/stores/privacy'

useHead({ title: '私域营销中心 - 微信数据分析工具' })

const route = useRoute()
const api = useApi()
const chatAccounts = useChatAccountsStore()
const crmCache = useCrmCacheStore()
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

// 核心状态（3 主区：今日待办 / 客户旅途 & 日历 / 规则与素材）
const activeTab = ref('nba')
const nbaMode = ref('cards')
const journeySubView = ref('kanban')
const rulesSubView = ref('sops')
const poolsSubMode = ref('pools')
const followupSubTab = ref('need_reply')
const isFullWidthTab = computed(() => activeTab.value === 'rules' || (activeTab.value === 'journey' && journeySubView.value !== 'list'))
const globalNotice = ref('')
const globalError = ref('')
const copiedKey = ref('')

const rulesSubMenus = [
  { id: 'sops', label: '🛣️ 旅途 SOP 模板' },
  { id: 'silent', label: '🧊 沉默激活阶梯' },
  { id: 'assets', label: '📚 话术素材库' },
  { id: 'knowledge', label: '🛡️ 知识库 & 红线' },
  { id: 'review', label: '📊 周复盘' },
]

// 旅途 SOP 模板 & 已完成步骤 & 运营日历
const journeySops = ref({})
const completedJourneySteps = ref([])
const savingSops = ref(false)
const nowDate = new Date()
const calendarYear = ref(nowDate.getFullYear())
const calendarMonth = ref(nowDate.getMonth() + 1)
const calendarSpanMonths = ref(1)
const calendarEventsByDate = ref({})

const loadingQueue = ref(false)
const loadingNba = ref(false)
const loadingSilent = ref(false)
const loadingWorkspace = ref(false)
const loadingAny = computed(() => loadingQueue.value || loadingNba.value || loadingSilent.value || loadingWorkspace.value)

// 今日作战台 NBA（统一汇流：红线/未回复/旅途SOP/时间锚/承诺/沉默激活）
const nbaCards = ref([])
const nbaFilter = ref('all')
const nbaRedlineCount = computed(() => nbaCards.value.filter((c) => Boolean(c.handoffPack)).length)
const matchNbaFilter = (card, f) => {
  if (f === 'all') return true
  const cat = String(card?.category || '')
  if (f === 'urgent') return Boolean(card?.handoffPack) || cat === 'handoff' || cat === 'need_reply'
  if (f === 'journey') return cat === 'journey_sop' || cat === 'time_anchor' || cat === 'promise_due'
  if (f === 'silent') return cat === 'silent_window'
  return true
}
const nbaFilterPills = computed(() => [
  { id: 'all', label: '全部', count: nbaCards.value.length },
  { id: 'urgent', label: '🚨 必回&红线', count: nbaCards.value.filter((c) => matchNbaFilter(c, 'urgent')).length },
  { id: 'journey', label: '📅 旅途&日子', count: nbaCards.value.filter((c) => matchNbaFilter(c, 'journey')).length },
  { id: 'silent', label: '🧊 沉默激活', count: nbaCards.value.filter((c) => matchNbaFilter(c, 'silent')).length },
])
const filteredNbaCards = computed(() => nbaCards.value.filter((c) => matchNbaFilter(c, nbaFilter.value)))
const rejectReasons = ref([
  { id: 'wrong_person', label: '找错人/非客户' },
  { id: 'wrong_timing', label: '时机不对' },
  { id: 'too_pushy', label: '太硬广/推销感重' },
  { id: 'already_handled', label: '线下已沟通过' },
])
const rejectingUsername = ref('')
const nbaDirectModalOpen = ref(false)
const nbaDirectCard = ref(null)
const nbaDirectText = ref('')
const nbaDirectFilesText = ref('')
const nbaDirectFiles = computed(() => parseAttachmentPaths(nbaDirectFilesText.value))
const nbaDirectSending = ref(false)
const nbaDirectResult = ref(null)

const openNbaDirectSend = (card) => {
  nbaDirectCard.value = card
  nbaDirectText.value = String(card?.suggestedAction || card?.handoffPack?.suggestedHumanFirstLine || card?.whyNow || '').trim()
  nbaDirectFilesText.value = ''
  nbaDirectResult.value = null
  nbaDirectModalOpen.value = true
}

const runNbaDirectSend = async () => {
  const card = nbaDirectCard.value
  if (!card || nbaDirectSending.value) return
  const text = String(nbaDirectText.value || '').trim()
  const files = nbaDirectFiles.value
  if (!text && !files.length) return
  nbaDirectSending.value = true
  nbaDirectResult.value = null
  try {
    const messageType = files.length ? inferAttachmentMessageType(files, text) : 'text'
    const resp = await api.sendViaAutomation({
      account: selectedAccount.value,
      target_username: card.username,
      search_key: card.displayName || card.username,
      expect_title: card.displayName || card.username,
      text,
      files,
      message_type: messageType,
      manual: true,
      bypass_quiet: true,
    })
    nbaDirectResult.value = resp
    if (resp?.ok) {
      await markNbaSent(card)
      nbaDirectFilesText.value = ''
      nbaDirectModalOpen.value = false
      flashNotice(resp.message || `已真实发送给「${card.displayName}」并记录回填`)
    }
  } catch (e) {
    nbaDirectResult.value = { ok: false, message: e?.message || '真实发送失败' }
  } finally {
    nbaDirectSending.value = false
  }
}

const formatTieredRemark = (displayName, tierId, poolId) => {
  const rawName = String(displayName || '').trim()
  const cleanName = rawName.replace(/^(?:\[[^\]]+\]|【[^】]+】)\s*/, '').trim() || rawName
  const tierObj = (intentTiers.value || []).find((t) => t.id === tierId)
  const rawPrefix = tierObj?.label
    ? String(tierObj.label).replace(/\s+/g, '')
    : (poolId ? String(poolLabel(poolId) || '').replace(/\s+/g, '') : '')
  if (!rawPrefix) return cleanName
  return `[${rawPrefix}] ${cleanName}`.trim()
}

const copyTieredRemark = async () => {
  const c = activeCustomer.value
  if (!c) return
  const formatted = formatTieredRemark(c.displayName || c.username, crmForm.value.intentTier, crmForm.value.pool)
  if (!formatted) return
  try {
    if (navigator?.clipboard?.writeText) {
      await navigator.clipboard.writeText(formatted)
    } else {
      const ta = document.createElement('textarea')
      ta.value = formatted
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      document.body.removeChild(ta)
    }
    flashNotice(`已复制分层备注：${formatted}`)
  } catch (_) {
    flashNotice(`复制失败，请手动复制：${formatted}`)
  }
}

// 五类记忆库
const customerMemories = ref([])
const memoryFilterTab = ref('pending_confirm')
const extractingMemories = ref(false)
const manualMemoryForm = ref({ category: 'fact', content: '', targetDate: '' })
const pendingMemories = computed(() => customerMemories.value.filter((m) => m.status === 'pending_confirm'))
const confirmedMemories = computed(() => customerMemories.value.filter((m) => m.status === 'confirmed'))
const visibleMemories = computed(() => (memoryFilterTab.value === 'pending_confirm' ? pendingMemories.value : confirmedMemories.value))

// 内容资产库
const contentAssets = ref([])
const assetChannelFilter = ref('')
const assetForm = ref({ title: '', body: '', channel: '1v1', stage: '' })
const filteredAssets = computed(() => {
  if (!assetChannelFilter.value) return contentAssets.value
  return contentAssets.value.filter((a) => a.channel === assetChannelFilter.value)
})

// 周复盘
const weeklyReview = ref(null)
const reviewDays = ref(7)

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

// 沉默雷达 & 春阳阶梯沉默配置
const silentMinDays = ref(15)
const silentItems = ref([])
const silentConfig = ref({ masterEnabled: true, rules: [] })
const silentTierHits = ref({})
const expandedSilentRuleId = ref('')
const silentRuleModalOpen = ref(false)
const editingSilentRuleIsNew = ref(false)
const silentRuleForm = ref({ id: '', label: '', minutes: 120, enabled: true, strategy: '', template: '' })

// 客户池筛选 + 自定义下拉 + 批量移出 + 分层提示词弹窗
const poolSearch = ref('')
const selectedPoolFilter = ref('')
const selectedStageFilter = ref('')
const poolDropdownOpen = ref(false)
const batchRemoveMode = ref(false)
const batchRemoveUsernames = ref([])
const classifyPromptModalOpen = ref(false)
const classifyPromptDraft = ref('')

// 当前选中客户 + 画像 + 破冰
const activeCustomer = ref(null)
const activePersona = ref(null)
const personaNotesDraft = ref('')
const crmForm = ref({ pool: 'nurture', journeyStage: 'new_icebreak', intentTier: '', milestoneText: '', milestoneDate: '' })
const crmTagsInput = ref('')
const intentTiers = ref([])
const activeTagLocks = ref({ fields: {}, tags: [] })
const taggingAi = ref(false)
const tagAuditNote = ref('')
const intentLocked = computed(() => Boolean(activeTagLocks.value?.fields?.intent_tier))
const tagsLocked = computed(() => Boolean(activeTagLocks.value?.fields?.tags))
const activeCrmContact = computed(() => crmContacts.value.find((c) => c.username === activeCustomer.value?.username) || null)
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
  { id: 'nba', label: '今日待办', badge: nbaCards.value.length || Number(queueSummary.value.needReplyCount || 0) },
  { id: 'journey', label: '客户旅途 & 日历', badge: mergedCustomers.value.length, badgeClass: 'bg-emerald-100 text-emerald-700' },
  { id: 'rules', label: '规则与素材', badge: 0, badgeClass: 'bg-gray-200 text-gray-700' },
])

const activeCustomerSopSteps = computed(() => {
  if (!activeCustomer.value?.username) return []
  const stage = crmForm.value.journeyStage || 'new_icebreak'
  const steps = journeySops.value?.[stage] || []
  const doneSet = new Set(completedJourneySteps.value || [])
  return steps.map((st) => ({
    ...st,
    done: doneSet.has(`${activeCustomer.value.username}|${stage}|${st.id}`),
  }))
})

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
const poolDesc = (id) => customerPools.value.find((p) => p.id === id)?.desc || ''
const poolBadgeClass = (id) => ({
  activate: 'bg-amber-100 text-amber-800 border border-amber-200',
  nurture: 'bg-[#07c160]/12 text-[#07c160] border border-[#07c160]/25',
  repurchase: 'bg-emerald-100 text-emerald-800 border border-emerald-200',
  care: 'bg-sky-100 text-sky-700 border border-sky-200',
  long_term: 'bg-indigo-100 text-indigo-700 border border-indigo-200',
  dnd: 'bg-rose-50 text-rose-600 border border-rose-200',
  acquaintance: 'bg-gray-100 text-gray-500 border border-gray-200',
}[id] || 'bg-gray-100 text-gray-600')
const stageLabel = (id) => journeyStages.value.find((s) => s.id === id)?.label || '新加破冰'

const formatSilentDuration = (mins) => {
  const m = Number(mins || 0)
  if (m >= 1440) return `沉默 ${Math.floor(m / 1440)} 天`
  if (m >= 60) return `沉默 ${Math.floor(m / 60)} 小时`
  return `沉默 ${Math.max(1, m)} 分钟`
}

const selectPoolOption = (poolId) => {
  crmForm.value.pool = poolId
  poolDropdownOpen.value = false
  void saveCrmForm()
}

const toggleBatchRemoveMode = () => {
  batchRemoveMode.value = !batchRemoveMode.value
  if (!batchRemoveMode.value) batchRemoveUsernames.value = []
}

const toggleBatchRemoveUser = (username) => {
  const idx = batchRemoveUsernames.value.indexOf(username)
  if (idx >= 0) batchRemoveUsernames.value.splice(idx, 1)
  else batchRemoveUsernames.value.push(username)
}

const removeCustomerFromCrm = async (item) => {
  if (!selectedAccount.value || !item?.username) return
  if (process.client && typeof window !== 'undefined') {
    const ok = window.confirm(`确定将「${item.displayName || item.username}」移出私域客户池吗？（不会删除原始微信聊天记录）`)
    if (!ok) return
  }
  try {
    await api.deleteCrmContact(item.username, { account: selectedAccount.value, clearMemories: false })
    if (activeCustomer.value?.username === item.username) {
      activeCustomer.value = null
      activePersona.value = null
    }
    await Promise.all([loadWorkspace(), loadTodayNba()])
    flashNotice(`已将「${item.displayName || item.username}」移出私域客户池`)
  } catch (e) {
    globalError.value = e?.message || '移出私域失败'
  }
}

const confirmBatchRemove = async () => {
  if (!selectedAccount.value || !batchRemoveUsernames.value.length) return
  if (process.client && typeof window !== 'undefined') {
    const ok = window.confirm(`确定将选中的 ${batchRemoveUsernames.value.length} 位联系人移出私域客户池吗？（不会删除原始微信聊天记录）`)
    if (!ok) return
  }
  try {
    await api.batchDeleteCrmContacts({ account: selectedAccount.value, usernames: [...batchRemoveUsernames.value] })
    if (activeCustomer.value && batchRemoveUsernames.value.includes(activeCustomer.value.username)) {
      activeCustomer.value = null
      activePersona.value = null
    }
    batchRemoveUsernames.value = []
    batchRemoveMode.value = false
    await Promise.all([loadWorkspace(), loadTodayNba()])
    flashNotice('已完成批量移出私域')
  } catch (e) {
    globalError.value = e?.message || '批量移出失败'
  }
}

const openClassifyPromptModal = () => {
  classifyPromptDraft.value = guardrailsDraft.value.classifyPrompt || guardrailsDraft.value.defaultClassifyPrompt || ''
  classifyPromptModalOpen.value = true
}

const resetClassifyPromptToDefault = () => {
  classifyPromptDraft.value = guardrailsDraft.value.defaultClassifyPrompt || ''
}

const saveClassifyPromptNow = async () => {
  if (!selectedAccount.value) return
  savingGuardrails.value = true
  try {
    const resp = await api.saveCrmGuardrails({
      account: selectedAccount.value,
      price_floor_rule: guardrailsDraft.value.priceFloorRule || '',
      forbidden_promises: guardrailsDraft.value.forbiddenPromises || '',
      handoff_triggers: guardrailsDraft.value.handoffTriggers || [],
      classify_prompt: classifyPromptDraft.value.trim(),
    })
    if (resp?.guardrails) guardrailsDraft.value = { ...resp.guardrails }
    classifyPromptModalOpen.value = false
    flashNotice('AI 自动分层打标提示词已保存，下次分层自动生效')
  } catch (e) {
    globalError.value = e?.message || '保存提示词失败'
  } finally {
    savingGuardrails.value = false
  }
}

const toggleExpandSilentRule = (ruleId) => {
  expandedSilentRuleId.value = expandedSilentRuleId.value === ruleId ? '' : ruleId
}

const persistSilentConfig = async () => {
  if (!selectedAccount.value) return
  try {
    const resp = await api.saveCrmSilentRules({
      account: selectedAccount.value,
      master_enabled: Boolean(silentConfig.value.masterEnabled),
      rules: silentConfig.value.rules || [],
    })
    if (resp?.config) silentConfig.value = resp.config
    await loadSilentRadar()
    flashNotice('沉默激活规则已保存')
  } catch (e) {
    globalError.value = e?.message || '保存沉默规则失败'
  }
}

const openAddSilentRuleModal = () => {
  editingSilentRuleIsNew.value = true
  silentRuleForm.value = { id: '', label: '沉默 2 小时', minutes: 120, enabled: true, strategy: '2小时未回，给一个轻松选项', template: '' }
  silentRuleModalOpen.value = true
}

const openEditSilentRule = (rule) => {
  editingSilentRuleIsNew.value = false
  silentRuleForm.value = { ...rule }
  silentRuleModalOpen.value = true
}

const saveSilentRuleModal = async () => {
  const list = [...(silentConfig.value.rules || [])]
  if (editingSilentRuleIsNew.value) {
    list.push({
      id: `custom_${Date.now()}`,
      label: silentRuleForm.value.label.trim() || `沉默 ${silentRuleForm.value.minutes} 分钟`,
      minutes: Math.max(5, Number(silentRuleForm.value.minutes || 30)),
      enabled: true,
      strategy: silentRuleForm.value.strategy || '',
      template: silentRuleForm.value.template || '',
    })
  } else {
    const idx = list.findIndex((r) => r.id === silentRuleForm.value.id)
    if (idx >= 0) list[idx] = { ...silentRuleForm.value }
  }
  silentConfig.value.rules = list
  silentRuleModalOpen.value = false
  await persistSilentConfig()
}

const deleteSilentRuleInModal = async () => {
  silentConfig.value.rules = (silentConfig.value.rules || []).filter((r) => r.id !== silentRuleForm.value.id)
  silentRuleModalOpen.value = false
  await persistSilentConfig()
}

const memoryCatLabel = (cat) => ({
  fact: '硬事实',
  concern: '顾虑痛点',
  promise: '历史承诺',
  time_anchor: '时间锚',
  taboo: '否定偏好',
}[cat] || cat)

const memoryCatBadge = (cat) => ({
  fact: 'bg-emerald-100 text-emerald-800',
  concern: 'bg-amber-100 text-amber-800',
  promise: 'bg-indigo-100 text-indigo-800',
  time_anchor: 'bg-blue-100 text-blue-800',
  taboo: 'bg-rose-100 text-rose-700',
}[cat] || 'bg-gray-100 text-gray-700')

const rejectReasonLabel = (id) => rejectReasons.value.find((r) => r.id === id)?.label || id
const outcomeLabel = (o) => ({ sent: '已发送', replied: '客户已回', progressed: '阶段推进', rejected: '已驳回' }[o] || o)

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
    intentTiers.value = ws?.intentTiers || intentTiers.value
    if (Array.isArray(ws?.rejectReasons) && ws.rejectReasons.length) rejectReasons.value = ws.rejectReasons
    poolCounts.value = ws?.poolCounts || {}
    stageCounts.value = ws?.stageCounts || {}
    upcomingMilestones.value = ws?.upcomingMilestones || []
    crmContacts.value = ws?.contacts || []
    if (ws?.guardrails) guardrailsDraft.value = { ...ws.guardrails }
    if (ws?.journeySops) journeySops.value = ws.journeySops
    if (Array.isArray(ws?.completedJourneySteps)) completedJourneySteps.value = ws.completedJourneySteps
    personaSubjects.value = pRes?.subjects || []
    knowledgeBases.value = kbRes?.bases || []
    if (!activeKbId.value && knowledgeBases.value.length) {
      activeKbId.value = knowledgeBases.value[0].id
    }
    crmCache.patch(selectedAccount.value, {
      customerPools: customerPools.value,
      journeyStages: journeyStages.value,
      rejectReasons: rejectReasons.value,
      poolCounts: poolCounts.value,
      stageCounts: stageCounts.value,
      upcomingMilestones: upcomingMilestones.value,
      crmContacts: crmContacts.value,
      guardrailsDraft: { ...guardrailsDraft.value },
      journeySops: journeySops.value,
      completedJourneySteps: completedJourneySteps.value,
      personaSubjects: personaSubjects.value,
      knowledgeBases: knowledgeBases.value,
    })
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
    crmCache.patch(selectedAccount.value, {
      queueSummary: queueSummary.value,
      needReply: needReply.value,
      needNudge: needNudge.value,
      promises: promises.value,
    })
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
    if (resp?.silentConfig) silentConfig.value = resp.silentConfig
    silentTierHits.value = resp?.tierHits || {}
  } catch (e) {
    globalError.value = e?.message || '扫描沉默客户失败'
  } finally {
    loadingSilent.value = false
  }
}

const loadTodayNba = async () => {
  if (!selectedAccount.value) return
  if (!nbaCards.value.length) loadingNba.value = true
  try {
    const resp = await api.getCrmTodayNba(selectedAccount.value, 80)
    nbaCards.value = resp?.cards || []
    crmCache.patch(selectedAccount.value, { nbaCards: nbaCards.value })
  } catch (e) {
    globalError.value = e?.message || '加载今日作战台失败'
  } finally {
    loadingNba.value = false
  }
}

const loadContentAssets = async () => {
  if (!selectedAccount.value) return
  try {
    const resp = await api.listCrmContentAssets({ account: selectedAccount.value })
    contentAssets.value = resp?.assets || []
    crmCache.patch(selectedAccount.value, { contentAssets: contentAssets.value })
  } catch {}
}

const loadWeeklyReview = async () => {
  if (!selectedAccount.value) return
  try {
    weeklyReview.value = await api.getCrmWeeklyReview(selectedAccount.value, reviewDays.value)
    crmCache.patch(selectedAccount.value, { weeklyReview: weeklyReview.value })
  } catch {}
}

const hydrateFromCache = (acc) => {
  const cached = crmCache.get(acc)
  if (!cached) return false
  if (cached.customerPools) customerPools.value = cached.customerPools
  if (cached.journeyStages) journeyStages.value = cached.journeyStages
  if (cached.rejectReasons) rejectReasons.value = cached.rejectReasons
  if (cached.poolCounts) poolCounts.value = cached.poolCounts
  if (cached.stageCounts) stageCounts.value = cached.stageCounts
  if (cached.upcomingMilestones) upcomingMilestones.value = cached.upcomingMilestones
  if (cached.crmContacts) crmContacts.value = cached.crmContacts
  if (cached.guardrailsDraft) guardrailsDraft.value = { ...cached.guardrailsDraft }
  if (cached.journeySops) journeySops.value = cached.journeySops
  if (cached.completedJourneySteps) completedJourneySteps.value = cached.completedJourneySteps
  if (cached.personaSubjects) personaSubjects.value = cached.personaSubjects
  if (cached.knowledgeBases) knowledgeBases.value = cached.knowledgeBases
  if (cached.nbaCards) nbaCards.value = cached.nbaCards
  if (cached.queueSummary) queueSummary.value = cached.queueSummary
  if (cached.needReply) needReply.value = cached.needReply
  if (cached.needNudge) needNudge.value = cached.needNudge
  if (cached.promises) promises.value = cached.promises
  if (cached.contentAssets) contentAssets.value = cached.contentAssets
  if (cached.weeklyReview) weeklyReview.value = cached.weeklyReview
  return true
}

const loadCustomerMemories = async (username) => {
  if (!selectedAccount.value || !username) {
    customerMemories.value = []
    return
  }
  try {
    const resp = await api.listCrmMemories({ account: selectedAccount.value, username })
    customerMemories.value = resp?.memories || []
    if (pendingMemories.value.length > 0) memoryFilterTab.value = 'pending_confirm'
    else memoryFilterTab.value = 'confirmed'
  } catch {
    customerMemories.value = []
  }
}

const changeSilentDays = (d) => {
  silentMinDays.value = d
  void loadSilentRadar()
}

const switchPoolsToSilent = () => {
  poolsSubMode.value = 'silent'
  if (!silentItems.value.length) void loadSilentRadar()
}

const changeReviewDays = (d) => {
  reviewDays.value = d
  void loadWeeklyReview()
}

const loadCalendar = async (y = calendarYear.value, m = calendarMonth.value, spanMonths = calendarSpanMonths.value) => {
  if (!selectedAccount.value) return
  try {
    const resp = await api.getCrmCalendar(selectedAccount.value, y, m, spanMonths)
    calendarYear.value = Number(resp?.year || y)
    calendarMonth.value = Number(resp?.month || m)
    calendarSpanMonths.value = Number(resp?.spanMonths || spanMonths || 1)
    calendarEventsByDate.value = (() => {
      const base = { ...(resp?.eventsByDate || {}) }
      const pad = (x) => String(x).padStart(2, '0')
      for (const t of resp?.automationTasks || []) {
        const ts = Number(t.scheduledAt || 0)
        if (!Number.isFinite(ts) || ts <= 0) continue
        const d = new Date(ts * 1000)
        const ds = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
        if (!base[ds]) base[ds] = []
        base[ds] = [
          ...base[ds],
          {
            type: 'automation_task',
            badge: '自动排期',
            username: `auto:${t.id}`,
            displayName: t.title || '自动排期触达',
            title: `${t.title || '自动排期触达'}（${t.status || 'draft'}）`,
            content: '',
            automationTaskId: t.id,
          },
        ]
      }
      return base
    })()
  } catch (e) {
    globalError.value = e?.message || '加载运营日历失败'
  }
}

const switchToCalendarView = () => {
  journeySubView.value = 'calendar'
  let savedSpan = calendarSpanMonths.value
  if (process.client && typeof window !== 'undefined') {
    try {
      if (window.localStorage.getItem('wda_crm_cal_mode_v1') === '180d') savedSpan = 6
    } catch {}
  }
  calendarSpanMonths.value = savedSpan
  void loadCalendar(calendarYear.value, calendarMonth.value, savedSpan)
}

const onCalendarChangeMonth = ({ year, month, spanMonths }) => {
  calendarYear.value = year
  calendarMonth.value = month
  if (spanMonths) calendarSpanMonths.value = spanMonths
  void loadCalendar(year, month, calendarSpanMonths.value)
}

const switchRulesSubView = (id) => {
  rulesSubView.value = id
  if (id === 'silent' && !silentConfig.value.rules?.length) void loadSilentRadar()
  if (id === 'assets') void loadContentAssets()
  if (id === 'review') void loadWeeklyReview()
  if (id === 'knowledge' && activeKbId.value && kbSubView.value === 'base') void loadKbChunks(activeKbId.value)
}

const onKanbanMoveStage = async ({ customer, stage }) => {
  if (!selectedAccount.value || !customer?.username || !stage) return
  try {
    await api.upsertCrmContact(customer.username, {
      account: selectedAccount.value,
      display_name: customer.displayName,
      avatar: customer.avatar || '',
      journey_stage: stage,
    })
    if (activeCustomer.value?.username === customer.username) {
      crmForm.value.journeyStage = stage
    }
    await Promise.all([loadWorkspace(), loadTodayNba()])
    if (journeySubView.value === 'calendar') await loadCalendar()
    flashNotice(`已将「${customer.displayName}」移至「${stageLabel(stage)}」，已自动切换该阶段 SOP`)
  } catch (e) {
    globalError.value = e?.message || '切换阶段失败'
  }
}

const openCustomerFromJourneyView = async (c) => {
  activeTab.value = 'journey'
  journeySubView.value = 'list'
  poolsSubMode.value = 'pools'
  await selectCustomer(c)
}

const saveJourneySopsNow = async (sops) => {
  if (!selectedAccount.value || savingSops.value) return
  savingSops.value = true
  try {
    const resp = await api.saveCrmJourneySops({ account: selectedAccount.value, sops })
    if (resp?.sops) journeySops.value = resp.sops
    await Promise.all([loadWorkspace(), loadTodayNba()])
    if (journeySubView.value === 'calendar') await loadCalendar()
    flashNotice('旅途 SOP 模板已保存，所有对应阶段客户将自动按新节奏提醒')
  } catch (e) {
    globalError.value = e?.message || '保存旅途 SOP 失败'
  } finally {
    savingSops.value = false
  }
}

const completeActiveSopStep = async (st) => {
  if (!selectedAccount.value || !activeCustomer.value?.username || !st?.id) return
  try {
    await api.completeCrmJourneyStep({
      account: selectedAccount.value,
      username: activeCustomer.value.username,
      stage: crmForm.value.journeyStage || 'new_icebreak',
      step_id: st.id,
    })
    await api.recordCrmTouchLog({
      account: selectedAccount.value,
      username: activeCustomer.value.username,
      display_name: activeCustomer.value.displayName,
      channel: '1v1',
      action_type: 'journey_sop',
      content_snapshot: st.title || '',
      outcome: 'sent',
    })
    await Promise.all([loadWorkspace(), loadTodayNba(), loadWeeklyReview()])
    if (journeySubView.value === 'calendar') await loadCalendar()
    flashNotice(`已完成旅途步骤「${st.title}」`)
  } catch (e) {
    globalError.value = e?.message || '标记完成失败'
  }
}

const onCompleteCalendarStep = async (ev) => {
  if (!selectedAccount.value || !ev?.username || !ev?.stepId) return
  try {
    await api.completeCrmJourneyStep({
      account: selectedAccount.value,
      username: ev.username,
      stage: ev.stage || 'new_icebreak',
      step_id: ev.stepId,
    })
    await api.recordCrmTouchLog({
      account: selectedAccount.value,
      username: ev.username,
      display_name: ev.displayName || ev.username,
      channel: '1v1',
      action_type: 'journey_sop',
      content_snapshot: ev.title || '',
      outcome: 'sent',
    })
    await Promise.all([loadWorkspace(), loadTodayNba(), loadCalendar(), loadWeeklyReview()])
    flashNotice(`已完成「${ev.displayName}」的旅途任务「${ev.title}」`)
  } catch (e) {
    globalError.value = e?.message || '标记完成失败'
  }
}

const switchTab = (tabId) => {
  activeTab.value = tabId
  if (tabId === 'nba' && !nbaCards.value.length) void loadTodayNba()
  if (tabId === 'journey' && journeySubView.value === 'calendar') void loadCalendar()
  if (tabId === 'rules') switchRulesSubView(rulesSubView.value)
}

const refreshAll = async () => {
  globalError.value = ''
  await chatAccounts.ensureLoaded()
  await Promise.all([loadWorkspace(), loadTodayNba(), loadQueue(), loadContentAssets(), loadWeeklyReview()])
  if (activeTab.value === 'journey' && journeySubView.value === 'calendar') await loadCalendar()
  if ((activeTab.value === 'rules' && rulesSubView.value === 'silent') || (activeTab.value === 'journey' && journeySubView.value === 'list' && poolsSubMode.value === 'silent')) {
    await loadSilentRadar()
  }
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
  tagAuditNote.value = ''
  activeTagLocks.value = { fields: {}, tags: [] }
  void loadTagLocks(u)
  void loadCustomerMemories(u)
  const existingCrm = crmContacts.value.find((c) => c.username === u)
  crmForm.value = {
    pool: existingCrm?.pool || item?.pool || 'nurture',
    journeyStage: existingCrm?.journeyStage || item?.journeyStage || 'new_icebreak',
    intentTier: existingCrm?.intentTier || item?.intentTier || '',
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
      intent_tier: crmForm.value.intentTier,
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

const loadTagLocks = async (username) => {
  if (!username || !selectedAccount.value) return
  try {
    const resp = await api.getCrmTagLocks(username, selectedAccount.value)
    activeTagLocks.value = resp?.locks || { fields: {}, tags: [] }
  } catch {
    activeTagLocks.value = { fields: {}, tags: [] }
  }
}

const toggleTagLock = async (field) => {
  const u = activeCustomer.value?.username
  if (!u || !selectedAccount.value) return
  const currentlyLocked = field === 'tags' ? tagsLocked.value : intentLocked.value
  try {
    const resp = await api.setCrmTagLock(u, {
      account: selectedAccount.value,
      field,
      locked: !currentlyLocked,
    })
    activeTagLocks.value = resp?.locks || activeTagLocks.value
    flashNotice(!currentlyLocked ? `已锁定「${field === 'tags' ? '标签' : '分层'}」，AI 将不能自动覆盖` : '已解除锁定，允许 AI 自动更新')
  } catch (e) {
    globalError.value = e?.message || '切换锁定失败'
  }
}

const runAiAutoTag = async () => {
  if (!activeCustomer.value || taggingAi.value) return
  taggingAi.value = true
  tagAuditNote.value = ''
  globalError.value = ''
  try {
    const resp = await api.aiAutoTagCrmContact(activeCustomer.value.username, {
      account: selectedAccount.value,
      display_name: activeCustomer.value.displayName,
      avatar: activeCustomer.value.avatar,
    })
    const c = resp?.contact
    if (c) {
      crmForm.value = {
        ...crmForm.value,
        pool: c.pool || crmForm.value.pool,
        journeyStage: c.journeyStage || crmForm.value.journeyStage,
        intentTier: c.intentTier || '',
      }
      crmTagsInput.value = (c.tags || []).join(', ')
    }
    const skippedCount = (resp?.skipped || []).length
    const appliedCount = (resp?.changes || []).length
    tagAuditNote.value = `AI 判断：${resp?.reason || '完成'}（应用 ${appliedCount} 项${skippedCount ? `，锁定跳过 ${skippedCount} 项` : ''}）`
    await loadWorkspace()
    await loadTagLocks(activeCustomer.value.username)
    flashNotice(resp?.reason ? `AI 自动打标完成：${resp.reason}` : 'AI 自动分层打标已完成并写入审计日志')
  } catch (e) {
    globalError.value = e?.data?.detail || e?.message || 'AI 自动打标失败'
  } finally {
    taggingAi.value = false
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
    await Promise.all([loadWorkspace(), loadTodayNba(), loadSilentRadar()])
    flashNotice(`已将「${item.displayName}」移入${poolLabel(pool)}（已自动屏蔽营销推荐）`)
  } catch {}
}

// NBA 快捷动作：稍后 / 驳回 / 标记已发
const snoozeCard = async (card, days = 7) => {
  if (!selectedAccount.value) return
  try {
    await api.snoozeCrmContact(card.username, { account: selectedAccount.value, days, reason: `用户设置稍后${days}天提醒` })
    await loadTodayNba()
    flashNotice(`已将「${card.displayName}」静默 ${days} 天`)
  } catch (e) {
    globalError.value = e?.message || '设置冷却失败'
  }
}

const openRejectPopover = (card) => {
  rejectingUsername.value = rejectingUsername.value === card.username ? '' : card.username
}

const submitRejectNba = async (card, reasonId) => {
  if (!selectedAccount.value) return
  try {
    await api.recordCrmTouchLog({
      account: selectedAccount.value,
      username: card.username,
      display_name: card.displayName,
      channel: '1v1',
      action_type: 'nba_recommend',
      content_snapshot: card.whyNow || '',
      outcome: 'rejected',
      reject_reason: reasonId,
      redline_hit: Boolean(card.handoffPack),
    })
    await api.snoozeCrmContact(card.username, { account: selectedAccount.value, days: 3, reason: `驳回:${reasonId}` })
    rejectingUsername.value = ''
    await Promise.all([loadTodayNba(), loadWeeklyReview()])
    flashNotice(`已记录驳回原因「${rejectReasonLabel(reasonId)}」并计入周复盘`)
  } catch (e) {
    globalError.value = e?.message || '驳回失败'
  }
}

const markNbaSent = async (card) => {
  if (!selectedAccount.value) return
  try {
    if (card?.sopStep?.stepId) {
      await api.completeCrmJourneyStep({
        account: selectedAccount.value,
        username: card.username,
        stage: card.sopStep.stage || card.journeyStage || 'new_icebreak',
        step_id: card.sopStep.stepId,
      })
    }
    await api.recordCrmTouchLog({
      account: selectedAccount.value,
      username: card.username,
      display_name: card.displayName,
      channel: '1v1',
      action_type: card?.sopStep ? 'journey_sop' : 'nba_touch',
      content_snapshot: card.whyNow || '',
      outcome: 'sent',
      redline_hit: Boolean(card.handoffPack),
    })
    await Promise.all([loadWorkspace(), loadTodayNba(), loadWeeklyReview()])
    if (journeySubView.value === 'calendar') await loadCalendar()
    flashNotice(`已记录对「${card.displayName}」的人工发送，已更新旅途进度与周复盘`)
  } catch (e) {
    globalError.value = e?.message || '记录发送失败'
  }
}

// 五类记忆操作
const runExtractMemories = async () => {
  if (!activeCustomer.value || extractingMemories.value) return
  extractingMemories.value = true
  globalError.value = ''
  try {
    const resp = await api.extractCrmMemories(activeCustomer.value.username, {
      account: selectedAccount.value,
      display_name: activeCustomer.value.displayName,
      max_messages: 1000,
    })
    await loadCustomerMemories(activeCustomer.value.username)
    const cnt = (resp?.extracted || []).length
    flashNotice(cnt > 0 ? `全量扫描 ${resp?.scannedMessages || 0} 条记录，抽出 ${cnt} 条候选记忆进入待确认区` : '未发现新的五类候选记忆')
  } catch (e) {
    globalError.value = e?.data?.detail || e?.message || '抽取五类记忆失败'
  } finally {
    extractingMemories.value = false
  }
}

const submitManualMemory = async () => {
  if (!activeCustomer.value || !manualMemoryForm.value.content.trim()) return
  try {
    await api.createCrmMemory({
      account: selectedAccount.value,
      username: activeCustomer.value.username,
      category: manualMemoryForm.value.category,
      content: manualMemoryForm.value.content.trim(),
      target_date: manualMemoryForm.value.category === 'time_anchor' ? manualMemoryForm.value.targetDate : '',
      status: 'confirmed',
    })
    manualMemoryForm.value.content = ''
    manualMemoryForm.value.targetDate = ''
    await loadCustomerMemories(activeCustomer.value.username)
    memoryFilterTab.value = 'confirmed'
    flashNotice('已直接录入已确认记忆库')
  } catch (e) {
    globalError.value = e?.message || '录入记忆失败'
  }
}

const setMemoryStatus = async (memoryId, status) => {
  try {
    await api.updateCrmMemory(memoryId, { status })
    if (activeCustomer.value) await loadCustomerMemories(activeCustomer.value.username)
    flashNotice(status === 'confirmed' ? '已确认入档，后续破冰与帮我回将自动引用' : '已驳回该条候选记忆')
  } catch {}
}

const removeMemory = async (memoryId) => {
  try {
    await api.deleteCrmMemory(memoryId)
    if (activeCustomer.value) await loadCustomerMemories(activeCustomer.value.username)
  } catch {}
}

const logIcebreakerSent = async (opt) => {
  if (!activeCustomer.value || !selectedAccount.value) return
  try {
    await api.recordCrmTouchLog({
      account: selectedAccount.value,
      username: activeCustomer.value.username,
      display_name: activeCustomer.value.displayName,
      channel: '1v1',
      action_type: 'icebreaker',
      content_snapshot: String(opt?.text || '').slice(0, 240),
      outcome: 'sent',
    })
    await Promise.all([loadTodayNba(), loadWeeklyReview()])
    flashNotice('已记录四零件破冰人工发送，并计入周复盘')
  } catch {}
}

// 内容资产库 & 周复盘操作
const submitContentAsset = async () => {
  if (!selectedAccount.value || !assetForm.value.title.trim() || !assetForm.value.body.trim()) return
  try {
    await api.createCrmContentAsset({
      account: selectedAccount.value,
      title: assetForm.value.title.trim(),
      body: assetForm.value.body.trim(),
      channel: assetForm.value.channel,
      stage: assetForm.value.stage,
    })
    assetForm.value.title = ''
    assetForm.value.body = ''
    await loadContentAssets()
    flashNotice('内容资产已入库')
  } catch (e) {
    globalError.value = e?.message || '保存资产失败'
  }
}

const copyAsset = async (asset) => {
  await copyText(asset.body, `asset-${asset.id}`)
  if (selectedAccount.value && activeCustomer.value?.username) {
    try {
      await api.recordCrmTouchLog({
        account: selectedAccount.value,
        username: activeCustomer.value.username,
        display_name: activeCustomer.value.displayName,
        channel: asset.channel || '1v1',
        action_type: 'content_asset',
        content_snapshot: asset.title,
        asset_id: asset.id,
        outcome: 'sent',
      })
      await Promise.all([loadContentAssets(), loadWeeklyReview()])
    } catch {}
  }
}

const removeAsset = async (assetId) => {
  try {
    await api.deleteCrmContentAsset(assetId)
    await loadContentAssets()
  } catch {}
}

const quickLogOutcome = async (lg, outcome) => {
  if (!selectedAccount.value) return
  try {
    await api.recordCrmTouchLog({
      account: selectedAccount.value,
      username: lg.username,
      display_name: lg.displayName,
      channel: lg.channel || '1v1',
      action_type: lg.actionType || 'followup',
      content_snapshot: lg.contentSnapshot || '',
      asset_id: lg.assetId || '',
      outcome,
    })
    await Promise.all([loadWeeklyReview(), loadContentAssets()])
    flashNotice(`已回填「${lg.displayName || lg.username}」为${outcomeLabel(outcome)}`)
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
        intentTier: c.intentTier || crmForm.value.intentTier || '',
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
    const resp = await api.listChatContacts({ account: selectedAccount.value, keyword: contactModalKw.value || '', include_officials: false, limit: 60, offset: 0 })
    const raw = resp?.contacts || []
    const blocked = new Set(['filehelper', 'weixin', 'fmessage', 'newsapp', 'qmessage', 'tmessage', 'mphelper', 'brandsessionholder', 'notifymessage'])
    contactModalCandidates.value = raw.filter((c) => {
      const u = String(c?.username || '').toLowerCase()
      return u && !blocked.has(u) && !u.startsWith('gh_') && !u.startsWith('brandservice') && !u.endsWith('@kefu.openim')
    })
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
  if (qTab === 'nba') {
    activeTab.value = 'nba'
  } else if (qTab === 'journey' || qTab === 'kanban') {
    activeTab.value = 'journey'
    journeySubView.value = 'kanban'
  } else if (qTab === 'calendar') {
    activeTab.value = 'journey'
    switchToCalendarView()
  } else if (qTab === 'pools') {
    activeTab.value = 'journey'
    journeySubView.value = 'list'
    poolsSubMode.value = 'pools'
  } else if (qTab === 'followup') {
    activeTab.value = 'nba'
    nbaMode.value = 'queue'
  } else if (['sops', 'silent', 'assets', 'knowledge', 'review'].includes(qTab)) {
    activeTab.value = 'rules'
    switchRulesSubView(qTab)
  } else if (qTab === 'rules') {
    activeTab.value = 'rules'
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
    if (activeTab.value === 'journey' && journeySubView.value !== 'list') {
      journeySubView.value = 'list'
    }
    await selectCustomer({ username: qUser, displayName: qName, avatar: qAvatar })
  } else if (!activeCustomer.value) {
    const first = nbaCards.value[0] || needReply.value[0] || needNudge.value[0] || mergedCustomers.value[0]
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
  if (!String(route.path || '').startsWith('/crm')) return
  void applyRouteQuery()
})

let crmMountedOnce = false

onMounted(async () => {
  restoreLayout()
  await chatAccounts.ensureLoaded()
  const hadCache = hydrateFromCache(selectedAccount.value)
  if (hadCache) {
    // 0ms 秒开已缓存数据，并在后台静默增量刷新
    if (String(route.path || '').startsWith('/crm')) void applyRouteQuery()
    const cached = crmCache.get(selectedAccount.value)
    if (!cached?.updatedAt || Date.now() - cached.updatedAt > 25000) {
      void refreshAll()
    }
  } else {
    await refreshAll()
    if (String(route.path || '').startsWith('/crm')) await applyRouteQuery()
  }
  crmMountedOnce = true
})

onActivated(() => {
  if (!crmMountedOnce) return
  if (!String(route.path || '').startsWith('/crm')) return
  void applyRouteQuery()
  const cached = crmCache.get(selectedAccount.value)
  if (!cached?.updatedAt || Date.now() - cached.updatedAt > 25000) {
    void refreshAll()
  }
})
</script>
