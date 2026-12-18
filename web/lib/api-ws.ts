import {
  API_BASE,
  getToken,
  type ChatRequestBody,
  type Source,
  type StreamHandlers,
  type ToolCall,
} from "./api";
import { friendlyErrorMessage, NETWORK_ERROR_MESSAGE } from "./errors";

// Next rewrites 不代理 WebSocket：同源模式下直连后端（可用 NEXT_PUBLIC_WS_BASE 覆盖）
const WS_BASE =
  process.env.NEXT_PUBLIC_WS_BASE ??
  (API_BASE ? API_BASE.replace(/^http/, "ws") : "ws://127.0.0.1:8000");

export interface WsStream {
  /** 主动断开连接（相当于 POST 方案的 AbortController）。 */
  close: () => void;
  /** 流结束（done / error / 手动关闭）后 resolve。 */
  completed: Promise<void>;
}

/**
 * WebSocket 版流式问答：一次连接问一个问题。
 *
 * 建连后发送一条 JSON，服务端逐条推送 ``{"event": "...", ...}``；
 * 与 SSE 两个方案共用同一套回调，差别只在传输层。
 */
export function streamChatWs(
  body: ChatRequestBody,
  handlers: StreamHandlers,
): WsStream {
  // 浏览器 WebSocket 不能自定义请求头，令牌走查询参数
  const token = getToken();
  const query = token ? `?token=${encodeURIComponent(token)}` : "";
  const socket = new WebSocket(`${WS_BASE}/api/v1/chat/ws${query}`);

  let settle = () => {};
  const completed = new Promise<void>((resolve) => {
    settle = resolve;
  });
  let closed = false;
  let reported = false;

  const close = () => {
    if (closed) return;
    closed = true;
    if (
      socket.readyState === WebSocket.OPEN ||
      socket.readyState === WebSocket.CONNECTING
    ) {
      socket.close();
    }
    settle();
  };

  const fail = (message: string) => {
    if (!reported) {
      reported = true;
      handlers.onError?.(message);
    }
    close();
  };

  socket.addEventListener("open", () => socket.send(JSON.stringify(body)));

  socket.addEventListener("message", (event) => {
    let data: { event?: string } & Record<string, unknown>;
    try {
      data = JSON.parse(event.data);
    } catch {
      return;
    }

    switch (data.event) {
      case "start":
        handlers.onStart?.(
          data as { conversation_id: number; title: string },
        );
        break;
      case "sources":
        handlers.onSources?.((data.sources as Source[]) ?? []);
        break;
      case "delta":
        handlers.onDelta?.((data.text as string) ?? "");
        break;
      case "interrupt":
        handlers.onInterrupt?.({
          action: (data.action as string) ?? "tool_confirm",
          calls: (data.calls as ToolCall[]) ?? [],
        });
        close();
        break;
      case "done":
        handlers.onDone?.(data as { conversation_id: number; sources: Source[] });
        close();
        break;
      case "error":
        fail(
          friendlyErrorMessage(data.message, "生成失败，请稍后重试"),
        );
        break;
    }
  });

  socket.addEventListener("error", () => fail(NETWORK_ERROR_MESSAGE));
  socket.addEventListener("close", () => close());

  return { close, completed };
}
