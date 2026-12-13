import { defineStore } from 'pinia'

import {
  UI_AVATAR_SHAPE_ROUND,
  UI_AVATAR_SHAPE_SQUARE,
  UI_CHAT_STYLE_CLASSIC,
  UI_CHAT_STYLE_OFFICE,
  UI_THEME_DARK,
  UI_THEME_LIGHT,
  applyAvatarShape,
  applyChatStyle,
  applyUiTheme,
  normalizeAvatarShape,
  normalizeChatStyle,
  normalizeUiTheme,
  readAvatarShape,
  readChatStyle,
  readUiTheme,
  writeAvatarShape,
  writeChatStyle,
  writeUiTheme,
} from '~/lib/ui-theme'

export const useThemeStore = defineStore('theme', () => {
  const theme = ref(UI_THEME_LIGHT)
  const chatStyle = ref(UI_CHAT_STYLE_CLASSIC)
  const avatarShape = ref(UI_AVATAR_SHAPE_SQUARE)
  const initialized = ref(false)

  const isDark = computed(() => theme.value === UI_THEME_DARK)
  const isOffice = computed(() => chatStyle.value === UI_CHAT_STYLE_OFFICE)

  const set = (nextTheme) => {
    theme.value = normalizeUiTheme(nextTheme, UI_THEME_LIGHT)
    writeUiTheme(theme.value)
    applyUiTheme(theme.value)
  }

  const setChatStyle = (nextStyle) => {
    chatStyle.value = normalizeChatStyle(nextStyle, UI_CHAT_STYLE_CLASSIC)
    writeChatStyle(chatStyle.value)
    applyChatStyle(chatStyle.value)
  }

  const setAvatarShape = (nextShape) => {
    avatarShape.value = normalizeAvatarShape(nextShape, UI_AVATAR_SHAPE_SQUARE)
    writeAvatarShape(avatarShape.value)
    applyAvatarShape(avatarShape.value)
  }

  const init = () => {
    if (!process.client) return
    initialized.value = true
    theme.value = readUiTheme(theme.value)
    chatStyle.value = readChatStyle(chatStyle.value)
    avatarShape.value = readAvatarShape(avatarShape.value)
    applyUiTheme(theme.value)
    applyChatStyle(chatStyle.value)
    applyAvatarShape(avatarShape.value)
  }

  const toggle = () => {
    set(isDark.value ? UI_THEME_LIGHT : UI_THEME_DARK)
  }

  return {
    theme,
    chatStyle,
    avatarShape,
    initialized,
    isDark,
    isOffice,
    init,
    set,
    setChatStyle,
    setAvatarShape,
    toggle,
  }
})
