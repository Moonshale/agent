"use client";

import { useQueryClient } from "@tanstack/react-query";
import { ArrowUp, Square } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { ConfirmCard } from "@/components/confirm-card";
import { MessageList } from "@/components/message-list";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import {
  api,
  resumeChat,
  streamChat,
  type Message,
  type PendingConfirmPayload,
  type Source,
  type StreamHandlers,
} from "@/lib/api";
import { friendlyErrorMessage } from "@/lib/errors";

/** 打开子会话所需的最小信息：父会话、可选的历史会话、可选草稿。 */
export interface SubChatRequest {
  parentId: number;
  /** 打开已存在的子会话时带上；右键新建时为空。 */
  conversation: { id: number; title: string } | null;
  /** 右键选中文本带过来的草稿。 */
  draft: string;
}

interface SubChatDialogProps {
  request: SubChatRequest | null;
  onClose: () => void;
}

/**
 * 子会话浮层：与主对话完全独立的会话流，关闭后从右上角图标可再次打开。
 */
export function SubChatDialog({ request, onClose }: SubChatDialogProps) {
  return (
    <Dialog
      open={request !== null}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent className="flex h-[min(620px,80vh)] w-[min(680px,92vw)] max-w-none flex-col gap-0 overflow-hidden rounded-[24px] p-0">
        <DialogHeader className="shrink-0 border-b border-hairline px-6 py-4">
          <DialogTitle className="text-[14px] font-semibold text-ink">
            {request?.conversation?.title ?? "新建子会话"}
          </DialogTitle>
        </DialogHeader>
        {request ? (
          <SubChat
            key={request.conversation?.id ?? `draft-${request.draft}`}
            request={request}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

function SubChat({ request }: { request: SubChatRequest }) {
  const queryClient = useQueryClient();
  const [conversationId, setConversationId] = useState<number | null>(
    request.conversation?.id ?? null,
  );
  const [messages, setMessages] = useState<Message[]>([]);
  const [text, setText] = useState(request.draft);
  const [loading, setLoading] = useState(request.conversation !== null);
  const [sending, setSending] = useState(false);
  const [pending, setPending] = useState<PendingConfirmPayload | null>(null);

  const abortRef = useRef<(() => void) | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // 打开已有子会话：拉历史消息，并补回挂起的确认（确认那轮不落消息）。
  useEffect(() => {
    const existing = request.conversation;
    if (existing === null) return;

    let cancelled = false;
    void Promise.all([
      api.getConversation(existing.id),
      api.getPendingConfirm(existing.id).catch(() => null),
    ])
      .then(([detail, pendingConfirm]) => {
        if (cancelled) return;
        setMessages(detail.messages);
        setPending(pendingConfirm);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setMessages([
          {
            id: -1,
            role: "assistant",
            content: `加载子会话失败：${friendlyErrorMessage(error, "请稍后重试")}`,
            sources: null,
            created_at: new Date().toISOString(),
          },
        ]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
      abortRef.current?.();
    };
  }, [request.conversation]);

  useEffect(() => {
    const element = scrollRef.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [messages]);

  const updateAssistant = useCallback((id: number, patch: Partial<Message>) => {
    setMessages((prev) =>
      prev.map((message) => (message.id === id ? { ...message, ...patch } : message)),
    );
  }, []);

  const appendDelta = useCallback((id: number, delta: string) => {
    setMessages((prev) =>
      prev.map((message) =>
        message.id === id ? { ...message, content: message.content + delta } : message,
      ),
    );
  }, []);

  const handlersFor = useCallback(
    (assistantId: number): StreamHandlers => ({
      onSources: (sources: Source[]) => updateAssistant(assistantId, { sources }),
      onDelta: (delta) => appendDelta(assistantId, delta),
      onInterrupt: (data) => {
        setPending(data);
        // 还没产出正文的占位直接丢掉，避免留下空气泡
        setMessages((prev) =>
          prev.filter((message) => message.id !== assistantId || message.content.length > 0),
        );
      },
      onError: (detail) =>
        setMessages((prev) =>
          prev.map((message) =>
            message.id === assistantId
              ? { ...message, content: message.content || `出错了：${detail}` }
              : message,
          ),
        ),
    }),
    [appendDelta, updateAssistant],
  );

  const sendText = async (raw: string) => {
    const value = raw.trim();
    if (!value || sending || pending) return;

    const now = new Date().toISOString();
    const userId = -Date.now();
    const assistantId = userId - 1;

    setSending(true);
    setMessages((prev) => [
      ...prev,
      { id: userId, role: "user", content: value, sources: null, created_at: now },
      { id: assistantId, role: "assistant", content: "", sources: null, created_at: now },
    ]);

    const controller = new AbortController();
    const cancel = () => controller.abort();
    abortRef.current = cancel;

    try {
      let targetId = conversationId;
      if (targetId === null) {
        // 先建带 parent_id 的子会话，历史里才能认出归属
        const created = await api.createConversation({
          title: value.slice(0, 30),
          parent_id: request.parentId,
        });
        targetId = created.id;
        setConversationId(created.id);
        queryClient.invalidateQueries({ queryKey: ["conversations"] });
      }

      await streamChat(
        { message: value, conversation_id: targetId },
        handlersFor(assistantId),
        controller.signal,
      );
    } catch (error) {
      if (!controller.signal.aborted) {
        const detail = friendlyErrorMessage(error, "请求失败，请稍后重试");
        updateAssistant(assistantId, { content: `出错了：${detail}` });
      }
    } finally {
      if (abortRef.current === cancel) {
        abortRef.current = null;
        setSending(false);
        queryClient.invalidateQueries({ queryKey: ["conversations"] });
      }
    }
  };

  const send = () => {
    const value = text.trim();
    if (!value) return;
    setText("");
    void sendText(value);
  };

  /** 重试与主会话一致：把同一条用户消息再发一轮，不覆盖原答案。 */
  const retry = (message: Message) => {
    if (sending || pending) return;
    void sendText(message.content);
  };

  const decide = async (approved: boolean) => {
    if (!pending || conversationId === null || sending) return;

    setPending(null);
    const assistantId = -Date.now();
    setSending(true);
    setMessages((prev) => [
      ...prev,
      {
        id: assistantId,
        role: "assistant",
        content: "",
        sources: null,
        created_at: new Date().toISOString(),
      },
    ]);

    const controller = new AbortController();
    const cancel = () => controller.abort();
    abortRef.current = cancel;

    try {
      await resumeChat(
        { conversation_id: conversationId, approved },
        handlersFor(assistantId),
        controller.signal,
      );
    } catch (error) {
      if (!controller.signal.aborted) {
        const detail = friendlyErrorMessage(error, "请求失败，请稍后重试");
        updateAssistant(assistantId, { content: `出错了：${detail}` });
      }
    } finally {
      if (abortRef.current === cancel) {
        abortRef.current = null;
        setSending(false);
        queryClient.invalidateQueries({ queryKey: ["conversations"] });
      }
    }
  };

  const stop = () => {
    abortRef.current?.();
    abortRef.current = null;
    setSending(false);
  };

  return (
    <>
      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
        {loading ? (
          <div className="flex h-full items-center justify-center text-[13px] text-ink-faint">
            加载中…
          </div>
        ) : messages.length === 0 ? (
          <p className="text-[13px] leading-6 text-ink-faint">
            这是从主对话派生出来的子会话，上下文与主对话互不影响。可以继续追问选中的内容。
          </p>
        ) : (
          <MessageList
            messages={messages}
            sending={sending}
            onRetry={retry}
            retryDisabled={sending || pending !== null}
          />
        )}
      </div>

      <div className="shrink-0 border-t border-hairline px-4 py-3">
        {pending ? (
          <ConfirmCard
            calls={pending.calls}
            busy={sending}
            onApprove={() => void decide(true)}
            onReject={() => void decide(false)}
          />
        ) : null}
        <div className="flex items-end gap-2 rounded-[24px] border border-hairline bg-canvas px-3 py-2 shadow-[0_6px_20px_rgba(0,0,0,0.06)] transition-colors focus-within:border-action-focus focus-within:ring-2 focus-within:ring-action-focus/20">
          <Textarea
            ref={textareaRef}
            value={text}
            rows={1}
            disabled={pending !== null}
            placeholder={pending ? "请先确认上面的工具调用…" : "继续追问…"}
            aria-label="子会话输入框"
            className="max-h-28 text-[14px]"
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                void send();
              }
            }}
          />
          {sending ? (
            <Button size="icon" variant="secondary" onClick={stop} aria-label="停止生成">
              <Square size={12} strokeWidth={2} fill="currentColor" />
            </Button>
          ) : (
            <Button
              size="icon"
              onClick={() => void send()}
              disabled={!text.trim() || pending !== null}
              aria-label="发送"
            >
              <ArrowUp size={16} strokeWidth={2.2} />
            </Button>
          )}
        </div>
      </div>
    </>
  );
}
