"use strict";

const http = require("http");

const NON_NOTIFIABLE_EXACT = new Set([
  "weixin",
  "filehelper",
  "fmessage",
  "medianote",
  "floatbottle",
  "newsapp",
  "qmessage",
  "tmessage",
  "qqmail",
  "mphelper",
  "notification_messages",
]);

function isNotifiableConversation(username) {
  const u = String(username || "").trim();
  if (!u) return false;
  if (NON_NOTIFIABLE_EXACT.has(u.toLowerCase())) return false;
  if (u.startsWith("gh_")) return false;
  if (u.startsWith("fake_")) return false;
  return true;
}

function toIntOrNull(val) {
  if (val === null || val === undefined || val === "") return null;
  const n = Number(val);
  return Number.isFinite(n) ? Math.trunc(n) : null;
}

/**
 * Decide whether an SSE event from /api/chat/realtime/messages should trigger a desktop notification.
 * Supports both per-message events (`type === "message"`) and session delta events (`type === "conversation_updated"`).
 */
function incomingMessageDecision(event) {
  if (!event || typeof event !== "object") {
    return { count: 0, reason: "invalid_event" };
  }
  const username = String(event.username || "").trim();
  if (!isNotifiableConversation(username)) {
    return { count: 0, reason: "conversation_not_notifiable" };
  }

  if (event.type === "message") {
    if (event.received !== true) {
      return { count: 0, reason: "outgoing_or_not_received" };
    }
    const msg = event.message && typeof event.message === "object" ? event.message : {};
    if (msg.isSent === true) {
      return { count: 0, reason: "outgoing_message" };
    }
    const title = String(event.conversationName || msg.senderDisplayName || username).trim() || username;
    const preview = String(msg.content || msg.contentText || "").trim() || "[新消息]";
    return {
      count: 1,
      reason: "new_message",
      username,
      title,
      preview,
      eventKey: String(event.cursor || msg.localId || msg.id || ""),
    };
  }

  if (event.type === "conversation_updated") {
    const now = event.session && typeof event.session === "object" ? event.session : null;
    if (!now) return { count: 0, reason: "session_missing" };
    if (Number(now.is_hidden || 0) === 1) return { count: 0, reason: "session_hidden" };
    const before = event.previousSession && typeof event.previousSession === "object" ? event.previousSession : {};
    const unread = toIntOrNull(now.unread_count);
    if (unread === null) return { count: 0, reason: "unread_missing" };
    const prevUnread = toIntOrNull(before.unread_count) ?? 0;
    const at = toIntOrNull(now.last_timestamp) ?? 0;
    const prevAt = toIntOrNull(before.last_timestamp);
    const moved = prevAt === null ? at > 0 : at > prevAt;
    const unreadGrew = unread > prevUnread;
    if (unread <= 0) return { count: 0, reason: "unread_zero" };
    if (!moved && unreadGrew) return { count: 0, reason: "timestamp_not_advanced" };
    if (moved && !unreadGrew) return { count: 0, reason: "unread_not_increased" };
    if (!moved) return { count: 0, reason: "no_incoming_delta" };
    const title = String(event.conversationName || now.display_name || username).trim() || username;
    const preview = String(now.last_message_preview || "").trim() || "收到新消息";
    return {
      count: unread - prevUnread,
      reason: "new_message",
      username,
      title,
      preview,
      eventKey: `${username}:${at}:${unread}`,
    };
  }

  return { count: 0, reason: "unsupported_event_type" };
}

function createDesktopMessageNotifier({
  getPort,
  NotificationClass,
  onClickConversation,
  log = () => {},
  mergeDelayMs = 300,
}) {
  let enabled = false;
  let req = null;
  let reconnectTimer = null;
  let retryCount = 0;
  let flushTimer = null;
  const pending = new Map();
  const seenKeys = new Set();

  function clearStream() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (req) {
      try {
        req.destroy();
      } catch {}
      req = null;
    }
  }

  function flushPending() {
    flushTimer = null;
    if (!enabled || !NotificationClass || !NotificationClass.isSupported?.()) {
      pending.clear();
      return;
    }
    const entries = [...pending.values()];
    pending.clear();
    for (const item of entries) {
      try {
        const body =
          item.count > 1
            ? `收到 ${item.count} 条新消息：${item.preview}`
            : item.preview;
        const notif = new NotificationClass({
          title: item.title,
          body: body.slice(0, 120),
          silent: false,
        });
        notif.on("click", () => {
          try {
            onClickConversation?.(item.username);
          } catch {}
        });
        notif.show();
      } catch (err) {
        log(`[notify] show notification failed: ${err?.message || err}`);
      }
    }
  }

  function enqueueDecision(decision) {
    if (!decision || decision.count <= 0) return;
    if (decision.eventKey) {
      if (seenKeys.has(decision.eventKey)) return;
      seenKeys.add(decision.eventKey);
      if (seenKeys.size > 1000) {
        const first = seenKeys.values().next().value;
        seenKeys.delete(first);
      }
    }
    const existing = pending.get(decision.username);
    if (existing) {
      existing.count += decision.count;
      existing.preview = decision.preview || existing.preview;
    } else {
      pending.set(decision.username, {
        username: decision.username,
        title: decision.title || decision.username,
        preview: decision.preview || "收到新消息",
        count: decision.count,
      });
    }
    if (!flushTimer) {
      flushTimer = setTimeout(flushPending, mergeDelayMs);
    }
  }

  function scheduleReconnect() {
    if (!enabled || reconnectTimer) return;
    const delayMs = Math.min(60000, 3000 * Math.pow(2, Math.min(retryCount, 5)));
    retryCount += 1;
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      connect();
    }, delayMs);
  }

  function connect() {
    if (!enabled) return;
    clearStream();
    const port = Number(getPort?.() || 0);
    if (!port) {
      scheduleReconnect();
      return;
    }
    let buffer = "";
    try {
      req = http.request(
        {
          hostname: "127.0.0.1",
          port,
          path: "/api/chat/realtime/messages?interval_ms=2000",
          method: "GET",
          headers: { Accept: "text/event-stream" },
        },
        (res) => {
          if (res.statusCode !== 200) {
            res.resume();
            scheduleReconnect();
            return;
          }
          retryCount = 0;
          res.setEncoding("utf8");
          res.on("data", (chunk) => {
            buffer += chunk;
            const frames = buffer.split(/\r?\n\r?\n/);
            buffer = frames.pop() || "";
            for (const frame of frames) {
              const dataLines = frame
                .split(/\r?\n/)
                .filter((line) => line.startsWith("data:"))
                .map((line) => line.slice(5).trim());
              if (!dataLines.length) continue;
              try {
                const payload = JSON.parse(dataLines.join("\n"));
                const decision = incomingMessageDecision(payload);
                if (decision.count > 0) enqueueDecision(decision);
              } catch {}
            }
          });
          res.on("end", scheduleReconnect);
          res.on("error", scheduleReconnect);
        }
      );
      req.on("error", scheduleReconnect);
      req.end();
    } catch {
      scheduleReconnect();
    }
  }

  return {
    setEnabled(next) {
      const flag = Boolean(next);
      if (enabled === flag) return enabled;
      enabled = flag;
      if (enabled) {
        retryCount = 0;
        connect();
      } else {
        clearStream();
        if (flushTimer) {
          clearTimeout(flushTimer);
          flushTimer = null;
        }
        pending.clear();
      }
      return enabled;
    },
    isEnabled() {
      return enabled;
    },
    restart() {
      if (enabled) {
        retryCount = 0;
        connect();
      }
    },
    stop() {
      enabled = false;
      clearStream();
      if (flushTimer) {
        clearTimeout(flushTimer);
        flushTimer = null;
      }
      pending.clear();
    },
  };
}

module.exports = {
  isNotifiableConversation,
  incomingMessageDecision,
  createDesktopMessageNotifier,
};
