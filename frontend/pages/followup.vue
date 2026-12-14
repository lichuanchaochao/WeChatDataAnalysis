<template>
  <div class="h-full flex flex-col min-h-0 bg-[var(--app-bg,#f5f5f5)] text-[var(--app-text-primary,#111)]">
    <!-- 顶栏 -->
    <header class="px-6 py-4 border-b border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex items-center justify-between gap-4 flex-wrap">
      <div>
        <div class="flex items-center gap-2">
          <h1 class="text-lg font-semibold">防漏跟进与承诺中心</h1>
          <span class="px-2 py-0.5 rounded-full text-[11px] bg-[#07c160]/12 text-[#07c160] font-medium">纯本地只读 · 半自动副驾驶</span>
        </div>
        <p class="text-xs text-[var(--app-text-muted,#888)] mt-0.5">
          统一追踪「我未回（真漏）」「对方未回（该催）」与「未兑现承诺」，不自动发消息，所有发送由你本人确认。
        </p>
      </div>
      <div class="flex items-center gap-2">
        <button
          type="button"
          class="px-3.5 py-1.5 rounded-lg bg-[var(--app-accent,#07c160)] text-white text-xs font-medium hover:brightness-95 disabled:opacity-50"
          :disabled="loading"
          @click="loadQueue"
        >
          {{ loading ? '扫描中…' : '刷新扫描' }}
        </button>
      </div>
    </header>

    <div class="flex-1 overflow-y-auto p-6">
      <div class="max-w-5xl mx-auto flex flex-col gap-5">
        <!-- 今日简报统计卡 -->
        <section class="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <button type="button" class="text-left rounded-xl border p-3.5 bg-[var(--app-surface,#fff)] transition" :class="activeTab === 'need_reply' ? 'border-rose-400 ring-1 ring-rose-200' : 'border-[var(--app-border,#e5e7eb)]'" @click="activeTab = 'need_reply'">
            <div class="text-xs text-[var(--app-text-muted,#888)]">真漏 · 待我回复</div>
            <div class="text-2xl font-semibold text-rose-600 mt-1">{{ summary.needReplyCount || 0 }}</div>
          </button>
          <button type="button" class="text-left rounded-xl border p-3.5 bg-[var(--app-surface,#fff)] transition" :class="activeTab === 'need_nudge' ? 'border-amber-400 ring-1 ring-amber-200' : 'border-[var(--app-border,#e5e7eb)]'" @click="activeTab = 'need_nudge'">
            <div class="text-xs text-[var(--app-text-muted,#888)]">该催 · 等待对方</div>
            <div class="text-2xl font-semibold text-amber-600 mt-1">{{ summary.needNudgeCount || 0 }}</div>
          </button>
          <button type="button" class="text-left rounded-xl border p-3.5 bg-[var(--app-surface,#fff)] transition" :class="activeTab === 'promises' ? 'border-[var(--app-accent,#07c160)] ring-1 ring-[#07c160]/25' : 'border-[var(--app-border,#e5e7eb)]'" @click="activeTab = 'promises'">
            <div class="text-xs text-[var(--app-text-muted,#888)]">待确认承诺</div>
            <div class="text-2xl font-semibold text-blue-600 mt-1">{{ summary.pendingPromiseCount || 0 }}</div>
          </button>
          <button type="button" class="text-left rounded-xl border p-3.5 bg-[var(--app-surface,#fff)] transition" :class="activeTab === 'promises' ? 'border-[var(--app-accent,#07c160)]' : 'border-[var(--app-border,#e5e7eb)]'" @click="activeTab = 'promises'">
            <div class="text-xs text-[var(--app-text-muted,#888)]">进行中承诺</div>
            <div class="text-2xl font-semibold text-emerald-600 mt-1">{{ summary.activePromiseCount || 0 }}</div>
          </button>
        </section>

        <div v-if="notice" class="text-xs px-3 py-2 rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200">{{ notice }}</div>
        <div v-if="errorMsg" class="text-xs px-3 py-2 rounded-lg bg-rose-50 text-rose-600 border border-rose-200">{{ errorMsg }}</div>

        <!-- 页签栏 -->
        <nav class="border-b border-[var(--app-border,#e5e7eb)] flex items-center gap-6 text-xs">
          <button type="button" class="pb-2.5 border-b-2 font-medium" :class="activeTab === 'need_reply' ? 'border-rose-500 text-rose-600' : 'border-transparent text-[var(--app-text-secondary,#666)]'" @click="activeTab = 'need_reply'">
            真漏 · 待我回复 ({{ needReply.length }})
          </button>
          <button type="button" class="pb-2.5 border-b-2 font-medium" :class="activeTab === 'need_nudge' ? 'border-amber-500 text-amber-600' : 'border-transparent text-[var(--app-text-secondary,#666)]'" @click="activeTab = 'need_nudge'">
            该催 · 等待对方 ({{ needNudge.length }})
          </button>
          <button type="button" class="pb-2.5 border-b-2 font-medium" :class="activeTab === 'promises' ? 'border-[var(--app-accent,#07c160)] text-[var(--app-accent,#07c160)]' : 'border-transparent text-[var(--app-text-secondary,#666)]'" @click="activeTab = 'promises'">
            承诺追踪台账 ({{ promises.length }})
          </button>
        </nav>

        <!-- 1. 真漏 · 待我回复 -->
        <section v-if="activeTab === 'need_reply'" class="flex flex-col gap-2.5">
          <div v-if="!loading && !needReply.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-12 bg-[var(--app-surface,#fff)] rounded-xl border border-[var(--app-border,#e5e7eb)]">
            太棒了！当前没有漏回的私聊或重点群消息。
          </div>
          <article v-for="item in needReply" :key="item.username" class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex items-start justify-between gap-4 flex-wrap">
            <div class="flex items-start gap-3 min-w-0 flex-1">
              <div class="w-10 h-10 rounded-full overflow-hidden bg-gray-200 shrink-0 flex items-center justify-center text-xs font-semibold" :class="{ 'privacy-blur': privacyMode }">
                <img v-if="item.avatar" :src="item.avatar" alt="" class="w-full h-full object-cover" />
                <span v-else>{{ (item.displayName || item.username || '?').slice(0, 1) }}</span>
              </div>
              <div class="min-w-0 flex-1">
                <div class="flex items-center gap-2 flex-wrap">
                  <span class="text-sm font-semibold" :class="{ 'privacy-blur': privacyMode }">{{ item.displayName }}</span>
                  <span v-if="item.priority === 'high'" class="px-1.5 py-0.5 rounded text-[10px] bg-rose-100 text-rose-700 font-medium">重要客户</span>
                  <span v-if="item.stage" class="px-1.5 py-0.5 rounded text-[10px] bg-blue-50 text-blue-700">{{ item.stage }}</span>
                  <span class="text-[11px] text-rose-600 font-medium">已等待 {{ item.waitText }}</span>
                </div>
                <div class="text-[11px] text-[var(--app-text-muted,#666)] mt-1">
                  为什么提醒：{{ item.reason }}
                </div>
                <p v-if="item.lastMsgText" class="text-xs text-[var(--app-text-secondary,#333)] mt-1.5 bg-[var(--app-surface-subtle,#f8fafc)] px-2.5 py-1.5 rounded-md truncate" :class="{ 'privacy-blur': privacyMode }">
                  “{{ item.lastMsgText }}”
                </p>
              </div>
            </div>
            <div class="flex items-center gap-1.5 shrink-0">
              <select
                :value="item.priority"
                aria-label="客户重要度"
                class="h-7 px-1.5 text-[11px] rounded border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]"
                @change="updatePriority(item.username, $event.target.value)"
              >
                <option value="high">高重要度</option>
                <option value="normal">普通</option>
                <option value="low">低</option>
              </select>
              <button type="button" class="px-3 py-1 rounded-md bg-[var(--app-accent,#07c160)] text-white text-xs font-medium" @click="goChat(item.username)">
                去聊天回复
              </button>
              <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] text-xs hover:border-[var(--app-accent,#07c160)]" @click="markHandled(item.username, 'done', item.lastMsgTime)">
                标已处理
              </button>
              <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] text-xs text-[var(--app-text-muted,#666)]" @click="markHandled(item.username, 'snoozed', item.lastMsgTime)">
                无需回复
              </button>
            </div>
          </article>
        </section>

        <!-- 2. 该催 · 等待对方 -->
        <section v-else-if="activeTab === 'need_nudge'" class="flex flex-col gap-2.5">
          <div v-if="!loading && !needNudge.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-12 bg-[var(--app-surface,#fff)] rounded-xl border border-[var(--app-border,#e5e7eb)]">
            当前没有超期未回复的待催促会话（重要客户 4 小时 / 普通客户 24 小时自动进入本列表，对方回复后自动消除）。
          </div>
          <article v-for="item in needNudge" :key="item.username" class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex items-start justify-between gap-4 flex-wrap">
            <div class="flex items-start gap-3 min-w-0 flex-1">
              <div class="w-10 h-10 rounded-full overflow-hidden bg-gray-200 shrink-0 flex items-center justify-center text-xs font-semibold" :class="{ 'privacy-blur': privacyMode }">
                <img v-if="item.avatar" :src="item.avatar" alt="" class="w-full h-full object-cover" />
                <span v-else>{{ (item.displayName || item.username || '?').slice(0, 1) }}</span>
              </div>
              <div class="min-w-0 flex-1">
                <div class="flex items-center gap-2">
                  <span class="text-sm font-semibold" :class="{ 'privacy-blur': privacyMode }">{{ item.displayName }}</span>
                  <span class="text-[11px] text-amber-600 font-medium">对方已 {{ item.waitText }} 未回</span>
                </div>
                <div class="text-[11px] text-[var(--app-text-muted,#666)] mt-1">{{ item.reason }}</div>
                <p v-if="item.lastMsgText" class="text-xs text-[var(--app-text-secondary,#333)] mt-1.5 bg-[var(--app-surface-subtle,#f8fafc)] px-2.5 py-1.5 rounded-md truncate" :class="{ 'privacy-blur': privacyMode }">
                  我最后发：“{{ item.lastMsgText }}”
                </p>
              </div>
            </div>
            <div class="flex items-center gap-1.5 shrink-0">
              <button type="button" class="px-3 py-1 rounded-md bg-amber-500 text-white text-xs font-medium" @click="goChat(item.username)">
                去聊天跟进
              </button>
              <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] text-xs" @click="markHandled(item.username, 'done', item.lastMsgTime)">
                结束本轮
              </button>
            </div>
          </article>
        </section>

        <!-- 3. 承诺追踪台账 -->
        <section v-else class="flex flex-col gap-4">
          <form class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 grid grid-cols-1 sm:grid-cols-12 gap-2.5 items-end" @submit.prevent="submitNewPromise">
            <div class="sm:col-span-2">
              <label class="block text-[11px] text-[var(--app-text-muted,#888)] mb-1">责任方</label>
              <select v-model="newPromise.owner" class="w-full h-8 px-2 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]">
                <option value="me">我答应的</option>
                <option value="other">对方答应的</option>
              </select>
            </div>
            <div class="sm:col-span-3">
              <label class="block text-[11px] text-[var(--app-text-muted,#888)] mb-1">对方名称/微信号</label>
              <input v-model="newPromise.displayName" type="text" placeholder="如：张总" class="w-full h-8 px-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </div>
            <div class="sm:col-span-4">
              <label class="block text-[11px] text-[var(--app-text-muted,#888)] mb-1">承诺内容</label>
              <input v-model="newPromise.content" type="text" placeholder="如：周五前发最终报价方案" class="w-full h-8 px-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </div>
            <div class="sm:col-span-2">
              <label class="block text-[11px] text-[var(--app-text-muted,#888)] mb-1">截止日期（可选）</label>
              <input v-model="newPromise.dueDate" type="date" class="w-full h-8 px-2 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </div>
            <div class="sm:col-span-1">
              <button type="submit" class="w-full h-8 rounded-md bg-[var(--app-accent,#07c160)] text-white text-xs font-medium" :disabled="!newPromise.content.trim()">新增</button>
            </div>
          </form>

          <div v-if="!promises.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-10 bg-[var(--app-surface,#fff)] rounded-xl border border-[var(--app-border,#e5e7eb)]">
            暂无承诺记录。可在上方手动添加，或在聊天页点击「帮我回 → 抽取承诺到待办」自动识别。
          </div>

          <article v-for="p in promises" :key="p.id" class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-3.5 flex items-start justify-between gap-3 flex-wrap">
            <div class="min-w-0 flex-1">
              <div class="flex items-center gap-2 flex-wrap">
                <span class="px-1.5 py-0.5 rounded text-[10px] font-medium" :class="p.owner === 'me' ? 'bg-rose-50 text-rose-700' : 'bg-blue-50 text-blue-700'">
                  {{ p.owner === 'me' ? '我答应' : '对方答应' }}
                </span>
                <span class="px-1.5 py-0.5 rounded text-[10px]" :class="p.status === 'pending_confirm' ? 'bg-amber-100 text-amber-800' : p.status === 'done' ? 'bg-emerald-100 text-emerald-700' : 'bg-gray-100 text-gray-700'">
                  {{ p.status === 'pending_confirm' ? '待确认' : p.status === 'done' ? '已兑现' : '进行中' }}
                </span>
                <span class="text-xs font-semibold" :class="{ 'privacy-blur': privacyMode }">{{ p.displayName }}</span>
                <span v-if="p.dueAtText" class="text-[11px] text-amber-600">截止：{{ p.dueAtText }}</span>
              </div>
              <div class="text-xs font-medium mt-1.5" :class="{ 'line-through opacity-60': p.status === 'done', 'privacy-blur': privacyMode }">
                {{ p.content }}
              </div>
              <p v-if="p.quote" class="text-[11px] text-[var(--app-text-muted,#777)] italic mt-1" :class="{ 'privacy-blur': privacyMode }">
                原文：“{{ p.quote }}”
              </p>
            </div>
            <div class="flex items-center gap-1.5 shrink-0">
              <button v-if="p.status === 'pending_confirm'" type="button" class="px-2.5 py-1 rounded bg-[var(--app-accent,#07c160)] text-white text-xs" @click="setPromiseStatus(p.id, 'active')">
                确认加入待办
              </button>
              <button v-if="p.status === 'active'" type="button" class="px-2.5 py-1 rounded bg-emerald-600 text-white text-xs" @click="setPromiseStatus(p.id, 'done')">
                标已兑现
              </button>
              <button v-if="p.username && !p.username.startsWith('manual:')" type="button" class="px-2 py-1 rounded border border-[var(--app-border,#e5e7eb)] text-xs" @click="goChat(p.username)">
                原会话
              </button>
              <button type="button" class="px-2 py-1 rounded text-xs text-rose-500 hover:bg-rose-50" @click="removePromise(p.id)">
                删除
              </button>
            </div>
          </article>
        </section>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useApi } from '~/composables/useApi'
import { useChatAccountsStore } from '~/stores/chatAccounts'
import { usePrivacyStore } from '~/stores/privacy'

useHead({ title: '防漏跟进与承诺中心 - 微信数据分析工具' })

const api = useApi()
const chatAccounts = useChatAccountsStore()
const { selectedAccount } = storeToRefs(chatAccounts)
const privacyStore = usePrivacyStore()
const { privacyMode } = storeToRefs(privacyStore)

const activeTab = ref('need_reply')
const loading = ref(false)
const notice = ref('')
const errorMsg = ref('')

const summary = ref({ needReplyCount: 0, needNudgeCount: 0, pendingPromiseCount: 0, activePromiseCount: 0 })
const needReply = ref([])
const needNudge = ref([])
const promises = ref([])

const newPromise = ref({ owner: 'me', displayName: '', content: '', dueDate: '' })

const loadQueue = async () => {
  await chatAccounts.ensureLoaded()
  if (!selectedAccount.value) return
  loading.value = true
  errorMsg.value = ''
  try {
    const resp = await api.getCopilotQueue(selectedAccount.value, 60)
    summary.value = resp?.summary || summary.value
    needReply.value = Array.isArray(resp?.needReply) ? resp.needReply : []
    needNudge.value = Array.isArray(resp?.needNudge) ? resp.needNudge : []
    promises.value = Array.isArray(resp?.promises) ? resp.promises : []
  } catch (e) {
    errorMsg.value = e?.message || '扫描防漏跟进队列失败'
  } finally {
    loading.value = false
  }
}

const markHandled = async (username, status, lastMsgTime) => {
  try {
    await api.updateCopilotSessionState(username, {
      account: selectedAccount.value,
      status,
      last_handled_msg_time: Math.max(Number(lastMsgTime || 0), Math.floor(Date.now() / 1000)),
    })
    notice.value = status === 'done' ? '已标记处理完成' : '已标记无需回复'
    await loadQueue()
  } catch {}
}

const updatePriority = async (username, priority) => {
  try {
    await api.updateCopilotSessionState(username, { account: selectedAccount.value, priority })
    await loadQueue()
  } catch {}
}

const submitNewPromise = async () => {
  if (!newPromise.value.content.trim() || !selectedAccount.value) return
  const dueAt = newPromise.value.dueDate
    ? Math.floor(new Date(`${newPromise.value.dueDate}T18:00:00`).getTime() / 1000)
    : 0
  const name = newPromise.value.displayName.trim() || '手动记录'
  try {
    await api.createCopilotPromise({
      account: selectedAccount.value,
      username: `manual:${name}`,
      display_name: name,
      owner: newPromise.value.owner,
      content: newPromise.value.content.trim(),
      due_at: dueAt,
      status: 'active',
    })
    newPromise.value = { owner: 'me', displayName: '', content: '', dueDate: '' }
    notice.value = '已添加承诺记录'
    await loadQueue()
  } catch (e) {
    errorMsg.value = e?.message || '新增承诺失败'
  }
}

const setPromiseStatus = async (id, status) => {
  try {
    await api.updateCopilotPromise(id, { status })
    await loadQueue()
  } catch {}
}

const removePromise = async (id) => {
  try {
    await api.deleteCopilotPromise(id)
    await loadQueue()
  } catch {}
}

const goChat = async (username) => {
  if (!username) return
  await navigateTo(`/chat/${encodeURIComponent(username)}`)
}

watch(selectedAccount, () => { void loadQueue() })
onMounted(() => { void loadQueue() })
</script>
