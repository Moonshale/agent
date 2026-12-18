"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { ChatContextValue, PendingConfirm } from "@/components/chat-context";
import {
  api,
  cancelChatRun,
  createChatRun,
  resumeChatRun,
  subscribeChatRun,
  type AttachmentMeta,
  type ChatRun,
  type Conversation,
  type Message,
  type Transport,
} from "@/lib/api";
import { friendlyErrorMessage } from "@/lib/errors";

const TRANSPORT_STORAGE_KEY = "agent.transport.v1";
const DEFAULT_TITLE = "知识库问答";
const EMPTY_CONVERSATIONS: Conversation[] = [];
const ACTIVE_RUN_STATUSES = new Set(["running", "waiting_confirm"]);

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
 * 会话列表 + 后台任务订阅的唯一状态来源。
 *
 * 生成任务由后端在后台线程执行并事件落库：切会话/刷新只断开本地订阅，
 * 任务不会取消；切回时用会话详情的 active_run 恢复部分回答、确认卡片与续订。
 * 所有动作都用 ref 读取最新状态、以空依赖缓存，保证传给 memo 子组件的
 * 回调身份稳定；状态本身按 state / actions / meta 切片放进 context。
 */
export function useChatController(): ChatContextValue {
  const queryClient = useQueryClient();
  const [activeId, setActiveId] = useState<number | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [sending, setSending] = useState(false);
  /** 后台任务当前阶段提示（工具执行/整理结果），用于在长时间无增量时显示进度。 */
  const [statusText, setStatusText] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [transport, setTransport] = useState<Transport>(readTransport);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [pendingConfirm, setPendingConfirm] = useState<PendingConfirm | null>(null);

  /** 只断开当前本地事件订阅，不取消后端任务。 */
  const abortRef = useRef<(() => void) | null>(null);
  /** 当前正在订阅的后端任务，供停止按钮取消。 */
  const activeRunRef = useRef<{ runId: string; conversationId: number } | null>(null);
  const selectionRef = useRef(0);
  const pendingRef = useRef<PendingConfirm | null>(null);
  const latestRef = useRef({ activeId, sending, loading });

  useEffect(() => {
    latestRef.current = { activeId, sending, loading };
  }, [activeId, sending, loading]);

  useEffect(() => {
    window.localStorage.setItem(TRANSPORT_STORAGE_KEY, transport);
  }, [transport]);

  useEffect(
    () => () => {
      abortRef.current?.();
    },
    [],
  );

  const conversationsQuery = useQuery({
    queryKey: ["conversations"],
    queryFn: api.listConversations,
  });
  const conversations = conversationsQuery.data ?? EMPTY_CONVERSATIONS;

  /** 待确认状态同时写进 ref，供身份稳定的回调读取最新值。 */
  const setPending = useCallback((value: PendingConfirm | null) => {
    pendingRef.current = value;
    setPendingConfirm(value);
  }, []);

  const updateAssistant = useCallback(
    (id: number, update: (message: Message) => Message) => {
      setMessages((prev) =>
        prev.map((message) => (message.id === id ? update(message) : message)),
      );
    },
    [],
  );

  /** 解除本地订阅（切会话/删除会话时用），后端任务继续执行。 */
  const detachSubscription = useCallback(() => {
    abortRef.current?.();
    abortRef.current = null;
    activeRunRef.current = null;
  }, []);

  /** 订阅 run 的后续事件；token 不匹配（已切走/已停止）时忽略所有回调。 */
  const attachRun = useCallback(
    async (run: ChatRun, assistantId: number, afterSeq: number, token: number) => {
      const controller = new AbortController();
      const cancel = () => controller.abort();
      abortRef.current = cancel;
      activeRunRef.current = {
        runId: run.run_id,
        conversationId: run.conversation_id,
      };
      const isCurrent = () =>
        selectionRef.current === token && abortRef.current === cancel;

      try {
        await subscribeChatRun(
          run.run_id,
          afterSeq,
          {
            onSources: (sources) => {
              if (!isCurrent()) return;
              updateAssistant(assistantId, (message) => ({ ...message, sources }));
            },
            onStatus: (text) => {
              if (!isCurrent()) return;
              setStatusText(text || null);
            },
            onDelta: (delta) => {
              if (!isCurrent()) return;
              setStatusText(null);
              updateAssistant(assistantId, (message) => ({
                ...message,
                content: message.content + delta,
              }));
            },
            onInterrupt: (data) => {
              if (!isCurrent()) return;
              setStatusText(null);
              setPending({
                runId: run.run_id,
                conversationId: run.conversation_id,
                calls: data.calls,
              });
              setSending(false);
              // 模型要求确认：丢掉还没内容的占位消息
              setMessages((prev) =>
                prev.filter(
                  (message) =>
                    message.id !== assistantId || message.content.length > 0,
                ),
              );
            },
            onDone: () => {
              if (!isCurrent()) return;
              setStatusText(null);
              setSending(false);
              setPending(null);
            },
            onError: (detail) => {
              if (!isCurrent()) return;
              setStatusText(null);
              updateAssistant(assistantId, (message) => ({
                ...message,
                content: message.content || `出错了：${detail}`,
              }));
              setSending(false);
            },
            onCancelled: () => {
              if (!isCurrent()) return;
              setStatusText(null);
              setSending(false);
            },
          },
          controller.signal,
        );
      } catch (error) {
        if (!controller.signal.aborted && isCurrent()) {
          setStatusText(null);
          const detail = friendlyErrorMessage(error, "请求失败，请稍后重试");
          updateAssistant(assistantId, (message) => ({
            ...message,
            content: message.content || `出错了：${detail}`,
          }));
        }
      } finally {
        if (abortRef.current === cancel) {
          abortRef.current = null;
          activeRunRef.current = null;
          if (selectionRef.current === token) {
            setStatusText(null);
            setSending(false);
            queryClient.invalidateQueries({ queryKey: ["conversations"] });
          }
        }
      }
    },
    [queryClient, setPending, updateAssistant],
  );

  const stop = useCallback(() => {
    const run = activeRunRef.current;
    detachSubscription();
    selectionRef.current += 1;
    setSending(false);
    setStatusText(null);
    setPending(null);
    if (run) {
      void cancelChatRun(run.runId)
        .catch(() => null)
        .finally(() => {
          queryClient.invalidateQueries({ queryKey: ["conversations"] });
        });
    }
  }, [detachSubscription, queryClient, setPending]);

  const select = useCallback(
    async (id: number) => {
      const { activeId: currentId, loading: isLoading } = latestRef.current;
      if (id === currentId && !isLoading) return;

      // 切走只断开本地订阅，后端任务继续执行
      detachSubscription();
      const token = ++selectionRef.current;
      latestRef.current = { ...latestRef.current, activeId: id };
      setSending(false);
      setStatusText(null);
      setPending(null);
      setActiveId(id);
      setMessages([]);
      setLoading(true);

      try {
        const detail = await api.getConversation(id);
        if (selectionRef.current !== token) return;

        const nextMessages = [...detail.messages];
        let pending: PendingConfirm | null = null;
        let assistantId: number | null = null;
        const active = detail.active_run;
        if (active && ACTIVE_RUN_STATUSES.has(active.status)) {
          const partial = active.partial_answer ?? "";
          if (active.status === "running" || partial.length > 0) {
            assistantId = -Date.now();
            nextMessages.push({
              id: assistantId,
              role: "assistant",
              content: partial,
              sources: active.sources ?? null,
              created_at: new Date().toISOString(),
            });
          }
          if (active.status === "waiting_confirm") {
            pending = {
              runId: active.run_id,
              conversationId: active.conversation_id,
              calls: active.pending?.calls ?? [],
            };
          }
        }

        setMessages(nextMessages);
        setPending(pending);

        if (active && active.status === "running" && assistantId !== null) {
          setSending(true);
          setStatusText(active.status_text ?? null);
          // 先用 active_run 快照恢复部分回答，再从 last_seq 之后续订
          void attachRun(active, assistantId, active.last_seq, token);
        }
      } catch (error) {
        if (selectionRef.current === token) {
          setMessages([
            {
              id: -1,
              role: "assistant",
              content: `加载会话失败：${friendlyErrorMessage(error, "请稍后重试")}`,
              sources: null,
              created_at: new Date().toISOString(),
            },
          ]);
        }
      } finally {
        if (selectionRef.current === token) setLoading(false);
      }
    },
    [attachRun, detachSubscription, setPending],
  );

  const createMutation = useMutation({
    mutationFn: api.createConversation,
    onSuccess: (conversation) => {
      detachSubscription();
      selectionRef.current += 1;
      latestRef.current = { ...latestRef.current, activeId: conversation.id };
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
      setSending(false);
      setStatusText(null);
      setPending(null);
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
      detachSubscription();
      selectionRef.current += 1;
      latestRef.current = { ...latestRef.current, activeId: null };
      setSending(false);
      setStatusText(null);
      setPending(null);
      setActiveId(null);
      setMessages([]);
      setLoading(false);
    },
  });

  /** 允许/拒绝后继续同一个 run，事件 seq 接着递增，可再次停在确认上。 */
  const runResume = useCallback(
    async (approved: boolean) => {
      const pending = pendingRef.current;
      if (!pending || latestRef.current.sending) return;

      const { runId } = pending;
      const token = selectionRef.current;
      setPending(null);
      setStatusText(null);
      setSending(true);

      let run: ChatRun;
      try {
        run = await resumeChatRun(runId, approved);
      } catch (error) {
        if (selectionRef.current !== token) return;
        const detail = friendlyErrorMessage(error, "请求失败，请稍后重试");
        setSending(false);
        setMessages((prev) => [
          ...prev,
          {
            id: -Date.now(),
            role: "assistant",
            content: `出错了：${detail}`,
            sources: null,
            created_at: new Date().toISOString(),
          },
        ]);
        return;
      }
      if (selectionRef.current !== token) return;

      const content = run.partial_answer ?? "";
      const assistantId = -Date.now();
      if (run.status === "running" || content.length > 0) {
        setMessages((prev) => [
          ...prev,
          {
            id: assistantId,
            role: "assistant",
            content,
            sources: run.sources ?? null,
            created_at: new Date().toISOString(),
          },
        ]);
      }

      // 返回时任务可能已经再次暂停或结束，直接按快照落地，避免漏事件
      if (run.status === "waiting_confirm") {
        if (run.pending) {
          setPending({
            runId: run.run_id,
            conversationId: run.conversation_id,
            calls: run.pending.calls,
          });
        }
        setSending(false);
        return;
      }
      if (run.status === "failed") {
        updateAssistant(assistantId, (message) => ({
          ...message,
          content: message.content || `出错了：${run.error ?? "生成失败，请稍后重试"}`,
        }));
        setSending(false);
        queryClient.invalidateQueries({ queryKey: ["conversations"] });
        return;
      }
      if (run.status === "done" || run.status === "cancelled") {
        setSending(false);
        queryClient.invalidateQueries({ queryKey: ["conversations"] });
        return;
      }

      setStatusText(run.status_text ?? null);
      void attachRun(run, assistantId, run.last_seq, token);
    },
    [attachRun, queryClient, setPending, updateAssistant],
  );

  const send = useCallback(
    async (text: string, attachments: AttachmentMeta[] = []) => {
      if (latestRef.current.sending || pendingRef.current) return;
      if (!text.trim() && attachments.length === 0) return;

      const conversationId = latestRef.current.activeId;
      const token = selectionRef.current;
      const now = new Date().toISOString();
      const userId = -Date.now();
      const assistantId = userId - 1;
      const body = {
        message: text,
        conversation_id: conversationId,
        attachment_ids: attachments.map((item) => item.id),
      };

      setMessages((prev) => [
        ...prev,
        {
          id: userId,
          role: "user",
          content: text,
          sources: null,
          attachments: attachments.length ? attachments : null,
          created_at: now,
        },
        {
          id: assistantId,
          role: "assistant",
          content: "",
          sources: null,
          created_at: now,
        },
      ]);
      setSending(true);
      setStatusText(null);

      let run: ChatRun;
      try {
        run = await createChatRun(body);
      } catch (error) {
        if (selectionRef.current !== token) return;
        const detail = friendlyErrorMessage(error, "请求失败，请稍后重试");
        setSending(false);
        updateAssistant(assistantId, (message) => ({
          ...message,
          content: message.content || `出错了：${detail}`,
        }));
        return;
      }
      if (selectionRef.current !== token) return;

      if (conversationId === null) {
        latestRef.current = { ...latestRef.current, activeId: run.conversation_id };
        setActiveId(run.conversation_id);
      }
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
      // 新任务从 seq 0 回放，事件与首轮完全一致
      void attachRun(run, assistantId, 0, token);
    },
    [attachRun, queryClient, updateAssistant],
  );

  /** 重试：把同一条用户消息再发一次，新增一轮问答，不覆盖原答案。 */
  const retry = useCallback(
    (message: Message) => {
      const { sending: isSending, loading: isLoading } = latestRef.current;
      if (isSending || isLoading || pendingRef.current) return;
      void send(message.content, message.attachments ?? []);
    },
    [send],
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
      retry,
      stop,
      approve: () => void runResume(true),
      reject: () => void runResume(false),
      setTransport,
      openSettings: () => setSettingsOpen(true),
      closeSettings: () => setSettingsOpen(false),
    }),
    [
      createConversation,
      deleteConversation,
      renameConversation,
      retry,
      runResume,
      select,
      send,
      stop,
    ],
  );

  const title = useMemo(
    () =>
      conversations.find((conversation) => conversation.id === activeId)?.title ??
      DEFAULT_TITLE,
    [conversations, activeId],
  );

  const state = useMemo(
    () => ({
      conversations,
      activeId,
      title,
      messages,
      loading,
      sending,
      statusText,
      transport,
      pendingConfirm,
    }),
    [
      conversations,
      activeId,
      title,
      messages,
      loading,
      sending,
      statusText,
      transport,
      pendingConfirm,
    ],
  );

  const meta = useMemo(() => ({ creating, settingsOpen }), [creating, settingsOpen]);

  return useMemo(() => ({ state, actions, meta }), [state, actions, meta]);
}
