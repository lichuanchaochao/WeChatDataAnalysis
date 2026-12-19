export const IMAGE_ATTACHMENT_EXTS = new Set([
  '.jpg',
  '.jpeg',
  '.png',
  '.gif',
  '.webp',
  '.bmp',
])

export const VIDEO_ATTACHMENT_EXTS = new Set([
  '.mp4',
  '.mov',
  '.avi',
  '.mkv',
  '.wmv',
  '.m4v',
])

export function cleanAttachmentPath(raw) {
  let s = String(raw ?? '').trim()
  while (s.length >= 2 && s[0] === s[s.length - 1] && (s[0] === '"' || s[0] === "'")) {
    s = s.slice(1, -1).trim()
  }
  return s
}

export function parseAttachmentPaths(value) {
  const source = Array.isArray(value) ? value : String(value ?? '').split(/\r?\n/)
  const seen = new Set()
  const out = []
  for (const raw of source) {
    const cleaned = cleanAttachmentPath(raw)
    if (!cleaned || seen.has(cleaned)) continue
    seen.add(cleaned)
    out.push(cleaned)
  }
  return out
}

export function attachmentFileName(path) {
  const clean = cleanAttachmentPath(path)
  if (!clean) return ''
  const parts = clean.split(/[\\/]+/)
  return parts[parts.length - 1] || clean
}

export function attachmentExtension(path) {
  const name = attachmentFileName(path)
  const idx = name.lastIndexOf('.')
  if (idx <= 0) return ''
  return name.slice(idx).toLowerCase()
}

export function inferAttachmentMessageType(files, text = '') {
  const list = parseAttachmentPaths(files)
  if (!list.length) return 'text'
  if (String(text ?? '').trim()) return 'multi'
  const exts = list.map((f) => attachmentExtension(f))
  if (exts.length && exts.every((ext) => IMAGE_ATTACHMENT_EXTS.has(ext))) return 'image'
  if (exts.length && exts.every((ext) => VIDEO_ATTACHMENT_EXTS.has(ext))) return 'video'
  return 'file'
}

export function attachmentKindIcon(path) {
  const ext = attachmentExtension(path)
  if (IMAGE_ATTACHMENT_EXTS.has(ext)) return '🖼️'
  if (VIDEO_ATTACHMENT_EXTS.has(ext)) return '🎬'
  return '📎'
}
