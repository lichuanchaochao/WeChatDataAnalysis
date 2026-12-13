<template>
  <button type="button" class="agent-copy-action" :aria-label="label" :title="label" @click="copy"><component :is="copied ? Check : Copy" :size="16" :stroke-width="1.8" aria-hidden="true" /></button>
  <button type="button" class="agent-copy-action" aria-label="导出为 Markdown" title="导出为 Markdown (.md)" @click="exportMarkdown"><Download :size="16" :stroke-width="1.8" aria-hidden="true" /></button>
  <span v-if="failed" class="agent-error" role="status">复制失败，请重试</span>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { Check, Copy, Download } from '@lucide/vue'
import { copyAgentText } from '~/utils/agentMarkdown'
const props = defineProps({ text: String, citations: Array, references: Array })
const copied = ref(false), failed = ref(false)
const label = computed(() => copied.value ? '已复制回答' : '复制回答')
// 历史摘要和完整运行共用同一复制入口，复制内容包含可读的出处。
watch(() => [props.text, props.citations, props.references], () => { copied.value = false; failed.value = false })
const copy = async () => {
  try {
    await navigator.clipboard.writeText(copyAgentText(props.text, props.citations, props.references))
    copied.value = true; failed.value = false
  } catch { copied.value = false; failed.value = true }
}
const exportMarkdown = () => {
  const mdText = copyAgentText(props.text, props.citations, props.references)
  if (!mdText) return
  const now = new Date()
  const stamp = `${now.getFullYear()}${String(now.getMonth() + 1).padStart(2, '0')}${String(now.getDate()).padStart(2, '0')}-${String(now.getHours()).padStart(2, '0')}${String(now.getMinutes()).padStart(2, '0')}`
  const blob = new Blob([mdText], { type: 'text/markdown;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `wechat-ai-summary-${stamp}.md`
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
</script>
