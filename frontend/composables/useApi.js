import { reportServerError } from '~/lib/server-error-logging'
import { aiDiagnostics, aiTrace } from '~/utils/aiDiagnostics'
import {
  getLatestResourceTiming,
  isChatPerfLoggingEnabled,
  logPerfChannel,
  nowPerfMs,
  resolveResourceTimingUrl
} from '~/lib/chat/perf-logger'
import { useChatAccountsStore } from '~/stores/chatAccounts'

const chatContactsListCache = new Map()
const CHAT_CONTACTS_LIST_CACHE_TTL_MS = 3000

const isAbortRequestError = (error) => {
  return !!(
    error?.name === 'AbortError'
    || error?.cause?.name === 'AbortError'
    || error?.message === 'This operation was aborted'
  )
}

// API请求组合式函数
export const useApi = () => {
  const baseURL = useApiBase()
  const chatAccounts = useChatAccountsStore()

  const responseDetailMessage = (response, fallback = '') => {
    const detail = response?._data?.detail
    if (typeof detail === 'string') return detail.trim() || fallback
    if (detail && typeof detail === 'object') {
      return String(detail.message || detail.detail || detail.code || '').trim() || fallback
    }
    return fallback
  }

  const responseError = (response, message) => {
    const error = new Error(message)
    const detail = response?._data?.detail
    error.status = Number(response?.status || 0)
    error.statusCode = error.status
    error.data = response?._data
    error.detail = detail
    if (detail && typeof detail === 'object' && detail.code) {
      error.code = String(detail.code).trim()
    }
    return error
  }
  
  // 基础请求函数
  const request = async (url, options = {}) => {
    const fetchOptions = { ...options }
    const aiScoped = !!fetchOptions.aiDiagnostic || /(?:retrieval_mode|retrievalMode)=hybrid/.test(url)
    delete fetchOptions.aiDiagnostic
    const aiTraceId = aiScoped ? aiTrace() : ''
    if (aiScoped) {
      const headers = new Headers(fetchOptions.headers || undefined)
      headers.set('X-WCDA-AI-Trace', aiTraceId)
      fetchOptions.headers = headers
    }
    const perfTraceId = String(fetchOptions.perfTraceId || '').trim()
    delete fetchOptions.perfTraceId
    const perfEnabled = !aiScoped && !!perfTraceId && isChatPerfLoggingEnabled()
    const resourceUrl = perfEnabled ? resolveResourceTimingUrl(baseURL, url) : ''
    const sentEpochMs = perfEnabled ? Date.now() : 0
    const requestStartedAt = perfEnabled ? nowPerfMs() : 0
    let requestError = ''

    if (perfEnabled) {
      try { performance.setResourceTimingBufferSize?.(5000) } catch {}
      const headers = new Headers(fetchOptions.headers || undefined)
      headers.set('X-WCDA-Perf-Trace', perfTraceId)
      headers.set('X-WCDA-Perf-Sent-Ms', String(sentEpochMs))
      fetchOptions.headers = headers
      logPerfChannel('chat-api', 'request:dispatch', {
        traceId: perfTraceId,
        requestUrl: resourceUrl,
        sentEpochMs,
        requestStartedAtMs: Number(requestStartedAt.toFixed(1))
      })
    }

    try {
      const response = await $fetch(url, {
        baseURL,
        ...fetchOptions,
        async onResponseError({ response }) {
          if (aiScoped) {
            const error = new Error('AI 资料请求失败')
            error.status = error.statusCode = response.status
            error.diagnostic_id = response.headers?.get?.('X-WCDA-AI-Diagnostic')
            throw error
          }
          if (response.status >= 400 && response.status < 500) {
            const fallback = response.status === 400
              ? '请求参数错误'
              : `请求失败 (${response.status})`
            throw responseError(response, responseDetailMessage(response, fallback))
          } else if (response.status >= 500) {
            const backendDetail = responseDetailMessage(response)
            const message = backendDetail || '服务器错误，请稍后重试'
            await reportServerError({
              status: response.status,
              method: options?.method || 'GET',
              requestUrl: url,
              message,
              backendDetail,
              source: 'useApi',
              apiBase: baseURL,
            })
            throw responseError(response, message)
          }
        }
      })
      chatAccounts.applySourceResponse(response)
      return response
    } catch (error) {
      if (aiScoped) {
        aiDiagnostics(baseURL).record('request.failed', { origin: 'frontend', trace_id: aiTraceId, diagnostic_id: error?.diagnostic_id,
          http_status: error?.status || error?.statusCode, component: 'source', method: options.method || 'GET' })
        const safe = new Error('AI 资料请求失败')
        safe.status = safe.statusCode = error?.status || error?.statusCode
        safe.trace_id = aiTraceId; safe.diagnostic_id = error?.diagnostic_id
        throw safe
      }
      requestError = String(error?.message || error?.name || 'request failed')
      if (!isAbortRequestError(error)) {
        console.error('API请求错误:', error)
      }
      throw error
    } finally {
      if (perfEnabled) {
        const timing = getLatestResourceTiming(resourceUrl, { startedAfter: requestStartedAt })
        logPerfChannel('chat-api', requestError ? 'request:error' : 'request:complete', {
          traceId: perfTraceId,
          requestUrl: resourceUrl,
          sentEpochMs,
          elapsedMs: Number((nowPerfMs() - requestStartedAt).toFixed(1)),
          resourceTimingFound: Object.keys(timing).length > 0,
          ...timing,
          ...(requestError ? { error: requestError } : {})
        })
      }
    }
  }
  
  // 微信检测API
  const detectWechat = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.data_root_path) {
      query.set('data_root_path', params.data_root_path)
    }
    const url = '/wechat-detection' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }
  
  // 检测当前登录账号API
  const detectCurrentAccount = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.data_root_path) {
      query.set('data_root_path', params.data_root_path)
    }
    const url = '/current-account' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }
  
  // 数据库解密API
  const decryptDatabase = async (data) => {
    return await request('/decrypt', {
      method: 'POST',
      body: data
    })
  }

  // 导入预览API
  const importDecryptedPreview = async (data) => {
    return await request('/import_decrypted/preview', {
      method: 'POST',
      body: data
    })
  }

  // 导入已解密目录API
  const importDecrypted = async (data) => {
    return await request('/import_decrypted', {
      method: 'POST',
      body: data
    })
  }
  
  // 健康检查API
  const healthCheck = async () => {
    return await request('/health')
  }

  const getPlatformCapabilities = async () => {
    return await request('/system/platform')
  }

  const listChatAccounts = async () => {
    return await request('/chat/accounts')
  }

  const getChatAccountInfo = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    const url = '/chat/account_info' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  const deleteChatAccount = async (params = {}) => {
    const account = String(params?.account || '').trim()
    if (!account) throw new Error('Missing account')
    const query = new URLSearchParams()
    query.set('account', account)
    const url = '/chat/account' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url, { method: 'DELETE' })
  }

  const listChatSessions = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.limit != null) query.set('limit', String(params.limit))
    if (params && params.include_hidden != null) query.set('include_hidden', String(!!params.include_hidden))
    if (params && params.include_official != null) query.set('include_official', String(!!params.include_official))
    if (params && params.source) query.set('source', params.source)
    const url = '/chat/sessions' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url, params?.signal ? { signal: params.signal } : {})
  }

  const listChatMessages = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.username) query.set('username', params.username)
    if (params && params.limit != null) query.set('limit', String(params.limit))
    if (params && params.offset != null) query.set('offset', String(params.offset))
    if (params && params.order) query.set('order', params.order)
    if (params && params.render_types) query.set('render_types', params.render_types)
    if (params && params.filter_mode) query.set('filter_mode', params.filter_mode)
    if (params && params.scan_offset != null) query.set('scan_offset', String(params.scan_offset))
    if (params && params.scan_limit != null) query.set('scan_limit', String(params.scan_limit))
    if (params && params.source) query.set('source', params.source)
    const url = '/chat/messages' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url, {
      ...(params?.signal ? { signal: params.signal } : {}),
      ...(params?.perfTraceId ? { perfTraceId: params.perfTraceId } : {})
    })
  }

  const getChatMessageRaw = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.username) query.set('username', params.username)
    if (params && params.message_id) query.set('message_id', params.message_id)
    const url = '/chat/messages/raw' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  const getChatRealtimeStatus = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    const url = '/chat/realtime/status' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  const syncChatRealtimeMessages = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.username) query.set('username', params.username)
    if (params && params.max_scan != null) query.set('max_scan', String(params.max_scan))
    if (params && params.backfill_limit != null) query.set('backfill_limit', String(params.backfill_limit))
    const url = '/chat/realtime/sync' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url, { method: 'POST' })
  }

  const syncChatRealtimeAll = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.max_scan != null) query.set('max_scan', String(params.max_scan))
    if (params && params.priority_username) query.set('priority_username', params.priority_username)
    if (params && params.priority_max_scan != null) query.set('priority_max_scan', String(params.priority_max_scan))
    if (params && params.include_hidden != null) query.set('include_hidden', String(!!params.include_hidden))
    if (params && params.include_official != null) query.set('include_official', String(!!params.include_official))
    if (params && params.only_official != null) query.set('only_official', String(!!params.only_official))
    if (params && params.backfill_limit != null) query.set('backfill_limit', String(params.backfill_limit))
    const url = '/chat/realtime/sync_all' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url, { method: 'POST' })
  }

  const searchChatConversations = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.q) query.set('q', params.q)
    if (params && params.sender) query.set('sender', params.sender)
    if (params && params.session_type) query.set('session_type', params.session_type)
    if (params && params.limit != null) query.set('limit', String(params.limit))
    if (params && params.offset != null) query.set('offset', String(params.offset))
    if (params && params.start_time != null) query.set('start_time', String(params.start_time))
    if (params && params.end_time != null) query.set('end_time', String(params.end_time))
    if (params && params.render_types) query.set('render_types', params.render_types)
    if (params && params.include_hidden != null) query.set('include_hidden', String(!!params.include_hidden))
    if (params && params.include_official != null) query.set('include_official', String(!!params.include_official))
    if (params && params.source) query.set('source', params.source)
    return await request(`/chat/search/conversations?${query.toString()}`)
  }

  const searchChatMessages = async (params = {}) => {
    const query = new URLSearchParams()
    if (params.retrieval_mode) query.set('retrieval_mode', params.retrieval_mode)
    if (params.search_ticket) query.set('search_ticket', params.search_ticket)
    if (params && params.account) query.set('account', params.account)
    if (params && params.q) query.set('q', params.q)
    if (params && params.username) query.set('username', params.username)
    if (params && params.sender) query.set('sender', params.sender)
    if (params && params.session_type) query.set('session_type', params.session_type)
    if (params && params.limit != null) query.set('limit', String(params.limit))
    if (params && params.offset != null) query.set('offset', String(params.offset))
    if (params && params.start_time != null) query.set('start_time', String(params.start_time))
    if (params && params.end_time != null) query.set('end_time', String(params.end_time))
    if (params && params.render_types) query.set('render_types', params.render_types)
    if (params && params.include_hidden != null) query.set('include_hidden', String(!!params.include_hidden))
    if (params && params.include_official != null) query.set('include_official', String(!!params.include_official))
    if (params && params.session_limit != null) query.set('session_limit', String(params.session_limit))
    if (params && params.per_chat_scan != null) query.set('per_chat_scan', String(params.per_chat_scan))
    if (params && params.scan_limit != null) query.set('scan_limit', String(params.scan_limit))
    if (params && params.source) query.set('source', params.source)
    const url = '/chat/search' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  const listChatSearchSenders = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.username) query.set('username', params.username)
    if (params && params.session_type) query.set('session_type', params.session_type)
    if (params && params.limit != null) query.set('limit', String(params.limit))
    if (params && params.q) query.set('q', params.q)
    if (params && params.message_q) query.set('message_q', params.message_q)
    if (params && params.start_time != null) query.set('start_time', String(params.start_time))
    if (params && params.end_time != null) query.set('end_time', String(params.end_time))
    if (params && params.render_types) query.set('render_types', params.render_types)
    if (params && params.include_hidden != null) query.set('include_hidden', String(!!params.include_hidden))
    if (params && params.include_official != null) query.set('include_official', String(!!params.include_official))
    if (params && params.source) query.set('source', params.source)
    const url = '/chat/search-index/senders' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  const getChatSearchIndexStatus = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.source) query.set('source', params.source)
    const url = '/chat/search-index/status' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  const buildChatSearchIndex = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.rebuild != null) query.set('rebuild', String(!!params.rebuild))
    if (params && params.source) query.set('source', params.source)
    const url = '/chat/search-index/build' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url, { method: 'POST' })
  }


  const getChatMessagesAround = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.username) query.set('username', params.username)
    if (params && params.anchor_id) query.set('anchor_id', params.anchor_id)
    if (params && params.before != null) query.set('before', String(params.before))
    if (params && params.after != null) query.set('after', String(params.after))
    if (params && params.source) query.set('source', params.source)
    const url = '/chat/messages/around' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url, { aiDiagnostic: !!params.ai_diagnostic })
  }

  // 聊天记录日历热力图：某月每日消息数
  const getChatMessageDailyCounts = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.username) query.set('username', params.username)
    if (params && params.year != null) query.set('year', String(params.year))
    if (params && params.month != null) query.set('month', String(params.month))
    if (params && params.source) query.set('source', params.source)
    const url = '/chat/messages/daily_counts' + (query.toString() ? `?${query.toString()}` : '')
    // 外部 signal 存在时也必须生效；部分 fetch 包装器会跳过自身的 timeout。
    const controller = new AbortController()
    const abort = () => controller.abort(params.signal?.reason)
    let rejectAbort
    const aborted = new Promise((_, reject) => { rejectAbort = reject })
    const onAbort = () => rejectAbort(controller.signal.reason || new DOMException('请求已取消', 'AbortError'))
    controller.signal.addEventListener('abort', onAbort, { once: true })
    params.signal?.addEventListener('abort', abort, { once: true })
    if (params.signal?.aborted) abort()
    const timer = setTimeout(() => {
      controller.abort(new DOMException('加载日历超时，请重试', 'TimeoutError'))
    }, 20_000)
    try {
      if (controller.signal.aborted) return await aborted
      return await Promise.race([
        aborted,
        request(url, { signal: controller.signal, timeout: 20_000, retry: 0 })
      ])
    } catch (error) {
      if (controller.signal.reason?.name === 'TimeoutError') {
        throw new Error('加载日历超时，请重试')
      }
      if (controller.signal.aborted) throw controller.signal.reason || error
      // 保留后端的中文错误，网络错误使用可读的中文提示。
      if (error?.status || error?.statusCode) throw error
      throw new Error('加载日历失败，请检查连接后重试')
    } finally {
      clearTimeout(timer)
      params.signal?.removeEventListener('abort', abort)
      controller.signal.removeEventListener('abort', onAbort)
    }
  }

  // 聊天记录定位锚点：某日第一条 / 会话最早一条
  const getChatMessageAnchor = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.username) query.set('username', params.username)
    if (params && params.kind) query.set('kind', String(params.kind))
    if (params && params.date) query.set('date', String(params.date))
    if (params && params.source) query.set('source', params.source)
    const url = '/chat/messages/anchor' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  // 解析嵌套合并转发聊天记录（通过 server_id）
  const resolveNestedChatHistory = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.server_id != null) query.set('server_id', String(params.server_id))
    const url = '/chat/chat_history/resolve' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  // 解析卡片/小程序等 App 消息（通过 server_id）
  const resolveAppMsg = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.server_id != null) query.set('server_id', String(params.server_id))
    const url = '/chat/appmsg/resolve' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  // 朋友圈时间线
  const listSnsTimeline = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.limit != null) query.set('limit', String(params.limit))
    if (params && params.offset != null) query.set('offset', String(params.offset))
    if (params && params.usernames && Array.isArray(params.usernames) && params.usernames.length > 0) {
      query.set('usernames', params.usernames.join(','))
    } else if (params && params.usernames && typeof params.usernames === 'string') {
      query.set('usernames', params.usernames)
    }
    if (params && params.keyword) query.set('keyword', params.keyword)
    if (params && params.source) query.set('source', params.source)
    const url = '/sns/timeline' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  // 朋友圈联系人列表（按发圈数统计）
  const listSnsUsers = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.keyword) query.set('keyword', String(params.keyword))
    if (params && params.limit != null) query.set('limit', String(params.limit))
    const url = '/sns/users' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  const syncSnsRealtimeLatest = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.max_scan != null) query.set('max_scan', String(params.max_scan))
    if (params && params.force != null) query.set('force', String(params.force))
    if (params && params.scan_offset != null) query.set('scan_offset', String(params.scan_offset))
    if (params && Array.isArray(params.usernames) && params.usernames.length > 0) {
      query.set('usernames', params.usernames.join(','))
    } else if (params && typeof params.usernames === 'string' && params.usernames) {
      query.set('usernames', params.usernames)
    }
    const url = '/sns/realtime/sync_latest' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url, { method: 'POST' })
  }

  const getSnsSnapshotStatus = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    const url = '/sns/snapshot/status' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  const startSnsFullSync = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    const url = '/sns/realtime/full_sync' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url, { method: 'POST' })
  }

  const getSnsFullSyncStatus = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    const url = '/sns/realtime/full_sync/status' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  const cancelSnsFullSync = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.sync_id) query.set('sync_id', String(params.sync_id))
    const url = '/sns/realtime/full_sync' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url, { method: 'DELETE' })
  }

  const openChatMediaFolder = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.username) query.set('username', params.username)
    if (params && params.kind) query.set('kind', params.kind)
    if (params && params.md5) query.set('md5', params.md5)
    if (params && params.file_id) query.set('file_id', params.file_id)
    if (params && params.file_name) query.set('file_name', params.file_name)
    if (params && params.server_id != null) query.set('server_id', String(params.server_id))
    const url = '/chat/media/open_folder' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url, { method: 'POST' })
  }

  const listUnifiedFiles = async (params = {}) => {
    const query = new URLSearchParams()
    if (params?.account) query.set('account', params.account)
    if (params?.source) query.set('source', params.source)
    if (params?.category) query.set('category', params.category)
    if (params?.keyword) query.set('keyword', params.keyword)
    if (params?.source_id) query.set('source_id', params.source_id)
    if (params?.exclude_sources) query.set('exclude_sources', params.exclude_sources)
    if (params?.min_size != null) query.set('min_size', String(params.min_size))
    if (params?.max_size != null) query.set('max_size', String(params.max_size))
    if (params?.start_time != null) query.set('start_time', String(params.start_time))
    if (params?.end_time != null) query.set('end_time', String(params.end_time))
    if (params?.sort_by) query.set('sort_by', params.sort_by)
    if (params?.offset != null) query.set('offset', String(params.offset))
    if (params?.limit != null) query.set('limit', String(params.limit))
    return await request(`/files/list?${query.toString()}`)
  }

  const openUnifiedFileFolder = async (data = {}) => {
    return await request('/files/open_folder', {
      method: 'POST',
      body: data
    })
  }

  const exportCategorizedFiles = async (data = {}) => {
    return await request('/files/export_categorized', {
      method: 'POST',
      body: data
    })
  }

  // ── 人物画像 (/api/ai/persona/*) ──
  const listPersonaSubjects = async (account) => {
    const query = new URLSearchParams()
    if (account) query.set('account', account)
    return await request(`/ai/persona/subjects?${query.toString()}`)
  }
  const createPersonaSubject = async (body) => await request('/ai/persona/subjects', { method: 'POST', body })
  const getPersonaSubject = async (id) => await request(`/ai/persona/subjects/${encodeURIComponent(id)}`)
  const updatePersonaSubject = async (id, body) => await request(`/ai/persona/subjects/${encodeURIComponent(id)}`, { method: 'PATCH', body })
  const deletePersonaSubject = async (id) => await request(`/ai/persona/subjects/${encodeURIComponent(id)}`, { method: 'DELETE' })
  const analyzePersonaSubject = async (id, body = {}) => await request(`/ai/persona/subjects/${encodeURIComponent(id)}/analyze`, { method: 'POST', body })
  const deletePersonaFact = async (factId) => await request(`/ai/persona/facts/${encodeURIComponent(factId)}`, { method: 'DELETE' })

  // ── 本地知识库 (/api/knowledge/*) ──
  const listKnowledgeBases = async (account) => {
    const query = new URLSearchParams()
    if (account) query.set('account', account)
    return await request(`/knowledge/bases?${query.toString()}`)
  }
  const createKnowledgeBase = async (body) => await request('/knowledge/bases', { method: 'POST', body })
  const updateKnowledgeBase = async (id, body) => await request(`/knowledge/bases/${encodeURIComponent(id)}`, { method: 'PATCH', body })
  const deleteKnowledgeBase = async (id) => await request(`/knowledge/bases/${encodeURIComponent(id)}`, { method: 'DELETE' })
  const syncKnowledgeBase = async (id, body = {}) => await request(`/knowledge/bases/${encodeURIComponent(id)}/sync`, { method: 'POST', body })
  const listKnowledgeChunks = async (id, params = {}) => {
    const query = new URLSearchParams()
    if (params.limit != null) query.set('limit', String(params.limit))
    if (params.offset != null) query.set('offset', String(params.offset))
    return await request(`/knowledge/bases/${encodeURIComponent(id)}/chunks?${query.toString()}`)
  }
  const addKnowledgeNote = async (id, body) => await request(`/knowledge/bases/${encodeURIComponent(id)}/notes`, { method: 'POST', body })
  const deleteKnowledgeChunk = async (chunkId) => await request(`/knowledge/chunks/${encodeURIComponent(chunkId)}`, { method: 'DELETE' })
  const searchKnowledgeBase = async (id, q, limit = 12) => {
    const query = new URLSearchParams({ q: String(q || ''), limit: String(limit) })
    return await request(`/knowledge/bases/${encodeURIComponent(id)}/search?${query.toString()}`)
  }
  const listKnowledgeAnswers = async (id) => await request(`/knowledge/bases/${encodeURIComponent(id)}/answers`)
  const askKnowledgeBase = async (id, body) => await request(`/knowledge/bases/${encodeURIComponent(id)}/ask`, { method: 'POST', body })
  const deleteKnowledgeAnswer = async (answerId) => await request(`/knowledge/answers/${encodeURIComponent(answerId)}`, { method: 'DELETE' })

  // ── 会话副驾驶 & 防漏跟进 (/api/copilot/*) ──
  const getCopilotQueue = async (account, maxSessions = 60) => {
    const query = new URLSearchParams()
    if (account) query.set('account', account)
    query.set('max_sessions', String(maxSessions))
    return await request(`/copilot/queue?${query.toString()}`)
  }
  const updateCopilotSessionState = async (username, body) =>
    await request(`/copilot/sessions/${encodeURIComponent(username)}/state`, { method: 'PUT', body })
  const generateCopilotReplyDrafts = async (body) =>
    await request('/copilot/reply-drafts', { method: 'POST', body })
  const listCopilotPromises = async (account, status = '') => {
    const query = new URLSearchParams()
    if (account) query.set('account', account)
    if (status) query.set('status', status)
    return await request(`/copilot/promises?${query.toString()}`)
  }
  const createCopilotPromise = async (body) => await request('/copilot/promises', { method: 'POST', body })
  const updateCopilotPromise = async (id, body) =>
    await request(`/copilot/promises/${encodeURIComponent(id)}`, { method: 'PATCH', body })
  const deleteCopilotPromise = async (id) =>
    await request(`/copilot/promises/${encodeURIComponent(id)}`, { method: 'DELETE' })
  const extractCopilotPromises = async (body) =>
    await request('/copilot/promises/extract', { method: 'POST', body })

  const downloadChatEmoji = async (data = {}) => {
    return await request('/chat/media/emoji/download', {
      method: 'POST',
      body: {
        account: data.account || null,
        md5: data.md5 || '',
        emoji_url: data.emoji_url || '',
        force: !!data.force
      }
    })
  }

  // 保存图片解密密钥
  const saveMediaKeys = async (params = {}) => {
    return await request('/media/keys', {
      method: 'POST',
      body: {
        account: params.account || null,
        xor_key: params.xor_key || '',
        aes_key: params.aes_key || null
      }
    })
  }

  // 获取已保存的密钥（数据库密钥 + 图片密钥）
  const getSavedKeys = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.db_storage_path) query.set('db_storage_path', params.db_storage_path)
    const url = '/keys' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  // 批量解密所有图片
  const decryptAllMedia = async (params = {}) => {
    return await request('/media/decrypt_all', {
      method: 'POST',
      body: {
        account: params.account || null,
        xor_key: params.xor_key || null,
        aes_key: params.aes_key || null
      }
    })
  }

  const getVoiceTranscriptionStatus = async () => {
    return await request('/chat/media/voice/transcription/status')
  }

  const setVoiceTranscriptionSettings = async (data = {}) => {
    const body = {}
    if (data.device != null) body.device = String(data.device || '').trim().toLowerCase()
    if (data.model != null) body.model = String(data.model || '').trim()
    if (data.download_source != null) body.download_source = String(data.download_source || '').trim()
    return await request('/chat/media/voice/transcription/settings', {
      method: 'PUT',
      body
    })
  }

  const setVoiceTranscriptionDevice = async (device) => {
    return await setVoiceTranscriptionSettings({ device })
  }

  const setVoiceTranscriptionModel = async (model) => {
    return await setVoiceTranscriptionSettings({ model })
  }

  const downloadVoiceTranscriptionModel = async (model) => {
    const modelId = encodeURIComponent(String(model || '').trim())
    return await request(`/chat/media/voice/transcription/models/${modelId}/download`, {
      method: 'POST'
    })
  }

  const downloadVoiceTranscriptionModelsBatch = async (models = []) => {
    const list = Array.isArray(models) ? models.map(m => String(m || '').trim()).filter(Boolean) : []
    return await request('/chat/media/voice/transcription/models/download-batch', {
      method: 'POST',
      body: { models: list }
    })
  }

  const getVoiceTranscriptionModelDownload = async (jobId) => {
    const id = encodeURIComponent(String(jobId || '').trim())
    return await request(`/chat/media/voice/transcription/models/downloads/${id}`)
  }

  const deleteVoiceTranscriptionModel = async (model) => {
    const modelId = encodeURIComponent(String(model || '').trim())
    return await request(`/chat/media/voice/transcription/models/${modelId}`, {
      method: 'DELETE'
    })
  }

  const transcribeChatVoice = async (data = {}) => {
    return await request('/chat/media/voice/transcription', {
      method: 'POST',
      body: {
        account: data.account || null,
        // svr_id 是 19 位大整数，超出 JS Number 安全范围，必须以字符串原样传输，
        // 避免精度丢失导致后端查不到语音数据（后端 pydantic 会将精确字符串解析为 int）。
        server_id: String(data.server_id ?? '').trim(),
        force: !!data.force
      }
    })
  }

  const getNativeVoiceTranscript = async (data = {}) => {
    const query = new URLSearchParams()
    if (data.account) query.set('account', String(data.account).trim())
    query.set('server_id', String(data.server_id ?? '').trim())
    if (data.username) query.set('username', String(data.username).trim())
    const localId = String(data.local_id ?? '').trim()
    const requestId = String(data.request_id ?? '').trim()
    if (localId && localId !== '0') query.set('local_id', localId)
    if (requestId) query.set('request_id', requestId)
    return await request(
      `/chat/media/voice/transcription/native?${query.toString()}`,
      data.signal ? { signal: data.signal } : {}
    )
  }

  const triggerNativeVoiceTranscription = async (data = {}) => {
    const body = {
      account: String(data.account ?? '').trim(),
      username: String(data.username ?? '').trim()
    }
    const serverId = String(data.server_id ?? '').trim()
    const localId = String(data.local_id ?? '').trim()
    if (serverId && serverId !== '0') body.server_id = serverId
    if (localId && localId !== '0') body.local_id = localId
    return await request('/chat/media/voice/transcription/native/trigger', {
      method: 'POST',
      body
    })
  }

  const getNativeVoiceTranscriptionStatus = async (data = {}) => {
    const query = new URLSearchParams()
    if (data.account) query.set('account', String(data.account).trim())
    return await request(
      `/chat/media/voice/transcription/native/status${query.toString() ? `?${query.toString()}` : ''}`
    )
  }

  const lookupNativeVoiceTranscriptionCache = async (data = {}) => {
    const items = Array.isArray(data.items)
      ? data.items.map((item) => ({
          server_id: String(item?.server_id ?? '').trim(),
          local_id: String(item?.local_id ?? '').trim()
        })).filter((item) => item.server_id && item.local_id)
      : []
    return await request('/chat/media/voice/transcription/native/cache_lookup', {
      method: 'POST',
      body: {
        account: String(data.account ?? '').trim(),
        username: String(data.username ?? '').trim(),
        items
      }
    })
  }

  // 批量读取语音转写缓存（仅恢复展示，不触发识别；serverIdStr 精确字符串数组）
  const lookupChatVoiceTranscriptionCache = async (data = {}) => {
    return await request('/chat/media/voice/transcription/cache_lookup', {
      method: 'POST',
      body: {
        account: data.account || null,
        server_ids: Array.isArray(data.server_ids)
          ? data.server_ids.map((v) => String(v ?? '').trim()).filter(Boolean)
          : []
      }
    })
  }

  const deleteAllVoiceTranscriptionCache = async () => {
    return await request('/chat/media/voice/transcription/cache/all', {
      method: 'DELETE'
    })
  }

  const startVoiceTranscriptionBatch = async (data = {}) => {
    const requestedConcurrency = data.concurrency
    const concurrency = requestedConcurrency === null || requestedConcurrency === undefined || requestedConcurrency === ''
      ? 0
      : requestedConcurrency
    if (typeof concurrency !== 'number' || !Number.isInteger(concurrency) || concurrency < 0) {
      throw new RangeError('并发线程数必须是非负整数（0 表示自动）')
    }
    const engine = String(data.engine || 'local').trim().toLowerCase()
    if (!['local', 'wechat-native'].includes(engine)) {
      throw new RangeError('不支持的批量转写方式')
    }
    const body = {
      account: data.account || null,
      force: !!data.force,
      concurrency
    }
    if (engine !== 'local') body.engine = engine
    if (Array.isArray(data.serverIds) && data.serverIds.length > 0) {
      body.server_ids = data.serverIds.map((id) => String(id).trim()).filter(Boolean)
    }
    return await request('/chat/media/voice/transcription/batch', {
      method: 'POST',
      body
    })
  }

  const getLatestVoiceTranscriptionBatch = async (account = '') => {
    const query = new URLSearchParams()
    if (account) query.set('account', String(account))
    return await request(`/chat/media/voice/transcription/batch${query.toString() ? `?${query.toString()}` : ''}`)
  }

  const getVoiceTranscriptionBatch = async (jobId) => {
    return await request(`/chat/media/voice/transcription/batch/${encodeURIComponent(String(jobId || '').trim())}`)
  }

  const getVoiceTranscriptionBatchFailures = async (jobId, params = {}) => {
    const query = new URLSearchParams()
    if (params.category && params.category !== 'all') query.set('category', String(params.category))
    if (params.page) query.set('page', String(params.page))
    if (params.pageSize) query.set('page_size', String(params.pageSize))
    const qs = query.toString()
    return await request(
      `/chat/media/voice/transcription/batch/${encodeURIComponent(String(jobId || '').trim())}/failures${qs ? `?${qs}` : ''}`
    )
  }

  const getVoiceTranscriptionBatchFailuresCsvUrl = (jobId, category = 'all') => {
    const query = new URLSearchParams({ format: 'csv' })
    if (category && category !== 'all') query.set('category', String(category))
    return `${baseURL}/chat/media/voice/transcription/batch/${encodeURIComponent(String(jobId || '').trim())}/failures?${query.toString()}`
  }

  const cancelVoiceTranscriptionBatch = async (jobId) => {
    return await request(`/chat/media/voice/transcription/batch/${encodeURIComponent(String(jobId || '').trim())}`, {
      method: 'DELETE'
    })
  }

  const listChatCollections = async (account = '') => {
    const query = new URLSearchParams()
    if (account) query.set('account', String(account))
    return await request(`/chat/collections${query.toString() ? `?${query.toString()}` : ''}`)
  }

  const createChatCollection = async (data = {}) => {
    return await request('/chat/collections', {
      method: 'POST',
      body: { account: data.account || null, name: String(data.name || '').trim() }
    })
  }

  const deleteChatCollection = async (collectionId, account = '') => {
    const query = new URLSearchParams()
    if (account) query.set('account', String(account))
    return await request(
      `/chat/collections/${encodeURIComponent(String(collectionId || ''))}${query.toString() ? `?${query.toString()}` : ''}`,
      { method: 'DELETE' }
    )
  }

  const addChatCollectionMember = async (collectionId, data = {}) => {
    return await request(`/chat/collections/${encodeURIComponent(String(collectionId || ''))}/members`, {
      method: 'POST',
      body: {
        account: data.account || null,
        username: String(data.username || '').trim(),
        display_name: String(data.displayName || '').trim()
      }
    })
  }

  const removeChatCollectionMember = async (collectionId, username, account = '') => {
    const query = new URLSearchParams()
    if (account) query.set('account', String(account))
    return await request(
      `/chat/collections/${encodeURIComponent(String(collectionId || ''))}/members/${encodeURIComponent(String(username || ''))}${query.toString() ? `?${query.toString()}` : ''}`,
      { method: 'DELETE' }
    )
  }

  // 聊天记录导出（ZIP 全量或增量目录）
  const createChatExport = async (data = {}) => {
    return await request('/chat/exports', {
      method: 'POST',
      body: {
        account: data.account || null,
        source: data.source || 'auto',
        scope: data.scope || 'selected',
        usernames: Array.isArray(data.usernames) ? data.usernames : [],
        format: data.format || 'json',
        start_time: data.start_time != null ? Number(data.start_time) : null,
        end_time: data.end_time != null ? Number(data.end_time) : null,
        include_hidden: !!data.include_hidden,
        include_official: !!data.include_official,
        message_types: Array.isArray(data.message_types) ? data.message_types : [],
        include_media: data.include_media == null ? true : !!data.include_media,
        media_kinds: Array.isArray(data.media_kinds) ? data.media_kinds : ['image', 'emoji', 'video', 'video_thumb', 'voice', 'file'],
        output_dir: data.output_dir == null ? null : String(data.output_dir || '').trim(),
        allow_process_key_extract: !!data.allow_process_key_extract,
        download_remote_media: !!data.download_remote_media,
        html_page_size: data.html_page_size != null ? Number(data.html_page_size) : 1000,
        privacy_mode: !!data.privacy_mode,
        file_name: data.file_name || null,
        transcribe_voice: !!data.transcribe_voice,
        output_mode: data.output_mode === 'folder' ? 'folder' : 'zip',
        folder_name: data.folder_name || null,
        baseline: data.baseline && typeof data.baseline === 'object' ? data.baseline : null,
        missing_files: Array.isArray(data.missing_files) ? data.missing_files : [],
        reset_baseline: !!data.reset_baseline,
        repair_usernames: Array.isArray(data.repair_usernames) ? data.repair_usernames : [],
        recheck_media: !!data.recheck_media
      }
    })
  }

  const getChatExport = async (exportId) => {
    if (!exportId) throw new Error('Missing exportId')
    return await request(`/chat/exports/${encodeURIComponent(String(exportId))}`)
  }

  const listChatExports = async () => {
    return await request('/chat/exports')
  }

  const getChatExportTargets = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.include_hidden != null) query.set('include_hidden', String(!!params.include_hidden))
    if (params && params.include_official != null) query.set('include_official', String(!!params.include_official))
    if (params && params.source) query.set('source', params.source)
    const url = '/chat/exports/targets' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  const cancelChatExport = async (exportId) => {
    if (!exportId) throw new Error('Missing exportId')
    return await request(`/chat/exports/${encodeURIComponent(String(exportId))}`, { method: 'DELETE' })
  }

  // 朋友圈导出（离线 ZIP，支持 HTML / JSON / TXT）
  const createSnsExport = async (data = {}) => {
    return await request('/sns/exports', {
      method: 'POST',
      body: {
        account: data.account || null,
        scope: data.scope || 'selected',
        usernames: Array.isArray(data.usernames) ? data.usernames : [],
        format: data.format || 'html',
        use_cache: data.use_cache == null ? true : !!data.use_cache,
        output_dir: data.output_dir == null ? null : String(data.output_dir || '').trim(),
        file_name: data.file_name || null,
        output_mode: data.output_mode === 'folder' ? 'folder' : 'zip',
        folder_name: data.folder_name || null,
        baseline: data.baseline && typeof data.baseline === 'object' ? data.baseline : null,
        missing_files: Array.isArray(data.missing_files) ? data.missing_files : [],
        reset_baseline: !!data.reset_baseline
      }
    })
  }

  const getSnsExport = async (exportId) => {
    if (!exportId) throw new Error('Missing exportId')
    return await request(`/sns/exports/${encodeURIComponent(String(exportId))}`)
  }

  const cancelSnsExport = async (exportId) => {
    if (!exportId) throw new Error('Missing exportId')
    return await request(`/sns/exports/${encodeURIComponent(String(exportId))}`, { method: 'DELETE' })
  }

  // 防撤回 (Anti-Revoke)
  const getAntiRevokeSessions = async (account, refresh = false) => {
    if (!account) throw new Error('Missing account')
    const q = new URLSearchParams({ account: String(account) })
    if (refresh) q.set('refresh', 'true')
    return await request(`/anti_revoke/sessions?${q.toString()}`)
  }

  const installAntiRevokeTriggers = async (account, sessionIds = []) => {
    if (!account) throw new Error('Missing account')
    return await request('/anti_revoke/install', {
      method: 'POST',
      body: JSON.stringify({ account, session_ids: sessionIds })
    })
  }

  const uninstallAntiRevokeTriggers = async (account, sessionIds = []) => {
    if (!account) throw new Error('Missing account')
    return await request('/anti_revoke/uninstall', {
      method: 'POST',
      body: JSON.stringify({ account, session_ids: sessionIds })
    })
  }

  const getAntiRevokeConfig = async (account) => {
    if (!account) throw new Error('Missing account')
    return await request(`/anti_revoke/config?account=${encodeURIComponent(String(account))}`)
  }

  const setAntiRevokeConfig = async (account, autoApply = false) => {
    if (!account) throw new Error('Missing account')
    return await request('/anti_revoke/config', {
      method: 'POST',
      body: JSON.stringify({ account, auto_apply: !!autoApply })
    })
  }

  const getAntiRevokeMessages = async (params = {}) => {
    const account = String(params?.account || '').trim()
    if (!account) throw new Error('Missing account')
    const query = new URLSearchParams()
    query.set('account', account)
    if (params.username) query.set('username', String(params.username))
    if (params.session_type) query.set('session_type', String(params.session_type))
    if (params.mode) query.set('mode', String(params.mode))
    if (params.sender) query.set('sender', String(params.sender))
    if (params.q) query.set('q', String(params.q))
    if (params.limit != null) query.set('limit', String(params.limit))
    if (params.offset != null) query.set('offset', String(params.offset))
    if (params.refresh) query.set('refresh', 'true')
    if (params.include_all_sessions) query.set('include_all_sessions', 'true')
    return await request(`/anti_revoke/messages?${query.toString()}`)
  }

  const getAntiRevokeSessionCount = async (account, username) => {
    if (!account || !username) return { success: true, interceptedCount: 0, totalCount: 0 }
    const query = new URLSearchParams({
      account: String(account),
      username: String(username)
    })
    return await request(`/anti_revoke/session_count?${query.toString()}`)
  }

  const getAntiRevokeUnreadBadge = async (account, sinceTs = 0, warmup = true) => {
    if (!account) return { success: true, unreadCount: 0, latestRevokeTime: 0, interceptedTotal: 0, warmed: false }
    const query = new URLSearchParams({
      account: String(account),
      since_ts: String(Math.max(0, Number(sinceTs || 0))),
      warmup: warmup ? 'true' : 'false'
    })
    return await request(`/anti_revoke/unread_badge?${query.toString()}`)
  }

  const getGroupSystemEvents = async (account, username, category = 'all', limit = 100) => {
    if (!account || !username) return { success: true, total: 0, counts: {}, items: [] }
    const query = new URLSearchParams({
      account: String(account),
      username: String(username),
      category: String(category || 'all'),
      limit: String(limit || 100)
    })
    return await request(`/anti_revoke/group_events?${query.toString()}`)
  }

  // 联系人
  const listChatContacts = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.source) query.set('source', params.source)
    if (params && params.keyword) query.set('keyword', params.keyword)
    if (params && params.include_friends != null) query.set('include_friends', String(!!params.include_friends))
    if (params && params.include_groups != null) query.set('include_groups', String(!!params.include_groups))
    if (params && params.include_enterprise_friends != null) query.set('include_enterprise_friends', String(!!params.include_enterprise_friends))
    if (params && params.include_enterprise_groups != null) query.set('include_enterprise_groups', String(!!params.include_enterprise_groups))
    if (params && params.include_officials != null) query.set('include_officials', String(!!params.include_officials))
    if (params && params.include_official_subscriptions != null) query.set('include_official_subscriptions', String(!!params.include_official_subscriptions))
    if (params && params.include_official_services != null) query.set('include_official_services', String(!!params.include_official_services))
    if (params && params.include_former_friends != null) query.set('include_former_friends', String(!!params.include_former_friends))
    if (params && params.include_blocked != null) query.set('include_blocked', String(!!params.include_blocked))
    const url = '/chat/contacts' + (query.toString() ? `?${query.toString()}` : '')
    const cacheKey = `${baseURL}::${url}`
    const now = Date.now()
    const cached = chatContactsListCache.get(cacheKey)
    if (!params?.refresh && cached && now - cached.updatedAt < CHAT_CONTACTS_LIST_CACHE_TTL_MS) {
      if (cached.promise) return await cached.promise
      return cached.data
    }
    const promise = request(url)
    chatContactsListCache.set(cacheKey, { updatedAt: now, promise })
    let data
    try {
      data = await promise
    } catch (error) {
      chatContactsListCache.delete(cacheKey)
      throw error
    }
    chatContactsListCache.set(cacheKey, { updatedAt: Date.now(), data })
    if (chatContactsListCache.size > 24) {
      const firstKey = chatContactsListCache.keys().next().value
      if (firstKey) chatContactsListCache.delete(firstKey)
    }
    return data
  }

  const getChatContactProfile = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.source) query.set('source', params.source)
    if (params && params.username) query.set('username', params.username)
    const url = '/chat/contacts/profile' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url, params?.signal ? { signal: params.signal } : {})
  }

  const getChatGroupMembers = async (params) => {
    const query = new URLSearchParams({
      account: params.account,
      username: params.username,
      limit: String(params.limit ?? 40),
      offset: String(params.offset ?? 0),
      source: 'auto'
    })
    if (params.includeRemoved != null) query.set('include_removed', String(!!params.includeRemoved))
    if (params.includeIgnored != null) query.set('include_ignored', String(!!params.includeIgnored))
    if (params.forceRescan) query.set('force_rescan', 'true')
    return await request(`/chat/contacts/group_members?${query}`, { signal: params.signal })
  }

  const rescanChatGroupMembers = async (payload = {}) => {
    return await request('/chat/contacts/group_members/rescan', {
      method: 'POST',
      body: {
        account: payload.account || null,
        username: payload.username || '',
        include_ignored: !!payload.includeIgnored,
        source: payload.source || 'auto'
      }
    })
  }

  const setGroupRemovedMemberState = async (payload = {}) => {
    return await request('/chat/contacts/group_members/removed_state', {
      method: 'POST',
      body: {
        account: payload.account || null,
        username: payload.username || '',
        member_username: payload.memberUsername || '',
        ignored: payload.ignored == null ? true : !!payload.ignored
      }
    })
  }

  const exportChatContacts = async (payload = {}) => {
    return await request('/chat/contacts/export', {
      method: 'POST',
      body: {
        account: payload.account || null,
        source: payload.source || 'auto',
        output_dir: payload.output_dir || '',
        format: payload.format || 'json',
        include_avatar_link: payload.include_avatar_link == null ? true : !!payload.include_avatar_link,
        keyword: payload.keyword || null,
        contact_types: {
          friends: payload?.contact_types?.friends == null ? true : !!payload.contact_types.friends,
          groups: payload?.contact_types?.groups == null ? true : !!payload.contact_types.groups,
          enterprise_friends: payload?.contact_types?.enterprise_friends == null ? null : !!payload.contact_types.enterprise_friends,
          enterprise_groups: payload?.contact_types?.enterprise_groups == null ? null : !!payload.contact_types.enterprise_groups,
          officials: payload?.contact_types?.officials == null ? true : !!payload.contact_types.officials,
          official_subscriptions: payload?.contact_types?.official_subscriptions == null ? null : !!payload.contact_types.official_subscriptions,
          official_services: payload?.contact_types?.official_services == null ? null : !!payload.contact_types.official_services,
          former_friends: payload?.contact_types?.former_friends == null ? false : !!payload.contact_types.former_friends,
          blocked: payload?.contact_types?.blocked == null ? false : !!payload.contact_types.blocked,
        }
      }
    })
  }

  // Account archive export (databases + resource files)
  const createAccountArchiveExport = async (payload = {}) => {
    return await request('/account/archive_export', {
      method: 'POST',
      body: {
        account: payload.account || null,
        output_dir: payload.output_dir == null ? null : String(payload.output_dir || '').trim(),
        include_databases: payload.include_databases == null ? true : !!payload.include_databases,
        include_resources: payload.include_resources == null ? true : !!payload.include_resources,
        file_name: payload.file_name || null
      }
    })
  }

  const getAccountArchiveExport = async (exportId) => {
    if (!exportId) throw new Error('Missing exportId')
    return await request(`/account/archive_export/${encodeURIComponent(String(exportId))}`)
  }

  const cancelAccountArchiveExport = async (exportId) => {
    if (!exportId) throw new Error('Missing exportId')
    return await request(`/account/archive_export/${encodeURIComponent(String(exportId))}`, { method: 'DELETE' })
  }

  // WeChat Wrapped（年度总结）
  const getWrappedAnnual = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.year != null) query.set('year', String(params.year))
    if (params && params.account) query.set('account', String(params.account))
    if (params && params.refresh != null) query.set('refresh', String(!!params.refresh))
    const url = '/wrapped/annual' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  // WeChat Wrapped（年度总结）- 目录/元信息（轻量，用于按页懒加载）
  const getWrappedAnnualMeta = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.year != null) query.set('year', String(params.year))
    if (params && params.account) query.set('account', String(params.account))
    if (params && params.refresh != null) query.set('refresh', String(!!params.refresh))
    const url = '/wrapped/annual/meta' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  // WeChat Wrapped（年度总结）- 单张卡片（按页加载）
  const getWrappedAnnualCard = async (cardId, params = {}) => {
    if (cardId == null) throw new Error('Missing cardId')
    const query = new URLSearchParams()
    if (params && params.year != null) query.set('year', String(params.year))
    if (params && params.account) query.set('account', String(params.account))
    if (params && params.refresh != null) query.set('refresh', String(!!params.refresh))
    const safeId = encodeURIComponent(String(cardId))
    const url = `/wrapped/annual/cards/${safeId}` + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  // 获取微信进程状态
  const getWxStatus = async (params = {}) => {
    return await request('/wechat/status', params?.signal ? { signal: params.signal } : {})
  }

  // 获取数据库密钥
  const getKeys = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.wechat_install_path) query.set('wechat_install_path', params.wechat_install_path)
    if (params && params.db_storage_path) query.set('db_storage_path', params.db_storage_path)
    if (params && params.key_mode) query.set('key_mode', params.key_mode)
    if (params && params.hook_kill_scope) query.set('hook_kill_scope', params.hook_kill_scope)
    const url = '/get_keys' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url, params?.signal ? { signal: params.signal } : {})
  }

  const getMacosKeyCaptureStatus = async (params = {}) => {
    return await request('/macos-key-capture/status', { retry: 0, timeout: 3000, ...(params?.signal ? { signal: params.signal } : {}) })
  }

  const macosKeyCaptureRequest = async (action, params = {}) => {
    const options = {
      method: 'POST',
      retry: 0,
      body: {
        wechat_install_path: params.wechat_install_path || null,
        db_storage_path: params.db_storage_path || null,
        timeout: params.timeout || 240
      }
    }
    if (params.signal) options.signal = params.signal
    return await request(`/macos-key-capture/${action}`, options)
  }

  const prepareMacosKeyCapture = async (params = {}) => {
    return await macosKeyCaptureRequest('prepare', params)
  }

  const preflightMacosKeyCapture = async (params = {}) => {
    return await macosKeyCaptureRequest('preflight', params)
  }

  const captureMacosKey = async (params = {}) => {
    return await macosKeyCaptureRequest('capture', params)
  }

  const cancelMacosKeyCapture = async (params = {}) => {
    return await macosKeyCaptureRequest('cancel', params)
  }

  // 获取图片密钥
  const getImageKey = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.db_storage_path) query.set('db_storage_path', params.db_storage_path)
    if (params && params.wxid_dir) query.set('wxid_dir', params.wxid_dir)
    const url = '/get_image_key' + (query.toString() ? `?${query.toString()}` : '')

    return await request(url)
  }

  // 扫描微信进程内存并通过本地 V2 图片校验密钥
  const getImageKeyMemory = async (params = {}) => {
    return await request('/get_image_key_memory', {
      method: 'POST',
      body: {
        account: params.account || null,
        db_storage_path: params.db_storage_path || null,
        wxid_dir: params.wxid_dir || null
      }
    })
  }

  // 枚举服务号信息
  const listBizAccounts = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.source) query.set('source', params.source)
    if (params && params.q) query.set('q', String(params.q))
    if (params && params.biz_type && params.biz_type !== 'all') query.set('biz_type', String(params.biz_type))
    if (params && params.offset != null) query.set('offset', String(params.offset))
    if (params && params.limit != null) query.set('limit', String(params.limit))
    const url = '/biz/list' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  // 获取普通服务号消息
  const listBizMessages = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.username) query.set('username', params.username)
    if (params && params.limit != null) query.set('limit', String(params.limit))
    if (params && params.offset != null) query.set('offset', String(params.offset))
    if (params && params.source) query.set('source', params.source)
    const url = '/biz/messages' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  // 获取微信支付记录
  const listBizPayRecords = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.limit != null) query.set('limit', String(params.limit))
    if (params && params.offset != null) query.set('offset', String(params.offset))
    if (params && params.source) query.set('source', params.source)
    const url = '/biz/pay_records' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  const buildGeneralUrl = (path, params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.q) query.set('q', params.q)
    if (params && params.kind) query.set('kind', params.kind)
    if (params && params.status) query.set('status', params.status)
    if (params && params.direction) query.set('direction', params.direction)
    if (params && params.start_time != null) query.set('start_time', String(params.start_time))
    if (params && params.end_time != null) query.set('end_time', String(params.end_time))
    query.set('source', params?.source || 'realtime')
    if (params && params.limit != null) query.set('limit', String(params.limit))
    if (params && params.offset != null) query.set('offset', String(params.offset))
    return `/general/${path}` + (query.toString() ? `?${query.toString()}` : '')
  }

  const listGeneralOverview = async (params = {}) => {
    return await request(buildGeneralUrl('overview', params))
  }

  const listFriendVerifications = async (params = {}) => {
    return await request(
      buildGeneralUrl('friend-verifications', params),
      params?.signal ? { signal: params.signal } : {}
    )
  }

  const listMiniPrograms = async (params = {}) => {
    return await request(buildGeneralUrl('mini-programs', params))
  }

  const listFinderRecords = async (params = {}) => {
    return await request(buildGeneralUrl('finder', params))
  }

  const listPaymentRecords = async (params = {}) => {
    return await request(buildGeneralUrl('payments', params))
  }

  const getPaymentRecordsCsvUrl = (params = {}) => {
    return `${baseURL}${buildGeneralUrl('payments/export.csv', params)}`
  }

  const listRevokeRecords = async (params = {}) => {
    return await request(buildGeneralUrl('revokes', params))
  }

  const listGeneralSearchRecords = async (params = {}) => {
    return await request(buildGeneralUrl('search-records', params))
  }

  const listFavorites = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.account) query.set('account', params.account)
    if (params && params.q) query.set('q', params.q)
    if (params && params.kind) query.set('kind', params.kind)
    if (params && params.tagId) query.set('tag_id', String(params.tagId))
    if (params && params.start_time != null) query.set('start_time', String(params.start_time))
    if (params && params.end_time != null) query.set('end_time', String(params.end_time))
    query.set('source', 'realtime')
    if (params && params.limit != null) query.set('limit', String(params.limit))
    if (params && params.offset != null) query.set('offset', String(params.offset))
    return await request('/favorites' + (query.toString() ? `?${query.toString()}` : ''))
  }

  const exportRecords = async (payload = {}) => {
    return await request('/records/export', {
      method: 'POST',
      body: {
        account: payload.account || null,
        dataset: payload.dataset || '',
        username: payload.username || '',
        subject_name: payload.subject_name || '',
        format: payload.format || 'html',
        types: Array.isArray(payload.types) ? payload.types : [],
        query: payload.query || '',
        output_dir: payload.output_dir || '',
        file_name: payload.file_name || '',
      },
    })
  }

  const getBizProxyImageUrl = (url) => {
    if (!url) return ''
    if (url.startsWith('data:')) return url // 如果已经是 base64，不处理
    const query = new URLSearchParams()
    query.set('url', url)
    const base = baseURL ? baseURL.replace(/\/$/, '') : ''
    return `${base}/biz/proxy_image?${query.toString()}`
  }

  const pickSystemDirectory = async (params = {}) => {
    const query = new URLSearchParams()
    if (params && params.title) query.set('title', params.title)
    if (params && params.initial_dir) query.set('initial_dir', params.initial_dir)
    const url = '/system/pick_directory' + (query.toString() ? `?${query.toString()}` : '')
    return await request(url)
  }

  const getImgHelperStatus = async () => {
    return await request('/system/img_helper/status')
  }

  const toggleImgHelper = async (enabled) => {
    return await request('/system/img_helper/toggle', {
      method: 'POST',
      body: { enabled: !!enabled }
    })
  }

  const getCdnImageStatus = async (account = '') => {
    const q = String(account || '').trim()
    return await request('/system/cdn_image/status' + (q ? `?account=${encodeURIComponent(q)}` : ''))
  }

  // WxCDN 套餐 / 额度 / 兑换（后端 routers/cdn.py）
  const getCdnPlan = async (account = '', { refresh = false } = {}) => {
    const params = new URLSearchParams()
    if (String(account || '').trim()) params.set('account', String(account).trim())
    if (refresh) params.set('refresh', 'true')
    const q = params.toString()
    return await request('/cdn/plan' + (q ? `?${q}` : ''))
  }
  const connectCdn = async (account = '') => {
    return await request('/cdn/connect', { method: 'POST', body: { account: String(account || '').trim() } })
  }
  const redeemCdnCode = async (account, code) => {
    return await request('/cdn/redeem', { method: 'POST', body: { account: String(account || '').trim(), code: String(code || '') } })
  }

  const toggleCdnImage = async (enabled) => {
    return await request('/system/cdn_image/toggle', {
      method: 'POST',
      body: { enabled: !!enabled }
    })
  }

  // 私域营销 CRM 工作台 API（后端 routers/crm.py & knowledge extract）
  const getCrmWorkspace = async (account = '') => {
    const q = account ? `?account=${encodeURIComponent(account)}` : ''
    return await request(`/crm/workspace${q}`)
  }
  const getCrmSilentRadar = async (account = '', { minDays = 15, maxSessions = 120 } = {}) => {
    const params = new URLSearchParams()
    if (account) params.set('account', account)
    params.set('min_days', String(minDays))
    params.set('max_sessions', String(maxSessions))
    return await request(`/crm/silent-radar?${params.toString()}`)
  }
  const upsertCrmContact = async (username, payload = {}) => {
    return await request(`/crm/contacts/${encodeURIComponent(username)}`, { method: 'PUT', body: payload })
  }
  const batchAssignCrmPool = async (payload = {}) => {
    return await request('/crm/contacts/batch-pool', { method: 'POST', body: payload })
  }
  const aiClassifyCrmContact = async (username, payload = {}) => {
    return await request(`/crm/contacts/${encodeURIComponent(username)}/ai-classify`, { method: 'POST', body: payload })
  }
  const generateCrmIcebreaker = async (username, payload = {}) => {
    return await request(`/crm/contacts/${encodeURIComponent(username)}/icebreaker`, { method: 'POST', body: payload })
  }
  const getCrmGuardrails = async (account = '') => {
    const q = account ? `?account=${encodeURIComponent(account)}` : ''
    return await request(`/crm/guardrails${q}`)
  }
  const saveCrmGuardrails = async (payload = {}) => {
    return await request('/crm/guardrails', { method: 'PUT', body: payload })
  }
  const extractKnowledgeFromChats = async (baseId, payload = {}) => {
    return await request(`/knowledge/bases/${encodeURIComponent(baseId)}/extract-from-chats`, { method: 'POST', body: payload })
  }
  const getCrmTodayNba = async (account = '', maxSessions = 80) => {
    const p = new URLSearchParams({ max_sessions: String(maxSessions) })
    if (account) p.set('account', account)
    return await request(`/crm/today-nba?${p.toString()}`)
  }
  const snoozeCrmContact = async (username, payload = {}) => {
    return await request(`/crm/contacts/${encodeURIComponent(username)}/snooze`, { method: 'POST', body: payload })
  }
  const listCrmMemories = async ({ account = '', username = '', status = '', category = '' } = {}) => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    if (username) p.set('username', username)
    if (status) p.set('status', status)
    if (category) p.set('category', category)
    const qs = p.toString()
    return await request(`/crm/memories${qs ? `?${qs}` : ''}`)
  }
  const createCrmMemory = async (payload = {}) => {
    return await request('/crm/memories', { method: 'POST', body: payload })
  }
  const updateCrmMemory = async (memoryId, payload = {}) => {
    return await request(`/crm/memories/${encodeURIComponent(memoryId)}`, { method: 'PATCH', body: payload })
  }
  const deleteCrmMemory = async (memoryId) => {
    return await request(`/crm/memories/${encodeURIComponent(memoryId)}`, { method: 'DELETE' })
  }
  const extractCrmMemories = async (username, payload = {}) => {
    return await request(`/crm/memories/${encodeURIComponent(username)}/extract`, { method: 'POST', body: payload })
  }
  const listCrmContentAssets = async ({ account = '', channel = '', stage = '' } = {}) => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    if (channel) p.set('channel', channel)
    if (stage) p.set('stage', stage)
    const qs = p.toString()
    return await request(`/crm/content-assets${qs ? `?${qs}` : ''}`)
  }
  const createCrmContentAsset = async (payload = {}) => {
    return await request('/crm/content-assets', { method: 'POST', body: payload })
  }
  const deleteCrmContentAsset = async (assetId) => {
    return await request(`/crm/content-assets/${encodeURIComponent(assetId)}`, { method: 'DELETE' })
  }
  const recordCrmTouchLog = async (payload = {}) => {
    return await request('/crm/touch-logs', { method: 'POST', body: payload })
  }
  const getCrmWeeklyReview = async (account = '', days = 7) => {
    const p = new URLSearchParams({ days: String(days) })
    if (account) p.set('account', account)
    return await request(`/crm/weekly-review?${p.toString()}`)
  }
  const deleteCrmContact = async (username, { account = '', clearMemories = false } = {}) => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    if (clearMemories) p.set('clear_memories', 'true')
    const qs = p.toString()
    return await request(`/crm/contacts/${encodeURIComponent(username)}${qs ? `?${qs}` : ''}`, { method: 'DELETE' })
  }
  const batchDeleteCrmContacts = async (payload = {}) => {
    return await request('/crm/contacts/batch-delete', { method: 'POST', body: payload })
  }
  const getCrmSilentRules = async (account = '') => {
    const q = account ? `?account=${encodeURIComponent(account)}` : ''
    return await request(`/crm/silent-rules${q}`)
  }
  const saveCrmSilentRules = async (payload = {}) => {
    return await request('/crm/silent-rules', { method: 'PUT', body: payload })
  }
  const listChatTrash = async (account = '') => {
    const q = account ? `?account=${encodeURIComponent(account)}` : ''
    return await request(`/chat/trash${q}`)
  }
  const trashChatSession = async (payload = {}) => {
    return await request('/chat/trash', { method: 'POST', body: payload })
  }
  const restoreChatTrash = async (username, payload = {}) => {
    return await request(`/chat/trash/${encodeURIComponent(username)}/restore`, { method: 'POST', body: payload })
  }
  const purgeChatTrash = async (username, account = '') => {
    const q = account ? `?account=${encodeURIComponent(account)}` : ''
    return await request(`/chat/trash/${encodeURIComponent(username)}${q}`, { method: 'DELETE' })
  }
  const getCrmJourneySops = async (account = '') => {
    const q = account ? `?account=${encodeURIComponent(account)}` : ''
    return await request(`/crm/journey-sops${q}`)
  }
  const saveCrmJourneySops = async (payload = {}) => {
    return await request('/crm/journey-sops', { method: 'PUT', body: payload })
  }
  const completeCrmJourneyStep = async (payload = {}) => {
    return await request('/crm/journey-steps/complete', { method: 'POST', body: payload })
  }
  const getCrmCalendar = async (account = '', year = 0, month = 0, spanMonths = 1) => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    if (year) p.set('year', String(year))
    if (month) p.set('month', String(month))
    if (spanMonths && Number(spanMonths) > 1) p.set('span_months', String(spanMonths))
    const qs = p.toString()
    return await request(`/crm/calendar${qs ? `?${qs}` : ''}`)
  }

  // ==================== Phase 1 自动化动作网关 / 防风控总控 / 联系人变化 ====================
  const getAutomationSettings = async (account = '') => {
    const q = account ? `?account=${encodeURIComponent(account)}` : ''
    return await request(`/automation/settings${q}`)
  }
  const saveAutomationSettings = async (payload = {}) => {
    return await request('/automation/settings', { method: 'PUT', body: payload })
  }
  const listWeixinAutomationWindows = async () => {
    return await request('/automation/windows')
  }
  const calibrateAutomationOcr = async (payload = {}) => {
    return await request('/automation/ocr-calibrate', { method: 'POST', body: payload })
  }
  const resetAutomationCircuit = async (account = '') => {
    return await request('/automation/circuit/reset', { method: 'POST', body: { account } })
  }
  const sendViaAutomation = async (payload = {}) => {
    return await request('/automation/send', { method: 'POST', body: payload })
  }
  const getAutomationOutbox = async (account = '', limit = 80, offset = 0) => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    if (limit) p.set('limit', String(limit))
    if (offset) p.set('offset', String(offset))
    const qs = p.toString()
    return await request(`/automation/outbox${qs ? `?${qs}` : ''}`)
  }
  const getContactInsights = async (account = '', limit = 80, offset = 0) => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    if (limit) p.set('limit', String(limit))
    if (offset) p.set('offset', String(offset))
    const qs = p.toString()
    return await request(`/contacts/insights${qs ? `?${qs}` : ''}`)
  }
  const refreshContactInsights = async (account = '') => {
    return await request('/contacts/insights/refresh', { method: 'POST', body: { account } })
  }

  // ==================== Phase 2 1v1 AI 自动回复 & AI 自动分层标签 ====================
  const getAutoReplySettings = async (account = '') => {
    const q = account ? `?account=${encodeURIComponent(account)}` : ''
    return await request(`/automation/auto-reply/settings${q}`)
  }
  const saveAutoReplySettings = async (payload = {}) => {
    return await request('/automation/auto-reply/settings', { method: 'PUT', body: payload })
  }
  const listAutoReplyEvents = async (account = '', status = '', limit = 100, offset = 0) => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    if (status) p.set('status', status)
    if (limit) p.set('limit', String(limit))
    if (offset) p.set('offset', String(offset))
    const qs = p.toString()
    return await request(`/automation/auto-reply/events${qs ? `?${qs}` : ''}`)
  }
  const approveAutoReplyEvent = async (eventId, payload = {}) => {
    return await request(`/automation/auto-reply/events/${encodeURIComponent(eventId)}/approve`, { method: 'POST', body: payload })
  }
  const rejectAutoReplyEvent = async (eventId) => {
    return await request(`/automation/auto-reply/events/${encodeURIComponent(eventId)}/reject`, { method: 'POST', body: {} })
  }
  const cancelAutoReplyEvent = async (eventId) => {
    return await request(`/automation/auto-reply/events/${encodeURIComponent(eventId)}/cancel`, { method: 'POST', body: {} })
  }
  const setAutoReplyContact = async (username, payload = {}) => {
    return await request(`/automation/auto-reply/contacts/${encodeURIComponent(username)}`, { method: 'PUT', body: payload })
  }
  const listAutoReplyTakeovers = async (account = '') => {
    const q = account ? `?account=${encodeURIComponent(account)}` : ''
    return await request(`/automation/auto-reply/takeovers${q}`)
  }
  const clearAutoReplyTakeover = async (username, account = '') => {
    return await request(`/automation/auto-reply/takeovers/${encodeURIComponent(username)}/clear`, { method: 'POST', body: { account } })
  }
  const processAutoReplyNow = async (account = '') => {
    return await request('/automation/auto-reply/process-now', { method: 'POST', body: { account } })
  }
  const aiAutoTagCrmContact = async (username, payload = {}) => {
    return await request(`/crm/contacts/${encodeURIComponent(username)}/ai-auto-tag`, { method: 'POST', body: payload })
  }
  const updateCrmManualTags = async (username, payload = {}) => {
    return await request(`/crm/contacts/${encodeURIComponent(username)}/manual-tags`, { method: 'PUT', body: payload })
  }
  const getCrmTagLocks = async (username, account = '') => {
    const q = account ? `?account=${encodeURIComponent(account)}` : ''
    return await request(`/crm/contacts/${encodeURIComponent(username)}/tag-locks${q}`)
  }
  const setCrmTagLock = async (username, payload = {}) => {
    return await request(`/crm/contacts/${encodeURIComponent(username)}/tag-locks`, { method: 'PUT', body: payload })
  }
  const listCrmTagAudit = async (account = '', username = '', limit = 80, offset = 0) => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    if (username) p.set('username', username)
    if (limit) p.set('limit', String(limit))
    if (offset) p.set('offset', String(offset))
    const qs = p.toString()
    return await request(`/crm/tag-audit${qs ? `?${qs}` : ''}`)
  }


  // ==================== Phase 3 分层群发 / T+N 旅程 / 自然日历排期 ====================
  const previewBroadcast = async (payload = {}) => {
    return await request('/automation/broadcast/preview', { method: 'POST', body: payload })
  }
  const createBroadcast = async (payload = {}) => {
    return await request('/automation/broadcast', { method: 'POST', body: payload })
  }
  const confirmBroadcast = async (jobId, payload = {}) => {
    return await request(`/automation/broadcast/${encodeURIComponent(jobId)}/confirm`, { method: 'POST', body: payload })
  }
  const listAutomationJobs = async (account = '', kind = '', status = '', limit = 100) => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    if (kind) p.set('kind', kind)
    if (status) p.set('status', status)
    if (limit) p.set('limit', String(limit))
    const qs = p.toString()
    return await request(`/automation/jobs${qs ? `?${qs}` : ''}`)
  }
  const getAutomationJob = async (jobId) => {
    return await request(`/automation/jobs/${encodeURIComponent(jobId)}`)
  }
  const pauseAutomationJob = async (jobId, payload = {}) => {
    return await request(`/automation/jobs/${encodeURIComponent(jobId)}/pause`, { method: 'POST', body: payload })
  }
  const resumeAutomationJob = async (jobId, payload = {}) => {
    return await request(`/automation/jobs/${encodeURIComponent(jobId)}/resume`, { method: 'POST', body: payload })
  }
  const cancelAutomationJob = async (jobId, payload = {}) => {
    return await request(`/automation/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST', body: payload })
  }
  const deleteAutomationJob = async (jobId) => {
    return await request(`/automation/jobs/${encodeURIComponent(jobId)}`, { method: 'DELETE' })
  }
  const approveAutomationRun = async (jobId, runId, payload = {}) => {
    return await request(`/automation/jobs/${encodeURIComponent(jobId)}/runs/${encodeURIComponent(runId)}/approve`, { method: 'POST', body: payload })
  }
  const rejectAutomationRun = async (jobId, runId, payload = {}) => {
    return await request(`/automation/jobs/${encodeURIComponent(jobId)}/runs/${encodeURIComponent(runId)}/reject`, { method: 'POST', body: payload })
  }
  const getJourneySettings = async (account = '') => {
    const q = account ? `?account=${encodeURIComponent(account)}` : ''
    return await request(`/automation/journey/settings${q}`)
  }
  const saveJourneySettings = async (payload = {}) => {
    return await request('/automation/journey/settings', { method: 'PUT', body: payload })
  }
  const previewJourney = async (account = '', nowTs = 0) => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    if (nowTs) p.set('now_ts', String(nowTs))
    const qs = p.toString()
    return await request(`/automation/journey/preview${qs ? `?${qs}` : ''}`)
  }
  const runJourneyNow = async (account = '', forceEnroll = false) => {
    return await request('/automation/journey/run-now', { method: 'POST', body: { account, force_enroll_scan: !!forceEnroll } })
  }
  const listCalendarTasks = async (account = '', limit = 100) => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    if (limit) p.set('limit', String(limit))
    const qs = p.toString()
    return await request(`/automation/calendar-tasks${qs ? `?${qs}` : ''}`)
  }
  const createCalendarTask = async (payload = {}) => {
    return await request('/automation/calendar-tasks', { method: 'POST', body: payload })
  }
  const updateCalendarTask = async (jobId, payload = {}) => {
    return await request(`/automation/calendar-tasks/${encodeURIComponent(jobId)}`, { method: 'PUT', body: payload })
  }
  const deleteCalendarTask = async (jobId) => {
    return await request(`/automation/calendar-tasks/${encodeURIComponent(jobId)}`, { method: 'DELETE' })
  }
  const getAutomationSchedulerStatus = async () => {
    return await request('/automation/scheduler/status')
  }

  // ==================== Phase 4 更多微信动作：能力/目录/好友请求 ====================
  const getActionCapabilities = async () => {
    return await request('/automation/capabilities')
  }
  const listDirectoryGroups = async (account = '', q = '', limit = 300) => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    if (q) p.set('q', q)
    if (limit) p.set('limit', String(limit))
    const qs = p.toString()
    return await request(`/automation/directory/groups${qs ? `?${qs}` : ''}`)
  }
  const listDirectoryGroupMembers = async (chatroom, account = '', limit = 500) => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    if (limit) p.set('limit', String(limit))
    const qs = p.toString()
    return await request(`/automation/directory/groups/${encodeURIComponent(chatroom)}/members${qs ? `?${qs}` : ''}`)
  }
  const getDirectoryGroupInfo = async (chatroom, account = '') => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    const qs = p.toString()
    return await request(`/automation/directory/groups/${encodeURIComponent(chatroom)}/info${qs ? `?${qs}` : ''}`)
  }
  const searchDirectoryContacts = async (account = '', q = '', limit = 50) => {
    const p = new URLSearchParams()
    if (account) p.set('account', account)
    if (q) p.set('q', q)
    if (limit) p.set('limit', String(limit))
    const qs = p.toString()
    return await request(`/automation/directory/contacts${qs ? `?${qs}` : ''}`)
  }
  const getFriendAutoSettings = async (account = '') => {
    const q = account ? `?account=${encodeURIComponent(account)}` : ''
    return await request(`/automation/friend-requests/settings${q}`)
  }
  const saveFriendAutoSettings = async (payload = {}) => {
    return await request('/automation/friend-requests/settings', { method: 'PUT', body: payload })
  }
  const scanFriendRequests = async (payload = {}) => {
    return await request('/automation/friend-requests/scan', { method: 'POST', body: payload })
  }
  const acceptFriendRequests = async (payload = {}) => {
    return await request('/automation/friend-requests/accept', { method: 'POST', body: payload })
  }
  const processFriendRequestsNow = async () => {
    return await request('/automation/friend-requests/process-now', { method: 'POST', body: {} })
  }

  return {
    pickSystemDirectory,
    getImgHelperStatus,
    toggleImgHelper,
    getCdnImageStatus,
    toggleCdnImage,
    getCdnPlan,
    connectCdn,
    redeemCdnCode,
    detectWechat,
    detectCurrentAccount,
    decryptDatabase,
    importDecryptedPreview,
    importDecrypted,
    healthCheck,
    getPlatformCapabilities,
    listChatAccounts,
    getChatAccountInfo,
    deleteChatAccount,
    listChatSessions,
    listChatMessages,
    getChatMessageRaw,
    getChatRealtimeStatus,
    syncChatRealtimeMessages,
    syncChatRealtimeAll,
    searchChatConversations,
    searchChatMessages,
    getChatSearchIndexStatus,
    buildChatSearchIndex,
    listChatSearchSenders,
    getChatMessagesAround,
    getChatMessageDailyCounts,
    getChatMessageAnchor,
    resolveNestedChatHistory,
    resolveAppMsg,
    listSnsTimeline,
    listSnsUsers,
    syncSnsRealtimeLatest,
    getSnsSnapshotStatus,
    startSnsFullSync,
    getSnsFullSyncStatus,
    cancelSnsFullSync,
    openChatMediaFolder,
    downloadChatEmoji,
    saveMediaKeys,
    getSavedKeys,
    decryptAllMedia,
    getVoiceTranscriptionStatus,
    setVoiceTranscriptionSettings,
    setVoiceTranscriptionDevice,
    setVoiceTranscriptionModel,
    downloadVoiceTranscriptionModel,
    downloadVoiceTranscriptionModelsBatch,
    getVoiceTranscriptionModelDownload,
    deleteVoiceTranscriptionModel,
    transcribeChatVoice,
    getNativeVoiceTranscript,
    triggerNativeVoiceTranscription,
    getNativeVoiceTranscriptionStatus,
    lookupNativeVoiceTranscriptionCache,
    lookupChatVoiceTranscriptionCache,
    deleteAllVoiceTranscriptionCache,
    startVoiceTranscriptionBatch,
    getLatestVoiceTranscriptionBatch,
    getVoiceTranscriptionBatch,
    getVoiceTranscriptionBatchFailures,
    getVoiceTranscriptionBatchFailuresCsvUrl,
    cancelVoiceTranscriptionBatch,
    listChatCollections,
    createChatCollection,
    deleteChatCollection,
    addChatCollectionMember,
    removeChatCollectionMember,
    createChatExport,
    getChatExport,
    listChatExports,
    getChatExportTargets,
    cancelChatExport,
    createSnsExport,
    getSnsExport,
    cancelSnsExport,
    listChatContacts,
    getChatContactProfile,
    getChatGroupMembers,
    rescanChatGroupMembers,
    setGroupRemovedMemberState,
    exportChatContacts,
    createAccountArchiveExport,
    getAccountArchiveExport,
    cancelAccountArchiveExport,
    getWrappedAnnual,
    getWrappedAnnualMeta,
    getWrappedAnnualCard,
    getKeys,
    getMacosKeyCaptureStatus,
    prepareMacosKeyCapture,
    preflightMacosKeyCapture,
    captureMacosKey,
    cancelMacosKeyCapture,
    getImageKey,
    getImageKeyMemory,
    getWxStatus,
    listBizAccounts,
    listBizMessages,
    listBizPayRecords,
    listGeneralOverview,
    listFriendVerifications,
    listMiniPrograms,
    listFinderRecords,
    listPaymentRecords,
    getPaymentRecordsCsvUrl,
    listRevokeRecords,
    getAntiRevokeSessions,
    installAntiRevokeTriggers,
    uninstallAntiRevokeTriggers,
    getAntiRevokeConfig,
    setAntiRevokeConfig,
    getAntiRevokeMessages,
    getAntiRevokeSessionCount,
    getAntiRevokeUnreadBadge,
    getGroupSystemEvents,
    listGeneralSearchRecords,
    listFavorites,
    exportRecords,
    getBizProxyImageUrl,
    listUnifiedFiles,
    openUnifiedFileFolder,
    exportCategorizedFiles,
    listPersonaSubjects,
    createPersonaSubject,
    getPersonaSubject,
    updatePersonaSubject,
    deletePersonaSubject,
    analyzePersonaSubject,
    deletePersonaFact,
    listKnowledgeBases,
    createKnowledgeBase,
    updateKnowledgeBase,
    deleteKnowledgeBase,
    syncKnowledgeBase,
    listKnowledgeChunks,
    addKnowledgeNote,
    deleteKnowledgeChunk,
    searchKnowledgeBase,
    listKnowledgeAnswers,
    askKnowledgeBase,
    deleteKnowledgeAnswer,
    getCopilotQueue,
    updateCopilotSessionState,
    generateCopilotReplyDrafts,
    listCopilotPromises,
    createCopilotPromise,
    updateCopilotPromise,
    deleteCopilotPromise,
    extractCopilotPromises,
    getCrmWorkspace,
    getCrmSilentRadar,
    upsertCrmContact,
    batchAssignCrmPool,
    aiClassifyCrmContact,
    generateCrmIcebreaker,
    getCrmGuardrails,
    saveCrmGuardrails,
    extractKnowledgeFromChats,
    getCrmTodayNba,
    snoozeCrmContact,
    listCrmMemories,
    createCrmMemory,
    updateCrmMemory,
    deleteCrmMemory,
    extractCrmMemories,
    listCrmContentAssets,
    createCrmContentAsset,
    deleteCrmContentAsset,
    recordCrmTouchLog,
    getCrmWeeklyReview,
    deleteCrmContact,
    batchDeleteCrmContacts,
    getCrmSilentRules,
    saveCrmSilentRules,
    listChatTrash,
    trashChatSession,
    restoreChatTrash,
    purgeChatTrash,
    getCrmJourneySops,
    saveCrmJourneySops,
    completeCrmJourneyStep,
    getCrmCalendar,
    getAutomationSettings,
    saveAutomationSettings,
    listWeixinAutomationWindows,
    calibrateAutomationOcr,
    resetAutomationCircuit,
    sendViaAutomation,
    getAutomationOutbox,
    getContactInsights,
    refreshContactInsights,
    getAutoReplySettings,
    saveAutoReplySettings,
    listAutoReplyEvents,
    approveAutoReplyEvent,
    rejectAutoReplyEvent,
    cancelAutoReplyEvent,
    setAutoReplyContact,
    listAutoReplyTakeovers,
    clearAutoReplyTakeover,
    processAutoReplyNow,
    aiAutoTagCrmContact,
    updateCrmManualTags,
    getCrmTagLocks,
    setCrmTagLock,
    listCrmTagAudit,
    previewBroadcast,
    createBroadcast,
    confirmBroadcast,
    listAutomationJobs,
    getAutomationJob,
    pauseAutomationJob,
    resumeAutomationJob,
    cancelAutomationJob,
    deleteAutomationJob,
    approveAutomationRun,
    rejectAutomationRun,
    getJourneySettings,
    saveJourneySettings,
    previewJourney,
    runJourneyNow,
    listCalendarTasks,
    createCalendarTask,
    updateCalendarTask,
    deleteCalendarTask,
    getAutomationSchedulerStatus,
    getActionCapabilities,
    listDirectoryGroups,
    listDirectoryGroupMembers,
    getDirectoryGroupInfo,
    searchDirectoryContacts,
    getFriendAutoSettings,
    saveFriendAutoSettings,
    scanFriendRequests,
    acceptFriendRequests,
    processFriendRequestsNow,
  }
}
