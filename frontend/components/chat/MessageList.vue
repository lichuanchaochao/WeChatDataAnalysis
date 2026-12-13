<template>
  <div ref="messageContainerRef" class="message-list flex-1 overflow-y-auto p-4 min-h-0" @scroll="onMessageScroll">
    <div v-if="selectedContact && hasMoreMessages" class="flex justify-center mb-4">
      <div
        class="message-list-load-more text-xs px-3 py-1 select-none"
        :class="{ 'opacity-60': isLoadingMessages }"
      >
        {{ isLoadingMessages ? '加载中...' : '继续上滑加载更多' }}
      </div>
    </div>

    <div v-if="isLoadingMessages && messages.length === 0" class="message-list-status text-center text-sm py-6">
      加载中...
    </div>
    <ErrorNotice v-else-if="messagesError" :message="messagesError" compact class="text-center text-sm text-red-500 py-6" />
    <div v-else-if="messages.length === 0" class="message-list-status text-center text-sm py-6">
      暂无聊天记录
    </div>

    <template v-for="entry in groupedRenderEntries" :key="entry.key">
      <MessageItem
        v-if="entry.kind === 'single'"
        :message="entry.message"
        :state="state"
      />
      <div v-else class="mb-3">
        <MessageItem :message="entry.first" :state="state" />
        <div v-if="!expandedSpamGroups[entry.key]" class="flex justify-center -mt-1 mb-2">
          <button
            type="button"
            class="inline-flex items-center gap-1.5 rounded-full border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-bg,#fff)] px-3 py-1 text-[11px] text-[var(--app-text-muted,#6b7280)] transition hover:border-[var(--app-accent,#07c160)] hover:text-[var(--app-accent,#07c160)]"
            @click="toggleSpamGroup(entry.key)"
          >
            <span>已折叠 {{ entry.rest.length }} 条重复消息（“{{ entry.preview }}”）</span>
            <span class="font-medium">展开</span>
          </button>
        </div>
        <template v-else>
          <MessageItem
            v-for="msg in entry.rest"
            :key="msg.id"
            :message="msg"
            :state="state"
          />
          <div class="flex justify-center -mt-1 mb-2">
            <button
              type="button"
              class="rounded-full border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-bg,#fff)] px-3 py-0.5 text-[11px] text-[var(--app-text-muted,#6b7280)] hover:text-[var(--app-text-primary,#1f2937)]"
              @click="toggleSpamGroup(entry.key)"
            >
              收起 {{ entry.rest.length }} 条重复消息
            </button>
          </div>
        </template>
      </div>
    </template>
  </div>
</template>

<script>
import { computed, defineComponent, reactive } from 'vue'
import MessageItem from '~/components/chat/MessageItem.vue'

export default defineComponent({
  name: 'MessageList',
  components: { MessageItem },
  props: {
    state: { type: Object, required: true }
  },
  setup(props) {
    const expandedSpamGroups = reactive({})
    const toggleSpamGroup = (key) => {
      expandedSpamGroups[key] = !expandedSpamGroups[key]
    }

    const groupedRenderEntries = computed(() => {
      const raw = props.state?.renderMessages?.value ?? props.state?.renderMessages
      const list = Array.isArray(raw) ? raw : []
      const entries = []
      let i = 0
      while (i < list.length) {
        const cur = list[i]
        const text = String(cur?.content || '').trim()
        const isShortGroupText = Boolean(
          cur?.isGroup
          && cur?.renderType === 'text'
          && text.length > 0
          && text.length <= 24
        )
        if (!isShortGroupText) {
          entries.push({ kind: 'single', key: `m-${cur.id}`, message: cur })
          i += 1
          continue
        }
        let j = i + 1
        while (
          j < list.length
          && list[j]?.isGroup
          && list[j]?.renderType === 'text'
          && String(list[j]?.content || '').trim() === text
          && !list[j]?.showTimeDivider
        ) {
          j += 1
        }
        const runLen = j - i
        if (runLen >= 3) {
          entries.push({
            kind: 'folded-spam',
            key: `spam-${cur.id}-${runLen}`,
            first: cur,
            rest: list.slice(i + 1, j),
            preview: text.length > 12 ? `${text.slice(0, 12)}…` : text,
          })
          i = j
        } else {
          for (let k = i; k < j; k += 1) {
            entries.push({ kind: 'single', key: `m-${list[k].id}`, message: list[k] })
          }
          i = j
        }
      }
      return entries
    })

    return {
      ...props.state,
      expandedSpamGroups,
      toggleSpamGroup,
      groupedRenderEntries,
    }
  }
})
</script>
