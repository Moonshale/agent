"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { ChatPanel } from "@/components/chat-panel";
import { SettingsDialog } from "@/components/settings-dialog";
import { Sidebar } from "@/components/sidebar";
import {
  api,
  streamChat,
  type Message,
  type StreamHandlers,
  type Transport,
} from "@/lib/api";
import { streamChatGet } from "@/lib/api-sse";
import { streamChatWs } from "@/lib/api-ws";

const TRANSPORT_STORAGE_KEY = "agent.transport";

function readStoredTransport(): Transport {
  if (typeof window === "undefined") return "post";
  const value = window.localStorage.getItem(TRANSPORT_STORAGE_KEY);
  return value === "get" || value === "ws" ? value : "post";
}

export default function Home() {
  const queryClient = useQueryClient();
  const [activeId, setActiveId] = useState<number | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [sending, setSending] = useState(false);
  const [loading, setLoading] = useState(false);
  const [transport, setTransport] = useState<Transport>(readStoredTransport);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const abortRef = useRef<(() => void) | null>(null);
  const selectionRef = useRef(0);

  useEffect(() => {
    window.localStorage.setItem(TRANSPORT_STORAGE_KEY, transport);
  }, [transport]);

  const conversationsQuery = useQuery({
    queryKey: ["conversations"],
    queryFn: api.listConversations,
  });
  const conversations = conversationsQuery.data ?? [];

  const stopStreaming = () => {
    abortRef.current?.();
    abortRef.current = null;
    setSending(false);
  };

  const selectConversation = async (id: number) => {
    if (id === activeId && !loading) return;
    stopStreaming();
    selectionRef.current += 1;
    const token = selectionRef.current;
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
  };

  const createMutation = useMutation({
    mutationFn: api.createConversation,
    onSuccess: (conversation) => {
      stopStreaming();
      selectionRef.current += 1;
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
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
      if (id === activeId) {
        stopStreaming();
        selectionRef.current += 1;
        setActiveId(null);
        setMessages([]);
        setLoading(false);
      }
    },
  });

  const updateAssistant = (
    id: number,
    update: (message: Message) => Message,
  ) => {
    setMessages((prev) =>
      prev.map((message) => (message.id === id ? update(message) : message)),
    );
  };

  const send = async (text: string) => {
    if (sending) return;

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

    const conversationId = activeId;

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
        if (abortRef.current === stream.close) {
          abortRef.current = null;
          setSending(false);
          queryClient.invalidateQueries({ queryKey: ["conversations"] });
        }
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
      if (abortRef.current === cancel) {
        abortRef.current = null;
        setSending(false);
        queryClient.invalidateQueries({ queryKey: ["conversations"] });
      }
    }
  };

  const activeTitle =
    conversations.find((conversation) => conversation.id === activeId)?.title ??
    "知识库问答";

  return (
    <div className="flex h-screen overflow-hidden">
      <Sidebar
        conversations={conversations}
        activeId={activeId}
        creating={createMutation.isPending}
        onSelect={selectConversation}
        onCreate={() => createMutation.mutate()}
        onRename={(id, title) => renameMutation.mutate({ id, title })}
        onDelete={(id) => deleteMutation.mutate(id)}
        onOpenSettings={() => setSettingsOpen(true)}
      />
      <ChatPanel
        title={activeTitle}
        messages={messages}
        sending={sending}
        loading={loading}
        onSend={send}
        onStop={stopStreaming}
      />
      <SettingsDialog
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        transport={transport}
        onTransportChange={setTransport}
      />
    </div>
  );
}
