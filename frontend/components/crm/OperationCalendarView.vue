<template>
  <div class="h-full flex min-h-0 overflow-hidden">
    <!-- 左侧：月度私域运营日历网格 -->
    <div class="flex-1 min-w-0 flex flex-col p-4 overflow-y-auto">
      <div class="flex items-center justify-between gap-3 mb-3">
        <div>
          <h2 class="text-sm font-semibold">{{ year }} 年 {{ month }} 月 · 私域运营日历</h2>
          <p class="text-[11px] text-[var(--app-text-muted,#888)]">
            自动汇总本月所有客户的「旅途 SOP 到期」「关键日子（交房/婚期/续约）」与「待兑现承诺」，点击任意日期查看当天待跟进名单。
          </p>
        </div>
        <div class="flex items-center gap-1.5 shrink-0 text-xs">
          <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] hover:border-[#07c160]" @click="prevMonth">上月</button>
          <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] hover:border-[#07c160]" @click="goToday">今天</button>
          <button type="button" class="px-2.5 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] hover:border-[#07c160]" @click="nextMonth">下月</button>
        </div>
      </div>

      <!-- 星期表头 -->
      <div class="grid grid-cols-7 gap-1.5 mb-1.5 text-center text-[11px] font-medium text-[var(--app-text-muted,#888)]">
        <div v-for="w in ['一', '二', '三', '四', '五', '六', '日']" :key="w" class="py-1">周{{ w }}</div>
      </div>

      <!-- 日历格子 -->
      <div class="grid grid-cols-7 gap-1.5 flex-1">
        <div v-for="pad in leadingEmptyDays" :key="`pad-${pad}`" class="rounded-xl bg-transparent" />
        <button
          v-for="cell in calendarCells"
          :key="cell.dateStr"
          type="button"
          class="min-h-[82px] p-2 rounded-xl border text-left flex flex-col gap-1 transition-colors"
          :class="[
            selectedDate === cell.dateStr
              ? 'border-[#07c160] bg-[#07c160]/8 ring-1 ring-[#07c160]/30'
              : 'border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] hover:border-gray-300',
            cell.isToday ? 'font-semibold' : '',
          ]"
          @click="selectedDate = cell.dateStr"
        >
          <div class="flex items-center justify-between gap-1 w-full">
            <span
              class="text-xs leading-none px-1.5 py-0.5 rounded-full"
              :class="cell.isToday ? 'bg-[#07c160] text-white' : 'text-[var(--app-text-primary,#222)]'"
            >
              {{ cell.day }}
            </span>
            <span v-if="cell.events.length" class="text-[10px] font-medium text-[#07c160] tabular-nums">
              {{ cell.events.length }} 项
            </span>
          </div>
          <div class="flex flex-col gap-0.5 w-full overflow-hidden">
            <div
              v-for="(ev, idx) in cell.events.slice(0, 2)"
              :key="idx"
              class="text-[10px] px-1.5 py-0.5 rounded truncate"
              :class="ev.type === 'milestone' ? 'bg-blue-50 text-blue-700' : ev.type === 'promise' ? 'bg-rose-50 text-rose-700' : 'bg-emerald-50 text-emerald-700'"
            >
              {{ ev.displayName }} · {{ ev.title }}
            </div>
            <div v-if="cell.events.length > 2" class="text-[10px] text-[var(--app-text-muted,#888)] pl-1">
              +{{ cell.events.length - 2 }} 更多…
            </div>
          </div>
        </button>
      </div>
    </div>

    <!-- 右侧：选中日期的待跟进清单 -->
    <aside class="w-[340px] shrink-0 border-l border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex flex-col min-h-0">
      <header class="px-4 py-3 border-b border-[var(--app-border,#e5e7eb)] flex items-center justify-between">
        <div>
          <div class="text-sm font-semibold">{{ selectedDate || '请选择日期' }}</div>
          <div class="text-[11px] text-[var(--app-text-muted,#888)]">当天共 {{ selectedEvents.length }} 项跟进计划</div>
        </div>
      </header>
      <div class="flex-1 overflow-y-auto p-3 flex flex-col gap-2.5">
        <div v-if="!selectedEvents.length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-12 px-4">
          这一天暂无排期的旅途 SOP、关键日子或承诺事项。
        </div>
        <article
          v-for="(ev, idx) in selectedEvents"
          :key="`${ev.username}-${ev.stepId || idx}`"
          class="p-3 rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] flex flex-col gap-2"
        >
          <div class="flex items-center justify-between gap-2">
            <span class="text-xs font-semibold truncate" :class="{ 'privacy-blur': privacyMode }">{{ ev.displayName }}</span>
            <span
              class="px-1.5 py-0.5 rounded text-[10px] font-medium shrink-0"
              :class="ev.type === 'milestone' ? 'bg-blue-100 text-blue-700' : ev.type === 'promise' ? 'bg-rose-100 text-rose-700' : 'bg-emerald-100 text-emerald-700'"
            >
              {{ ev.badge }}
            </span>
          </div>
          <div class="text-xs font-medium text-[var(--app-text-primary,#111)]">{{ ev.title }}</div>
          <div v-if="ev.content" class="text-[11px] leading-4 text-[var(--app-text-secondary,#555)] bg-white p-2 rounded-lg border border-[var(--app-border,#eee)]">
            {{ ev.content }}
          </div>
          <div class="flex items-center justify-end gap-1.5 pt-0.5">
            <button
              v-if="ev.content"
              type="button"
              class="px-2 py-1 rounded border border-[var(--app-border,#e5e7eb)] bg-white text-[11px] hover:border-[#07c160]"
              @click="copyContent(ev.content, idx)"
            >
              {{ copiedIdx === idx ? '已复制 ✓' : '复制话术' }}
            </button>
            <button
              v-if="ev.type === 'journey_sop' && ev.stepId"
              type="button"
              class="px-2 py-1 rounded bg-[#07c160] text-white text-[11px]"
              @click="emit('complete-step', ev)"
            >
              标已完成
            </button>
            <button
              type="button"
              class="px-2 py-1 rounded border border-[#07c160]/40 text-[#07c160] bg-[#07c160]/8 text-[11px]"
              @click="emit('open-customer', { username: ev.username, displayName: ev.displayName, avatar: ev.avatar })"
            >
              去聊天
            </button>
          </div>
        </article>
      </div>
    </aside>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  year: { type: Number, required: true },
  month: { type: Number, required: true },
  eventsByDate: { type: Object, default: () => ({}) },
  privacyMode: { type: Boolean, default: false },
})

const emit = defineEmits(['change-month', 'open-customer', 'complete-step'])

const now = new Date()
const todayStr = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
const selectedDate = ref(todayStr)
const copiedIdx = ref(-1)

const leadingEmptyDays = computed(() => {
  const firstDow = new Date(props.year, props.month - 1, 1).getDay()
  return (firstDow + 6) % 7
})

const calendarCells = computed(() => {
  const days = new Date(props.year, props.month, 0).getDate()
  const out = []
  for (let d = 1; d <= days; d++) {
    const ds = `${props.year}-${String(props.month).padStart(2, '0')}-${String(d).padStart(2, '0')}`
    out.push({
      day: d,
      dateStr: ds,
      isToday: ds === todayStr,
      events: props.eventsByDate?.[ds] || [],
    })
  }
  return out
})

const selectedEvents = computed(() => props.eventsByDate?.[selectedDate.value] || [])

const prevMonth = () => {
  const y = props.month === 1 ? props.year - 1 : props.year
  const m = props.month === 1 ? 12 : props.month - 1
  emit('change-month', { year: y, month: m })
}
const nextMonth = () => {
  const y = props.month === 12 ? props.year + 1 : props.year
  const m = props.month === 12 ? 1 : props.month + 1
  emit('change-month', { year: y, month: m })
}
const goToday = () => {
  selectedDate.value = todayStr
  emit('change-month', { year: now.getFullYear(), month: now.getMonth() + 1 })
}

const copyContent = async (text, idx) => {
  try {
    await navigator.clipboard.writeText(String(text || ''))
    copiedIdx.value = idx
    setTimeout(() => { if (copiedIdx.value === idx) copiedIdx.value = -1 }, 1600)
  } catch {}
}
</script>
