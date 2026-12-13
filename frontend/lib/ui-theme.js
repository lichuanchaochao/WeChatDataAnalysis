export const UI_THEME_KEY = 'ui.theme'
export const UI_THEME_LIGHT = 'light'
export const UI_THEME_DARK = 'dark'

export const UI_CHAT_STYLE_KEY = 'ui.chatStyle'
export const UI_CHAT_STYLE_CLASSIC = 'classic'
export const UI_CHAT_STYLE_OFFICE = 'office'

export const UI_AVATAR_SHAPE_KEY = 'ui.avatarShape'
export const UI_AVATAR_SHAPE_SQUARE = 'square'
export const UI_AVATAR_SHAPE_ROUND = 'round'

export const normalizeUiTheme = (value, fallback = UI_THEME_LIGHT) => {
  const normalized = String(value || '').trim().toLowerCase()
  if (normalized === UI_THEME_DARK) return UI_THEME_DARK
  if (normalized === UI_THEME_LIGHT) return UI_THEME_LIGHT
  return fallback === UI_THEME_DARK ? UI_THEME_DARK : UI_THEME_LIGHT
}

export const normalizeChatStyle = (value, fallback = UI_CHAT_STYLE_CLASSIC) => {
  const normalized = String(value || '').trim().toLowerCase()
  if (normalized === UI_CHAT_STYLE_OFFICE) return UI_CHAT_STYLE_OFFICE
  if (normalized === UI_CHAT_STYLE_CLASSIC) return UI_CHAT_STYLE_CLASSIC
  return fallback === UI_CHAT_STYLE_OFFICE ? UI_CHAT_STYLE_OFFICE : UI_CHAT_STYLE_CLASSIC
}

export const normalizeAvatarShape = (value, fallback = UI_AVATAR_SHAPE_SQUARE) => {
  const normalized = String(value || '').trim().toLowerCase()
  if (normalized === UI_AVATAR_SHAPE_ROUND) return UI_AVATAR_SHAPE_ROUND
  if (normalized === UI_AVATAR_SHAPE_SQUARE) return UI_AVATAR_SHAPE_SQUARE
  return fallback === UI_AVATAR_SHAPE_ROUND ? UI_AVATAR_SHAPE_ROUND : UI_AVATAR_SHAPE_SQUARE
}

export const readUiTheme = (fallback = UI_THEME_LIGHT) => {
  if (!process.client) return normalizeUiTheme(fallback)
  try {
    const raw = localStorage.getItem(UI_THEME_KEY)
    return normalizeUiTheme(raw, fallback)
  } catch {
    return normalizeUiTheme(fallback)
  }
}

export const writeUiTheme = (theme) => {
  if (!process.client) return
  try {
    localStorage.setItem(UI_THEME_KEY, normalizeUiTheme(theme))
  } catch {}
}

export const readChatStyle = (fallback = UI_CHAT_STYLE_CLASSIC) => {
  if (!process.client) return normalizeChatStyle(fallback)
  try {
    return normalizeChatStyle(localStorage.getItem(UI_CHAT_STYLE_KEY), fallback)
  } catch {
    return normalizeChatStyle(fallback)
  }
}

export const writeChatStyle = (style) => {
  if (!process.client) return
  try {
    localStorage.setItem(UI_CHAT_STYLE_KEY, normalizeChatStyle(style))
  } catch {}
}

export const readAvatarShape = (fallback = UI_AVATAR_SHAPE_SQUARE) => {
  if (!process.client) return normalizeAvatarShape(fallback)
  try {
    return normalizeAvatarShape(localStorage.getItem(UI_AVATAR_SHAPE_KEY), fallback)
  } catch {
    return normalizeAvatarShape(fallback)
  }
}

export const writeAvatarShape = (shape) => {
  if (!process.client) return
  try {
    localStorage.setItem(UI_AVATAR_SHAPE_KEY, normalizeAvatarShape(shape))
  } catch {}
}

export const applyUiTheme = (theme) => {
  if (!process.client || typeof document === 'undefined') return
  const normalized = normalizeUiTheme(theme)
  const root = document.documentElement
  root.dataset.theme = normalized
  root.classList.toggle('theme-dark', normalized === UI_THEME_DARK)
  root.style.colorScheme = normalized === UI_THEME_DARK ? 'dark' : 'light'
  try {
    window.wechatDesktop?.setTitleBarTheme?.(normalized)
  } catch {}
}

export const applyChatStyle = (style) => {
  if (!process.client || typeof document === 'undefined') return
  const normalized = normalizeChatStyle(style)
  document.documentElement.dataset.chatStyle = normalized
}

export const applyAvatarShape = (shape) => {
  if (!process.client || typeof document === 'undefined') return
  const normalized = normalizeAvatarShape(shape)
  document.documentElement.dataset.avatarShape = normalized
}
