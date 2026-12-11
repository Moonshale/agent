export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8000";

export type Role = "user" | "assistant";

/** 流式问答的三种传输方式：POST SSE / GET SSE / WebSocket。 */
export type Transport = "post" | "get" | "ws";

export interface Source {
  rank: number;
  title: string;
  category: string;
  chunk: string;
  score: number | null;
  text: string;
}

export interface Message {
  id: number;
  role: Role;
  content: string;
  sources: Source[] | null;
  created_at: string;
}

export interface Conversation {
  id: number;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
}

/** 会话记忆模式，与后端 MemoryMode 一致。 */
export type MemoryMode = "window" | "token" | "summary" | "summary_buffer";

export interface AppSettings {
  memory_mode: MemoryMode;
  memory_window_messages: number;
  memory_max_tokens: number;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });

  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail =
      typeof body?.detail === "string" ? body.detail : `请求失败（${response.status}）`;
    throw new Error(detail);
  }

  return response.status === 204 ? (undefined as T) : response.json();
}

export const api = {
  listConversations: () => request<Conversation[]>("/api/v1/conversations"),
  createConversation: () =>
    request<Conversation>("/api/v1/conversations", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  getConversation: (id: number) =>
    request<ConversationDetail>(`/api/v1/conversations/${id}`),
  renameConversation: (id: number, title: string) =>
    request<Conversation>(`/api/v1/conversations/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  deleteConversation: (id: number) =>
    request<void>(`/api/v1/conversations/${id}`, { method: "DELETE" }),
  getSettings: () => request<AppSettings>("/api/v1/settings"),
  updateSettings: (settings: AppSettings) =>
    request<AppSettings>("/api/v1/settings", {
      method: "PUT",
      body: JSON.stringify(settings),
    }),
};

export interface StreamHandlers {
  onStart?: (data: { conversation_id: number; title: string }) => void;
  onSources?: (sources: Source[]) => void;
  onDelta?: (text: string) => void;
  onDone?: (data: { conversation_id: number; sources: Source[] }) => void;
  onError?: (message: string) => void;
}

/** 调后端 SSE 接口；事件：start → sources → delta* → done（出错为 error）。 */
export async function streamChat(
  body: { message: string; conversation_id: number | null },
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${API_BASE}/api/v1/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify(body),
    signal,
  });

  if (!response.ok || !response.body) {
    const detail = await response.json().catch(() => null);
    throw new Error(
      typeof detail?.detail === "string"
        ? detail.detail
        : `请求失败（${response.status}）`,
    );
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      dispatchEvent(buffer.slice(0, boundary), handlers);
      buffer = buffer.slice(boundary + 2);
      boundary = buffer.indexOf("\n\n");
    }
  }
}

function dispatchEvent(raw: string, handlers: StreamHandlers) {
  let event = "message";
  const dataLines: string[] = [];

  for (const line of raw.split("\n")) {
    if (line.startsWith("event:")) {
      event = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trim());
    }
  }

  if (dataLines.length === 0) return;

  const data = JSON.parse(dataLines.join("\n"));
  switch (event) {
    case "start":
      handlers.onStart?.(data);
      break;
    case "sources":
      handlers.onSources?.(data.sources ?? []);
      break;
    case "delta":
      handlers.onDelta?.(data.text ?? "");
      break;
    case "done":
      handlers.onDone?.(data);
      break;
    case "error":
      handlers.onError?.(data.message ?? "生成失败");
      break;
  }
}
