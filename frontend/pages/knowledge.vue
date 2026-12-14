<template>
  <div class="h-full flex min-h-0 bg-[var(--app-bg,#f5f5f5)] text-[var(--app-text-primary,#111)]">
    <!-- 左栏：知识库列表 -->
    <aside class="w-60 shrink-0 border-r border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex flex-col min-h-0">
      <div class="p-3 border-b border-[var(--app-border,#e5e7eb)] flex items-center justify-between gap-2">
        <h1 class="text-sm font-semibold">本地知识库</h1>
        <button
          type="button"
          class="px-2.5 py-1 rounded-md bg-[var(--app-accent,#07c160)] text-white text-xs font-medium hover:brightness-95"
          @click="createModalOpen = true"
        >
          + 新建
        </button>
      </div>

      <div class="flex-1 overflow-y-auto p-2 flex flex-col gap-1">
        <div v-if="loadingBases" class="text-xs text-[var(--app-text-muted,#888)] text-center py-6">加载中…</div>
        <div v-else-if="!bases.length" class="text-xs text-[var(--app-text-muted,#888)] text-center py-8 px-3">
          创建知识库后，可将重要群聊、私聊与笔记沉淀为可检索、可带出处问答的本地第二大脑。
        </div>
        <button
          v-for="b in bases"
          :key="b.id"
          type="button"
          class="w-full p-2.5 rounded-lg text-left transition-colors"
          :class="activeBaseId === b.id ? 'bg-[#07c160]/12' : 'hover:bg-[var(--app-hover,rgba(128,128,128,0.08))]'"
          @click="selectBase(b.id)"
        >
          <div class="text-xs font-medium truncate">{{ b.name }}</div>
          <div class="text-[11px] text-[var(--app-text-muted,#888)] mt-0.5">
            {{ b.chunkCount || 0 }} 个片段 · {{ (b.conversations || []).length }} 个关联会话
          </div>
        </button>
      </div>
    </aside>

    <!-- 右栏：知识库工作区 -->
    <main class="flex-1 min-w-0 flex flex-col min-h-0">
      <div v-if="!activeBase" class="flex-1 flex flex-col items-center justify-center text-center text-[var(--app-text-muted,#888)] gap-2 p-6">
        <p class="text-sm font-medium text-[var(--app-text-secondary,#555)]">选择或新建一个本地知识库</p>
        <p class="text-xs max-w-md">纯本地 SQLite + FTS5 切片检索，支持从群聊/私聊一键同步对话片段（12 行/600 字重叠切片）、手动归档笔记与带 `〔来源N〕` 引用的 AI 问答。</p>
      </div>

      <template v-else>
        <!-- 顶栏 -->
        <header class="px-6 py-4 border-b border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex items-center justify-between gap-4 flex-wrap">
          <div class="min-w-0">
            <h2 class="text-base font-semibold truncate">{{ activeBase.name }}</h2>
            <p class="text-xs text-[var(--app-text-muted,#888)] mt-0.5">
              {{ activeBase.chunkCount || 0 }} 个片段 · {{ (activeBase.conversations || []).length }} 个关联会话
              <span v-if="activeBase.description"> · {{ activeBase.description }}</span>
            </p>
          </div>
          <div class="flex items-center gap-2">
            <button
              type="button"
              class="px-3 py-1.5 rounded-lg bg-[var(--app-accent,#07c160)] text-white text-xs font-medium hover:brightness-95 disabled:opacity-50"
              :disabled="syncing || !(activeBase.conversations || []).length"
              @click="syncBase"
            >
              {{ syncing ? '同步切片中…' : '同步关联会话' }}
            </button>
            <button
              type="button"
              class="px-3 py-1.5 rounded-lg border border-rose-200 text-rose-600 text-xs hover:bg-rose-50"
              @click="removeBase"
            >
              删除库
            </button>
          </div>
        </header>

        <!-- 页签栏 -->
        <nav class="px-6 border-b border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex items-center gap-5 text-xs">
          <button
            v-for="t in tabs"
            :key="t.key"
            type="button"
            class="py-2.5 border-b-2 transition-colors font-medium"
            :class="activeTab === t.key ? 'border-[var(--app-accent,#07c160)] text-[var(--app-accent,#07c160)]' : 'border-transparent text-[var(--app-text-secondary,#666)] hover:text-[var(--app-text-primary,#111)]'"
            @click="activeTab = t.key"
          >
            {{ t.label }}
          </button>
        </nav>

        <div v-if="notice" class="mx-6 mt-3 text-xs px-3 py-2 rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200">{{ notice }}</div>
        <div v-if="errorMsg" class="mx-6 mt-3 text-xs px-3 py-2 rounded-lg bg-rose-50 text-rose-600 border border-rose-200">{{ errorMsg }}</div>

        <!-- 页签内容 -->
        <div class="flex-1 overflow-y-auto p-6">
          <!-- 1. 知识问答 -->
          <div v-if="activeTab === 'ask'" class="max-w-4xl mx-auto flex flex-col gap-4">
            <form class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-3" @submit.prevent="askQuestion">
              <textarea
                v-model="questionDraft"
                rows="3"
                placeholder="向本知识库提问（例如：之前群里讨论的最终报价和交付节点是什么？）"
                class="w-full text-xs p-2.5 rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] outline-none focus:border-[var(--app-accent,#07c160)]"
              />
              <div class="flex items-center justify-between">
                <span class="text-[11px] text-[var(--app-text-muted,#888)]">基于本地 FTS5 召回 Top-8 片段并附带 〔来源N〕 出处</span>
                <button
                  type="submit"
                  class="px-4 py-1.5 rounded-lg bg-[var(--app-accent,#07c160)] text-white text-xs font-medium disabled:opacity-50"
                  :disabled="asking || !questionDraft.trim()"
                >
                  {{ asking ? '检索与作答中…' : '提问' }}
                </button>
              </div>
            </form>

            <div v-for="ans in answers" :key="ans.id" class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-3">
              <div class="flex items-start justify-between gap-2">
                <div class="text-xs font-semibold">Q: {{ ans.question }}</div>
                <button type="button" class="text-[11px] text-rose-500 hover:underline shrink-0" @click="removeAnswer(ans.id)">删除</button>
              </div>
              <div class="text-xs leading-6 whitespace-pre-wrap text-[var(--app-text-secondary,#333)]" :class="{ 'privacy-blur': privacyMode }">
                {{ ans.answer }}
              </div>
              <div v-if="ans.citations?.length" class="border-t border-[var(--app-border,#eee)] pt-2.5 flex flex-col gap-1.5">
                <div class="text-[11px] font-medium text-[var(--app-text-muted,#888)]">参考来源</div>
                <div
                  v-for="cit in ans.citations"
                  :key="cit.index + ':' + cit.chunkId"
                  class="text-[11px] p-2 rounded-md bg-[var(--app-surface-subtle,#f8fafc)] flex items-start justify-between gap-2"
                >
                  <div class="min-w-0 flex-1" :class="{ 'privacy-blur': privacyMode }">
                    <span class="font-semibold text-[var(--app-accent,#07c160)] mr-1.5">〔来源{{ cit.index }}〕</span>
                    <span class="font-medium">{{ cit.title || cit.username }}</span>
                    <p class="text-[var(--app-text-muted,#666)] mt-0.5 line-clamp-2">{{ cit.snippet }}</p>
                  </div>
                  <button
                    v-if="cit.username"
                    type="button"
                    class="shrink-0 px-2 py-0.5 rounded border border-[var(--app-border,#e5e7eb)] hover:border-[var(--app-accent,#07c160)]"
                    @click="jumpToChat(cit.username)"
                  >
                    原会话
                  </button>
                </div>
              </div>
            </div>
          </div>

          <!-- 2. 材料与片段 -->
          <div v-else-if="activeTab === 'chunks'" class="max-w-4xl mx-auto flex flex-col gap-4">
            <form class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-2.5" @submit.prevent="submitNote">
              <div class="text-xs font-semibold">手动归档笔记 / 资料片段</div>
              <input
                v-model="noteTitle"
                type="text"
                placeholder="标题（例如：客户需求备忘 / 会议纪要）"
                class="h-8 px-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] outline-none focus:border-[var(--app-accent,#07c160)]"
              />
              <textarea
                v-model="noteContent"
                rows="3"
                placeholder="输入要沉淀进知识库的文本内容…"
                class="p-2.5 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] outline-none focus:border-[var(--app-accent,#07c160)]"
              />
              <div class="flex justify-end">
                <button type="submit" class="px-3.5 py-1.5 rounded-lg bg-[var(--app-accent,#07c160)] text-white text-xs font-medium disabled:opacity-50" :disabled="!noteContent.trim()">
                  加入知识库
                </button>
              </div>
            </form>

            <div class="flex flex-col gap-2">
              <div v-if="!chunks.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-8">
                暂无片段，请点击右上角「同步关联会话」或上方添加笔记。
              </div>
              <article
                v-for="ch in chunks"
                :key="ch.id"
                class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-3.5"
              >
                <div class="flex items-center justify-between gap-2 mb-1.5">
                  <div class="flex items-center gap-2 min-w-0">
                    <span class="px-1.5 py-0.5 rounded text-[10px] bg-gray-100 text-gray-600">{{ ch.sourceType === 'note' ? '笔记' : '对话片段' }}</span>
                    <span class="text-xs font-medium truncate" :class="{ 'privacy-blur': privacyMode }">{{ ch.title || ch.username }}</span>
                  </div>
                  <div class="flex items-center gap-2 shrink-0">
                    <button v-if="ch.username" type="button" class="text-[11px] text-[var(--app-accent,#07c160)] hover:underline" @click="jumpToChat(ch.username)">原会话</button>
                    <button type="button" class="text-[11px] text-rose-500 hover:underline" @click="removeChunk(ch.id)">删除</button>
                  </div>
                </div>
                <pre class="text-xs whitespace-pre-wrap font-sans leading-5 text-[var(--app-text-secondary,#444)]" :class="{ 'privacy-blur': privacyMode }">{{ ch.content }}</pre>
              </article>
            </div>
          </div>

          <!-- 3. 召回测试 -->
          <div v-else-if="activeTab === 'recall'" class="max-w-4xl mx-auto flex flex-col gap-4">
            <form class="flex items-center gap-2" @submit.prevent="runRecallTest">
              <input
                v-model="recallQuery"
                type="search"
                placeholder="输入关键词测试本地 FTS5 召回命中…"
                class="flex-1 h-9 px-3 text-xs rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] outline-none focus:border-[var(--app-accent,#07c160)]"
              />
              <button type="submit" class="h-9 px-4 rounded-lg bg-[var(--app-accent,#07c160)] text-white text-xs font-medium" :disabled="!recallQuery.trim()">
                测试召回
              </button>
            </form>

            <div v-if="recallSubmitted && !recallHits.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-8">
              未召回任何匹配片段
            </div>
            <div v-for="(h, idx) in recallHits" :key="h.id" class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-3.5">
              <div class="flex items-center justify-between gap-2 mb-1">
                <span class="text-xs font-semibold text-[var(--app-accent,#07c160)]">#{{ idx + 1 }} · {{ h.title || h.username }} ({{ h.matchMode }})</span>
                <button v-if="h.username" type="button" class="text-[11px] text-[var(--app-accent,#07c160)] hover:underline" @click="jumpToChat(h.username)">原会话</button>
              </div>
              <pre class="text-xs whitespace-pre-wrap font-sans leading-5 text-[var(--app-text-secondary,#444)]" :class="{ 'privacy-blur': privacyMode }">{{ h.content }}</pre>
            </div>
          </div>

          <!-- 4. 库配置 -->
          <div v-else class="max-w-3xl mx-auto rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-5 flex flex-col gap-4">
            <div>
              <label class="block text-xs font-medium mb-1">知识库名称</label>
              <input v-model="editName" type="text" class="w-full h-9 px-3 text-xs rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </div>
            <div>
              <label class="block text-xs font-medium mb-1">说明</label>
              <input v-model="editDesc" type="text" class="w-full h-9 px-3 text-xs rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]" />
            </div>
            <div>
              <label class="block text-xs font-medium mb-1.5">关联聊天会话（勾选后点击「保存配置」并「同步关联会话」）</label>
              <input
                v-model="convFilter"
                type="search"
                placeholder="筛选群聊或联系人…"
                class="w-full h-8 px-2.5 mb-2 text-xs rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)]"
              />
              <div class="max-h-56 overflow-y-auto border border-[var(--app-border,#e5e7eb)] rounded-lg p-2 flex flex-col gap-1">
                <label
                  v-for="c in filteredContacts"
                  :key="c.username"
                  class="flex items-center gap-2 px-2 py-1 rounded hover:bg-[var(--app-hover,rgba(128,128,128,0.08))] text-xs cursor-pointer"
                >
                  <input type="checkbox" :value="c.username" v-model="editConversations" />
                  <span class="truncate">{{ c.displayName || c.remark || c.nickname || c.username }}</span>
                  <span class="text-[10px] text-[var(--app-text-muted,#888)] ml-auto">{{ c.username }}</span>
                </label>
              </div>
            </div>
            <div class="flex justify-end">
              <button type="button" class="px-4 py-1.5 rounded-lg bg-[var(--app-accent,#07c160)] text-white text-xs font-medium" @click="saveConfig">
                保存配置
              </button>
            </div>
          </div>
        </div>
      </template>
    </main>

    <!-- 新建知识库弹窗 -->
    <div v-if="createModalOpen" class="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" @mousedown.self="createModalOpen = false">
      <form class="w-full max-w-sm rounded-xl bg-[var(--app-surface,#fff)] border border-[var(--app-border,#e5e7eb)] shadow-xl p-4 flex flex-col gap-3" @submit.prevent="submitCreateBase">
        <h3 class="text-sm font-semibold">新建本地知识库</h3>
        <input
          v-model="newBaseName"
          type="text"
          placeholder="名称（例如：项目 A 资料库 / 家人备忘）"
          class="h-9 px-3 text-xs rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] outline-none focus:border-[var(--app-accent,#07c160)]"
        />
        <input
          v-model="newBaseDesc"
          type="text"
          placeholder="简短说明（可选）"
          class="h-9 px-3 text-xs rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] outline-none focus:border-[var(--app-accent,#07c160)]"
        />
        <div class="flex justify-end gap-2">
          <button type="button" class="px-3 py-1.5 rounded-lg text-xs border border-[var(--app-border,#e5e7eb)]" @click="createModalOpen = false">取消</button>
          <button type="submit" class="px-3.5 py-1.5 rounded-lg text-xs bg-[var(--app-accent,#07c160)] text-white font-medium" :disabled="!newBaseName.trim()">创建</button>
        </div>
      </form>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useApi } from '~/composables/useApi'
import { useChatAccountsStore } from '~/stores/chatAccounts'
import { usePrivacyStore } from '~/stores/privacy'

useHead({ title: '本地知识库 - 微信数据分析工具' })

const api = useApi()
const chatAccounts = useChatAccountsStore()
const { selectedAccount } = storeToRefs(chatAccounts)
const privacyStore = usePrivacyStore()
const { privacyMode } = storeToRefs(privacyStore)

const tabs = [
  { key: 'ask', label: '知识问答' },
  { key: 'chunks', label: '材料与片段' },
  { key: 'recall', label: '召回测试' },
  { key: 'config', label: '库配置' },
]

const bases = ref([])
const loadingBases = ref(false)
const activeBaseId = ref('')
const activeTab = ref('ask')
const notice = ref('')
const errorMsg = ref('')

const createModalOpen = ref(false)
const newBaseName = ref('')
const newBaseDesc = ref('')

const chunks = ref([])
const answers = ref([])
const syncing = ref(false)
const asking = ref(false)
const questionDraft = ref('')
const noteTitle = ref('')
const noteContent = ref('')
const recallQuery = ref('')
const recallSubmitted = ref(false)
const recallHits = ref([])

const editName = ref('')
const editDesc = ref('')
const editConversations = ref([])
const allContacts = ref([])
const convFilter = ref('')

const activeBase = computed(() => bases.value.find((b) => b.id === activeBaseId.value) || null)
const filteredContacts = computed(() => {
  const kw = convFilter.value.trim().toLowerCase()
  if (!kw) return allContacts.value.slice(0, 80)
  return allContacts.value
    .filter((c) => String(c.displayName || c.remark || c.nickname || c.username || '').toLowerCase().includes(kw))
    .slice(0, 80)
})

const loadBases = async () => {
  await chatAccounts.ensureLoaded()
  if (!selectedAccount.value) return
  loadingBases.value = true
  try {
    const resp = await api.listKnowledgeBases(selectedAccount.value)
    bases.value = Array.isArray(resp?.bases) ? resp.bases : []
    if (!activeBaseId.value && bases.value.length) {
      await selectBase(bases.value[0].id)
    }
  } finally {
    loadingBases.value = false
  }
}

const loadContactsPool = async () => {
  if (!selectedAccount.value) return
  try {
    const resp = await api.listChatContacts({
      account: selectedAccount.value,
      include_officials: false,
      limit: 300,
      offset: 0,
    })
    allContacts.value = Array.isArray(resp?.contacts) ? resp.contacts : []
  } catch {}
}

const selectBase = async (id) => {
  activeBaseId.value = id
  notice.value = ''
  errorMsg.value = ''
  recallHits.value = []
  recallSubmitted.value = false
  const b = bases.value.find((x) => x.id === id)
  if (b) {
    editName.value = b.name
    editDesc.value = b.description || ''
    editConversations.value = [...(b.conversations || [])]
  }
  try {
    const [chRes, ansRes] = await Promise.all([
      api.listKnowledgeChunks(id, { limit: 80, offset: 0 }),
      api.listKnowledgeAnswers(id),
    ])
    chunks.value = Array.isArray(chRes?.items) ? chRes.items : []
    answers.value = Array.isArray(ansRes?.answers) ? ansRes.answers : []
  } catch (e) {
    errorMsg.value = e?.message || '加载知识库内容失败'
  }
}

const submitCreateBase = async () => {
  if (!newBaseName.value.trim() || !selectedAccount.value) return
  try {
    const resp = await api.createKnowledgeBase({
      account: selectedAccount.value,
      name: newBaseName.value.trim(),
      description: newBaseDesc.value.trim(),
      conversations: [],
    })
    createModalOpen.value = false
    newBaseName.value = ''
    newBaseDesc.value = ''
    await loadBases()
    if (resp?.base?.id) {
      await selectBase(resp.base.id)
      activeTab.value = 'config'
      notice.value = '知识库已创建，请先勾选关联的群聊/联系人并保存'
    }
  } catch (e) {
    errorMsg.value = e?.message || '创建知识库失败'
  }
}

const saveConfig = async () => {
  if (!activeBase.value) return
  notice.value = ''
  errorMsg.value = ''
  try {
    await api.updateKnowledgeBase(activeBase.value.id, {
      name: editName.value.trim(),
      description: editDesc.value.trim(),
      conversations: editConversations.value,
    })
    await loadBases()
    notice.value = '配置已保存，可点击右上角「同步关联会话」入库切片'
  } catch (e) {
    errorMsg.value = e?.message || '保存配置失败'
  }
}

const syncBase = async () => {
  if (!activeBase.value || syncing.value) return
  syncing.value = true
  notice.value = ''
  errorMsg.value = ''
  try {
    const resp = await api.syncKnowledgeBase(activeBase.value.id, { max_per_conversation: 400 })
    await loadBases()
    await selectBase(activeBase.value.id)
    notice.value = `同步完成，已切分并索引 ${resp?.syncedChunks || 0} 个对话片段`
  } catch (e) {
    errorMsg.value = e?.data?.detail || e?.message || '同步失败'
  } finally {
    syncing.value = false
  }
}

const submitNote = async () => {
  if (!activeBase.value || !noteContent.value.trim()) return
  try {
    await api.addKnowledgeNote(activeBase.value.id, {
      title: noteTitle.value.trim() || '手动笔记',
      content: noteContent.value.trim(),
    })
    noteTitle.value = ''
    noteContent.value = ''
    await loadBases()
    await selectBase(activeBase.value.id)
    notice.value = '笔记已加入知识库并建立索引'
  } catch (e) {
    errorMsg.value = e?.message || '添加笔记失败'
  }
}

const removeChunk = async (cid) => {
  try {
    await api.deleteKnowledgeChunk(cid)
    await loadBases()
    if (activeBase.value) await selectBase(activeBase.value.id)
  } catch {}
}

const runRecallTest = async () => {
  if (!activeBase.value || !recallQuery.value.trim()) return
  recallSubmitted.value = true
  try {
    const resp = await api.searchKnowledgeBase(activeBase.value.id, recallQuery.value.trim(), 15)
    recallHits.value = Array.isArray(resp?.hits) ? resp.hits : []
  } catch (e) {
    errorMsg.value = e?.message || '召回测试失败'
  }
}

const askQuestion = async () => {
  if (!activeBase.value || !questionDraft.value.trim() || asking.value) return
  asking.value = true
  notice.value = ''
  errorMsg.value = ''
  try {
    await api.askKnowledgeBase(activeBase.value.id, { question: questionDraft.value.trim(), top_k: 8 })
    questionDraft.value = ''
    await selectBase(activeBase.value.id)
  } catch (e) {
    errorMsg.value = e?.data?.detail || e?.message || '提问失败，请确认「设置 → AI 服务」已配置可用模型'
  } finally {
    asking.value = false
  }
}

const removeAnswer = async (aid) => {
  try {
    await api.deleteKnowledgeAnswer(aid)
    if (activeBase.value) await selectBase(activeBase.value.id)
  } catch {}
}

const removeBase = async () => {
  if (!activeBase.value) return
  try {
    await api.deleteKnowledgeBase(activeBase.value.id)
    activeBaseId.value = ''
    chunks.value = []
    answers.value = []
    await loadBases()
  } catch {}
}

const jumpToChat = async (username) => {
  if (!username) return
  await navigateTo(`/chat/${encodeURIComponent(username)}`)
}

watch(selectedAccount, () => {
  activeBaseId.value = ''
  void loadBases()
  void loadContactsPool()
})

onMounted(() => {
  void loadBases()
  void loadContactsPool()
})
</script>
