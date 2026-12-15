import { defineStore } from 'pinia'

/**
 * In-memory SWR cache for Private-Domain Marketing War Room (/crm).
 * Eliminates the blank buffering screen when switching between /chat and /crm:
 * mounts render cached data in 0ms and refresh incrementally in the background.
 */
export const useCrmCacheStore = defineStore('crmCache', {
  state: () => ({
    byAccount: {},
  }),
  actions: {
    get(account) {
      const acc = String(account || '').trim()
      if (!acc) return null
      return this.byAccount[acc] || null
    },
    patch(account, partial) {
      const acc = String(account || '').trim()
      if (!acc) return
      const prev = this.byAccount[acc] || {}
      this.byAccount[acc] = {
        ...prev,
        ...partial,
        updatedAt: Date.now(),
      }
    },
    invalidate(account) {
      const acc = String(account || '').trim()
      if (!acc) return
      delete this.byAccount[acc]
    },
  },
})
