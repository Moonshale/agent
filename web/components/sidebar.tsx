"use client";

import { Check, Pencil, Plus, Settings, Trash2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import type { Conversation } from "@/lib/api";

interface SidebarProps {
  conversations: Conversation[];
  activeId: number | null;
  creating: boolean;
  onSelect: (id: number) => void;
  onCreate: () => void;
  onRename: (id: number, title: string) => void;
  onDelete: (id: number) => void;
  onOpenSettings: () => void;
}

export function Sidebar({
  conversations,
  activeId,
  creating,
  onSelect,
  onCreate,
  onRename,
  onDelete,
  onOpenSettings,
}: SidebarProps) {
  return (
    <aside className="flex h-full w-[260px] shrink-0 flex-col border-r border-line bg-subtle">
      <div className="flex items-center justify-between px-4 py-4">
        <span className="text-sm font-medium">会话</span>
        <button
          type="button"
          onClick={onCreate}
          disabled={creating}
          title="新建会话"
          aria-label="新建会话"
          className="flex h-8 w-8 items-center justify-center rounded-lg text-muted transition-colors hover:bg-white hover:text-foreground disabled:opacity-40"
        >
          <Plus size={16} />
        </button>
      </div>

      <nav className="flex-1 overflow-y-auto px-2 pb-3">
        {conversations.length === 0 ? (
          <p className="px-3 py-6 text-xs leading-5 text-muted">
            还没有会话，点右上角 + 新建
          </p>
        ) : (
          <ul className="space-y-0.5">
            {conversations.map((conversation) => (
              <ConversationItem
                key={conversation.id}
                conversation={conversation}
                active={conversation.id === activeId}
                onSelect={onSelect}
                onRename={onRename}
                onDelete={onDelete}
              />
            ))}
          </ul>
        )}
      </nav>

      <div className="border-t border-line p-2">
        <button
          type="button"
          onClick={onOpenSettings}
          className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-sm text-[#4b5563] transition-colors hover:bg-white/70"
        >
          <Settings size={16} />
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

function ConversationItem({
  conversation,
  active,
  onSelect,
  onRename,
  onDelete,
}: ConversationItemProps) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(conversation.title);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (editing) {
      inputRef.current?.focus();
      inputRef.current?.select();
    }
  }, [editing]);

  const commit = () => {
    const title = value.trim();
    if (title && title !== conversation.title) {
      onRename(conversation.id, title);
    } else {
      setValue(conversation.title);
    }
    setEditing(false);
  };

  const cancel = () => {
    setValue(conversation.title);
    setEditing(false);
  };

  if (editing) {
    return (
      <li>
        <div className="flex items-center gap-1 rounded-lg bg-white px-2 py-1.5 ring-1 ring-foreground">
          <input
            ref={inputRef}
            value={value}
            onChange={(event) => setValue(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") commit();
              if (event.key === "Escape") cancel();
            }}
            className="min-w-0 flex-1 bg-transparent text-sm outline-none"
          />
          <button
            type="button"
            onClick={commit}
            aria-label="保存名称"
            className="text-muted transition-colors hover:text-foreground"
          >
            <Check size={14} />
          </button>
          <button
            type="button"
            onClick={cancel}
            aria-label="取消重命名"
            className="text-muted transition-colors hover:text-foreground"
          >
            <X size={14} />
          </button>
        </div>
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
        className={`group flex cursor-pointer items-center gap-1 rounded-lg px-2.5 py-2 text-sm transition-colors ${
          active
            ? "bg-white text-foreground shadow-[0_1px_2px_rgba(0,0,0,0.04)]"
            : "text-[#4b5563] hover:bg-white/70"
        }`}
      >
        <span className="min-w-0 flex-1 truncate">{conversation.title}</span>
        <span className="flex items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100">
          <button
            type="button"
            aria-label="重命名会话"
            onClick={(event) => {
              event.stopPropagation();
              setValue(conversation.title);
              setEditing(true);
            }}
            className="flex h-6 w-6 items-center justify-center rounded text-muted transition-colors hover:bg-subtle hover:text-foreground"
          >
            <Pencil size={13} />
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
            className="flex h-6 w-6 items-center justify-center rounded text-muted transition-colors hover:bg-subtle hover:text-red-600"
          >
            <Trash2 size={13} />
          </button>
        </span>
      </div>
    </li>
  );
}
