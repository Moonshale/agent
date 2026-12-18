import { friendlyErrorMessage, friendlyHttpError, toRequestError } from "./errors";

// 默认同源走 Next rewrites 代理；需要直连后端时再设置 NEXT_PUBLIC_API_BASE
export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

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

export interface AttachmentMeta {
  id: number;
  kind: "image" | "file" | string;
  filename: string;
  mime: string;
  size: number;
  width: number | null;
  height: number | null;
  page_count: number | null;
  has_text?: boolean;
  has_page_images?: boolean;
}

/** 上传接口返回值：附件元信息 + 服务端抽取的文本预览。 */
export interface UploadResult extends AttachmentMeta {
  text_preview: string | null;
}

export interface Message {
  id: number;
  role: Role;
  content: string;
  sources: Source[] | null;
  attachments?: AttachmentMeta[] | null;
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
  /** 该会话当前进行中的后台任务（生成中或等待确认），没有则为 null。 */
  active_run?: ChatRun | null;
}

/** 后台生成任务，与后端 ChatRunOut 一致。 */
export interface ChatRun {
  run_id: string;
  conversation_id: number;
  /** running | waiting_confirm | done | failed | cancelled */
  status: string;
  /** initial | resume */
  phase: string;
  partial_answer: string;
  sources: Source[] | null;
  pending: PendingConfirmPayload | null;
  error: string | null;
  /** 当前阶段进度提示（工具执行/整理结果中），正文恢复输出后为空。 */
  status_text?: string | null;
  last_seq: number;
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

/** 上传图片或文档（multipart），成功后拿到附件 id 用于发送消息。 */
export async function uploadAttachment(file: File): Promise<UploadResult> {
  const form = new FormData();
  form.append("file", file);
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/v1/files/upload`, {
      method: "POST",
      headers: authHeaders(),
      body: form,
    });
  } catch (error) {
    throw toRequestError(error);
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = friendlyHttpError(response.status, body?.detail);
    if (response.status === 401) clearToken();
    throw new Error(detail);
  }
  return response.json() as Promise<UploadResult>;
}

const attachmentUrls = new Map<number, string>();
const attachmentRequests = new Map<number, Promise<string>>();

/** 带登录态拉取附件内容并转成 blob URL；同一附件在页面内只下载一次。 */
export function getAttachmentUrl(id: number): Promise<string> {
  const cached = attachmentUrls.get(id);
  if (cached) return Promise.resolve(cached);
  const inflight = attachmentRequests.get(id);
  if (inflight) return inflight;

  const task = (async () => {
    let response: Response;
    try {
      response = await fetch(`${API_BASE}/api/v1/files/${id}`, {
        headers: authHeaders(),
      });
    } catch (error) {
      throw toRequestError(error);
    }
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      throw new Error(friendlyHttpError(response.status, body?.detail));
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    attachmentUrls.set(id, url);
    return url;
  })();
  attachmentRequests.set(id, task);
  task.catch(() => attachmentRequests.delete(id));
  return task;
}

/** 在新标签页打开附件（图片预览 / 文档下载由浏览器决定）。 */
export async function openAttachment(id: number): Promise<void> {
  const url = await getAttachmentUrl(id);
  window.open(url, "_blank", "noopener,noreferrer");
}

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
export interface ChatRequestBody {
  message: string;
  conversation_id: number | null;
  attachment_ids?: number[];
}

export async function streamChat(
  body: ChatRequestBody,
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

/** 后台任务事件回调；事件帧里的 data 额外带 seq，用于去重续传。 */
export interface RunEventHandlers {
  onStart?: (data: { conversation_id: number; title: string }) => void;
  onSources?: (sources: Source[]) => void;
  onStatus?: (text: string) => void;
  onDelta?: (text: string) => void;
  onInterrupt?: (data: PendingConfirmPayload) => void;
  onDone?: (data: { conversation_id: number; sources: Source[] }) => void;
  onError?: (message: string) => void;
  onCancelled?: () => void;
}

/** 创建后台生成任务：后端落用户消息后立即返回，生成在后台线程继续。 */
export function createChatRun(body: ChatRequestBody): Promise<ChatRun> {
  return request<ChatRun>("/api/v1/chat/runs", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getChatRun(runId: string): Promise<ChatRun> {
  return request<ChatRun>(`/api/v1/chat/runs/${encodeURIComponent(runId)}`);
}

/** 人工确认后继续同一个 run，返回最新状态供前端从 last_seq 续订。 */
export function resumeChatRun(runId: string, approved: boolean): Promise<ChatRun> {
  return request<ChatRun>(`/api/v1/chat/runs/${encodeURIComponent(runId)}/resume`, {
    method: "POST",
    body: JSON.stringify({ approved }),
  });
}

/** 取消后台任务；取消后后端不再生成，已生成部分保留在 run 上。 */
export function cancelChatRun(runId: string): Promise<ChatRun> {
  return request<ChatRun>(`/api/v1/chat/runs/${encodeURIComponent(runId)}/cancel`, {
    method: "POST",
  });
}

/**
 * 订阅后台任务事件（SSE）：先回放 seq > afterSeq 的历史事件，再等待新事件。
 * 断开连接只结束订阅（由 signal.abort 触发），不会取消后端任务。
 */
export async function subscribeChatRun(
  runId: string,
  afterSeq: number,
  handlers: RunEventHandlers,
  signal?: AbortSignal,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(
      `${API_BASE}/api/v1/chat/runs/${encodeURIComponent(runId)}/events?after_seq=${afterSeq}`,
      {
        headers: { Accept: "text/event-stream", ...authHeaders() },
        signal,
      },
    );
  } catch (error) {
    throw toRequestError(error);
  }

  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => null);
    const detail = friendlyHttpError(response.status, body?.detail);
    if (response.status === 401) clearToken();
    throw new Error(detail);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let lastSeq = afterSeq;

  const handleBlock = (raw: string) => {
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
    if (typeof data.seq === "number") {
      if (data.seq <= lastSeq) return;
      lastSeq = data.seq;
    }
    switch (event) {
      case "start":
        handlers.onStart?.(data);
        break;
      case "sources":
        handlers.onSources?.(data.sources ?? []);
        break;
      case "status":
        handlers.onStatus?.(data.text ?? "");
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
      case "cancelled":
        handlers.onCancelled?.();
        break;
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      handleBlock(buffer.slice(0, boundary));
      buffer = buffer.slice(boundary + 2);
      boundary = buffer.indexOf("\n\n");
    }
  }
}
