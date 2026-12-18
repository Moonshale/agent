"use client";

import { createContext, use, type ReactNode } from "react";

import type {
  AttachmentMeta,
  Conversation,
  Message,
  ToolCall,
  Transport,
} from "@/lib/api";

/** 被 interrupt 拦下的工具调用，等用户允许/拒绝。 */
export interface PendingConfirm {
  runId: string;
  conversationId: number;
  calls: ToolCall[];
}

/** 会话与对话的状态，由 controller 提供、子组件只读订阅。 */
export interface ChatState {
  conversations: Conversation[];
  activeId: number | null;
  /** 当前会话标题，未选中时回落到默认标题。 */
  title: string;
  messages: Message[];
  loading: boolean;
  sending: boolean;
  /** 后台生成当前阶段提示（如“正在查询北京天气…”），正文输出中为空。 */
  statusText: string | null;
  transport: Transport;
  /** 非空表示正在等人工确认，此时生成已暂停。 */
  pendingConfirm: PendingConfirm | null;
}

/** 界面能触发的全部行为，身份稳定，可安全传给 memo 组件。 */
export interface ChatActions {
  select: (id: number) => void;
  create: () => void;
  rename: (id: number, title: string) => void;
  remove: (id: number) => void;
  send: (text: string, attachments?: AttachmentMeta[]) => void;
  /** 重发某条用户消息，追加一轮新问答。 */
  retry: (message: Message) => void;
  stop: () => void;
  /** 允许执行被拦下的工具调用并继续生成。 */
  approve: () => void;
  /** 拒绝执行，模型会收到拒绝结果后继续作答。 */
  reject: () => void;
  setTransport: (transport: Transport) => void;
  openSettings: () => void;
  closeSettings: () => void;
}

/** 派生标志与开关状态，避免订阅原始值。 */
export interface ChatMeta {
  creating: boolean;
  settingsOpen: boolean;
}

export interface ChatContextValue {
  state: ChatState;
  actions: ChatActions;
  meta: ChatMeta;
}

export const ChatContext = createContext<ChatContextValue | null>(null);

export function ChatProvider({
  value,
  children,
}: {
  value: ChatContextValue;
  children: ReactNode;
}) {
  return <ChatContext value={value}>{children}</ChatContext>;
}

export function useChat(): ChatContextValue {
  const context = use(ChatContext);
  if (!context) throw new Error("useChat 必须在 ChatProvider 内使用");
  return context;
}
