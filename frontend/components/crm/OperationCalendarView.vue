<template>
  <div class="h-full flex min-h-0 overflow-hidden">
    <!-- 左主区：支持单月 / 180天总览 + 苹果相册式鼠标中心缩放（Ctrl+滚轮 / Ctrl+± / 记忆大小） -->
    <div class="flex-1 min-w-0 flex flex-col min-h-0 p-3.5 gap-2.5">
      <header class="flex items-center justify-between gap-2 flex-wrap shrink-0">
        <div class="flex items-center gap-2 flex-wrap">
          <!-- 视图切换：月视图 / 180天 -->
          <div class="inline-flex items-center bg-[var(--app-surface-subtle,#f3f4f6)] p-0.5 rounded-lg text-xs">
            <button
              type="button"
              class="px-2.5 py-1 rounded-md transition"
              :class="viewMode === 'month' ? 'bg-[var(--app-surface,#fff)] text-[#07c160] font-semibold shadow-xs' : 'text-[var(--app-text-secondary,#666)]'"
              @click="setViewMode('month')"
            >
              月视图
            </button>
            <button
              type="button"
              class="px-2.5 py-1 rounded-md transition"
              :class="viewMode === '180d' ? 'bg-[var(--app-surface,#fff)] text-[#07c160] font-semibold shadow-xs' : 'text-[var(--app-text-secondary,#666)]'"
              @click="setViewMode('180d')"
            >
              180天总览
            </button>
          </div>

          <h2 class="text-sm font-semibold tabular-nums">
            <template v-if="viewMode === 'month'">{{ year }} 年 {{ month }} 月</template>
            <template v-else>{{ rangeTitle }}</template>
          </h2>

          <div class="flex items-center gap-1 text-xs">
            <button type="button" class="px-2 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] hover:border-[#07c160]" @click="prevPeriod">
              {{ viewMode === 'month' ? '上月' : '前6月' }}
            </button>
            <button type="button" class="px-2 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] hover:border-[#07c160]" @click="goToday">
              今天
            </button>
            <button type="button" class="px-2 py-1 rounded-md border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] hover:border-[#07c160]" @click="nextPeriod">
              {{ viewMode === 'month' ? '下月' : '后6月' }}
            </button>
          </div>
        </div>

        <!-- 缩放控制条（支持 Ctrl+± / Ctrl+滚轮，以鼠标为中心缩放，自动记忆） -->
        <div class="flex items-center gap-2 text-[11px] flex-wrap">
          <div class="hidden xl:flex items-center gap-2 text-[var(--app-text-muted,#777)]">
            <span class="inline-flex items-center gap-1"><span class="w-2 h-2 rounded-full bg-[#07c160]" />SOP</span>
            <span class="inline-flex items-center gap-1"><span class="w-2 h-2 rounded-full bg-blue-500" />日子</span>
            <span class="inline-flex items-center gap-1"><span class="w-2 h-2 rounded-full bg-amber-500" />承诺</span>
          </div>
          <div
            class="inline-flex items-center gap-1.5 px-2 py-1 rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]"
            title="支持 Ctrl + / Ctrl - 或 Ctrl + 滚轮（以鼠标位置为中心缩放，自动记忆大小）"
          >
            <button type="button" class="w-5 h-5 rounded hover:bg-gray-100 font-bold leading-none" title="缩小 (Ctrl + -)" @click="stepZoom(-0.15)">−</button>
            <input
              :value="Math.round(zoomLevel * 100)"
              type="range"
              min="55"
              max="220"
              step="5"
              class="w-20 accent-[#07c160] cursor-pointer"
              @input="onSliderInput"
            />
            <button type="button" class="w-5 h-5 rounded hover:bg-gray-100 font-bold leading-none" title="放大 (Ctrl + +)" @click="stepZoom(0.15)">+</button>
            <button
              type="button"
              class="min-w-[38px] text-center tabular-nums text-[10.5px] text-[var(--app-text-secondary,#555)] hover:text-[#07c160]"
              title="点击恢复 100% (Ctrl + 0)"
              @click="resetZoom"
            >
              {{ Math.round(zoomLevel * 100) }}%
            </button>
          </div>
        </div>
      </header>

      <!-- 可滚动缩放画布 -->
      <div
        ref="scrollRef"
        class="flex-1 min-h-0 overflow-auto rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#f8fafc)] p-3"
        @mousemove="onCanvasMouseMove"
        @wheel="onCanvasWheel"
      >
        <!-- 模式 A：单月视图 -->
        <div
          v-if="viewMode === 'month'"
          class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex flex-col overflow-hidden"
        >
          <div class="grid grid-cols-7 border-b border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#f8fafc)] text-center text-[11px] font-medium text-[var(--app-text-muted,#666)] py-2">
            <div v-for="w in ['周一', '周二', '周三', '周四', '周五', '周六', '周日']" :key="w">{{ w }}</div>
          </div>

          <div class="grid grid-cols-7">
            <div
              v-for="idx in leadingEmptyDays(year, month)"
              :key="`pad-${idx}`"
              class="border-r border-b border-[var(--app-border,#f1f5f9)] bg-[var(--app-surface-subtle,#fafafa)]/60"
              :style="{ minHeight: `${monthCellMinHeight}px` }"
            />
            <button
              v-for="cell in buildMonthCells(year, month)"
              :key="cell.dateStr"
              :data-cal-date="cell.dateStr"
              type="button"
              class="border-r border-b border-[var(--app-border,#f1f5f9)] p-1.5 text-left flex flex-col gap-1 transition relative overflow-hidden"
              :style="{ minHeight: `${monthCellMinHeight}px` }"
              :class="[
                selectedDate === cell.dateStr ? 'bg-[#07c160]/10 ring-1 ring-inset ring-[#07c160]' : 'hover:bg-[var(--app-hover,rgba(128,128,128,0.05))]',
                cell.isToday ? 'bg-emerald-50/40' : ''
              ]"
              @click="selectedDate = cell.dateStr"
            >
              <div class="flex items-center justify-between gap-1">
                <span
                  class="text-xs font-medium tabular-nums inline-flex items-center justify-center rounded-full"
                  :class="cell.isToday ? 'w-5 h-5 bg-[#07c160] text-white' : ''"
                >
                  {{ cell.day }}
                </span>
                <span v-if="cell.events.length" class="text-[10px] px-1 rounded bg-[#07c160]/12 text-[#07c160] font-semibold tabular-nums">
                  {{ cell.events.length }}
                </span>
              </div>

              <!-- 缩放极小时用圆点聚合，放大后展示详细任务条 -->
              <div v-if="zoomLevel < 0.72" class="flex flex-wrap gap-1 mt-0.5">
                <span
                  v-for="(ev, eIdx) in cell.events.slice(0, 6)"
                  :key="eIdx"
                  class="w-2 h-2 rounded-full"
                  :class="eventDotClass(ev.type)"
                  :title="`${ev.displayName}: ${ev.title}`"
                />
              </div>
              <div v-else class="flex flex-col gap-0.5 overflow-hidden">
                <div
                  v-for="(ev, eIdx) in cell.events.slice(0, maxChipsPerCell)"
                  :key="eIdx"
                  class="px-1 py-0.2 rounded truncate"
                  :style="{ fontSize: `${Math.max(10, Math.min(13, Math.round(10 * zoomLevel)))}px` }"
                  :class="eventChipClass(ev.type)"
                >
                  {{ ev.displayName }} · {{ ev.title }}
                </div>
                <div v-if="cell.events.length > maxChipsPerCell" class="text-[9.5px] text-[var(--app-text-muted,#888)] pl-0.5">
                  +{{ cell.events.length - maxChipsPerCell }} 项
                </div>
              </div>
            </button>
          </div>
        </div>

        <!-- 模式 B：180天总览（6 个连续自然月，苹果相册式自适应 3列/2列/1列 + 鼠标中心缩放） -->
        <div
          v-else
          class="grid gap-3"
          :style="{ gridTemplateColumns: `repeat(${horizonColumns}, minmax(0, 1fr))` }"
        >
          <section
            v-for="mInfo in horizonMonths"
            :key="`${mInfo.year}-${mInfo.month}`"
            class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] overflow-hidden flex flex-col"
          >
            <div class="px-3 py-1.5 border-b border-[var(--app-border,#f1f5f9)] bg-[var(--app-surface-subtle,#f8fafc)] flex items-center justify-between">
              <span class="text-xs font-semibold tabular-nums">{{ mInfo.year }} 年 {{ mInfo.month }} 月</span>
              <span v-if="countMonthEvents(mInfo.year, mInfo.month) > 0" class="text-[10px] px-1.5 py-0.2 rounded-full bg-[#07c160]/12 text-[#07c160] font-medium tabular-nums">
                {{ countMonthEvents(mInfo.year, mInfo.month) }} 项待办
              </span>
            </div>

            <div class="grid grid-cols-7 border-b border-[var(--app-border,#f1f5f9)] text-center text-[10px] text-[var(--app-text-muted,#888)] py-1">
              <div v-for="w in ['一', '二', '三', '四', '五', '六', '日']" :key="w">{{ w }}</div>
            </div>

            <div class="grid grid-cols-7">
              <div
                v-for="idx in leadingEmptyDays(mInfo.year, mInfo.month)"
                :key="`hpad-${mInfo.year}-${mInfo.month}-${idx}`"
                class="border-r border-b border-[var(--app-border,#f5f5f5)] bg-[var(--app-surface-subtle,#fafafa)]/50"
                :style="{ minHeight: `${horizonCellMinHeight}px` }"
              />
              <button
                v-for="cell in buildMonthCells(mInfo.year, mInfo.month)"
                :key="cell.dateStr"
                :data-cal-date="cell.dateStr"
                type="button"
                class="border-r border-b border-[var(--app-border,#f5f5f5)] p-1 text-left flex flex-col gap-0.5 transition overflow-hidden"
                :style="{ minHeight: `${horizonCellMinHeight}px` }"
                :class="[
                  selectedDate === cell.dateStr ? 'bg-[#07c160]/14 ring-1 ring-inset ring-[#07c160]' : 'hover:bg-[var(--app-hover,rgba(128,128,128,0.06))]',
                  cell.isToday ? 'bg-emerald-50/60' : ''
                ]"
                @click="selectedDate = cell.dateStr"
              >
                <div class="flex items-center justify-between gap-0.5">
                  <span
                    class="tabular-nums font-medium leading-none inline-flex items-center justify-center rounded-full"
                    :class="[
                      zoomLevel < 0.85 ? 'text-[10px]' : 'text-[11px]',
                      cell.isToday ? 'w-4.5 h-4.5 bg-[#07c160] text-white' : ''
                    ]"
                  >
                    {{ cell.day }}
                  </span>
                  <span
                    v-if="cell.events.length"
                    class="text-[9px] px-1 rounded bg-[#07c160]/15 text-[#07c160] font-semibold tabular-nums leading-tight"
                  >
                    {{ cell.events.length }}
                  </span>
                </div>

                <!-- 缩小档（3列鸟瞰）：彩色圆点热力指示 -->
                <div v-if="zoomLevel < 0.9" class="flex flex-wrap gap-0.5 mt-0.5">
                  <span
                    v-for="(ev, eIdx) in cell.events.slice(0, 5)"
                    :key="eIdx"
                    class="w-1.5 h-1.5 rounded-full"
                    :class="eventDotClass(ev.type)"
                  />
                </div>
                <!-- 中/放大档（2列或1列）：直接露出具体客户与任务 -->
                <div v-else class="flex flex-col gap-0.5 overflow-hidden">
                  <div
                    v-for="(ev, eIdx) in cell.events.slice(0, zoomLevel >= 1.35 ? 3 : 2)"
                    :key="eIdx"
                    class="px-1 py-0.2 rounded truncate text-[10px]"
                    :class="eventChipClass(ev.type)"
                  >
                    {{ ev.displayName }}·{{ ev.title }}
                  </div>
                  <div v-if="cell.events.length > (zoomLevel >= 1.35 ? 3 : 2)" class="text-[9px] text-[var(--app-text-muted,#888)]">
                    +{{ cell.events.length - (zoomLevel >= 1.35 ? 3 : 2) }}
                  </div>
                </div>
              </button>
            </div>
          </section>
        </div>
      </div>
    </div>

    <!-- 右侧抽屉：选中日期的具体待办与一键执行 -->
    <aside class="w-[330px] shrink-0 border-l border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex flex-col min-h-0">
      <div class="px-4 py-3 border-b border-[var(--app-border,#e5e7eb)] flex items-center justify-between shrink-0">
        <div>
          <div class="text-sm font-semibold tabular-nums">{{ selectedDate }}</div>
          <div class="text-[11px] text-[var(--app-text-muted,#888)]">当日共 {{ selectedEvents.length }} 项跟进</div>
        </div>
      </div>

      <div class="flex-1 overflow-y-auto p-3 flex flex-col gap-2">
        <div v-if="!selectedEvents.length" class="text-xs text-center text-[var(--app-text-muted,#999)] py-12 px-3">
          这一天暂无排期任务。
        </div>

        <article
          v-for="(ev, idx) in selectedEvents"
          :key="`${ev.username}-${ev.type}-${ev.stepId || idx}`"
          class="p-3 rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] flex flex-col gap-2"
        >
          <div class="flex items-center justify-between gap-2">
            <span class="text-xs font-semibold truncate" :class="{ 'privacy-blur': privacyMode }">{{ ev.displayName }}</span>
            <span class="text-[10px] px-1.5 py-0.2 rounded font-medium shrink-0" :class="eventChipClass(ev.type)">{{ ev.badge }}</span>
          </div>
          <div class="text-xs font-medium text-[var(--app-text-primary,#222)]">{{ ev.title }}</div>
          <div v-if="ev.content" class="text-[11px] text-[var(--app-text-secondary,#555)] bg-white p-2 rounded-lg border border-[var(--app-border,#eee)] whitespace-pre-wrap leading-5">
            {{ ev.content }}
          </div>
          <div class="flex items-center justify-end gap-1.5 pt-1">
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
              v-if="ev.type === 'automation_task'"
              type="button"
              class="px-2 py-1 rounded border border-purple-300 text-purple-700 bg-purple-50 text-[11px]"
              @click="navigateTo('/automation')"
            >
              去自动化中心
            </button>
            <button
              v-else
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
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

const ZOOM_KEY = 'wda_crm_cal_zoom_v1'
const MODE_KEY = 'wda_crm_cal_mode_v1'
const MIN_ZOOM = 0.55
const MAX_ZOOM = 2.2

const props = defineProps({
  year: { type: Number, required: true },
  month: { type: Number, required: true },
  eventsByDate: { type: Object, default: () => ({}) },
  privacyMode: { type: Boolean, default: false },
})

const emit = defineEmits(['change-month', 'open-customer', 'complete-step'])

const now = new Date()
const todayStr = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`

const scrollRef = ref(null)
const selectedDate = ref(todayStr)
const copiedIdx = ref(-1)
const viewMode = ref('month') // 'month' | '180d'
const zoomLevel = ref(1.0)

// 记录鼠标在日历视口内的最新位置，用于 Ctrl+± / Ctrl+滚轮 时以鼠标点为中心缩放
const lastPointer = ref({ clientX: null, clientY: null, inside: false })

const clampZoom = (v) => Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, Math.round(v * 100) / 100))

const persistZoom = () => {
  if (!process.client || typeof window === 'undefined') return
  try { window.localStorage.setItem(ZOOM_KEY, String(zoomLevel.value)) } catch {}
}

const persistMode = () => {
  if (!process.client || typeof window === 'undefined') return
  try { window.localStorage.setItem(MODE_KEY, viewMode.value) } catch {}
}

const horizonMonths = computed(() => {
  const out = []
  let y = props.year
  let m = props.month
  for (let i = 0; i < 6; i++) {
    out.push({ year: y, month: m })
    m += 1
    if (m > 12) {
      m = 1
      y += 1
    }
  }
  return out
})

const rangeTitle = computed(() => {
  const first = horizonMonths.value[0]
  const last = horizonMonths.value[horizonMonths.value.length - 1]
  if (!first || !last) return `${props.year} 年 ${props.month} 月（180天）`
  return `${first.year}.${String(first.month).padStart(2, '0')} — ${last.year}.${String(last.month).padStart(2, '0')}（180天）`
})

// 苹果相册式自适应列数与格子高度
const horizonColumns = computed(() => {
  if (zoomLevel.value < 0.88) return 3
  if (zoomLevel.value < 1.38) return 2
  return 1
})

const monthCellMinHeight = computed(() => Math.round(86 * zoomLevel.value))
const horizonCellMinHeight = computed(() => {
  if (zoomLevel.value < 0.88) return Math.round(52 * zoomLevel.value)
  if (zoomLevel.value < 1.38) return Math.round(64 * zoomLevel.value)
  return Math.round(78 * zoomLevel.value)
})
const maxChipsPerCell = computed(() => {
  if (zoomLevel.value >= 1.55) return 5
  if (zoomLevel.value >= 1.15) return 3
  return 2
})

const leadingEmptyDays = (y, m) => {
  const firstDow = new Date(y, m - 1, 1).getDay()
  return (firstDow + 6) % 7
}

const buildMonthCells = (y, m) => {
  const days = new Date(y, m, 0).getDate()
  const out = []
  for (let d = 1; d <= days; d++) {
    const ds = `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`
    out.push({
      day: d,
      dateStr: ds,
      isToday: ds === todayStr,
      events: props.eventsByDate?.[ds] || [],
    })
  }
  return out
}

const countMonthEvents = (y, m) => {
  const prefix = `${y}-${String(m).padStart(2, '0')}-`
  let total = 0
  for (const [k, list] of Object.entries(props.eventsByDate || {})) {
    if (k.startsWith(prefix) && Array.isArray(list)) total += list.length
  }
  return total
}

const selectedEvents = computed(() => props.eventsByDate?.[selectedDate.value] || [])

const eventChipClass = (type) => {
  if (type === 'journey_sop') return 'bg-[#07c160]/14 text-[#07c160]'
  if (type === 'milestone') return 'bg-blue-100 text-blue-700'
  if (type === 'automation_task') return 'bg-purple-100 text-purple-700'
  return 'bg-amber-100 text-amber-800'
}
const eventDotClass = (type) => {
  if (type === 'journey_sop') return 'bg-[#07c160]'
  if (type === 'milestone') return 'bg-blue-500'
  if (type === 'automation_task') return 'bg-purple-500'
  return 'bg-amber-500'
}

// 以鼠标所在位置（优先锚定鼠标下的日期格）为中心缩放
const applyZoomAroundPointer = async (nextZoom, clientX = null, clientY = null) => {
  const target = clampZoom(nextZoom)
  if (target === zoomLevel.value) return
  const el = scrollRef.value
  if (!el) {
    zoomLevel.value = target
    persistZoom()
    return
  }

  const rect = el.getBoundingClientRect()
  const px = clientX != null ? clientX : (lastPointer.value.inside && lastPointer.value.clientX != null ? lastPointer.value.clientX : rect.left + rect.width / 2)
  const py = clientY != null ? clientY : (lastPointer.value.inside && lastPointer.value.clientY != null ? lastPointer.value.clientY : rect.top + rect.height / 2)
  const relX = Math.max(0, Math.min(rect.width, px - rect.left))
  const relY = Math.max(0, Math.min(rect.height, py - rect.top))

  // 1. 优先寻找鼠标正下方的日期格 [data-cal-date]，确保缩放后该日期格依然钉在鼠标下
  let anchorDate = ''
  let cellFracX = 0.5
  let cellFracY = 0.5
  try {
    const hit = document.elementFromPoint(px, py)?.closest?.('[data-cal-date]')
    if (hit && el.contains(hit)) {
      anchorDate = hit.getAttribute('data-cal-date') || ''
      const hRect = hit.getBoundingClientRect()
      if (hRect.width > 0 && hRect.height > 0) {
        cellFracX = Math.max(0, Math.min(1, (px - hRect.left) / hRect.width))
        cellFracY = Math.max(0, Math.min(1, (py - hRect.top) / hRect.height))
      }
    }
  } catch {}

  const prevScrollW = Math.max(1, el.scrollWidth)
  const prevScrollH = Math.max(1, el.scrollHeight)
  const fracX = (el.scrollLeft + relX) / prevScrollW
  const fracY = (el.scrollTop + relY) / prevScrollH

  zoomLevel.value = target
  persistZoom()
  await nextTick()

  if (anchorDate) {
    const afterCell = el.querySelector(`[data-cal-date="${anchorDate}"]`)
    if (afterCell) {
      const aRect = afterCell.getBoundingClientRect()
      const cRect = el.getBoundingClientRect()
      const desiredX = aRect.left - cRect.left + el.scrollLeft + aRect.width * cellFracX
      const desiredY = aRect.top - cRect.top + el.scrollTop + aRect.height * cellFracY
      el.scrollLeft = Math.max(0, Math.round(desiredX - relX))
      el.scrollTop = Math.max(0, Math.round(desiredY - relY))
      return
    }
  }
  el.scrollLeft = Math.max(0, Math.round(fracX * el.scrollWidth - relX))
  el.scrollTop = Math.max(0, Math.round(fracY * el.scrollHeight - relY))
}

const stepZoom = (delta) => {
  void applyZoomAroundPointer(zoomLevel.value + delta)
}
const resetZoom = () => {
  void applyZoomAroundPointer(1.0)
}
const onSliderInput = (e) => {
  const val = Number(e?.target?.value || 100) / 100
  void applyZoomAroundPointer(val)
}

const onCanvasMouseMove = (e) => {
  lastPointer.value = { clientX: e.clientX, clientY: e.clientY, inside: true }
}

const onCanvasWheel = (e) => {
  if (!e.ctrlKey && !e.metaKey) return
  e.preventDefault()
  const step = e.deltaY < 0 ? 0.12 : -0.12
  void applyZoomAroundPointer(zoomLevel.value + step, e.clientX, e.clientY)
}

const onWindowKeydown = (e) => {
  if (!e.ctrlKey && !e.metaKey) return
  if (e.key === '+' || e.key === '=' || e.code === 'Equal' || e.code === 'NumpadAdd') {
    e.preventDefault()
    void applyZoomAroundPointer(zoomLevel.value + 0.15)
  } else if (e.key === '-' || e.key === '_' || e.code === 'Minus' || e.code === 'NumpadSubtract') {
    e.preventDefault()
    void applyZoomAroundPointer(zoomLevel.value - 0.15)
  } else if (e.key === '0' || e.code === 'Digit0' || e.code === 'Numpad0') {
    e.preventDefault()
    void applyZoomAroundPointer(1.0)
  }
}

const emitRange = (y, m, mode = viewMode.value) => {
  emit('change-month', { year: y, month: m, spanMonths: mode === '180d' ? 6 : 1 })
}

const setViewMode = (mode) => {
  if (viewMode.value === mode) return
  viewMode.value = mode
  persistMode()
  emitRange(props.year, props.month, mode)
}

const prevPeriod = () => {
  const step = viewMode.value === '180d' ? 6 : 1
  const d = new Date(props.year, props.month - 1 - step, 1)
  emitRange(d.getFullYear(), d.getMonth() + 1)
}
const nextPeriod = () => {
  const step = viewMode.value === '180d' ? 6 : 1
  const d = new Date(props.year, props.month - 1 + step, 1)
  emitRange(d.getFullYear(), d.getMonth() + 1)
}
const goToday = () => {
  selectedDate.value = todayStr
  emitRange(now.getFullYear(), now.getMonth() + 1)
}

const copyContent = async (text, idx) => {
  try {
    await navigator.clipboard.writeText(String(text || ''))
    copiedIdx.value = idx
    setTimeout(() => { if (copiedIdx.value === idx) copiedIdx.value = -1 }, 1600)
  } catch {}
}

onMounted(() => {
  if (process.client && typeof window !== 'undefined') {
    try {
      const savedZoom = Number(window.localStorage.getItem(ZOOM_KEY))
      if (Number.isFinite(savedZoom) && savedZoom >= MIN_ZOOM && savedZoom <= MAX_ZOOM) {
        zoomLevel.value = clampZoom(savedZoom)
      }
      const savedMode = window.localStorage.getItem(MODE_KEY)
      if (savedMode === '180d' || savedMode === 'month') {
        viewMode.value = savedMode
        if (savedMode === '180d') {
          emitRange(props.year, props.month, '180d')
        }
      }
    } catch {}
    window.addEventListener('keydown', onWindowKeydown)
  }
})

onBeforeUnmount(() => {
  if (process.client && typeof window !== 'undefined') {
    window.removeEventListener('keydown', onWindowKeydown)
  }
})
</script>
