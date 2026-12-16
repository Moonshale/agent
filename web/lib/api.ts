import { friendlyErrorMessage, friendlyHttpError, toRequestError } from "./errors";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8000";

const TOKEN_KEY = "agent.token.v1";

/** 读取本地登录令牌；SSR 阶段返回 null。 */
export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  window.localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  window.localStorage.removeItem(TOKEN_KEY);
}

/** 已登录用户信息，与后端 UserOut 一致。 */
export interface User {
  id: string;
  username: string;
  phone: string | null;
  created_at: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
}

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
  /** 非空表示这是某会话派生出的子会话。 */
  parent_id: number | null;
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
  /** 长期记忆开关：开启后每轮结束异步抽取、提问时向量召回。 */
  long_term_memory_enabled: boolean;
  /** 每次提问最多注入多少条长期记忆。 */
  memory_recall_top_k: number;
  /** 召回相似度门槛（0-1）。 */
  memory_min_score: number;
}

/** 一条长期记忆，与后端 MemoryOut 一致。 */
export interface MemoryItem {
  id: number;
  kind: "fact" | "preference" | "profile" | "decision" | string;
  content: string;
  importance: number;
  status: string;
  source_conversation_id: number | null;
  created_at: string;
}

function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...authHeaders(), ...init?.headers },
    });
  } catch (error) {
    throw toRequestError(error);
  }

  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = friendlyHttpError(response.status, body?.detail);
    if (response.status === 401) {
      // 令牌过期或未登录：清掉本地登录态；登录/注册页自身的 401 交给表单提示
      clearToken();
      const { pathname } = window.location;
      if (!pathname.startsWith("/login") && !pathname.startsWith("/register")) {
        window.location.href = "/login";
      }
    }
    throw new Error(detail);
  }

  return response.status === 204 ? (undefined as T) : response.json();
}

export const api = {
  register: (username: string, password: string) =>
    request<AuthResponse>("/api/v1/auth/register", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  login: (username: string, password: string) =>
    request<AuthResponse>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  me: () => request<User>("/api/v1/auth/me"),
  listConversations: () => request<Conversation[]>("/api/v1/conversations"),
  createConversation: (input?: { title?: string; parent_id?: number }) =>
    request<Conversation>("/api/v1/conversations", {
      method: "POST",
      body: JSON.stringify(input ?? {}),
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
  /** 该会话是否还停在人工确认上；刷新页面后用它回显确认卡片。 */
  getPendingConfirm: (id: number) =>
    request<PendingConfirmPayload | null>(
      `/api/v1/chat/pending?conversation_id=${id}`,
    ),
  getSettings: () => request<AppSettings>("/api/v1/settings"),
  updateSettings: (settings: AppSettings) =>
    request<AppSettings>("/api/v1/settings", {
      method: "PUT",
      body: JSON.stringify(settings),
    }),
  listMemories: () => request<MemoryItem[]>("/api/v1/memories"),
  deleteMemory: (id: number) =>
    request<void>(`/api/v1/memories/${id}`, { method: "DELETE" }),
  clearMemories: () => request<void>("/api/v1/memories", { method: "DELETE" }),
};

export interface StreamHandlers {
  onStart?: (data: { conversation_id: number; title: string }) => void;
  onSources?: (sources: Source[]) => void;
  onDelta?: (text: string) => void;
  /** 模型请求人工确认，本轮流到此结束，需调用 resumeChat 继续。 */
  onInterrupt?: (data: PendingConfirmPayload) => void;
  onDone?: (data: { conversation_id: number; sources: Source[] }) => void;
  onError?: (message: string) => void;
}

/** 待确认的工具调用，与后端 interrupt 载荷一致。 */
export interface ToolCall {
  id: string;
  name: string;
  args: Record<string, unknown>;
}

/** interrupt 载荷：被拦下的动作与工具调用。 */
export interface PendingConfirmPayload {
  action: string;
  calls: ToolCall[];
}

/** 调后端 SSE 接口；事件：start → sources → delta* → done（出错为 error）。 */
export async function streamChat(
  body: { message: string; conversation_id: number | null },
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/v1/chat/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        ...authHeaders(),
      },
      body: JSON.stringify(body),
      signal,
    });
  } catch (error) {
    throw toRequestError(error);
  }

  await readEventStream(response, handlers);
}

/** 人工确认后继续被暂停的一轮；无论 transport 是什么，续跑都走 POST SSE。 */
export async function resumeChat(
  body: { conversation_id: number; approved: boolean },
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/v1/chat/resume`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        ...authHeaders(),
      },
      body: JSON.stringify(body),
      signal,
    });
  } catch (error) {
    throw toRequestError(error);
  }

  await readEventStream(response, handlers);
}

async function readEventStream(
  response: Response,
  handlers: StreamHandlers,
): Promise<void> {
  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => null);
    throw new Error(friendlyHttpError(response.status, body?.detail));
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
    case "interrupt":
      handlers.onInterrupt?.({
        action: data.action ?? "tool_confirm",
        calls: data.calls ?? [],
      });
      break;
    case "done":
      handlers.onDone?.(data);
      break;
    case "error":
      handlers.onError?.(
        friendlyErrorMessage(data.message, "生成失败，请稍后重试"),
      );
      break;
  }
}
