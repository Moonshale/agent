"use client";

import { ArrowUp, CornerUpRight, MessagesSquare, Square } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type MouseEvent } from "react";

import { useChat } from "@/components/chat-context";
import { ConfirmCard } from "@/components/confirm-card";
import { MessageList } from "@/components/message-list";
import { SubChatDialog, type SubChatRequest } from "@/components/sub-chat-dialog";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import type { Conversation } from "@/lib/api";

const LOADING_STATE = (
  <div className="flex h-full items-center justify-center text-[14px] text-ink-faint">
    加载中…
  </div>
);

const EMPTY_STATE = (
  <div className="mx-auto flex h-full max-w-[720px] flex-col justify-center px-8 pb-16">
    <h2 className="text-[34px] font-semibold leading-[1.1] tracking-[-0.02em] text-ink sm:text-[40px]">
      有什么可以帮你？
    </h2>
    <p className="mt-4 max-w-[440px] text-[17px] leading-[1.47] text-ink-muted">
      回答基于知识库检索生成，必要时联网搜索或查询实时天气，并标注参考来源。
    </p>
    <p className="mt-8 text-[12px] leading-5 text-ink-faint">
      试试问：诉讼时效是多久 · 北京现在天气怎么样 · 2024 年诺贝尔物理学奖授予了谁
    </p>
  </div>
);

/**
 * 聊天面板：外壳固定，内部拆成 Header / Messages / Composer 三段，
 * 各自从 context 取所需状态，不再层层透传 props。
 */
export function ChatPanel() {
  const { state } = useChat();
  const [subChat, setSubChat] = useState<SubChatRequest | null>(null);

  return (
    <section className="flex h-full min-w-0 flex-1 flex-col bg-canvas">
      <ChatHeader onOpenSubChat={setSubChat} />
      <ChatMessages
        onCreateSub={(text) => {
          if (state.activeId === null) return;
          setSubChat({ parentId: state.activeId, conversation: null, draft: text });
        }}
      />
      <ChatComposer />
      <SubChatDialog request={subChat} onClose={() => setSubChat(null)} />
    </section>
  );
}

function ChatHeader({ onOpenSubChat }: { onOpenSubChat: (request: SubChatRequest) => void }) {
  const { state } = useChat();
  const children = useMemo(
    () => state.conversations.filter((item) => item.parent_id === state.activeId),
    [state.conversations, state.activeId],
  );

  return (
    <header className="flex h-[52px] shrink-0 items-center gap-3 border-b border-hairline px-8">
      <h1 className="min-w-0 flex-1 truncate text-[14px] font-semibold text-ink">
        {state.title}
      </h1>
      {state.activeId !== null ? (
        <SubConversationButton
          parentId={state.activeId}
          items={children}
          onOpen={onOpenSubChat}
        />
      ) : null}
    </header>
  );
}

interface SubConversationButtonProps {
  parentId: number;
  items: Conversation[];
  onOpen: (request: SubChatRequest) => void;
}

/** 右上角子会话入口：有子会话时带数量，点开可回到任意一条。 */
function SubConversationButton({ parentId, items, onOpen }: SubConversationButtonProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;

    const onPointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };

    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-label="子会话"
        aria-expanded={open}
        title="子会话"
        className="flex h-7 items-center gap-1.5 rounded-full px-2.5 text-[12px] text-ink-muted transition-colors hover:bg-parchment hover:text-ink"
      >
        <MessagesSquare size={15} strokeWidth={1.8} />
        {items.length > 0 ? <span className="tabular-nums">{items.length}</span> : null}
      </button>

      {open ? (
        <div className="absolute right-0 top-full z-30 mt-2 w-[296px] overflow-hidden rounded-[18px] border border-hairline bg-canvas p-1.5 shadow-[0_18px_44px_rgba(0,0,0,0.12)]">
          <p className="px-2.5 py-2 text-[12px] font-medium text-ink-faint">
            子会话 · {items.length}
          </p>
          {items.length === 0 ? (
            <p className="px-2.5 pb-2 text-[12px] leading-5 text-ink-faint">
              选中对话里的文本后右键，可派生一个新的子会话。
            </p>
          ) : (
            <ul className="max-h-[280px] overflow-y-auto">
              {items.map((item) => (
                <li key={item.id}>
                  <button
                    type="button"
                    onClick={() => {
                      setOpen(false);
                      onOpen({
                        parentId,
                        conversation: { id: item.id, title: item.title },
                        draft: "",
                      });
                    }}
                    className="w-full rounded-[12px] px-2.5 py-2 text-left text-[13px] leading-5 text-ink transition-colors hover:bg-parchment"
                  >
                    <span className="line-clamp-1">{item.title}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </div>
  );
}

interface ContextMenuState {
  x: number;
  y: number;
  text: string;
}

function ChatMessages({ onCreateSub }: { onCreateSub: (text: string) => void }) {
  const { state, actions } = useChat();
  const scrollRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const [menu, setMenu] = useState<ContextMenuState | null>(null);
  const { messages, loading, sending, pendingConfirm } = state;

  useEffect(() => {
    const element = scrollRef.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [messages]);

  useEffect(() => {
    if (!menu) return;

    const onPointerDown = (event: PointerEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) setMenu(null);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenu(null);
    };
    const onScroll = () => setMenu(null);

    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    window.addEventListener("scroll", onScroll, true);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("scroll", onScroll, true);
    };
  }, [menu]);

  const handleContextMenu = (event: MouseEvent<HTMLDivElement>) => {
    const text = window.getSelection()?.toString().trim() ?? "";
    if (!text) return;
    event.preventDefault();
    setMenu({ x: event.clientX, y: event.clientY, text: text.slice(0, 4000) });
  };

  return (
    <div
      ref={scrollRef}
      className="flex-1 overflow-y-auto"
      onContextMenu={handleContextMenu}
    >
      {loading ? (
        LOADING_STATE
      ) : messages.length === 0 ? (
        EMPTY_STATE
      ) : (
        <div className="mx-auto w-full max-w-[720px] px-8 py-10">
          <MessageList
            messages={messages}
            sending={sending}
            onRetry={actions.retry}
            retryDisabled={sending || loading || pendingConfirm !== null}
          />
        </div>
      )}

      {menu ? (
        <div
          ref={menuRef}
          role="menu"
          className="fixed z-40 w-[188px] overflow-hidden rounded-[14px] border border-hairline bg-canvas p-1 shadow-[0_18px_44px_rgba(0,0,0,0.16)]"
          style={{
            left: Math.min(menu.x, window.innerWidth - 200),
            top: Math.min(menu.y, window.innerHeight - 80),
          }}
        >
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              onCreateSub(menu.text);
              setMenu(null);
            }}
            className="flex w-full items-center gap-2 rounded-[10px] px-2.5 py-2 text-left text-[13px] text-ink transition-colors hover:bg-parchment"
          >
            <CornerUpRight size={14} strokeWidth={1.8} className="text-ink-faint" />
            新建子会话
          </button>
        </div>
      ) : null}
    </div>
  );
}

function ChatComposer() {
  const { state, actions } = useChat();
  const [text, setText] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const pending = state.pendingConfirm;

  const resize = () => {
    const element = textareaRef.current;
    if (!element) return;
    element.style.height = "auto";
    element.style.height = `${Math.min(element.scrollHeight, 160)}px`;
  };

  const submit = () => {
    const value = text.trim();
    if (!value || state.sending || state.loading || pending) return;
    actions.send(value);
    setText("");
    if (textareaRef.current) textareaRef.current.style.height = "auto";
  };

  return (
    <div className="mx-auto w-full max-w-[720px]">
      {pending ? (
        <ConfirmCard
          calls={pending.calls}
          busy={state.sending}
          onApprove={actions.approve}
          onReject={actions.reject}
        />
      ) : null}
      <div className="flex items-end gap-2 rounded-[26px] border border-hairline bg-canvas px-4 py-2.5 transition-colors focus-within:border-action-focus focus-within:ring-2 focus-within:ring-action-focus/20">
        <Textarea
          ref={textareaRef}
          value={text}
          rows={1}
          disabled={pending !== null}
          placeholder={pending ? "请先确认上面的工具调用…" : "输入问题…"}
          aria-label="输入问题，Enter 发送，Shift + Enter 换行"
          onChange={(event) => {
            setText(event.target.value);
            resize();
          }}
          onKeyDown={(event) => {
            if (
              event.key === "Enter" &&
              !event.shiftKey &&
              !event.nativeEvent.isComposing
            ) {
              event.preventDefault();
              submit();
            }
          }}
          className="max-h-40 flex-1 py-1.5 disabled:text-ink-faint"
        />
        {state.sending ? (
          <StopButton onStop={actions.stop} />
        ) : (
          <SendButton
            disabled={!text.trim() || state.loading || pending !== null}
            onSend={submit}
          />
        )}
      </div>
      <p className="mt-3 text-center text-[12px] leading-5 text-ink-faint">
        回答由 AI 生成，请核对参考来源 · Enter 发送，Shift + Enter 换行
      </p>
    </div>
  );
}

// 两个显式变体，取代原先由 sending 布尔值分叉的按钮。
function StopButton({ onStop }: { onStop: () => void }) {
  return (
    <Button
      type="button"
      variant="secondary"
      size="icon-lg"
      onClick={onStop}
      aria-label="停止生成"
      className="mb-0.5 border-hairline text-ink-muted hover:border-ink-muted hover:bg-transparent hover:text-ink"
    >
      <Square size={12} strokeWidth={2} />
    </Button>
  );
}

function SendButton({ disabled, onSend }: { disabled: boolean; onSend: () => void }) {
  return (
    <Button
      type="button"
      size="icon-lg"
      onClick={onSend}
      disabled={disabled}
      aria-label="发送"
      className="mb-0.5 disabled:bg-hairline disabled:text-ink-faint disabled:opacity-100"
    >
      <ArrowUp size={17} strokeWidth={2} />
    </Button>
  );
}
