<template>
  <div ref="rootRef" class="ai-summary-menu-wrap">
    <button
      type="button"
      class="ai-summary-trigger"
      :disabled="disabled"
      :aria-expanded="menuOpen"
      title="一键生成聊天复盘 / 群聊纪要"
      @click="toggleMenu"
    >
      <Sparkles :size="14" :stroke-width="1.8" aria-hidden="true" />
      <span>总结</span>
    </button>

    <div v-if="menuOpen" class="ai-summary-popover" role="dialog" aria-label="快捷总结设置">
      <div class="ai-summary-head">
        <span>一键复盘 / 群聊纪要</span>
        <button type="button" class="ai-summary-close" aria-label="关闭" @click="menuOpen = false">
          <X :size="14" :stroke-width="1.8" />
        </button>
      </div>

      <!-- 快捷预设 -->
      <div class="ai-summary-presets">
        <button
          v-for="p in presetList"
          :key="p.id"
          type="button"
          class="ai-summary-preset-btn"
          @click="applyRange(p.range)"
        >
          {{ p.label }}
        </button>
      </div>

      <!-- 自定义范围 -->
      <div class="ai-summary-custom">
        <div class="ai-summary-mode-tabs">
          <button
            type="button"
            class="ai-summary-mode-tab"
            :class="{ 'is-active': customMode === 'count' }"
            @click="customMode = 'count'"
          >
            按条数
          </button>
          <button
            type="button"
            class="ai-summary-mode-tab"
            :class="{ 'is-active': customMode === 'dates' }"
            @click="customMode = 'dates'"
          >
            按时间区间
          </button>
        </div>

        <div v-if="customMode === 'count'" class="ai-summary-field">
          <input
            v-model.number="customCount"
            type="number"
            min="1"
            max="2000"
            step="50"
            placeholder="1–2000"
            class="ai-summary-input"
          />
          <span class="ai-summary-unit">条（最多 2000）</span>
        </div>

        <div v-else class="ai-summary-dates">
          <input v-model="customStart" type="datetime-local" class="ai-summary-input" aria-label="开始时间" />
          <input v-model="customEnd" type="datetime-local" class="ai-summary-input" aria-label="结束时间" />
        </div>

        <p v-if="customError" class="ai-summary-error">{{ customError }}</p>

        <label class="ai-summary-media-check">
          <input v-model="includeMedia" type="checkbox" />
          <span>图片和文件里的内容也算在内</span>
        </label>

        <button type="button" class="ai-summary-submit" @click="submitCustom">
          按自定义范围生成纪要
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Sparkles, X } from '@lucide/vue'

const MAX_COUNT = 2000
const MEDIA_STORAGE_KEY = 'wcda.ai.summary.media'
const TEXT_SUMMARY = '先用两三句话概述，再按话题列出要点、已确定的结论和待办事项（谁负责、何时完成），每条注明出处。'
const ALL_SUMMARY = '按聊天分组列出要点、结论和待办，最后给一段跨聊天总览，每条注明出处。'

const props = defineProps({
  disabled: { type: Boolean, default: false },
  allChats: { type: Boolean, default: false },
  unreadCount: { type: Number, default: 0 },
})

const emit = defineEmits(['submit'])

const rootRef = ref(null)
const menuOpen = ref(false)
const customMode = ref('count')
const customCount = ref(500)
const customError = ref('')
const includeMedia = ref(true)

const pad = (n) => String(n).padStart(2, '0')
const toLocalInput = (d) =>
  `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`

const defaultStart = () => {
  const d = new Date()
  d.setDate(d.getDate() - 1)
  d.setHours(0, 0, 0, 0)
  return toLocalInput(d)
}

const customStart = ref(defaultStart())
const customEnd = ref(toLocalInput(new Date()))

const presetList = computed(() => {
  if (props.allChats) {
    return [
      { id: 'today', label: '今天', range: { kind: 'today' } },
      { id: 'yesterday', label: '昨天', range: { kind: 'yesterday' } },
      { id: 'days-3', label: '最近 3 天', range: { kind: 'days', n: 3 } },
    ]
  }
  const items = []
  const unread = Math.min(MAX_COUNT, Math.max(0, Math.floor(Number(props.unreadCount || 0))))
  if (unread > 0) {
    items.push({ id: 'unread', label: `未读消息 (${unread})`, range: { kind: 'unread', n: unread } })
  }
  items.push(
    { id: 'count-100', label: '最近 100 条', range: { kind: 'count', n: 100 } },
    { id: 'today', label: '今天', range: { kind: 'today' } },
    { id: 'yesterday', label: '昨天', range: { kind: 'yesterday' } },
    { id: 'days-3', label: '最近 3 天', range: { kind: 'days', n: 3 } },
    { id: 'days-7', label: '最近 7 天', range: { kind: 'days', n: 7 } },
  )
  return items
})

const fmtDay = (v) => {
  const m = String(v || '').match(/^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/)
  return m ? `${m[1]} ${m[2]}` : String(v || '').trim()
}

const rangeLabel = (r) => {
  switch (r?.kind) {
    case 'count':
    case 'unread':
      return `最近 ${Math.min(MAX_COUNT, Math.max(1, Math.floor(Number(r.n) || 100)))} 条`
    case 'today':
      return '今天'
    case 'yesterday':
      return '昨天'
    case 'days':
      return `最近 ${Math.max(1, Math.floor(Number(r.n) || 3))} 天`
    case 'dates':
      return `${fmtDay(r.start)} 至 ${fmtDay(r.end)}`
    default:
      return '最近 100 条'
  }
}

const buildPrompt = (range) => {
  const label = rangeLabel(range)
  const kind = ['today', 'yesterday', 'days', 'dates'].includes(range?.kind) ? range.kind : 'count'
  const when = kind === 'dates' ? ` ${label} ` : label
  const mediaLine = includeMedia.value ? '图片和文件里的内容也算在内。' : '只看文字消息。'
  return props.allChats
    ? `总结${kind === 'count' ? `所有聊天里${label}消息中` : `${when}所有聊天里`}的重要消息：${ALL_SUMMARY}${mediaLine}`
    : `总结${kind === 'count' ? `${label}消息` : `${when}的消息`}：${TEXT_SUMMARY}${mediaLine}`
}

const applyRange = (range) => {
  customError.value = ''
  menuOpen.value = false
  emit('submit', buildPrompt(range))
}

const submitCustom = () => {
  customError.value = ''
  if (customMode.value === 'count') {
    const n = Math.floor(Number(customCount.value))
    if (!Number.isFinite(n) || n < 1 || n > MAX_COUNT) {
      customError.value = `请输入 1–${MAX_COUNT} 之间的整数`
      return
    }
    applyRange({ kind: 'count', n })
  } else {
    if (!customStart.value || !customEnd.value) {
      customError.value = '请选择开始和结束时间'
      return
    }
    if (new Date(customStart.value).getTime() >= new Date(customEnd.value).getTime()) {
      customError.value = '开始时间要早于结束时间'
      return
    }
    applyRange({ kind: 'dates', start: customStart.value, end: customEnd.value })
  }
}

const toggleMenu = () => {
  if (props.disabled) return
  if (!menuOpen.value) {
    customStart.value = defaultStart()
    customEnd.value = toLocalInput(new Date())
    customError.value = ''
  }
  menuOpen.value = !menuOpen.value
}

const onDocClick = (e) => {
  if (!menuOpen.value) return
  if (rootRef.value && !rootRef.value.contains(e.target)) {
    menuOpen.value = false
  }
}

watch(includeMedia, (v) => {
  if (!process.client) return
  try {
    localStorage.setItem(MEDIA_STORAGE_KEY, v ? '1' : '0')
  } catch {}
})

onMounted(() => {
  if (process.client) {
    try {
      const saved = localStorage.getItem(MEDIA_STORAGE_KEY)
      if (saved === '0') includeMedia.value = false
      else if (saved === '1') includeMedia.value = true
    } catch {}
    document.addEventListener('pointerdown', onDocClick)
  }
})

onBeforeUnmount(() => {
  if (process.client) document.removeEventListener('pointerdown', onDocClick)
})
</script>

<style scoped>
.ai-summary-menu-wrap {
  position: relative;
  display: inline-flex;
  align-items: center;
}

.ai-summary-trigger {
  height: 28px;
  padding: 0 9px;
  border-radius: 6px;
  border: 1px solid var(--aw-line, var(--app-border, #e5e7eb));
  background: transparent;
  color: var(--app-text-secondary, #555);
  font-size: 12px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  transition: border-color 120ms ease, color 120ms ease, background-color 120ms ease;
}

.ai-summary-trigger:hover:not(:disabled) {
  border-color: var(--app-accent, #07c160);
  color: var(--app-accent, #07c160);
  background: rgba(7, 193, 96, 0.06);
}

.ai-summary-trigger:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.ai-summary-popover {
  position: absolute;
  bottom: calc(100% + 8px);
  left: 0;
  width: 280px;
  z-index: 60;
  background: var(--app-surface, #ffffff);
  color: var(--app-text-primary, #111111);
  border: 1px solid var(--app-border, #e5e7eb);
  border-radius: 10px;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.16);
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.ai-summary-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
  font-weight: 600;
}

.ai-summary-close {
  border: 0;
  background: transparent;
  color: var(--app-text-muted, #888);
  cursor: pointer;
  padding: 2px;
  border-radius: 4px;
}

.ai-summary-presets {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.ai-summary-preset-btn {
  font-size: 11.5px;
  padding: 4px 9px;
  border-radius: 6px;
  border: 1px solid var(--app-border, #e5e7eb);
  background: var(--app-surface-subtle, #f7f7f7);
  color: var(--app-text-primary, #222);
  cursor: pointer;
}

.ai-summary-preset-btn:hover {
  border-color: var(--app-accent, #07c160);
  color: var(--app-accent, #07c160);
}

.ai-summary-custom {
  border-top: 1px solid var(--app-border, #e5e7eb);
  padding-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.ai-summary-mode-tabs {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
  background: var(--app-surface-subtle, #f3f4f6);
  padding: 2px;
  border-radius: 6px;
}

.ai-summary-mode-tab {
  border: 0;
  background: transparent;
  font-size: 11.5px;
  padding: 4px 6px;
  border-radius: 5px;
  color: var(--app-text-secondary, #666);
  cursor: pointer;
}

.ai-summary-mode-tab.is-active {
  background: var(--app-surface, #fff);
  color: var(--app-text-primary, #111);
  font-weight: 600;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
}

.ai-summary-field {
  display: flex;
  align-items: center;
  gap: 6px;
}

.ai-summary-dates {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.ai-summary-input {
  width: 100%;
  height: 28px;
  padding: 0 7px;
  font-size: 12px;
  border: 1px solid var(--app-border, #e5e7eb);
  border-radius: 6px;
  background: var(--app-surface, #fff);
  color: var(--app-text-primary, #111);
  outline: none;
}

.ai-summary-input:focus {
  border-color: var(--app-accent, #07c160);
}

.ai-summary-unit {
  font-size: 11px;
  color: var(--app-text-muted, #888);
  white-space: nowrap;
}

.ai-summary-error {
  margin: 0;
  font-size: 11px;
  color: #e11d48;
}

.ai-summary-media-check {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: var(--app-text-secondary, #555);
  cursor: pointer;
}

.ai-summary-submit {
  height: 30px;
  border-radius: 6px;
  border: 0;
  background: var(--app-accent, #07c160);
  color: #fff;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}

.ai-summary-submit:hover {
  filter: brightness(0.95);
}
</style>
