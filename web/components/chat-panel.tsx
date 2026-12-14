"use client";

import { ArrowUp, Square } from "lucide-react";
import { memo, useEffect, useRef, useState } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

import { useChat } from "@/components/chat-context";
import type { Message, Source } from "@/lib/api";

// 提到模块级：避免每次渲染都新建插件数组与组件映射，memo 才能真正生效。
const REMARK_PLUGINS = [remarkGfm];

const MARKDOWN_COMPONENTS: Components = {
  p: ({ children }) => <p className="mb-3 last:mb-0">{children}</p>,
  ul: ({ children }) => (
    <ul className="mb-3 list-disc space-y-1.5 pl-5 marker:text-ink-faint">
      {children}
    </ul>
  ),
  ol: ({ children }) => (
    <ol className="mb-3 list-decimal space-y-1.5 pl-5 marker:text-ink-faint">
      {children}
    </ol>
  ),
  li: ({ children }) => <li className="leading-[1.47]">{children}</li>,
  h1: ({ children }) => (
    <h2 className="mb-2 mt-5 text-[21px] font-semibold leading-[1.2] tracking-[-0.01em]">
      {children}
    </h2>
  ),
  h2: ({ children }) => (
    <h3 className="mb-2 mt-5 text-[19px] font-semibold leading-[1.25]">{children}</h3>
  ),
  h3: ({ children }) => (
    <h4 className="mb-1.5 mt-4 text-[17px] font-semibold">{children}</h4>
  ),
  a: ({ href, children }) => (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="text-action underline-offset-2 hover:underline"
    >
      {children}
    </a>
  ),
  blockquote: ({ children }) => (
    <blockquote className="mb-3 border-l-2 border-hairline pl-4 text-ink-muted">
      {children}
    </blockquote>
  ),
  code: ({ className, children }) => {
    const isBlock = /language-/.test(className ?? "");
    return (
      <code
        className={
          isBlock
            ? "text-[13px]"
            : "rounded-[6px] bg-parchment px-1.5 py-0.5 text-[15px]"
        }
      >
        {children}
      </code>
    );
  },
  pre: ({ children }) => (
    <pre className="mb-4 overflow-x-auto rounded-[12px] bg-parchment p-4 text-[13px] leading-6">
      {children}
    </pre>
  ),
  table: ({ children }) => (
    <div className="mb-4 overflow-x-auto rounded-[12px] border border-hairline">
      <table className="w-full border-collapse text-left text-[14px]">
        {children}
      </table>
    </div>
  ),
  th: ({ children }) => (
    <th className="border-b border-hairline bg-parchment px-3 py-2 text-[13px] font-semibold">
      {children}
    </th>
  ),
  td: ({ children }) => (
    <td className="border-b border-hairline px-3 py-2 text-[14px] last:border-b-0">
      {children}
    </td>
  ),
  hr: () => <hr className="my-5 border-hairline" />,
};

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

const PENDING_STATE = (
  <span className="inline-flex items-center gap-2 text-[14px] text-ink-faint">
    <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-action" />
    正在检索并生成…
  </span>
);

/**
 * 聊天面板：外壳固定，内部拆成 Header / Messages / Composer 三段，
 * 各自从 context 取所需状态，不再层层透传 props。
 */
export function ChatPanel() {
  return (
    <section className="flex h-full min-w-0 flex-1 flex-col bg-canvas">
      <ChatHeader />
      <ChatMessages />
      <ChatComposer />
    </section>
  );
}

function ChatHeader() {
  const { state } = useChat();

  return (
    <header className="flex h-[52px] shrink-0 items-center border-b border-hairline px-8">
      <h1 className="min-w-0 flex-1 truncate text-[14px] font-semibold text-ink">
        {state.title}
      </h1>
    </header>
  );
}

function ChatMessages() {
  const { state } = useChat();
  const scrollRef = useRef<HTMLDivElement>(null);
  const { messages, loading, sending } = state;

  useEffect(() => {
    const element = scrollRef.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [messages]);

  return (
    <div ref={scrollRef} className="flex-1 overflow-y-auto">
      {loading ? (
        LOADING_STATE
      ) : messages.length === 0 ? (
        EMPTY_STATE
      ) : (
        <div className="mx-auto w-full max-w-[720px] space-y-7 px-8 py-10">
          {messages.map((message, index) => (
            <MessageItem
              key={message.id}
              message={message}
              streaming={sending && index === messages.length - 1}
            />
          ))}
        </div>
      )}
    </div>
  );
}

interface MessageItemProps {
  message: Message;
  streaming: boolean;
}

// memo：流式输出时只有最后一条消息的引用会变，历史消息不重新解析 Markdown。
const MessageItem = memo(function MessageItem({
  message,
  streaming,
}: MessageItemProps) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end [contain-intrinsic-size:auto_64px] [content-visibility:auto]">
        <div className="max-w-[75%] whitespace-pre-wrap rounded-[18px] bg-parchment px-4 py-2.5 text-[17px] leading-[1.47] text-ink">
          {message.content}
        </div>
      </div>
    );
  }

  return (
    <div className="text-[17px] leading-[1.47] text-ink [contain-intrinsic-size:auto_160px] [content-visibility:auto]">
      {message.content ? <Markdown>{message.content}</Markdown> : PENDING_STATE}
      {streaming && message.content ? (
        <span className="ml-0.5 inline-block h-[1.1em] w-[2px] animate-pulse bg-ink align-middle" />
      ) : null}
      <Sources sources={message.sources} />
    </div>
  );
});

const Markdown = memo(function Markdown({ children }: { children: string }) {
  return (
    <ReactMarkdown remarkPlugins={REMARK_PLUGINS} components={MARKDOWN_COMPONENTS}>
      {children}
    </ReactMarkdown>
  );
});

const Sources = memo(function Sources({ sources }: { sources: Source[] | null }) {
  if (!sources || sources.length === 0) return null;

  return (
    <details className="group mt-4 min-w-0 overflow-hidden rounded-[18px] border border-hairline">
      <summary className="flex cursor-pointer select-none list-none items-center justify-between gap-3 px-4 py-2.5 text-[13px] text-ink-muted marker:content-none hover:text-ink">
        <span>参考来源 · {sources.length}</span>
        <span className="text-[11px] text-ink-faint transition-transform group-open:rotate-180">
          ▾
        </span>
      </summary>
      <ul className="border-t border-hairline">
        {sources.map((source) => {
          const isWeb = /^https?:\/\//.test(source.chunk);
          return (
            <li
              key={`${source.rank}-${source.chunk}`}
              className="min-w-0 border-b border-hairline px-4 py-3 last:border-b-0"
            >
              <div className="break-words text-[14px] font-semibold leading-6 text-ink">
                [{source.rank}] {source.title}
              </div>
              {isWeb ? (
                <a
                  href={source.chunk}
                  target="_blank"
                  rel="noreferrer"
                  title={source.chunk}
                  className="block truncate text-[12px] text-action hover:underline"
                >
                  {source.category} · {source.chunk}
                </a>
              ) : (
                <div className="break-all text-[12px] text-ink-faint">
                  {source.category} · 块 {source.chunk}
                </div>
              )}
              <p className="mt-1 line-clamp-3 break-words text-[13px] leading-6 text-ink-muted">
                {source.text}
              </p>
            </li>
          );
        })}
      </ul>
    </details>
  );
});

function ChatComposer() {
  const { state, actions } = useChat();
  const [text, setText] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const resize = () => {
    const element = textareaRef.current;
    if (!element) return;
    element.style.height = "auto";
    element.style.height = `${Math.min(element.scrollHeight, 160)}px`;
  };

  const submit = () => {
    const value = text.trim();
    if (!value || state.sending || state.loading) return;
    actions.send(value);
    setText("");
    if (textareaRef.current) textareaRef.current.style.height = "auto";
  };

  return (
    <div className="mx-auto w-full max-w-[720px]">
      <div className="flex items-end gap-2 rounded-[26px] border border-hairline bg-canvas px-4 py-2.5 transition-colors focus-within:border-action-focus focus-within:ring-2 focus-within:ring-action-focus/20">
        <textarea
          ref={textareaRef}
          value={text}
          rows={1}
          placeholder="输入问题…"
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
          className="max-h-40 flex-1 resize-none bg-transparent py-1.5 text-[17px] leading-[1.47] text-ink outline-none placeholder:text-ink-faint"
        />
        {state.sending ? (
          <StopButton onStop={actions.stop} />
        ) : (
          <SendButton
            disabled={!text.trim() || state.loading}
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
    <button
      type="button"
      onClick={onStop}
      aria-label="停止生成"
      className="mb-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-hairline text-ink-muted hover:border-ink-muted hover:text-ink"
    >
      <Square size={12} strokeWidth={2} />
    </button>
  );
}

function SendButton({ disabled, onSend }: { disabled: boolean; onSend: () => void }) {
  return (
    <button
      type="button"
      onClick={onSend}
      disabled={disabled}
      aria-label="发送"
      className="mb-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-action text-white hover:bg-action-focus disabled:cursor-not-allowed disabled:bg-hairline disabled:text-ink-faint"
    >
      <ArrowUp size={17} strokeWidth={2} />
    </button>
  );
}
