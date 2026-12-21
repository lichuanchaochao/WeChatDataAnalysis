<template>
  <aside
    v-if="open"
    class="w-[380px] shrink-0 border-l border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex flex-col min-h-0 text-[var(--app-text-primary,#111)]"
    aria-label="AI 帮我回副驾驶"
  >
    <!-- 顶栏 -->
    <header class="px-4 py-3 border-b border-[var(--app-border,#e5e7eb)] flex items-center justify-between gap-2">
      <div class="min-w-0">
        <div class="text-sm font-semibold flex items-center gap-1.5">
          <span>AI 帮我回</span>
          <span class="px-1.5 py-0.5 rounded text-[10px] bg-[#07c160]/12 text-[#07c160] font-medium">半自动</span>
        </div>
        <div class="text-[11px] text-[var(--app-text-muted,#888)] truncate">
          {{ contact?.name || contact?.username || '请先选择会话' }}
        </div>
      </div>
      <button type="button" class="text-xs px-2 py-1 rounded hover:bg-[var(--app-hover,rgba(128,128,128,0.1))]" @click="emit('close')">
        关闭
      </button>
    </header>

    <div class="flex-1 overflow-y-auto p-3.5 flex flex-col gap-3">
      <!-- 5 个高频意图快选 -->
      <div>
        <div class="text-[11px] text-[var(--app-text-muted,#888)] mb-1.5">回复意图（点选比调语气更快）</div>
        <div class="flex flex-wrap gap-1.5">
          <button
            v-for="opt in intentOptions"
            :key="opt.value"
            type="button"
            class="px-2.5 py-1 rounded-md text-xs border transition-colors"
            :class="intent === opt.value ? 'border-[var(--app-accent,#07c160)] bg-[#07c160]/10 text-[var(--app-accent,#07c160)] font-medium' : 'border-[var(--app-border,#e5e7eb)] text-[var(--app-text-secondary,#555)] hover:border-gray-300'"
            @click="intent = opt.value"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>

      <!-- 一句话补充意图 + 知识库 + 脱敏开关 -->
      <div class="flex flex-col gap-2">
        <input
          v-model="customNote"
          type="text"
          placeholder="可选：补充一句你想表达的要点（如：明天下午3点发报价）"
          class="h-8 px-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] outline-none focus:border-[var(--app-accent,#07c160)]"
        />

        <div class="flex items-center gap-2">
          <select
            v-model="knowledgeBaseId"
            aria-label="关联本地知识库"
            class="flex-1 h-8 px-2 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] outline-none focus:border-[var(--app-accent,#07c160)]"
          >
            <option value="">不引用知识库（仅聊天+画像）</option>
            <option v-for="kb in knowledgeBases" :key="kb.id" :value="kb.id">知识库：{{ kb.name }}</option>
          </select>

          <label class="flex items-center gap-1 text-[11px] text-[var(--app-text-secondary,#555)] shrink-0 cursor-pointer" title="将每条回复拆成 2~3 条 ≤30 字自然短句，像真人微信连发">
            <input v-model="salesChampionMode" type="checkbox" />
            <span>销冠短句</span>
          </label>

          <label class="flex items-center gap-1 text-[11px] text-[var(--app-text-secondary,#555)] shrink-0 cursor-pointer" title="发给云端模型前自动隐藏手机号、证件号、银行卡和邮箱">
            <input v-model="redactSensitive" type="checkbox" />
            <span>脱敏</span>
          </label>
        </div>

        <button
          type="button"
          class="h-9 rounded-lg bg-[var(--app-accent,#07c160)] text-white text-xs font-medium hover:brightness-95 disabled:opacity-50"
          :disabled="loading || !contact?.username"
          @click="generate(true)"
        >
          {{ loading ? '正在结合上下文生成 3 种立场草稿…' : '生成 3 条回复草稿' }}
        </button>
      </div>

      <div v-if="notice" class="text-xs px-2.5 py-2 rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200">{{ notice }}</div>
      <div v-if="errorMsg" class="text-xs px-2.5 py-2 rounded-lg bg-rose-50 text-rose-600 border border-rose-200">{{ errorMsg }}</div>

      <!-- 春阳 5 大红线完整人工接管包（Handoff Pack） -->
      <div v-if="result?.handoffPack" class="rounded-xl border border-rose-300 bg-rose-50/95 p-3 flex flex-col gap-2">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-semibold text-rose-700">🚨 命中人工接管红线 · 完整交接包</span>
          <span class="px-1.5 py-0.5 rounded bg-rose-600 text-white text-[10px] font-medium">{{ result.handoffPack.sla || '15分钟内人工接管' }}</span>
        </div>
        <div v-for="w in (result.handoffPack.triggers || result.redlineWarnings || [])" :key="w.id" class="text-[11px] text-rose-700 leading-4">
          <span class="font-semibold">{{ w.label }}</span>（命中：{{ w.matched }}）— {{ w.advice }}
        </div>
        <div v-if="result.handoffPack.lastCustomerQuote" class="text-[11px] px-2 py-1.5 rounded bg-white/80 border border-rose-200 text-rose-900">
          <span class="font-medium">对方原话：</span>{{ result.handoffPack.lastCustomerQuote }}
        </div>
        <div v-if="result.handoffPack.keyFacts?.length" class="text-[11px] text-rose-900">
          <span class="font-medium">已确认硬事实：</span>{{ result.handoffPack.keyFacts.join('；') }}
        </div>
        <div v-if="result.handoffPack.taboos?.length" class="text-[11px] text-rose-900">
          <span class="font-medium">客户雷区/禁忌：</span>{{ result.handoffPack.taboos.join('；') }}
        </div>
        <div v-if="result.handoffPack.unfulfilledPromises?.length" class="text-[11px] text-rose-900">
          <span class="font-medium">历史承诺：</span>{{ result.handoffPack.unfulfilledPromises.join('；') }}
        </div>
        <div v-if="result.handoffPack.suggestedHumanFirstLine" class="rounded-lg bg-white border border-rose-200 p-2 flex flex-col gap-1.5">
          <div class="text-[10.5px] font-medium text-rose-700">建议人工第一句（安抚/接管）：</div>
          <div class="text-xs text-[var(--app-text-primary,#111)] leading-5">{{ result.handoffPack.suggestedHumanFirstLine }}</div>
          <div class="flex items-center justify-end gap-1.5 flex-wrap">
            <button
              type="button"
              class="px-2 py-1 rounded border border-[var(--app-accent,#07c160)] bg-[var(--app-accent,#07c160)]/10 text-[var(--app-accent,#07c160)] text-[11px] font-medium hover:bg-[var(--app-accent,#07c160)]/20"
              @click="onInsertSingleBubble(result.handoffPack.suggestedHumanFirstLine, 'handoff-first')"
            >
              {{ insertedBubbleKey === 'handoff-first' ? '已填入 ✓' : '填入输入框' }}
            </button>
            <button
              type="button"
              class="px-2 py-1 rounded bg-rose-600 text-white text-[11px] hover:brightness-95"
              @click="copySingleBubble(result.handoffPack.suggestedHumanFirstLine, 'handoff-first')"
            >
              {{ copiedBubbleKey === 'handoff-first' ? '已复制 ✓' : '复制人工第一句' }}
            </button>
            <button
              type="button"
              class="px-2 py-1 rounded border border-rose-300 bg-white text-rose-700 text-[11px] hover:bg-rose-50"
              @click="logTouchSent(result.handoffPack.suggestedHumanFirstLine, 'handoff', true)"
            >
              标记人工已发
            </button>
          </div>
        </div>
      </div>
      <div v-else-if="result?.redlineWarnings?.length" class="rounded-lg border border-rose-300 bg-rose-50 p-2.5 flex flex-col gap-1.5">
        <div class="text-xs font-semibold text-rose-700 flex items-center gap-1.5">
          <span>⚠️ 命中人工接管红线（建议亲自把关）</span>
        </div>
        <div v-for="w in result.redlineWarnings" :key="w.id" class="text-[11px] text-rose-700 leading-4">
          <span class="font-medium">{{ w.label }}</span>（{{ w.matched }}）：{{ w.advice }}
        </div>
      </div>

      <!-- 禁句代码级拦截提示 -->
      <div v-if="result?.interceptedPhrases?.length" class="text-[11px] px-2.5 py-1.5 rounded-lg bg-amber-50 text-amber-800 border border-amber-200">
        🛡️ 已自动代码级拦截群发禁句：{{ result.interceptedPhrases.join('、') }}
      </div>

      <!-- 过期提示 -->
      <div v-if="result?.stale" class="text-xs px-2.5 py-2 rounded-lg bg-amber-50 text-amber-800 border border-amber-200 flex items-center justify-between gap-2">
        <span>会话已有新消息，当前草稿可能已过期</span>
        <button type="button" class="underline font-medium shrink-0" @click="generate(true)">重新生成</button>
      </div>

      <!-- 对话摘要与依据来源 -->
      <div v-if="result" class="rounded-lg border border-[var(--app-border,#eee)] bg-[var(--app-surface-subtle,#f8fafc)] p-3 flex flex-col gap-1.5">
        <div v-if="result.summary" class="text-xs leading-5 text-[var(--app-text-secondary,#333)]">
          <span class="font-semibold text-[var(--app-text-primary,#111)]">摘要：</span>{{ result.summary }}
        </div>
        <div class="flex flex-wrap gap-1 pt-0.5">
          <span
            v-for="(src, idx) in (result.sources || [])"
            :key="idx"
            class="px-1.5 py-0.5 rounded text-[10px] bg-white border border-[var(--app-border,#e5e7eb)] text-[var(--app-text-muted,#666)]"
          >
            {{ src }}
          </span>
        </div>
      </div>

      <!-- 3 种立场草稿卡 -->
      <div v-if="result?.drafts?.length" class="flex flex-col gap-2.5">
        <article
          v-for="(d, idx) in result.drafts"
          :key="idx"
          class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-3 flex flex-col gap-2"
        >
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-1.5">
              <span class="text-xs font-semibold">{{ d.stance }}</span>
              <span class="px-1.5 py-0.5 rounded text-[10px] bg-[#07c160]/10 text-[#07c160]">{{ d.tag }}</span>
            </div>
            <span v-if="d.placeholders?.length" class="text-[10px] text-amber-600 font-medium">
              含 {{ d.placeholders.length }} 处待填
            </span>
          </div>

          <!-- 销冠短句分条逐句一键复制 -->
          <div v-if="salesChampionMode && d.bubbles?.length > 1" class="flex flex-col gap-1.5">
            <div
              v-for="(bubble, bIdx) in d.bubbles"
              :key="bIdx"
              class="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-[#95ec69]/25 border border-[#07c160]/25 text-xs"
            >
              <span class="leading-5 flex-1">{{ bubble }}</span>
              <div class="shrink-0 flex items-center gap-1">
                <button
                  type="button"
                  class="px-2 py-0.5 rounded bg-[var(--app-accent,#07c160)] text-white text-[10px] hover:brightness-95"
                  @click="onInsertSingleBubble(bubble, `${idx}-${bIdx}`)"
                >
                  {{ insertedBubbleKey === `${idx}-${bIdx}` ? '已填入 ✓' : '填入输入框' }}
                </button>
                <button
                  type="button"
                  class="px-2 py-0.5 rounded bg-white border border-[var(--app-border,#e5e7eb)] text-[10px] hover:border-[var(--app-accent,#07c160)]"
                  @click="copySingleBubble(bubble, `${idx}-${bIdx}`)"
                >
                  {{ copiedBubbleKey === `${idx}-${bIdx}` ? '已复制 ✓' : `复制第${bIdx + 1}条` }}
                </button>
              </div>
            </div>
          </div>

          <textarea
            v-model="d.text"
            rows="3"
            class="w-full text-xs leading-5 p-2 rounded-md border border-[var(--app-border,#eee)] bg-[var(--app-surface-subtle,#fafafa)] outline-none focus:border-[var(--app-accent,#07c160)]"
          />

          <div class="flex items-center justify-between gap-2 flex-wrap">
            <button
              type="button"
              class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] text-[11px] text-[var(--app-text-secondary,#555)] hover:border-[var(--app-accent,#07c160)] hover:text-[var(--app-accent,#07c160)]"
              @click="logTouchSent(d.text, 'copilot_draft', Boolean(result?.handoffPack))"
            >
              {{ loggedIdx === idx ? '已回填复盘 ✓' : '标记已发送' }}
            </button>
            <div class="flex items-center gap-1.5">
              <button
                type="button"
                class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] text-[11px] text-[var(--app-text-secondary,#555)] hover:border-[var(--app-accent,#07c160)] hover:text-[var(--app-accent,#07c160)]"
                @click="onCopyDraft(d)"
              >
                {{ copiedIndex === idx ? '已复制 ✓' : '合并复制' }}
              </button>
              <button
                type="button"
                class="px-3 py-1 rounded-md bg-[var(--app-accent,#07c160)] text-white text-xs font-medium hover:brightness-95"
                @click="onInsertDraft(d)"
              >
                {{ insertedIndex === idx ? '已填入 ✓' : '填入输入框' }}
              </button>
            </div>
          </div>
        </article>
      </div>

      <!-- 会话闭环操作 -->
      <div v-if="contact?.username" class="border-t border-[var(--app-border,#e5e7eb)] pt-3 flex flex-wrap gap-1.5">
        <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] text-xs hover:border-[var(--app-accent,#07c160)]" @click="markSession('done')">
          标为已处理
        </button>
        <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] text-xs hover:border-amber-400" @click="markSession('snoozed', '用户标记无需回复')">
          无需回复
        </button>
        <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] text-xs hover:border-[var(--app-accent,#07c160)]" :disabled="extracting" @click="extractPromisesNow">
          {{ extracting ? '抽取承诺中…' : '抽取承诺到待办' }}
        </button>
      </div>
    </div>

    <!-- 底部只读信任声明 -->
    <footer class="px-3.5 py-2 border-t border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] text-[10.5px] text-[var(--app-text-muted,#888)] leading-4">
      只读本机数据 · 不自动发送、不模拟点击、不注入微信进程 · 发送键永远由你本人按下
    </footer>

    <!-- Superhuman 占位符复制前拦截弹窗 -->
    <div v-if="placeholderModalOpen" class="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" @mousedown.self="placeholderModalOpen = false">
      <form class="w-full max-w-sm rounded-xl bg-[var(--app-surface,#fff)] border border-[var(--app-border,#e5e7eb)] shadow-xl p-4 flex flex-col gap-3" @submit.prevent="confirmPlaceholderAction">
        <h3 class="text-sm font-semibold">{{ pendingPlaceholderMode === 'insert' ? '填入前请补全占位符（防误发）' : '复制前请补全占位符（防误发）' }}</h3>
        <div v-for="ph in pendingPlaceholders" :key="ph.token" class="flex flex-col gap-1">
          <label class="text-xs font-medium">{{ ph.label }} <span class="text-[10px] text-[var(--app-text-muted,#888)]">{{ ph.token }}</span></label>
          <input
            v-model="placeholderValues[ph.token]"
            type="text"
            :placeholder="`请输入${ph.label}`"
            class="h-8 px-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] outline-none focus:border-[var(--app-accent,#07c160)]"
          />
        </div>
        <div class="flex justify-end gap-2">
          <button type="button" class="px-3 py-1.5 rounded-md text-xs border border-[var(--app-border,#e5e7eb)]" @click="placeholderModalOpen = false">取消</button>
          <button type="submit" class="px-3.5 py-1.5 rounded-md text-xs bg-[var(--app-accent,#07c160)] text-white font-medium">{{ pendingPlaceholderMode === 'insert' ? '补全并填入输入框' : '补全并复制' }}</button>
        </div>
      </form>
    </div>
  </aside>
</template>

<script setup>
import { onMounted, ref, watch } from 'vue'
import { useApi } from '~/composables/useApi'

const props = defineProps({
  open: { type: Boolean, default: false },
  account: { type: String, default: '' },
  contact: { type: Object, default: null },
})

const emit = defineEmits(['close', 'insert-draft'])
const api = useApi()

const intentOptions = [
  { value: 'auto', label: '智能判断' },
  { value: 'quote_5step', label: '报价5步' },
  { value: 'quote_diagnose', label: '先问后报' },
  { value: 'hesitation_budget', label: '嫌贵降阶' },
  { value: 'hesitation_decider', label: '找人商量' },
  { value: 'hesitation_compare', label: '比价避坑' },
  { value: 'hesitation_risk', label: '怕没效果' },
  { value: 'hesitation_delay', label: '拖延倒推' },
  { value: 'silent_icebreak', label: '四零件破冰' },
  { value: 'confirm', label: '确认收到' },
  { value: 'schedule', label: '约时间' },
  { value: 'decline', label: '委婉拒绝' },
]

const intent = ref('auto')
const customNote = ref('')
const knowledgeBaseId = ref('')
const redactSensitive = ref(true)
const salesChampionMode = ref(true)
const knowledgeBases = ref([])

const loading = ref(false)
const extracting = ref(false)
const result = ref(null)
const errorMsg = ref('')
const notice = ref('')
const copiedIndex = ref(-1)
const copiedBubbleKey = ref('')
const insertedIndex = ref(-1)
const insertedBubbleKey = ref('')
const loggedIdx = ref(-1)

const logTouchSent = async (text, actionType = 'copilot_draft', redlineHit = false) => {
  if (!props.account || !props.contact?.username) return
  try {
    await api.recordCrmTouchLog({
      account: props.account,
      username: props.contact.username,
      display_name: props.contact.name || props.contact.username,
      channel: '1v1',
      action_type: actionType,
      content_snapshot: String(text || '').slice(0, 240),
      outcome: 'sent',
      redline_hit: redlineHit,
    })
    const idx = (result.value?.drafts || []).findIndex((d) => d.text === text)
    if (idx >= 0) loggedIdx.value = idx
    notice.value = '已记录为「人工已发送」，将自动计入「私域营销 → 周复盘」转化统计'
  } catch (e) {
    errorMsg.value = e?.data?.detail || e?.message || '回填发送记录失败'
  }
}

const copySingleBubble = async (text, key) => {
  const phs = findPlaceholders(text)
  if (phs.length) {
    pendingDraft.value = { text }
    pendingDraftIdx.value = -1
    pendingBubbleKey.value = key
    pendingPlaceholderMode.value = 'copy'
    pendingPlaceholders.value = phs
    placeholderValues.value = Object.fromEntries(phs.map((p) => [p.token, '']))
    placeholderModalOpen.value = true
    return
  }
  try {
    await navigator.clipboard.writeText(String(text || ''))
    copiedBubbleKey.value = key
    setTimeout(() => { if (copiedBubbleKey.value === key) copiedBubbleKey.value = '' }, 1800)
  } catch {}
}

const doInsertText = (text, { idx = -1, bubbleKey = '' } = {}) => {
  const clean = String(text || '').trim()
  if (!clean) return
  emit('insert-draft', clean)
  if (idx >= 0) {
    insertedIndex.value = idx
    setTimeout(() => { if (insertedIndex.value === idx) insertedIndex.value = -1 }, 1800)
  }
  if (bubbleKey) {
    insertedBubbleKey.value = bubbleKey
    setTimeout(() => { if (insertedBubbleKey.value === bubbleKey) insertedBubbleKey.value = '' }, 1800)
  }
  notice.value = '已填入底部发送框，微调后点击「发送」即可直发'
}

const onInsertSingleBubble = (text, key) => {
  const phs = findPlaceholders(text)
  if (phs.length) {
    pendingDraft.value = { text }
    pendingDraftIdx.value = -1
    pendingBubbleKey.value = key
    pendingPlaceholderMode.value = 'insert'
    pendingPlaceholders.value = phs
    placeholderValues.value = Object.fromEntries(phs.map((p) => [p.token, '']))
    placeholderModalOpen.value = true
    return
  }
  doInsertText(text, { bubbleKey: key })
}

const placeholderModalOpen = ref(false)
const pendingDraft = ref(null)
const pendingDraftIdx = ref(-1)
const pendingBubbleKey = ref('')
const pendingPlaceholderMode = ref('copy') // 'copy' | 'insert'
const pendingPlaceholders = ref([])
const placeholderValues = ref({})

const loadKnowledgeBases = async () => {
  if (!props.account) return
  try {
    const resp = await api.listKnowledgeBases(props.account)
    knowledgeBases.value = Array.isArray(resp?.bases) ? resp.bases : []
  } catch {}
}

const generate = async (force = false) => {
  if (!props.account || !props.contact?.username || loading.value) return
  loading.value = true
  errorMsg.value = ''
  notice.value = ''
  copiedIndex.value = -1
  try {
    const resp = await api.generateCopilotReplyDrafts({
      account: props.account,
      username: props.contact.username,
      intent: intent.value,
      custom_note: customNote.value,
      knowledge_base_id: knowledgeBaseId.value,
      redact_sensitive: redactSensitive.value,
      sales_champion_mode: salesChampionMode.value,
      force_refresh: force,
    })
    result.value = resp
  } catch (e) {
    errorMsg.value = e?.data?.detail || e?.message || '生成草稿失败，请先在「设置 → AI 服务」配置可用模型'
  } finally {
    loading.value = false
  }
}

const findPlaceholders = (text) => {
  const re = /\[待填(?:[:：]\s*([^\]]+))?\]/g
  const out = []
  const seen = new Set()
  let m
  while ((m = re.exec(String(text || ''))) !== null) {
    if (seen.has(m[0])) continue
    seen.add(m[0])
    out.push({ token: m[0], label: (m[1] || '待补充信息').trim() })
  }
  return out
}

const doCopyText = async (text, idx) => {
  try {
    await navigator.clipboard.writeText(text)
    copiedIndex.value = idx
    notice.value = '已复制到剪贴板，切回微信 Ctrl+V 即可人工确认发送'
  } catch {
    errorMsg.value = '复制失败，请手动选中复制'
  }
}

const onCopyDraft = async (draft) => {
  const idx = (result.value?.drafts || []).indexOf(draft)
  const phs = findPlaceholders(draft.text)
  if (phs.length > 0) {
    pendingDraft.value = draft
    pendingDraftIdx.value = idx
    pendingBubbleKey.value = ''
    pendingPlaceholderMode.value = 'copy'
    pendingPlaceholders.value = phs
    const vals = {}
    for (const p of phs) vals[p.token] = ''
    placeholderValues.value = vals
    placeholderModalOpen.value = true
    return
  }
  await doCopyText(draft.text, idx)
}

const onInsertDraft = (draft) => {
  const idx = (result.value?.drafts || []).indexOf(draft)
  const phs = findPlaceholders(draft.text)
  if (phs.length > 0) {
    pendingDraft.value = draft
    pendingDraftIdx.value = idx
    pendingBubbleKey.value = ''
    pendingPlaceholderMode.value = 'insert'
    pendingPlaceholders.value = phs
    const vals = {}
    for (const p of phs) vals[p.token] = ''
    placeholderValues.value = vals
    placeholderModalOpen.value = true
    return
  }
  doInsertText(draft.text, { idx })
}

const confirmPlaceholderAction = async () => {
  if (!pendingDraft.value) return
  let filled = String(pendingDraft.value.text || '')
  for (const p of pendingPlaceholders.value) {
    const v = String(placeholderValues.value[p.token] || '').trim()
    if (v) filled = filled.split(p.token).join(v)
  }
  pendingDraft.value.text = filled
  placeholderModalOpen.value = false
  if (pendingPlaceholderMode.value === 'insert') {
    doInsertText(filled, { idx: pendingDraftIdx.value, bubbleKey: pendingBubbleKey.value })
  } else if (pendingBubbleKey.value) {
    try {
      await navigator.clipboard.writeText(filled)
      copiedBubbleKey.value = pendingBubbleKey.value
      const k = pendingBubbleKey.value
      setTimeout(() => { if (copiedBubbleKey.value === k) copiedBubbleKey.value = '' }, 1800)
    } catch {}
  } else {
    await doCopyText(filled, pendingDraftIdx.value)
  }
}

const markSession = async (status, reason = '') => {
  if (!props.account || !props.contact?.username) return
  try {
    await api.updateCopilotSessionState(props.contact.username, {
      account: props.account,
      status,
      snooze_reason: reason,
      last_handled_msg_time: Math.floor(Date.now() / 1000),
    })
    notice.value = status === 'done' ? '已标记为已处理，将从待回复队列移除' : '已标记无需回复'
  } catch (e) {
    errorMsg.value = e?.message || '更新状态失败'
  }
}

const extractPromisesNow = async () => {
  if (!props.account || !props.contact?.username || extracting.value) return
  extracting.value = true
  errorMsg.value = ''
  notice.value = ''
  try {
    const resp = await api.extractCopilotPromises({
      account: props.account,
      username: props.contact.username,
      display_name: props.contact.name || props.contact.username,
    })
    const cnt = (resp?.extracted || []).length
    notice.value = cnt > 0 ? `已抽取 ${cnt} 条潜在承诺进入「防漏跟进 → 承诺台账（待确认）」` : '最近聊天中未发现明确的待兑现承诺'
  } catch (e) {
    errorMsg.value = e?.data?.detail || e?.message || '抽取承诺失败'
  } finally {
    extracting.value = false
  }
}

watch(() => props.open, (v) => {
  if (v) {
    void loadKnowledgeBases()
  }
})

watch(() => props.contact?.username, () => {
  result.value = null
  notice.value = ''
  errorMsg.value = ''
  copiedIndex.value = -1
  insertedIndex.value = -1
  insertedBubbleKey.value = ''
})

onMounted(() => {
  if (props.open) void loadKnowledgeBases()
})
</script>
