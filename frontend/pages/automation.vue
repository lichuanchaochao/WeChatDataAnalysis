<template>
  <div class="h-full flex flex-col min-h-0 bg-[var(--app-bg,#f5f5f5)] text-[var(--app-text-primary,#111)]">
    <!-- 顶栏 -->
    <header class="px-4 py-2.5 border-b border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex items-center justify-between gap-3 flex-wrap shrink-0">
      <div class="flex items-center gap-3 flex-wrap">
        <h1 class="text-base font-semibold">自动化中心</h1>
        <span class="px-2 py-0.5 rounded-full text-[10px] bg-[#07c160]/12 text-[#07c160] font-medium">
          微信 4.2.1.11 免 UIA · 零 Hook · 幂等回执
        </span>
        <nav class="flex items-center gap-1 bg-[var(--app-surface-subtle,#f3f4f6)] p-0.5 rounded-lg text-xs">
          <button
            v-for="tab in tabs"
            :key="tab.id"
            type="button"
            class="px-3 py-1 rounded-md transition inline-flex items-center gap-1.5"
            :class="activeTab === tab.id ? 'bg-[var(--app-surface,#fff)] text-[#07c160] font-semibold shadow-xs' : 'text-[var(--app-text-secondary,#666)] hover:text-[var(--app-text-primary,#111)]'"
            @click="switchTab(tab.id)"
          >
            <span>{{ tab.label }}</span>
            <span
              v-if="tab.id === 'inbox' && inboxPendingCount > 0"
              class="px-1.5 py-0.2 rounded-full text-[10px] font-semibold leading-tight"
              :class="accountState.circuitOpen ? 'bg-rose-600 text-white' : 'bg-amber-500 text-white'"
            >
              {{ inboxPendingCount }}
            </span>
          </button>
        </nav>
      </div>
      <button
        type="button"
        class="px-3 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] text-xs hover:border-[#07c160] disabled:opacity-50"
        :disabled="loading"
        @click="refreshCurrent"
      >
        {{ loading ? '刷新中…' : '刷新' }}
      </button>
    </header>

    <div v-if="notice || errorMsg" class="px-4 py-2 border-b border-[var(--app-border,#e5e7eb)] text-xs shrink-0 flex items-center justify-between gap-2" :class="errorMsg ? 'bg-rose-50 text-rose-700' : 'bg-emerald-50 text-emerald-700'">
      <span>{{ errorMsg || notice }}</span>
      <button type="button" class="text-[11px] underline opacity-75" @click="notice = ''; errorMsg = ''">关闭</button>
    </div>

    <div class="flex-1 min-h-0 overflow-y-auto p-4">
      <!-- ==================== 主区 1：📥 待审与接管（运营每日首屏） ==================== -->
      <div v-if="activeTab === 'inbox'" class="max-w-5xl mx-auto flex flex-col gap-4 pb-8 text-xs">
        <!-- 熔断告警横幅 / 正常状态条 -->
        <div v-if="accountState.circuitOpen" class="rounded-xl border border-rose-300 bg-rose-50 p-3.5 flex items-center justify-between gap-3 flex-wrap">
          <div>
            <div class="text-sm font-semibold text-rose-700">⚠️ 账号发送已被自动熔断暂停</div>
            <div class="text-xs text-rose-600 mt-0.5">{{ accountState.circuitReason || '连续失败或结果未知达到阈值，请先在微信端核对' }}</div>
          </div>
          <button type="button" class="px-3 py-1.5 rounded-lg bg-rose-600 text-white text-xs font-medium shrink-0" @click="onResetCircuit">
            人工检查完毕，重置熔断
          </button>
        </div>
        <div v-else class="rounded-xl border border-emerald-200 bg-emerald-50/60 px-3.5 py-2.5 text-xs text-emerald-800 flex items-center justify-between gap-2 flex-wrap">
          <span>
            执行器正常 · 绑定窗口：{{ boundWindowLabel }} · 待审 AI 回复 {{ inboxAiPendingCount }} · 待审旅程 {{ pendingJourneyRuns.length }} · 人工接管 {{ takeovers.length }}
          </span>
          <div class="flex items-center gap-1.5">
            <button type="button" class="px-2.5 py-1 rounded-md border border-emerald-300 bg-white text-emerald-700 hover:border-[#07c160] disabled:opacity-50" :disabled="processingAi" @click="runProcessNow">
              {{ processingAi ? '扫描中…' : '扫描 AI 回复' }}
            </button>
            <button type="button" class="px-2.5 py-1 rounded-md border border-emerald-300 bg-white text-emerald-700 hover:border-[#07c160] disabled:opacity-50" :disabled="journeyBusy" @click="runJourneyScan">
              {{ journeyBusy ? '扫描中…' : '扫描 T+N 旅程' }}
            </button>
          </div>
        </div>

        <!-- 1v1 AI 自动回复待审与倒计时队列 -->
        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-3">
          <div class="flex items-center justify-between gap-2 flex-wrap">
            <div class="flex items-center gap-2">
              <h2 class="text-sm font-semibold">1v1 AI 自动回复队列 / 草稿审批 / 倒计时</h2>
              <button type="button" class="text-[11px] text-[#07c160] hover:underline" @click="switchTab('ai')">配置规则 →</button>
            </div>
            <div class="flex items-center gap-1 flex-wrap">
              <button
                v-for="f in eventFilters"
                :key="f.id"
                type="button"
                class="px-2 py-0.5 rounded-full border text-[10.5px]"
                :class="eventFilter === f.id ? 'border-[#07c160] bg-[#07c160]/12 text-[#07c160] font-semibold' : 'border-[var(--app-border,#e5e7eb)] text-[var(--app-text-secondary,#666)]'"
                @click="setEventFilter(f.id)"
              >
                {{ f.label }}
              </button>
            </div>
          </div>
          <div v-if="!autoReplyEvents.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-6 border border-dashed border-[var(--app-border,#e5e7eb)] rounded-lg">
            暂无待处理的 1v1 自动回复记录。可在「🤖 AI 自动回复」开启并配置知识库与私域客户池范围。
          </div>
          <div v-for="ev in autoReplyEvents" :key="ev.id" class="p-3 rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] flex flex-col gap-2">
            <div class="flex items-center justify-between gap-2 flex-wrap">
              <div class="flex items-center gap-1.5 flex-wrap">
                <span class="font-semibold">{{ ev.displayName || ev.username }}</span>
                <span class="px-1.5 py-0.2 rounded text-[10px] bg-gray-100 text-gray-700">{{ eventModeLabel(ev.mode) }}</span>
                <span class="px-1.5 py-0.2 rounded text-[10px] font-medium" :class="eventStatusClass(ev.status)">{{ eventStatusLabel(ev.status) }}</span>
                <span v-if="ev.scheduledAt && (ev.status === 'countdown' || ev.status === 'auto_queued')" class="text-[10.5px] text-amber-700">
                  计划 {{ formatTs(ev.scheduledAt) }} 自动发出
                </span>
              </div>
              <span class="text-[10.5px] text-[var(--app-text-muted,#888)]">{{ formatTs(ev.createdAt) }}</span>
            </div>
            <div v-if="ev.incomingText" class="px-2.5 py-1.5 rounded-lg bg-white border border-[var(--app-border,#eee)] text-[11.5px] text-[var(--app-text-secondary,#555)] whitespace-pre-wrap">
              <span class="text-[10.5px] text-[var(--app-text-muted,#888)] mr-1.5">客户：</span>{{ ev.incomingText }}
            </div>
            <div v-if="ev.reason || ev.redline?.length" class="text-[11px] text-rose-600">
              {{ ev.reason || '' }}<span v-if="ev.redline?.length"> [{{ ev.redline.map((r) => r.label || r.id).join('、') }}]</span>
            </div>
            <div v-if="ev.draftText || ['pending_approval','countdown','auto_queued','human_takeover'].includes(ev.status)" class="flex flex-col gap-1.5">
              <div class="text-[10.5px] text-[var(--app-text-muted,#888)]">AI 拟回复（可修改后再通过）：</div>
              <textarea
                :value="eventEdits[ev.id] ?? ev.draftText"
                rows="2"
                class="w-full p-2 rounded-lg border border-[var(--app-border,#d1d5db)] bg-white text-[11.5px] resize-y"
                :readonly="!['pending_approval','countdown','auto_queued'].includes(ev.status)"
                @input="eventEdits[ev.id] = $event.target.value"
              />
            </div>
            <div class="flex items-center justify-end gap-1.5 flex-wrap">
              <template v-if="ev.status === 'pending_approval'">
                <button type="button" class="px-2.5 py-1 rounded border border-rose-200 text-rose-600 text-[11px] hover:bg-rose-50" @click="rejectEvent(ev)">驳回</button>
                <button type="button" class="px-3 py-1 rounded bg-[#07c160] text-white text-[11px] font-medium disabled:opacity-50" :disabled="actionBusyId === ev.id" @click="approveEvent(ev)">
                  {{ actionBusyId === ev.id ? '发送中…' : '通过并真实发送' }}
                </button>
              </template>
              <template v-else-if="ev.status === 'countdown' || ev.status === 'auto_queued'">
                <button type="button" class="px-2.5 py-1 rounded border border-rose-200 text-rose-600 text-[11px] hover:bg-rose-50" @click="cancelEvent(ev)">取消自动发送</button>
                <button type="button" class="px-3 py-1 rounded bg-[#07c160] text-white text-[11px] font-medium disabled:opacity-50" :disabled="actionBusyId === ev.id" @click="approveEvent(ev)">
                  {{ actionBusyId === ev.id ? '发送中…' : '立即发送' }}
                </button>
              </template>
              <template v-else-if="ev.status === 'human_takeover' || ev.status === 'blocked_redline'">
                <button type="button" class="px-2.5 py-1 rounded border border-[var(--app-border,#d1d5db)] text-[11px] hover:border-[#07c160]" @click="clearTakeover(ev.username)">解除人工接管</button>
              </template>
            </div>
          </div>
        </section>

        <!-- T+N 旅程待确认草稿 -->
        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2.5">
          <div class="flex items-center justify-between gap-2 flex-wrap">
            <div class="text-sm font-semibold">T+N 旅程待确认草稿（{{ pendingJourneyRuns.length }}）</div>
            <button type="button" class="text-[11px] text-[#07c160] hover:underline" @click="switchSettingsSubTab('journey')">配置旅程与分支 →</button>
          </div>
          <div v-if="!pendingJourneyRuns.length" class="text-[11px] text-[var(--app-text-muted,#888)] py-2">暂无待确认旅程草稿</div>
          <div v-for="r in pendingJourneyRuns" :key="r.id" class="flex flex-col gap-1.5 border-b border-[var(--app-border,#f1f5f9)] py-2 last:border-b-0">
            <div class="flex items-center justify-between gap-2">
              <div class="font-medium">{{ r.target.displayName }} · {{ stageLabel(r.target.journeyStage) }} · {{ r.target.stepTitle || r.target.stepId }}</div>
              <span class="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-[10px]">{{ runStatusLabel(r.status) }}</span>
            </div>
            <textarea
              :value="journeyRunEdits[r.id] ?? r.target.renderedText"
              rows="2"
              class="w-full p-2 rounded border border-[var(--app-border,#d1d5db)] bg-white text-[11.5px] resize-y"
              @input="journeyRunEdits[r.id] = $event.target.value"
            />
            <div class="flex items-center justify-between gap-2">
              <span v-if="r.target.skipReason === 'unfilled_placeholder'" class="text-rose-600 text-[10.5px]">含未填占位符，请先补全后再通过</span>
              <span v-else class="text-[10.5px] text-[var(--app-text-muted,#888)]">批准后走统一动作网关真实发送，并推进旅途 SOP 进度</span>
              <div class="flex items-center gap-1.5">
                <button type="button" class="px-2.5 py-1 rounded border border-rose-200 text-rose-600 text-[11px] hover:bg-rose-50" @click="rejectJourneyRun(r)">驳回</button>
                <button type="button" class="px-3 py-1 rounded bg-[#07c160] text-white text-[11px] font-medium disabled:opacity-50" :disabled="actionBusyId === r.id" @click="approveJourneyRun(r)">
                  {{ actionBusyId === r.id ? '发送中…' : '通过并真实发送' }}
                </button>
              </div>
            </div>
          </div>
        </section>

        <!-- 人工接管锁定 + 好友申请快捷入口 -->
        <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2">
            <div class="text-sm font-semibold">人工接管锁定（{{ takeovers.length }}）</div>
            <div v-if="!takeovers.length" class="text-[11px] text-[var(--app-text-muted,#888)] py-3">暂无人工接管锁定会话</div>
            <div v-for="t in takeovers" :key="t.username" class="flex items-center justify-between gap-2 py-1.5 border-b border-[var(--app-border,#f1f5f9)] last:border-b-0">
              <div class="min-w-0">
                <div class="font-medium truncate font-mono">{{ t.username }}</div>
                <div class="text-[10.5px] text-rose-600 truncate">{{ t.reason }}</div>
              </div>
              <button type="button" class="px-2 py-0.5 rounded border border-[var(--app-border,#d1d5db)] text-[10.5px] hover:border-[#07c160] shrink-0" @click="clearTakeover(t.username)">解除接管</button>
            </div>
          </section>

          <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2.5">
            <div class="flex items-center justify-between gap-2 flex-wrap">
              <div class="text-sm font-semibold">好友申请快捷处理（OCR 页面守护）</div>
              <label class="inline-flex items-center gap-1.5 cursor-pointer select-none px-2 py-0.5 rounded-lg border text-[10.5px]" :class="friendAutoCfg.enabled ? 'border-[#07c160] bg-[#07c160]/10 text-[#07c160] font-medium' : 'border-[var(--app-border,#d1d5db)] text-[var(--app-text-secondary,#555)]'">
                <input v-model="friendAutoCfg.enabled" type="checkbox" class="accent-[#07c160]" @change="saveFriendAutoCfg" />
                <span>{{ friendAutoCfg.enabled ? '自动守护中' : '自动处理关' }}</span>
              </label>
            </div>
            <p class="text-[10.5px] text-[var(--app-text-muted,#777)] leading-relaxed">
              微信停留在「通讯录 → 新的朋友」时可扫描并确认通过；检测到二次确认弹窗自动拦截转人工。
            </p>
            <div class="flex flex-wrap items-center gap-2">
              <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#d1d5db)] hover:border-[#07c160] disabled:opacity-50" :disabled="friendBusy" @click="scanFriendNow">
                {{ friendBusy ? '处理中…' : '扫描当前页面' }}
              </button>
              <button type="button" class="px-2.5 py-1 rounded-md bg-[#07c160] text-white font-medium disabled:opacity-50" :disabled="friendBusy || !friendScan?.candidateCount" @click="acceptFriendNow">
                确认通过（最多 {{ Math.min(10, friendAutoCfg.max_per_round || 3) }} 条）
              </button>
            </div>
            <div v-if="friendScan" class="text-[11px]" :class="friendScan.onFriendRequestsPage ? 'text-emerald-700' : 'text-amber-700'">
              {{ friendScan.onFriendRequestsPage ? `已识别 ${friendScan.candidateCount || 0} 条待通过请求` : (friendScan.hint || friendScan.reason || '未检测到好友请求页') }}
            </div>
            <div v-if="friendAcceptResult?.secondaryDialogDetected" class="p-2 rounded-lg bg-amber-50 border border-amber-200 text-[11px] text-amber-800 leading-relaxed">
              检测到微信原生「通过朋友验证」二次确认弹窗<template v-if="friendAcceptResult.secondaryDialogText">（{{ friendAcceptResult.secondaryDialogText }}）</template>，已停止自动点击，请到微信窗口人工确认。
            </div>
            <div v-if="friendAcceptResult" class="text-[10.5px] text-[var(--app-text-muted,#777)]">
              上次执行：通过 {{ friendAcceptResult.acceptedCount || 0 }} 条<template v-if="friendAcceptResult.enrolled?.length"> · 自动入旅程 {{ friendAcceptResult.enrolled.length }} 位</template>
            </div>
          </section>
        </div>
      </div>

      <!-- ==================== 主区 2/3/4 容器 ==================== -->
      <div v-else :class="activeTab === 'settings' ? 'max-w-6xl mx-auto flex flex-col md:flex-row gap-4 pb-8' : ''">
        <aside v-if="activeTab === 'settings'" class="w-full md:w-48 shrink-0">
          <div class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-1.5 flex md:flex-col gap-1 overflow-x-auto md:sticky md:top-0">
            <button
              v-for="sub in settingsSubTabs"
              :key="sub.id"
              type="button"
              class="px-2.5 py-2 rounded-lg text-xs text-left whitespace-nowrap transition flex items-center justify-between gap-1.5"
              :class="settingsSubTab === sub.id ? 'bg-[#07c160]/12 text-[#07c160] font-semibold' : 'text-[var(--app-text-secondary,#555)] hover:bg-[var(--app-surface-subtle,#f8fafc)]'"
              @click="switchSettingsSubTab(sub.id)"
            >
              <span>{{ sub.label }}</span>
            </button>
          </div>
        </aside>
        <div :class="activeTab === 'settings' ? 'flex-1 min-w-0' : ''">
      <!-- ==================== 1. 执行器与防风控总控 ==================== -->
      <div v-if="activeTab === 'settings' && settingsSubTab === 'governor'" class="max-w-4xl mx-auto flex flex-col gap-4 pb-8">
        <!-- 熔断告警 -->
        <div v-if="accountState.circuitOpen" class="rounded-xl border border-rose-300 bg-rose-50 p-3.5 flex items-center justify-between gap-3">
          <div>
            <div class="text-sm font-semibold text-rose-700">⚠️ 账号发送已被自动熔断暂停</div>
            <div class="text-xs text-rose-600 mt-0.5">{{ accountState.circuitReason || '连续失败达到阈值' }}</div>
          </div>
          <button type="button" class="px-3 py-1.5 rounded-lg bg-rose-600 text-white text-xs font-medium shrink-0" @click="onResetCircuit">
            人工检查完毕，重置熔断
          </button>
        </div>
        <div v-else class="rounded-xl border border-emerald-200 bg-emerald-50/60 px-3.5 py-2.5 text-xs text-emerald-800 flex items-center justify-between gap-2 flex-wrap">
          <span>总控台运行正常 · 连续失败 {{ accountState.consecutiveFailures || 0 }} / {{ cfg.failure_pause_threshold || 3 }} 次触发熔断 · 账本铁律：结果未知绝不自动重发</span>
          <span class="text-[11px] opacity-80">当前绑定窗口：{{ boundWindowLabel }}</span>
        </div>

        <!-- 执行器模式 -->
        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-3">
          <div>
            <h2 class="text-sm font-semibold">1. 执行器模式（三档可插拔）</h2>
            <p class="text-[11px] text-[var(--app-text-muted,#888)] mt-0.5">共享同一套统一动作网关与 Outbox 账本，可随账号风险自由切换。</p>
          </div>
          <div class="grid grid-cols-1 md:grid-cols-3 gap-2.5 text-xs">
            <button
              v-for="m in adapterModes"
              :key="m.id"
              type="button"
              class="p-3 rounded-xl border text-left transition flex flex-col gap-1.5"
              :class="cfg.adapter_mode === m.id ? 'border-[#07c160] bg-[#07c160]/8 ring-1 ring-[#07c160]/30' : 'border-[var(--app-border,#e5e7eb)] hover:border-gray-300'"
              @click="cfg.adapter_mode = m.id"
            >
              <div class="flex items-center justify-between gap-1">
                <span class="font-semibold">{{ m.label }}</span>
                <span class="text-[10px] px-1.5 py-0.2 rounded-full" :class="m.badgeClass">{{ m.tag }}</span>
              </div>
              <span class="text-[11px] text-[var(--app-text-muted,#777)] leading-4">{{ m.desc }}</span>
            </button>
          </div>
          <div v-if="cfg.adapter_mode === 'wecom_api'" class="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs pt-1">
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#888)]">企微/外部 Bridge 地址（POST /send）</span>
              <input v-model="cfg.wecom_api_base_url" type="text" placeholder="https://..." class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#888)]">访问令牌 Token（可选）</span>
              <input v-model="cfg.wecom_api_token" type="password" placeholder="Bearer token" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
          </div>
        </section>

        <!-- 窗口绑定与 OCR 校准 -->
        <section v-if="cfg.adapter_mode === 'win_direct_ocr'" class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-3">
          <div class="flex items-center justify-between gap-2 flex-wrap">
            <div>
              <h2 class="text-sm font-semibold">2. 电脑端微信窗口绑定（支持多开）</h2>
              <p class="text-[11px] text-[var(--app-text-muted,#888)] mt-0.5">不填 PID/HWND 时默认选第一个可见/最大的微信主窗口；多开建议绑定到当前账号对应的窗口。</p>
            </div>
            <div class="flex items-center gap-1.5">
              <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] text-xs hover:border-[#07c160]" @click="loadWindows">重新检测窗口</button>
              <button type="button" class="px-2.5 py-1 rounded-md border border-[#07c160]/40 text-[#07c160] bg-[#07c160]/8 text-xs disabled:opacity-50" :disabled="calibrating" @click="onCalibrateOcr">
                {{ calibrating ? '识别中…' : '校准顶栏 OCR' }}
              </button>
            </div>
          </div>
          <div v-if="ocrPreview" class="text-[11px] px-2.5 py-2 rounded-lg bg-[var(--app-surface-subtle,#f8fafc)] border border-[var(--app-border,#e5e7eb)]">
            <span class="text-[var(--app-text-muted,#888)]">顶栏 OCR 识别结果：</span>
            <span class="font-medium">{{ ocrPreview.ocrRaw || '（未识别到文字）' }}</span>
          </div>
          <div v-if="!windows.length" class="text-xs text-[var(--app-text-muted,#888)] py-4 text-center border border-dashed border-[var(--app-border,#e5e7eb)] rounded-lg">
            未检测到正在运行的电脑端微信（Weixin.exe）主窗口
          </div>
          <div v-else class="flex flex-col gap-1.5">
            <button
              type="button"
              class="w-full px-3 py-2 rounded-lg border text-left text-xs flex items-center justify-between gap-2"
              :class="cfg.bound_pid === 0 && cfg.bound_hwnd === 0 ? 'border-[#07c160] bg-[#07c160]/8' : 'border-[var(--app-border,#e5e7eb)]'"
              @click="selectWindow(0, 0)"
            >
              <span>自动选择（默认首选可见主窗口）</span>
              <span class="text-[10px] text-[var(--app-text-muted,#888)]">自动</span>
            </button>
            <button
              v-for="w in windows"
              :key="`${w.pid}-${w.hwnd}`"
              type="button"
              class="w-full px-3 py-2 rounded-lg border text-left text-xs flex items-center justify-between gap-2"
              :class="cfg.bound_hwnd === w.hwnd ? 'border-[#07c160] bg-[#07c160]/8' : 'border-[var(--app-border,#e5e7eb)] hover:border-gray-300'"
              @click="selectWindow(w.pid, w.hwnd)"
            >
              <div class="flex items-center gap-2 min-w-0">
                <span class="px-1.5 py-0.2 rounded text-[10px] font-medium" :class="w.visible ? 'bg-emerald-100 text-emerald-700' : 'bg-gray-100 text-gray-600'">{{ w.visible ? '可见' : '托盘' }}</span>
                <span class="font-medium truncate">{{ w.title || '微信' }} · PID {{ w.pid }}</span>
                <span class="text-[10px] text-[var(--app-text-muted,#888)]">HWND {{ w.hwnd }}</span>
              </div>
              <span class="text-[10px] text-[var(--app-text-muted,#888)] tabular-nums shrink-0">{{ w.rect[2] }}×{{ w.rect[3] }}</span>
            </button>
          </div>
        </section>

        <!-- 防风控总控台 -->
        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-3.5 text-xs">
          <div>
            <h2 class="text-sm font-semibold">3. 防风控总控台</h2>
            <p class="text-[11px] text-[var(--app-text-muted,#888)] mt-0.5">手动点击「真实发送」仅受熔断与单会话/单账号上限保护；后台定时/群发/AI 任务额外受随机间隔、休息保护、免打扰与活跃度活检约束。</p>
          </div>

          <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">随机间隔下限（秒）</span>
              <input v-model.number="cfg.interval_min_seconds" type="number" min="0" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">随机间隔上限（秒）</span>
              <input v-model.number="cfg.interval_max_seconds" type="number" min="0" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">连续失败熔断阈值（次）</span>
              <input v-model.number="cfg.failure_pause_threshold" type="number" min="1" max="10" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">每连续触达 N 人后休息</span>
              <input v-model.number="cfg.rest_every_n" type="number" min="0" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">休息时长下限（秒）</span>
              <input v-model.number="cfg.rest_min_seconds" type="number" min="0" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">休息时长上限（秒）</span>
              <input v-model.number="cfg.rest_max_seconds" type="number" min="0" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">单会话每小时上限（次）</span>
              <input v-model.number="cfg.per_chat_hourly" type="number" min="0" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">单会话每日上限（次）</span>
              <input v-model.number="cfg.per_chat_daily" type="number" min="0" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">单账号每日主动上限（次）</span>
              <input v-model.number="cfg.per_account_daily" type="number" min="0" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">回读超时（秒）</span>
              <input v-model.number="cfg.readback_timeout_seconds" type="number" min="1" max="20" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">键鼠空闲避让阈值（秒，后台任务生效）</span>
              <input v-model.number="cfg.idle_seconds" type="number" min="0" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">活跃度活检窗口（分钟，后台任务跳过刚聊过的人）</span>
              <input v-model.number="cfg.active_conversation_skip_minutes" type="number" min="0" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
          </div>

          <div class="flex flex-wrap items-center gap-4 pt-1 border-t border-[var(--app-border,#f1f5f9)]">
            <label class="inline-flex items-center gap-1.5 cursor-pointer select-none">
              <input v-model="cfg.quiet_hours_enabled" type="checkbox" class="accent-[#07c160]" />
              <span>启用免打扰时段</span>
            </label>
            <div class="flex items-center gap-1.5">
              <input v-model="cfg.quiet_start" type="time" class="h-7 px-1.5 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" :disabled="!cfg.quiet_hours_enabled" />
              <span class="text-[var(--app-text-muted,#888)]">至</span>
              <input v-model="cfg.quiet_end" type="time" class="h-7 px-1.5 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" :disabled="!cfg.quiet_hours_enabled" />
            </div>
            <label class="inline-flex items-center gap-1.5 cursor-pointer select-none">
              <input v-model="cfg.active_conversation_skip_enabled" type="checkbox" class="accent-[#07c160]" />
              <span>启用活跃度活检</span>
            </label>
            <label class="inline-flex items-center gap-1.5 cursor-pointer select-none">
              <input v-model="cfg.idle_yield_enabled" type="checkbox" class="accent-[#07c160]" />
              <span>启用键鼠空闲避让</span>
            </label>
            <label class="inline-flex items-center gap-1.5 cursor-pointer select-none">
              <input v-model="cfg.ai_micro_variant_enabled" type="checkbox" class="accent-[#07c160]" />
              <span>AI 话术微变体改写（后续群发用）</span>
            </label>
          </div>

          <div class="flex justify-end pt-1">
            <button type="button" class="px-4 py-1.5 rounded-lg bg-[#07c160] text-white text-xs font-medium disabled:opacity-50" :disabled="saving" @click="saveSettings">
              {{ saving ? '保存中…' : '保存总控配置' }}
            </button>
          </div>
        </section>
      </div>

      <!-- ==================== 2. 真实发送（安全试跑 / 单发） ==================== -->
      <div v-else-if="activeTab === 'settings' && settingsSubTab === 'send'" class="max-w-3xl mx-auto flex flex-col gap-4 pb-8">
        <div class="rounded-xl border border-amber-200 bg-amber-50/70 px-3.5 py-2.5 text-xs text-amber-900">
          <strong>发送安全护栏：</strong>所有动作先落 Outbox 账本，生成唯一 operation_id；<code>Ctrl+F</code> 后由 WinRT OCR 跳过搜一搜并点击本地结果 → 顶栏 OCR 强校验目标名防发错人 → 剪贴板 / <code>CF_HDROP</code> 粘贴 → 本地实时库回读验真。回读超时标为「结果未知」绝不自动重发。
        </div>

        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-3 text-xs">
          <div class="flex items-center justify-between gap-2 flex-wrap">
            <h2 class="text-sm font-semibold">单发 / 真实发送测试</h2>
            <div class="flex items-center gap-1.5">
              <span class="text-[11px] text-[var(--app-text-muted,#888)]">当前执行器：</span>
              <span class="px-2 py-0.5 rounded-full text-[10.5px] font-medium bg-[#07c160]/12 text-[#07c160]">{{ adapterLabel(cfg.adapter_mode) }}</span>
            </div>
          </div>

          <div class="flex flex-col gap-2.5">
            <div class="flex flex-col gap-1 relative" @focusout="onSendTargetFocusOut">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">搜索 / 选择联系人或群聊</span>
              <div class="flex items-center gap-2">
                <div class="relative flex-1">
                  <input
                    v-model="sendTargetQuery"
                    type="text"
                    placeholder="输入姓名、备注、手机号、wxid 或群名称搜索…"
                    class="w-full h-9 px-3 rounded-lg border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)] focus:outline-none focus:border-[#07c160]"
                    @focus="onSendTargetFocus"
                    @input="onSendTargetQueryInput"
                    @keydown.enter.prevent="selectFirstSendTarget"
                    @keydown.esc="sendTargetDropdownOpen = false"
                  />
                  <div
                    v-if="sendTargetDropdownOpen"
                    class="absolute left-0 right-0 top-full z-40 mt-1 max-h-72 overflow-y-auto rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] shadow-xl divide-y divide-[var(--app-border,#f1f5f9)]"
                  >
                    <div v-if="sendTargetLoading" class="px-3 py-2.5 text-[11px] text-[var(--app-text-muted,#888)]">正在搜索本地联系人与群聊…</div>
                    <template v-else>
                      <button
                        v-for="opt in sendTargetOptions"
                        :key="opt.key"
                        type="button"
                        class="w-full text-left px-3 py-2 hover:bg-[#07c160]/10 flex items-center justify-between gap-2 transition-colors"
                        @mousedown.prevent="selectSendTarget(opt)"
                      >
                        <div class="min-w-0">
                          <div class="font-medium truncate">{{ opt.displayName }}</div>
                          <div class="text-[10px] font-mono text-[var(--app-text-muted,#888)] truncate">{{ opt.username }}</div>
                        </div>
                        <span class="px-1.5 py-0.5 rounded-full bg-[var(--app-surface-subtle,#f3f4f6)] border border-[var(--app-border,#e5e7eb)] text-[10px] shrink-0">{{ contactTypeLabel(opt.type) }}</span>
                      </button>
                      <div v-if="!sendTargetOptions.length" class="px-3 py-2.5 text-center text-[11px] text-[var(--app-text-muted,#888)]">未找到匹配的联系人或群聊</div>
                    </template>
                  </div>
                </div>
                <button type="button" class="h-9 px-3.5 rounded-lg border border-[var(--app-border,#d1d5db)] hover:border-[#07c160] disabled:opacity-50" :disabled="sendTargetLoading" @click="searchSendTargets">搜索</button>
              </div>
            </div>

            <div
              v-if="sendTargetSelected && sendForm.target_username === sendTargetSelected.username"
              class="flex items-center justify-between gap-3 p-2.5 rounded-xl border border-[#07c160]/35 bg-[#07c160]/8"
            >
              <div class="flex items-center gap-2.5 min-w-0">
                <div class="w-9 h-9 rounded-lg bg-[#07c160]/15 text-[#07c160] flex items-center justify-center font-semibold text-xs shrink-0">
                  {{ sendTargetSelected.type === 'group' ? '群' : '人' }}
                </div>
                <div class="min-w-0">
                  <div class="flex items-center gap-1.5 flex-wrap">
                    <span class="font-semibold text-sm truncate">{{ sendTargetSelected.displayName }}</span>
                    <span class="px-1.5 py-0.5 rounded-full bg-[#07c160]/15 text-[#07c160] text-[10px] font-medium">{{ contactTypeLabel(sendTargetSelected.type) }}</span>
                    <span class="text-[10px] text-emerald-700">已选发送目标</span>
                  </div>
                  <div class="font-mono text-[10px] text-[var(--app-text-muted,#888)] truncate">{{ sendTargetSelected.username }} · 搜索关键词与顶栏 OCR 校验：{{ sendTargetSelected.displayName }}</div>
                </div>
              </div>
              <button type="button" class="px-2 py-1 rounded-md border border-[var(--app-border,#d1d5db)] text-[10.5px] hover:border-rose-300 hover:text-rose-600 shrink-0" @click="clearSendTargetSelection">清除</button>
            </div>
          </div>

          <details class="rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] p-2.5">
            <summary class="cursor-pointer select-none text-[11px] font-medium text-[var(--app-text-secondary,#555)]">高级校验参数（已由所选联系人自动填充，可手动微调）</summary>
            <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5 pt-2.5">
              <label class="flex flex-col gap-1">
                <span class="text-[11px] text-[var(--app-text-muted,#777)]">目标用户 ID（username）</span>
                <input v-model="sendForm.target_username" type="text" placeholder="如 filehelper 或 wxid_xxx / xxx@chatroom" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface,#fff)]" />
              </label>
              <label class="flex flex-col gap-1">
                <span class="text-[11px] text-[var(--app-text-muted,#777)]">搜索关键词（唯一备注 / 微信号 / 名称）</span>
                <input v-model="sendForm.search_key" type="text" placeholder="如 文件传输助手 或唯一备注名" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface,#fff)]" />
              </label>
              <label class="flex flex-col gap-1">
                <span class="text-[11px] text-[var(--app-text-muted,#777)]">顶栏 OCR 期望校验文本</span>
                <input v-model="sendForm.expect_title" type="text" placeholder="留空默认同搜索关键词" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface,#fff)]" />
              </label>
            </div>
          </details>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">消息类型（统一走同一安全网关）</span>
              <select v-model="sendForm.message_type" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]">
                <option value="text">文字消息</option>
                <option value="emoji">表情消息（Emoji / 颜文字文本）</option>
                <option value="link">链接消息（含 http/https 链接文本）</option>
                <option value="image">图片消息（CF_HDROP 图片文件）</option>
                <option value="video">视频消息（CF_HDROP 视频文件）</option>
                <option value="file">文件消息（CF_HDROP 附件）</option>
                <option value="multi">混合消息（文字 + 多附件）</option>
                <option value="mention">群聊 @ 文本</option>
                <option value="quote">引用回复（文本样式）</option>
              </select>
            </label>
            <label v-if="sendForm.message_type === 'mention'" class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">@ 群成员昵称（逗号分隔；文本前缀形式）</span>
              <input v-model="sendForm.mentionNamesText" type="text" placeholder="如：张三,李四" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <template v-if="sendForm.message_type === 'quote'">
              <label class="flex flex-col gap-1">
                <span class="text-[11px] text-[var(--app-text-muted,#777)]">被引用人</span>
                <input v-model="sendForm.quoted_sender" type="text" placeholder="如：张姐" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
              </label>
              <label class="flex flex-col gap-1">
                <span class="text-[11px] text-[var(--app-text-muted,#777)]">被引用原文片段</span>
                <input v-model="sendForm.quoted_text" type="text" placeholder="如：请问报价是多少" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
              </label>
            </template>
          </div>
          <div class="flex items-center gap-2 flex-wrap">
            <button type="button" class="px-2.5 py-1 rounded-md border border-[#07c160]/40 text-[#07c160] bg-[#07c160]/8 text-[11px]" @click="fillFileHelper">
              填入「文件传输助手」安全试发
            </button>
            <label class="inline-flex items-center gap-1.5 cursor-pointer select-none text-[11px]">
              <input v-model="sendForm.manual" type="checkbox" class="accent-[#07c160]" />
              <span>手动点击发送（跳过随机间隔/活跃度活检，仅受熔断与上限约束）</span>
            </label>
            <label v-if="!sendForm.manual" class="inline-flex items-center gap-1.5 cursor-pointer select-none text-[11px]">
              <input v-model="sendForm.bypass_quiet" type="checkbox" class="accent-[#07c160]" />
              <span>允许绕过免打扰时段</span>
            </label>
            <label v-else class="inline-flex items-center gap-1.5 cursor-pointer select-none text-[11px]">
              <input v-model="sendForm.bypass_quiet" type="checkbox" class="accent-[#07c160]" />
              <span>人工点击允许绕过免打扰时段</span>
            </label>
          </div>

          <label class="flex flex-col gap-1">
            <span class="text-[11px] text-[var(--app-text-muted,#777)]">发送文字内容（可与附件一起发送）</span>
            <textarea v-model="sendForm.text" rows="4" placeholder="输入要发送的文字…" class="p-2.5 rounded-lg border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)] resize-y" />
          </label>

          <AttachmentDropField
            v-model="sendForm.filesText"
            title="本地附件（图片 / 视频 / 文件，可选）"
            hint="支持点击「选择本地文件」多选、直接拖拽本地文件至虚线区，或手动粘贴绝对路径（每行一个，带不带双引号均可）。"
            :rows="2"
            :disabled="sending"
          />

          <div class="flex items-center justify-end gap-2">
            <button type="button" class="px-4 py-1.5 rounded-lg bg-[#07c160] text-white text-xs font-medium disabled:opacity-50" :disabled="sending" @click="runDirectSend">
              {{ sending ? '发送中…' : '执行真实发送' }}
            </button>
          </div>
        </section>

        <!-- 发送结果回执 -->
        <section v-if="lastSendResult" class="rounded-xl border p-4 flex flex-col gap-2 text-xs" :class="lastSendResult.ok ? 'border-emerald-200 bg-emerald-50/50' : 'border-amber-200 bg-amber-50/50'">
          <div class="flex items-center justify-between gap-2 flex-wrap">
            <span class="font-semibold text-sm" :class="lastSendResult.ok ? 'text-emerald-800' : 'text-amber-900'">
              {{ lastSendResult.ok ? '✅ ' : '⚠️ ' }}{{ lastSendResult.message || lastSendResult.status }}
            </span>
            <span class="font-mono text-[10.5px] text-[var(--app-text-muted,#777)]">状态：{{ lastSendResult.item?.state || lastSendResult.status }} · 操作号：{{ lastSendResult.item?.operationId || '—' }}</span>
          </div>
          <div v-if="lastSendResult.code" class="text-[11px] text-[var(--app-text-muted,#777)]">返回码：{{ lastSendResult.code }}</div>
          <pre class="text-[10.5px] p-2.5 rounded-lg bg-white/80 border border-[var(--app-border,#e5e7eb)] overflow-x-auto max-h-64">{{ JSON.stringify(lastSendResult.adapterResult || lastSendResult.item || lastSendResult, null, 2) }}</pre>
        </section>
      </div>

      <!-- ==================== 3. 动作账本 Outbox ==================== -->
      <div v-else-if="activeTab === 'settings' && settingsSubTab === 'outbox'" class="max-w-5xl mx-auto flex flex-col gap-3 pb-8">
        <div class="flex items-center justify-between gap-2 flex-wrap text-xs">
          <div class="text-[var(--app-text-muted,#777)]">共 {{ outboxTotal }} 条操作记录 · 结果未知 / 已阻断记录绝不会自动重发</div>
          <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] hover:border-[#07c160]" @click="loadOutbox">刷新账本</button>
        </div>
        <div v-if="!outboxItems.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-12 rounded-xl border border-dashed border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]">
          暂无发送记录
        </div>
        <div v-else class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] overflow-hidden">
          <div class="hidden md:grid grid-cols-12 gap-2 px-3 py-2 border-b border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#f8fafc)] text-[11px] font-medium text-[var(--app-text-muted,#666)]">
            <div class="col-span-2">状态</div>
            <div class="col-span-2">执行器</div>
            <div class="col-span-3">目标</div>
            <div class="col-span-3">内容预览</div>
            <div class="col-span-2">时间 / 回读</div>
          </div>
          <div v-for="it in outboxItems" :key="it.operationId" style="content-visibility: auto; contain-intrinsic-size: 0 64px;" class="grid grid-cols-1 md:grid-cols-12 gap-2 px-3 py-2.5 border-b border-[var(--app-border,#f1f5f9)] last:border-b-0 text-xs items-start">
            <div class="md:col-span-2">
              <span class="px-1.5 py-0.5 rounded text-[10.5px] font-medium" :class="outboxBadge(it.state)">{{ outboxStateLabel(it.state) }}</span>
            </div>
            <div class="md:col-span-2 text-[11px] text-[var(--app-text-secondary,#555)]">{{ adapterLabel(it.adapter) }}</div>
            <div class="md:col-span-3 min-w-0">
              <div class="font-medium truncate">{{ it.targetTitle || it.searchKey || it.targetUsername || '—' }}</div>
              <div class="text-[10px] text-[var(--app-text-muted,#888)] truncate font-mono">{{ it.targetUsername }}</div>
            </div>
            <div class="md:col-span-3 min-w-0">
              <div class="truncate" :title="it.contentPreview">{{ it.contentPreview || '—' }}</div>
              <div v-if="it.error" class="text-[10.5px] text-rose-600 truncate mt-0.5" :title="it.error">{{ it.error }}</div>
              <div v-if="outboxMismatchDetail(it)" class="text-[10.5px] text-amber-700 mt-0.5 break-words">{{ outboxMismatchDetail(it) }}</div>
            </div>
            <div class="md:col-span-2 text-[10.5px] text-[var(--app-text-muted,#777)]">
              <div>{{ formatTs(it.createdAt) }}</div>
              <div v-if="it.readbackMsgId">回读消息 ID: {{ it.readbackMsgId }}</div>
              <div class="font-mono truncate" :title="it.operationId">{{ it.operationId.slice(0, 12) }}…</div>
            </div>
          </div>
        </div>
      </div>

      <!-- ==================== 4. 联系人变化记录 ==================== -->
      <div v-else-if="activeTab === 'settings' && settingsSubTab === 'insights'" class="max-w-5xl mx-auto flex flex-col gap-4 pb-8">
        <div class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-3">
          <div class="flex items-center justify-between gap-2 flex-wrap">
            <div>
              <h2 class="text-sm font-semibold">联系人变化记录（本地 contact.db 快照差分）</h2>
              <p class="text-[11px] text-[var(--app-text-muted,#888)] mt-0.5">
                首次刷新只建立基线，不会把全量联系人误报为新增；之后每次刷新自动比对出「新增好友 / 移除 / 改备注与昵称」。
              </p>
            </div>
            <button type="button" class="px-3 py-1.5 rounded-lg bg-[#07c160] text-white text-xs font-medium disabled:opacity-50" :disabled="refreshingInsights" @click="runRefreshInsights">
              {{ refreshingInsights ? '对比中…' : '刷新快照并差分' }}
            </button>
          </div>
          <div v-if="!insights.baselineEstablished" class="text-xs px-3 py-2 rounded-lg bg-amber-50 border border-amber-200 text-amber-800">
            尚未建立联系人基线快照，点击右上「刷新快照并差分」即可建立基线。
          </div>
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
            <div class="p-2.5 rounded-lg border border-[var(--app-border,#eee)] bg-[var(--app-surface-subtle,#fafafa)]">
              <div class="text-[10.5px] text-[var(--app-text-muted,#888)]">好友总数</div>
              <div class="text-lg font-semibold tabular-nums">{{ insights.summary?.friends ?? 0 }}</div>
            </div>
            <div class="p-2.5 rounded-lg border border-[var(--app-border,#eee)] bg-[var(--app-surface-subtle,#fafafa)]">
              <div class="text-[10.5px] text-[var(--app-text-muted,#888)]">群聊</div>
              <div class="text-lg font-semibold tabular-nums">{{ insights.summary?.groups ?? 0 }}</div>
            </div>
            <div class="p-2.5 rounded-lg border border-[var(--app-border,#eee)] bg-[var(--app-surface-subtle,#fafafa)]">
              <div class="text-[10.5px] text-[var(--app-text-muted,#888)]">服务号/其他</div>
              <div class="text-lg font-semibold tabular-nums">{{ (insights.summary?.officials ?? 0) + (insights.summary?.others ?? 0) }}</div>
            </div>
            <div class="p-2.5 rounded-lg border border-[var(--app-border,#eee)] bg-[var(--app-surface-subtle,#fafafa)]">
              <div class="text-[10.5px] text-[var(--app-text-muted,#888)]">最近一次变化</div>
              <div class="text-[11px] font-medium mt-1.5">
                +{{ insights.latestChangeCounts?.added ?? 0 }} 新增 / -{{ insights.latestChangeCounts?.removed ?? 0 }} 移除 / ~{{ insights.latestChangeCounts?.updated ?? 0 }} 变更
              </div>
            </div>
          </div>
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px]">
            <div v-for="p in periodRows" :key="p.key" class="p-2 rounded-lg border border-[var(--app-border,#f1f5f9)] bg-white">
              <div class="font-medium text-[var(--app-text-secondary,#555)]">{{ p.label }}</div>
              <div class="text-[var(--app-text-muted,#888)] mt-0.5">+{{ p.data?.added || 0 }} / -{{ p.data?.removed || 0 }} / ~{{ p.data?.updated || 0 }}</div>
            </div>
          </div>
        </div>

        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2">
          <div class="text-xs font-semibold">变化明细（共 {{ insights.totalChanges || 0 }} 条）</div>
          <div v-if="!(insights.changes || []).length" class="text-xs text-[var(--app-text-muted,#888)] py-6 text-center">
            暂无变化记录
          </div>
          <div v-for="(ch, idx) in (insights.changes || [])" :key="`${ch.wxid}-${idx}`" class="flex items-start justify-between gap-3 py-2 border-b border-[var(--app-border,#f1f5f9)] last:border-b-0 text-xs">
            <div class="min-w-0 flex-1">
              <div class="flex items-center gap-1.5 flex-wrap">
                <span class="px-1.5 py-0.2 rounded text-[10px] font-medium" :class="insightEventClass(ch.event)">{{ insightEventLabel(ch.event) }}</span>
                <span class="font-medium">{{ ch.displayName || ch.wxid }}</span>
                <span class="text-[10.5px] text-[var(--app-text-muted,#888)] font-mono">{{ ch.wxid }}</span>
              </div>
              <div v-if="ch.event === 'updated'" class="text-[11px] text-[var(--app-text-muted,#666)] mt-0.5">
                <span v-for="f in (ch.changedFields || [])" :key="f" class="mr-2">
                  {{ fieldLabel(f) }}：<span class="line-through opacity-60">{{ ch.before?.[f] || '空' }}</span> → <span class="text-[var(--app-text-primary,#222)]">{{ ch.after?.[f] || '空' }}</span>
                </span>
              </div>
            </div>
            <div class="flex items-center gap-2 shrink-0">
              <span class="text-[10.5px] text-[var(--app-text-muted,#888)]">{{ formatTs(ch.observedAt) }}</span>
              <button v-if="ch.event === 'added'" type="button" class="px-2 py-0.5 rounded border border-[#07c160]/40 text-[#07c160] text-[10.5px]" @click="openInCrm(ch)">
                加入私域
              </button>
            </div>
          </div>
        </section>
      </div>

      <!-- ==================== 5. 1v1 AI 自动回复 & 自动分层打标 ==================== -->
      <div v-else-if="activeTab === 'ai'" class="max-w-5xl mx-auto flex flex-col gap-4 pb-8">
        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-3.5 text-xs">
          <div class="flex items-center justify-between gap-2 flex-wrap">
            <div>
              <h2 class="text-sm font-semibold">1v1 AI 自动回复与静默自动分层</h2>
              <p class="text-[11px] text-[var(--app-text-muted,#888)] mt-0.5">
                默认关闭。开启后按本地实时消息流识别客户新消息：先等待「静默合并秒数」把连发碎消息合并，再按意向分层权限走 草稿审批 / 倒计时自动发送 / 无人值守全自动；命中红线、投诉或非文本消息立刻转人工接管。发送仍走统一动作网关与风控熔断。
              </p>
            </div>
            <div class="flex items-center gap-2 shrink-0">
              <label class="inline-flex items-center gap-1.5 cursor-pointer select-none px-2.5 py-1 rounded-lg border" :class="aiCfg.enabled ? 'border-[#07c160] bg-[#07c160]/10 text-[#07c160] font-medium' : 'border-[var(--app-border,#d1d5db)] text-[var(--app-text-secondary,#555)]'">
                <input v-model="aiCfg.enabled" type="checkbox" class="accent-[#07c160]" />
                <span>{{ aiCfg.enabled ? '已开启自动回复' : '未开启（点此开启）' }}</span>
              </label>
              <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#d1d5db)] hover:border-[#07c160] disabled:opacity-50" :disabled="processingAi" @click="runProcessNow">
                {{ processingAi ? '扫描中…' : '立即扫描一轮' }}
              </button>
              <button type="button" class="px-3.5 py-1 rounded-md bg-[#07c160] text-white font-medium disabled:opacity-50" :disabled="savingAi" @click="saveAiConfig">
                {{ savingAi ? '保存中…' : '保存配置' }}
              </button>
            </div>
          </div>

          <div class="rounded-lg border border-emerald-200 bg-emerald-50/50 p-3 flex flex-col gap-2">
            <div class="grid grid-cols-1 md:grid-cols-2 gap-3 items-start">
              <label class="flex flex-col gap-1 cursor-pointer">
                <span class="inline-flex items-center gap-1.5 font-medium text-emerald-900">
                  <input v-model="aiCfg.crm_contacts_only" type="checkbox" class="accent-[#07c160]" />
                  <span>仅对已纳入私域客户池的 1v1 联系人触发（默认开启）</span>
                </span>
                <span class="text-[10.5px] text-emerald-800/80 leading-relaxed">
                  已强制硬隔离「熟人池」「勿扰池」与「E无效/勿扰」客户，绝不给家人/熟人/勿扰对象弹自动回复或倒计时；关闭此项时才会对非硬隔离的全量 1v1 好友生效。
                </span>
              </label>
              <label class="flex flex-col gap-1">
                <span class="text-[11px] font-medium text-emerald-900">关联本地知识库（自动检索业务资料注入回复）</span>
                <select v-model="aiCfg.knowledge_base_id" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-white text-xs">
                  <option value="">不关联知识库（仅参考聊天记录与客户记忆）</option>
                  <option v-for="kb in knowledgeBases" :key="kb.id" :value="kb.id">
                    {{ kb.name }}（{{ kb.chunkCount ?? kb.chunk_count ?? 0 }} 片段）
                  </option>
                </select>
                <span class="text-[10.5px] text-emerald-800/80">
                  绑定后客户发来业务问题会自动检索 Top 3 知识片段作为【知识库参考】，避免业务问答失明。
                </span>
              </label>
            </div>
          </div>

          <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">连续消息合并静默窗口（秒）</span>
              <input v-model.number="aiCfg.quiet_seconds" type="number" min="0" max="60" step="1" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">倒计时自动发等待（秒，15~30）</span>
              <input v-model.number="aiCfg.countdown_seconds" type="number" min="5" max="120" step="1" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">全自动拟人延迟下限（秒）</span>
              <input v-model.number="aiCfg.delay_min_seconds" type="number" min="0" step="1" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">全自动拟人延迟上限（秒）</span>
              <input v-model.number="aiCfg.delay_max_seconds" type="number" min="0" step="1" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">未命中分层时的默认权限</span>
              <select v-model="aiCfg.default_mode" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]">
                <option value="draft">草稿审批（默认最稳）</option>
                <option value="countdown">倒计时自动发送</option>
                <option value="auto">无人值守全自动</option>
                <option value="off">关闭自动回复</option>
              </select>
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">对话静默后自动 AI 分层打标</span>
              <span class="inline-flex items-center gap-2 h-8">
                <input v-model="aiCfg.auto_tag_enabled" type="checkbox" class="accent-[#07c160]" />
                <span class="text-[11px]">{{ aiCfg.auto_tag_enabled ? '已开启（人工锁定字段不会被覆盖）' : '关闭' }}</span>
              </span>
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">自动打标静默等待（秒）</span>
              <input v-model.number="aiCfg.auto_tag_quiet_seconds" type="number" min="5" step="5" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <div class="flex flex-col gap-1 justify-end">
              <label class="inline-flex items-center gap-1.5"><input v-model="aiCfg.human_delay_enabled" type="checkbox" class="accent-[#07c160]" /><span>全自动启用随机拟人延迟</span></label>
              <label class="inline-flex items-center gap-1.5"><input v-model="aiCfg.include_groups" type="checkbox" class="accent-[#07c160]" /><span>同时处理群聊消息（默认仅 1v1）</span></label>
            </div>
          </div>

          <div class="pt-2 border-t border-[var(--app-border,#f1f5f9)] flex flex-col gap-2">
            <div class="text-[11px] font-medium text-[var(--app-text-secondary,#555)]">按互斥意向分层自动匹配三档放权模式（可被单联系人覆盖）：</div>
            <div class="grid grid-cols-1 sm:grid-cols-3 lg:grid-cols-6 gap-2">
              <label v-for="tk in tierModeItems" :key="tk.id" class="flex flex-col gap-1 p-2 rounded-lg border border-[var(--app-border,#eee)] bg-[var(--app-surface-subtle,#fafafa)]">
                <span class="text-[11px] font-medium">{{ tk.label }}</span>
                <select v-model="aiCfg.tier_mode_map[tk.id]" class="h-7 px-1.5 rounded border border-[var(--app-border,#d1d5db)] bg-white text-[11px]">
                  <option value="draft">草稿审批</option>
                  <option value="countdown">倒计时自动发</option>
                  <option value="auto">无人值守全自动</option>
                  <option value="off">关闭</option>
                </select>
              </label>
            </div>
          </div>
        </section>

        <!-- 快捷入口 + 单联系人覆盖 -->
        <div class="flex items-center justify-between gap-2 rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] px-4 py-2.5 text-xs flex-wrap">
          <span class="text-[var(--app-text-secondary,#555)]">
            待审草稿 / 倒计时队列（{{ inboxAiPendingCount }}）与人工接管（{{ takeovers.length }}）已统一汇流至「📥 待审与接管」首屏。
          </span>
          <button type="button" class="px-2.5 py-1 rounded-md border border-[#07c160]/40 text-[#07c160] hover:bg-[#07c160]/8" @click="switchTab('inbox')">
            前往待审与接管 →
          </button>
        </div>

        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2.5 text-xs">
          <div class="text-sm font-semibold">单联系人自动回复覆盖设置</div>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <input v-model="contactOverrideForm.username" type="text" placeholder="联系人 username（wxid_xxx）" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            <select v-model="contactOverrideForm.mode" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]">
              <option value="inherit">跟随意向分层模板</option>
              <option value="draft">草稿审批</option>
              <option value="countdown">倒计时自动发</option>
              <option value="auto">无人值守全自动</option>
              <option value="off">关闭此联系人</option>
            </select>
          </div>
          <div class="flex items-center justify-between gap-2">
            <label class="inline-flex items-center gap-1.5"><input v-model="contactOverrideForm.enabled" type="checkbox" class="accent-[#07c160]" /><span>允许处理该联系人</span></label>
            <button type="button" class="px-3 py-1 rounded bg-[#07c160] text-white text-[11px] font-medium disabled:opacity-50" :disabled="!contactOverrideForm.username.trim()" @click="saveContactOverride">
              保存覆盖设置
            </button>
          </div>
          <div v-if="contactSettingEntries.length" class="flex flex-wrap gap-1 pt-1 border-t border-[var(--app-border,#f1f5f9)]">
            <span v-for="[u, st] in contactSettingEntries" :key="u" class="px-1.5 py-0.5 rounded bg-[var(--app-surface-subtle,#f8fafc)] border border-[var(--app-border,#eee)] text-[10px] font-mono">
              {{ u }} · {{ st.mode }}{{ st.enabled ? '' : ' · off' }}
            </span>
          </div>
        </section>
      </div>

      <!-- ==================== 6. 分层群发（草稿预览室） ==================== -->
      <div v-else-if="activeTab === 'broadcast'" class="max-w-6xl mx-auto flex flex-col gap-4 pb-8 text-xs">
        <div class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex items-start justify-between gap-3 flex-wrap">
          <div>
            <div class="text-sm font-semibold">分层群发 · 先草稿预览、再确认排期</div>
            <p class="text-[11px] text-[var(--app-text-muted,#777)] mt-1 leading-relaxed">
              按客户池 / 意向分层 / 双层标签 / 旅途阶段 / 指定名单圈选；自动跳过非客户、冷却中、硬隔离池、已成交、无效勿扰与人工接管。
              所有发送走统一动作网关（频控、免打扰、活跃度活检、熔断、Outbox 幂等），并显式等待键鼠空闲；未确认草稿绝不发送。
            </p>
          </div>
          <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#d1d5db)] hover:border-[#07c160]" @click="loadBroadcastPanel">刷新任务</button>
        </div>

        <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2.5">
            <div class="text-sm font-semibold">1. 圈选目标人群</div>
            <div class="text-[10.5px] text-[var(--app-text-muted,#888)]">客户池（不选=不限）</div>
            <div class="flex flex-wrap gap-2">
              <label v-for="p in poolOptions" :key="p.id" class="inline-flex items-center gap-1 cursor-pointer px-1.5 py-0.5 rounded border border-[var(--app-border,#e5e7eb)]">
                <input v-model="broadcastForm.pools" type="checkbox" :value="p.id" class="accent-[#07c160]" />
                <span>{{ p.label }}</span>
              </label>
            </div>
            <div class="text-[10.5px] text-[var(--app-text-muted,#888)]">意向分层（不选=不限）</div>
            <div class="flex flex-wrap gap-2">
              <label v-for="t in intentOptions" :key="t.id" class="inline-flex items-center gap-1 cursor-pointer px-1.5 py-0.5 rounded border border-[var(--app-border,#e5e7eb)]">
                <input v-model="broadcastForm.intentTiers" type="checkbox" :value="t.id" class="accent-[#07c160]" />
                <span>{{ t.label }}</span>
              </label>
            </div>
            <div class="text-[10.5px] text-[var(--app-text-muted,#888)]">旅途阶段（不选=不限）</div>
            <div class="flex flex-wrap gap-2">
              <label v-for="st in journeyStageOptions" :key="st.id" class="inline-flex items-center gap-1 cursor-pointer px-1.5 py-0.5 rounded border border-[var(--app-border,#e5e7eb)]">
                <input v-model="broadcastForm.stages" type="checkbox" :value="st.id" class="accent-[#07c160]" />
                <span>{{ st.label }}</span>
              </label>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <label class="flex flex-col gap-1">
                <span class="text-[10.5px] text-[var(--app-text-muted,#888)]">任选标签（逗号分隔，匹配人工+AI标签）</span>
                <input v-model="broadcastForm.tagsAny" type="text" placeholder="如：急交房,价格敏感" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
              </label>
              <label class="flex flex-col gap-1">
                <span class="text-[10.5px] text-[var(--app-text-muted,#888)]">必须同时包含全部标签</span>
                <input v-model="broadcastForm.tagsAll" type="text" placeholder="逗号分隔" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
              </label>
            </div>
            <label class="flex flex-col gap-1">
              <span class="text-[10.5px] text-[var(--app-text-muted,#888)]">指定名单 wxid（每行一个；填了则仅从这些联系人筛选）</span>
              <textarea v-model="broadcastForm.usernamesText" rows="2" class="w-full p-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)] resize-y" />
            </label>
            <div class="rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] p-2 flex flex-col gap-1.5">
              <div class="flex items-center justify-between gap-2 flex-wrap">
                <span class="text-[10.5px] text-[var(--app-text-muted,#888)]">指定群聊目标（只读本地群目录，可多选；选中后自动包含群聊）</span>
                <div class="flex items-center gap-1.5">
                  <input
                    v-model="broadcastGroupQuery"
                    type="text"
                    placeholder="搜索群名称 / wxid"
                    class="h-7 w-40 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface,#fff)] text-[10.5px]"
                    @keyup.enter="loadBroadcastGroups"
                  />
                  <button
                    type="button"
                    class="h-7 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface,#fff)] text-[10.5px] hover:border-[#07c160] disabled:opacity-50"
                    :disabled="broadcastGroupLoading"
                    @click="loadBroadcastGroups"
                  >
                    {{ broadcastGroupLoading ? '读取中…' : '搜索群聊' }}
                  </button>
                </div>
              </div>
              <div v-if="broadcastForm.groups.length" class="flex flex-wrap gap-1">
                <span
                  v-for="g in broadcastForm.groups"
                  :key="g.username"
                  class="inline-flex items-center gap-1 max-w-full pl-1.5 pr-1 py-0.5 rounded-full border border-[#07c160]/35 bg-[#07c160]/8 text-[10.5px]"
                  :title="g.username"
                >
                  <span class="px-1 py-0.5 rounded bg-[#07c160]/15 text-[#07c160] text-[9.5px] shrink-0">群聊</span>
                  <span class="truncate max-w-[140px]">{{ g.displayName }}</span>
                  <span class="font-mono text-[9px] text-[var(--app-text-muted,#888)] truncate max-w-[90px]">{{ g.username }}</span>
                  <button
                    type="button"
                    class="w-4 h-4 inline-flex items-center justify-center rounded-full text-rose-600 hover:bg-rose-50 font-bold leading-none"
                    title="移除群聊目标"
                    @click="removeBroadcastGroup(g.username)"
                  >
                    ×
                  </button>
                </span>
              </div>
              <div v-if="broadcastGroupOptions.length" class="max-h-28 overflow-y-auto rounded border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] divide-y divide-[var(--app-border,#f1f5f9)]">
                <button
                  v-for="g in broadcastGroupOptions"
                  :key="g.username"
                  type="button"
                  class="w-full text-left px-2 py-1 flex items-center justify-between gap-2 hover:bg-[#07c160]/8 text-[11px]"
                  @click="toggleBroadcastGroup(g)"
                >
                  <span class="min-w-0 flex items-center gap-1.5">
                    <span class="px-1 py-0.5 rounded bg-[#07c160]/12 text-[#07c160] text-[9.5px] shrink-0">群聊</span>
                    <span class="font-medium truncate">{{ g.displayName || g.username }}</span>
                    <span class="font-mono text-[9.5px] text-[var(--app-text-muted,#888)] truncate">{{ g.username }}</span>
                  </span>
                  <span class="text-[10.5px] shrink-0" :class="isBroadcastGroupSelected(g.username) ? 'text-[#07c160] font-medium' : 'text-[var(--app-text-muted,#888)]'">
                    {{ isBroadcastGroupSelected(g.username) ? '已选 ✓' : '选择' }}
                  </span>
                </button>
              </div>
              <div v-else class="text-[10px] text-[var(--app-text-muted,#888)]">
                {{ broadcastGroupLoading ? '正在读取本地群聊…' : '点击「搜索群聊」读取本地群列表（不选则不限指定群聊）' }}
              </div>
            </div>
            <div class="flex flex-wrap gap-3 pt-1">
              <label class="inline-flex items-center gap-1.5 cursor-pointer"><input v-model="broadcastForm.allow_won" type="checkbox" class="accent-[#07c160]" /><span>允许发给已成交</span></label>
              <label class="inline-flex items-center gap-1.5 cursor-pointer"><input v-model="broadcastForm.allow_invalid" type="checkbox" class="accent-[#07c160]" /><span>允许发给无效/勿扰</span></label>
              <label class="inline-flex items-center gap-1.5 cursor-pointer">
                <input v-model="broadcastForm.include_groups" type="checkbox" class="accent-[#07c160]" :disabled="broadcastForm.groups.length > 0" />
                <span>包含群聊<template v-if="broadcastForm.groups.length">（已指定 {{ broadcastForm.groups.length }} 个群聊，自动包含）</template></span>
              </label>
            </div>
          </section>

          <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2.5">
            <div class="text-sm font-semibold">2. 消息草稿与预览</div>
            <input v-model="broadcastForm.title" type="text" placeholder="任务标题（可选）" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            <label class="flex flex-col gap-1">
              <span class="text-[10.5px] text-[var(--app-text-muted,#888)]">群发文案（支持变量 {displayName} / {shortName}；出现 [待填:价格] 等占位符会自动跳过）</span>
              <textarea v-model="broadcastForm.text" rows="4" placeholder="例如：{displayName}您好，周末给您发一份同小区的新案例。" class="w-full p-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)] resize-y" />
            </label>
            <AttachmentDropField
              v-model="broadcastForm.filesText"
              title="附件（图片 / 视频 / 文件，可选）"
              hint="支持点击选择、拖拽本地文件或手动粘贴绝对路径（每行一个，带不带双引号均可）；生成草稿时写入目标任务。"
              :rows="1"
              :disabled="broadcastBusy"
            />
            <div class="flex flex-wrap items-center gap-3">
              <label class="inline-flex items-center gap-1.5 cursor-pointer"><input v-model="broadcastForm.ai_variant_enabled" type="checkbox" class="accent-[#07c160]" /><span>启用 AI 话术微变体（失败自动回退模板）</span></label>
              <select v-model="broadcastForm.schedule_mode" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]">
                <option value="immediate">立即排期</option>
                <option value="calendar">指定日期时间 / 周期排期</option>
              </select>
              <input v-if="broadcastForm.schedule_mode === 'calendar'" v-model="broadcastForm.scheduledLocal" type="datetime-local" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
              <select v-if="broadcastForm.schedule_mode === 'calendar'" v-model="broadcastForm.recurrence_type" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]">
                <option value="none">一次性（不重复）</option>
                <option value="weekly">每周重复</option>
                <option value="monthly">每月重复</option>
              </select>
            </div>
            <div v-if="broadcastForm.schedule_mode === 'calendar' && broadcastForm.recurrence_type !== 'none'" class="rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] p-2 flex flex-wrap items-center gap-3 text-[11px]">
              <label class="inline-flex items-center gap-1">
                <span>每隔</span>
                <input v-model.number="broadcastForm.recurrence_interval" type="number" min="1" max="12" class="h-7 w-14 px-1.5 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface,#fff)]" />
                <span>{{ broadcastForm.recurrence_type === 'weekly' ? '周' : '个月' }}</span>
              </label>
              <label class="inline-flex items-center gap-1">
                <span>最多重复</span>
                <input v-model.number="broadcastForm.recurrence_max_runs" type="number" min="0" max="365" class="h-7 w-16 px-1.5 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface,#fff)]" />
                <span>次（0=不限）</span>
              </label>
              <label class="inline-flex items-center gap-1">
                <span>截止日期</span>
                <input v-model="broadcastForm.recurrenceUntilLocal" type="date" class="h-7 px-1.5 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface,#fff)]" />
              </label>
              <label class="inline-flex items-center gap-1.5 cursor-pointer">
                <input v-model="broadcastForm.recurrence_auto_confirm" type="checkbox" class="accent-[#07c160]" />
                <span>每期完成后自动确认下期（不勾选则仅生成下期草稿待确认）</span>
              </label>
            </div>
            <div class="text-[10px] leading-relaxed text-[var(--app-text-muted,#888)]">
              AI 微变体使用「设置 → AI 服务 → 按场景分流 → 群发 AI 话术微变体」；超时、报错或空结果自动回退模板，数字/日期/承诺保持不变。
            </div>
            <div v-if="broadcastScheduleHint" class="text-[10.5px] leading-relaxed" :class="broadcastScheduleHintClass">
              {{ broadcastScheduleHint }}
            </div>
            <div class="flex flex-wrap items-center justify-end gap-2 pt-1">
              <button type="button" class="px-3 py-1 rounded-md border border-[var(--app-border,#d1d5db)] hover:border-[#07c160] disabled:opacity-50" :disabled="broadcastBusy" @click="runBroadcastPreview">
                {{ broadcastBusy ? '处理中…' : '生成草稿预览' }}
              </button>
              <button type="button" class="px-3 py-1 rounded-md bg-[#07c160] text-white font-medium disabled:opacity-50" :disabled="broadcastBusy" @click="createBroadcastDraft">
                创建草稿任务（不发送）
              </button>
            </div>
          </section>
        </div>

        <section v-if="broadcastPreview" class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2">
          <div class="flex items-center justify-between gap-2 flex-wrap">
            <div class="text-sm font-semibold">预览结果</div>
            <div class="text-[11px] text-[var(--app-text-muted,#777)]">
              可发送 {{ broadcastPreview.eligibleCount }} 个目标<template v-if="broadcastPreview.targetTypeCounts">（好友 {{ broadcastPreview.targetTypeCounts.friend || 0 }} / 群聊 {{ broadcastPreview.targetTypeCounts.group || 0 }}）</template> · 已跳过 {{ broadcastPreview.skippedCount }} 人 · 预计窗口 {{ formatTs(broadcastPreview.estimatedStartAt) }} ~ {{ formatTs(broadcastPreview.estimatedEndAt) }}<template v-if="broadcastPreview.variantStats && (broadcastPreview.variantStats.ai || broadcastPreview.variantStats.template)"> · AI微变体 {{ broadcastPreview.variantStats.ai || 0 }} / 模板 {{ broadcastPreview.variantStats.template || 0 }}</template>
            </div>
          </div>
          <div class="max-h-64 overflow-y-auto flex flex-col gap-1.5 border-t border-[var(--app-border,#f1f5f9)] pt-2">
            <div v-for="item in broadcastPreview.preview" :key="item.username" class="p-2 rounded-lg bg-[var(--app-surface-subtle,#f8fafc)] border border-[var(--app-border,#eef2f7)]">
              <div class="flex items-center gap-1.5 flex-wrap">
                <span class="px-1.5 py-0.5 rounded text-[10px]" :class="item.type === 'group' ? 'bg-sky-100 text-sky-700' : 'bg-emerald-50 text-emerald-700'">{{ item.type === 'group' ? '群聊' : '好友' }}</span>
                <span class="font-medium">{{ item.displayName }}</span>
                <span class="font-mono text-[10px] text-[var(--app-text-muted,#888)]">{{ item.username }}</span>
                <span v-if="item.intentTier" class="px-1.5 py-0.5 rounded bg-white border border-[var(--app-border,#e5e7eb)] text-[10px]">{{ intentLabel(item.intentTier) }}</span>
                <span class="px-1.5 py-0.5 rounded text-[10px]" :class="item.variantSource === 'ai' ? 'bg-purple-100 text-purple-700' : 'bg-gray-100 text-gray-600'">{{ item.variantSource === 'ai' ? 'AI微变体' : '模板' }}</span>
              </div>
              <div class="mt-1 text-[11.5px] whitespace-pre-wrap">{{ item.renderedText }}</div>
            </div>
            <div v-for="s in broadcastPreview.skipped" :key="s.username + ':' + s.skipReason" class="text-[11px] text-rose-600 px-1">
              已跳过 {{ s.displayName || s.username }}：{{ skipReasonLabel(s.skipReason) }}
            </div>
          </div>
        </section>

        <section v-if="selectedBroadcastJob" class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2.5">
          <div class="flex items-center justify-between gap-2 flex-wrap">
            <div class="text-sm font-semibold">
              草稿确认室：{{ jobTitle(selectedBroadcastJob) }}
              <span class="ml-1.5 px-1.5 py-0.5 rounded bg-[var(--app-surface-subtle,#f3f4f6)] text-[10.5px] font-normal">{{ jobStatusLabel(selectedBroadcastJob.status) }}</span>
            </div>
            <div class="flex items-center gap-2">
              <button type="button" class="px-2 py-0.5 rounded border border-[var(--app-border,#d1d5db)] text-[10.5px] hover:border-[#07c160]" @click="selectedBroadcastJob = null">关闭</button>
              <button v-if="selectedBroadcastJob.status === 'draft'" type="button" class="px-3 py-1 rounded bg-[#07c160] text-white text-[11px] font-medium disabled:opacity-50" :disabled="broadcastBusy" @click="confirmSelectedBroadcast">
                确认并开始排期
              </button>
            </div>
          </div>
          <div v-if="selectedBroadcastJob.status === 'draft'" class="text-[10.5px] text-[var(--app-text-muted,#888)] leading-relaxed">
            待确认草稿 {{ selectedBroadcastJob.runs?.length || 0 }} 条 ·
            <template v-if="selectedBroadcastJob.scheduleMode === 'calendar'">指定排期时间：{{ formatTs(selectedBroadcastJob.config?.scheduled_at || selectedBroadcastJob.nextRunAt) }}（确认后按该时间与随机间隔生成计划时间）</template>
            <template v-else>立即排期：确认后按随机间隔从当前时间起依次生成计划时间</template>
            ；确认时仍会按最新标签与退出门槛二次校验，并剔除已失效目标。
          </div>
          <div v-if="selectedBroadcastJob.status === 'draft'" class="flex flex-col gap-1.5 max-h-72 overflow-y-auto">
            <div v-if="!selectedBroadcastJob.runs.length" class="text-[11px] text-[var(--app-text-muted,#888)] py-2">该草稿没有可发送目标，请调整条件后重新创建。</div>
            <div v-for="r in selectedBroadcastJob.runs" :key="r.id" class="flex items-start gap-2 border-b border-[var(--app-border,#f1f5f9)] py-1.5 last:border-b-0">
              <label class="shrink-0 inline-flex items-center gap-1 cursor-pointer pt-1">
                <input v-model="broadcastExcluded" type="checkbox" :value="r.id" class="accent-rose-600" />
                <span class="text-[10.5px] text-rose-600">剔除</span>
              </label>
              <div class="flex-1 min-w-0">
                <div class="flex items-center gap-1.5 flex-wrap">
                  <span class="px-1.5 py-0.5 rounded text-[10px]" :class="r.target.type === 'group' ? 'bg-sky-100 text-sky-700' : 'bg-emerald-50 text-emerald-700'">{{ r.target.type === 'group' ? '群聊' : '好友' }}</span>
                  <span class="font-medium">{{ r.target.displayName }}</span>
                  <span class="font-mono text-[10px] text-[var(--app-text-muted,#888)]">{{ r.target.username }}</span>
                  <span class="px-1.5 py-0.5 rounded bg-[var(--app-surface-subtle,#f3f4f6)] text-[10px]">{{ runStatusLabel(r.status) }}</span>
                </div>
                <textarea
                  :value="broadcastPreviewEdits[r.id] ?? r.target.renderedText"
                  rows="2"
                  class="mt-1 w-full p-1.5 rounded border border-[var(--app-border,#d1d5db)] bg-white text-[11.5px] resize-y"
                  @input="broadcastPreviewEdits[r.id] = $event.target.value"
                />
              </div>
            </div>
          </div>
          <div v-else class="flex flex-col gap-1.5 max-h-64 overflow-y-auto">
            <div v-for="r in selectedBroadcastJob.runs" :key="r.id" class="flex items-center justify-between gap-2 border-b border-[var(--app-border,#f1f5f9)] py-1 last:border-b-0">
              <div class="min-w-0">
                <span class="px-1.5 py-0.5 rounded text-[10px]" :class="r.target.type === 'group' ? 'bg-sky-100 text-sky-700' : 'bg-emerald-50 text-emerald-700'">{{ r.target.type === 'group' ? '群聊' : '好友' }}</span>
                <span class="ml-1.5 font-medium">{{ r.target.displayName }}</span>
                <span class="ml-1.5 font-mono text-[10px] text-[var(--app-text-muted,#888)]">{{ r.target.username }}</span>
                <span v-if="r.error" class="ml-1.5 text-rose-600 text-[10.5px]">{{ r.error }}</span>
              </div>
              <span class="px-1.5 py-0.5 rounded bg-[var(--app-surface-subtle,#f3f4f6)] text-[10px] shrink-0">{{ runStatusLabel(r.status) }}</span>
            </div>
          </div>
        </section>

        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2.5">
          <div class="text-sm font-semibold">群发与排期任务列表（{{ unifiedBroadcastJobs.length }}）</div>
          <div v-if="!unifiedBroadcastJobs.length" class="text-[11px] text-[var(--app-text-muted,#888)] py-2">暂无群发或排期任务</div>
          <div v-for="j in unifiedBroadcastJobs" :key="j.id" class="rounded-lg border border-[var(--app-border,#e5e7eb)] p-2.5 flex flex-col gap-1.5">
            <div class="flex items-center justify-between gap-2 flex-wrap">
              <div class="flex items-center gap-1.5 flex-wrap">
                <span class="font-medium">{{ jobTitle(j) }}</span>
                <span class="px-1.5 py-0.5 rounded text-[10px]" :class="j.kind === 'calendar_task' ? 'bg-indigo-50 text-indigo-700' : 'bg-gray-100 text-gray-700'">{{ j.kind === 'calendar_task' ? '定时排期' : '立即群发' }}</span>
                <span class="px-1.5 py-0.5 rounded bg-[var(--app-surface-subtle,#f3f4f6)] text-[10px]">{{ jobStatusLabel(j.status) }}</span>
                <span v-if="j.config?.recurrence_type && j.config.recurrence_type !== 'none'" class="px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700 text-[10px]">
                  每{{ j.config.recurrence_interval || 1 }}{{ j.config.recurrence_type === 'weekly' ? '周' : '月' }} · 第{{ j.config.occurrence_index || 1 }}期{{ j.config.recurrence_auto_confirm ? ' · 自动确认' : ' · 下期草稿' }}
                </span>
                <span v-if="j.config?.files?.length" class="px-1.5 py-0.5 rounded bg-sky-50 text-sky-700 text-[10px]">附件 {{ j.config.files.length }}</span>
                <span v-if="j.config?.ai_variant_enabled" class="px-1.5 py-0.5 rounded bg-purple-50 text-purple-700 text-[10px]">AI微变体</span>
                <span v-if="j.pausedReason" class="text-rose-600 text-[10.5px]">{{ j.pausedReason }}</span>
              </div>
              <div class="flex items-center gap-1.5 flex-wrap">
                <button type="button" class="px-2 py-0.5 rounded border border-[var(--app-border,#d1d5db)] text-[10.5px] hover:border-[#07c160]" @click="loadJobDetail(j.id)">查看</button>
                <button v-if="j.status === 'draft'" type="button" class="px-2 py-0.5 rounded bg-[#07c160] text-white text-[10.5px]" @click="confirmJob(j)">确认排期</button>
                <button v-if="['active','running'].includes(j.status)" type="button" class="px-2 py-0.5 rounded border border-[var(--app-border,#d1d5db)] text-[10.5px]" @click="jobAction(j, 'pause')">暂停</button>
                <button v-if="j.status === 'paused'" type="button" class="px-2 py-0.5 rounded border border-[var(--app-border,#d1d5db)] text-[10.5px]" @click="jobAction(j, 'resume')">恢复</button>
                <button v-if="['draft','active','running','paused'].includes(j.status)" type="button" class="px-2 py-0.5 rounded border border-rose-200 text-rose-600 text-[10.5px]" @click="jobAction(j, 'cancel')">取消</button>
                <button v-if="['draft','cancelled','completed'].includes(j.status)" type="button" class="px-2 py-0.5 rounded border border-rose-200 text-rose-600 text-[10.5px]" @click="jobAction(j, 'delete')">删除</button>
              </div>
            </div>
            <div class="text-[10.5px] text-[var(--app-text-muted,#888)]">
              <span v-if="j.config?.scheduled_at">排期 {{ formatTs(j.config.scheduled_at) }} · </span>进度 {{ progressText(j) }} · 跳过 {{ j.progress.skipped }} · 失败 {{ j.progress.failed }} · 结果未知 {{ j.progress.outcomeUnknown }}
            </div>
          </div>
        </section>
      </div>

      <!-- ==================== 7. T+N 旅程与分支规则（收纳于后台设置） ==================== -->
      <div v-else-if="activeTab === 'settings' && settingsSubTab === 'journey'" class="max-w-5xl mx-auto flex flex-col gap-4 pb-8 text-xs">
        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-3">
          <div class="flex items-start justify-between gap-2 flex-wrap">
            <div>
              <div class="text-sm font-semibold">T+N 相对时间旅程自动执行（默认关闭）</div>
              <p class="text-[11px] text-[var(--app-text-muted,#777)] mt-1 leading-relaxed">
                按客户进入当前阶段的时间 + 旅途 SOP 的 dayOffset 计算到期；人工接管 / 已成交 / 无效勿扰 / 硬隔离池 / 静默冷却会自动退出并取消排队任务。
                draft = 逐条草稿审批；auto = 随机延迟自动发送（仍走统一动作网关、防风控与键鼠空闲避让）。
              </p>
            </div>
            <div class="flex items-center gap-2 shrink-0">
              <label class="inline-flex items-center gap-1.5 cursor-pointer select-none px-2.5 py-1 rounded-lg border" :class="journeyCfg.enabled ? 'border-[#07c160] bg-[#07c160]/10 text-[#07c160] font-medium' : 'border-[var(--app-border,#d1d5db)] text-[var(--app-text-secondary,#555)]'">
                <input v-model="journeyCfg.enabled" type="checkbox" class="accent-[#07c160]" />
                <span>{{ journeyCfg.enabled ? '已开启旅程扫描' : '未开启（点此开启）' }}</span>
              </label>
              <button type="button" class="px-3 py-1 rounded-md bg-[#07c160] text-white font-medium disabled:opacity-50" :disabled="journeyBusy" @click="saveJourneyCfg">保存配置</button>
            </div>
          </div>
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <label class="flex flex-col gap-1">
              <span class="text-[10.5px] text-[var(--app-text-muted,#888)]">自动发延迟最小（秒）</span>
              <input v-model.number="journeyCfg.delay_min_seconds" type="number" min="1" max="120" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[10.5px] text-[var(--app-text-muted,#888)]">自动发延迟最大（秒）</span>
              <input v-model.number="journeyCfg.delay_max_seconds" type="number" min="1" max="300" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="sm:col-span-2 inline-flex items-center gap-1.5 cursor-pointer pt-5">
              <input v-model="journeyCfg.auto_enroll_new_friends" type="checkbox" class="accent-[#07c160]" />
              <span>新好友自动建档并入旅程（只生成 T+0 草稿）</span>
            </label>
          </div>
          <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2">
            <label v-for="st in journeyStageOptions" :key="st.id" class="flex flex-col gap-1">
              <span class="text-[10.5px] text-[var(--app-text-muted,#888)]">{{ st.label }}</span>
              <select v-model="journeyCfg.stage_modes[st.id]" class="h-8 px-1.5 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]">
                <option value="off">off 关闭</option>
                <option value="draft">draft 草稿确认</option>
                <option value="auto">auto 自动发</option>
              </select>
            </label>
          </div>
          <div class="border-t border-[var(--app-border,#f1f5f9)] pt-2.5 flex flex-col gap-2">
            <div class="flex items-center justify-between gap-2 flex-wrap">
              <div>
                <div class="text-xs font-semibold">条件分支规则（按意向分层 / 是否回复自动跳转 SOP 阶段）</div>
                <div class="text-[10.5px] text-[var(--app-text-muted,#888)] mt-0.5">
                  退出门槛（已成交 / 无效勿扰 / 人工接管 / 硬隔离池）始终优先；默认「仅建议」不自动改阶段，改为「自动跳转」并保存后将在旅程扫描时执行并取消旧阶段未发条目。
                </div>
              </div>
              <div class="flex items-center gap-1.5 shrink-0">
                <button type="button" class="px-2 py-0.5 rounded border border-[var(--app-border,#d1d5db)] text-[10.5px] hover:border-[#07c160]" @click="addRecommendedBranchRules">一键添加推荐规则</button>
                <button type="button" class="px-2 py-0.5 rounded border border-[#07c160]/40 text-[#07c160] text-[10.5px] hover:bg-[#07c160]/8" @click="addJourneyBranchRule">+ 新增分支</button>
              </div>
            </div>
            <div v-if="!journeyCfg.branch_rules.length" class="text-[10.5px] text-[var(--app-text-muted,#888)]">
              暂未配置条件分支规则（线性按 T+N 推进）；可点击「一键添加推荐规则」快速体验。
            </div>
            <div v-for="(br, bIdx) in journeyCfg.branch_rules" :key="br.id || bIdx" class="rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] p-2 flex flex-col gap-1.5">
              <div class="flex items-center justify-between gap-2 flex-wrap">
                <div class="flex items-center gap-2 flex-1 min-w-[180px]">
                  <input v-model="br.enabled" type="checkbox" class="accent-[#07c160]" title="启用此分支规则" />
                  <input v-model="br.name" type="text" placeholder="规则名称（如：破冰高意向快进）" class="h-7 flex-1 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface,#fff)] text-[11px]" />
                </div>
                <div class="flex items-center gap-1.5 shrink-0">
                  <select v-model="br.mode" class="h-7 px-1.5 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface,#fff)] text-[10.5px]">
                    <option value="suggest">仅建议（不改阶段）</option>
                    <option value="apply">自动跳转阶段</option>
                  </select>
                  <button type="button" class="px-2 py-0.5 rounded border border-rose-200 text-rose-600 text-[10.5px] hover:bg-rose-50" @click="removeJourneyBranchRule(bIdx)">删除</button>
                </div>
              </div>
              <div class="grid grid-cols-1 sm:grid-cols-4 gap-1.5 items-center text-[11px]">
                <select v-model="br.from_stage" class="h-7 px-1.5 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface,#fff)]">
                  <option value="*">任意阶段</option>
                  <option v-for="st in journeyStageOptions" :key="st.id" :value="st.id">当前：{{ st.label }}</option>
                </select>
                <select v-model="br.condition" class="h-7 px-1.5 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface,#fff)]">
                  <option value="intent_tier_in">意向分层命中</option>
                  <option value="replied_after_enter">进入阶段后已回复</option>
                  <option value="no_reply_days">连续 N 天无回复</option>
                </select>
                <div v-if="br.condition === 'intent_tier_in'" class="flex flex-wrap gap-1">
                  <label v-for="t in intentOptions.slice(0, 3)" :key="t.id" class="inline-flex items-center gap-0.5 cursor-pointer text-[10px]">
                    <input v-model="br.condition_tiers" type="checkbox" :value="t.id" class="accent-[#07c160]" />
                    <span>{{ t.label.slice(0, 2) }}</span>
                  </label>
                </div>
                <label v-else-if="br.condition === 'no_reply_days'" class="inline-flex items-center gap-1 text-[10.5px]">
                  <span>满</span>
                  <input v-model.number="br.condition_days" type="number" min="1" max="180" class="h-7 w-14 px-1.5 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface,#fff)]" />
                  <span>天无回复</span>
                </label>
                <span v-else class="text-[10.5px] text-[var(--app-text-muted,#888)]">只读实时库检测回复</span>
                <select v-model="br.to_stage" class="h-7 px-1.5 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface,#fff)]">
                  <option v-for="st in journeyStageOptions" :key="st.id" :value="st.id">跳至 → {{ st.label }}</option>
                </select>
              </div>
            </div>
          </div>
          <div class="flex items-center justify-between gap-2 flex-wrap pt-1">
            <div class="text-[10.5px] text-[var(--app-text-muted,#888)]">
              调度器：{{ schedulerStatus?.running ? '运行中' : '未检测到（后端启动后自动运行）' }}<span v-if="journeyJob"> · 旅程任务状态：{{ jobStatusLabel(journeyJob.status) }}</span>
            </div>
            <div class="flex items-center gap-1.5">
              <button v-if="journeyJob && journeyJob.status === 'paused'" type="button" class="px-3 py-1 rounded-md border border-amber-300 text-amber-700 hover:bg-amber-50" @click="jobAction(journeyJob, 'resume')">
                恢复旅程任务{{ journeyJob.pausedReason ? '（' + journeyJob.pausedReason + '）' : '' }}
              </button>
              <button type="button" class="px-3 py-1 rounded-md border border-[var(--app-border,#d1d5db)] hover:border-[#07c160] disabled:opacity-50" :disabled="journeyBusy" @click="runJourneyScan">
                {{ journeyBusy ? '扫描中…' : '立即扫描一轮 T+N' }}
              </button>
            </div>
          </div>
        </section>

        <section v-if="journeyBranchMatches.length" class="rounded-xl border border-indigo-200 bg-indigo-50/40 p-4 flex flex-col gap-2">
          <div class="text-sm font-semibold text-indigo-900">命中条件分支预览（{{ journeyBranchMatches.length }}）</div>
          <div v-for="m in journeyBranchMatches" :key="m.username + ':' + m.ruleId" class="flex items-center justify-between gap-2 border-b border-indigo-100 py-1.5 last:border-b-0">
            <div class="min-w-0">
              <div class="font-medium truncate">{{ m.displayName }} · {{ stageLabel(m.fromStage) }} → {{ stageLabel(m.toStage) }}</div>
              <div class="text-[10.5px] text-indigo-800/80 truncate">{{ m.ruleName }}（{{ m.detail }}）</div>
            </div>
            <span class="px-1.5 py-0.5 rounded text-[10px] shrink-0" :class="m.mode === 'apply' ? 'bg-indigo-600 text-white' : 'bg-white border border-indigo-200 text-indigo-700'">
              {{ m.mode === 'apply' ? '扫描将自动跳转' : '仅建议' }}
            </span>
          </div>
        </section>

        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2">
          <div class="text-sm font-semibold">到期 T+N 任务预览（{{ journeyTasks.length }}）</div>
          <div v-if="!journeyTasks.length" class="text-[11px] text-[var(--app-text-muted,#888)] py-2">暂无到期任务</div>
          <div v-for="t in journeyTasks" :key="t.runKey" class="flex items-center justify-between gap-2 border-b border-[var(--app-border,#f1f5f9)] py-1.5 last:border-b-0">
            <div class="min-w-0">
              <div class="font-medium truncate">{{ t.displayName }} · {{ stageLabel(t.journeyStage) }} · {{ t.stepTitle }}（D+{{ t.dayOffset }}<span v-if="t.overdueDays"> · 逾期 {{ t.overdueDays }} 天</span>）</div>
              <div class="text-[10.5px] text-[var(--app-text-muted,#888)] truncate">{{ t.renderedText }}</div>
            </div>
            <div class="flex items-center gap-1.5 shrink-0">
              <span class="px-1.5 py-0.5 rounded bg-[var(--app-surface-subtle,#f3f4f6)] text-[10px]">{{ t.mode }}</span>
              <span class="px-1.5 py-0.5 rounded text-[10px]" :class="t.action === 'exit' ? 'bg-rose-100 text-rose-700' : 'bg-emerald-50 text-emerald-700'">
                {{ journeyActionLabel(t.action) }}{{ t.exitReason ? '：' + skipReasonLabel(t.exitReason) : '' }}
              </span>
            </div>
          </div>
        </section>

        <div class="flex items-center justify-between gap-2 rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] px-4 py-2.5 flex-wrap">
          <span class="text-[var(--app-text-secondary,#555)]">
            待确认旅程草稿（{{ pendingJourneyRuns.length }}）已汇流至「📥 待审与接管」；定时与周期性自然日历排期已合并至「📣 群发与排期」。
          </span>
          <div class="flex items-center gap-2">
            <button type="button" class="px-2.5 py-1 rounded-md border border-[#07c160]/40 text-[#07c160] hover:bg-[#07c160]/8" @click="switchTab('inbox')">待审与接管 →</button>
            <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#d1d5db)] hover:border-[#07c160]" @click="switchTab('broadcast')">群发与排期 →</button>
          </div>
        </div>
      </div>

      <!-- ==================== 8. 群目录与能力清单（收纳于后台设置） ==================== -->
      <div v-else-if="activeTab === 'settings' && settingsSubTab === 'actions'" class="max-w-5xl mx-auto flex flex-col gap-4 pb-8 text-xs">
        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2.5">
          <div class="flex items-start justify-between gap-2 flex-wrap">
            <div>
              <div class="text-sm font-semibold">微信动作能力清单（零 Hook 边界）</div>
              <p class="text-[11px] text-[var(--app-text-muted,#777)] mt-1 leading-relaxed">
                消息类型统一走动作网关（剪贴板 / CF_HDROP + 顶栏 OCR 校验 + 回读）；群聊与联系人只读读取本地实时库；右键菜单/协议类动作不自动化，避免误触与封号风险。
              </p>
            </div>
            <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#d1d5db)] hover:border-[#07c160]" @click="loadActionCapabilities">刷新能力清单</button>
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
            <div v-for="c in actionCapabilities" :key="c.id" class="p-2 rounded-lg border border-[var(--app-border,#eef2f7)] bg-[var(--app-surface-subtle,#f8fafc)] flex flex-col gap-1">
              <div class="flex items-center justify-between gap-1">
                <span class="font-medium">{{ c.label }}</span>
                <span class="px-1.5 py-0.5 rounded text-[10px] shrink-0" :class="capBadgeClass(c.status)">{{ capStatusLabel(c.status) }}</span>
              </div>
              <div class="text-[10.5px] text-[var(--app-text-muted,#888)] leading-relaxed">{{ c.detail }}</div>
            </div>
          </div>
        </section>

        <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2.5">
            <div class="text-sm font-semibold">群聊与群成员（只读）</div>
            <div class="flex gap-2">
              <input v-model="directoryQuery" type="text" placeholder="搜索群名称 / wxid" class="flex-1 h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" @keyup.enter="loadDirectoryGroups" />
              <button type="button" class="px-3 py-1 rounded bg-[#07c160] text-white font-medium" @click="loadDirectoryGroups">读取群聊</button>
            </div>
            <div v-if="directoryGroups.length" class="max-h-52 overflow-y-auto flex flex-col gap-1">
              <div v-for="g in directoryGroups" :key="g.username" class="flex items-center justify-between gap-2 border-b border-[var(--app-border,#f1f5f9)] py-1.5 last:border-b-0">
                <div class="min-w-0">
                  <div class="font-medium truncate">{{ g.displayName }}</div>
                  <div class="font-mono text-[10px] text-[var(--app-text-muted,#888)] truncate">{{ g.username }}</div>
                </div>
                <div class="flex items-center gap-1.5 shrink-0">
                  <button type="button" class="px-2 py-0.5 rounded border border-[var(--app-border,#d1d5db)] text-[10.5px] hover:border-[#07c160]" @click="loadGroupMembers(g)">查看成员</button>
                  <button type="button" class="px-2 py-0.5 rounded border border-[#07c160]/40 text-[#07c160] text-[10.5px]" @click="fillGroupTargetForSend(g)">填入直发</button>
                </div>
              </div>
            </div>
            <div v-else class="text-[11px] text-[var(--app-text-muted,#888)] py-1">点击「读取群聊」加载本地实时群列表</div>
            <div v-if="selectedGroup" class="border-t border-[var(--app-border,#f1f5f9)] pt-2 flex flex-col gap-2">
              <div class="flex items-center justify-between gap-2 flex-wrap">
                <div class="font-medium">{{ selectedGroup.displayName }}（{{ groupMembers.length }} 人）</div>
                <div class="flex items-center gap-1.5">
                  <button type="button" class="px-2 py-0.5 rounded border border-[var(--app-border,#d1d5db)] text-[10.5px] hover:border-[#07c160]" @click="loadGroupMembers(selectedGroup)">刷新成员</button>
                  <button type="button" class="px-2 py-0.5 rounded border border-[var(--app-border,#d1d5db)] text-[10.5px] hover:border-[#07c160]" :disabled="!groupMembers.length" @click="copyGroupMembers">复制成员名单</button>
                </div>
              </div>
              <div v-if="selectedGroupInfo" class="rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] p-2 flex flex-col gap-1 text-[11px]">
                <div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-[var(--app-text-secondary,#555)]">
                  <span>群主：{{ selectedGroupInfo.ownerDisplayName || selectedGroupInfo.ownerUsername || '未读到' }}</span>
                  <span>本地成员数：{{ selectedGroupInfo.memberCount ?? groupMembers.length }}</span>
                  <span v-if="selectedGroupInfo.source" class="text-[10px] text-[var(--app-text-muted,#888)]">来源：{{ selectedGroupInfo.source }}</span>
                </div>
                <div v-if="selectedGroupInfo.announcement" class="flex items-start justify-between gap-2">
                  <div class="whitespace-pre-wrap break-words max-h-20 overflow-y-auto text-[var(--app-text-secondary,#555)]">群公告：{{ selectedGroupInfo.announcement }}</div>
                  <button type="button" class="px-2 py-0.5 rounded border border-[var(--app-border,#d1d5db)] text-[10.5px] shrink-0 hover:border-[#07c160]" @click="copyGroupAnnouncement">复制公告</button>
                </div>
                <div v-else class="text-[var(--app-text-muted,#888)]">群公告：无</div>
                <div v-if="selectedGroupInfo.message" class="text-amber-600">{{ selectedGroupInfo.message }}</div>
              </div>
              <div class="max-h-44 overflow-y-auto flex flex-wrap gap-1.5">
                <span v-for="m in groupMembers" :key="m.username" class="px-1.5 py-0.5 rounded bg-[var(--app-surface-subtle,#f3f4f6)] border border-[var(--app-border,#eee)] text-[11px]" :title="m.username">{{ m.displayName }}</span>
              </div>
            </div>
          </section>

          <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2.5">
            <div class="text-sm font-semibold">联系人只读查找（手机号 / 微信号 / 备注 / 昵称）</div>
            <div class="flex gap-2">
              <input v-model="contactLookupQuery" type="text" placeholder="输入手机号 / wxid / 备注 / 昵称" class="flex-1 h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" @keyup.enter="searchDirectoryContactsNow" />
              <button type="button" class="px-3 py-1 rounded bg-[#07c160] text-white font-medium" @click="searchDirectoryContactsNow">查找</button>
            </div>
            <div v-if="!contactLookupResults.length" class="text-[11px] text-[var(--app-text-muted,#888)] py-1">未搜索或暂无匹配联系人</div>
            <div class="max-h-64 overflow-y-auto flex flex-col gap-1">
              <div v-for="c in contactLookupResults" :key="c.username" class="flex items-center justify-between gap-2 border-b border-[var(--app-border,#f1f5f9)] py-1.5 last:border-b-0">
                <div class="min-w-0">
                  <div class="font-medium truncate">{{ c.displayName }}<span class="ml-1 text-[10px] font-normal text-[var(--app-text-muted,#888)]">{{ contactTypeLabel(c.type) }}</span></div>
                  <div class="font-mono text-[10px] text-[var(--app-text-muted,#888)] truncate">{{ c.username }}<span v-if="c.alias"> · {{ c.alias }}</span></div>
                </div>
                <button type="button" class="px-2 py-0.5 rounded border border-[#07c160]/40 text-[#07c160] text-[10.5px] shrink-0 hover:bg-[#07c160]/8" @click="fillContactForSend(c)">填入直发目标</button>
              </div>
            </div>
          </section>
        </div>

        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-3">
          <div class="flex items-start justify-between gap-2 flex-wrap">
            <div>
              <div class="text-sm font-semibold">自动通过好友请求（OCR 页面守护）</div>
              <p class="text-[11px] text-[var(--app-text-muted,#777)] mt-1 leading-relaxed">
                零 Hook 下需让微信停留在「通讯录 → 新的朋友」页面：扫描只读识别「接受 / 通过验证」按钮；人工确认后才点击。开启自动处理后由调度器按间隔 + 键鼠空闲闸门自动处理（默认关闭）。
              </p>
            </div>
            <label class="inline-flex items-center gap-1.5 cursor-pointer select-none px-2.5 py-1 rounded-lg border" :class="friendAutoCfg.enabled ? 'border-[#07c160] bg-[#07c160]/10 text-[#07c160] font-medium' : 'border-[var(--app-border,#d1d5db)] text-[var(--app-text-secondary,#555)]'">
              <input v-model="friendAutoCfg.enabled" type="checkbox" class="accent-[#07c160]" />
              <span>{{ friendAutoCfg.enabled ? '已开启页面守护自动通过' : '未开启自动处理' }}</span>
            </label>
          </div>
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <label class="flex flex-col gap-1">
              <span class="text-[10.5px] text-[var(--app-text-muted,#888)]">扫描间隔（秒）</span>
              <input v-model.number="friendAutoCfg.interval_seconds" type="number" min="5" max="600" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[10.5px] text-[var(--app-text-muted,#888)]">每轮最多通过</span>
              <input v-model.number="friendAutoCfg.max_per_round" type="number" min="1" max="10" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[10.5px] text-[var(--app-text-muted,#888)]">键鼠空闲闸门（秒）</span>
              <input v-model.number="friendAutoCfg.idle_seconds" type="number" min="0" max="300" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <div class="flex items-end">
              <button type="button" class="w-full h-8 rounded bg-[#07c160] text-white font-medium disabled:opacity-50" :disabled="friendBusy" @click="saveFriendAutoCfg">保存好友自动配置</button>
            </div>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <button type="button" class="px-3 py-1 rounded-md border border-[var(--app-border,#d1d5db)] hover:border-[#07c160] disabled:opacity-50" :disabled="friendBusy" @click="scanFriendNow">
              {{ friendBusy ? '处理中…' : '扫描当前页面（不点击）' }}
            </button>
            <button type="button" class="px-3 py-1 rounded-md bg-[#07c160] text-white font-medium disabled:opacity-50" :disabled="friendBusy || !friendScan?.candidateCount" @click="acceptFriendNow">
              确认通过候选（最多 {{ Math.min(10, friendAutoCfg.max_per_round || 3) }} 条）
            </button>
            <span v-if="friendScan" class="text-[11px]" :class="friendScan.onFriendRequestsPage ? 'text-emerald-700' : 'text-amber-700'">
              {{ friendScan.onFriendRequestsPage ? `已识别 ${friendScan.candidateCount || 0} 条待通过请求` : (friendScan.hint || friendScan.reason || '未检测到好友请求页') }}
            </span>
          </div>
          <div v-if="friendScan?.candidates?.length" class="border-t border-[var(--app-border,#f1f5f9)] pt-2 flex flex-col gap-1.5">
            <div v-for="(c, idx) in friendScan.candidates" :key="idx" class="flex items-center justify-between gap-2 p-2 rounded-lg bg-[var(--app-surface-subtle,#f8fafc)] border border-[var(--app-border,#eef2f7)]">
              <div class="min-w-0">
                <div class="font-medium truncate">{{ c.contextText || '未知请求人' }}</div>
                <div class="text-[10.5px] text-[var(--app-text-muted,#888)]">按钮：{{ c.buttonText }} · 坐标 {{ (c.point || []).join(',') }}</div>
              </div>
              <span class="px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700 text-[10px] shrink-0">待通过</span>
            </div>
          </div>
          <div v-if="friendAcceptResult?.secondaryDialogDetected" class="p-2 rounded-lg bg-amber-50 border border-amber-200 text-[11px] text-amber-800 leading-relaxed">
            检测到微信原生「通过朋友验证」二次确认弹窗<template v-if="friendAcceptResult.secondaryDialogText">（{{ friendAcceptResult.secondaryDialogText }}）</template>，已停止自动点击防止误触。请到微信窗口人工确认后再继续。
          </div>
          <div v-if="friendAcceptResult" class="text-[11px] text-[var(--app-text-muted,#777)]">
            上次执行：通过 {{ friendAcceptResult.acceptedCount || 0 }} 条<template v-if="friendAcceptResult.enrolled?.length"> · 自动建档并入旅程 {{ friendAcceptResult.enrolled.length }} 位</template><span v-if="friendAcceptResult.hint"> · {{ friendAcceptResult.hint }}</span>
          </div>
        </section>
      </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onActivated, onBeforeUnmount, onMounted, ref, watch } from 'vue'
defineOptions({ name: 'AutomationPage' })
import { storeToRefs } from 'pinia'
import AttachmentDropField from '~/components/automation/AttachmentDropField.vue'
import { useApi } from '~/composables/useApi'
import { useChatAccountsStore } from '~/stores/chatAccounts'
import { inferAttachmentMessageType, parseAttachmentPaths } from '~/utils/attachmentFiles'

useHead({ title: '自动化中心 - 微信数据分析工具' })

const route = useRoute()
const api = useApi()
const chatAccounts = useChatAccountsStore()
const { selectedAccount } = storeToRefs(chatAccounts)

const tabs = [
  { id: 'inbox', label: '📥 待审与接管' },
  { id: 'ai', label: '🤖 AI 自动回复' },
  { id: 'broadcast', label: '📣 群发与排期' },
  { id: 'settings', label: '⚙️ 旅程与后台设置' },
]
const settingsSubTabs = [
  { id: 'journey', label: '🧭 T+N 旅程与分支规则' },
  { id: 'governor', label: '🛡️ 执行器与防风控' },
  { id: 'send', label: '🚀 单发调试' },
  { id: 'outbox', label: '📒 动作账本' },
  { id: 'actions', label: '🧩 群目录与能力清单' },
  { id: 'insights', label: '👥 联系人变化' },
]
const SETTINGS_SUB_IDS = new Set(settingsSubTabs.map((s) => s.id))

const adapterModes = [
  { id: 'clipboard_only', label: '仅复制模式', tag: '零触碰', badgeClass: 'bg-gray-100 text-gray-600', desc: '只把内容写入系统剪贴板，完全不碰微信窗口，最安全的兜底模式。' },
  { id: 'win_direct_ocr', label: '4.2.1.11 免 UIA 直发', tag: '主力推荐', badgeClass: 'bg-[#07c160]/15 text-[#07c160]', desc: 'PID/HWND 激活 → Ctrl+F → WinRT OCR 点击本地结果 → 顶栏 OCR 校验 → CF_HDROP / 文本粘贴 → 实时库回读验真。' },
  { id: 'wecom_api', label: '企微 / 外部 Bridge', tag: '零风控插槽', badgeClass: 'bg-blue-100 text-blue-700', desc: '预留标准 HTTP 发送插槽，后续高频群发/自动通过好友可切企业微信官方 API。' },
]

const activeTab = ref('inbox')
const settingsSubTab = ref('journey')
const loading = ref(false)
const saving = ref(false)
const calibrating = ref(false)
const sending = ref(false)
const refreshingInsights = ref(false)
const notice = ref('')
const errorMsg = ref('')

const cfg = ref({
  adapter_mode: 'win_direct_ocr',
  bound_pid: 0,
  bound_hwnd: 0,
  idle_yield_enabled: true,
  idle_seconds: 5,
  interval_min_seconds: 20,
  interval_max_seconds: 60,
  rest_every_n: 18,
  rest_min_seconds: 180,
  rest_max_seconds: 300,
  per_chat_hourly: 6,
  per_chat_daily: 30,
  per_account_daily: 80,
  quiet_hours_enabled: true,
  quiet_start: '22:30',
  quiet_end: '08:00',
  failure_pause_threshold: 3,
  active_conversation_skip_enabled: true,
  active_conversation_skip_minutes: 120,
  readback_timeout_seconds: 6,
  ai_micro_variant_enabled: true,
  wecom_api_base_url: '',
  wecom_api_token: '',
})
const accountState = ref({ consecutiveFailures: 0, circuitOpen: false, circuitReason: '' })
const windows = ref([])
const ocrPreview = ref(null)

const sendForm = ref({
  target_username: 'filehelper',
  search_key: '文件传输助手',
  expect_title: '文件传输助手',
  text: '',
  filesText: '',
  manual: true,
  bypass_quiet: true,
  message_type: 'text',
  mentionNamesText: '',
  quoted_text: '',
  quoted_sender: '',
})
const lastSendResult = ref(null)
const sendTargetQuery = ref('文件传输助手')
const sendTargetOptions = ref([])
const sendTargetSelected = ref({ username: 'filehelper', displayName: '文件传输助手', type: 'system' })
const sendTargetLoading = ref(false)
const sendTargetDropdownOpen = ref(false)
let sendTargetSearchTimer = null
let sendTargetSearchSeq = 0

const outboxItems = ref([])
const outboxTotal = ref(0)

// Phase 2: 1v1 AI 自动回复 & 自动分层标签状态
const aiCfg = ref({
  enabled: false,
  quiet_seconds: 8,
  countdown_seconds: 20,
  delay_min_seconds: 5,
  delay_max_seconds: 20,
  human_delay_enabled: true,
  default_mode: 'draft',
  tier_mode_map: {
    A_high: 'draft',
    B_following: 'countdown',
    C_observing: 'draft',
    won: 'draft',
    invalid: 'off',
    default: 'draft',
  },
  include_groups: false,
  auto_tag_enabled: false,
  auto_tag_quiet_seconds: 60,
  knowledge_base_id: '',
  crm_contacts_only: true,
})
const knowledgeBases = ref([])
const takeovers = ref([])
const contactSettings = ref({})
const autoReplyEvents = ref([])
const eventEdits = ref({})
const eventFilter = ref('')
const savingAi = ref(false)
const processingAi = ref(false)
const actionBusyId = ref('')
const contactOverrideForm = ref({ username: '', mode: 'inherit', enabled: true })

// Phase 3: 分层群发 / T+N 旅程 / 自然日历排期
const poolOptions = [
  { id: 'nurture', label: '培育池' },
  { id: 'activate', label: '激活池' },
  { id: 'repurchase', label: '复购池' },
  { id: 'care', label: '关怀池' },
  { id: 'long_term', label: '长期跟进池' },
  { id: 'dnd', label: '勿扰池（默认跳过）' },
  { id: 'acquaintance', label: '熟人池（默认跳过）' },
]
const intentOptions = [
  { id: 'A_high', label: 'A类高意向' },
  { id: 'B_following', label: 'B类跟进中' },
  { id: 'C_observing', label: 'C类观望' },
  { id: 'won', label: 'D已成交' },
  { id: 'invalid', label: 'E无效/勿扰' },
]
const journeyStageOptions = [
  { id: 'new_icebreak', label: '新加破冰' },
  { id: 'diagnose', label: '需求诊断' },
  { id: 'quoted', label: '方案报价' },
  { id: 'closing', label: '临门成交' },
  { id: 'won', label: '已成交复购' },
  { id: 'dormant', label: '沉默待激活' },
]

const broadcastForm = ref({
  title: '',
  text: '',
  filesText: '',
  ai_variant_enabled: false,
  schedule_mode: 'immediate',
  scheduledLocal: '',
  recurrence_type: 'none',
  recurrence_interval: 1,
  recurrence_max_runs: 0,
  recurrenceUntilLocal: '',
  recurrence_auto_confirm: false,
  pools: [],
  intentTiers: [],
  stages: [],
  tagsAny: '',
  tagsAll: '',
  usernamesText: '',
  groups: [],
  include_groups: false,
  allow_won: false,
  allow_invalid: false,
})
const broadcastPreview = ref(null)
const broadcastPreviewEdits = ref({})
const broadcastExcluded = ref([])
const broadcastJobs = ref([])
const selectedBroadcastJob = ref(null)
const broadcastBusy = ref(false)
const broadcastGroupQuery = ref('')
const broadcastGroupOptions = ref([])
const broadcastGroupLoading = ref(false)

const journeyCfg = ref({
  enabled: false,
  auto_enroll_new_friends: false,
  delay_min_seconds: 5,
  delay_max_seconds: 20,
  stage_modes: {
    new_icebreak: 'draft',
    diagnose: 'draft',
    quoted: 'draft',
    closing: 'draft',
    won: 'draft',
    dormant: 'draft',
  },
  branch_rules: [],
})
const journeyJob = ref(null)
const journeyTasks = ref([])
const journeyBranchMatches = ref([])
const journeyRunEdits = ref({})
const journeyBusy = ref(false)
const calendarForm = ref({
  title: '',
  text: '',
  filesText: '',
  scheduledLocal: '',
  usernamesText: '',
  groups: [],
  ai_variant_enabled: false,
  recurrence_type: 'none',
  recurrence_interval: 1,
  recurrence_max_runs: 0,
  recurrenceUntilLocal: '',
  recurrence_auto_confirm: false,
})
const calendarGroupQuery = ref('')
const calendarGroupOptions = ref([])
const calendarGroupLoading = ref(false)
const calendarPreview = ref(null)
const calendarTasks = ref([])
const schedulerStatus = ref(null)
const jobActionBusyId = ref('')
const pendingJourneyRuns = computed(() => (journeyJob.value?.runs || []).filter((r) => r.status === 'pending_approval'))
const inboxAiPendingCount = computed(
  () => (autoReplyEvents.value || []).filter((ev) => ['pending_approval', 'countdown', 'auto_queued'].includes(ev.status)).length
)
const inboxPendingCount = computed(
  () => inboxAiPendingCount.value + pendingJourneyRuns.value.length + (takeovers.value?.length || 0) + (accountState.value.circuitOpen ? 1 : 0)
)
const unifiedBroadcastJobs = computed(() => {
  const seen = new Set()
  const list = []
  for (const j of [...(broadcastJobs.value || []), ...(calendarTasks.value || [])]) {
    if (!j?.id || seen.has(j.id)) continue
    seen.add(j.id)
    list.push(j)
  }
  return list.sort((a, b) => Number(b.createdAt || 0) - Number(a.createdAt || 0))
})

const intentLabel = (id) => intentOptions.find((x) => x.id === id)?.label || id || '未分层'
const stageLabel = (id) => journeyStageOptions.find((x) => x.id === id)?.label || id || '—'
const jobStatusLabel = (s) => ({ draft: '草稿待确认', active: '运行中', running: '运行中', paused: '已暂停', completed: '已完成', cancelled: '已取消', failed: '失败' }[s] || s || '—')
const runStatusLabel = (s) => ({ preview: '草稿预览', pending_approval: '待人工确认', scheduled: '已排期', sending: '发送中', done: '已发送', failed: '失败', skipped: '已跳过', cancelled: '已取消', rejected: '已驳回', outcome_unknown: '结果未知(不重发)' }[s] || s || '—')
const skipReasonLabel = (r) => ({
  unfilled_placeholder: '含未填占位符',
  non_customer: '非客户/系统号',
  hard_isolated_pool: '硬隔离池(勿扰/熟人)',
  snoozed: '静默冷却中',
  human_takeover: '人工接管中',
  intent_won: '已成交',
  intent_invalid: '无效/勿扰',
  tag_dnd: '勿扰标签',
  excluded_by_user: '人工剔除',
  empty_content: '内容为空',
  no_longer_eligible: '确认时已不符合条件',
  not_in_crm: '未在私域档案中',
  filtered_out: '不符合圈选条件',
  active_conversation_recent: '近2小时刚聊过',
  per_chat_hourly_limit: '单会话小时上限',
  per_chat_daily_limit: '单会话日上限',
}[r] || r || '已跳过')
const journeyActionLabel = (a) => ({
  will_draft: '将生成草稿',
  will_auto: '将自动排期',
  exit: '自动退出',
  off: '阶段关闭',
}[a] || (String(a || '').startsWith('already_') ? '已处理：' + runStatusLabel(String(a).slice(8)) : a || '—'))
const jobTitle = (j) => {
  const c = j?.config || {}
  if (c.title) return c.title
  const txt = String(c.text || '').trim()
  return txt ? txt.slice(0, 28) : (j?.kind === 'calendar_task' ? '自动排期' : j?.kind === 'journey_auto' ? 'T+N 自动旅程' : '群发任务')
}
const progressText = (j) => `${j?.progress?.done || 0}/${j?.progress?.total || 0}`

const tierModeItems = [
  { id: 'A_high', label: 'A类高意向' },
  { id: 'B_following', label: 'B类跟进中' },
  { id: 'C_observing', label: 'C类观望' },
  { id: 'won', label: 'D已成交' },
  { id: 'invalid', label: 'E无效/勿扰' },
  { id: 'default', label: '默认兜底' },
]
const eventFilters = [
  { id: '', label: '全部' },
  { id: 'pending_approval', label: '待审批' },
  { id: 'countdown', label: '倒计时' },
  { id: 'auto_queued', label: '全自动排队' },
  { id: 'sent', label: '已发送' },
  { id: 'blocked_redline', label: '红线拦截' },
  { id: 'human_takeover', label: '人工接管' },
  { id: 'failed', label: '失败' },
]

const contactSettingEntries = computed(() => Object.entries(contactSettings.value || {}))
const eventModeLabel = (m) => ({ draft: '草稿审批', countdown: '倒计时自动发', auto: '无人值守全自动', off: '关闭' }[m] || m || '—')
const eventStatusLabel = (s) => ({
  pending_approval: '待人工审批',
  countdown: '倒计时待发',
  auto_queued: '全自动排队',
  sending: '发送中',
  sent: '已发送',
  outcome_unknown: '结果未知(不重发)',
  blocked_redline: '红线已拦截',
  human_takeover: '已转人工接管',
  rejected: '已驳回',
  cancelled: '已取消',
  skipped: '已跳过',
  failed: '失败',
}[s] || s)
const eventStatusClass = (s) => ({
  pending_approval: 'bg-amber-100 text-amber-800',
  countdown: 'bg-blue-100 text-blue-700',
  auto_queued: 'bg-sky-100 text-sky-700',
  sending: 'bg-indigo-100 text-indigo-700',
  sent: 'bg-emerald-100 text-emerald-700',
  outcome_unknown: 'bg-orange-100 text-orange-800',
  blocked_redline: 'bg-rose-100 text-rose-700',
  human_takeover: 'bg-rose-100 text-rose-700',
  rejected: 'bg-gray-100 text-gray-600',
  cancelled: 'bg-gray-100 text-gray-600',
  skipped: 'bg-amber-100 text-amber-800',
  failed: 'bg-rose-100 text-rose-700',
}[s] || 'bg-gray-100 text-gray-600')

const insights = ref({
  baselineEstablished: false,
  summary: { total: 0, friends: 0, groups: 0, officials: 0, others: 0 },
  periodSummary: {},
  latestChangeCounts: { added: 0, removed: 0, updated: 0 },
  changes: [],
  totalChanges: 0,
})

const periodRows = computed(() => [
  { key: 'today', label: '今天', data: insights.value.periodSummary?.today },
  { key: 'thisWeek', label: '本周', data: insights.value.periodSummary?.thisWeek },
  { key: 'thisMonth', label: '本月', data: insights.value.periodSummary?.thisMonth },
  { key: 'lastMonth', label: '上月', data: insights.value.periodSummary?.lastMonth },
])

const boundWindowLabel = computed(() => {
  if (cfg.value.bound_hwnd) return `HWND ${cfg.value.bound_hwnd} / PID ${cfg.value.bound_pid}`
  if (cfg.value.bound_pid) return `PID ${cfg.value.bound_pid}`
  return '自动选择首个可见主窗口'
})

const showNotice = (msg) => {
  errorMsg.value = ''
  notice.value = msg
  setTimeout(() => { if (notice.value === msg) notice.value = '' }, 3500)
}
const showError = (msg) => {
  notice.value = ''
  errorMsg.value = msg
}

const adapterLabel = (id) => ({ clipboard_only: '仅复制', win_direct_ocr: '4.2.1.11 免UIA直发', wecom_api: '企微/Bridge' }[id] || id || '—')
const outboxStateLabel = (s) => ({
  intent: '已创建意图',
  dispatched: '调用中',
  accepted: '已受理回读',
  clipboard_ready: '已复制剪贴板',
  skipped: '总控拦截',
  failed: '失败',
  target_mismatch: '防发错拦截',
  not_attempted: '未执行',
  outcome_unknown: '结果未知(不重发)',
  cancelled: '已取消',
}[s] || s)
const outboxBadge = (s) => ({
  accepted: 'bg-emerald-100 text-emerald-700',
  clipboard_ready: 'bg-sky-100 text-sky-700',
  skipped: 'bg-amber-100 text-amber-800',
  outcome_unknown: 'bg-orange-100 text-orange-800',
  failed: 'bg-rose-100 text-rose-700',
  target_mismatch: 'bg-rose-100 text-rose-700',
  not_attempted: 'bg-amber-100 text-amber-800',
  dispatched: 'bg-blue-100 text-blue-700',
}[s] || 'bg-gray-100 text-gray-600')
const outboxMismatchDetail = (it) => {
  const ar = it?.adapterResult || {}
  const reason = String(ar.reason || it?.error || '')
  if (!reason.includes('title_mismatch_aborted')) return ''
  const raw = String(ar.ocrRaw || '').trim() || '（未识别到标题）'
  const expect = String(ar.expectTitle || it?.targetTitle || it?.searchKey || '').trim() || '（未设置）'
  return `实读: ${raw} / 期望: ${expect}`
}

const insightEventLabel = (ev) => ({ added: '新增好友', removed: '移除/失联', updated: '资料变更' }[ev] || ev)
const insightEventClass = (ev) => ({
  added: 'bg-emerald-100 text-emerald-700',
  removed: 'bg-rose-100 text-rose-700',
  updated: 'bg-blue-100 text-blue-700',
}[ev] || 'bg-gray-100 text-gray-600')
const fieldLabel = (f) => ({ displayName: '显示名', remark: '备注', nickname: '昵称', alias: '微信号', type: '类型' }[f] || f)

const formatTs = (ts) => {
  const n = Number(ts || 0)
  if (!n) return '—'
  const d = new Date(n > 1e12 ? n : n * 1000)
  const pad = (x) => String(x).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

const loadSettings = async () => {
  loading.value = true
  try {
    const resp = await api.getAutomationSettings(selectedAccount.value || '')
    if (resp?.config) cfg.value = { ...cfg.value, ...resp.config }
    if (resp?.state) accountState.value = resp.state
    if (Array.isArray(resp?.windows)) windows.value = resp.windows
  } catch (e) {
    showError(e?.message || '加载自动化设置失败')
  } finally {
    loading.value = false
  }
}

const loadWindows = async () => {
  try {
    const resp = await api.listWeixinAutomationWindows()
    windows.value = resp?.windows || []
    showNotice(`检测到 ${windows.value.length} 个微信主窗口`)
  } catch (e) {
    showError(e?.message || '检测微信窗口失败')
  }
}

const loadOutbox = async () => {
  try {
    const resp = await api.getAutomationOutbox(selectedAccount.value || '', 100, 0)
    outboxItems.value = resp?.items || []
    outboxTotal.value = Number(resp?.total || 0)
  } catch (e) {
    showError(e?.message || '加载动作账本失败')
  }
}

const loadInsights = async () => {
  try {
    const resp = await api.getContactInsights(selectedAccount.value || '', 80, 0)
    if (resp) insights.value = resp
  } catch (e) {
    showError(e?.message || '加载联系人变化失败')
  }
}

const loadKnowledgeBases = async () => {
  try {
    const resp = await api.listKnowledgeBases(selectedAccount.value || '')
    knowledgeBases.value = resp?.items || resp?.bases || (Array.isArray(resp) ? resp : [])
  } catch (_) {
    knowledgeBases.value = []
  }
}

const loadInbox = async () => {
  if (!selectedAccount.value) return
  await Promise.all([
    loadSettings(),
    loadAutoReply(),
    loadJourneyPanel(),
    loadFriendAutoSettings(),
  ])
}

const refreshCurrent = async () => {
  if (activeTab.value === 'inbox') await loadInbox()
  else if (activeTab.value === 'ai') await Promise.all([loadAutoReply(), loadKnowledgeBases()])
  else if (activeTab.value === 'broadcast') await loadBroadcastPanel()
  else if (activeTab.value === 'settings') {
    if (settingsSubTab.value === 'governor' || settingsSubTab.value === 'send') await loadSettings()
    else if (settingsSubTab.value === 'outbox') await loadOutbox()
    else if (settingsSubTab.value === 'insights') await loadInsights()
    else if (settingsSubTab.value === 'journey') await loadJourneyPanel()
    else if (settingsSubTab.value === 'actions') await loadActionsPanel()
  }
}

const loadAutoReply = async () => {
  if (!selectedAccount.value) return
  try {
    const [setRes, evRes] = await Promise.all([
      api.getAutoReplySettings(selectedAccount.value),
      api.listAutoReplyEvents(selectedAccount.value, eventFilter.value, 100, 0),
    ])
    if (setRes?.config) aiCfg.value = { ...aiCfg.value, ...setRes.config, tier_mode_map: { ...aiCfg.value.tier_mode_map, ...(setRes.config.tier_mode_map || {}) } }
    takeovers.value = setRes?.takeovers || []
    contactSettings.value = setRes?.contactSettings || {}
    autoReplyEvents.value = evRes?.items || []
    const edits = {}
    for (const ev of autoReplyEvents.value) edits[ev.id] = ev.draftText || ''
    eventEdits.value = edits
  } catch (e) {
    showError(e?.message || '加载自动回复配置失败')
  }
}

const saveAiConfig = async () => {
  if (savingAi.value) return
  savingAi.value = true
  try {
    const resp = await api.saveAutoReplySettings({ account: selectedAccount.value || '', ...aiCfg.value })
    if (resp?.config) aiCfg.value = { ...aiCfg.value, ...resp.config, tier_mode_map: { ...aiCfg.value.tier_mode_map, ...(resp.config.tier_mode_map || {}) } }
    takeovers.value = resp?.takeovers || takeovers.value
    contactSettings.value = resp?.contactSettings || contactSettings.value
    showNotice(aiCfg.value.enabled ? 'AI 自动回复配置已保存并开启' : 'AI 自动回复配置已保存（当前关闭）')
  } catch (e) {
    showError(e?.message || '保存自动回复配置失败')
  } finally {
    savingAi.value = false
  }
}

const runProcessNow = async () => {
  if (processingAi.value || !selectedAccount.value) return
  processingAi.value = true
  try {
    const resp = await api.processAutoReplyNow(selectedAccount.value)
    if (resp?.enabled === false) {
      showError('当前账号未开启 AI 自动回复，请先勾选开启并保存配置')
    } else if (resp?.error) {
      showError(`扫描失败：${resp.error}`)
    } else {
      showNotice(`扫描完成：新建 ${resp?.eventsCreated || 0} 条、到期处理 ${resp?.dueProcessed || 0} 条、已发 ${resp?.sent || 0} 条`)
    }
    await loadAutoReply()
  } catch (e) {
    showError(e?.message || '立即扫描失败')
  } finally {
    processingAi.value = false
  }
}

const approveEvent = async (ev) => {
  if (!ev || actionBusyId.value) return
  actionBusyId.value = ev.id
  try {
    const text = eventEdits.value[ev.id] ?? ev.draftText
    const resp = await api.approveAutoReplyEvent(ev.id, { account: selectedAccount.value || '', text })
    if (resp?.ok) showNotice(`已真实发送给「${ev.displayName || ev.username}」`)
    else showError(resp?.sendResult?.message || resp?.item?.reason || '发送未成功，请检查总控与窗口')
    await loadAutoReply()
  } catch (e) {
    showError(e?.message || '通过草稿失败')
  } finally {
    actionBusyId.value = ''
  }
}

const rejectEvent = async (ev) => {
  try {
    await api.rejectAutoReplyEvent(ev.id)
    showNotice('已驳回该条 AI 回复草稿')
    await loadAutoReply()
  } catch (e) {
    showError(e?.message || '驳回失败')
  }
}

const cancelEvent = async (ev) => {
  try {
    await api.cancelAutoReplyEvent(ev.id)
    showNotice('已取消倒计时自动发送')
    await loadAutoReply()
  } catch (e) {
    showError(e?.message || '取消失败')
  }
}

const clearTakeover = async (username) => {
  try {
    await api.clearAutoReplyTakeover(username, selectedAccount.value || '')
    showNotice(`已解除「${username}」的人工接管锁定`)
    await loadAutoReply()
  } catch (e) {
    showError(e?.message || '解除接管失败')
  }
}

const setEventFilter = async (id) => {
  eventFilter.value = id
  await loadAutoReply()
}

const saveContactOverride = async () => {
  const uname = contactOverrideForm.value.username.trim()
  if (!uname) return
  try {
    await api.setAutoReplyContact(uname, {
      account: selectedAccount.value || '',
      enabled: Boolean(contactOverrideForm.value.enabled),
      mode: contactOverrideForm.value.mode,
    })
    showNotice(`已保存「${uname}」的自动回复覆盖设置`)
    await loadAutoReply()
  } catch (e) {
    showError(e?.message || '保存联系人覆盖失败')
  }
}

const splitTextList = (text) => String(text || '').split(/[\n,，]+/).map((x) => x.trim()).filter(Boolean)
const localInputToTs = (val) => {
  if (!val) return 0
  const t = new Date(val).getTime()
  return Number.isFinite(t) ? Math.floor(t / 1000) : 0
}
const broadcastScheduleHint = computed(() => {
  const f = broadcastForm.value
  if (f.schedule_mode !== 'calendar') {
    return '排期提示：立即排期会在确认草稿后按随机间隔依次执行，仍需先预览并人工确认。'
  }
  if (!f.scheduledLocal) return '排期提示：请选择要排期的日期时间（按本地时区）。'
  const ts = localInputToTs(f.scheduledLocal)
  if (!ts) return '排期提示：日期时间格式无效，请重新选择。'
  if (ts <= Math.floor(Date.now() / 1000)) {
    return `排期提示：所选时间 ${formatTs(ts)} 早于当前时间，确认排期后将立即进入发送队列。`
  }
  return `排期提示：确认草稿后将在 ${formatTs(ts)} 开始按随机间隔依次执行。`
})
const broadcastScheduleHintClass = computed(() => {
  const f = broadcastForm.value
  if (f.schedule_mode === 'calendar' && f.scheduledLocal) {
    const ts = localInputToTs(f.scheduledLocal)
    if (ts && ts <= Math.floor(Date.now() / 1000)) return 'text-amber-700'
  }
  return 'text-[var(--app-text-muted,#888)]'
})
const validateBroadcastSchedule = () => {
  if (broadcastForm.value.schedule_mode !== 'calendar') return ''
  if (!broadcastForm.value.scheduledLocal) return '请选择指定排期的日期时间'
  if (!localInputToTs(broadcastForm.value.scheduledLocal)) return '指定排期的日期时间格式无效'
  return ''
}
const buildBroadcastPayload = () => {
  const selectedGroups = (broadcastForm.value.groups || [])
    .map((g) => ({
      username: String(g?.username || '').trim(),
      displayName: String(g?.displayName || g?.username || '').trim(),
    }))
    .filter((g) => g.username)
  const includeGroups = !!broadcastForm.value.include_groups || selectedGroups.length > 0
  const isCalendar = broadcastForm.value.schedule_mode === 'calendar'
  const untilTs = isCalendar && broadcastForm.value.recurrenceUntilLocal
    ? localInputToTs(`${broadcastForm.value.recurrenceUntilLocal}T23:59:59`)
    : 0
  return {
    account: selectedAccount.value || '',
    title: broadcastForm.value.title.trim(),
    text: broadcastForm.value.text,
    files: parseAttachmentPaths(broadcastForm.value.filesText),
    ai_variant_enabled: !!broadcastForm.value.ai_variant_enabled,
    schedule_mode: broadcastForm.value.schedule_mode,
    scheduled_at: isCalendar ? localInputToTs(broadcastForm.value.scheduledLocal) : 0,
    recurrence_type: isCalendar ? (broadcastForm.value.recurrence_type || 'none') : 'none',
    recurrence_interval: isCalendar ? Math.max(1, Number(broadcastForm.value.recurrence_interval || 1)) : 1,
    recurrence_until: untilTs,
    recurrence_max_runs: isCalendar ? Math.max(0, Number(broadcastForm.value.recurrence_max_runs || 0)) : 0,
    recurrence_auto_confirm: isCalendar ? !!broadcastForm.value.recurrence_auto_confirm : false,
    filters: {
      pools: [...broadcastForm.value.pools],
      intent_tiers: [...broadcastForm.value.intentTiers],
      journey_stages: [...broadcastForm.value.stages],
      tags_any: splitTextList(broadcastForm.value.tagsAny),
      tags_all: splitTextList(broadcastForm.value.tagsAll),
      usernames: splitTextList(broadcastForm.value.usernamesText),
      include_groups: includeGroups,
      groups: selectedGroups,
      allow_won: !!broadcastForm.value.allow_won,
      allow_invalid: !!broadcastForm.value.allow_invalid,
    },
  }
}
const initBroadcastDraft = (job) => {
  const edits = {}
  for (const r of job?.runs || []) {
    if (r.status === 'preview') edits[r.id] = r.target?.renderedText || ''
  }
  broadcastPreviewEdits.value = edits
  broadcastExcluded.value = []
  selectedBroadcastJob.value = job
}
const loadSchedulerStatus = async () => {
  try {
    schedulerStatus.value = await api.getAutomationSchedulerStatus()
  } catch (_) {
    schedulerStatus.value = null
  }
}
const loadBroadcastJobs = async () => {
  if (!selectedAccount.value) return
  try {
    const resp = await api.listAutomationJobs(selectedAccount.value, 'broadcast', '', 100)
    broadcastJobs.value = resp?.items || []
  } catch (e) {
    showError(e?.message || '加载群发任务失败')
  }
}
const loadBroadcastGroups = async () => {
  const acc = selectedAccount.value || ''
  if (!acc) {
    broadcastGroupOptions.value = []
    return
  }
  broadcastGroupLoading.value = true
  try {
    const resp = await api.listDirectoryGroups(acc, broadcastGroupQuery.value.trim(), 120)
    broadcastGroupOptions.value = resp?.items || []
  } catch (e) {
    broadcastGroupOptions.value = []
    showError(e?.message || '读取本地群聊失败')
  } finally {
    broadcastGroupLoading.value = false
  }
}
const isBroadcastGroupSelected = (username) =>
  (broadcastForm.value.groups || []).some((g) => g.username === username)
const toggleBroadcastGroup = (g) => {
  const uname = String(g?.username || '').trim()
  if (!uname) return
  const list = [...(broadcastForm.value.groups || [])]
  const idx = list.findIndex((x) => x.username === uname)
  if (idx >= 0) {
    list.splice(idx, 1)
    if (!list.length) broadcastForm.value.include_groups = false
  } else {
    const displayName = String(g?.displayName || g?.remark || g?.nickname || uname).trim() || uname
    list.push({ username: uname, displayName })
    broadcastForm.value.include_groups = true
  }
  broadcastForm.value.groups = list
}
const removeBroadcastGroup = (username) => {
  broadcastForm.value.groups = (broadcastForm.value.groups || []).filter((g) => g.username !== username)
  if (!broadcastForm.value.groups.length) broadcastForm.value.include_groups = false
}
const loadBroadcastPanel = async () => {
  if (!selectedAccount.value) return
  await Promise.all([loadBroadcastJobs(), loadCalendarTasksOnly(), loadSchedulerStatus(), loadBroadcastGroups()])
}
const runBroadcastPreview = async () => {
  if (broadcastBusy.value) return
  const scheduleErr = validateBroadcastSchedule()
  if (scheduleErr) {
    showError(scheduleErr)
    return
  }
  broadcastBusy.value = true
  try {
    const payload = buildBroadcastPayload()
    const resp = await api.previewBroadcast(payload)
    broadcastPreview.value = resp
    const counts = resp?.targetTypeCounts || {}
    const vs = resp?.variantStats || {}
    let msg = `预览完成：可发送 ${resp?.eligibleCount || 0} 个目标`
    if (resp?.eligibleCount) msg += `（好友 ${counts.friend || 0} / 群聊 ${counts.group || 0}）`
    msg += `，跳过 ${resp?.skippedCount || 0} 人`
    if (payload.ai_variant_enabled && vs.total) {
      msg += `；AI 微变体 ${vs.ai || 0} 条 / 模板 ${vs.template || 0} 条`
      if (!vs.ai) msg += '（全部回退模板，请检查 AI 场景分流配置）'
    }
    showNotice(msg)
  } catch (e) {
    showError(e?.message || '生成预览失败')
  } finally {
    broadcastBusy.value = false
  }
}
const createBroadcastDraft = async () => {
  if (broadcastBusy.value) return
  const scheduleErr = validateBroadcastSchedule()
  if (scheduleErr) {
    showError(scheduleErr)
    return
  }
  const payload = buildBroadcastPayload()
  if (!String(payload.text || '').trim() && !payload.files.length) {
    showError('请先填写群发文案或附件')
    return
  }
  broadcastBusy.value = true
  try {
    const isCalendar = payload.schedule_mode === 'calendar'
    const resp = isCalendar
      ? await api.createCalendarTask({ ...payload, title: payload.title || '自动排期触达' })
      : await api.createBroadcast(payload)
    broadcastPreview.value = resp?.preview || broadcastPreview.value
    initBroadcastDraft(resp?.job || null)
    await Promise.all([loadBroadcastJobs(), loadCalendarTasksOnly()])
    const counts = resp?.preview?.targetTypeCounts || {}
    const groupExtra = counts.group ? `，含群聊 ${counts.group} 个` : ''
    const recExtra = isCalendar && payload.recurrence_type !== 'none'
      ? `（周期：每${payload.recurrence_interval}${payload.recurrence_type === 'weekly' ? '周' : '月'}）`
      : ''
    showNotice(`草稿任务已创建${recExtra}（${resp?.preview?.eligibleCount || 0} 个目标${groupExtra}），请检查并确认后才开始排期`)
  } catch (e) {
    showError(e?.message || '创建草稿任务失败')
  } finally {
    broadcastBusy.value = false
  }
}
const loadJobDetail = async (jobId) => {
  try {
    const resp = await api.getAutomationJob(jobId)
    const job = resp?.job || resp?.item || null
    if (!job) return
    if (job.status === 'draft') initBroadcastDraft(job)
    else selectedBroadcastJob.value = job
  } catch (e) {
    showError(e?.message || '加载任务详情失败')
  }
}
const confirmSelectedBroadcast = async () => {
  const job = selectedBroadcastJob.value
  if (!job || job.status !== 'draft' || broadcastBusy.value) return
  broadcastBusy.value = true
  try {
    const runEdits = {}
    for (const r of job.runs || []) {
      if (r.status === 'preview' && broadcastPreviewEdits.value[r.id] !== undefined) runEdits[r.id] = broadcastPreviewEdits.value[r.id]
    }
    const resp = await api.confirmBroadcast(job.id, {
      account: selectedAccount.value || '',
      run_edits: runEdits,
      exclude_run_ids: [...broadcastExcluded.value],
    })
    selectedBroadcastJob.value = resp?.job || job
    if ((resp?.scheduledCount || 0) > 0) showNotice(`已确认并排期 ${resp.scheduledCount} 条，将按随机间隔经统一网关发送`)
    else showNotice(resp?.message || '确认时没有可发送的目标')
    await loadBroadcastJobs()
    if (activeTab.value === 'journey') await loadCalendarTasksOnly()
  } catch (e) {
    showError(e?.message || '确认排期失败')
  } finally {
    broadcastBusy.value = false
  }
}
const confirmJob = async (job) => {
  if (!job?.id || jobActionBusyId.value) return
  jobActionBusyId.value = job.id
  try {
    const resp = await api.confirmBroadcast(job.id, { account: selectedAccount.value || '' })
    if ((resp?.scheduledCount || 0) > 0) showNotice(`已确认并排期 ${resp.scheduledCount} 条`)
    else showNotice(resp?.message || '确认时没有可发送的目标')
    await loadBroadcastJobs()
    await loadCalendarTasksOnly()
    if (selectedBroadcastJob.value?.id === job.id) await loadJobDetail(job.id)
    if (activeTab.value === 'journey') await refreshJourneyPreviewOnly()
  } catch (e) {
    showError(e?.message || '确认任务失败')
  } finally {
    jobActionBusyId.value = ''
  }
}
const jobAction = async (job, action) => {
  if (!job?.id || jobActionBusyId.value) return
  jobActionBusyId.value = job.id
  try {
    const payload = { account: selectedAccount.value || '' }
    if (action === 'pause') await api.pauseAutomationJob(job.id, payload)
    else if (action === 'resume') await api.resumeAutomationJob(job.id, payload)
    else if (action === 'cancel') await api.cancelAutomationJob(job.id, payload)
    else if (action === 'delete') await api.deleteAutomationJob(job.id)
    const labels = { pause: '已暂停任务', resume: '已恢复任务', cancel: '已取消任务', delete: '已删除任务' }
    showNotice(labels[action] || '操作完成')
    if (action === 'delete' && selectedBroadcastJob.value?.id === job.id) selectedBroadcastJob.value = null
    await loadBroadcastJobs()
    await loadCalendarTasksOnly()
    if (selectedBroadcastJob.value?.id === job.id && action !== 'delete') await loadJobDetail(job.id)
    if (activeTab.value === 'journey') await loadJourneyPanel()
  } catch (e) {
    showError(e?.message || '任务操作失败')
  } finally {
    jobActionBusyId.value = ''
  }
}

const loadCalendarTasksOnly = async () => {
  if (!selectedAccount.value) return
  try {
    const resp = await api.listCalendarTasks(selectedAccount.value, 100)
    calendarTasks.value = resp?.items || []
  } catch (_) {}
}
const refreshJourneyPreviewOnly = async () => {
  if (!selectedAccount.value) return
  try {
    const resp = await api.previewJourney(selectedAccount.value)
    journeyTasks.value = resp?.tasks || []
    journeyBranchMatches.value = resp?.branchMatches || []
  } catch (_) {}
}
const addJourneyBranchRule = () => {
  const id = `branch_${Date.now().toString(36)}`
  journeyCfg.value.branch_rules = [
    ...(journeyCfg.value.branch_rules || []),
    {
      id,
      enabled: true,
      name: '新分支规则',
      from_stage: 'new_icebreak',
      condition: 'intent_tier_in',
      condition_tiers: ['A_high'],
      condition_days: 7,
      to_stage: 'diagnose',
      mode: 'suggest',
    },
  ]
}
const removeJourneyBranchRule = (idx) => {
  const list = [...(journeyCfg.value.branch_rules || [])]
  list.splice(idx, 1)
  journeyCfg.value.branch_rules = list
}
const addRecommendedBranchRules = () => {
  const presets = [
    {
      id: 'preset_high_intent',
      enabled: true,
      name: '破冰期命中 A 类高意向 → 转需求诊断',
      from_stage: 'new_icebreak',
      condition: 'intent_tier_in',
      condition_tiers: ['A_high'],
      condition_days: 7,
      to_stage: 'diagnose',
      mode: 'suggest',
    },
    {
      id: 'preset_replied_icebreak',
      enabled: true,
      name: '破冰期客户主动回复 → 转需求诊断',
      from_stage: 'new_icebreak',
      condition: 'replied_after_enter',
      condition_tiers: [],
      condition_days: 7,
      to_stage: 'diagnose',
      mode: 'suggest',
    },
    {
      id: 'preset_quoted_dormant',
      enabled: true,
      name: '方案报价后 7 天无回复 → 转沉默待激活',
      from_stage: 'quoted',
      condition: 'no_reply_days',
      condition_tiers: [],
      condition_days: 7,
      to_stage: 'dormant',
      mode: 'suggest',
    },
  ]
  const existingIds = new Set((journeyCfg.value.branch_rules || []).map((r) => r.id))
  const toAdd = presets.filter((p) => !existingIds.has(p.id))
  if (!toAdd.length) {
    showNotice('推荐分支规则已存在')
    return
  }
  journeyCfg.value.branch_rules = [...(journeyCfg.value.branch_rules || []), ...toAdd]
  showNotice(`已添加 ${toAdd.length} 条推荐分支规则（默认仅建议，请点「保存配置」生效）`)
}
const loadJourneyPanel = async () => {
  if (!selectedAccount.value) return
  try {
    const [cfgRes, prevRes, jobsRes, calRes, schedRes] = await Promise.all([
      api.getJourneySettings(selectedAccount.value),
      api.previewJourney(selectedAccount.value),
      api.listAutomationJobs(selectedAccount.value, 'journey_auto', '', 10),
      api.listCalendarTasks(selectedAccount.value, 100),
      api.getAutomationSchedulerStatus().catch(() => null),
      loadCalendarGroups(),
    ])
    const cfg = cfgRes?.config || {}
    const modes = { ...journeyCfg.value.stage_modes, ...(cfg.stage_modes || {}) }
    for (const st of journeyStageOptions) if (!modes[st.id]) modes[st.id] = 'draft'
    const rules = Array.isArray(cfg.branch_rules)
      ? cfg.branch_rules.map((r) => ({
          ...r,
          condition_tiers: Array.isArray(r.condition_tiers) ? [...r.condition_tiers] : [],
        }))
      : []
    journeyCfg.value = {
      enabled: !!cfg.enabled,
      auto_enroll_new_friends: !!cfg.auto_enroll_new_friends,
      delay_min_seconds: cfg.delay_min_seconds ?? 5,
      delay_max_seconds: cfg.delay_max_seconds ?? 20,
      stage_modes: modes,
      branch_rules: rules,
    }
    journeyTasks.value = prevRes?.tasks || []
    journeyBranchMatches.value = prevRes?.branchMatches || []
    calendarTasks.value = calRes?.items || []
    schedulerStatus.value = schedRes || schedulerStatus.value
    const jid = cfgRes?.job?.id || (jobsRes?.items || [])[0]?.id || ''
    if (jid) {
      const detail = await api.getAutomationJob(jid)
      journeyJob.value = detail?.job || detail?.item || null
      const edits = {}
      for (const r of journeyJob.value?.runs || []) edits[r.id] = r.target?.renderedText || ''
      journeyRunEdits.value = edits
    } else {
      journeyJob.value = null
      journeyRunEdits.value = {}
    }
  } catch (e) {
    showError(e?.message || '加载旅程与日历失败')
  }
}
const saveJourneyCfg = async () => {
  if (journeyBusy.value) return
  journeyBusy.value = true
  try {
    const resp = await api.saveJourneySettings({
      account: selectedAccount.value || '',
      ...journeyCfg.value,
      stage_modes: { ...journeyCfg.value.stage_modes },
      branch_rules: (journeyCfg.value.branch_rules || []).map((r) => ({
        ...r,
        condition_tiers: [...(r.condition_tiers || [])],
      })),
    })
    if (resp?.config) {
      const modes = { ...journeyCfg.value.stage_modes, ...(resp.config.stage_modes || {}) }
      const rules = Array.isArray(resp.config.branch_rules) ? resp.config.branch_rules : []
      journeyCfg.value = { ...journeyCfg.value, ...resp.config, stage_modes: modes, branch_rules: rules }
    }
    showNotice(journeyCfg.value.enabled ? 'T+N 旅程自动化配置已保存并开启扫描' : 'T+N 旅程自动化配置已保存（当前关闭）')
    await loadJourneyPanel()
  } catch (e) {
    showError(e?.message || '保存旅程配置失败')
  } finally {
    journeyBusy.value = false
  }
}
const runJourneyScan = async () => {
  if (journeyBusy.value) return
  journeyBusy.value = true
  try {
    const resp = await api.runJourneyNow(selectedAccount.value || '', false)
    const j = resp?.journey || {}
    if (j?.enabled === false) {
      showError('当前账号未开启 T+N 旅程自动化，请先勾选开启并保存配置')
    } else {
      const brCount = (j.branchTransitions || []).length
      const brNote = brCount ? `、条件分支跳转 ${brCount} 人` : ''
      showNotice(`旅程扫描完成：新建草稿 ${j.createdDraft || 0} 条、自动排期 ${j.createdAuto || 0} 条、跳过退出 ${j.exited || 0} 条${brNote}；到期发送 ${resp?.due?.sent || 0} 条`)
    }
    await loadJourneyPanel()
  } catch (e) {
    showError(e?.message || '旅程扫描失败')
  } finally {
    journeyBusy.value = false
  }
}
const approveJourneyRun = async (r) => {
  if (!r || !journeyJob.value || actionBusyId.value) return
  actionBusyId.value = r.id
  try {
    const text = journeyRunEdits.value[r.id] ?? r.target?.renderedText ?? ''
    const resp = await api.approveAutomationRun(journeyJob.value.id, r.id, { account: selectedAccount.value || '', text })
    if (resp?.sent) showNotice(`已真实发送给「${r.target?.displayName || r.target?.username}」并推进 SOP`)
    else if (resp?.ok === false) showError(resp?.run?.error || '发送未成功，请检查总控与窗口')
    else showNotice('该草稿已处理')
    await loadJourneyPanel()
  } catch (e) {
    showError(e?.message || '批准旅程草稿失败')
  } finally {
    actionBusyId.value = ''
  }
}
const rejectJourneyRun = async (r) => {
  if (!r || !journeyJob.value) return
  try {
    await api.rejectAutomationRun(journeyJob.value.id, r.id, { account: selectedAccount.value || '' })
    showNotice('已驳回该条旅程草稿')
    await loadJourneyPanel()
  } catch (e) {
    showError(e?.message || '驳回失败')
  }
}
const calendarScheduleHint = computed(() => {
  const val = calendarForm.value.scheduledLocal
  if (!val) return '排期提示：请选择要排期的日期时间（按本地时区）；生成草稿后需人工点「确认排期」才生效。'
  const ts = localInputToTs(val)
  if (!ts) return '排期提示：日期时间格式无效，请重新选择。'
  if (ts <= Math.floor(Date.now() / 1000)) {
    return `排期提示：所选时间 ${formatTs(ts)} 早于当前时间，确认排期后将立即进入发送队列。`
  }
  return `排期提示：确认排期后将在 ${formatTs(ts)} 开始按随机间隔依次执行。`
})
const calendarScheduleHintClass = computed(() => {
  const val = calendarForm.value.scheduledLocal
  if (val) {
    const ts = localInputToTs(val)
    if (ts && ts <= Math.floor(Date.now() / 1000)) return 'text-amber-700'
  }
  return 'text-[var(--app-text-muted,#888)]'
})
const loadCalendarGroups = async () => {
  const acc = selectedAccount.value || ''
  if (!acc) {
    calendarGroupOptions.value = []
    return
  }
  calendarGroupLoading.value = true
  try {
    const resp = await api.listDirectoryGroups(acc, calendarGroupQuery.value.trim(), 120)
    calendarGroupOptions.value = resp?.items || []
  } catch (e) {
    calendarGroupOptions.value = []
    showError(e?.message || '读取本地群聊失败')
  } finally {
    calendarGroupLoading.value = false
  }
}
const isCalendarGroupSelected = (username) =>
  (calendarForm.value.groups || []).some((g) => g.username === username)
const toggleCalendarGroup = (g) => {
  const uname = String(g?.username || '').trim()
  if (!uname) return
  const list = [...(calendarForm.value.groups || [])]
  const idx = list.findIndex((x) => x.username === uname)
  if (idx >= 0) {
    list.splice(idx, 1)
  } else {
    const displayName = String(g?.displayName || g?.remark || g?.nickname || uname).trim() || uname
    list.push({ username: uname, displayName })
  }
  calendarForm.value.groups = list
}
const removeCalendarGroup = (username) => {
  calendarForm.value.groups = (calendarForm.value.groups || []).filter((g) => g.username !== username)
}
const createCalendarDraft = async () => {
  if (journeyBusy.value) return
  const scheduledAt = localInputToTs(calendarForm.value.scheduledLocal)
  if (!scheduledAt) {
    showError('请先选择排期日期和时间')
    return
  }
  const files = parseAttachmentPaths(calendarForm.value.filesText)
  if (!String(calendarForm.value.text || '').trim() && !files.length) {
    showError('请填写排期发送文案或添加至少一个附件')
    return
  }
  const selectedGroups = (calendarForm.value.groups || [])
    .map((g) => ({
      username: String(g?.username || '').trim(),
      displayName: String(g?.displayName || g?.username || '').trim(),
    }))
    .filter((g) => g.username)
  const untilTs = calendarForm.value.recurrenceUntilLocal
    ? localInputToTs(`${calendarForm.value.recurrenceUntilLocal}T23:59:59`)
    : 0
  journeyBusy.value = true
  try {
    const resp = await api.createCalendarTask({
      account: selectedAccount.value || '',
      title: calendarForm.value.title.trim() || '自动排期触达',
      text: calendarForm.value.text,
      files,
      scheduled_at: scheduledAt,
      ai_variant_enabled: !!calendarForm.value.ai_variant_enabled,
      recurrence_type: calendarForm.value.recurrence_type || 'none',
      recurrence_interval: Math.max(1, Number(calendarForm.value.recurrence_interval || 1)),
      recurrence_until: untilTs,
      recurrence_max_runs: Math.max(0, Number(calendarForm.value.recurrence_max_runs || 0)),
      recurrence_auto_confirm: !!calendarForm.value.recurrence_auto_confirm,
      filters: {
        usernames: splitTextList(calendarForm.value.usernamesText),
        include_groups: selectedGroups.length > 0,
        groups: selectedGroups,
      },
    })
    calendarPreview.value = resp?.preview || null
    const counts = resp?.preview?.targetTypeCounts || {}
    const total = resp?.preview?.eligibleCount || 0
    const detail = total ? `（好友 ${counts.friend || 0} / 群聊 ${counts.group || 0}）` : ''
    showNotice(`已生成排期草稿：可发送 ${total} 个目标${detail}，请在列表中点「确认排期」`)
    await loadJourneyPanel()
  } catch (e) {
    showError(e?.message || '创建日历排期草稿失败')
  } finally {
    journeyBusy.value = false
  }
}

// Phase 4: 更多动作（能力清单 / 群聊成员 / 找人 / 自动通过好友）
const actionCapabilities = ref([])
const directoryQuery = ref('')
const directoryGroups = ref([])
const selectedGroup = ref(null)
const selectedGroupInfo = ref(null)
const groupMembers = ref([])
const contactLookupQuery = ref('')
const contactLookupResults = ref([])
const friendAutoCfg = ref({ enabled: false, interval_seconds: 30, max_per_round: 3, idle_seconds: 10 })
const friendScan = ref(null)
const friendAcceptResult = ref(null)
const friendBusy = ref(false)

const capStatusLabel = (s) => ({ supported: '已支持', supported_page_guard: '页面守护支持', not_supported_zero_hook: '零 Hook 不自动化' }[s] || s)
const capBadgeClass = (s) => ({ supported: 'bg-emerald-100 text-emerald-700', supported_page_guard: 'bg-blue-100 text-blue-700', not_supported_zero_hook: 'bg-gray-100 text-gray-600' }[s] || 'bg-gray-100 text-gray-600')
const contactTypeLabel = (t) => ({ friend: '好友', group: '群聊', official: '公众号', system: '系统' }[t] || t || '联系人')

const loadActionCapabilities = async () => {
  try {
    const resp = await api.getActionCapabilities()
    actionCapabilities.value = resp?.capabilities || []
  } catch (e) {
    showError(e?.message || '加载能力清单失败')
  }
}
const loadFriendAutoSettings = async () => {
  if (!selectedAccount.value) return
  try {
    const resp = await api.getFriendAutoSettings(selectedAccount.value)
    if (resp?.config) friendAutoCfg.value = { ...friendAutoCfg.value, ...resp.config }
  } catch (e) {
    showError(e?.message || '加载好友自动处理配置失败')
  }
}
const loadActionsPanel = async () => {
  if (!selectedAccount.value) return
  await Promise.all([loadActionCapabilities(), loadFriendAutoSettings()])
}
const loadDirectoryGroups = async () => {
  try {
    const resp = await api.listDirectoryGroups(selectedAccount.value || '', directoryQuery.value.trim(), 300)
    directoryGroups.value = resp?.items || []
    if (!directoryGroups.value.length) showNotice('未找到匹配的本地群聊')
  } catch (e) {
    showError(e?.message || '读取群聊列表失败')
  }
}
const loadGroupMembers = async (g) => {
  if (!g?.username) return
  selectedGroup.value = g
  selectedGroupInfo.value = null
  groupMembers.value = []
  try {
    const [membersResp, infoResp] = await Promise.all([
      api.listDirectoryGroupMembers(g.username, selectedAccount.value || '', 1000),
      api.getDirectoryGroupInfo(g.username, selectedAccount.value || '').catch(() => null),
    ])
    groupMembers.value = membersResp?.members || []
    if (membersResp?.message) showError(membersResp.message)
    if (infoResp && !infoResp.error) selectedGroupInfo.value = infoResp
  } catch (e) {
    showError(e?.message || '读取群成员失败')
  }
}
const copyGroupMembers = async () => {
  const text = groupMembers.value.map((m) => m.displayName).filter(Boolean).join('\n')
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    showNotice(`已复制 ${groupMembers.value.length} 位群成员昵称`)
  } catch (e) {
    showError('复制失败，请检查剪贴板权限')
  }
}
const copyGroupAnnouncement = async () => {
  const text = String(selectedGroupInfo.value?.announcement || '').trim()
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    showNotice('已复制群公告')
  } catch (e) {
    showError('复制失败，请检查剪贴板权限')
  }
}
const mergeSendTargetOptions = (contacts, groups) => {
  const out = []
  const seen = new Set()
  for (const item of [...(contacts || []), ...(groups || [])]) {
    const username = String(item?.username || '').trim()
    if (!username || seen.has(username)) continue
    seen.add(username)
    const isGroup = item?.type === 'group' || username.endsWith('@chatroom')
    const displayName = String(item?.displayName || item?.remark || item?.nickname || username).trim() || username
    out.push({
      key: `${isGroup ? 'g' : 'c'}:${username}`,
      username,
      displayName,
      type: isGroup ? 'group' : (item?.type || 'friend'),
    })
  }
  return out
}
const searchSendTargets = async () => {
  const seq = ++sendTargetSearchSeq
  const q = String(sendTargetQuery.value || '').trim()
  const acc = selectedAccount.value || ''
  sendTargetLoading.value = true
  sendTargetDropdownOpen.value = true
  try {
    const [contactResp, groupResp] = q
      ? await Promise.all([
          api.searchDirectoryContacts(acc, q, 20).catch(() => ({ items: [] })),
          api.listDirectoryGroups(acc, q, 30).catch(() => ({ items: [] })),
        ])
      : await Promise.all([
          api.searchDirectoryContacts(acc, '文件传输助手', 5).catch(() => ({ items: [] })),
          api.listDirectoryGroups(acc, '', 30).catch(() => ({ items: [] })),
        ])
    if (seq !== sendTargetSearchSeq) return
    sendTargetOptions.value = mergeSendTargetOptions(contactResp?.items || [], groupResp?.items || [])
  } catch (e) {
    if (seq !== sendTargetSearchSeq) return
    sendTargetOptions.value = []
    showError(e?.message || '搜索联系人与群聊失败')
  } finally {
    if (seq === sendTargetSearchSeq) sendTargetLoading.value = false
  }
}
const onSendTargetQueryInput = () => {
  sendTargetDropdownOpen.value = true
  sendTargetOptions.value = []
  sendTargetLoading.value = true
  if (sendTargetSearchTimer) clearTimeout(sendTargetSearchTimer)
  sendTargetSearchTimer = setTimeout(() => {
    sendTargetSearchTimer = null
    void searchSendTargets()
  }, 220)
}
const onSendTargetFocus = () => {
  sendTargetDropdownOpen.value = true
  if (!sendTargetOptions.value.length && !sendTargetLoading.value) {
    void searchSendTargets()
  }
}
const onSendTargetFocusOut = (e) => {
  if (e.currentTarget && e.relatedTarget && e.currentTarget.contains(e.relatedTarget)) return
  if (sendTargetSearchTimer) {
    clearTimeout(sendTargetSearchTimer)
    sendTargetSearchTimer = null
  }
  sendTargetSearchSeq += 1
  sendTargetDropdownOpen.value = false
  sendTargetLoading.value = false
}
const selectSendTarget = (opt) => {
  if (!opt?.username) return
  const uname = String(opt.username).trim()
  const displayName = String(opt.displayName || opt.remark || opt.nickname || uname).trim() || uname
  const type = opt.type === 'group' || uname.endsWith('@chatroom') ? 'group' : (opt.type || 'friend')
  sendTargetSelected.value = { username: uname, displayName, type }
  sendForm.value.target_username = uname
  sendForm.value.search_key = displayName
  sendForm.value.expect_title = displayName
  sendTargetQuery.value = displayName
  sendTargetDropdownOpen.value = false
  sendTargetOptions.value = []
  showNotice(`已选择发送目标：${displayName}`)
}
const selectFirstSendTarget = () => {
  if (sendTargetSearchTimer) {
    clearTimeout(sendTargetSearchTimer)
    sendTargetSearchTimer = null
    void searchSendTargets()
    return
  }
  if (sendTargetLoading.value) return
  if (sendTargetOptions.value.length) selectSendTarget(sendTargetOptions.value[0])
  else void searchSendTargets()
}
const clearSendTargetSelection = () => {
  sendTargetSelected.value = null
  sendTargetQuery.value = ''
  sendTargetOptions.value = []
  sendTargetDropdownOpen.value = false
}
const fillTargetForSend = (username, displayName, type = 'friend') => {
  const uname = String(username || '').trim()
  const name = String(displayName || uname).trim()
  sendTargetSelected.value = { username: uname, displayName: name, type: type || 'friend' }
  sendTargetQuery.value = name
  sendTargetOptions.value = []
  sendTargetDropdownOpen.value = false
  sendForm.value.target_username = uname
  sendForm.value.search_key = name
  sendForm.value.expect_title = name
  switchTab('send')
  showNotice(`已填入直发目标：${name || uname}`)
}
const fillGroupTargetForSend = (g) => fillTargetForSend(g.username, g.displayName, 'group')
const fillContactForSend = (c) => fillTargetForSend(c.username, c.displayName, c.type || 'friend')
const searchDirectoryContactsNow = async () => {
  if (!selectedAccount.value) return
  const q = contactLookupQuery.value.trim()
  if (!q) {
    contactLookupResults.value = []
    return
  }
  try {
    const resp = await api.searchDirectoryContacts(selectedAccount.value, q, 50)
    contactLookupResults.value = resp?.items || []
    showNotice(resp?.total ? `找到 ${resp.total} 位匹配联系人` : '未找到匹配联系人')
  } catch (e) {
    showError(e?.message || '查找联系人失败')
  }
}
const saveFriendAutoCfg = async () => {
  if (friendBusy.value) return
  friendBusy.value = true
  try {
    const resp = await api.saveFriendAutoSettings({
      account: selectedAccount.value || '',
      ...friendAutoCfg.value,
    })
    if (resp?.config) friendAutoCfg.value = { ...friendAutoCfg.value, ...resp.config }
    showNotice(friendAutoCfg.value.enabled ? '好友自动处理已保存并开启页面守护' : '好友自动处理已保存（当前关闭）')
  } catch (e) {
    showError(e?.message || '保存好友自动处理配置失败')
  } finally {
    friendBusy.value = false
  }
}
const scanFriendNow = async () => {
  if (friendBusy.value) return
  friendBusy.value = true
  try {
    const resp = await api.scanFriendRequests({ account: selectedAccount.value || '', restore_focus: true })
    friendScan.value = resp
    if (resp?.onFriendRequestsPage) showNotice(`已识别 ${resp.candidateCount || 0} 条待通过好友请求（未点击）`)
    else showError(resp?.hint || resp?.reason || '未检测到好友请求页面')
  } catch (e) {
    showError(e?.message || '扫描好友请求失败')
  } finally {
    friendBusy.value = false
  }
}
const acceptFriendNow = async () => {
  if (friendBusy.value) return
  friendBusy.value = true
  try {
    const max = Math.min(10, Number(friendAutoCfg.value.max_per_round) || 3)
    const resp = await api.acceptFriendRequests({
      account: selectedAccount.value || '',
      max_count: max,
      confirm: true,
    })
    friendAcceptResult.value = resp
    friendScan.value = {
      ...(friendScan.value || {}),
      candidates: [],
      candidateCount: 0,
      onFriendRequestsPage: Boolean(resp?.onFriendRequestsPage),
    }
    if (resp?.secondaryDialogDetected) {
      showError('检测到微信原生二次确认弹窗，已停止自动点击，请人工确认')
    } else if (resp?.acceptedCount) {
      const extra = resp?.enrolled?.length ? `，自动建档并入旅程 ${resp.enrolled.length} 位` : ''
      showNotice(`已通过 ${resp.acceptedCount} 条好友请求${extra}`)
    } else {
      showError(resp?.hint || resp?.reason || '未通过任何好友请求')
    }
  } catch (e) {
    showError(e?.message || '通过好友请求失败')
  } finally {
    friendBusy.value = false
  }
}

const switchSettingsSubTab = (subId) => {
  activeTab.value = 'settings'
  settingsSubTab.value = SETTINGS_SUB_IDS.has(subId) ? subId : 'journey'
  if (settingsSubTab.value === 'outbox') void loadOutbox()
  if (settingsSubTab.value === 'insights') void loadInsights()
  if (settingsSubTab.value === 'journey') void loadJourneyPanel()
  if (settingsSubTab.value === 'actions') void loadActionsPanel()
  if (settingsSubTab.value === 'governor' || settingsSubTab.value === 'send') void loadSettings()
}

const switchTab = (id) => {
  if (SETTINGS_SUB_IDS.has(id)) {
    switchSettingsSubTab(id)
    return
  }
  activeTab.value = id
  if (id === 'inbox') void loadInbox()
  if (id === 'ai') {
    void loadAutoReply()
    void loadKnowledgeBases()
  }
  if (id === 'broadcast') void loadBroadcastPanel()
  if (id === 'settings') switchSettingsSubTab(settingsSubTab.value)
}

const selectWindow = (pid, hwnd) => {
  cfg.value.bound_pid = Number(pid || 0)
  cfg.value.bound_hwnd = Number(hwnd || 0)
}

const saveSettings = async () => {
  if (saving.value) return
  saving.value = true
  try {
    const resp = await api.saveAutomationSettings({ account: selectedAccount.value || '', ...cfg.value })
    if (resp?.config) cfg.value = { ...cfg.value, ...resp.config }
    if (resp?.state) accountState.value = resp.state
    showNotice('防风控总控配置已保存')
  } catch (e) {
    showError(e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

const onResetCircuit = async () => {
  try {
    const resp = await api.resetAutomationCircuit(selectedAccount.value || '')
    if (resp?.state) accountState.value = resp.state
    showNotice('已重置熔断状态，请确认失败原因后再启动自动任务')
  } catch (e) {
    showError(e?.message || '重置熔断失败')
  }
}

const onCalibrateOcr = async () => {
  if (calibrating.value) return
  calibrating.value = true
  ocrPreview.value = null
  try {
    const resp = await api.calibrateAutomationOcr({
      account: selectedAccount.value || '',
      pid: Number(cfg.value.bound_pid || 0),
      hwnd: Number(cfg.value.bound_hwnd || 0),
    })
    if (resp?.ok) {
      ocrPreview.value = resp
      showNotice('顶栏 OCR 校准完成')
    } else {
      showError(resp?.message || 'OCR 校准未识别到窗口')
    }
  } catch (e) {
    showError(e?.message || 'OCR 校准失败')
  } finally {
    calibrating.value = false
  }
}

const fillFileHelper = () => {
  sendTargetSelected.value = { username: 'filehelper', displayName: '文件传输助手', type: 'system' }
  sendTargetQuery.value = '文件传输助手'
  sendTargetOptions.value = []
  sendTargetDropdownOpen.value = false
  sendForm.value.target_username = 'filehelper'
  sendForm.value.search_key = '文件传输助手'
  sendForm.value.expect_title = '文件传输助手'
  sendForm.value.text = `[真实发送测试] ${new Date().toLocaleTimeString('zh-CN', { hour12: false })}`
}

const runDirectSend = async () => {
  if (sending.value) return
  sending.value = true
  lastSendResult.value = null
  try {
    const files = parseAttachmentPaths(sendForm.value.filesText)
    const rawMessageType = sendForm.value.message_type || 'text'
    const messageType = files.length && rawMessageType === 'text'
      ? inferAttachmentMessageType(files, sendForm.value.text)
      : rawMessageType
    const resp = await api.sendViaAutomation({
      account: selectedAccount.value || '',
      target_username: sendForm.value.target_username.trim(),
      search_key: sendForm.value.search_key.trim(),
      expect_title: sendForm.value.expect_title.trim() || sendForm.value.search_key.trim(),
      text: sendForm.value.text,
      files,
      message_type: messageType,
      mention_names: splitTextList(sendForm.value.mentionNamesText),
      quoted_text: sendForm.value.quoted_text || '',
      quoted_sender: sendForm.value.quoted_sender || '',
      manual: Boolean(sendForm.value.manual),
      bypass_quiet: Boolean(sendForm.value.bypass_quiet),
    })
    lastSendResult.value = resp
    if (resp?.ok) showNotice(resp.message || '发送成功')
    else showError(resp?.message || '发送未通过')
  } catch (e) {
    lastSendResult.value = { ok: false, status: 'error', message: e?.message || '发送请求失败', code: 'request_error' }
    showError(e?.message || '发送请求失败')
  } finally {
    sending.value = false
  }
}

const runRefreshInsights = async () => {
  if (refreshingInsights.value) return
  refreshingInsights.value = true
  try {
    const resp = await api.refreshContactInsights(selectedAccount.value || '')
    if (resp?.ok === false && resp?.message) {
      showError(resp.message)
    } else if (resp) {
      insights.value = resp
      showNotice(resp.isFirstBaseline ? '已建立联系人基线快照，后续刷新将自动对比变化' : '联系人快照差分完成')
    }
  } catch (e) {
    showError(e?.message || '刷新联系人快照失败')
  } finally {
    refreshingInsights.value = false
  }
}

const openInCrm = (ch) => {
  if (!ch?.wxid) return
  void navigateTo({
    path: '/crm',
    query: { tab: 'pools', username: ch.wxid, name: ch.displayName || ch.wxid },
  })
}

let autoSendMessageType = ''
watch(
  () => sendForm.value.filesText,
  (val, oldVal) => {
    const nextFiles = parseAttachmentPaths(val)
    const prevFiles = parseAttachmentPaths(oldVal || '')
    const changed = nextFiles.length !== prevFiles.length || nextFiles.some((f, idx) => f !== prevFiles[idx])
    if (!changed) return
    const currentType = sendForm.value.message_type || 'text'
    if (nextFiles.length) {
      if (currentType === 'text' || (autoSendMessageType && currentType === autoSendMessageType)) {
        const nextType = inferAttachmentMessageType(nextFiles, sendForm.value.text)
        sendForm.value.message_type = nextType
        autoSendMessageType = nextType
      } else {
        autoSendMessageType = ''
      }
    } else if (autoSendMessageType && currentType === autoSendMessageType && ['image', 'video', 'file'].includes(currentType)) {
      sendForm.value.message_type = 'text'
      autoSendMessageType = ''
    }
  }
)

watch(selectedAccount, () => {
  sendTargetSearchSeq += 1
  sendTargetOptions.value = []
  sendTargetLoading.value = false
  sendTargetDropdownOpen.value = false
  broadcastGroupQuery.value = ''
  broadcastGroupOptions.value = []
  broadcastForm.value.groups = []
  void loadSettings()
  if (activeTab.value === 'inbox') void loadInbox()
  if (activeTab.value === 'ai') {
    void loadAutoReply()
    void loadKnowledgeBases()
  }
  if (activeTab.value === 'broadcast') void loadBroadcastPanel()
  if (activeTab.value === 'settings') switchSettingsSubTab(settingsSubTab.value)
})

onBeforeUnmount(() => {
  if (sendTargetSearchTimer) clearTimeout(sendTargetSearchTimer)
  sendTargetSearchTimer = null
})

let lastAutomationRefreshAt = 0
let automationMountedOnce = false

onMounted(async () => {
  await chatAccounts.ensureLoaded()
  fillFileHelper()
  const qTab = String(route.query?.tab || '').trim()
  if (qTab && (['inbox', 'ai', 'broadcast', 'settings'].includes(qTab) || SETTINGS_SUB_IDS.has(qTab))) {
    switchTab(qTab)
  } else {
    await loadInbox()
  }
  lastAutomationRefreshAt = Date.now()
  automationMountedOnce = true
})

onActivated(() => {
  if (!automationMountedOnce) return
  if (!String(route.path || '').startsWith('/automation')) return
  const qTab = String(route.query?.tab || '').trim()
  if (qTab && (['inbox', 'ai', 'broadcast', 'settings'].includes(qTab) || SETTINGS_SUB_IDS.has(qTab))) {
    switchTab(qTab)
  }
  if (Date.now() - lastAutomationRefreshAt > 20000) {
    lastAutomationRefreshAt = Date.now()
    if (activeTab.value === 'inbox') void loadInbox()
  }
})
</script>
