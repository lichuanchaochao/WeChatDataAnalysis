import { ref } from 'vue'

const STORAGE_KEY = 'wda_voice_auto_transcribe_v1'

const readSaved = () => {
  if (!process.client || typeof window === 'undefined') return false
  try {
    return window.localStorage.getItem(STORAGE_KEY) === '1'
  } catch {
    return false
  }
}

const autoTranscribeOnView = ref(readSaved())

export const useVoiceAutoTranscribe = () => {
  const setAutoTranscribeOnView = (enabled) => {
    const next = !!enabled
    autoTranscribeOnView.value = next
    if (process.client && typeof window !== 'undefined') {
      try {
        window.localStorage.setItem(STORAGE_KEY, next ? '1' : '0')
      } catch {}
    }
  }

  const toggleAutoTranscribeOnView = () => {
    setAutoTranscribeOnView(!autoTranscribeOnView.value)
  }

  return {
    autoTranscribeOnView,
    setAutoTranscribeOnView,
    toggleAutoTranscribeOnView,
  }
}
