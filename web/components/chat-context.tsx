"use client";

import { createContext, use, type ReactNode } from "react";

import type { Conversation, Message, Transport } from "@/lib/api";

/** 会话与对话的状态，由 controller 提供、子组件只读订阅。 */
export interface ChatState {
  conversations: Conversation[];
  activeId: number | null;
  /** 当前会话标题，未选中时回落到默认标题。 */
  title: string;
  messages: Message[];
  loading: boolean;
  sending: boolean;
  transport: Transport;
}

/** 界面能触发的全部行为，身份稳定，可安全传给 memo 组件。 */
export interface ChatActions {
  select: (id: number) => void;
  create: () => void;
  rename: (id: number, title: string) => void;
  remove: (id: number) => void;
  send: (text: string) => void;
  stop: () => void;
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
