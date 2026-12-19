<template>
  <div class="flex flex-col gap-1.5">
    <div class="flex items-center justify-between gap-2 flex-wrap">
      <span class="text-[11px] text-[var(--app-text-muted,#777)]">{{ title }}</span>
      <div class="flex items-center gap-1.5">
        <button
          type="button"
          class="px-2.5 py-1 rounded-md border border-[#07c160]/50 bg-[#07c160]/10 text-[#07c160] text-[11px] font-medium hover:bg-[#07c160]/20 disabled:opacity-50"
          :disabled="disabled"
          @click="chooseLocalFiles"
        >
          {{ choosing ? '打开文件选择…' : '选择本地文件' }}
        </button>
        <button
          v-if="items.length"
          type="button"
          class="px-2 py-1 rounded-md border border-[var(--app-border,#d1d5db)] text-[10.5px] text-[var(--app-text-muted,#666)] hover:border-rose-300 hover:text-rose-600 disabled:opacity-50"
          :disabled="disabled"
          @click="clearAll"
        >
          清空附件
        </button>
      </div>
    </div>

    <div
      class="rounded-xl border-2 border-dashed transition-colors p-2 flex flex-col gap-1.5"
      :class="dragging ? 'border-[#07c160] bg-[#07c160]/10' : 'border-[var(--app-border,#d1d5db)] bg-[var(--app-surface-subtle,#fafafa)]'"
      @dragenter.prevent="onDragEnter"
      @dragover.prevent="onDragOver"
      @dragleave.prevent="onDragLeave"
      @drop.prevent="onDrop"
    >
      <textarea
        v-model="textProxy"
        :rows="rows"
        :placeholder="placeholder"
        :disabled="disabled"
        class="w-full p-1.5 rounded-md border border-transparent bg-transparent font-mono text-[11px] resize-y focus:outline-none focus:border-[#07c160]/40 disabled:opacity-60"
      />
      <div class="flex items-center justify-between gap-2 flex-wrap px-1">
        <span class="text-[10px] leading-relaxed text-[var(--app-text-muted,#888)]">{{ hint }}</span>
        <span v-if="items.length" class="text-[10px] font-medium text-[#07c160]">已选 {{ items.length }} 个附件</span>
      </div>
      <div v-if="items.length" class="flex flex-wrap gap-1.5 pt-0.5 px-0.5">
        <span
          v-for="it in items"
          :key="it.path"
          class="inline-flex items-center gap-1 max-w-full pl-1.5 pr-1 py-0.5 rounded-full border border-[#07c160]/35 bg-white text-[10.5px] text-[var(--app-text-primary,#222)] shadow-sm"
          :title="it.path"
        >
          <span aria-hidden="true">{{ attachmentKindIcon(it.path) }}</span>
          <span class="truncate max-w-[220px]">{{ it.name }}</span>
          <span class="text-[9px] uppercase text-[var(--app-text-muted,#888)]">{{ it.ext.replace('.', '') || '文件' }}</span>
          <button
            type="button"
            class="ml-0.5 w-4 h-4 inline-flex items-center justify-center rounded-full text-rose-500 hover:bg-rose-50 hover:text-rose-700 font-bold leading-none disabled:opacity-50"
            :disabled="disabled"
            title="移除该附件"
            @click="removeAt(it.path)"
          >
            ×
          </button>
        </span>
      </div>
      <div v-if="errorMsg" class="text-[10.5px] text-rose-600 px-1">{{ errorMsg }}</div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import {
  attachmentExtension,
  attachmentFileName,
  attachmentKindIcon,
  cleanAttachmentPath,
  parseAttachmentPaths,
} from '~/utils/attachmentFiles'

const props = defineProps({
  modelValue: { type: String, default: '' },
  title: { type: String, default: '本地附件（图片 / 视频 / 文件，可选）' },
  hint: {
    type: String,
    default: '支持点击「选择本地文件」多选、直接拖拽本地文件到此处，或手动粘贴绝对路径（每行一个，带不带引号均可）。',
  },
  placeholder: {
    type: String,
    default: 'C:\\Users\\admin\\Pictures\\test.png\n"C:\\Users\\admin\\Documents\\报价单.pdf"',
  },
  rows: { type: Number, default: 2 },
  chooseTitle: { type: String, default: '选择要发送的本地附件' },
  disabled: { type: Boolean, default: false },
})

const emit = defineEmits(['update:modelValue'])
const choosing = ref(false)
const dragging = ref(false)
const errorMsg = ref('')
let dragDepth = 0

const textProxy = computed({
  get: () => props.modelValue || '',
  set: (val) => {
    errorMsg.value = ''
    emit('update:modelValue', val)
  },
})

const items = computed(() =>
  parseAttachmentPaths(textProxy.value).map((path) => ({
    path,
    name: attachmentFileName(path),
    ext: attachmentExtension(path),
  }))
)

const updatePaths = (paths) => {
  const uniq = parseAttachmentPaths(paths)
  emit('update:modelValue', uniq.join('\n'))
}

const addPaths = (paths) => {
  if (!paths?.length) return
  const existing = new Set(items.value.map((it) => it.path))
  const merged = [...items.value.map((it) => it.path)]
  for (const raw of paths) {
    const p = cleanAttachmentPath(raw)
    if (!p || existing.has(p)) continue
    existing.add(p)
    merged.push(p)
  }
  updatePaths(merged)
}

const removeAt = (path) => {
  updatePaths(items.value.map((it) => it.path).filter((p) => p !== path))
}

const clearAll = () => {
  errorMsg.value = ''
  emit('update:modelValue', '')
}

const chooseLocalFiles = async () => {
  if (props.disabled || choosing.value) return
  errorMsg.value = ''
  const desktop = typeof window !== 'undefined' ? window.wechatDesktop : null
  if (!desktop?.chooseFiles) {
    errorMsg.value = '当前环境未提供桌面端文件选择能力，请手动粘贴本地绝对路径。'
    return
  }
  choosing.value = true
  try {
    const res = await desktop.chooseFiles({ title: props.chooseTitle })
    const paths = Array.isArray(res) ? res : Array.isArray(res?.filePaths) ? res.filePaths : []
    if (paths.length) addPaths(paths)
  } catch (e) {
    errorMsg.value = e?.message || '选择本地文件失败'
  } finally {
    choosing.value = false
  }
}

const onDragEnter = () => {
  if (props.disabled) return
  dragDepth += 1
  dragging.value = true
}

const onDragOver = (event) => {
  if (props.disabled) return
  if (event?.dataTransfer) event.dataTransfer.dropEffect = 'copy'
  dragging.value = true
}

const onDragLeave = () => {
  if (props.disabled) return
  dragDepth = Math.max(0, dragDepth - 1)
  if (dragDepth === 0) dragging.value = false
}

const onDrop = (event) => {
  if (props.disabled) return
  dragDepth = 0
  dragging.value = false
  errorMsg.value = ''
  const files = Array.from(event?.dataTransfer?.files || [])
  if (!files.length) return
  const desktop = typeof window !== 'undefined' ? window.wechatDesktop : null
  const paths = []
  const missing = []
  for (const file of files) {
    let resolved = ''
    try {
      if (desktop?.getPathForFile) resolved = String(desktop.getPathForFile(file) || '')
    } catch {
      resolved = ''
    }
    if (!resolved && typeof file?.path === 'string') resolved = file.path
    resolved = cleanAttachmentPath(resolved)
    if (resolved) paths.push(resolved)
    else if (file?.name) missing.push(file.name)
  }
  if (paths.length) addPaths(paths)
  if (missing.length) {
    const suffix = paths.length ? `；以下文件无法读取绝对路径：${missing.join('、')}` : `无法读取拖拽文件的本地绝对路径：${missing.join('、')}。请在桌面端拖拽，或手动粘贴完整路径。`
    errorMsg.value = suffix
  }
}
</script>
