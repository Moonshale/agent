"use client";

import { Check, Pencil, Plus, Settings, Trash2, X } from "lucide-react";
import { memo, useEffect, useRef, useState } from "react";

import { useChat } from "@/components/chat-context";
import type { Conversation } from "@/lib/api";

export function Sidebar() {
  const { state, actions, meta } = useChat();

  return (
    <aside className="flex h-full w-[272px] shrink-0 flex-col border-r border-hairline bg-parchment">
      <div className="flex items-center justify-between px-5 pb-2 pt-5">
        <span className="text-[14px] font-semibold text-ink">会话</span>
        <button
          type="button"
          onClick={actions.create}
          disabled={meta.creating}
          title="新建会话"
          aria-label="新建会话"
          className="flex h-8 w-8 items-center justify-center rounded-full text-ink-muted hover:bg-canvas hover:text-ink disabled:opacity-40"
        >
          <Plus size={17} strokeWidth={1.8} />
        </button>
      </div>

      <nav className="flex-1 overflow-y-auto px-3 pb-3 pt-1">
        {state.conversations.length === 0 ? (
          <p className="px-2 py-4 text-[13px] leading-6 text-ink-faint">
            还没有会话，点右上角 + 新建
          </p>
        ) : (
          <ul className="space-y-0.5">
            {state.conversations.map((conversation) => (
              <ConversationItem
                key={conversation.id}
                conversation={conversation}
                active={conversation.id === state.activeId}
                onSelect={actions.select}
                onRename={actions.rename}
                onDelete={actions.remove}
              />
            ))}
          </ul>
        )}
      </nav>

      <div className="border-t border-hairline px-3 py-3">
        <button
          type="button"
          onClick={actions.openSettings}
          className="flex h-9 w-full items-center gap-2.5 rounded-[8px] px-2 text-[14px] text-ink-muted hover:bg-canvas hover:text-ink"
        >
          <Settings size={16} strokeWidth={1.6} />
          设置
        </button>
      </div>
    </aside>
  );
}

interface ConversationItemProps {
  conversation: Conversation;
  active: boolean;
  onSelect: (id: number) => void;
  onRename: (id: number, title: string) => void;
  onDelete: (id: number) => void;
}

// 只接收稳定回调与自身数据，列表滚动/流式输出时不会整体重渲染。
const ConversationItem = memo(function ConversationItem({
  conversation,
  active,
  onSelect,
  onRename,
  onDelete,
}: ConversationItemProps) {
  const [editing, setEditing] = useState(false);

  if (editing) {
    return (
      <li>
        <RenameForm
          initial={conversation.title}
          onCommit={(title) => {
            onRename(conversation.id, title);
            setEditing(false);
          }}
          onCancel={() => setEditing(false)}
        />
      </li>
    );
  }

  return (
    <li>
      <div
        role="button"
        tabIndex={0}
        onClick={() => onSelect(conversation.id)}
        onKeyDown={(event) => {
          if (event.key === "Enter") onSelect(conversation.id);
        }}
        className={`group flex h-9 cursor-pointer items-center gap-1 rounded-[8px] px-2.5 text-[14px] ${
          active
            ? "bg-canvas text-ink ring-1 ring-black/5"
            : "text-ink-muted hover:bg-canvas/70 hover:text-ink"
        }`}
      >
        <span className="min-w-0 flex-1 truncate">{conversation.title}</span>
        <span className="flex items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
          <button
            type="button"
            aria-label="重命名会话"
            onClick={(event) => {
              event.stopPropagation();
              setEditing(true);
            }}
            className="flex h-6 w-6 items-center justify-center rounded-full text-ink-faint hover:bg-parchment hover:text-ink"
          >
            <Pencil size={13} strokeWidth={1.8} />
          </button>
          <button
            type="button"
            aria-label="删除会话"
            onClick={(event) => {
              event.stopPropagation();
              if (window.confirm(`删除「${conversation.title}」？此操作不可恢复。`)) {
                onDelete(conversation.id);
              }
            }}
            className="flex h-6 w-6 items-center justify-center rounded-full text-ink-faint hover:bg-parchment hover:text-[#c8102e]"
          >
            <Trash2 size={13} strokeWidth={1.8} />
          </button>
        </span>
      </div>
    </li>
  );
});

interface RenameFormProps {
  initial: string;
  onCommit: (title: string) => void;
  onCancel: () => void;
}

// 重命名的显式变体：独立组件，用挂载/卸载代替编辑态分支里的状态重置。
function RenameForm({ initial, onCommit, onCancel }: RenameFormProps) {
  const [value, setValue] = useState(initial);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
    inputRef.current?.select();
  }, []);

  const commit = () => {
    const title = value.trim();
    if (title && title !== initial) onCommit(title);
    else onCancel();
  };

  return (
    <div className="flex h-9 items-center gap-1 rounded-[8px] bg-canvas px-2 ring-2 ring-action-focus">
      <input
        ref={inputRef}
        value={value}
        onChange={(event) => setValue(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") commit();
          if (event.key === "Escape") onCancel();
        }}
        className="min-w-0 flex-1 bg-transparent text-[14px] text-ink outline-none"
      />
      <button
        type="button"
        onClick={commit}
        aria-label="保存名称"
        className="flex h-6 w-6 items-center justify-center rounded-full text-ink-muted hover:bg-parchment hover:text-ink"
      >
        <Check size={14} strokeWidth={1.8} />
      </button>
      <button
        type="button"
        onClick={onCancel}
        aria-label="取消重命名"
        className="flex h-6 w-6 items-center justify-center rounded-full text-ink-muted hover:bg-parchment hover:text-ink"
      >
        <X size={14} strokeWidth={1.8} />
      </button>
    </div>
  );
}
