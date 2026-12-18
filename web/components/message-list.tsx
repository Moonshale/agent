"use client";

import { Check, ChevronDown, Copy, RotateCcw } from "lucide-react";
import { memo, useEffect, useState } from "react";

import { AttachmentGallery } from "@/components/attachment-view";
import { Markdown } from "@/components/markdown";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import type { Message, Source } from "@/lib/api";

const PENDING_STATE = (
  <span className="inline-flex items-center gap-2 rounded-full bg-parchment px-3.5 py-1.5 text-[14px] text-ink-faint">
    <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-action" />
    正在检索并生成…
  </span>
);

interface MessageListProps {
  messages: Message[];
  /** 是否正在流式输出：最后一条会带光标。 */
  sending: boolean;
  /** 后台任务当前阶段提示（工具执行/整理结果中），正文输出期间为空。 */
  statusText?: string | null;
  onRetry: (message: Message) => void;
  retryDisabled: boolean;
}

/** 主会话与子会话共用的消息列表，保证同一套气泡、来源与操作行为。 */
export function MessageList({
  messages,
  sending,
  statusText = null,
  onRetry,
  retryDisabled,
}: MessageListProps) {
  return (
    <div className="space-y-7">
      {messages.map((message, index) => (
        <MessageItem
          key={message.id}
          message={message}
          streaming={sending && index === messages.length - 1}
          statusText={sending && index === messages.length - 1 ? statusText : null}
          onRetry={onRetry}
          retryDisabled={retryDisabled}
        />
      ))}
    </div>
  );
}

interface MessageItemProps {
  message: Message;
  streaming: boolean;
  statusText: string | null;
  onRetry: (message: Message) => void;
  retryDisabled: boolean;
}

// memo：流式输出时只有最后一条消息的引用会变，历史消息不重新解析 Markdown。
const MessageItem = memo(function MessageItem({
  message,
  streaming,
  statusText,
  onRetry,
  retryDisabled,
}: MessageItemProps) {
  if (message.role === "user") {
    return (
      <div className="group/message flex flex-col items-end gap-1.5 [contain-intrinsic-size:auto_64px] [content-visibility:auto]">
        {message.attachments?.length ? (
          <AttachmentGallery
            attachments={message.attachments}
            className="max-w-[75%]"
          />
        ) : null}
        {message.content ? (
          <div className="max-w-[75%] whitespace-pre-wrap rounded-[22px] rounded-br-[8px] bg-parchment px-4 py-3 text-[17px] leading-[1.47] text-ink">
            {message.content}
          </div>
        ) : null}
        <div className="flex items-center gap-0.5 opacity-0 transition-opacity focus-within:opacity-100 group-hover/message:opacity-100">
          <CopyAction text={message.content} />
          <RetryAction disabled={retryDisabled} onRetry={() => onRetry(message)} />
        </div>
      </div>
    );
  }

  return (
    <div className="text-[17px] leading-[1.47] text-ink [contain-intrinsic-size:auto_160px] [content-visibility:auto]">
      {message.content ? (
        <Markdown>{message.content}</Markdown>
      ) : statusText ? null : (
        PENDING_STATE
      )}
      {streaming && message.content ? (
        <span className="ml-0.5 inline-block h-[1.1em] w-[2px] animate-pulse bg-ink align-middle" />
      ) : null}
      {streaming && statusText ? (
        <div
          role="status"
          className="mt-3 inline-flex items-center gap-2 rounded-full bg-parchment/70 px-3 py-1 text-[13px] leading-6 text-ink-faint"
        >
          <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-action" />
          {statusText}
        </div>
      ) : null}
      <Sources sources={message.sources} />
    </div>
  );
});

/** 复制：成功后短暂切成对勾，不做 toast，避免打断阅读。 */
function CopyAction({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(timer);
  }, [copied]);

  return (
    <button
      type="button"
      aria-label={copied ? "已复制" : "复制"}
      title={copied ? "已复制" : "复制"}
      onClick={() => {
        void navigator.clipboard
          .writeText(text)
          .then(() => setCopied(true))
          .catch(() => setCopied(false));
      }}
      className="flex h-7 w-7 items-center justify-center rounded-full text-ink-faint transition-colors hover:bg-parchment hover:text-ink"
    >
      {copied ? <Check size={14} strokeWidth={2.2} /> : <Copy size={14} strokeWidth={1.8} />}
    </button>
  );
}

function RetryAction({ disabled, onRetry }: { disabled: boolean; onRetry: () => void }) {
  return (
    <button
      type="button"
      aria-label="重试"
      title="重试"
      disabled={disabled}
      onClick={onRetry}
      className="flex h-7 w-7 items-center justify-center rounded-full text-ink-faint transition-colors hover:bg-parchment hover:text-ink disabled:opacity-40 disabled:hover:bg-transparent disabled:hover:text-ink-faint"
    >
      <RotateCcw size={14} strokeWidth={1.8} />
    </button>
  );
}

const Sources = memo(function Sources({ sources }: { sources: Source[] | null }) {
  if (!sources || sources.length === 0) return null;

  return (
    <Collapsible className="group mt-4 min-w-0 overflow-hidden rounded-[20px] border border-hairline bg-parchment/25">
      <CollapsibleTrigger className="flex w-full cursor-pointer items-center justify-between gap-3 px-4 py-2.5 text-[13px] text-ink-muted select-none hover:text-ink">
        <span>参考来源 · {sources.length}</span>
        <ChevronDown
          size={13}
          strokeWidth={1.8}
          className="text-ink-faint transition-transform group-data-[state=open]:rotate-180"
        />
      </CollapsibleTrigger>
      <CollapsibleContent className="data-[state=open]:animate-in data-[state=open]:fade-in-0">
        <ul className="border-t border-hairline">
          {sources.map((source) => {
            const isWeb = /^https?:\/\//.test(source.chunk);
            return (
              <li
                key={`${source.rank}-${source.chunk}`}
                className="min-w-0 border-b border-hairline px-4 py-3 last:border-b-0"
              >
                <div className="font-semibold break-words text-[14px] leading-6 text-ink">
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
      </CollapsibleContent>
    </Collapsible>
  );
});
