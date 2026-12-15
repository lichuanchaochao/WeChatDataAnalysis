<template>
  <div class="h-full flex flex-col min-h-0 bg-[var(--app-bg,#f5f5f5)] text-[var(--app-text-primary,#111)]">
    <header class="px-5 py-3.5 border-b border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex items-center justify-between gap-3 shrink-0">
      <div>
        <h1 class="text-base font-semibold flex items-center gap-2">
          <span>回收站</span>
          <span class="px-2 py-0.5 rounded-full text-[11px] bg-gray-100 text-gray-600 font-normal">{{ items.length }} 项</span>
        </h1>
        <p class="text-xs text-[var(--app-text-muted,#888)] mt-0.5">
          所有删除均为本地软删除，绝不破坏原始微信数据库；你可以随时按需恢复联系人或连同聊天记录一起恢复。
        </p>
      </div>
      <button
        type="button"
        class="px-3 py-1.5 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] text-xs hover:border-[#07c160]"
        :disabled="loading"
        @click="loadTrash"
      >
        {{ loading ? '刷新中…' : '刷新列表' }}
      </button>
    </header>

    <div v-if="notice || errorMsg" class="px-5 py-2 text-xs border-b border-[var(--app-border,#e5e7eb)] shrink-0" :class="errorMsg ? 'bg-rose-50 text-rose-700' : 'bg-emerald-50 text-emerald-700'">
      {{ errorMsg || notice }}
    </div>

    <main class="flex-1 min-h-0 overflow-y-auto p-5">
      <div class="max-w-4xl mx-auto">
        <div v-if="loading && !items.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-16">
          正在加载回收站…
        </div>
        <div v-else-if="!items.length" class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] py-16 px-6 text-center flex flex-col items-center gap-2">
          <div class="text-sm font-medium text-[var(--app-text-secondary,#555)]">回收站为空</div>
          <p class="text-xs text-[var(--app-text-muted,#888)] max-w-md">
            在「聊天」左侧会话列表右键点击任意已退出的群聊或联系人，选择「删除记录」后，条目会暂存在这里，随时可恢复。
          </p>
        </div>

        <div v-else class="flex flex-col gap-2.5">
          <article
            v-for="item in items"
            :key="item.username"
            class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] px-4 py-3 flex items-center justify-between gap-3"
          >
            <div class="flex items-center gap-3 min-w-0">
              <div class="w-10 h-10 rounded-lg overflow-hidden bg-gray-200 shrink-0 flex items-center justify-center text-sm font-semibold">
                <img v-if="item.avatar" :src="item.avatar" alt="" class="w-full h-full object-cover" />
                <span v-else>{{ (item.displayName || item.username || '?').slice(0, 1) }}</span>
              </div>
              <div class="min-w-0">
                <div class="flex items-center gap-2 flex-wrap">
                  <span class="text-sm font-semibold truncate">{{ item.displayName }}</span>
                  <span v-if="item.isGroup" class="px-1.5 py-0.2 rounded text-[10px] bg-blue-50 text-blue-600">群聊</span>
                  <span
                    class="px-1.5 py-0.2 rounded text-[10px]"
                    :class="item.clearMessages ? 'bg-amber-50 text-amber-700' : 'bg-gray-100 text-gray-600'"
                  >
                    {{ item.clearMessages ? '删除时已勾选清空聊天信息' : '仅从聊天界面隐藏' }}
                  </span>
                </div>
                <div class="text-[11px] text-[var(--app-text-muted,#888)] mt-0.5">
                  {{ item.username }} · 删除于 {{ formatTime(item.deletedAt) }}
                </div>
              </div>
            </div>

            <div class="flex items-center gap-2 shrink-0">
              <button
                type="button"
                class="px-3 py-1.5 rounded-md bg-[#07c160] text-white text-xs font-medium hover:brightness-95"
                @click="openRestoreModal(item)"
              >
                恢复联系人
              </button>
              <button
                type="button"
                class="px-2.5 py-1.5 rounded-md border border-rose-200 text-rose-600 text-xs hover:bg-rose-50"
                @click="purgeItem(item)"
              >
                移出回收站
              </button>
            </div>
          </article>
        </div>
      </div>
    </main>

    <!-- 恢复联系人确认弹窗（含是否同时恢复聊天记录勾选框） -->
    <div v-if="restoreModalItem" class="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" @mousedown.self="restoreModalItem = null">
      <div class="w-full max-w-md rounded-xl bg-[var(--app-surface,#fff)] border border-[var(--app-border,#e5e7eb)] shadow-xl p-5 flex flex-col gap-3.5">
        <h3 class="text-sm font-semibold">恢复「{{ restoreModalItem.displayName }}」</h3>
        <p class="text-xs text-[var(--app-text-secondary,#555)] leading-5">
          将此{{ restoreModalItem.isGroup ? '群聊' : '联系人' }}重新恢复到聊天列表界面。
        </p>
        <label class="flex items-start gap-2 p-3 rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] cursor-pointer select-none">
          <input v-model="restoreMessagesChecked" type="checkbox" class="mt-0.5 accent-[#07c160]" />
          <div class="text-xs leading-5">
            <div class="font-medium text-[var(--app-text-primary,#111)]">同时恢复聊天记录</div>
            <div class="text-[11px] text-[var(--app-text-muted,#888)]">
              勾选：恢复联系人到聊天界面，并完整恢复其历史聊天记录；不勾选：仅恢复联系人到聊天界面，删除前的旧消息不恢复。
            </div>
          </div>
        </label>
        <div class="flex justify-end gap-2 pt-1">
          <button type="button" class="px-3 py-1.5 rounded-md border border-[var(--app-border,#e5e7eb)] text-xs" @click="restoreModalItem = null">取消</button>
          <button type="button" class="px-4 py-1.5 rounded-md bg-[#07c160] text-white text-xs font-medium" :disabled="restoring" @click="confirmRestore">
            {{ restoring ? '恢复中…' : '确认恢复' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useApi } from '~/composables/useApi'
import { useChatAccountsStore } from '~/stores/chatAccounts'
import { invalidateChatSessionsCache } from '~/composables/chat/useChatSessions'

useHead({ title: '回收站 - 微信数据分析工具' })

const api = useApi()
const chatAccounts = useChatAccountsStore()
const { selectedAccount } = storeToRefs(chatAccounts)

const items = ref([])
const loading = ref(false)
const notice = ref('')
const errorMsg = ref('')
const restoreModalItem = ref(null)
const restoreMessagesChecked = ref(true)
const restoring = ref(false)

const formatTime = (ts) => {
  const n = Number(ts || 0)
  if (!n) return '—'
  return new Date(n * 1000).toLocaleString('zh-CN', { hour12: false })
}

const loadTrash = async () => {
  if (!selectedAccount.value) return
  loading.value = true
  errorMsg.value = ''
  try {
    const resp = await api.listChatTrash(selectedAccount.value)
    items.value = Array.isArray(resp?.items) ? resp.items : []
  } catch (e) {
    errorMsg.value = e?.message || '加载回收站失败'
  } finally {
    loading.value = false
  }
}

const openRestoreModal = (item) => {
  restoreModalItem.value = item
  restoreMessagesChecked.value = true
}

const confirmRestore = async () => {
  if (!restoreModalItem.value || !selectedAccount.value || restoring.value) return
  restoring.value = true
  errorMsg.value = ''
  try {
    await api.restoreChatTrash(restoreModalItem.value.username, {
      account: selectedAccount.value,
      restore_messages: restoreMessagesChecked.value,
    })
    invalidateChatSessionsCache(selectedAccount.value)
    const name = restoreModalItem.value.displayName
    const withMsg = restoreMessagesChecked.value
    restoreModalItem.value = null
    await loadTrash()
    notice.value = withMsg ? `已将「${name}」连同聊天记录完整恢复到聊天界面` : `已仅将「${name}」恢复到聊天界面（旧消息保持隐藏）`
  } catch (e) {
    errorMsg.value = e?.message || '恢复失败'
  } finally {
    restoring.value = false
  }
}

const purgeItem = async (item) => {
  if (!selectedAccount.value) return
  if (process.client && typeof window !== 'undefined') {
    if (!window.confirm(`确定将「${item.displayName}」移出回收站列表吗？`)) return
  }
  try {
    await api.purgeChatTrash(item.username, selectedAccount.value)
    await loadTrash()
    notice.value = `已将「${item.displayName}」移出回收站`
  } catch (e) {
    errorMsg.value = e?.message || '操作失败'
  }
}

watch(selectedAccount, () => { void loadTrash() })
onMounted(async () => {
  await chatAccounts.ensureLoaded()
  await loadTrash()
})
</script>
