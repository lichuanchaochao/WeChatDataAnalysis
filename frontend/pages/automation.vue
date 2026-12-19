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
            class="px-3 py-1 rounded-md transition"
            :class="activeTab === tab.id ? 'bg-[var(--app-surface,#fff)] text-[#07c160] font-semibold shadow-xs' : 'text-[var(--app-text-secondary,#666)] hover:text-[var(--app-text-primary,#111)]'"
            @click="switchTab(tab.id)"
          >
            {{ tab.label }}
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
      <!-- ==================== 1. 执行器与防风控总控 ==================== -->
      <div v-if="activeTab === 'governor'" class="max-w-4xl mx-auto flex flex-col gap-4 pb-8">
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
      <div v-else-if="activeTab === 'send'" class="max-w-3xl mx-auto flex flex-col gap-4 pb-8">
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

          <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">目标用户 ID（username）</span>
              <input v-model="sendForm.target_username" type="text" placeholder="如 filehelper 或 wxid_xxx / xxx@chatroom" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">搜索关键词（唯一备注 / 微信号 / 名称）</span>
              <input v-model="sendForm.search_key" type="text" placeholder="如 文件传输助手 或唯一备注名" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[11px] text-[var(--app-text-muted,#777)]">顶栏 OCR 期望校验文本</span>
              <input v-model="sendForm.expect_title" type="text" placeholder="留空默认同搜索关键词" class="h-8 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </label>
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

          <label class="flex flex-col gap-1">
            <span class="text-[11px] text-[var(--app-text-muted,#777)]">本地附件绝对路径（可选，每行一个图片/视频/文件，走 CF_HDROP 粘贴，不碰文件选择弹窗）</span>
            <textarea v-model="sendForm.filesText" rows="2" placeholder="C:\Users\admin\Pictures\test.png" class="p-2 rounded-lg border border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)] font-mono text-[11px] resize-y" />
          </label>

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
      <div v-else-if="activeTab === 'outbox'" class="max-w-5xl mx-auto flex flex-col gap-3 pb-8">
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
          <div v-for="it in outboxItems" :key="it.operationId" class="grid grid-cols-1 md:grid-cols-12 gap-2 px-3 py-2.5 border-b border-[var(--app-border,#f1f5f9)] last:border-b-0 text-xs items-start">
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
      <div v-else-if="activeTab === 'insights'" class="max-w-5xl mx-auto flex flex-col gap-4 pb-8">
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

        <!-- 队列与草稿批准 -->
        <section class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-3 text-xs">
          <div class="flex items-center justify-between gap-2 flex-wrap">
            <div class="text-sm font-semibold">自动回复队列 / 草稿审批 / 倒计时</div>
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

          <div v-if="!autoReplyEvents.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-8 border border-dashed border-[var(--app-border,#e5e7eb)] rounded-lg">
            暂无自动回复记录。开启配置后，客户发来新消息会先合并静默再出现在这里。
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

        <!-- 人工接管锁定 & 联系人覆盖 -->
        <div class="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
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
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useApi } from '~/composables/useApi'
import { useChatAccountsStore } from '~/stores/chatAccounts'

useHead({ title: '自动化中心 - 微信数据分析工具' })

const api = useApi()
const chatAccounts = useChatAccountsStore()
const { selectedAccount } = storeToRefs(chatAccounts)

const tabs = [
  { id: 'governor', label: '⚙️ 执行器与防风控' },
  { id: 'send', label: '🚀 真实发送' },
  { id: 'ai', label: '🤖 AI 自动回复' },
  { id: 'outbox', label: '📜 动作账本' },
  { id: 'insights', label: '🔄 联系人变化' },
]

const adapterModes = [
  { id: 'clipboard_only', label: '仅复制模式', tag: '零触碰', badgeClass: 'bg-gray-100 text-gray-600', desc: '只把内容写入系统剪贴板，完全不碰微信窗口，最安全的兜底模式。' },
  { id: 'win_direct_ocr', label: '4.2.1.11 免 UIA 直发', tag: '主力推荐', badgeClass: 'bg-[#07c160]/15 text-[#07c160]', desc: 'PID/HWND 激活 → Ctrl+F → WinRT OCR 点击本地结果 → 顶栏 OCR 校验 → CF_HDROP / 文本粘贴 → 实时库回读验真。' },
  { id: 'wecom_api', label: '企微 / 外部 Bridge', tag: '零风控插槽', badgeClass: 'bg-blue-100 text-blue-700', desc: '预留标准 HTTP 发送插槽，后续高频群发/自动通过好友可切企业微信官方 API。' },
]

const activeTab = ref('governor')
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
})
const lastSendResult = ref(null)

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
})
const takeovers = ref([])
const contactSettings = ref({})
const autoReplyEvents = ref([])
const eventEdits = ref({})
const eventFilter = ref('')
const savingAi = ref(false)
const processingAi = ref(false)
const actionBusyId = ref('')
const contactOverrideForm = ref({ username: '', mode: 'inherit', enabled: true })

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

const refreshCurrent = async () => {
  if (activeTab.value === 'governor') await loadSettings()
  else if (activeTab.value === 'outbox') await loadOutbox()
  else if (activeTab.value === 'insights') await loadInsights()
  else if (activeTab.value === 'ai') await loadAutoReply()
  else if (activeTab.value === 'send') await loadSettings()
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

const switchTab = (id) => {
  activeTab.value = id
  if (id === 'outbox') void loadOutbox()
  if (id === 'insights') void loadInsights()
  if (id === 'ai') void loadAutoReply()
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
    const files = String(sendForm.value.filesText || '')
      .split(/\r?\n/)
      .map((x) => x.trim())
      .filter(Boolean)
    const resp = await api.sendViaAutomation({
      account: selectedAccount.value || '',
      target_username: sendForm.value.target_username.trim(),
      search_key: sendForm.value.search_key.trim(),
      expect_title: sendForm.value.expect_title.trim() || sendForm.value.search_key.trim(),
      text: sendForm.value.text,
      files,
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

watch(selectedAccount, () => {
  void loadSettings()
})

onMounted(async () => {
  await chatAccounts.ensureLoaded()
  await loadSettings()
  fillFileHelper()
})
</script>
