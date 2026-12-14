"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { ChatContextValue } from "@/components/chat-context";
import {
  api,
  streamChat,
  type Conversation,
  type Message,
  type StreamHandlers,
  type Transport,
} from "@/lib/api";
import { streamChatGet } from "@/lib/api-sse";
import { streamChatWs } from "@/lib/api-ws";

const TRANSPORT_STORAGE_KEY = "agent.transport.v1";
const DEFAULT_TITLE = "知识库问答";
const EMPTY_CONVERSATIONS: Conversation[] = [];

let cachedTransport: Transport | null = null;

/** 只读一次 localStorage，之后走模块级缓存。 */
function readTransport(): Transport {
  if (cachedTransport) return cachedTransport;
  if (typeof window === "undefined") return "post";
  const value = window.localStorage.getItem(TRANSPORT_STORAGE_KEY);
  cachedTransport = value === "get" || value === "ws" ? value : "post";
  return cachedTransport;
}

/**
 * 会话列表 + 流式问答的唯一状态来源。
 *
 * 所有动作都用 ref 读取最新状态、以空依赖缓存，保证传给 memo 子组件的
 * 回调身份稳定；状态本身按 state / actions / meta 切片放进 context。
 */
export function useChatController(): ChatContextValue {
  const queryClient = useQueryClient();
  const [activeId, setActiveId] = useState<number | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [sending, setSending] = useState(false);
  const [loading, setLoading] = useState(false);
  const [transport, setTransport] = useState<Transport>(readTransport);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const abortRef = useRef<(() => void) | null>(null);
  const selectionRef = useRef(0);
  const latestRef = useRef({ activeId, sending, loading });

  useEffect(() => {
    latestRef.current = { activeId, sending, loading };
  }, [activeId, sending, loading]);

  useEffect(() => {
    window.localStorage.setItem(TRANSPORT_STORAGE_KEY, transport);
  }, [transport]);

  const conversationsQuery = useQuery({
    queryKey: ["conversations"],
    queryFn: api.listConversations,
  });
  const conversations = conversationsQuery.data ?? EMPTY_CONVERSATIONS;

  const stop = useCallback(() => {
    abortRef.current?.();
    abortRef.current = null;
    setSending(false);
  }, []);

  const select = useCallback(async (id: number) => {
    const { activeId: currentId, loading: isLoading } = latestRef.current;
    if (id === currentId && !isLoading) return;

    abortRef.current?.();
    abortRef.current = null;
    selectionRef.current += 1;
    const token = selectionRef.current;
    latestRef.current = { ...latestRef.current, activeId: id };
    setSending(false);
    setActiveId(id);
    setMessages([]);
    setLoading(true);

    try {
      const detail = await api.getConversation(id);
      if (selectionRef.current === token) setMessages(detail.messages);
    } catch (error) {
      if (selectionRef.current === token) {
        setMessages([
          {
            id: -1,
            role: "assistant",
            content: `加载会话失败：${error instanceof Error ? error.message : "未知错误"}`,
            sources: null,
            created_at: new Date().toISOString(),
          },
        ]);
      }
    } finally {
      if (selectionRef.current === token) setLoading(false);
    }
  }, []);

  const createMutation = useMutation({
    mutationFn: api.createConversation,
    onSuccess: (conversation) => {
      abortRef.current?.();
      abortRef.current = null;
      selectionRef.current += 1;
      latestRef.current = { ...latestRef.current, activeId: conversation.id };
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
      setSending(false);
      setActiveId(conversation.id);
      setMessages([]);
      setLoading(false);
    },
  });

  const renameMutation = useMutation({
    mutationFn: ({ id, title }: { id: number; title: string }) =>
      api.renameConversation(id, title),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: api.deleteConversation,
    onSuccess: (_data, id) => {
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
      if (id !== latestRef.current.activeId) return;
      abortRef.current?.();
      abortRef.current = null;
      selectionRef.current += 1;
      latestRef.current = { ...latestRef.current, activeId: null };
      setSending(false);
      setActiveId(null);
      setMessages([]);
      setLoading(false);
    },
  });

  const updateAssistant = useCallback(
    (id: number, update: (message: Message) => Message) => {
      setMessages((prev) =>
        prev.map((message) => (message.id === id ? update(message) : message)),
      );
    },
    [],
  );

  const send = useCallback(
    async (text: string) => {
      if (latestRef.current.sending) return;

      const conversationId = latestRef.current.activeId;
      const now = new Date().toISOString();
      const userId = -Date.now();
      const assistantId = userId - 1;

      setMessages((prev) => [
        ...prev,
        { id: userId, role: "user", content: text, sources: null, created_at: now },
        {
          id: assistantId,
          role: "assistant",
          content: "",
          sources: null,
          created_at: now,
        },
      ]);
      setSending(true);

      const handlers: StreamHandlers = {
        onStart: (data) => {
          if (conversationId === null) {
            setActiveId(data.conversation_id);
            queryClient.invalidateQueries({ queryKey: ["conversations"] });
          }
        },
        onSources: (sources) =>
          updateAssistant(assistantId, (message) => ({ ...message, sources })),
        onDelta: (delta) =>
          updateAssistant(assistantId, (message) => ({
            ...message,
            content: message.content + delta,
          })),
        onError: (detail) =>
          updateAssistant(assistantId, (message) => ({
            ...message,
            content: message.content || `出错了：${detail}`,
          })),
      };

      const settle = () => {
        abortRef.current = null;
        setSending(false);
        queryClient.invalidateQueries({ queryKey: ["conversations"] });
      };

      // GET + EventSource / WS + WebSocket：都不走 fetch 读流
      if (transport !== "post") {
        const stream =
          transport === "get"
            ? streamChatGet(
                { message: text, conversation_id: conversationId },
                handlers,
              )
            : streamChatWs(
                { message: text, conversation_id: conversationId },
                handlers,
              );
        abortRef.current = stream.close;

        try {
          await stream.completed;
        } finally {
          if (abortRef.current === stream.close) settle();
        }
        return;
      }

      // POST + fetch：请求体传参，自己解析 SSE
      const controller = new AbortController();
      const cancel = () => controller.abort();
      abortRef.current = cancel;

      try {
        await streamChat(
          { message: text, conversation_id: conversationId },
          handlers,
          controller.signal,
        );
      } catch (error) {
        if (!controller.signal.aborted) {
          const detail = error instanceof Error ? error.message : "请求失败";
          updateAssistant(assistantId, (message) => ({
            ...message,
            content: message.content || `出错了：${detail}`,
          }));
        }
      } finally {
        if (abortRef.current === cancel) settle();
      }
    },
    [queryClient, transport, updateAssistant],
  );

  const { mutate: createConversation, isPending: creating } = createMutation;
  const { mutate: renameConversation } = renameMutation;
  const { mutate: deleteConversation } = deleteMutation;

  const actions = useMemo(
    () => ({
      select,
      create: () => createConversation(),
      rename: (id: number, title: string) => renameConversation({ id, title }),
      remove: (id: number) => deleteConversation(id),
      send,
      stop,
      setTransport,
      openSettings: () => setSettingsOpen(true),
      closeSettings: () => setSettingsOpen(false),
    }),
    [
      createConversation,
      deleteConversation,
      renameConversation,
      select,
      send,
      stop,
    ],
  );

  const title = useMemo(
    () => conversations.find((conversation) => conversation.id === activeId)?.title ?? DEFAULT_TITLE,
    [conversations, activeId],
  );

  const state = useMemo(
    () => ({ conversations, activeId, title, messages, loading, sending, transport }),
    [conversations, activeId, title, messages, loading, sending, transport],
  );

  const meta = useMemo(() => ({ creating, settingsOpen }), [creating, settingsOpen]);

  return useMemo(() => ({ state, actions, meta }), [state, actions, meta]);
}
