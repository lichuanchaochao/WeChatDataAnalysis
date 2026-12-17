<template>
  <div class="max-w-4xl mx-auto flex flex-col gap-4">
    <div class="flex items-center justify-between gap-3 flex-wrap">
      <div>
        <h2 class="text-base font-semibold">客户旅途 SOP 模板（配一次，自动往「今日待办」与「运营日历」派活）</h2>
        <p class="text-xs text-[var(--app-text-muted,#888)] mt-0.5">
          当客户进入某个阶段（或在旅途看板拖拽换阶段）时，系统自动按「第 N 天（D+N）」算出跟进日期，到点推送到你的今日待办和日历，绝不自动乱发。
        </p>
      </div>
      <button
        type="button"
        class="px-4 py-1.5 rounded-lg bg-[#07c160] text-white text-xs font-medium hover:brightness-95 disabled:opacity-50"
        :disabled="saving"
        @click="saveNow"
      >
        {{ saving ? '保存中…' : '保存全部 SOP 模板' }}
      </button>
    </div>

    <!-- 阶段切换胶囊 -->
    <div class="flex flex-wrap gap-1.5">
      <button
        v-for="s in stages"
        :key="s.id"
        type="button"
        class="px-3 py-1.5 rounded-lg text-xs border transition"
        :class="activeStage === s.id ? 'border-[#07c160] bg-[#07c160]/12 text-[#07c160] font-semibold' : 'border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] text-[var(--app-text-secondary,#555)]'"
        @click="activeStage = s.id"
      >
        {{ s.label }} ({{ (draftSops[s.id] || []).length }} 步)
      </button>
    </div>

    <!-- 当前阶段的步骤列表 -->
    <div class="rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface,#fff)] p-4 flex flex-col gap-3">
      <div class="flex items-center justify-between">
        <span class="text-xs font-semibold">「{{ currentStageLabel }}」跟进节奏</span>
        <button
          type="button"
          class="px-2.5 py-1 rounded-md border border-[#07c160] text-[#07c160] text-xs hover:bg-[#07c160]/10"
          @click="addStep"
        >
          + 新增跟进节点
        </button>
      </div>

      <div v-if="!(draftSops[activeStage] || []).length" class="text-xs text-center text-[var(--app-text-muted,#888)] py-8">
        该阶段暂未配置 SOP 节点，点右上「+ 新增跟进节点」添加。
      </div>

      <div
        v-for="(step, idx) in (draftSops[activeStage] || [])"
        :key="step.id || idx"
        class="p-3 rounded-xl border border-[var(--app-border,#e5e7eb)] bg-[var(--app-surface-subtle,#fafafa)] flex flex-col gap-2"
      >
        <div class="flex items-center gap-2 flex-wrap text-xs">
          <label class="flex items-center gap-1 shrink-0">
            <span class="text-[var(--app-text-muted,#666)]">进入后第</span>
            <input v-model.number="step.dayOffset" type="number" min="0" max="365" class="w-14 h-7 px-1.5 text-center rounded border border-[var(--app-border,#d1d5db)] bg-white" />
            <span class="text-[var(--app-text-muted,#666)]">天</span>
          </label>
          <input v-model="step.title" type="text" placeholder="节点标题（如：D3 发同类案例）" class="flex-1 min-w-[160px] h-7 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-white" />
          <select v-model="step.channel" class="h-7 px-2 rounded border border-[var(--app-border,#d1d5db)] bg-white">
            <option value="1v1">1v1 私聊</option>
            <option value="moments">朋友圈配合</option>
            <option value="group">社群互动</option>
          </select>
          <button type="button" class="px-2 py-1 rounded text-rose-500 hover:bg-rose-50 text-[11px]" @click="removeStep(idx)">删除</button>
        </div>
        <textarea
          v-model="step.content"
          rows="2"
          placeholder="建议发送的话术/参考内容（到点时可直接一键复制到微信发给客户）…"
          class="w-full p-2 text-xs rounded-lg border border-[var(--app-border,#e5e7eb)] bg-white outline-none focus:border-[#07c160]"
        />
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({
  stages: { type: Array, default: () => [] },
  sops: { type: Object, default: () => ({}) },
  saving: { type: Boolean, default: false },
})

const emit = defineEmits(['save'])

const activeStage = ref('new_icebreak')
const draftSops = ref({})

const syncFromProps = () => {
  const cloned = {}
  for (const s of props.stages || []) {
    cloned[s.id] = (props.sops?.[s.id] || []).map((item) => ({ ...item }))
  }
  draftSops.value = cloned
}

watch(() => [props.stages, props.sops], syncFromProps, { immediate: true, deep: true })

const currentStageLabel = computed(() => props.stages.find((s) => s.id === activeStage.value)?.label || activeStage.value)

const addStep = () => {
  const list = draftSops.value[activeStage.value] || []
  const lastDay = list.length ? Number(list[list.length - 1].dayOffset || 0) : -1
  const nextDay = lastDay < 0 ? 0 : lastDay + 3
  list.push({
    id: `${activeStage.value}_${Date.now()}`,
    dayOffset: nextDay,
    title: `D${nextDay} 跟进动作`,
    channel: '1v1',
    content: '',
  })
  draftSops.value[activeStage.value] = list
}

const removeStep = (idx) => {
  const list = draftSops.value[activeStage.value] || []
  list.splice(idx, 1)
  draftSops.value[activeStage.value] = list
}

const saveNow = () => {
  emit('save', draftSops.value)
}
</script>
