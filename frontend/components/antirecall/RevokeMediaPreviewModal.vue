<template>
  <Teleport to="body">
    <div
      v-if="media"
      class="fixed inset-0 z-[140] flex items-center justify-center bg-black/80 p-4 sm:p-6 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      :aria-label="media.kind === 'video' ? '撤回视频播放预览' : '撤回图片大图预览'"
      @click.self="$emit('close')"
    >
      <!-- Image / Emoji Lightbox -->
      <div
        v-if="media.kind === 'image'"
        class="relative flex max-h-[92vh] max-w-[92vw] flex-col items-center"
        @wheel.prevent="onWheel"
      >
        <div class="overflow-hidden rounded-xl shadow-2xl">
          <img
            :src="media.url"
            alt="撤回图片大图"
            class="max-h-[82vh] max-w-[88vw] object-contain transition-transform duration-150 select-none"
            :style="{ transform: `scale(${scale})` }"
          />
        </div>

        <!-- Zoom toolbar -->
        <div class="mt-3 flex items-center gap-2 rounded-full bg-black/75 px-3.5 py-1.5 text-xs text-white shadow-lg border border-white/15">
          <button
            type="button"
            class="rounded px-1.5 py-0.5 hover:bg-white/15 transition"
            title="缩小"
            @click="zoomOut"
          >
            −
          </button>
          <span class="min-w-[44px] text-center tabular-nums">{{ Math.round(scale * 100) }}%</span>
          <button
            type="button"
            class="rounded px-1.5 py-0.5 hover:bg-white/15 transition"
            title="放大"
            @click="zoomIn"
          >
            +
          </button>
          <button
            v-if="scale !== 1"
            type="button"
            class="rounded px-2 py-0.5 text-[11px] text-emerald-300 hover:bg-white/15 transition"
            @click="scale = 1"
          >
            重置
          </button>
          <button
            v-if="media.item"
            type="button"
            class="ml-1 rounded-full bg-[#07C160] px-2.5 py-0.5 text-[11px] font-medium text-white hover:bg-[#06ad56] transition"
            @click="$emit('locate', media.item); $emit('close')"
          >
            定位到原消息
          </button>
        </div>

        <button
          type="button"
          class="absolute -top-3 -right-3 flex h-8 w-8 items-center justify-center rounded-full bg-black/80 text-white border border-white/20 hover:bg-black transition"
          title="关闭 (Esc)"
          @click="$emit('close')"
        >
          ✕
        </button>
      </div>

      <!-- Video Player Modal -->
      <div
        v-else-if="media.kind === 'video'"
        class="relative flex w-full max-w-[760px] flex-col overflow-hidden rounded-2xl border border-white/15 bg-[#141619] text-white shadow-2xl"
      >
        <div class="flex items-center justify-between border-b border-white/10 px-4 py-3">
          <div class="min-w-0">
            <div class="truncate text-[13.5px] font-semibold">
              撤回视频预览
              <span v-if="media.item?.sessionDisplayName" class="font-normal text-gray-400">
                · {{ media.item.sessionDisplayName }}
              </span>
            </div>
            <div v-if="media.item?.originalCreateTimeText" class="text-[11px] text-gray-400">
              原消息发于 {{ media.item.originalCreateTimeText }}
            </div>
          </div>
          <button
            type="button"
            class="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-white/10 text-gray-200 hover:bg-white/20 transition"
            title="关闭 (Esc)"
            @click="$emit('close')"
          >
            ✕
          </button>
        </div>

        <div class="relative flex min-h-[280px] max-h-[76vh] items-center justify-center bg-black">
          <video
            v-if="media.videoUrl && !videoLoadFailed"
            :key="media.videoUrl"
            :src="media.videoUrl"
            :poster="media.posterUrl || undefined"
            controls
            autoplay
            playsinline
            class="max-h-[72vh] w-full object-contain outline-none"
            @error="videoLoadFailed = true"
          />

          <div v-else class="flex flex-col items-center justify-center gap-3 px-6 py-10 text-center">
            <img
              v-if="media.posterUrl && !posterFailed"
              :src="media.posterUrl"
              alt="视频封面"
              class="max-h-44 rounded-lg border border-white/15 object-contain opacity-85"
              @error="posterFailed = true"
            />
            <div class="flex h-12 w-12 items-center justify-center rounded-full bg-white/10 text-amber-300">
              <svg class="h-6 w-6" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8">
                <polygon points="23 7 16 12 23 17 23 7" />
                <rect x="1" y="5" width="15" height="14" rx="2" ry="2" />
              </svg>
            </div>
            <div class="max-w-md space-y-1">
              <div class="text-[13.5px] font-medium text-gray-100">本机暂未缓存该撤回视频的完整 MP4 文件</div>
              <div class="text-[12px] leading-relaxed text-gray-400">
                微信客户端在您未点开播放视频前仅缓存缩略封面（或已在撤回时清理临时文件）。您可先在电脑端微信该会话中点开被防撤回保留的视频下载一次，即可直接在此播放。
              </div>
            </div>
          </div>
        </div>

        <div class="flex items-center justify-between gap-2 border-t border-white/10 bg-[#181b1f] px-4 py-2.5 text-xs">
          <span class="text-gray-400">
            {{ videoLoadFailed ? '仅封面/元信息可用' : '本地只读解码播放' }}
          </span>
          <div class="flex items-center gap-2">
            <button
              v-if="media.item"
              type="button"
              class="rounded-lg bg-[#07C160] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#06ad56] transition"
              @click="$emit('locate', media.item); $emit('close')"
            >
              定位到原消息
            </button>
            <button
              type="button"
              class="rounded-lg border border-white/15 px-3 py-1.5 text-xs text-gray-300 hover:bg-white/10 transition"
              @click="$emit('close')"
            >
              关闭
            </button>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({
  media: { type: Object, default: null }
})

const emit = defineEmits(['close', 'locate'])

const scale = ref(1)
const videoLoadFailed = ref(false)
const posterFailed = ref(false)

watch(
  () => props.media,
  () => {
    scale.value = 1
    videoLoadFailed.value = false
    posterFailed.value = false
  }
)

const zoomIn = () => {
  scale.value = Math.min(4, Number((scale.value + 0.25).toFixed(2)))
}
const zoomOut = () => {
  scale.value = Math.max(0.5, Number((scale.value - 0.25).toFixed(2)))
}
const onWheel = (e) => {
  if (e.deltaY < 0) zoomIn()
  else if (e.deltaY > 0) zoomOut()
}

const onKeydown = (e) => {
  if (e.key === 'Escape' && props.media) {
    emit('close')
  }
}

onMounted(() => {
  if (typeof window !== 'undefined') {
    window.addEventListener('keydown', onKeydown)
  }
})

onBeforeUnmount(() => {
  if (typeof window !== 'undefined') {
    window.removeEventListener('keydown', onKeydown)
  }
})
</script>
