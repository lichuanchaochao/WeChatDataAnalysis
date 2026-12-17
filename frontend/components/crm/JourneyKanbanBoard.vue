<template>
  <div class="h-full flex flex-col min-h-0">
    <!-- 看板顶栏：搜索 + 客户池过滤 + 建档 -->
    <div class="px-4 py-2 border-b border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] flex items-center justify-between gap-2 flex-wrap shrink-0">
      <div class="flex items-center gap-2 flex-wrap">
        <input
          v-model="kw"
          type="search"
          placeholder="搜索姓名 / 标签…"
          class="h-7 w-48 px-2.5 text-xs rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] outline-none focus:border-[#07c160]"
        />
        <select
          v-model="poolFilter"
          class="h-7 px-2 text-xs rounded-lg border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)]"
        >
          <option value="">全部客户池</option>
          <option v-for="p in pools" :key="p.id" :value="p.id">{{ p.label }}</option>
        </select>
        <span class="text-[11px] text-[var(--app-text-muted,#888)] hidden md:inline">
          拖拽卡片跨列即可换阶段
        </span>
      </div>
      <button
        type="button"
        class="h-7 px-3 rounded-lg bg-[#07c160] text-white text-xs font-medium hover:brightness-95"
        @click="emit('add-contact')"
      >
        + 建档
      </button>
    </div>

    <!-- 6 阶段横向拖拽看板（自适应 6 列防遮挡，窄屏可横向滚动） -->
    <div class="flex-1 min-h-0 overflow-x-auto overflow-y-hidden p-3">
      <div class="h-full grid grid-cols-6 gap-2.5 min-w-[1040px]">
        <section
          v-for="stage in stages"
          :key="stage.id"
          class="min-w-0 h-full flex flex-col rounded-xl border transition-colors bg-[var(--app-surface-subtle,#f8fafc)]"
          :class="dragOverStage === stage.id ? 'border-[#07c160] ring-2 ring-[#07c160]/25 bg-[#07c160]/5' : 'border-[var(--app-border,#e5e7eb)]'"
          @dragover.prevent="dragOverStage = stage.id"
          @dragleave="onColumnDragLeave(stage.id)"
          @drop.prevent="onDropToStage(stage.id)"
        >
          <!-- 列头 -->
          <header class="px-2.5 py-2 border-b border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] rounded-t-xl flex items-center justify-between gap-1 shrink-0">
            <div class="flex items-center gap-1.5 min-w-0">
              <span class="w-2 h-2 rounded-full shrink-0" :class="stageDotClass(stage.id)" />
              <span class="text-xs font-semibold truncate">{{ stage.label }}</span>
            </div>
            <div class="flex items-center gap-1 shrink-0">
              <span class="text-[10px] text-[var(--app-text-muted,#888)] hidden xl:inline">{{ (journeySops[stage.id] || []).length }}步</span>
              <span class="px-1.5 py-0.2 rounded-full text-[10px] font-medium bg-gray-100 text-gray-700 tabular-nums">
                {{ customersByStage(stage.id).length }}
              </span>
            </div>
          </header>

          <!-- 卡片列表 -->
          <div class="flex-1 min-h-0 overflow-y-auto p-2 flex flex-col gap-2">
            <div v-if="!customersByStage(stage.id).length" class="text-[11px] text-center text-[var(--app-text-muted,#999)] py-8 px-2 border border-dashed border-[var(--app-border,#e5e7eb)] rounded-lg">
              拖拽客户卡片到此列
            </div>

            <article
              v-for="c in customersByStage(stage.id)"
              :key="c.username"
              draggable="true"
              class="p-2.5 rounded-xl border bg-[var(--app-surface,#fff)] cursor-grab active:cursor-grabbing transition hover:border-[#07c160]/60 hover:shadow-xs flex flex-col gap-1.5 select-none"
              :class="draggingUsername === c.username ? 'opacity-45 border-[#07c160]' : 'border-[var(--app-border,#e5e7eb)]'"
              @dragstart="onDragStart(c.username, $event)"
              @dragend="onDragEnd"
              @click="emit('open-customer', c)"
            >
              <div class="flex items-center gap-2">
                <div class="w-8 h-8 rounded-full overflow-hidden bg-gray-200 shrink-0 flex items-center justify-center text-xs font-semibold" :class="{ 'privacy-blur': privacyMode }">
                  <img v-if="c.avatar" :src="c.avatar" alt="" class="w-full h-full object-cover" />
                  <span v-else>{{ (c.displayName || c.username || '?').slice(0, 1) }}</span>
                </div>
                <div class="min-w-0 flex-1">
                  <div class="flex items-center justify-between gap-1">
                    <span class="text-xs font-semibold truncate" :class="{ 'privacy-blur': privacyMode }">{{ c.displayName }}</span>
                    <span class="text-[10px] px-1.5 py-0.2 rounded font-medium shrink-0" :class="poolBadgeClass(c.pool)">{{ poolLabel(c.pool) }}</span>
                  </div>
                  <div v-if="c.milestoneText" class="text-[10.5px] text-blue-600 truncate mt-0.5">
                    📅 {{ c.milestoneText }}<span v-if="c.milestoneDaysLeft != null">（{{ c.milestoneDaysLeft >= 0 ? `剩${c.milestoneDaysLeft}天` : `过${-c.milestoneDaysLeft}天` }}）</span>
                  </div>
                </div>
              </div>

              <div v-if="(c.tags || []).length" class="flex flex-wrap gap-1 overflow-hidden">
                <span v-for="t in (c.tags || []).slice(0, 3)" :key="t" class="text-[10px] px-1.5 py-0.2 rounded bg-blue-50 text-blue-600 max-w-full truncate">#{{ t }}</span>
              </div>

              <div class="flex items-center justify-between gap-1 text-[10px] text-[var(--app-text-muted,#888)] pt-1 border-t border-[var(--app-border,#f1f5f9)]">
                <span class="truncate min-w-0 flex-1">{{ nextSopHint(c) }}</span>
                <span class="text-[#07c160] font-medium shrink-0">对话 →</span>
              </div>
            </article>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'

const props = defineProps({
  stages: { type: Array, default: () => [] },
  pools: { type: Array, default: () => [] },
  customers: { type: Array, default: () => [] },
  journeySops: { type: Object, default: () => ({}) },
  completedSteps: { type: Array, default: () => [] },
  privacyMode: { type: Boolean, default: false },
})

const emit = defineEmits(['move-stage', 'open-customer', 'add-contact'])

const kw = ref('')
const poolFilter = ref('')
const draggingUsername = ref('')
const dragOverStage = ref('')

const poolLabel = (id) => props.pools.find((p) => p.id === id)?.label || '培育池'
const poolBadgeClass = (id) => ({
  activate: 'bg-amber-100 text-amber-800',
  nurture: 'bg-[#07c160]/12 text-[#07c160]',
  repurchase: 'bg-emerald-100 text-emerald-800',
  care: 'bg-sky-100 text-sky-700',
  long_term: 'bg-indigo-100 text-indigo-700',
  dnd: 'bg-rose-50 text-rose-600',
  acquaintance: 'bg-gray-100 text-gray-500',
}[id] || 'bg-gray-100 text-gray-600')

const stageDotClass = (id) => ({
  new_icebreak: 'bg-sky-500',
  diagnose: 'bg-indigo-500',
  quoted: 'bg-amber-500',
  closing: 'bg-rose-500',
  won: 'bg-[#07c160]',
  dormant: 'bg-gray-400',
}[id] || 'bg-gray-400')

const customersByStage = (stageId) => {
  const q = kw.value.trim().toLowerCase()
  return props.customers.filter((c) => {
    if ((c.journeyStage || 'new_icebreak') !== stageId) return false
    if (poolFilter.value && c.pool !== poolFilter.value) return false
    if (!q) return true
    const hay = `${c.displayName} ${c.username} ${(c.tags || []).join(' ')} ${c.milestoneText || ''}`.toLowerCase()
    return hay.includes(q)
  })
}

const nextSopHint = (c) => {
  const steps = props.journeySops?.[c.journeyStage] || []
  if (!steps.length) return '暂无 SOP'
  const doneSet = new Set(props.completedSteps || [])
  const nextStep = steps.find((s) => !doneSet.has(`${c.username}|${c.journeyStage}|${s.id}`))
  if (!nextStep) return `✅ 本阶段 ${steps.length} 步已完成`
  return `下一步：${nextStep.title}`
}

const onDragStart = (username, event) => {
  draggingUsername.value = username
  try {
    event?.dataTransfer?.setData('text/plain', username)
    if (event?.dataTransfer) event.dataTransfer.effectAllowed = 'move'
  } catch {}
}

const onColumnDragLeave = (stageId) => {
  if (dragOverStage.value === stageId) dragOverStage.value = ''
}

const onDropToStage = (stageId) => {
  const u = draggingUsername.value
  dragOverStage.value = ''
  draggingUsername.value = ''
  if (!u) return
  const target = props.customers.find((c) => c.username === u)
  if (!target || target.journeyStage === stageId) return
  emit('move-stage', { customer: target, stage: stageId })
}

const onDragEnd = () => {
  draggingUsername.value = ''
  dragOverStage.value = ''
}
</script>
