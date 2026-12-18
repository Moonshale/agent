import {
  API_BASE,
  getToken,
  type ChatRequestBody,
  type Source,
  type StreamHandlers,
  type ToolCall,
} from "./api";
import { friendlyErrorMessage } from "./errors";

export interface SseStream {
  /** 主动断开连接（相当于 POST 方案的 AbortController）。 */
  close: () => void;
  /** 流结束（done / error / 手动关闭）后 resolve。 */
  completed: Promise<void>;
}

/**
 * GET 版流式问答：参数走查询串，用浏览器原生 EventSource 消费。
 *
 * 与 POST 方案事件类型完全相同，区别只在传输方式：
 * EventSource 只能发 GET、不能带请求体，也不需要手写 SSE 解析。
 */
export function streamChatGet(
  body: ChatRequestBody,
  handlers: StreamHandlers,
): SseStream {
  const params = new URLSearchParams({ message: body.message });
  if (body.conversation_id !== null) {
    params.set("conversation_id", String(body.conversation_id));
  }
  if (body.attachment_ids && body.attachment_ids.length > 0) {
    params.set("attachment_ids", body.attachment_ids.join(","));
  }
  // EventSource 不能自定义请求头，令牌只能放查询参数
  const token = getToken();
  if (token) params.set("token", token);

  const source = new EventSource(
    `${API_BASE}/api/v1/chat/stream?${params.toString()}`,
  );

  let settle = () => {};
  const completed = new Promise<void>((resolve) => {
    settle = resolve;
  });
  let closed = false;

  const close = () => {
    if (closed) return;
    closed = true;
    source.close();
    settle();
  };

  const read = <T,>(event: Event): T | null => {
    const data = (event as MessageEvent).data;
    if (typeof data !== "string" || !data) return null;
    try {
      return JSON.parse(data) as T;
    } catch {
      return null;
    }
  };

  source.addEventListener("start", (event) => {
    const data = read<{ conversation_id: number; title: string }>(event);
    if (data) handlers.onStart?.(data);
  });

  source.addEventListener("sources", (event) => {
    const data = read<{ sources: Source[] }>(event);
    if (data) handlers.onSources?.(data.sources ?? []);
  });

  source.addEventListener("delta", (event) => {
    const data = read<{ text: string }>(event);
    if (data) handlers.onDelta?.(data.text ?? "");
  });

  source.addEventListener("interrupt", (event) => {
    const data = read<{ action?: string; calls?: ToolCall[] }>(event);
    if (data) {
      handlers.onInterrupt?.({
        action: data.action ?? "tool_confirm",
        calls: data.calls ?? [],
      });
    }
    // 本轮已结束，主动关闭避免 EventSource 自动重连重复提问
    close();
  });

  source.addEventListener("done", (event) => {
    const data = read<{ conversation_id: number; sources: Source[] }>(event);
    if (data) handlers.onDone?.(data);
    close();
  });

  // 同名监听同时接收后端 error 事件与连接层错误（后者没有 data）
  source.addEventListener("error", (event) => {
    const data = read<{ message?: string }>(event);
    handlers.onError?.(
      data?.message
        ? friendlyErrorMessage(data.message, "生成失败，请稍后重试")
        : "连接中断，请稍后重试",
    );
    close();
  });

  return { close, completed };
}
