"use client";

import { ArrowUp, MessageSquare, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type { Message, Source, Transport } from "@/lib/api";

const TRANSPORT_OPTIONS: { value: Transport; hint: string }[] = [
  { value: "post", hint: "POST + fetch 读取 SSE" },
  { value: "get", hint: "GET + EventSource 读取 SSE" },
  { value: "ws", hint: "WebSocket 长连接推送" },
];

interface ChatPanelProps {
  title: string;
  messages: Message[];
  sending: boolean;
  loading: boolean;
  transport: Transport;
  onTransportChange: (transport: Transport) => void;
  onSend: (text: string) => void;
  onStop: () => void;
}

export function ChatPanel({
  title,
  messages,
  sending,
  loading,
  transport,
  onTransportChange,
  onSend,
  onStop,
}: ChatPanelProps) {
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const element = scrollRef.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [messages]);

  return (
    <section className="flex h-full min-w-0 flex-1 flex-col bg-white">
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line px-6">
        <h1 className="min-w-0 flex-1 truncate text-sm font-medium">{title}</h1>
        <div
          role="group"
          aria-label="传输方式"
          className="flex shrink-0 items-center rounded-lg border border-line p-0.5 text-xs"
        >
          {TRANSPORT_OPTIONS.map(({ value, hint }) => (
            <button
              key={value}
              type="button"
              onClick={() => onTransportChange(value)}
              aria-pressed={transport === value}
              title={hint}
              className={`rounded px-2 py-0.5 uppercase transition-colors ${
                transport === value
                  ? "bg-foreground text-white"
                  : "text-muted hover:text-foreground"
              }`}
            >
              {value}
            </button>
          ))}
        </div>
      </header>

      <div ref={scrollRef} className="flex-1 overflow-y-auto">
        {loading ? (
          <div className="flex h-full items-center justify-center text-sm text-muted">
            加载中…
          </div>
        ) : messages.length === 0 ? (
          <EmptyState />
        ) : (
          <div className="mx-auto w-full max-w-3xl space-y-6 px-6 py-8">
            {messages.map((message, index) => (
              <MessageRow
                key={message.id}
                message={message}
                streaming={sending && index === messages.length - 1}
              />
            ))}
          </div>
        )}
      </div>

      <div className="shrink-0 px-6 pb-4 pt-2">
        <Composer onSend={onSend} onStop={onStop} sending={sending} disabled={loading} />
      </div>
    </section>
  );
}

function EmptyState() {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
      <div className="flex h-10 w-10 items-center justify-center rounded-lg border border-line text-muted">
        <MessageSquare size={18} />
      </div>
      <p className="text-base font-medium">有什么可以帮你的？</p>
      <p className="max-w-sm text-sm leading-6 text-muted">
        回答基于知识库检索生成，并标注参考来源。
      </p>
    </div>
  );
}

function MessageRow({ message, streaming }: { message: Message; streaming: boolean }) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[80%] whitespace-pre-wrap rounded-lg bg-subtle px-4 py-2.5 leading-6">
          {message.content}
        </div>
      </div>
    );
  }

  return (
    <div className="text-sm leading-7">
      {message.content ? (
        <Markdown>{message.content}</Markdown>
      ) : (
        <span className="inline-flex items-center gap-2 text-muted">
          <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" />
          正在检索并生成…
        </span>
      )}
      {streaming && message.content ? (
        <span className="ml-0.5 inline-block h-4 w-0.5 animate-pulse bg-foreground align-middle" />
      ) : null}
      <Sources sources={message.sources} />
    </div>
  );
}

function Sources({ sources }: { sources: Source[] | null }) {
  if (!sources || sources.length === 0) return null;

  return (
    <details className="mt-3 min-w-0 overflow-hidden rounded-lg border border-line">
      <summary className="cursor-pointer select-none px-3 py-2 text-xs text-muted">
        参考来源 · {sources.length}
      </summary>
      <ul className="space-y-3 border-t border-line px-3 py-3">
        {sources.map((source) => {
          const isWeb = /^https?:\/\//.test(source.chunk);
          return (
            <li key={`${source.rank}-${source.chunk}`} className="min-w-0 text-xs leading-5">
              <div className="break-words font-medium">
                [{source.rank}] {source.title}
              </div>
              {isWeb ? (
                <a
                  href={source.chunk}
                  target="_blank"
                  rel="noreferrer"
                  title={source.chunk}
                  className="block truncate text-muted hover:text-foreground hover:underline"
                >
                  {source.category} · {source.chunk}
                </a>
              ) : (
                <div className="break-all text-muted">
                  {source.category} · 块 {source.chunk}
                </div>
              )}
              <p className="mt-1 line-clamp-3 break-words text-muted">{source.text}</p>
            </li>
          );
        })}
      </ul>
    </details>
  );
}

function Markdown({ children }: { children: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        p: ({ children }) => <p className="mb-3 last:mb-0">{children}</p>,
        ul: ({ children }) => (
          <ul className="mb-3 list-disc space-y-1 pl-5">{children}</ul>
        ),
        ol: ({ children }) => (
          <ol className="mb-3 list-decimal space-y-1 pl-5">{children}</ol>
        ),
        li: ({ children }) => <li className="leading-6">{children}</li>,
        h1: ({ children }) => (
          <h2 className="mb-2 mt-4 text-base font-semibold">{children}</h2>
        ),
        h2: ({ children }) => (
          <h3 className="mb-2 mt-4 text-sm font-semibold">{children}</h3>
        ),
        h3: ({ children }) => (
          <h4 className="mb-2 mt-3 text-sm font-medium">{children}</h4>
        ),
        a: ({ href, children }) => (
          <a
            href={href}
            target="_blank"
            rel="noreferrer"
            className="underline underline-offset-2"
          >
            {children}
          </a>
        ),
        blockquote: ({ children }) => (
          <blockquote className="mb-3 border-l-2 border-line pl-3 text-muted">
            {children}
          </blockquote>
        ),
        code: (props) => {
          const isBlock = /language-/.test(props.className ?? "");
          return (
            <code
              className={
                isBlock
                  ? "text-[13px]"
                  : "rounded bg-subtle px-1 py-0.5 text-[13px]"
              }
            >
              {props.children}
            </code>
          );
        },
        pre: ({ children }) => (
          <pre className="mb-3 overflow-x-auto rounded-lg bg-subtle p-3 text-[13px] leading-6">
            {children}
          </pre>
        ),
        table: ({ children }) => (
          <div className="mb-3 overflow-x-auto">
            <table className="w-full border-collapse text-left text-[13px]">
              {children}
            </table>
          </div>
        ),
        th: ({ children }) => (
          <th className="border-b border-line px-2 py-1.5 font-medium">{children}</th>
        ),
        td: ({ children }) => <td className="border-b border-line px-2 py-1.5">{children}</td>,
      }}
    >
      {children}
    </ReactMarkdown>
  );
}

interface ComposerProps {
  sending: boolean;
  disabled: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
}

function Composer({ sending, disabled, onSend, onStop }: ComposerProps) {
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
    if (!value || sending || disabled) return;
    onSend(value);
    setText("");
    if (textareaRef.current) textareaRef.current.style.height = "auto";
  };

  return (
    <div className="mx-auto w-full max-w-3xl">
      <div className="flex items-end gap-2 rounded-lg border border-line p-2 transition-colors focus-within:border-foreground">
        <textarea
          ref={textareaRef}
          value={text}
          rows={1}
          placeholder="输入问题，Enter 发送，Shift + Enter 换行"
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
          className="max-h-40 flex-1 resize-none bg-transparent px-2 py-1.5 text-sm leading-6 outline-none placeholder:text-[#9ca3af]"
        />
        {sending ? (
          <button
            type="button"
            onClick={onStop}
            aria-label="停止生成"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-line text-muted transition-colors hover:border-foreground hover:text-foreground"
          >
            <Square size={13} />
          </button>
        ) : (
          <button
            type="button"
            onClick={submit}
            disabled={!text.trim() || disabled}
            aria-label="发送"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-foreground text-white transition-opacity hover:opacity-80 disabled:cursor-not-allowed disabled:bg-line disabled:text-[#9ca3af]"
          >
            <ArrowUp size={16} />
          </button>
        )}
      </div>
      <p className="mt-2 text-center text-xs text-[#9ca3af]">
        回答由 AI 生成，请核对参考来源。
      </p>
    </div>
  );
}
