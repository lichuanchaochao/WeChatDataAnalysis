<template>
  <div v-if="isDesktop" class="desktop-titlebar" @dblclick="toggleMaximize">
    <div class="flex-1" />

    <!-- 隐私模式 & 深色模式快捷图标（仅图标，悬停显示中文提示，位于最小化按钮左侧） -->
    <div
      class="desktop-titlebar-quick-actions"
      :class="{ 'desktop-titlebar-quick-actions--overlay': usesNativeWindowControls }"
      @dblclick.stop
    >
      <button
        class="desktop-titlebar-quick-btn"
        :class="{ 'is-active': privacyMode }"
        type="button"
        :aria-label="privacyToggleTitle"
        :title="privacyToggleTitle"
        @click="privacyStore.toggle"
      >
        <svg class="desktop-titlebar-quick-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">
          <path v-if="privacyMode" stroke-linecap="round" stroke-linejoin="round" d="M3.98 8.223A10.477 10.477 0 001.934 12C3.226 16.338 7.244 19.5 12 19.5c.993 0 1.953-.138 2.863-.395M6.228 6.228A10.45 10.45 0 0112 4.5c4.756 0 8.773 3.162 10.065 7.498a10.523 10.523 0 01-4.293 5.774M6.228 6.228L3 3m3.228 3.228l3.65 3.65m7.894 7.894L21 21m-3.228-3.228l-3.65-3.65m0 0a3 3 0 10-4.243-4.243m4.242 4.242L9.88 9.88" />
          <path v-else stroke-linecap="round" stroke-linejoin="round" d="M2.036 12.322a1.012 1.012 0 010-.639C3.423 7.51 7.36 4.5 12 4.5c4.638 0 8.573 3.007 9.963 7.178.07.207.07.431 0 .639C20.577 16.49 16.64 19.5 12 19.5c-4.638 0-8.573-3.007-9.963-7.178z" />
          <circle v-if="!privacyMode" cx="12" cy="12" r="3" />
        </svg>
      </button>

      <button
        class="desktop-titlebar-quick-btn"
        :class="{ 'is-active': themeStore.isDark }"
        type="button"
        :aria-label="themeToggleTitle"
        :title="themeToggleTitle"
        @click="themeStore.toggle"
      >
        <svg
          v-if="themeStore.isDark"
          class="desktop-titlebar-quick-svg"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.7"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="4.5" />
          <path d="M12 2.5v2.2M12 19.3v2.2M4.93 4.93l1.56 1.56M17.51 17.51l1.56 1.56M2.5 12h2.2M19.3 12h2.2M4.93 19.07l1.56-1.56M17.51 6.49l1.56-1.56" />
        </svg>
        <svg
          v-else
          class="desktop-titlebar-quick-svg"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path d="M21 12.79A9 9 0 1 1 11.21 3c-.08.5-.12 1.01-.12 1.54a8.25 8.25 0 0 0 8.37 8.25c.52 0 1.03-.04 1.54-.12Z" />
        </svg>
      </button>
    </div>

    <div v-if="!usesNativeWindowControls" class="desktop-titlebar-controls">
      <button
        class="desktop-titlebar-btn"
        type="button"
        aria-label="最小化"
        title="最小化"
        @click="minimize"
      >
        <span class="desktop-titlebar-icon desktop-titlebar-icon-minimize" />
      </button>

      <button
        class="desktop-titlebar-btn"
        type="button"
        aria-label="最大化"
        title="最大化"
        @click="toggleMaximize"
      >
        <span class="desktop-titlebar-icon desktop-titlebar-icon-maximize" />
      </button>

      <button
        class="desktop-titlebar-btn desktop-titlebar-btn-close"
        type="button"
        aria-label="关闭"
        title="关闭"
        @click="closeWindow"
      >
        <span class="desktop-titlebar-icon desktop-titlebar-icon-close" />
      </button>
    </div>
  </div>
</template>

<script setup>
import { usePrivacyStore } from '~/stores/privacy'
import { useThemeStore } from '~/stores/theme'

// Keep SSR/client initial DOM consistent; enable desktop titlebar after mount.
const isDesktop = ref(false)
const usesNativeWindowControls = ref(false)

const privacyStore = usePrivacyStore()
const themeStore = useThemeStore()
const { privacyMode } = storeToRefs(privacyStore)

const privacyToggleTitle = computed(() => (privacyMode.value ? '关闭隐私模式' : '开启隐私模式'))
const themeToggleTitle = computed(() => (themeStore.isDark ? '切换浅色模式' : '切换深色模式'))

onMounted(() => {
  const api = window?.wechatDesktop
  isDesktop.value = !!api
  usesNativeWindowControls.value = api?.windowControlsMode === 'overlay'
})

const minimize = () => {
  window.wechatDesktop?.minimize?.()
}

const toggleMaximize = () => {
  window.wechatDesktop?.toggleMaximize?.()
}

const closeWindow = () => {
  window.wechatDesktop?.close?.()
}
</script>

<style scoped>
.desktop-titlebar {
  height: var(--desktop-titlebar-height, 32px);
  background: transparent;
  display: flex;
  align-items: stretch;
  flex-shrink: 0;

  /* Allow dragging the window from the title bar area */
  -webkit-app-region: drag;
  user-select: none;
}

.desktop-titlebar-quick-actions {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  margin-right: 4px;
  -webkit-app-region: no-drag;
}

.desktop-titlebar-quick-actions--overlay {
  /* Windows titleBarOverlay 占用右上角 3×46px = 138px，留出 6px 间距紧贴最小化按钮左侧 */
  margin-right: 144px;
}

.desktop-titlebar-quick-btn {
  width: 30px;
  height: 26px;
  border-radius: 6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: transparent;
  border: 0;
  padding: 0;
  margin: 0;
  color: var(--desktop-titlebar-icon, #555555);
  cursor: pointer;
  transition: background-color 140ms ease, color 140ms ease;
}

.desktop-titlebar-quick-btn:hover {
  background: rgba(128, 128, 128, 0.14);
  color: var(--app-text-primary, #111111);
}

.desktop-titlebar-quick-btn.is-active {
  color: var(--app-accent, #07c160);
}

.desktop-titlebar-quick-svg {
  width: 15px;
  height: 15px;
  display: block;
}

.desktop-titlebar-controls {
  display: flex;
  align-items: stretch;

  /* Ensure buttons remain clickable */
  -webkit-app-region: no-drag;
}

.desktop-titlebar-btn {
  width: var(--desktop-titlebar-btn-width, 46px);
  height: var(--desktop-titlebar-height, 32px);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: transparent;
  border: 0;
  padding: 0;
  margin: 0;
  cursor: default;
}

.desktop-titlebar-btn:hover {
  background: transparent;
}

.desktop-titlebar-btn:active {
  background: transparent;
}

.desktop-titlebar-btn-close:hover {
  background: transparent;
}

.desktop-titlebar-btn-close:active {
  background: transparent;
}

.desktop-titlebar-icon {
  display: inline-block;
  width: 12px;
  height: 12px;
  position: relative;
}

.desktop-titlebar-icon-minimize::before {
  content: "";
  position: absolute;
  left: 1px;
  right: 1px;
  /* Optical centering: the glyph was anchored to the bottom, so it looked low. */
  top: 5px;
  height: 1px;
  background: var(--desktop-titlebar-icon);
}

.desktop-titlebar-icon-maximize::before {
  content: "";
  position: absolute;
  left: 2px;
  top: 2px;
  right: 2px;
  bottom: 2px;
  border: 1px solid var(--desktop-titlebar-icon);
  box-sizing: border-box;
}

.desktop-titlebar-icon-close::before,
.desktop-titlebar-icon-close::after {
  content: "";
  position: absolute;
  left: 1px;
  right: 1px;
  top: 50%;
  height: 1px;
  background: var(--desktop-titlebar-icon);
  transform-origin: center;
}

.desktop-titlebar-icon-close::before {
  transform: translateY(-50%) rotate(45deg);
}

.desktop-titlebar-icon-close::after {
  transform: translateY(-50%) rotate(-45deg);
}

.desktop-titlebar-btn-close:hover .desktop-titlebar-icon-close::before,
.desktop-titlebar-btn-close:hover .desktop-titlebar-icon-close::after {
  background: #e81123;
}
</style>
